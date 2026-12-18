# Travel Agent · 多智能体旅行助手

**Python · FastAPI · LangGraph · LangChain · Pydantic · SQLite · MySQL**

“我的航班什么时候到？帮我找一家当地的酒店，再看看附近有哪些景点。”

Travel Agent 将一段旅行对话拆成可执行的业务任务。主助手读取旅客行程，按需检索政策或委派任务。航班、酒店、租车和景点助手调用各自的业务工具，用户可以追问、切换任务，也可以稍后再确认预订。

| 核心能力 | 设计与实现 |
|---|---|
| 多智能体编排 · Multi-Agent | 1 个主助手和 4 个专业助手共享 LangGraph 状态，通过条件边和对话栈完成任务交接与多轮追问 |
| 工具调用 · Function Calling | 4 个业务模块定义 16 个工具函数，覆盖行程读取、资源查询和预订管理。模型生成结构化参数，工具执行结果回到对话上下文 |
| 检索增强生成 · RAG | 主助手按需检索政策文档，使用 DashScope 向量模型与 NumPy 召回相关条款，结合原文回答 |
| 人工确认 · Human-in-the-loop | 查询直接执行，4 类业务写入节点统一设置断点，确认后恢复待执行任务 |
| 会话服务 · FastAPI | JWT 鉴权、按账号管理多段会话、SQLite 检查点持久化。服务重启后可继续对话和待确认任务 |

[工作流定义](graph_chat/finally_graph.py) · [业务工具](tools/) · [政策检索](tools/retriever_vector.py) · [会话服务](api/graph_api/graph_views.py) · [自动化测试](tests/) · [运行指南](docs/运行与使用.md) · [项目提交历史](https://github.com/lixiaoshuai30/-Agent/commits/main/)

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
    G -->|新任务| P["主助手"]
    P <-->|航班查询| F["航班工具"]
    F --> B[("SQLite · 旅行演示数据")]
    G -->|续接当前任务| A["专业助手 · 航班 / 酒店 / 租车 / 景点"]
    P -->|委派| A
    A -->|退出当前任务| P
    P <-->|查询政策| R["FAQ 向量检索"]
    A -->|只读| T["查询工具"]
    A -->|写入| H{"等待用户确认"}
    H -->|确认后恢复| W["预订 / 修改 / 取消工具"]
    T --> B
    W --> B
    T -->|工具结果| A
    W -->|工具结果| A
```

### 多助手路由与上下文管理

每次收到普通消息，`fetch_user_info` 先读取当前旅客的机票、航班和座位信息。随后，条件边根据 `dialog_state` 决定交给主助手，还是继续上一轮的专业任务。

[共享状态](graph_chat/state.py) 将三类信息分开管理。以用户刚查完酒店，接着说“先不订了，帮我看看租车”为例：

- `messages` 通过 `add_messages` 合并用户消息、模型回复和工具结果。助手能看到上一轮查到了哪些酒店，也能读到用户改变了意图。
- `user_info` 单独保存旅客行程。[提示模板](graph_chat/assistant.py) 将航班信息和历史消息分别放入模型输入。
- `dialog_state` 记录当前助手。酒店助手可通过 `CompleteOrEscalate` 退出，主助手读取已有消息后，再决定是否转交租车助手。整个交接可以在一次用户请求内完成。

各角色使用独立的 `ChatPromptTemplate` 和工具集合。`bind_tools()` 向模型提供工具描述与参数结构，LangGraph 根据模型的输出选择下一步。

| 模型的输出 | 工作流如何处理 | 源码 |
|---|---|---|
| 委派请求，如 `ToHotelBookingAssistant` | 条件边选择酒店入口，更新 `dialog_state` 对话栈 | [路由](graph_chat/finally_graph.py) · [入口节点](graph_chat/entry_node.py) |
| 业务工具调用，如 `search_hotels` | `ToolNode` 执行查询，将结果作为 `ToolMessage` 写入历史，交回助手生成回复或继续调用工具 | [助手与工具绑定](graph_chat/agent_assistant.py) · [酒店查询](tools/hotels_tools.py) |
| `CompleteOrEscalate` | `leave_skill` 弹出当前助手，将控制权交回主助手 | [结构化参数](graph_chat/base_data_model.py) · [分支与退出逻辑](graph_chat/build_child_graph.py) |
| 普通文本回复 | 结束本轮执行，保留当前助手。用户下一轮可以直接说“预订第一家” | [状态定义与合并规则](graph_chat/state.py) |

### 业务工具与执行反馈

| 业务模块 | 查询与数据处理 | 需要确认的操作 |
|---|---|---|
| [航班](tools/flights_tools.py) | 关联机票、航班和登机牌，按机场与时间范围搜索航班 | 改签、退票（退票有已知限制） |
| [酒店](tools/hotels_tools.py) | 按城市或酒店名称查询 | 预订、修改入住日期、取消 |
| [租车](tools/car_tools.py) | 查询租车服务和车辆记录 | 预订、修改租期、取消 |
| [景点](tools/trip_tools.py) | 按地点、名称和关键词检索活动介绍 | 预订、更新活动详情、取消 |

一次用户请求可以触发多次模型推理。例如查询酒店时，模型先生成工具名和参数，`ToolNode` 执行 SQL 查询，助手读取返回的酒店列表后再组织回答。

```text
HumanMessage  “巴塞尔有哪些酒店？”
AIMessage     tool_calls = [search_hotels(location="Basel")]  ← 调用示意
ToolMessage   查询结果，包含酒店 ID、名称、位置和价格档次
AIMessage     根据候选酒店回答，或继续询问用户偏好
```

[工具异常处理](tools/tools_handler.py) 使用 `with_fallbacks()`。触发回退时，处理函数通过 `tool_call_id` 将错误信息关联到对应请求，让助手能根据失败原因修正参数或向用户追问。

### 政策问答与 RAG 检索

例如用户问“取消预订有哪些规定？只解释政策，不要替我取消”。主助手可调用 [`lookup_policy`](tools/retriever_vector.py) 检索 [本地政策文档](order_faq.md)。

1. **建立索引**：启动时按 Markdown 标题切分文本，用 DashScope Embeddings 生成向量，存入内存中的 NumPy 矩阵。
2. **检索**：对问题做向量化，按点积得分选取前两个片段，将原文拼接后返回。
3. **生成**：工具结果作为独立的 `ToolMessage` 加入 `state["messages"]`。[主助手](graph_chat/assistant.py) 再次调用模型，根据问题和检索结果组织回答。

政策文本走语义检索，具体航班、酒店和预订状态由 SQL 工具查询。当前检索器启动时重建索引，尚未强制输出来源引用或评测召回率。

## 多会话管理与工作流恢复

FastAPI 使用会话目录管理用户能打开的对话，LangGraph 通过 `SqliteSaver` 保存每段对话的执行状态。用户重新登录后，页面先加载会话列表；打开其中一项时，服务端读取对应检查点，返回历史消息和待确认状态。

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

也可以通过 `POST /api/graph/` 直接发起对话。只提交 `{"user_input":"查询巴塞尔的酒店"}` 即可新建会话并获得 `thread_id`。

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

会话测试通过真实的 SQLite 检查点验证状态恢复，无需调用外部模型。9 项测试覆盖接口行为和数据完整性，模型选工具的准确率与 RAG 回答质量仍需单独评测。[GitHub Actions](.github/workflows/demo-data.yml) 在 Windows 和 Linux 上运行演示数据库测试。

## 使用边界

本项目使用本地演示数据，未连接真实供应商、支付或出票服务。账号之间的聊天记录已隔离，业务旅客身份仍使用示例配置。酒店预订使用资源表的 `booked` 字段，尚无独立订单和分时库存。机票取消等已知问题见[测试与限制](docs/测试与限制.md)。
