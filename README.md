# Travel Agent · 智能旅行助手

基于 **LangGraph、LangChain 和 FastAPI** 的旅行服务 Agent，支持航班、酒店、租车与活动查询，通过工具调用完成本地预订操作，并在写入前等待用户确认。

**任务路由 · 工具调用 · 人工确认 · FAQ 语义检索 · 会话状态**

> 当前为本地演示原型。业务数据使用 SQLite，账号信息使用 MySQL；未接入真实供应商、支付或出票服务。

## 功能

| 模块 | 能力 |
|---|---|
| 航班 | 按机场和时间查询，读取示例旅客机票信息，执行改签流程 |
| 酒店 | 按城市或名称查询，预订、修改日期、取消预订 |
| 租车 | 查询租车服务，预订、修改日期、取消预订 |
| 旅行活动 | 按地点和关键词查询推荐，预订、修改、取消 |
| 政策问答 | 对本地 FAQ 进行向量检索，将相关文本交给助手回答 |
| 人工确认 | 写入工具前中断工作流，收到确认后恢复执行 |
| 用户接口 | 注册、JWT 登录认证、用户查询和资料修改 |

业务操作作用于本地样例数据。机票取消及部分用户管理操作仍有已知缺陷，详见 [测试与限制](docs/测试与限制.md)。

## 系统架构

```mermaid
flowchart TD
    Browser["浏览器"] --> Gradio["Gradio 聊天界面"]
    Browser --> API["FastAPI / Swagger"]
    API --> Login["注册与登录"]
    Login --> MySQL["MySQL：账号数据"]
    API --> JWT["JWT 签名与有效期校验"]
    JWT --> Workflow["LangGraph 工作流"]
    Gradio --> Workflow
    Workflow --> Primary["主助手：请求识别与路由"]
    Primary --> Flights["航班子图"]
    Primary --> Hotels["酒店子图"]
    Primary --> Cars["租车子图"]
    Primary --> Trips["活动子图"]
    Primary --> FAQ["FAQ 语义检索"]
    Primary --> Search["Tavily 搜索工具"]
    Flights --> Read["只读工具"]
    Hotels --> Read
    Cars --> Read
    Trips --> Read
    Flights --> Pause["写入前暂停"]
    Hotels --> Pause
    Cars --> Pause
    Trips --> Pause
    Pause --> Confirm["用户确认"]
    Confirm --> Write["执行写入工具"]
    Read --> SQLite["SQLite：业务数据"]
    Write --> SQLite
    FAQ --> Embeddings["Embedding API + 内存向量"]
    classDef gate fill:#fff3cd,stroke:#b58400,color:#332700
    classDef store fill:#e7f1ff,stroke:#3169a8,color:#13345b
    class Pause,Confirm gate
    class SQLite,MySQL store
```

Gradio 与 API 分别持有工作流实例，共用业务工具与助手定义。Gradio 使用固定示例旅客和进程内存。FastAPI 聊天页面经过 JWT 校验，会话状态保存在本地 SQLite。

## 核心实现

| 设计 | 实现方式 | 代码 |
|---|---|---|
| 多助手路由 | 主助手通过结构化工具调用进入四个业务子图，对话栈维护当前流程 | [主图](graph_chat/finally_graph.py)、[子图](graph_chat/build_child_graph.py) |
| 工具权限分组 | 只读工具与写入工具分组，图编译时为写入节点配置 `interrupt_before` | [业务助手](graph_chat/agent_assistant.py) |
| 工作流恢复 | 使用相同会话配置，在确认后恢复被暂停的图 | [API 入口](api/graph_api/graph_views.py) |
| FAQ 检索 | 按 Markdown 二级标题分块，计算 embedding，以 NumPy 点积排序，返回前两个分块 | [检索器](tools/retriever_vector.py) |
| 会话上下文 | FastAPI 使用 SQLite 检查点和 `thread_id` 恢复上下文，Gradio 使用 `MemorySaver` | [会话实现](docs/chat_sessions.md) |
| 虚构数据集 | 标准库生成小型 SQLite，使用未来日期，拒绝覆盖已有文件 | [数据生成器](scripts/create_demo_db.py) |

各助手复用同一模型配置，通过不同提示词、工具集合与图节点承担业务角色。

## 预订流程

```text
自然语言查询
    → 路由至业务助手
    → 只读工具返回候选资源
    → 提出预订请求
    → 写入节点前暂停
    → 用户输入 y
    → 执行工具并返回结果
```

酒店演示：查询巴塞尔酒店 → 选择 `Demo Riverside Hotel` → 确认预订 → 检查 `booked` 状态变化。完整操作与接口示例见 [运行与使用](docs/运行与使用.md)。

## 快速启动

环境：Python 3.12、有效的模型服务凭证。完整依赖见 [requirements.txt](requirements.txt)。

从已配置依赖和环境变量的项目根目录执行：

```powershell
# 仅在没有已有数据库的干净目录中生成演示数据
python scripts/create_demo_db.py

# 启动聊天界面
python -m graph_chat.graph_gradio
```

默认地址：[Gradio](http://127.0.0.1:7860)。API 服务使用 `python main.py` 启动，接口文档默认位于 [Swagger](http://127.0.0.1:8000/docs)，需要额外配置 MySQL 与用户表。

启动 FastAPI 后，可以打开[会话管理页面](http://127.0.0.1:8000/static/chat/index.html)，用现有账号登录。页面支持新建、续聊和删除。详见[会话功能使用和源码讲解](docs/chat_sessions.md)。

安装、模型配置、数据库说明和 Windows 环境参数见 [运行与使用](docs/运行与使用.md)。

## 测试

```powershell
python -m unittest discover -s tests -p "test_demo_database.py" -v
```

当前提供 5 项演示数据离线测试，覆盖完整性、现有文件保护、失败清理及日期兼容性，本地验证通过。无需模型密钥或 MySQL。

[GitHub Actions](.github/workflows/demo-data.yml) 配置 Windows / Linux 两个平台运行上述检查。该工作流仅覆盖演示数据，应用端到端测试和 Agent 行为评测尚未纳入 CI，远程执行结果以 Actions 页面为准。

## 项目结构

```text
api/             HTTP 接口与请求结构
graph_chat/      助手定义、状态和工作流
tools/           航班、酒店、租车、活动及检索工具
db/              MySQL 模型和数据访问
config/          服务与数据库配置
scripts/         演示数据生成
tests/           离线自动检查
docs/            运行说明与测试边界
```

## 当前限制

- 预订以资源记录上的 `booked` 字段演示，尚无独立用户订单、库存和并发控制。
- Gradio 会话检查点保存在内存中，重启后丢失；Gradio 暂不支持多用户会话隔离。
- API 登录身份与业务旅客 ID 的资源授权绑定尚不完整。
- FAQ 检索尚未加入引用保障与系统性质量评测。

具体缺陷与验证范围见 [测试与限制](docs/测试与限制.md)。


