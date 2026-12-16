const state = {
  page: 1,
  size: 8,
  status: "all",
  priority: "",
  q: "",
  totalPages: 1,
  view: "todos",
  adminTab: "users",
};

const PRIORITY_TEXT = { high: "高", normal: "普通", low: "低" };

const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => Array.from(document.querySelectorAll(selector));

const auth = {
  token: localStorage.getItem("task-token") || "",
  user: null,
};

function hasPerm(perm) {
  if (!auth.user) return false;
  return auth.user.is_superuser || (auth.user.permissions || []).includes(perm);
}

function hasAnyPerm(perms) {
  return perms.some((p) => hasPerm(p));
}

async function api(path, options = {}) {
  const headers = { "Content-Type": "application/json", ...(options.headers || {}) };
  if (auth.token) {
    headers.Authorization = `Bearer ${auth.token}`;
    headers["X-Auth-Token"] = auth.token;
  }
  const response = await fetch(path, { ...options, headers });
  if (response.status === 401 && auth.token) {
    clearAuth();
    showAuth();
    throw new Error("登录已过期，请重新登录");
  }
  if (!response.ok) {
    let detail = `请求失败（${response.status}）`;
    try {
      const data = await response.json();
      if (typeof data.detail === "string") detail = data.detail;
      else if (Array.isArray(data.detail) && data.detail.length) detail = data.detail[0].msg || detail;
    } catch { /* keep default */ }
    throw new Error(detail);
  }
  return response.status === 204 ? null : response.json();
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[char]);
}

function formatTime(value) {
  if (!value) return "";
  return String(value).replace("T", " ").slice(0, 16);
}

function toast(message) {
  const el = $("#toast");
  el.textContent = message;
  el.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { el.hidden = true; }, 2200);
}

/* ---------- 视图切换 ---------- */

const VIEW_TITLES = {
  dashboard: "仪表盘",
  todos: "待办事项",
  assistant: "自然语言助手",
  admin: "系统管理",
};

function availableViews() {
  const views = [];
  views.push("dashboard");
  if (hasPerm("todo:read")) views.push("todos");
  if (hasPerm("chat:use")) views.push("assistant");
  if (hasAnyPerm(["user:manage", "role:manage", "llm:manage"])) views.push("admin");
  return views;
}

function openView(name) {
  const views = availableViews();
  if (!views.includes(name)) name = views[0] || "dashboard";
  state.view = name;
  $$(".view").forEach((v) => (v.hidden = v.id !== `view-${name}`));
  $$(".nav-item").forEach((btn) => btn.classList.toggle("active", btn.dataset.view === name));
  $("#page-title").textContent = VIEW_TITLES[name] || "待办工作台";
  // 进入某个视图时按需加载
  if (name === "assistant" && hasPerm("chat:use")) {
    loadModels();
    loadAllHistory();
  }
  if (name === "dashboard") {
    load(); // 刷新统计
    loadDashboardProviders();
  }
  if (name === "admin") openAdminTab(state.adminTab);
  if (name === "todos") load();
}

/* ---------- 待办列表 ---------- */

function buildQuery() {
  const params = new URLSearchParams({ page: state.page, size: state.size });
  if (state.status !== "all") params.set("completed", state.status === "completed");
  if (state.priority) params.set("priority", state.priority);
  if (state.q) params.set("q", state.q);
  return params.toString();
}

function todayLocalISO() {
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, "0");
  const d = String(now.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

function dueBadge(todo) {
  if (!todo.due_date) return "";
  const overdue = !todo.completed && todo.due_date < todayLocalISO();
  const prefix = todo.completed ? "截止" : overdue ? "已逾期" : "截止";
  return `<span class="badge due ${overdue ? "overdue" : ""}">${prefix} ${escapeHtml(todo.due_date)}</span>`;
}

function renderItems(items) {
  const list = $("#list");
  const canDelete = hasPerm("todo:delete");
  list.innerHTML = items.map((todo) => `
    <li class="item ${todo.completed ? "done" : ""}" data-id="${todo.id}">
      <button type="button" class="check" data-action="toggle"
        title="${todo.completed ? "标记为未完成" : "标记为已完成"}"
        aria-label="${todo.completed ? "标记为未完成" : "标记为已完成"}"></button>
      <div class="item-main">
        <div class="item-title">${escapeHtml(todo.title)}</div>
        ${todo.description ? `<p class="item-desc">${escapeHtml(todo.description)}</p>` : ""}
        <div class="item-meta">
          <span class="badge ${todo.priority}">${PRIORITY_TEXT[todo.priority] ?? todo.priority}</span>
          ${dueBadge(todo)}
          <span>创建于 ${formatTime(todo.created_at)}</span>
        </div>
      </div>
      <div class="item-actions">
        ${canDelete ? `<button type="button" class="ghost danger" data-action="delete">删除</button>` : ""}
      </div>
    </li>`).join("");
  $("#empty").hidden = items.length > 0;
}

function renderStats(stats) {
  $("#stat-total").textContent = stats.total;
  $("#stat-pending").textContent = stats.pending;
  $("#stat-completed").textContent = stats.completed;
  $("#stat-high").textContent = stats.by_priority.high ?? 0;
}

function renderSummary(summary) {
  $("#stat-today").textContent = summary.today_created ?? 0;
  $("#stat-week-done").textContent = summary.week_completed ?? 0;
  $("#stat-overdue").textContent = summary.overdue_pending ?? 0;
}

function renderPager() {
  $("#page-info").textContent = `第 ${state.page} / ${state.totalPages} 页`;
  $("#prev").disabled = state.page <= 1;
  $("#next").disabled = state.page >= state.totalPages;
}

async function load() {
  try {
    const [data, stats, summary] = await Promise.all([
      api(`/api/todos?${buildQuery()}`),
      api("/api/todos/stats"),
      api("/api/todos/summary"),
    ]);
    state.totalPages = Math.max(1, Math.ceil(data.total / state.size));
    if (state.page > state.totalPages) { state.page = state.totalPages; return load(); }
    renderItems(data.items);
    renderStats(stats);
    renderSummary(summary);
    renderPager();
  } catch (error) {
    toast(error.message);
  }
}

$("#create-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const title = $("#title").value.trim();
  if (!title) return;
  const payload = {
    title,
    description: $("#description").value.trim() || null,
    priority: $("#priority").value,
    due_date: $("#due-date").value || null,
  };
  try {
    await api("/api/todos", { method: "POST", body: JSON.stringify(payload) });
    event.target.reset();
    $("#priority").value = "normal";
    $("#due-date").value = "";
    state.page = 1;
    await load();
    toast("已添加");
  } catch (error) { toast(error.message); }
});

$("#list").addEventListener("click", async (event) => {
  const button = event.target.closest("button[data-action]");
  if (!button) return;
  const item = button.closest(".item");
  const id = item.dataset.id;
  const action = button.dataset.action;
  try {
    if (action === "toggle") {
      item.classList.toggle("done");
      button.disabled = true;
      await api(`/api/todos/${id}/toggle`, { method: "PATCH" });
    } else if (action === "delete") {
      await api(`/api/todos/${id}`, { method: "DELETE" });
      toast("已删除");
    }
    await load();
  } catch (error) { toast(error.message); await load(); }
});

$("#filters").addEventListener("click", (event) => {
  const button = event.target.closest("button[data-status]");
  if (!button) return;
  state.status = button.dataset.status;
  state.page = 1;
  $$("#filters .chip").forEach((chip) => chip.classList.toggle("active", chip === button));
  load();
});

$("#filter-priority").addEventListener("change", (event) => {
  state.priority = event.target.value; state.page = 1; load();
});

let searchTimer;
$("#search").addEventListener("input", (event) => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    state.q = event.target.value.trim(); state.page = 1; load();
  }, 300);
});

$("#clear-completed").addEventListener("click", async () => {
  try {
    const result = await api("/api/todos/completed", { method: "DELETE" });
    state.page = 1; await load();
    toast(result.deleted ? `已清除 ${result.deleted} 条` : "没有已完成的待办");
  } catch (error) { toast(error.message); }
});

$("#prev").addEventListener("click", () => { if (state.page > 1) { state.page -= 1; load(); } });
$("#next").addEventListener("click", () => { if (state.page < state.totalPages) { state.page += 1; load(); } });

/* ---------- 自然语言助手 ---------- */

const STATUS_TEXT = { pending: "待确认", success: "已执行", cancelled: "已取消", failed: "失败" };
const INTENT_TEXT = {
  recommend: "查看建议", stats: "查看统计", search: "查询待办",
  create_todo: "新增待办", update_todo: "修改待办", postpone_todo: "延后待办",
  delete_old_completed: "清理旧完成", clear_completed: "清除已完成",
  delete_todo: "删除待办", toggle_todo: "切换完成",
  answer: "直接回答", irrelevant: "无关输入", unknown: "未识别",
};
const STEP_TEXT = { api: "接口", llm: "模型", parse: "规则", sql: "SQL", logic: "逻辑", confirm: "确认", cancel: "取消" };

const task = {
  sessionId: (() => {
    let id = sessionStorage.getItem("task-session-id");
    if (!id) {
      id = window.crypto && crypto.randomUUID ? crypto.randomUUID() : `s-${Date.now()}-${Math.random().toString(16).slice(2)}`;
      sessionStorage.setItem("task-session-id", id);
    }
    return id;
  })(),
  mode: null,
  action: null,
  busy: false,
  model: sessionStorage.getItem("task-model") || "",
};

function selectableAction(action) {
  return ["delete_todo", "delete_old_completed", "clear_completed", "toggle_todo", "update_todo", "postpone_todo"].includes(action.kind);
}

function showModalShell({ title, hint, mode, okText, showCancel, showInput }) {
  task.mode = mode; task.action = null;
  $("#modal-title").textContent = title;
  const hintEl = $("#modal-hint");
  hintEl.textContent = hint || ""; hintEl.hidden = !hint;
  $("#modal-input-wrap").hidden = !showInput;
  $("#modal-input").value = "";
  $("#modal-input").disabled = false;
  $("#modal-items").innerHTML = ""; $("#modal-items").hidden = true;
  $("#modal-ok").textContent = okText;
  $("#modal-ok").hidden = false; $("#modal-ok").disabled = false;
  $("#modal-cancel").hidden = !showCancel;
  $("#modal").hidden = false;
  document.body.classList.add("modal-open");
}

function openInfo(title, text) {
  showModalShell({ title, hint: text, mode: "info", okText: "知道了", showCancel: false, showInput: false });
  $("#modal-ok").focus();
}
function openClarify(question) {
  showModalShell({ title: "需要补充信息", hint: question, mode: "clarify", okText: "继续", showCancel: true, showInput: true });
  updateModalOk(); $("#modal-input").focus();
}
function openConfirm(action, reply) {
  const selectable = selectableAction(action);
  showModalShell({ title: action.title, hint: [reply, action.hint].filter(Boolean).join("\n"), mode: "confirm", okText: action.confirm_text || "确认", showCancel: true, showInput: false });
  task.action = action;
  $("#modal-items").hidden = !action.items.length;
  $("#modal-items").innerHTML = action.items.map((item) => {
    const inner = `
      <div class="modal-item-main">
        <div class="modal-item-title">${escapeHtml(item.title)}</div>
        ${item.meta ? `<div class="modal-item-meta">${escapeHtml(item.meta)}</div>` : ""}
      </div>`;
    return `<li class="modal-item">${selectable ? `<label><input type="checkbox" data-id="${item.id}" checked />${inner}</label>` : inner}</li>`;
  }).join("");
  if (selectable) {
    $$("#modal-items input[type=checkbox]").forEach((box) => box.addEventListener("change", updateModalOk));
  }
  updateModalOk(); $("#modal-ok").focus();
}
function updateModalOk() {
  if (task.mode === "clarify") { $("#modal-ok").disabled = $("#modal-input").value.trim() === ""; return; }
  const boxes = $$("#modal-items input[type=checkbox]");
  $("#modal-ok").disabled = boxes.length > 0 && !boxes.some((box) => box.checked);
}
/** 在当前弹窗里展示最终结果，必须由用户点「关闭」才收起 */
function showModalResult(title, text) {
  task.mode = "info"; task.action = null;
  $("#modal-title").textContent = title;
  const hintEl = $("#modal-hint");
  hintEl.textContent = text || ""; hintEl.hidden = !text;
  $("#modal-input-wrap").hidden = true;
  $("#modal-input").disabled = false;
  $("#modal-items").innerHTML = ""; $("#modal-items").hidden = true;
  $("#modal-ok").textContent = "关闭";
  $("#modal-ok").hidden = false; $("#modal-ok").disabled = false;
  $("#modal-cancel").hidden = true;
  $("#modal").hidden = false;
  document.body.classList.add("modal-open");
  $("#modal-ok").focus();
}
function closeModal() {
  $("#modal").hidden = true;
  document.body.classList.remove("modal-open");
  task.mode = null; task.action = null;
}
function setBusy(busy) {
  task.busy = busy;
  $("#task-submit").disabled = busy; $("#task-input").disabled = busy;
  $("#task-submit").textContent = busy ? "处理中…" : "执行";
}
async function submitTask(message) {
  if (task.busy) return;
  setBusy(true);
  try {
    const body = { session_id: task.sessionId, message };
    if (task.model) body.model = task.model;
    const st = await api("/api/chat/job", { method: "POST", body: JSON.stringify(body) });
    applyChatJob(st);
    if (st.status === "running") startChatPolling();
  } catch (error) {
    setBusy(false);
    openInfo("执行失败", error.message);
  }
}

/* ---- 聊天后台任务：刷新 / 离开页面后继续，可取消 ---- */
const chatJob = { timer: null, checking: false };

function showChatJobRunning() {
  $("#chat-job").hidden = false;
}

function hideChatJobRunning() { $("#chat-job").hidden = true; }

function stopChatPolling() {
  if (chatJob.timer) { clearInterval(chatJob.timer); chatJob.timer = null; }
}

function startChatPolling() {
  stopChatPolling();
  chatJob.timer = setInterval(checkChatJob, 1200);
}

async function checkChatJob() {
  if (chatJob.checking) return;
  chatJob.checking = true;
  try {
    const st = await api("/api/chat/job/status");
    applyChatJob(st);
  } catch (error) {
    stopChatPolling();
    setBusy(false);
    toast(error.message);
  } finally {
    chatJob.checking = false;
  }
}

function applyChatJob(st) {
  if (!st || !st.status || st.status === "idle") {
    stopChatPolling(); hideChatJobRunning(); setBusy(false); return;
  }
  if (st.status === "running") {
    showChatJobRunning(); setBusy(true);
    if (!chatJob.timer) startChatPolling();
    return;
  }
  stopChatPolling();
  hideChatJobRunning();
  setBusy(false);
  if (st.status === "cancelled") {
    if (task.mode === "waiting") showModalResult("已取消", "已取消这条消息，没有修改任何数据。");
    else toast("已取消这条消息");
    return;
  }
  if (st.status === "failed") {
    if (task.mode === "waiting") showModalResult("执行失败", st.error || "未知错误");
    else openInfo("执行失败", st.error || "未知错误");
    return;
  }
  if (st.status === "done") {
    if (st.job_id && sessionStorage.getItem("chat-job-handled") === st.job_id) return;
    sessionStorage.setItem("chat-job-handled", st.job_id || "");
    handleTaskResponse(st.result);
    load(); loadAllHistory();
  }
}

async function resumeChatJob() {
  if (!hasPerm("chat:use")) return;
  try {
    const st = await api("/api/chat/job/status");
    if (st && st.session_id && st.session_id !== task.sessionId) return;
    if (st && st.status === "running" && state.view !== "assistant") openView("assistant");
    if (st && st.status && st.status !== "idle") applyChatJob(st);
  } catch { /* 恢复失败不影响主流程 */ }
}

$("#chat-job-cancel").addEventListener("click", async () => {
  const btn = $("#chat-job-cancel");
  btn.disabled = true; btn.textContent = "取消中…";
  try {
    const st = await api("/api/chat/job/cancel", { method: "POST" });
    applyChatJob(st);
  } catch (error) {
    toast(error.message);
  } finally {
    btn.disabled = false; btn.textContent = "取消";
  }
});
function handleTaskResponse(data) {
  if (data.type === "confirm" && data.action) { openConfirm(data.action, data.reply); return; }
  if (data.type === "clarify") { openClarify(data.reply); return; }
  openInfo("执行结果", data.reply);
}
async function onModalOk() {
  if (task.mode === "info") { closeModal(); return; }
  if (task.mode === "waiting") return;
  if (task.mode === "clarify") {
    const answer = $("#modal-input").value.trim();
    if (!answer) return;
    // 不关弹窗：提交后原地显示处理中，结果仍显示在这个弹窗里
    task.mode = "waiting";
    $("#modal-input").disabled = true;
    $("#modal-ok").disabled = true; $("#modal-ok").textContent = "处理中…";
    $("#modal-cancel").hidden = true;
    $("#modal-hint").hidden = false;
    $("#modal-hint").textContent = "已提交，正在处理，结果会显示在这里。";
    await submitTask(answer);
    return;
  }
  if (task.mode !== "confirm") return;
  const action = task.action; if (!action) return;
  const selectable = selectableAction(action);
  const selectedIds = selectable ? $$("#modal-items input[type=checkbox]:checked").map((box) => Number(box.dataset.id)) : [];
  // 不自动关弹窗：提交中 → 原地显示结果，用户自己点「关闭」
  task.mode = "waiting";
  $("#modal-ok").disabled = true; $("#modal-ok").textContent = "提交中…";
  $("#modal-cancel").hidden = true;
  try {
    const data = await api("/api/chat/confirm", {
      method: "POST",
      body: JSON.stringify({ session_id: task.sessionId, action_id: action.action_id, selected_ids: selectedIds }),
    });
    if (data.type === "confirm" || data.type === "clarify") {
      handleTaskResponse(data);
    } else {
      showModalResult("执行结果", data.reply);
    }
  } catch (error) {
    showModalResult("执行失败", error.message);
  }
  await load(); await loadAllHistory();
}
async function onModalCancel() {
  const mode = task.mode; const action = task.action;
  closeModal();
  if (mode === "info") return;
  try {
    if (mode === "clarify") {
      await api("/api/chat/cancel", { method: "POST", body: JSON.stringify({ session_id: task.sessionId }) });
      toast("已取消，没有创建任何待办");
    } else if (mode === "confirm" && action) {
      await api("/api/chat/cancel", { method: "POST", body: JSON.stringify({ session_id: task.sessionId, action_id: action.action_id }) });
      toast("已取消，没有修改数据");
    }
  } catch (error) { toast(error.message); }
  await loadAllHistory();
}

$("#task-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const message = $("#task-input").value.trim();
  if (!message) return;
  $("#task-input").value = "";
  submitTask(message);
});
$("#modal-ok").addEventListener("click", onModalOk);
$("#modal-cancel").addEventListener("click", onModalCancel);
$("#modal-input").addEventListener("input", updateModalOk);
$("#modal-input").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !$("#modal-ok").disabled) { event.preventDefault(); onModalOk(); }
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && !$("#modal").hidden) onModalCancel();
});
/* ---------- 历史记录：操作 / 对话 / 模型交互 ---------- */
$("#history-tabs").addEventListener("click", (event) => {
  const btn = event.target.closest("button[data-history]");
  if (!btn) return;
  switchHistoryTab(btn.dataset.history);
});
$("#refresh-history").addEventListener("click", loadAllHistory);

function switchHistoryTab(name) {
  $$("#history-tabs .chip").forEach((b) => b.classList.toggle("active", b.dataset.history === name));
  ["logs", "conv", "llm"].forEach((k) => {
    const panel = document.getElementById(`history-${k}`);
    if (panel) panel.hidden = k !== name;
  });
}

async function loadAllHistory() {
  await Promise.all([loadLogs(), loadConversations(), loadLlmInteractions()]);
}

let logItems = [];
async function loadLogs() {
  try {
    const data = await api("/api/chat/logs?limit=30");
    logItems = data.items || [];
    renderLogs(logItems);
  } catch { /* ignore */ }
}
const LOG_RETRY_STATUS = ["cancelled", "pending", "failed"];
function renderLogs(items) {
  const box = $("#logs");
  if (!items.length) { box.innerHTML = `<p class="empty">还没有历史操作，用上方输入框发起一个任务试试。</p>`; return; }
  box.innerHTML = items.map((log) => `
    <details class="log">
      <summary>
        <span class="log-status ${log.status}">${STATUS_TEXT[log.status] ?? log.status}</span>
        <span class="log-summary">${escapeHtml(log.summary)}</span>
        <span class="log-time">${formatTime(log.created_at)}</span>
      </summary>
      <div class="log-body">
        <p>任务：「${escapeHtml(log.user_message)}」</p>
        <p>意图：${escapeHtml(INTENT_TEXT[log.intent] ?? log.intent)}</p>
        <ol class="log-steps">
          ${(log.steps || []).map((step) => `
            <li>
              <span class="step-kind ${step.kind}">${STEP_TEXT[step.kind] ?? step.kind}</span>
              <div class="step-main">
                <div class="step-title">${escapeHtml(step.title)}</div>
                <pre class="step-detail">${escapeHtml(step.detail)}</pre>
              </div>
            </li>`).join("")}
        </ol>
        ${log.has_action && LOG_RETRY_STATUS.includes(log.status) && log.user_message
          ? `<div class="log-actions"><button type="button" class="ghost" data-retry="${log.id}">重新提交这条任务</button></div>`
          : ""}
      </div>
    </details>`).join("");
}
$("#logs").addEventListener("click", async (event) => {
  const btn = event.target.closest("button[data-retry]");
  if (!btn) return;
  const log = logItems.find((item) => String(item.id) === btn.dataset.retry);
  if (!log) return;
  if (task.busy) { toast("上一条消息还在处理中，请稍候"); return; }
  btn.disabled = true; btn.textContent = "载入中…";
  try {
    // 复用历史里已解析的动作，不再调用大模型
    const data = await api(`/api/chat/retry-log/${log.id}`, {
      method: "POST",
      body: JSON.stringify({ session_id: task.sessionId }),
    });
    if (data.type === "confirm") handleTaskResponse(data);
    else openInfo("无法重新提交", data.reply);
    await loadAllHistory();
  } catch (error) {
    toast(error.message);
  } finally {
    btn.disabled = false; btn.textContent = "重新提交这条任务";
  }
});

async function loadConversations() {
  try {
    const data = await api("/api/chat/conversations?limit=50");
    renderConversations(data.items);
  } catch { /* ignore */ }
}
function renderConversations(items) {
  const box = $("#conv-list");
  if (!items.length) { box.innerHTML = `<p class="empty">还没有对话，发一条消息试试。</p>`; return; }
  box.innerHTML = items.map((m) => {
    const isUser = m.role === "user";
    const mdl = m.model ? ` · ${escapeHtml(_modelDisplay(m.model).name || m.model)}` : "";
    return `<div class="msg ${isUser ? "user" : "assistant"}">
      <div class="msg-role">${isUser ? "我" : "助手"}${mdl}</div>
      <div class="msg-body">${escapeHtml(m.content)}</div>
      <div class="msg-time">${formatTime(m.created_at)}</div>
    </div>`;
  }).join("");
}

async function loadLlmInteractions() {
  try {
    const data = await api("/api/chat/llm-interactions?limit=50");
    renderLlmInteractions(data.items);
  } catch { /* ignore */ }
}
function renderLlmInteractions(items) {
  const box = $("#llm-list");
  if (!items.length) { box.innerHTML = `<p class="empty">还没有模型交互记录。</p>`; return; }
  box.innerHTML = items.map((it) => {
    const ok = it.success;
    const modelLabel = _modelDisplay(it.model).name || it.model || "-";
    return `<details class="llm-call ${ok ? "ok" : "fail"}">
      <summary>
        <span class="llm-dot ${ok ? "ok" : "fail"}">${ok ? "成功" : "失败"}</span>
        <span class="llm-model">${escapeHtml(it.provider || "-")} / ${escapeHtml(modelLabel)}</span>
        <span class="llm-meta">${it.latency_ms}ms</span>
        <span class="llm-time">${formatTime(it.created_at)}</span>
      </summary>
      <div class="llm-body">
        <p class="llm-label">喂给模型的内容：</p>
        <pre class="llm-pre">${escapeHtml(it.prompt)}</pre>
        <p class="llm-label">模型原始回复：</p>
        <pre class="llm-pre">${escapeHtml(it.response_raw || "(空)")}</pre>
        ${it.parsed ? `<p class="llm-label">解析结果：</p><pre class="llm-pre">${escapeHtml(it.parsed)}</pre>` : ""}
        ${it.error ? `<p class="llm-label">错误：</p><pre class="llm-pre error">${escapeHtml(it.error)}</pre>` : ""}
      </div>
    </details>`;
  }).join("");
}

/* ---------- 数据导入导出 ---------- */
const UPLOAD_MAX_BYTES = 2 * 1024 * 1024;
const SMART_UPLOAD_EXTS = [".txt", ".md", ".csv", ".json", ".pdf"];

function validateUpload(file, exts = SMART_UPLOAD_EXTS) {
  const name = (file.name || "").toLowerCase();
  const dot = name.lastIndexOf(".");
  const ext = dot >= 0 ? name.slice(dot) : "";
  if (!exts.includes(ext)) {
    return `不支持的文件类型：${ext || "（无扩展名）"}。仅支持 ${exts.join(" / ")}`;
  }
  if (!file.size) return "文件内容为空";
  if (file.size > UPLOAD_MAX_BYTES) return "文件过大，最大允许 2 MB";
  return "";
}

async function downloadFile(path, filename) {
  const headers = {};
  if (auth.token) {
    headers.Authorization = `Bearer ${auth.token}`;
    headers["X-Auth-Token"] = auth.token;
  }
  const resp = await fetch(path, { headers });
  if (!resp.ok) {
    let detail = `下载失败 (${resp.status})`;
    try { const d = await resp.json(); detail = d.detail || detail; } catch {}
    throw new Error(detail);
  }
  const blob = await resp.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url; a.download = filename;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
async function exportTodos() {
  try {
    await downloadFile("/api/data/export", `todos_${auth.user?.username || "me"}.csv`);
    toast("已导出 CSV");
  } catch (e) { toast(e.message); }
}
async function downloadTemplate() {
  try {
    await downloadFile("/api/data/import/template", "todo_import_template.csv");
    toast("模板已下载");
  } catch (e) { toast(e.message); }
}
async function postForm(path, formData) {
  const headers = {};
  if (auth.token) {
    headers.Authorization = `Bearer ${auth.token}`;
    headers["X-Auth-Token"] = auth.token;
  }
  const resp = await fetch(path, { method: "POST", headers, body: formData });
  const text = await resp.text();
  let data; try { data = JSON.parse(text); } catch { data = { detail: text }; }
  if (!resp.ok) throw new Error(data.detail || `请求失败 (${resp.status})`);
  return data;
}
async function importCsv(file) {
  const invalid = validateUpload(file, [".csv", ".txt", ".md"]);
  if (invalid) { toast(invalid); return; }
  const fd = new FormData(); fd.append("file", file);
  try {
    const r = await postForm("/api/data/import", fd);
    let msg = `导入完成：成功 ${r.created} 条`;
    if (r.skipped) msg += `，跳过 ${r.skipped} 条`;
    toast(msg);
    if (r.errors && r.errors.length) {
      openInfo("导入错误明细", r.errors.map((e) => `第 ${e.row} 行：${e.message}`).join("\n"));
    }
    await load();
  } catch (e) { toast(e.message); }
}

/* ---- 智能导入：后台解析任务（刷新页面继续、可取消） ---- */
const SMART_IMPORT_BTNS = ["#btn-import-smart", "#btn-assistant-import"];
const smartJob = { timer: null };

function setImportBusy(busy) {
  SMART_IMPORT_BTNS.forEach((sel) => {
    const btn = $(sel);
    if (!btn) return;
    if (busy) {
      if (!btn.dataset.label) btn.dataset.label = btn.textContent;
      btn.disabled = true;
      btn.textContent = "AI 分析中…";
    } else {
      btn.textContent = btn.dataset.label || btn.textContent;
      btn.disabled = !hasPerm("todo:create");
    }
  });
}

function showSmartJob(state) {
  const running = state.status === "running";
  $("#smart-job").hidden = false;
  $("#smart-job-spinner").hidden = !running;
  $("#smart-job-cancel").hidden = !running;
  $("#smart-job-cancel").disabled = false;
  $("#smart-job-cancel").textContent = "取消解析";
  $("#smart-job-title").textContent = `正在解析「${state.filename}」…`;
  $("#smart-job-sub").textContent = "可以离开或刷新页面，解析会在后台继续；完成后自动弹出确认";
}

function hideSmartJob() { $("#smart-job").hidden = true; }

function stopSmartPolling() {
  if (smartJob.timer) { clearInterval(smartJob.timer); smartJob.timer = null; }
}

function startSmartPolling() {
  stopSmartPolling();
  smartJob.timer = setInterval(checkSmartJob, 1500);
}

async function checkSmartJob() {
  try {
    const st = await api("/api/data/import-file/status");
    applySmartJob(st);
  } catch (e) {
    stopSmartPolling();
    setImportBusy(false);
    toast(e.message);
  }
}

function applySmartJob(st) {
  if (!st || !st.status || st.status === "idle") {
    stopSmartPolling(); hideSmartJob(); setImportBusy(false); return;
  }
  if (st.status === "running") {
    showSmartJob(st); setImportBusy(true);
    if (!smartJob.timer) startSmartPolling();
    return;
  }
  stopSmartPolling();
  hideSmartJob();
  setImportBusy(false);
  if (st.status === "cancelled") { toast(`已取消解析「${st.filename}」`); return; }
  if (st.status === "failed") { toast(`解析失败：${st.error || "未知错误"}`); return; }
  if (st.status === "done") {
    if (st.job_id && sessionStorage.getItem("smart-job-handled") === st.job_id) return;
    sessionStorage.setItem("smart-job-handled", st.job_id || "");
    handleTaskResponse(st.result);
    loadAllHistory();
  }
}

async function resumeSmartJob() {
  if (!hasPerm("chat:use")) return;
  try {
    const st = await api("/api/data/import-file/status");
    if (st && st.session_id && st.session_id !== task.sessionId) return;
    if (st && st.status && st.status !== "idle") applySmartJob(st);
  } catch { /* 恢复失败不影响主流程 */ }
}

async function importSmart(file) {
  const invalid = validateUpload(file);
  if (invalid) { toast(invalid); return; }
  const fd = new FormData();
  fd.append("file", file);
  fd.append("session_id", task.sessionId);
  fd.append("model", task.model || "");
  setImportBusy(true);
  try {
    const st = await postForm("/api/data/import-file", fd);
    applySmartJob(st);
    if (st.status === "running") startSmartPolling();
  } catch (e) {
    setImportBusy(false);
    toast(e.message);
  }
}

$("#smart-job-cancel").addEventListener("click", async () => {
  const btn = $("#smart-job-cancel");
  btn.disabled = true; btn.textContent = "取消中…";
  try {
    const st = await api("/api/data/import-file/cancel", { method: "POST" });
    applySmartJob(st);
  } catch (e) {
    btn.disabled = false; btn.textContent = "取消解析";
    toast(e.message);
  }
});

$("#btn-export").addEventListener("click", exportTodos);
$("#btn-template").addEventListener("click", downloadTemplate);
$("#btn-import-csv").addEventListener("click", () => $("#file-import-csv").click());
$("#file-import-csv").addEventListener("change", (e) => { const f = e.target.files[0]; if (f) importCsv(f); e.target.value = ""; });
$("#btn-import-smart").addEventListener("click", () => $("#file-import-smart").click());
$("#file-import-smart").addEventListener("change", (e) => { const f = e.target.files[0]; if (f) importSmart(f); e.target.value = ""; });
$("#btn-assistant-import").addEventListener("click", () => $("#file-assistant-import").click());
$("#file-assistant-import").addEventListener("change", (e) => { const f = e.target.files[0]; if (f) importSmart(f); e.target.value = ""; });

/* ---------- 模型：通用 provider ---------- */

function _modelDisplay(modelName) {
  const idx = modelName.indexOf("::");
  if (idx > 0) return { provider: modelName.slice(0, idx), name: modelName.slice(idx + 2) };
  return { provider: "", name: modelName };
}
function _selectedProvider() {
  return _modelDisplay($("#model-select").value).provider;
}

function renderProviderBadges(container, providers) {
  if (!container) return;
  if (!providers || !providers.length) {
    container.innerHTML = `<span class="empty-inline">暂未配置任何模型</span>`;
    return;
  }
  container.innerHTML = providers.map((p) => {
    const cls = p.is_active ? "active" : "offline";
    const tag = p.is_default ? " · 默认" : "";
    const keyTag = p.has_key ? "" : " · 无Key";
    return `<span class="model-provider ${p.type} ${cls}" title="${escapeHtml(p.base_url)}">${escapeHtml(p.name)}<em>${escapeHtml(p.type)}${tag}${keyTag}</em></span>`;
  }).join("");
}

async function loadModels() {
  const sel = $("#model-select");
  const pingEl = $("#model-ping");
  sel.disabled = true;
  sel.innerHTML = `<option value="">加载中…</option>`;
  pingEl.textContent = ""; pingEl.className = "model-ping";
  try {
    const data = await api("/api/chat/models");
    renderProviderBadges($("#provider-status"), data.providers);
    const models = data.models || [];
    if (!models.length) {
      sel.innerHTML = `<option value="">当前无可用模型</option>`;
      sel.disabled = true;
      return;
    }
    const stored = sessionStorage.getItem("task-model");
    // 按 provider 分组
    const groups = {};
    models.forEach((m) => { (groups[m.provider] ||= []).push(m); });
    const defaultFull = data.default_model || "";
    const isSelected = (fullName) =>
      fullName === task.model || fullName === stored ||
      (!task.model && !stored && fullName === defaultFull);

    sel.innerHTML = Object.entries(groups).map(([label, items]) => {
      const opts = items.map((m) => {
        const suffix = m.size ? ` · ${m.size}` : "";
        const selected = isSelected(m.name) ? "selected" : (m.default && !task.model && !stored ? "selected" : "");
        return `<option value="${escapeHtml(m.name)}" ${selected}>${escapeHtml(_modelDisplay(m.name).name)}${suffix}</option>`;
      }).join("");
      return `<optgroup label="${escapeHtml(label)}">${opts}</optgroup>`;
    }).join("");
    sel.disabled = false;
    if (sel.value) { task.model = sel.value; sessionStorage.setItem("task-model", task.model); }
  } catch (error) {
    sel.innerHTML = `<option value="">模型列表加载失败</option>`;
    pingEl.textContent = "加载失败"; pingEl.className = "model-ping fail";
  }
}

$("#model-select").addEventListener("change", (event) => {
  const val = event.target.value;
  task.model = val;
  if (val) sessionStorage.setItem("task-model", val);
  else sessionStorage.removeItem("task-model");
  const pingEl = $("#model-ping");
  pingEl.textContent = ""; pingEl.className = "model-ping";
});

$("#ping-btn").addEventListener("click", async () => {
  const btn = $("#ping-btn");
  const pingEl = $("#model-ping");
  const provider = _selectedProvider();
  if (!provider) { toast("请先选择模型"); return; }
  btn.disabled = true;
  pingEl.textContent = "测试中…"; pingEl.className = "model-ping";
  try {
    const r = await api(`/api/chat/ping?provider=${encodeURIComponent(provider)}`);
    if (r.ok) { pingEl.textContent = `✓ ${r.latency_ms}ms`; pingEl.className = "model-ping ok"; }
    else { pingEl.textContent = `✗ ${r.error || "连接失败"}`; pingEl.className = "model-ping fail"; }
  } catch (error) { pingEl.textContent = `✗ ${error.message}`; pingEl.className = "model-ping fail"; }
  finally { btn.disabled = false; }
});

/* ---------- 仪表盘模型状态 ---------- */

async function loadDashboardProviders() {
  const box = $("#dash-providers");
  if (!box) return;
  try {
    const data = await api("/api/chat/models");
    const providers = data.providers || [];
    if (!providers.length) { box.innerHTML = `<p class="empty">暂未配置模型，管理员可在「系统管理 → 模型配置」中添加。</p>`; return; }
    box.innerHTML = providers.map((p) => `
      <div class="provider-row">
        <div>
          <strong>${escapeHtml(p.name)}</strong>
          <span class="admin-sub">${escapeHtml(p.type)}${p.is_default ? " · 默认" : ""}</span>
        </div>
        <div class="provider-row-actions">
          <span class="model-provider ${p.type} ${p.is_active ? "active" : "offline"}">${p.is_active ? "启用" : "停用"}</span>
          <button type="button" class="ghost" data-ping="${escapeHtml(p.name)}">测试</button>
        </div>
      </div>`).join("");
  } catch (error) { box.innerHTML = `<p class="empty">${escapeHtml(error.message)}</p>`; }
}

$("#dash-refresh-models").addEventListener("click", loadDashboardProviders);
$("#dash-providers").addEventListener("click", async (event) => {
  const btn = event.target.closest("button[data-ping]");
  if (!btn) return;
  const name = btn.dataset.ping;
  btn.disabled = true; const old = btn.textContent; btn.textContent = "…";
  try {
    const r = await api(`/api/chat/ping?provider=${encodeURIComponent(name)}`);
    toast(r.ok ? `${name} 连接正常（${r.latency_ms}ms）` : `${name} 不可用：${r.error || "失败"}`);
  } catch (e) { toast(e.message); }
  finally { btn.disabled = false; btn.textContent = old; }
});
$$("[data-goto]").forEach((b) => b.addEventListener("click", () => openView(b.dataset.goto)));

/* ---------- 认证 ---------- */

function showAuth() { $("#auth-overlay").hidden = false; }
function hideAuth() { $("#auth-overlay").hidden = true; }
function clearAuth() {
  stopSmartPolling();
  hideSmartJob();
  setImportBusy(false);
  stopChatPolling();
  hideChatJobRunning();
  setBusy(false);
  auth.token = ""; auth.user = null;
  localStorage.removeItem("task-token");
  $("#user-bar").hidden = true;
}
function saveAuth(token) { auth.token = token; localStorage.setItem("task-token", token); }

function renderUserBar() {
  const user = auth.user;
  if (!user) return;
  $("#user-bar").hidden = false;
  $("#user-name").textContent = user.display_name || user.username;
  $("#user-roles").textContent = (user.roles || []).join(" / ") || "无角色";
}

function applyPermissions() {
  // 侧边栏可见性
  const show = {
    dashboard: true,
    todos: hasPerm("todo:read"),
    assistant: hasPerm("chat:use"),
    admin: hasAnyPerm(["user:manage", "role:manage", "llm:manage"]),
  };
  $$(".nav-item").forEach((btn) => (btn.hidden = !show[btn.dataset.view]));
  // 管理子 tab 可见性
  const tabShow = {
    users: hasPerm("user:manage"),
    roles: hasPerm("role:manage"),
    providers: hasPerm("llm:manage"),
  };
  $$("#admin-tabs .chip").forEach((btn) => (btn.hidden = !tabShow[btn.dataset.adminTab]));
  // 待办视图内的创建卡片 / 清除按钮
  $("#create-card").hidden = !hasPerm("todo:create");
  const clearBtn = $("#clear-completed");
  if (clearBtn) clearBtn.hidden = !hasPerm("todo:clear_completed");
  // 通用：带 data-perm 的元素按权限显隐（导入导出按钮等）
  $$("[data-perm]").forEach((el) => { el.hidden = !hasPerm(el.dataset.perm); });
}

async function startApp() {
  auth.user = await api("/api/auth/me");
  hideAuth();
  applyPermissions();
  renderUserBar();
  // 默认打开第一个有权限的视图
  const views = availableViews();
  openView(views.includes("todos") ? "todos" : views[0]);
  if (hasPerm("chat:use")) await loadAllHistory();
  if (state.view === "dashboard") loadDashboardProviders();
  resumeSmartJob();
  resumeChatJob();
}

async function boot() {
  if (!auth.token) { showAuth(); return; }
  try { await startApp(); }
  catch (error) { if (auth.token) toast(error.message); }
}

/* ---------- 导航 ---------- */

$$(".nav-item").forEach((btn) => btn.addEventListener("click", () => openView(btn.dataset.view)));

/* ---------- 登录 / 注册 ---------- */

$("#login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const username = $("#login-username").value.trim();
  const password = $("#login-password").value;
  if (!username || !password) return;
  try {
    const data = await api("/api/auth/login", { method: "POST", body: JSON.stringify({ username, password }) });
    saveAuth(data.access_token); event.target.reset();
    await startApp(); toast("登录成功");
  } catch (error) { toast(error.message); }
});

$("#register-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const username = $("#reg-username").value.trim();
  const password = $("#reg-password").value;
  const displayName = $("#reg-display").value.trim();
  try {
    await api("/api/auth/register", { method: "POST", body: JSON.stringify({ username, password, display_name: displayName || null }) });
    const data = await api("/api/auth/login", { method: "POST", body: JSON.stringify({ username, password }) });
    saveAuth(data.access_token); event.target.reset();
    await startApp(); toast("注册成功，已自动登录");
  } catch (error) { toast(error.message); }
});

$$(".auth-tabs .chip").forEach((chip) => chip.addEventListener("click", () => {
  $$(".auth-tabs .chip").forEach((item) => item.classList.toggle("active", item === chip));
  const isLogin = chip.dataset.tab === "login";
  $("#login-form").hidden = !isLogin;
  $("#register-form").hidden = isLogin;
}));

$("#logout-btn").addEventListener("click", () => {
  clearAuth();
  $$(".view").forEach((v) => (v.hidden = true));
  showAuth();
});

/* ---------- 系统管理：子 tab ---------- */

function openAdminTab(name) {
  const allowed = {
    users: hasPerm("user:manage"),
    roles: hasPerm("role:manage"),
    providers: hasPerm("llm:manage"),
  };
  if (!allowed[name]) name = Object.keys(allowed).find((k) => allowed[k]) || "users";
  state.adminTab = name;
  $$("#admin-tabs .chip").forEach((btn) => btn.classList.toggle("active", btn.dataset.adminTab === name));
  $$(".admin-tab-panel").forEach((p) => (p.hidden = p.id !== `admin-tab-${name}`));
  if (name === "users") loadAdminUsers();
  if (name === "roles") loadAdminRoles();
  if (name === "providers") loadAdminProviders();
}

$$("#admin-tabs .chip").forEach((btn) => btn.addEventListener("click", () => openAdminTab(btn.dataset.adminTab)));

/* ---------- 用户 / 角色管理（沿用原逻辑） ---------- */

let adminUsers = [];
let adminRoles = [];
let adminPermissions = [];

async function loadAdminUsers() {
  const box = $("#admin-users");
  try {
    adminUsers = await api("/api/admin/users");
    box.innerHTML = adminUsers.map((u) => `
      <div class="admin-row" data-id="${u.id}">
        <div class="admin-row-main">
          <strong>${escapeHtml(u.display_name || u.username)}</strong>
          <span class="admin-sub">@${escapeHtml(u.username)} · ${escapeHtml((u.roles || []).join(", ") || "无角色")}${u.is_active ? "" : " · 已禁用"}${u.is_superuser ? " · 超管" : ""}</span>
        </div>
        <div class="admin-row-actions">
          ${hasPerm("role:assign") ? `<button type="button" class="ghost" data-act="roles">分配角色</button>` : ""}
          <button type="button" class="ghost" data-act="pwd">重置密码</button>
          <button type="button" class="ghost" data-act="toggle">${u.is_active ? "禁用" : "启用"}</button>
          <button type="button" class="ghost danger" data-act="del">删除</button>
        </div>
      </div>`).join("") || `<p class="empty">还没有用户</p>`;
  } catch (error) { box.innerHTML = `<p class="empty">${escapeHtml(error.message)}</p>`; }
}

$("#admin-users").addEventListener("click", async (event) => {
  const button = event.target.closest("button[data-act]");
  if (!button) return;
  const row = button.closest(".admin-row");
  const userId = Number(row.dataset.id);
  const user = adminUsers.find((item) => item.id === userId);
  if (!user) return;
  const act = button.dataset.act;
  try {
    if (act === "roles") {
      const value = prompt(`给 ${user.username} 分配角色（逗号分隔）`, (user.roles || []).join(","));
      if (value === null) return;
      const roles = value.split(/[,，\s]+/).map((i) => i.trim()).filter(Boolean);
      await api(`/api/admin/users/${userId}/roles`, { method: "PUT", body: JSON.stringify({ roles }) });
      toast("角色已更新");
    } else if (act === "pwd") {
      const pwd = prompt(`为 ${user.username} 设置新密码（至少 6 位）`);
      if (!pwd) return;
      await api(`/api/admin/users/${userId}`, { method: "PATCH", body: JSON.stringify({ new_password: pwd }) });
      toast("密码已重置");
    } else if (act === "toggle") {
      await api(`/api/admin/users/${userId}`, { method: "PATCH", body: JSON.stringify({ is_active: !user.is_active }) });
      toast(user.is_active ? "已禁用" : "已启用");
    } else if (act === "del") {
      if (!confirm(`确定删除用户 ${user.username}？该用户的待办会一并删除。`)) return;
      await api(`/api/admin/users/${userId}`, { method: "DELETE" });
      toast("用户已删除");
    }
    await loadAdminUsers();
  } catch (error) { toast(error.message); }
});

async function loadAdminRoles() {
  const box = $("#admin-roles");
  try {
    [adminRoles, adminPermissions] = await Promise.all([api("/api/admin/roles"), api("/api/admin/permissions")]);
    box.innerHTML = adminRoles.map((role) => `
      <div class="admin-role" data-id="${role.id}">
        <div class="admin-role-head">
          <strong>${escapeHtml(role.name)}</strong>
          <span class="admin-sub">${escapeHtml(role.description || "")}</span>
        </div>
        <div class="perm-list">
          ${adminPermissions.map((perm) => `
            <label class="perm-item">
              <input type="checkbox" data-perm="${escapeHtml(perm.name)}" ${role.permissions.includes(perm.name) ? "checked" : ""} />
              <span>${escapeHtml(perm.name)}</span>
            </label>`).join("")}
        </div>
        <button type="button" class="ghost" data-act="save-perms">保存权限</button>
      </div>`).join("");
  } catch (error) { box.innerHTML = `<p class="empty">${escapeHtml(error.message)}</p>`; }
}

$("#admin-roles").addEventListener("click", async (event) => {
  const button = event.target.closest("button[data-act='save-perms']");
  if (!button) return;
  const roleBox = button.closest(".admin-role");
  const roleId = Number(roleBox.dataset.id);
  const permissions = Array.from(roleBox.querySelectorAll("input[data-perm]:checked")).map((box) => box.dataset.perm);
  try {
    await api(`/api/admin/roles/${roleId}/permissions`, { method: "PUT", body: JSON.stringify({ permissions }) });
    toast("权限已保存");
    auth.user = await api("/api/auth/me");
    applyPermissions(); renderUserBar();
  } catch (error) { toast(error.message); }
});

$("#create-role-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const name = $("#new-role-name").value.trim();
  if (!name) return;
  try {
    await api("/api/admin/roles", { method: "POST", body: JSON.stringify({ name, permissions: [] }) });
    event.target.reset(); toast("角色已创建"); await loadAdminRoles();
  } catch (error) { toast(error.message); }
});

/* ---------- 模型配置管理 ---------- */

let adminProviders = [];

function resetProviderForm() {
  $("#provider-id").value = "";
  $("#provider-form").reset();
  $("#p-active").checked = true;
  $("#p-default").checked = false;
  $("#provider-submit").textContent = "添加";
  $("#provider-cancel-edit").hidden = true;
}

function fillProviderForm(p) {
  $("#provider-id").value = p.id;
  $("#p-name").value = p.name;
  $("#p-type").value = p.type;
  $("#p-base-url").value = p.base_url;
  $("#p-default-model").value = p.default_model;
  $("#p-api-key").value = ""; // 不回填明文，留空表示不改
  $("#p-active").checked = p.is_active;
  $("#p-default").checked = p.is_default;
  $("#provider-submit").textContent = "保存";
  $("#provider-cancel-edit").hidden = false;
}

async function loadAdminProviders() {
  const box = $("#admin-providers");
  try {
    adminProviders = await api("/api/admin/llm-providers");
    if (!adminProviders.length) {
      box.innerHTML = `<p class="empty">还没有配置模型，用上方表单添加一个。首次启动已从 .env 同步了默认配置。</p>`;
      return;
    }
    box.innerHTML = `<table class="data-table">
      <thead><tr><th>名称</th><th>类型</th><th>Base URL</th><th>默认模型</th><th>Key</th><th>状态</th><th>操作</th></tr></thead>
      <tbody>
        ${adminProviders.map((p) => `
          <tr>
            <td><strong>${escapeHtml(p.name)}</strong>${p.is_default ? ' <span class="badge high">默认</span>' : ""}</td>
            <td><span class="model-provider ${p.type}">${escapeHtml(p.type)}</span></td>
            <td class="mono">${escapeHtml(p.base_url)}</td>
            <td class="mono">${escapeHtml(p.default_model || "—")}</td>
            <td>${p.has_key ? `<span class="mono">${escapeHtml(p.masked_key)}</span>` : "—"}</td>
            <td><span class="model-provider ${p.is_active ? "active" : "offline"}">${p.is_active ? "启用" : "停用"}</span>
              <span class="ping-result" data-ping-result="${p.id}"></span></td>
            <td class="row-actions">
              <button type="button" class="ghost" data-act="test" data-id="${p.id}">测试</button>
              <button type="button" class="ghost" data-act="default" data-id="${p.id}">设默认</button>
              <button type="button" class="ghost" data-act="edit" data-id="${p.id}">编辑</button>
              <button type="button" class="ghost danger" data-act="del" data-id="${p.id}">删除</button>
            </td>
          </tr>`).join("")}
      </tbody>
    </table>`;
  } catch (error) { box.innerHTML = `<p class="empty">${escapeHtml(error.message)}</p>`; }
}

$("#provider-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const id = $("#provider-id").value;
  const payload = {
    name: $("#p-name").value.trim(),
    type: $("#p-type").value,
    base_url: $("#p-base-url").value.trim(),
    default_model: $("#p-default-model").value.trim(),
    api_key: $("#p-api-key").value || null,
    is_active: $("#p-active").checked,
    is_default: $("#p-default").checked,
    sort_order: 0,
  };
  try {
    if (id) {
      // 更新：api_key 为空时不传（后端按空=不改处理，传 null 也可）
      const body = { ...payload };
      if (!body.api_key) delete body.api_key;
      await api(`/api/admin/llm-providers/${id}`, { method: "PUT", body: JSON.stringify(body) });
      toast("已保存");
    } else {
      await api("/api/admin/llm-providers", { method: "POST", body: JSON.stringify(payload) });
      toast("已添加");
    }
    resetProviderForm();
    await loadAdminProviders();
    loadModels(); // 让助手视图的选择器也刷新
  } catch (error) { toast(error.message); }
});

$("#provider-cancel-edit").addEventListener("click", resetProviderForm);

$("#admin-providers").addEventListener("click", async (event) => {
  const button = event.target.closest("button[data-act]");
  if (!button) return;
  const id = Number(button.dataset.id);
  const p = adminProviders.find((x) => x.id === id);
  if (!p) return;
  const act = button.dataset.act;
  try {
    if (act === "edit") {
      fillProviderForm(p);
      $("#provider-form").scrollIntoView({ behavior: "smooth", block: "center" });
    } else if (act === "del") {
      if (!confirm(`确定删除模型配置「${p.name}」？`)) return;
      await api(`/api/admin/llm-providers/${id}`, { method: "DELETE" });
      toast("已删除");
      await loadAdminProviders(); loadModels();
    } else if (act === "default") {
      await api(`/api/admin/llm-providers/${id}/default`, { method: "POST" });
      toast("已设为默认");
      await loadAdminProviders(); loadModels();
    } else if (act === "test") {
      const resultEl = document.querySelector(`[data-ping-result="${id}"]`);
      if (resultEl) { resultEl.textContent = "测试中…"; resultEl.className = "ping-result"; }
      button.disabled = true; const old = button.textContent; button.textContent = "…";
      try {
        const r = await api(`/api/admin/llm-providers/${id}/test`, { method: "POST" });
        if (resultEl) {
          resultEl.textContent = r.ok ? `✓ 正常 ${r.latency_ms}ms` : `✗ ${r.error || "不可用"}`;
          resultEl.className = `ping-result ${r.ok ? "ok" : "fail"}`;
          resultEl.title = r.error || "";
        }
        if (!r.ok) toast(`${p.name} 不可用：${r.error || "失败"}`);
      } catch (e) {
        if (resultEl) { resultEl.textContent = `✗ 请求失败`; resultEl.className = "ping-result fail"; resultEl.title = e.message; }
        toast(e.message);
      }
      finally { button.disabled = false; button.textContent = old; }
    }
  } catch (error) { toast(error.message); }
});

boot();
