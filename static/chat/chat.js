const byId = (id) => document.getElementById(id);
const login = byId("login-screen");
const workspace = byId("workspace");
const sessionList = byId("sessions");
const messages = byId("messages");
const composer = byId("composer");
const input = byId("message-input");
const confirmation = byId("confirmation");
const loginError = byId("login-error");
const chatError = byId("chat-error");
const menu = byId("toggle-sidebar");
const dateFormat = new Intl.DateTimeFormat("zh-CN", {
  month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit",
});

// token 保存在当前标签页。会话历史由后端读取并写入 current。
let token = sessionStorage.getItem("travel-chat-token");
let current = null;
let sessions = [];
let busy = false;

function errorText(element, text = "") {
  element.textContent = text;
  element.hidden = !text;
}

function showLogin(error = "") {
  token = null;
  current = null;
  sessions = [];
  sessionStorage.removeItem("travel-chat-token");
  sessionStorage.removeItem("travel-chat-user");
  workspace.hidden = true;
  login.hidden = false;
  messages.replaceChildren();
  sessionList.replaceChildren();
  input.value = "";
  byId("password").value = "";
  errorText(chatError);
  errorText(loginError, error);
}

function showWorkspace() {
  byId("account-name").textContent = sessionStorage.getItem("travel-chat-user") || "";
  login.hidden = true;
  workspace.hidden = false;
}

// 统一附加令牌、发送 JSON 并处理错误。删除成功的 204 响应没有正文。
async function api(path, { method = "GET", body } = {}) {
  const headers = {};
  if (token) headers.Authorization = "Bearer " + token;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch(path, {
    method, headers, cache: "no-store",
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (response.status === 204) return null;

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (response.status === 401 && path !== "/api/login/") {
      showLogin("登录已失效，请重新登录。");
    }
    throw new Error(typeof data.detail === "string" ? data.detail : "请求失败，请稍后再试。");
  }
  return data;
}

function setBusy(value) {
  busy = value;
  for (const id of ["login-button", "new-session", "delete-session", "send-message", "confirm-action", "logout"]) {
    byId(id).disabled = value;
  }
  input.disabled = value;
  sessionList.querySelectorAll("button").forEach((button) => { button.disabled = value; });
  composer.setAttribute("aria-busy", String(value));
}

// 用 busy 防止重复操作，并在成功或失败后恢复控件。
async function run(action) {
  if (busy) return;
  setBusy(true);
  errorText(chatError);
  errorText(loginError);
  try {
    await action();
  } catch (error) {
    const target = login.hidden ? chatError : loginError;
    if (target.hidden) errorText(target, error.message);
  } finally {
    setBusy(false);
  }
}

function closeSidebar() {
  workspace.classList.remove("sidebar-open");
  menu.setAttribute("aria-expanded", "false");
}

function sessionPath(threadId) {
  return "/api/sessions/" + encodeURIComponent(threadId) + "/";
}

// 侧栏只绘制摘要，点开一项时才请求这一段会话的历史。
function renderSessions() {
  sessionList.replaceChildren();
  if (!sessions.length) {
    const empty = document.createElement("p");
    empty.textContent = "暂无历史会话";
    sessionList.append(empty);
  }

  for (const session of sessions) {
    const button = document.createElement("button");
    button.className = "session";
    button.type = "button";
    button.disabled = busy;
    if (current?.thread_id === session.thread_id) button.setAttribute("aria-current", "true");
    const title = document.createElement("strong");
    title.textContent = session.title;
    const time = document.createElement("time");
    time.dateTime = session.updated_at;
    time.textContent = dateFormat.format(new Date(session.updated_at));
    button.append(title, time);
    button.addEventListener("click", () => run(() => openSession(session.thread_id)));
    sessionList.append(button);
  }
}

// 根据当前会话详情重绘消息和确认按钮，正文按纯文本插入。
function renderConversation() {
  byId("conversation-title").textContent = current?.title || "旅行会话";
  byId("delete-session").hidden = !current;
  composer.hidden = !current;
  confirmation.hidden = !current?.confirmation_required;
  messages.replaceChildren();

  if (!current?.messages.length) {
    const empty = document.createElement("div");
    empty.className = "empty";
    const title = document.createElement("h2");
    title.textContent = current ? "开启这段会话" : "还没有会话";
    const text = document.createElement("p");
    text.textContent = current ? "可以从查航班或酒店开始。" : "点「新建会话」开始聊天。";
    empty.append(title, text);
    messages.append(empty);
    return;
  }

  for (const message of current.messages) {
    const article = document.createElement("article");
    article.className = "message " + message.role;
    const author = document.createElement("h2");
    author.textContent = message.role === "user" ? "你" : "旅行助手";
    const content = document.createElement("p");
    content.textContent = message.content;
    article.append(author, content);
    messages.append(article);
  }
  messages.scrollTop = messages.scrollHeight;
}

async function loadSessions() {
  sessions = await api("/api/sessions/");
  renderSessions();
}

async function openSession(threadId) {
  current = await api(sessionPath(threadId));
  input.value = "";
  closeSidebar();
  renderSessions();
  renderConversation();
}

async function openLatest() {
  await loadSessions();
  if (sessions.length) {
    await openSession(sessions[0].thread_id);
  } else {
    current = null;
    renderConversation();
  }
}

async function send(text) {
  if (!current || !text) return;
  const threadId = current.thread_id;
  byId("send-message").textContent = "处理中…";
  try {
    await api(sessionPath(threadId) + "messages/", {
      method: "POST", body: { user_input: text },
    });
    // 发完消息后重新读取服务端保存的历史，再刷新侧栏摘要。
    await openSession(threadId);
    await loadSessions();
  } finally {
    byId("send-message").textContent = "发送";
  }
}

// 登录成功后保存 JWT，并加载当前账号的会话列表。
byId("login-form").addEventListener("submit", (event) => {
  event.preventDefault();
  run(async () => {
    const credentials = Object.fromEntries(new FormData(byId("login-form")));
    const result = await api("/api/login/", { method: "POST", body: credentials });
    token = result.token;
    sessionStorage.setItem("travel-chat-token", token);
    sessionStorage.setItem("travel-chat-user", result.username);
    byId("password").value = "";
    showWorkspace();
    await openLatest();
  });
});

// 先创建空会话，再用返回的编号打开它。
byId("new-session").addEventListener("click", async () => {
  await run(async () => {
    const session = await api("/api/sessions/", { method: "POST" });
    await openSession(session.thread_id);
    await loadSessions();
  });
  input.focus();
});

// 服务端删除成功后才清掉当前会话并重新加载列表。
byId("delete-session").addEventListener("click", () => run(async () => {
  if (!current || !window.confirm("删除这段会话及其历史记录？")) return;
  await api(sessionPath(current.thread_id), { method: "DELETE" });
  current = null;
  renderConversation();
  await openLatest();
}));

composer.addEventListener("submit", (event) => {
  event.preventDefault();
  run(() => send(input.value.trim()));
});
// 确认按钮走同一个发送接口，后端把 y 当作恢复指令。
byId("confirm-action").addEventListener("click", () => run(() => send("y")));
byId("logout").addEventListener("click", () => showLogin());
menu.addEventListener("click", () => {
  const expanded = workspace.classList.toggle("sidebar-open");
  menu.setAttribute("aria-expanded", String(expanded));
});

if (token) {
  showWorkspace();
  run(openLatest);
}
