from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request, Response
from langchain_core.messages import AIMessage, HumanMessage

from api.graph_api.graph_schemas import (
    BaseGraphSchema, ChatInput, ChatSessionDetail, ChatSessionSummary, GraphRspSchema, ThreadId,
)
from db.chat_sessions import DEFAULT_PASSENGER_ID

router = APIRouter()
CONFIRMATION_PROMPT = '此会话有待确认的操作。输入 y 执行，或描述你想更改的内容。'


# 把数据库中的会话记录转为 LangGraph 配置。内部线程编号包含账号 ID。
def graph_config(sessions, chat: dict) -> dict:
    return {
        'configurable': {
            'thread_id': sessions.checkpoint_id(chat['user_id'], chat['thread_id']),
            'passenger_id': chat['passenger_id'],
        },
    }


# snapshot.next 是 LangGraph 提供的待执行节点。命中编译时的暂停名单才表示等待确认。
def needs_confirmation(graph, snapshot) -> bool:
    return any(node in graph.interrupt_before_nodes for node in snapshot.next)


# 把 LangChain 消息转成 API 使用的 {role, content}。详情接口和本轮回复都复用它。
def visible_message(message) -> dict | None:
    # 保留用户消息和没有工具调用的助手消息。工具消息仍由 LangGraph 保存。
    if isinstance(message, HumanMessage):
        role = 'user'
    elif isinstance(message, AIMessage) and not message.tool_calls:
        role = 'assistant'
    else:
        return None

    content = message.content
    # LangChain 的 content 可能是内容块列表，取出其中的字符串和 text 字段。
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and isinstance(block.get('text'), str):
                parts.append(block['text'])
        content = '\n'.join(parts)
    return {'role': role, 'content': content} if content else None


# 两条发送路由共用这里。只有 /api/graph/ 会允许用首条消息创建会话。
def send_message(request: Request, thread_id: str, question: str, *,
                 create_if_missing: bool = False, passenger_id: str | None = None) -> dict:
    sessions = request.app.state.chat_sessions
    graph = request.app.state.chat_graph
    user_id = request.state.user_id
    # 项目把 y 或 Y 识别为确认指令。请求模型已去掉首尾空白。
    confirming = question.lower() == 'y'

    # 同一会话的查找、执行和更新在同一把锁内，避免与发送或删除交错。
    with sessions.turn_lock(user_id, thread_id):
        chat = sessions.get(user_id, thread_id)
        if chat is None:
            if not create_if_missing:
                raise HTTPException(404, '找不到此会话。')
            if confirming:
                raise HTTPException(409, '当前没有待确认的操作。')
            chat = sessions.create(user_id, thread_id, passenger_id or DEFAULT_PASSENGER_ID)
        # 会话创建时已保存旅客编号，续聊沿用它。
        if passenger_id is not None and passenger_id != chat['passenger_id']:
            raise HTTPException(409, '此会话已有旅客，请新建会话后再切换旅客。')

        config = graph_config(sessions, chat)
        # 读取执行前的检查点。确认请求必须对应一项待执行的写操作。
        before = graph.get_state(config)
        if confirming and not needs_confirmation(graph, before):
            raise HTTPException(409, '当前没有待确认的操作。')

        # 先记下旧消息 ID，执行后才能从整段历史里筛出本轮新增的回复。
        previous_ids = {message.id for message in before.values.get('messages', [])}
        # 普通消息追加到 messages。传 None 时，LangGraph 从已有检查点恢复。
        graph_input = None if confirming else {'messages': ('user', question)}
        # 逐个消费事件来驱动图运行。循环结束后再读取保存的状态。
        for _ in graph.stream(graph_input, config, stream_mode='values'):
            pass

        # 执行后的快照可能已经结束，也可能停在下一个待确认节点。
        after = graph.get_state(config)
        confirmation_required = needs_confirmation(graph, after)
        assistant = ''
        if confirmation_required:
            assistant = CONFIRMATION_PROMPT
        else:
            # 从最新往前找第一条本轮新增且可展示的助手回复。
            for message in reversed(after.values.get('messages', [])):
                if message.id not in previous_ids and isinstance(message, AIMessage):
                    visible = visible_message(message)
                    if visible:
                        assistant = visible['content']
                        break
        # 更新会话时间。普通问题可生成首条标题，确认指令用 None 跳过标题生成。
        sessions.record_turn(user_id, thread_id, None if confirming else question)
        return {
            'assistant': assistant,
            'thread_id': thread_id,
            'confirmation_required': confirmation_required,
        }


@router.post('/graph/', summary='调用工作流', response_model=GraphRspSchema)
# Swagger 的原入口。没传会话编号时，在处理这次请求时生成一个。
def execute_graph(request: Request, obj_in: BaseGraphSchema):
    config = obj_in.config.configurable if obj_in.config else None
    thread_id = config.thread_id if config and config.thread_id else str(uuid4())
    return send_message(
        request, thread_id, obj_in.user_input, create_if_missing=True,
        passenger_id=config.passenger_id if config else None,
    )


@router.get('/sessions/', response_model=list[ChatSessionSummary])
# 列表按当前登录账号查询，只返回会话摘要。
def list_sessions(request: Request):
    return request.app.state.chat_sessions.list(request.state.user_id)


@router.post('/sessions/', response_model=ChatSessionSummary, status_code=201)
# 先创建一条空会话记录，发送第一条消息时才运行图。
def create_session(request: Request):
    return request.app.state.chat_sessions.create(
        request.state.user_id, str(uuid4()), DEFAULT_PASSENGER_ID,
    )


@router.get('/sessions/{thread_id}/', response_model=ChatSessionDetail)
# 先按账号和会话编号查会话行，再从 LangGraph 检查点读出历史。
def get_session(thread_id: ThreadId, request: Request):
    sessions = request.app.state.chat_sessions
    graph = request.app.state.chat_graph
    user_id = request.state.user_id
    with sessions.turn_lock(user_id, thread_id):
        chat = sessions.get(user_id, thread_id)
        if chat is None:
            raise HTTPException(404, '找不到此会话。')
        # graph_config 使用和发送消息相同的内部线程编号。
        snapshot = graph.get_state(graph_config(sessions, chat))
        # 另建展示列表，逐条转换快照中的原始消息。
        messages = []
        for message in snapshot.values.get('messages', []):
            visible = visible_message(message)
            if visible:
                messages.append(visible)
        return {
            **chat,
            'messages': messages,
            'confirmation_required': needs_confirmation(graph, snapshot),
        }


@router.post('/sessions/{thread_id}/messages/', response_model=GraphRspSchema)
# FastAPI 从 URL 取 thread_id，从正文模型取用户输入。
def send_session_message(thread_id: ThreadId, request: Request, obj_in: ChatInput):
    return send_message(request, thread_id, obj_in.user_input)


@router.delete('/sessions/{thread_id}/', status_code=204)
# 在会话锁内删除记录和检查点，成功后返回无正文的 204。
def delete_session(thread_id: ThreadId, request: Request):
    sessions = request.app.state.chat_sessions
    user_id = request.state.user_id
    with sessions.turn_lock(user_id, thread_id):
        if not sessions.delete(user_id, thread_id):
            raise HTTPException(404, '找不到此会话。')
    return Response(status_code=204)
