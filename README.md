# Travel Agent · 支持中断恢复的多智能体旅行助手

**Python · FastAPI · LangGraph · LangChain · Pydantic · SQLite · MySQL**

用户可以在同一段对话中查询航班、酒店、租车和景点，也可以查阅退改政策。预订酒店时，助手会在写入数据库前停下，等待用户确认。**即使此时重启 FastAPI，用户重新登录、打开原会话，仍能继续这次预订。**

[查看工作流](graph_chat/finally_graph.py) · [会话与恢复实现](api/graph_api/graph_views.py) · [自动化测试](tests/test_chat_sessions.py) · [运行指南](docs/运行与使用.md)

## 从一次酒店预订看工作流

以下场景使用仓库提供的虚构数据。模型决定调用哪些工具，工作流控制执行顺序和写入时机。

| 用户操作 | 服务端行为 | 可验证的结果 |
|---|---|---|
| “查一下巴塞尔有哪些酒店，先别预订。” | 主助手将任务交给酒店助手，调用 `search_hotels` | 返回候选酒店，数据库中的预订状态不变 |
| “帮我预订 Demo Riverside Hotel。” | 酒店助手发出 `book_hotel` 请求，LangGraph 在写入节点前暂停 | API 返回 `confirmation_required: true`，此时尚未写入 |
| 重启服务，重新打开原会话 | 根据登录账号和会话编号读取 SQLite 检查点 | 页面恢复历史对话，并显示确认按钮 |
| 点击确认 | 后端检查待执行节点，从检查点继续运行 | 预订成功后，酒店的 `booked` 从 `0` 变为 `1` |
| 操作结束后再次发送 `y` | 后端检查当前是否仍有待确认操作 | 没有待确认操作时返回 HTTP 409 |

[复现步骤与验证 SQL](docs/运行与使用.md#酒店交互示例) · [会话恢复与重复确认测试](tests/test_chat_sessions.py)

## 架构与任务编排

```mermaid
flowchart TD
    UI["聊天页面 / Swagger"] --> API["FastAPI · JWT 鉴权与会话管理"]
    API --> DB[("MySQL · 用户账号")]
    API --> G["LangGraph · 加载旅客信息与当前助手"]
    API --> CP[("SQLite · 会话目录与检查点")]
    G <--> CP
    G --> P["主助手"]
    G -->|续接当前任务| A["专业助手 · 航班 / 酒店 / 租车 / 景点"]
    P -->|委派| A
    A -->|退出当前任务| P
    P <-->|查询政策| R["FAQ 向量检索"]
    A -->|只读| T["查询工具"]
    A -->|写入| H{"等待用户确认"}
    H -->|确认后恢复| W["预订 / 修改 / 取消工具"]
    T --> B[("SQLite · 旅行演示数据")]
    W --> B
    T -->|工具结果| A
    W -->|工具结果| A
```

### 多助手如何协作

主助手和四个专业助手运行在同一个 `StateGraph` 中，共享消息历史。每个助手有自己的系统提示词和工具集合。模型通过 `bind_tools()` 获取工具描述和参数结构，LangGraph 根据返回的 `tool_calls` 选择下一步。

| 模型的输出 | 工作流如何处理 | 源码 |
|---|---|---|
| 委派请求，如 `ToHotelBookingAssistant` | 条件边选择酒店入口，更新 `dialog_state` 对话栈 | [路由](graph_chat/finally_graph.py) · [入口节点](graph_chat/entry_node.py) |
| 业务工具调用，如 `search_hotels` | `ToolNode` 执行查询，将结果作为 `ToolMessage` 写入历史，交回助手生成回复或继续调用工具 | [助手与工具绑定](graph_chat/agent_assistant.py) · [酒店查询](tools/hotels_tools.py) |
| `CompleteOrEscalate` | `leave_skill` 弹出当前助手，将控制权交回主助手 | [结构化参数](graph_chat/base_data_model.py) · [分支与退出逻辑](graph_chat/build_child_graph.py) |
| 普通文本回复 | 结束本轮执行，保留当前助手。用户下一轮可以直接说“预订第一家” | [状态定义与合并规则](graph_chat/state.py) |

### 政策问答如何使用 RAG

例如用户问“取消预订有哪些规定？只解释政策，不要替我取消”。主助手可调用 [`lookup_policy`](tools/retriever_vector.py) 检索 [本地政策文档](order_faq.md)。

1. **建立索引**：启动时按 Markdown 标题切分文本，用 DashScope Embeddings 生成向量，存入内存中的 NumPy 矩阵。
2. **检索**：对问题做向量化，按点积得分选取前两个片段，将原文拼接后返回。
3. **生成**：工具结果作为独立的 `ToolMessage` 加入 `state["messages"]`。[主助手](graph_chat/assistant.py) 再次调用模型，根据问题和检索结果组织回答。

政策文本走语义检索，具体航班、酒店和预订状态由 SQL 工具查询。当前检索器启动时重建索引，尚未强制输出来源引用或评测召回率。

## 工程改造重点 · 从内存对话到可恢复会话

[会话管理改造记录](https://github.com/lixiaoshuai30/-Agent/commit/c782ddbae2a3582bae8db9e3569720eda495b622) 将 FastAPI 入口的内存检查点替换为 `SqliteSaver`，增加会话 API、聊天页面和回归测试。这里需要分别解决两个问题：用户能找到哪段对话，以及工作流上次执行到了哪里。

| 设计问题 | 实现 |
|---|---|
| 如何管理多段聊天？ | [会话目录](db/chat_sessions.py) 用 `chat_sessions` 保存标题、旅客编号和时间，按最近更新时间排序。首条消息生成标题。 |
| 两个账号使用相同会话编号怎么办？ | [鉴权中间件](utils/middlewares.py) 从 JWT 提取用户 ID。目录按 `(user_id, thread_id)` 查询，图使用 `user_id:thread_id` 作为内部检查点键。 |
| 如何恢复待确认操作？ | [启动逻辑](main.py) 在应用生命周期内复用已编译的图。[消息接口](api/graph_api/graph_views.py) 比对 `snapshot.next` 和 `interrupt_before` 节点，确认后以相同配置调用 `graph.stream(None, config, ...)`。 |
| 页面需要展示哪些历史？ | `visible_message()` 筛选用户消息和普通助手回复。工作流保留工具请求和结果，页面只展示可读对话。 |
| 发送消息时同时删除会话怎么办？ | 单进程内使用分组锁串行处理同一会话的发送和删除。删除时在同一 SQLite 事务中清理 `chat_sessions`、`checkpoints` 和 `writes`。 |

[网页交互](static/chat/chat.js) · [请求与响应模型](api/graph_api/graph_schemas.py) · [会话实现详解](docs/chat_sessions.md)

### 会话 API

登录后携带 `Authorization: Bearer <token>`。页面通过以下接口完成会话管理。

| 方法 | 路径 | 用途 |
|---|---|---|
| POST | `/api/sessions/` | 新建空会话，首条消息到达时运行工作流 |
| GET | `/api/sessions/` | 列出当前账号的会话 |
| GET | `/api/sessions/{thread_id}/` | 加载历史消息和待确认状态 |
| POST | `/api/sessions/{thread_id}/messages/` | 发送消息，或提交 `{"user_input":"y"}` 确认 |
| DELETE | `/api/sessions/{thread_id}/` | 删除会话及对应的检查点 |

保留 `POST /api/graph/` 作为直接调用入口。只提交 `{"user_input":"查询巴塞尔的酒店"}` 即可新建会话并获得 `thread_id`。

## 本地运行

推荐 Python 3.12。在项目根目录、已激活的虚拟环境中执行以下命令。另行安装检索器依赖的 `dashscope`。

```powershell
python -m pip install -r requirements.txt
python -m pip install dashscope
```

按[环境配置说明](docs/运行与使用.md#模型配置)设置 `OPENAI_API_KEY` 和 `DASHSCOPE_API_KEY`。当前聊天模型使用阿里云 OpenAI 兼容接口，启动时需要访问向量模型服务。联网搜索的 Tavily 配置另见运行指南。

已有 `travel_new.sqlite` 可直接使用。全新克隆且没有业务库时，可运行 `python scripts/create_demo_db.py` 生成虚构数据。

**完整体验 · FastAPI 聊天页面**

准备 MySQL 数据库，并在本地配置与 [开发配置](config/development.yml) 匹配的连接。首次运行可用 SQLAlchemy 创建账号表，然后启动服务。

```powershell
python -c "from db import engine; from db.system_mgt.models import UserModel; UserModel.__table__.create(bind=engine, checkfirst=True)"
python main.py
```

在 [Swagger](http://127.0.0.1:8000/docs) 通过 `POST /api/register/` 注册，随后打开[聊天页面](http://127.0.0.1:8000/static/chat/index.html)登录。重启恢复时需沿用同一个会话库，默认文件为 `chat_checkpoints.sqlite`，可通过 `CHAT_DB_PATH` 指定路径。

**快速体验 · Gradio**

运行 `python -m graph_chat.graph_gradio`，打开 [Gradio](http://127.0.0.1:7860)。此入口使用固定演示旅客和 `MemorySaver`，无需 MySQL，重启后会话清空。

## 自动化验证

```powershell
python -m unittest discover -s tests -p "test_*.py" -v
```

| 测试集 | 用例 | 验证范围 |
|---|---:|---|
| [会话 API](tests/test_chat_sessions.py) | 4 | FastAPI TestClient + 临时 SQLite + 可预测的 LangGraph 测试图。覆盖重启续聊、确认恢复、重复确认、账号隔离、匿名访问限制和删除清理 |
| [演示数据库](tests/test_demo_database.py) | 5 | 旅客与航班关联查询、数据完整性、日期兼容性、已有文件保护和失败清理 |

会话测试使用真实的 SQLite 检查点，替换了依赖外部模型的业务图。9 项测试不衡量模型选工具的准确率或 RAG 回答质量。[GitHub Actions](.github/workflows/demo-data.yml) 在 Windows 和 Linux 上运行演示数据库测试。

## 使用边界

本项目使用本地演示数据，未连接真实供应商、支付或出票服务。账号之间的聊天记录已隔离，业务旅客身份仍使用示例配置。酒店预订使用资源表的 `booked` 字段，尚无独立订单和分时库存。机票取消等已知问题见[测试与限制](docs/测试与限制.md)。
