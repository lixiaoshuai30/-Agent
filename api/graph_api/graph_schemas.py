from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, StringConstraints


# Annotated 为字符串附加 Pydantic 校验规则。ThreadId 也用在 URL 参数上。
ThreadId = Annotated[str, StringConstraints(
    min_length=1, max_length=128, pattern=r'^[A-Za-z0-9][A-Za-z0-9._-]*$',
)]
# 先清除首尾空白，再检查输入长度。
UserInput = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8000)]


# /api/graph/ 继续接收原来的 config.configurable 嵌套结构。
class GrapConfigurableSchema(BaseModel):
    passenger_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)] | None = None
    thread_id: ThreadId | None = None


class GraphConfigSchema(BaseModel):
    configurable: GrapConfigurableSchema | None = None


# 会话发送接口只从正文接收用户输入，会话编号由 URL 提供。
class ChatInput(BaseModel):
    user_input: UserInput


# 继承必填的 user_input，再给原工作流入口增加可选配置。
class BaseGraphSchema(ChatInput):
    config: GraphConfigSchema | None = None


# 发送接口返回本轮回答、会话编号和待确认状态。
class GraphRspSchema(BaseModel):
    assistant: str
    thread_id: ThreadId
    confirmation_required: bool


# 侧栏列表和创建会话接口使用摘要，只提供编号、标题和时间。
class ChatSessionSummary(BaseModel):
    thread_id: ThreadId
    title: str
    created_at: datetime
    updated_at: datetime


# visible_message 将图中的消息转换为这里定义的角色和文本。
class ChatMessage(BaseModel):
    role: Literal['user', 'assistant']
    content: str


# 在会话摘要上追加历史消息和当前待确认状态。
class ChatSessionDetail(ChatSessionSummary):
    messages: list[ChatMessage]
    confirmation_required: bool
