# FastAPI 会话功能源码教程

这个功能把你原来在 Swagger 里手动填写的 `thread_id`，变成网页上可以点选的一段对话。你每次发送消息，后端都会用这个编号找到之前的图状态。状态写在 SQLite 文件里，所以关掉 FastAPI 再启动，网页还能读回历史并继续聊天。

在 PyCharm 终端运行 `python main.py`，打开 [聊天页面](http://127.0.0.1:8000/static/chat/index.html)，用已有账号登录。点击「新建会话」，发送「巴塞尔有哪些酒店？」，再新建一个会话。侧栏会出现两个项目。点回第一个，就能看到刚才的问题和回答。默认会话库是项目根目录里的 `chat_checkpoints.sqlite`。

建议边读边在 PyCharm 用 `Ctrl+F` 搜章节里出现的函数名。代码片段用于定位，较长的函数按执行顺序拆开解释。

## 先认清四种数据

| 名称 | 示例 | 它在哪儿用 |
| --- | --- | --- |
| 登录账号 ID | `7` | 现有 MySQL 用户表里的主键。登录后由服务端从已验证的 JWT 取出。 |
| 对外会话编号 `thread_id` | `abc`，实际网页生成 UUID | 浏览器请求里使用的编号。同一个账号可以有很多个。 |
| LangGraph 内部线程编号 | `7:abc` | SQLite 检查点用的键。同一个账号、同一段会话每次算出的键都一样。 |
| `passenger_id` | `3442 587242` | 旅行工具查机票用的旅客编号。新网页使用现有演示旅客，Swagger 入口创建会话时仍可指定示例旅客。 |

假设你登录的是账号 `7`，你有 `abc` 和 `def` 两个会话，那么图里有 `7:abc` 和 `7:def` 两个查找键。重新打开 `abc` 时，网页仍然传 `abc`，后端仍然算出 `7:abc`。这就是重启以后还能接上对话的原因。

| 数据库 | 这次操作会接触哪些数据 |
| --- | --- |
| MySQL 用户库 | 登录时查账号并验证密码。 |
| `chat_checkpoints.sqlite` | 存会话列表和 LangGraph 检查点。 |
| `travel_new.sqlite` | 原有航班、酒店等业务工具查询或写入。 |

## 1  main.py

**原版**在 `Server.__init__()` 创建 FastAPI 应用，挂载静态文件，再由 `Server.run()` 注册路由、中间件并启动 Uvicorn。工作流以前在别的文件导入时直接创建。

**这次**加入 `chat_lifespan()`，把会话连接和工作流的生命周期交给 FastAPI。查看 `@asynccontextmanager`、`yield` 和 `finally` 这三处。[main.py](../main.py)

```python
@asynccontextmanager
async def chat_lifespan(app: FastAPI):
    from graph_chat.finally_graph import compile_graph

    path = Path(os.environ.get('CHAT_DB_PATH', PROJECT_ROOT / 'chat_checkpoints.sqlite'))
    sessions = ChatSessions(path)
    try:
        app.state.chat_sessions = sessions
        app.state.chat_graph = compile_graph(sessions.checkpointer)
        yield
    finally:
        sessions.close()
```

- `Path(__file__).resolve().parent` 得到 `main.py` 所在目录。默认的数据库和静态文件目录都以它为基准。`os.environ.get()` 优先读 `CHAT_DB_PATH`，没设置就使用默认路径。
- `ChatSessions(path)` 打开 SQLite 连接并准备表。`sessions.checkpointer` 是这一连接上的 LangGraph 保存器。
- `app.state` 是应用级容器。接口通过 `request.app.state.chat_sessions` 和 `request.app.state.chat_graph` 拿到这两个对象。同一个 FastAPI 进程里的请求都从这里取。
- `yield` 之前是启动阶段，`yield` 之后的 `finally` 会在服务关闭时关闭连接。`FastAPI(..., lifespan=chat_lifespan)` 把这个函数接到启动和关闭流程上。
- 静态文件挂载的 URL 前缀是 `/static`。访问 `/static/chat/index.html` 时，FastAPI 返回磁盘上的 `static/chat/index.html`，浏览器再去加载同目录的 CSS 和 JS。

在 `app.state.chat_graph = ...` 打断点。此时 SQLite 已经打开，但浏览器还没有发出第一条聊天请求。

## 2  graph_chat/finally_graph.py

**原版**的末尾先写 `memory = MemorySaver()`，然后用 `builder.compile(checkpointer=memory, ...)` 得到全局 `graph`。一旦进程结束，这个保存器里的状态就随之消失。

**这次**把末尾改成 `compile_graph(checkpointer)`。文件前面的 `builder` 负责定义节点和走法，`compile()` 则把这套定义变成可以执行的图，并接上调用方交进来的保存器。[finally_graph.py](../graph_chat/finally_graph.py)

```python
def compile_graph(checkpointer):
    return builder.compile(
        checkpointer=checkpointer,
        interrupt_before=list(CONFIRMATION_NODES),
    )
```

`checkpointer=checkpointer` 左边是 `compile()` 的参数名，右边是外层函数收到的对象。生产 FastAPI 从 `main.py` 传入 `SqliteSaver`，测试可以传入同类保存器并使用临时文件。`CONFIRMATION_NODES` 列出航班、租车、酒店、活动四个写操作节点。`interrupt_before` 的意思是到这些节点之前先停下来，等用户确认。保存器因此既要能保存聊天消息，也要能保存工作流停在哪一步。

读这一节时，先看文件末尾，再搜 `build_flight_graph` 和 `builder_hotel_graph`。它们描述原来的业务走法，新的保存器让同一套走法可以从磁盘恢复。`7860` 的 Gradio 页面有自己的工作流实例和 `MemorySaver`。

## 3  db/chat_sessions.py

这是新增的会话存储模块。原版没有持久化会话列表。这次把列表信息和 LangGraph 检查点放到同一个 SQLite 文件里，删除时才能把相关记录放进同一次事务。[chat_sessions.py](../db/chat_sessions.py)

### 构造方法 __init__()

```python
self.connection = sqlite3.connect(path, check_same_thread=False)
self.connection.row_factory = sqlite3.Row
self.checkpointer = SqliteSaver(self.connection)
```

`self` 就是当前这个 `ChatSessions` 对象。`sqlite3.connect()` 打开文件，文件不存在时可以创建。FastAPI 的同步路由可能在不同线程执行，`check_same_thread=False` 允许这些线程使用同一连接，后续代码用锁控制访问顺序。`row_factory` 使结果行可以写成 `row['title']`，并可通过 `dict(row)` 转成字典。`SqliteSaver(self.connection)` 表明 LangGraph 和会话管理代码使用同一连接。

`self.checkpointer.setup()` 准备 LangGraph 自己的两张表。接着 `CREATE TABLE IF NOT EXISTS` 准备应用的会话表，已有表时可直接继续使用。`CREATE INDEX ... (user_id, updated_at DESC)` 对应侧栏按账号筛选并优先显示最近会话的查询。

| 表 | 一条记录代表什么 |
| --- | --- |
| `chat_sessions` | 一段会话的列表信息，包括账号 ID、对外编号、旅客编号、标题和时间。 |
| `checkpoints` | LangGraph 在一个运行阶段保存的状态快照。一段会话可以有多条。 |
| `writes` | LangGraph 执行节点时暂存的写入信息，帮助恢复图的执行。 |

`PRIMARY KEY (user_id, thread_id)` 表示这两个字段的组合要唯一。例如 `(7, 'abc')` 和 `(8, 'abc')` 可以各有一条。初始化失败会关闭连接并重新抛出异常。正常关闭由 `main.py` 调用 `close()`。

### create() list() get() 和 record_turn()

- `create()` 把账号、会话编号、旅客编号和 UTC 时间插入表中。`RETURNING *` 把刚插入的行交回 Python。新会话的标题列先是 `NULL`，响应给网页的显示标题是「新会话」。
- `list()` 用 `WHERE user_id = ?` 只取当前账号的会话，再按 `updated_at DESC` 从最近到最早排序。`COALESCE(title, ?)` 在标题为空时返回「新会话」。
- `get()` 同时按账号和会话编号查一行。`fetchone()` 取不到行时返回 `None`，上层据此决定是否返回 `404`。
- `record_turn()` 更新 `updated_at`。`' '.join(question.split())[:60]` 先整理空白，再取最多 60 个字符。更新表达式 `COALESCE(title, ?)` 优先保留已经有的标题，所以成功处理的首条普通消息决定标题，后续追问只更新时间。确认用的 `y` 不会成为标题。

SQL 里的 `?` 是参数位置。例如 `execute(sql, (user_id, thread_id))` 把两个值分别绑定到两个问号。`(user_id,)` 最后的逗号表示它是只有一项的元组。

### 两把锁和 delete()

`turn_lock()` 给同一会话的发送、读取详情和删除安排顺序。这样在同一个 FastAPI 进程中，删除会等正在执行的同一会话请求结束。数据库方法里的 `self.checkpointer.lock` 管的是共享连接，避免会话管理 SQL 和保存器的 SQL 同时使用它。前者保护一整个业务操作，后者保护每次访问连接。

删除先执行 `DELETE FROM chat_sessions WHERE user_id = ? AND thread_id = ?`，读 `rowcount` 判断是否真的删到行。删到时才用 `checkpoint_id()` 算出的内部键继续清理 `writes` 和 `checkpoints`。这三条语句都位于 `with self.connection:` 里面，正常退出时提交，出错时回滚。`with` 在这里管理事务，关闭连接由 `close()` 负责。已写入旅行库的预订需要使用对应业务的取消流程。

## 4  api/graph_api/graph_schemas.py

这个文件定义接口输入和输出的形状。原版把 `str(uuid.uuid4())` 放在类字段的默认表达式里，Python 导入模块时求值一次，后续省略编号会重复拿到同一个值。原版的 `config` 也可以为空，处理函数却直接访问它。

这次字段默认值改为 `None`，把生成编号的时机交给接口，并让 Pydantic 先检查消息和编号。[graph_schemas.py](../api/graph_api/graph_schemas.py)

```python
class ChatInput(BaseModel):
    user_input: UserInput

class BaseGraphSchema(ChatInput):
    config: GraphConfigSchema | None = None
```

`class BaseGraphSchema(ChatInput)` 表示继承，子类复用 `user_input` 并增加 `config`。网页发送消息时用 `ChatInput`，原有 `/api/graph/` 用 `BaseGraphSchema`。`| None` 表示允许为空，`= None` 表示省略时使用空值。

- `UserInput` 是带约束的字符串。`strip_whitespace=True` 先去掉首尾空白，然后要求长度在 1 到 8000 之间。发空格或不发 `user_input` 会在进工作流之前得到 `422`。
- `ThreadId` 限制编号长度和字符。首字符要是字母或数字，后面还可以用点、下划线和短横线。网页生成的 UUID 和 Swagger 常用的 `demo-session-001` 都满足。
- `GrapConfigurableSchema` 和 `GraphConfigSchema` 保留旧请求的两层嵌套结构。`passenger_id` 是可选的字符串。已创建的会话使用保存的旅客编号。
- `GraphRspSchema` 给一轮聊天返回 `assistant`、`thread_id` 和 `confirmation_required`。`ChatSessionSummary` 给侧栏返回标题和时间。`ChatSessionDetail` 继承摘要，再加消息列表和确认状态。`ChatMessage` 的 `Literal['user', 'assistant']` 把页面要处理的角色限定为两种。

可以在 Swagger 看请求模型。先给 `/api/graph/` 发 `{"user_input":"你好"}`，记录响应里的编号。再在下一次请求的 `config.configurable.thread_id` 填同一个编号，就能续聊。

## 5  api/graph_api/graph_views.py

这是把浏览器、SQLite 和 LangGraph 接到一起的文件。原版只有 `execute_graph()`，直接把请求的 `config` 转成字典交给图。现在保留这个入口，同时新增会话接口。两种发送入口都调用 `send_message()`。[graph_views.py](../api/graph_api/graph_views.py)

| HTTP 请求 | Python 函数 | 对应动作 |
| --- | --- | --- |
| `GET /api/sessions/` | `list_sessions()` | 登录后载入侧栏。 |
| `POST /api/sessions/` | `create_session()` | 生成 UUID 并新建一条空会话，返回 `201`。 |
| `GET /api/sessions/{thread_id}/` | `get_session()` | 点开会话并查看历史和确认状态。 |
| `POST /api/sessions/{thread_id}/messages/` | `send_session_message()` | 在已有会话中发送或确认。 |
| `DELETE /api/sessions/{thread_id}/` | `delete_session()` | 清理会话，成功返回无正文的 `204`。 |
| `POST /api/graph/` | `execute_graph()` | 保留原来的 Swagger 入口，首次普通消息可创建会话。 |

### 看懂 send_message() 的五个步骤

1. **取对象和账号。** 从 `request.app.state` 取数据库和图，从 `request.state.user_id` 取中间件解析的账号 ID。`question.lower() == 'y'` 用来识别确认。
2. **按账号查会话。** 使用 `sessions.get(user_id, thread_id)`。网页发送到一个不存在的会话时返回 `404`。Swagger 入口传了 `create_if_missing=True`，允许第一条普通消息建会话。已有会话如果传入不同旅客编号，会返回 `409`。
3. **构造图配置。** `graph_config()` 把内部线程编号和该会话的旅客编号装进 `configurable`。例如 `{'configurable': {'thread_id': '7:abc', 'passenger_id': '3442 587242'}}`。
4. **运行工作流。** `before = graph.get_state(config)` 先读取执行前的快照。普通消息使用 `{'messages': ('user', question)}`。确认则先检查 `snapshot.next` 是否指向敏感操作节点，再传 `None` 给 `graph.stream()`，表示从检查点继续执行。没有待确认操作时返回 `409`。`stream()` 返回可迭代事件，`for _ in ...: pass` 会一直消费到结束，驱动图完成本轮。
5. **生成响应。** 再读一次 `graph.get_state()`。如果在等确认，返回提示和 `confirmation_required=True`。否则从后往前找本轮新增的助手文本。`previous_ids` 是运行前消息 ID 的集合，用它防止把上一轮回答当成本轮结果。最后 `record_turn()` 更新时间和标题。

### 为什么打开会话时还能看到消息

`get_session()` 先确认当前账号能查到会话，然后用相同的 `graph_config()` 读图状态。`visible_message()` 把 `HumanMessage` 转为 `user`，把带文本且无工具调用的 `AIMessage` 转为 `assistant`，并从部分结构化内容里提取文本。模型用到的工具消息仍留在检查点里。页面的「确认执行」由 `confirmation_required` 控制。点它发送的 `y` 会恢复图，历史由图中的消息生成，因此这个按钮动作本身不会新增一条普通用户消息。

删除入口也先从 JWT 取账号 ID。`delete_session()` 拿会话锁后调用 `ChatSessions.delete()`。返回 `False` 就是当前账号没有这段会话，返回 `404`。成功则返回 `204`，网页再拉一次列表。

## 6  utils/middlewares.py

中间件在路由函数之前接到 HTTP 请求。**原版**验证 JWT 后从 `sub` 取用户名。**这次**还把现有 JWT 里的数字账号 ID 保存到 `request.state.user_id`，供会话接口使用。[middlewares.py](../utils/middlewares.py)

```python
account_id, username = claims['sub'].split(':', 1)
user_id = int(account_id)
request.state.user_id = user_id
request.state.username = username
```

用虚构的 `'7:alice'` 看这几行。`split(':', 1)` 只拆第一个冒号，左边是 `'7'`，右边是 `'alice'`。`int()` 把字符串变成数字 `7`。随后，`request.state` 把这两个字段附在当前请求上，处理这个请求的路由就能读取。

完整流程先匹配白名单，登录页静态资源和现有登录接口因此可以先访问。其余请求需要 `Authorization: Bearer <token>`。代码检查头部形状，再用 `jwt.decode()` 验证签名、有效期和必需声明。令牌格式不对、失效或账号 ID 无效时返回 `401`。账号 ID 来自验证后的令牌。页面表单没有提交 `user_id` 的输入框。

`request.state` 和 `app.state` 容易混。前者属于一次 HTTP 请求，放的是这次登录身份。后者属于当前 FastAPI 进程，放的是所有请求共同使用的连接和图。

## 7  utils/docs_oauth2.py

这个文件负责 FastAPI 的 OAuth2 依赖，Swagger 的 Authorize 窗口由它关联到已有的 `/api/auth/`。**本次只改了一个调用**。[docs_oauth2.py](../utils/docs_oauth2.py)

```python
# 原版
return super().__call__(request)

# 本次
return await super().__call__(request)
```

`super()` 找到父类 `OAuth2PasswordBearer` 的实现。父类的 `__call__()` 是异步函数，直接调用得到的是一个等待执行的协程。`await` 等它完成，再把取到的值返回。接口测试曾出现「coroutine was never awaited」，对应的是这里少等了一层。

网页调用 `/api/login/` 得到 JWT，再用浏览器的 `fetch()` 带上请求头。Swagger 使用 OAuth2 表单和 `/api/auth/`，两条入口最终都向服务端提交已有格式的 JWT。

## 8  static/chat/index.html

这是新增页面，提供网页的结构。HTML 决定有哪些元素，CSS 决定怎么显示，JavaScript 根据操作修改元素并请求接口。[index.html](../static/chat/index.html)

- `<meta charset="utf-8">` 让浏览器正确读中文，`viewport` 让移动端按设备宽度排版。`<link ... href="chat.css">` 和 `<script defer src="chat.js">` 使用相对路径。`defer` 让脚本等 HTML 解析完成后执行，此时脚本可以找到按钮和表单。
- `login-screen` 内的 `login-form` 包含用户名和密码。`label for="username"` 对应 `id="username"`，点文字也能聚焦输入框。`name="username"` 则决定 `FormData` 中提交的键。`type="password"` 让输入值以掩码显示。
- `workspace` 是登录后的区域，HTML 初始有 `hidden`。登录成功时脚本切换登录区和工作区。左侧 `aside` 放会话按钮和 `nav#sessions`，列表里的每个会话按钮由 JS 根据接口响应生成。
- 右侧 `conversation` 有标题、删除按钮、消息容器和输入表单。`messages` 是空容器，历史消息由 JS 填进去。`composer` 和 `confirmation` 一开始都隐藏，选中会话后脚本根据数据决定显示哪些部分。
- `role="alert"` 标记错误区域，`aria-live="polite"` 让辅助技术可以读到更新的消息。移动端会话按钮用 `aria-controls` 指向侧栏，用 `aria-expanded` 表示展开状态。

读 HTML 时先搜 `id="new-session"`，再到 JS 搜 `byId("new-session")`。用同样的方式可以找到删除、登录和发送的入口。

## 9  static/chat/chat.css

这是新增样式文件，浏览器加载后用它绘制登录页、侧栏、消息和输入框。[chat.css](../static/chat/chat.css)

### 先看选择器

`.sidebar` 对应 HTML 中 `class="sidebar"` 的元素，多个元素可以共用一个类。`:root` 里的 `--accent` 和 `--line` 是可复用的 CSS 变量，例如 `background: var(--accent)` 会使用定义好的主题色。`[hidden]` 匹配带 `hidden` 属性的元素，JS 设置 `element.hidden = true` 后，样式会确保这个区域隐藏。

### 再看布局

`.workspace` 使用 Grid，把桌面划为 `17.5rem` 的侧栏和可伸缩的聊天区。`.conversation` 再划成标题、历史和输入三行。`minmax(0, 1fr)` 允许消息区占据剩余高度，配合 `overflow-y: auto` 在消息过多时让历史区滚动。输入区仍在底部。`.message.user` 把用户气泡放右侧，助手消息按默认布局放左侧。`white-space: pre-wrap` 保留回复里的换行，`overflow-wrap: anywhere` 允许长链接或长字符串折行。

### 手机和状态样式

`@media (max-width: 700px)` 在窄屏生效，把侧栏折叠起来。JS 加上 `sidebar-open` 时，`.workspace.sidebar-open .sidebar` 显示侧栏。`.session[aria-current="true"]` 给当前会话加背景和边框。`button:disabled` 对应请求期间的禁用状态，`:focus-visible` 为键盘操作保留可见的焦点边框。

可以在浏览器按 `F12`，选中一个会话按钮，查看它的类名和 `aria-current`。再缩窄窗口，看哪条 `@media` 规则生效。

## 10  static/chat/chat.js

这是新增页面逻辑，也是按钮背后真正执行代码的文件。刚开始可以只跟 `login-form`、`new-session`、`openSession()` 和 `send()`，再回来读通用的请求和渲染函数。[chat.js](../static/chat/chat.js)

### 页面记住了哪些值

| 变量 | 意思 |
| --- | --- |
| `token` | 当前登录凭据。放在 `sessionStorage`，同一个浏览器标签页刷新后可以继续使用。 |
| `current` | 当前选中的会话详情，含标题、消息和待确认状态。 |
| `sessions` | 侧栏摘要列表。每项只需要标题、编号和时间。 |
| `busy` | 页面是否正在处理一个请求，用来避免当前操作进行时反复点击。 |

`const byId = (id) => document.getElementById(id)` 是箭头函数，给它一个字符串就能拿到对应元素。`let` 允许变量重新赋值，所以切换会话时可以把 `current` 换成新详情。

### 点登录以后

`login-form` 的 `submit` 监听器收到表单事件。`event.preventDefault()` 阻止浏览器按传统方式跳转，`FormData` 读取用户名和密码，`Object.fromEntries()` 把它们变成普通对象。`api("/api/login/", ...)` 发出 JSON 请求。成功后保存响应里的 `token` 和用户名，清空密码输入，显示工作区并执行 `openLatest()`。退出由 `showLogin()` 清除本标签页的登录凭据和页面上的聊天内容。

### api() 和 run() 为什么分成两个函数

`api()` 专门发送 HTTP 请求。`JSON.stringify()` 把 JavaScript 对象变成请求正文。它在已登录时附加 `Authorization`，用 `await fetch(...)` 等响应，再解析 JSON。删除成功是 `204`，没有正文，代码直接返回 `null`。会话接口返回 `401` 时，页面切回登录界面。

`run()` 管一次界面操作。开始时用 `setBusy(true)` 禁用按钮和输入区，捕获失败并把提示写入错误区域，最后在 `finally` 中恢复按钮。这样网络请求报错时，按钮也能恢复。`setBusy()` 还更新输入表单的 `aria-busy`。

### 新建、打开、发送和删除

1. **新建。** 点击 `new-session`，执行 `POST /api/sessions/`。拿到编号后调用 `openSession()` 打开空会话，再调用 `loadSessions()` 更新列表。
2. **打开。** `renderSessions()` 用 `document.createElement("button")` 给每条摘要创建按钮。点击时调用 `openSession(threadId)`，用 `GET` 拉详情，把结果存进 `current`，随后刷新标题、历史、选中样式和确认按钮。
3. **发送。** `composer` 的提交事件取输入框文本并去掉首尾空白，交给 `send()`。请求 URL 带当前会话编号。服务端成功后，`openSession()` 重新拉取权威历史，`loadSessions()` 更新侧栏时间。`confirm-action` 走同一个 `send()`，发送的内容是 `y`。
4. **删除。** 先用 `window.confirm()` 让用户确认，随后发 `DELETE`。收到成功响应才清掉 `current`，调用 `openLatest()` 刷新列表并打开剩余会话中最近的一段。
5. **刷新页面。** 文件末尾如果从 `sessionStorage` 找到令牌，会进入工作区并重新取列表。历史依旧由服务端提供。关闭 FastAPI 再启动后，SQLite 提供的是同一份状态。

`renderConversation()` 对每条消息创建 `article`、角色标题和正文，正文用 `textContent` 设置。这样即使模型输出含有 `<...>`，浏览器也会按文字展示。`current?.messages.length` 使用可选链，没选会话时结果为空，代码可以显示对应的空状态提示。

想把代码和真实操作对上，在开发者工具的 **Network** 中点一次「新建会话」，会看到创建、读取详情、刷新列表三次请求。发消息时再看 URL 中的会话编号是否一致。查看请求时把 JWT 留在本地。

## 11  tests/test_chat_sessions.py

这是新增的回归测试，目标是确认 SQLite 真正保存和清除了状态。它使用真实的 FastAPI 路由、JWT 中间件和 SQLite 检查点，模型部分替换成一个结果可预测的小图。[test_chat_sessions.py](../tests/test_chat_sessions.py)

- `compile_test_graph()` 建两个节点。普通问题走 `reply`，输入「预订」走会暂停的 `confirm`。问「上一句是什么？」时，节点会读取状态中的前一条用户消息，因此能检查重启后的上下文是否还在。
- `setUp()` 给每个测试创建临时目录。`self.addCleanup(directory.cleanup)` 安排测试结束后清理。`client()` 用 `patch.dict()` 暂时把 `CHAT_DB_PATH` 指向临时文件，并在启动时让应用编译测试图。`TestClient` 带着测试 JWT 发送请求。
- `test_chat_resumes_after_app_restart_and_deletion_removes_all_rows` 先创建会话并发送一条问题，然后退出第一个 `with self.client()`。第二个 `with` 创建新的 FastAPI 应用并打开同一文件，用追问验证上下文，再删除会话。最后直接用 SQLite 查三张表的行数，确认确实删了记录。
- `test_waiting_confirmation_survives_restart_and_can_only_be_resumed_once` 让测试图停在确认节点，重启后验证还在等待，确认后再次发送 `y` 得到 `409`。这个用例验证同一个已完成的暂停点无法再恢复。
- `test_legacy_thread_ids_are_scoped_by_login` 让两个测试账号各用同一个对外编号。第二个账号看不到第一个的历史，也不能删除它。各自创建后读到的消息不同。
- `test_page_can_load_before_login_but_session_api_requires_login` 去掉令牌后访问 HTML 和 JS，预期可以加载。访问会话接口预期得到 `401`。

在 PyCharm 终端运行：

```cmd
python -m unittest discover -s tests -p "test_chat_sessions.py" -v
```

这个测试无需真实模型调用，也不会使用你的日常会话文件。

## 12  README.md

原版用 `MemorySaver` 概括会话行为。此次改了「系统架构」之后的说明、「核心实现」的会话行、「快速启动」和「当前限制」。更新后，读者可以从启动说明点进 FastAPI 聊天页面，也能知道 FastAPI 的会话可以持久化，`7860` Gradio 的会话仍依赖内存。[README.md](../README.md)

## 13  docs/运行与使用.md

原版在 `POST /api/graph/` 的示例后只说同一段对话沿用 `thread_id`。这次补上首次请求的行为。省略编号时由服务创建新会话，编号出现在响应里。随后增加网页登录入口和本教程链接。需要用 Swagger 调试时，可以继续参考该文件里的嵌套请求示例。[运行与使用.md](运行与使用.md)

## 14  docs/测试与限制.md

原版把「默认编号被复用」和「省略 config 可能报 500」列为已知缺陷。这两行随 API 调整移除。会话运行边界更新为 FastAPI 可在重启后恢复，回归测试用临时 SQLite 和模拟图，Gradio 使用独立的内存状态。文件里的旅客授权限制仍适用，因为会话归属与机票归属是两个层面。[测试与限制.md](测试与限制.md)

## 15  docs/chat_sessions.md

这是本次新增的学习文档。最初版本集中描述功能和架构，这一版把文件逐一展开，增加了原版与新版的代码对照、Python 和 JavaScript 语法说明、接口清单、断点步骤和数据库核对方法。

## 用一段会话把整个流程串起来

1. **新建并观察。** 用 Debug 启动 `main.py`。在 `graph_views.py` 的 `create_session()` 下断点。网页登录后点「新建会话」，观察 `request.state.user_id` 和传给 `sessions.create()` 的 UUID。
2. **发送并观察。** 在 `send_message()` 的 `config = graph_config(...)` 和 `after = graph.get_state(config)` 下断点。先看 `thread_id`，再看 `config["configurable"]["thread_id"]`，继续运行后查看 `after.values["messages"]`。普通查询时也可以看 `after.next`。
3. **重启再打开。** 关闭 FastAPI，保留 `chat_checkpoints.sqlite`，再启动并打开同一段会话。在 `get_session()` 的 `snapshot = graph.get_state(...)` 停住。核对内部线程编号和 `snapshot.values["messages"]`，然后再发一条追问。
4. **删除并核对。** 在 `ChatSessions.delete()` 里的三个 `DELETE` 处观察。记录当前账号 ID 和会话编号，用下面三条只读查询分别在删除前后核对。删除成功后，目标会话的三个计数都应为 `0`。若会话还没发过消息，后两个计数在删除前也可能是 `0`。

```sql
-- 把 7 和 abc 替换成你在断点里看到的值。
SELECT COUNT(*) FROM chat_sessions WHERE user_id = 7 AND thread_id = 'abc';
SELECT COUNT(*) FROM checkpoints WHERE thread_id = '7:abc';
SELECT COUNT(*) FROM writes WHERE thread_id = '7:abc';
```

先用「新建 → 发一条消息 → 重启 → 打开 → 删除」走完这一遍。接着再看 `y` 的恢复分支，届时你已经能分清普通对话历史、待确认的图状态和旅行数据库里的业务写入。
