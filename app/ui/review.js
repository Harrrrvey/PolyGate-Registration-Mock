const $ = (selector) => document.querySelector(selector);
const content = $("#content");
const state = { token: null, me: null, term: null, tab: "catalog", q: "", trace: [], picker: null, preview: null };
let busy = false;
const groupPicker = $("#demo-group");
const autoSeconds = Number(groupPicker.dataset.autoSeconds);
for (let i = 1; i <= Number(groupPicker.dataset.max); i++) {
  groupPicker.add(new Option(`第 ${i} 组`, String(i)));
}
const pageURL = new URL(location.href);
groupPicker.value = pageURL.searchParams.get("group") ?? "0";
const groupName = () => groupPicker.selectedOptions[0]?.textContent;

async function loadGroup() {
  $("#sign-in").disabled = true;
  if (!groupPicker.value) throw new Error("链接中的演示组编号无效，请重新选择。");
  const shared = groupPicker.value === "0";
  $("#clock").textContent = "读取模拟时间…";
  $(".controls").hidden = autoSeconds > 0;
  $("#group-hint").textContent = shared
    ? "多人演示时请各选一个编号组，避免共用同一份名额和候补队列。"
    : "同组成员可共用当前链接。切换学生时保持组号不变，换组请先退出。" +
      (autoSeconds ? `有学生候补时，退课后约 ${autoSeconds} 秒自动补位，刷新「已选课与候补」查看结果。`
        : "退课后可在下方「场景控制」推进本组补位。");
  const ready = await api("GET", "/health/ready", undefined, { token: null });
  $("#sign-in").disabled = !ready.dev_login_enabled;
  if (!ready.dev_login_enabled) status("本地登录关闭。使用 python -m app.demo 启动评审模式。", true);
  else status(`${groupName()} · 选择学生身份开始评审。`);
}

groupPicker.addEventListener("change", () => run(async () => {
  pageURL.searchParams.set("group", groupPicker.value);
  history.replaceState(null, "", pageURL);
  state.trace = [];
  render();
  await loadGroup();
}));

function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[c]);
}
const raw = (value) => `<pre>${esc(JSON.stringify(value, null, 2))}</pre>`;
const scoped = (tail) => `/api/v1/semesters/${state.term}${tail}`;
const key = () => globalThis.crypto.randomUUID();

function status(text, error = false) {
  $("#status").textContent = text;
  $("#status").classList.toggle("error", error);
}
function opToken() {
  const token = $("#operator-token").value.trim();
  if (!token) throw new Error("请粘贴本次启动时生成的运维令牌。");
  return token;
}
async function api(method, path, body, { token = state.token, idem = false } = {}) {
  if (!groupPicker.value) throw new Error("请先选择有效的演示组。");
  const headers = { "X-Demo-Group": groupPicker.value };
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (idem) headers["Idempotency-Key"] = key();
  const url = new URL(path.slice(1), document.baseURI);
  const response = await fetch(url, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  if (response.ok && groupPicker.value !== "0" && response.headers.get("X-Demo-Group") !== groupPicker.value) {
    throw new Error("无法确认演示组，请检查网关是否转发 X-Demo-Group。");
  }
  const result = response.status === 204 ? null : await response.json();
  state.trace.unshift({ method, path, status: response.status, requestId: response.headers.get("X-Request-ID"),
    data: path.endsWith("/dev/mock-sessions") && response.ok ? { session: "已建立，令牌已省略" } : result });
  state.trace.length = Math.min(state.trace.length, 50);
  if (result?.meta?.business_time) $("#clock").textContent = result.meta.business_time;
  if (!response.ok) {
    const error = new Error(`${result?.error?.message ?? "请求失败"} · ${result?.error?.code ?? response.status}`);
    error.status = response.status;
    throw error;
  }
  return result?.data;
}
async function run(action) {
  if (busy) return;
  busy = true;
  groupPicker.disabled = true;
  try {
    await action();
  } catch (error) {
    if (error.status === 401 && state.token) clearSession();
    status(error.message, true);
    render();
  } finally {
    busy = false;
    groupPicker.disabled = Boolean(state.token);
  }
}
function clearSession() {
  Object.assign(state, { token: null, me: null, term: null, preview: null, picker: null });
  $("#student-label").textContent = "尚未登录";
  $("#sign-out").hidden = true;
}
async function loadCatalog() {
  const options = new URLSearchParams({ q: state.q });
  if (state.includeIneligible) options.set("eligible_only", "false");
  state.subjects = (await api("GET", scoped(`/subject-options?${options}`))).items;
}
async function refresh() {
  if (!state.token) { render(); return; }
  const [context, cart, registrations, waits, enrolled, notices, plan, adjustments, timetable] = await Promise.all([
    api("GET", scoped("/registration-context")), api("GET", scoped("/cart")), api("GET", scoped("/registrations")),
    api("GET", scoped("/waitlist-entries")), api("GET", scoped("/waitlist-entries?status=ENROLLED")),
    api("GET", "/api/v1/notifications"), api("GET", `/api/v1/me/study-plan?semester_id=${state.term}`),
    api("GET", "/api/v1/me/study-plan-adjustments"), api("GET", scoped("/timetable")),
  ]);
  Object.assign(state, { context, cart, registrations, waits, enrolled, notices: notices.items, plan, adjustments, timetable });
  await loadCatalog();
  render();
}
function button(action, label, id = "", primary = false, disabled = false) {
  return `<button type="button" data-action="${esc(action)}" data-id="${esc(id)}"${primary ? ' class="primary"' : ""}${disabled ? " disabled" : ""}>${esc(label)}</button>`;
}
function empty(message) { return `<p class="muted">${esc(message)}</p>`; }

function previewPanel() {
  const preview = state.preview;
  if (!preview) return "";
  const rows = preview.items.map((item) => `<p>${esc(item.subject_code)} · ${esc(item.expected_outcome)}</p>
    ${item.blockers.map((b) => `<p>${esc(b.message)}</p>`).join("")}`).join("");
  return `<div class="notice ${preview.can_submit ? "" : "blocked"}"><strong>${preview.can_submit ? "预览通过" : "预览有阻断项"}</strong>
    ${rows}${preview.blockers.map((b) => `<p>${esc(b.message)}</p>`).join("")}
    <p>正式学分 ${preview.credit_projection.registered_before} → ${preview.credit_projection.registered_after} · 候补 ${preview.credit_projection.waitlist_before} → ${preview.credit_projection.waitlist_after}</p>
    ${button("submit", "确认提交选课", "", true, !preview.can_submit)}</div>`;
}
function pickerPanel() {
  const picker = state.picker;
  if (!picker) return "";
  const group = picker.group;
  const options = group.allowed_combinations.map((ids, index) => {
    const description = ids.map((id) => {
      const component = group.components.find((c) => c.component_id === id);
      return `${component.type} ${id} (${component.meetings.map((m) => `${m.day} ${m.start}–${m.end}`).join(" / ")})`;
    }).join(" + ");
    const selected = picker.selected && ids.join(",") === picker.selected.join(",");
    return `<option value="${index}"${selected ? " selected" : ""}>${esc(description)}</option>`;
  }).join("");
  return `<div class="notice"><h3>${esc(picker.subject)} · ${esc(group.group_id)}</h3>
    <p>班组剩余 ${group.available_seats} · ${group.waitlist_enabled ? "开放候补" : "无候补"}</p>
    <label>教学组合<select id="combination">${options}</select></label>
    ${picker.mode === "swap" ? "" : `<label>满额时<select id="full-policy"><option value="REJECT">拒绝</option>
      <option value="WAITLIST_IF_AVAILABLE"${picker.onFull === "WAITLIST_IF_AVAILABLE" ? " selected" : ""}>允许候补</option></select></label>`}
    <div class="form-row">${button("pick-save", picker.mode === "swap" ? "预览换班" : "保存草稿", "", true)}
    ${button("pick-close", "关闭")}</div></div>`;
}
function catalog() {
  const ctx = state.context;
  const items = state.subjects.map((row) => {
    const e = row.eligibility_for_me;
    return `<article class="row"><div class="row-head"><h3>${esc(row.title)}</h3><span class="tag">${esc(row.subject_code)}</span></div>
      <p class="muted">${row.credits} 学分 · ${esc(row.tags.map((t) => t.display_name).join("、") || row.offering.registration_category)}</p>
      ${e.blockers.map((b) => `<p>${esc(b.message)}</p>`).join("")}
      ${button("choose", "查看班别", row.subject_code, false, !e.academically_eligible || !ctx.capabilities.edit_cart)}</article>`;
  }).join("");
  const cartItems = state.cart.items.map((item) => `<div class="row"><strong>${esc(item.subject_code)}</strong>
    <p>${esc(item.component_ids.join(" + "))} · ${item.on_full === "REJECT" ? "满额时拒绝" : "允许候补"}</p>
    <div class="form-row">${button("edit", "改组合", item.item_id)}${button("remove", "移除草稿", item.item_id)}</div></div>`).join("");
  return `<div class="grid"><section class="panel"><h2>课程目录</h2>
    <p class="muted">当前阶段 ${esc(ctx.phase ?? "—")} · ${ctx.can_submit_now ? "允许正式提交" : `尚不可提交，个人开始 ${esc(ctx.personal_opens_at ?? "—")}`}</p>
    <form id="search" class="form-row"><label>课号或名称<input name="q" value="${esc(state.q)}" placeholder="例如 APSS1A07"></label>
      <label>显示范围<select name="visibility"><option value="eligible">本人符合资格</option>
      <option value="all"${state.includeIneligible ? " selected" : ""}>全部及禁选原因</option></select></label>
      <button>搜索</button></form>${items || empty("没有匹配课程。")}</section>
    <section class="panel"><h2>购物车</h2><p class="muted">正式 ${ctx.credit_limits.registered_credits}/${ctx.credit_limits.max_registered_credits} 学分 · 候补 ${ctx.credit_limits.waitlisted_credits}/${ctx.credit_limits.max_waitlist_credits} 学分</p>
    ${pickerPanel()}${cartItems || empty("购物车为空。")}${button("preview", "预览本次选课", "", true, !state.cart.items.length)}
    ${previewPanel()}</section></div>`;
}
function records() {
  const registrations = state.registrations.map((row) => `<article class="row"><h3>${esc(row.subject_code)} · ${esc(row.subject.title)}</h3>
    <p>${esc(row.component_ids.join(" + "))} · ${esc(row.source)}</p>
    <div class="form-row">${button("drop", "预览退选", row.registration_id)}${button("swap", "选择新班别", row.registration_id)}</div></article>`).join("");
  const waits = [...state.waits, ...state.enrolled].map((row) => `<article class="row"><h3>${esc(row.subject_code)}</h3>
    <p>${row.status === "WAITLISTED" ? `候补第 ${row.queue_position} 位` : "已补位注册"} · ${esc(row.component_ids.join(" + "))}</p>
    ${(row.last_blockers ?? []).map((b) => `<p class="muted">${esc(b.message)}</p>`).join("")}
    ${row.status === "WAITLISTED" ? button("cancel-wait", "预览取消候补", row.entry_id) : ""}</article>`).join("");
  const notices = state.notices.map((note) => `<div class="row"><strong>${esc(note.subject)}</strong><p>${esc(note.body)}</p>
    ${note.read_at ? '<span class="pill">已读</span>' : button("read", "标为已读", note.notification_id)}</div>`).join("");
  const timetable = state.timetable.map((m) => `<p>${esc(m.subject_code)} · ${esc(m.day)} ${esc(m.start)}–${esc(m.end)} · ${esc(m.venue)}</p>`).join("");
  return `<div class="grid"><section class="panel"><h2>已注册课程</h2>${pickerPanel()}${registrations || empty("暂无正式注册。")}
    <details class="row"><summary>正式课表</summary>${timetable || empty("暂无上课安排。")}</details></section>
    <section class="panel"><div class="row-head"><h2>候补与通知</h2>${button("refresh", "刷新")}</div>
    ${waits || empty("暂无活动或已补位候补。")}<h3>模拟邮件</h3>${notices || empty("暂无通知。")}</section></div>`;
}
function plan() {
  const items = state.plan.items.map((item) => `<article class="row"><h3>${esc(item.subject_code)}</h3>
    <p>原定 ${esc(item.original_semester_id)} → 目标 ${esc(item.target_semester_id)}</p>
    <p class="muted">${esc(item.scheduling_status)} · ${esc(item.academic_status)}</p></article>`).join("");
  const approvals = state.adjustments.map((row) => `<details class="row"><summary>${esc(row.type)} · ${esc(row.approval.approval_reference)} · ${esc(row.application_status)}</summary>${raw(row)}</details>`).join("");
  return `<div class="grid"><section class="panel"><h2>当前学期个人计划</h2>${items || empty("没有本学期计划项。")}</section>
    <section class="panel"><h2>提前／延后批准</h2>${approvals || empty("暂无批准记录。")}</section></div>`;
}
function trace() {
  const rows = state.trace.map((item) => `<details class="row"><summary>${item.status} · ${esc(item.method)} ${esc(item.path)}</summary>
    <p class="muted">请求 ID ${esc(item.requestId)}</p>${raw(item.data)}</details>`).join("");
  return `<section class="panel"><div class="row-head"><h2>API 记录</h2>${button("clear-trace", "清除记录")}</div>
    <p class="muted">最近 50 条调用，可展开查看真实响应。</p>${rows || empty("暂无调用。")}</section>`;
}
function render() {
  for (const tab of document.querySelectorAll("[data-tab]")) {
    if (tab.dataset.tab === state.tab) tab.setAttribute("aria-current", "page");
    else tab.removeAttribute("aria-current");
  }
  if (state.tab === "trace") content.innerHTML = trace();
  else if (!state.me) content.innerHTML = '<section class="panel"><h2>选择模拟学生</h2><p class="muted">主场景已准备两门注册课、一门可选课和一门满额候补课。</p></section>';
  else if (state.tab === "catalog") content.innerHTML = catalog();
  else if (state.tab === "records") content.innerHTML = records();
  else content.innerHTML = plan();
}
function confirm(title, details) {
  const dialog = $("#dialog");
  $("#dialog-title").textContent = title;
  $("#dialog-detail").innerHTML = details;
  dialog.returnValue = "cancel";
  return new Promise((resolve) => {
    dialog.addEventListener("close", () => resolve(dialog.returnValue === "confirm"), { once: true });
    dialog.showModal();
  });
}
async function choose(mode, subject, record) {
  const groups = await api("GET", scoped(`/subjects/${subject}/groups`));
  const group = groups.find((g) => g.group_id === record?.group_id) ?? groups[0];
  if (!group) throw new Error("此科目没有可选班组。");
  state.picker = { mode, subject, record, selected: record?.component_ids, onFull: record?.on_full,
    group: await api("GET", scoped(`/subject-groups/${group.group_id}`)) };
  render();
}
async function confirmedAction(title, prefix, previewPath, submitPath, body) {
  const preview = await api("POST", `${prefix}/${previewPath}`, body);
  if (!preview.can_submit) throw new Error(preview.blockers.map((b) => b.message).join(" · "));
  if (!await confirm(title, `<p>当前组合 ${esc(preview.target_state.component_ids.join(" + "))}</p>
    ${body?.component_ids ? `<p>目标组合 ${esc(body.component_ids.join(" + "))}</p>` : ""}
    <p>正式学分 ${preview.credit_projection.registered_before} → ${preview.credit_projection.registered_after}</p>
    <p>候补学分 ${preview.credit_projection.waitlist_before} → ${preview.credit_projection.waitlist_after}</p>`)) return;
  await api("POST", `${prefix}/${submitPath}`, { preview_id: preview.preview_id, user_confirmed: true }, { idem: true });
  state.picker = null;
  state.preview = null;
  await refresh();
  status(`${title}成功。`);
}
const actions = {
  choose: (id) => choose("add", id),
  edit: (id) => { const row = state.cart.items.find((i) => i.item_id === id); return choose("edit", row.subject_code, row); },
  swap: (id) => { const row = state.registrations.find((r) => r.registration_id === id); return choose("swap", row.subject_code, row); },
  "pick-close": () => { state.picker = null; render(); },
  "pick-save": async () => {
    const { mode, subject, record, group } = state.picker;
    const component_ids = group.allowed_combinations[Number($("#combination").value)];
    if (mode === "swap") {
      return confirmedAction("换班", `/api/v1/registrations/${record.registration_id}`, "component-change-previews",
        "component-changes", { group_id: group.group_id, component_ids });
    }
    const on_full = $("#full-policy").value;
    if (mode === "edit") {
      await api("PATCH", scoped(`/cart/items/${record.item_id}`), {
        component_ids, on_full, expected_cart_version: state.cart.version,
      });
    } else {
      await api("POST", scoped("/cart/items"), { subject_code: subject, group_id: group.group_id, component_ids, on_full });
    }
    state.picker = null;
    state.preview = null;
    await refresh();
    status("已保存购物车草稿。");
  },
  remove: async (id) => {
    await api("DELETE", scoped(`/cart/items/${id}?expected_cart_version=${state.cart.version}`));
    state.preview = null;
    await refresh();
    status("已移除草稿项。");
  },
  preview: async () => {
    state.preview = await api("POST", scoped("/cart/previews"), { cart_version: state.cart.version });
    render();
    status("已生成预览。");
  },
  submit: async () => {
    const preview = state.preview;
    const summary = preview.items.map((item) => {
      const row = state.cart.items.find((i) => i.item_id === item.item_id);
      return `<p>${esc(item.subject_code)} · ${esc(row.component_ids.join(" + "))} · ${esc(item.expected_outcome)}</p>`;
    }).join("");
    if (!await confirm("确认模拟选课", summary + "<p>候补需要等补位成功后才计入正式课表。</p>")) return;
    const result = await api("POST", scoped("/cart/submissions"), {
      preview_id: preview.preview_id, cart_version: preview.cart_version, user_confirmed: true,
    }, { idem: true });
    state.preview = null;
    await refresh();
    status(`提交成功 · 参考号 ${result.reference_number}`);
  },
  drop: (id) => confirmedAction("退选", `/api/v1/registrations/${id}`, "drop-previews", "drops"),
  "cancel-wait": (id) => confirmedAction("取消候补", `/api/v1/waitlist-entries/${id}`, "cancellation-previews", "cancellations"),
  read: async (id) => { await api("PATCH", `/api/v1/notifications/${id}`, { read: true }); await refresh(); status("已标记为已读。"); },
  refresh,
  "clear-trace": () => { state.trace = []; render(); },
};

document.addEventListener("click", (event) => {
  const tab = event.target.closest("[data-tab]");
  if (tab && !busy) { state.tab = tab.dataset.tab; state.picker = null; render(); }
  const button = event.target.closest("[data-action]");
  if (button) run(() => actions[button.dataset.action](button.dataset.id));
});
document.addEventListener("submit", (event) => {
  if (event.target.id !== "search") return;
  event.preventDefault();
  const form = new FormData(event.target);
  run(async () => {
    state.q = form.get("q");
    state.includeIneligible = form.get("visibility") === "all";
    await loadCatalog();
    render();
  });
});
$("#sign-in").addEventListener("click", () => run(async () => {
  if (state.token) await api("DELETE", "/api/v1/dev/mock-sessions/current");
  clearSession();
  const session = await api("POST", "/api/v1/dev/mock-sessions", { student_id: $("#identity").value }, { token: null });
  state.token = session.access_token;
  const [me, semesters] = await Promise.all([api("GET", "/api/v1/me"), api("GET", "/api/v1/semesters")]);
  state.term = semesters[0].semester_id;
  Object.assign(state, { tab: "catalog", q: "", includeIneligible: false });
  await refresh();
  state.me = me;
  $("#student-label").textContent = `${me.netid} · ${me.academic_career} / ${me.award_level}`;
  $("#sign-out").hidden = false;
  status(`${groupName()} · 模拟会话已建立。`);
  render();
}));
$("#sign-out").addEventListener("click", () => run(async () => {
  await api("DELETE", "/api/v1/dev/mock-sessions/current");
  clearSession();
  status("模拟会话已结束。");
  render();
}));
$("#advance").addEventListener("click", () => run(async () => {
  const token = opToken();
  const live = await api("GET", "/health/live", undefined, { token: null });
  const target = live.next_top_up_at;
  if (!target) throw new Error("本场景的候补队列已经关闭。");
  const result = await api("POST", "/internal/mock-clock/advances", { to_business_time: target }, { token, idem: true });
  state.preview = null;
  await refresh();
  status(`时钟已推进 · 执行 ${result.top_up_run_ids.length} 轮补位。`);
}));
$("#reset").addEventListener("click", () => run(async () => {
  const token = opToken();
  if (!await confirm(`重置${groupName()}`, "<p>本轮模拟选课、候补和会话会重置为初始样例。</p>")) return;
  const ready = await api("GET", "/health/ready", undefined, { token: null });
  await api("POST", `/internal/mock-scenarios/${ready.scenario_id}/reset`,
    { expected_generation: ready.generation }, { token, idem: true });
  clearSession();
  state.trace = [];
  status("已重置，请重新选择模拟学生。");
  render();
}));
render();
run(loadGroup);
