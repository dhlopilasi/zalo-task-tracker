// Trang Việc: đầu trang là ngày hôm nay và 3 con số (quá hạn, hôm nay, tuần này); việc của tôi theo nhóm hạn
// trên một trục thời gian; bấm dòng để xem tin gốc và thao tác (Xong, Hoãn, Không phải task, Không phải tôi);
// cột phụ "Mọi người" (thanh ngang: đen đang mở, đỏ quá hạn); cuối trang việc đã đóng và tin AI loại.
// Mọi chữ từ tin nhắn chỉ vào DOM qua el()/textContent. Mọi phép tính ngày theo giờ Việt Nam (UTC+7, không đổi giờ).
import {
  api, el, emptyState, errorState, fmtRelative, fmtTime, joinMeta, loadingState, onRefresh, routeParam, toast, vnParts,
} from "./core.js";

/* ---------- Giờ Việt Nam ---------- */

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const VN_OFFSET_HOURS = 7;   // Asia/Ho_Chi_Minh luôn là +07:00

/** Thời điểm y-m-d h:min theo giờ Việt Nam (ngày/giờ tràn được Date.UTC tự cộng dồn). */
function vnAt(year, month, day, hour = 0, minute = 0) {
  return new Date(Date.UTC(year, month - 1, day, hour - VN_OFFSET_HOURS, minute));
}

/** Ngày hôm nay theo giờ Việt Nam dạng số; dow: 0 = Chủ nhật … 6 = thứ Bảy. */
function vnToday(now) {
  const p = vnParts(now);
  const year = Number(p.year);
  const month = Number(p.month);
  const day = Number(p.day);
  return { year, month, day, dow: new Date(Date.UTC(year, month - 1, day)).getUTCDay() };
}

/** 00:00 (giờ VN) của hôm nay + addDays. */
export function vnMidnight(now, addDays = 0) {
  const t = vnToday(now);
  return vnAt(t.year, t.month, t.day + addDays);
}

/** 00:00 thứ Hai tuần sau (hôm nay là thứ Hai thì là thứ Hai tuần sau, không phải hôm nay). */
export function nextMonday(now) {
  const t = vnToday(now);
  return vnAt(t.year, t.month, t.day + ((8 - t.dow) % 7 || 7));
}

/** 00:00 thứ Hai của tuần này. */
export function thisMonday(now) {
  const t = vnToday(now);
  return vnAt(t.year, t.month, t.day - ((t.dow + 6) % 7));
}

/** "2026-12-30T09:00:00+07:00": ISO theo giờ VN, bỏ giây. */
export function toVnIso(date) {
  const p = vnParts(date);
  return `${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}:00+07:00`;
}

/** Giá trị cho <input type=datetime-local>, hiểu là giờ VN dù trình duyệt đặt múi giờ khác. */
export function toLocalInput(date) {
  const p = vnParts(date);
  return `${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}`;
}

/** Ngược lại: "2026-12-30T09:00" (giờ VN) → ISO +07:00; sai dạng → null. */
export function fromLocalInput(value) {
  const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::\d{2}(?:\.\d+)?)?$/.exec(value || "");
  return m ? `${m[1]}-${m[2]}-${m[3]}T${m[4]}:${m[5]}:00+07:00` : null;
}

function parseDate(iso) {
  if (!iso) return null;
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? null : date;
}

/** Nhóm hạn của một việc: "overdue" | "today" | "week" (trước 00:00 thứ Hai tới) | "later" | "none". */
export function groupOf(task, now = new Date()) {
  const due = parseDate(task && task.deadline);
  if (!due) return "none";
  if (due < now) return "overdue";
  if (due < vnMidnight(now, 1)) return "today";
  if (due < nextMonday(now)) return "week";
  return "later";
}

/** Các lựa chọn Hoãn tại thời điểm now; "17:00 hôm nay" bị bỏ khi đã qua 17:00. */
export function snoozePresets(now = new Date()) {
  const t = vnToday(now);
  const presets = [{ key: "hour", label: "1 giờ nữa", date: new Date(Math.floor((now.getTime() + HOUR) / MINUTE) * MINUTE) }];
  const five = vnAt(t.year, t.month, t.day, 17, 0);
  if (now < five) presets.push({ key: "five", label: "17:00 hôm nay", date: five });
  presets.push({ key: "tomorrow", label: "9:00 mai", date: vnAt(t.year, t.month, t.day + 1, 9, 0) });
  presets.push({ key: "monday", label: "9:00 thứ Hai tới", date: new Date(nextMonday(now).getTime() + 9 * HOUR) });
  return presets.map((p) => ({ key: p.key, label: p.label, iso: toVnIso(p.date) }));
}

const WEEKDAY_FULL = { T2: "Thứ Hai", T3: "Thứ Ba", T4: "Thứ Tư", T5: "Thứ Năm", T6: "Thứ Sáu", T7: "Thứ Bảy",
  CN: "Chủ nhật" };

/** "Thứ Ba, 29/12" theo giờ Việt Nam. */
export function fmtToday(now = new Date()) {
  const p = vnParts(now);
  return `${WEEKDAY_FULL[p.weekday] || p.weekday}, ${p.day}/${p.month}`;
}

/** Hạn tương đối gọn cho cột giờ: "quá 13 giờ", "còn 2 giờ", "còn 45 phút" (bỏ phút khi đã tính bằng giờ). */
export function shortRelative(iso, now = new Date()) {
  return fmtRelative(iso, now).replace(/^quá hạn (?=\d)/, "quá ").replace(/ (\d+) giờ \d+ phút$/, " $1 giờ");
}

/* ---------- Dữ liệu ---------- */

const GROUPS = [
  ["overdue", "Quá hạn"],
  ["today", "Hôm nay"],
  ["week", "Tuần này"],
  ["later", "Sau đó"],
  ["none", "Chưa có hạn"],
];
const STATUS_LABEL = { open: "đang mở", done: "đã xong", dismissed: "đã bỏ qua" };

const isMine = (t) => t.kind === "mine" || t.kind === "delegated";
const personLabel = (name) => (name === "All" ? "@All" : name);

async function fetchAll() {
  const [tasks, rejected, overview] = await Promise.all([
    api("/api/tasks"),
    api("/api/ai/rejected").catch(() => ({ items: [] })),   // phần phụ: lỗi thì chỉ ẩn mục này
    api("/api/overview").catch(() => null),
  ]);
  return {
    tasks: Array.isArray(tasks && tasks.tasks) ? tasks.tasks : [],
    rejected: Array.isArray(rejected && rejected.items) ? rejected.items : [],
    me: overview && overview.me ? overview.me : "",
    messages: overview && Number.isInteger(overview.messages) ? overview.messages : null,
  };
}

/** Thống kê "Mọi người" từ việc kind=other: mỗi người được giao một dòng. */
function peopleStats(tasks, now) {
  const weekStart = thisMonday(now);
  const stats = new Map();
  for (const task of tasks) {
    if (task.kind !== "other") continue;
    for (const name of new Set(task.assignees || [])) {
      if (!stats.has(name)) stats.set(name, { name, open: 0, overdue: 0, doneWeek: 0, tasks: [] });
      const s = stats.get(name);
      s.tasks.push(task);
      if (task.status === "open") {
        s.open += 1;
        if (groupOf(task, now) === "overdue") s.overdue += 1;
      } else if (task.status === "done") {
        const updated = parseDate(task.updated_at);
        if (updated && updated >= weekStart) s.doneWeek += 1;
      }
    }
  }
  return [...stats.values()].sort((a, b) => b.open - a.open || b.overdue - a.overdue
    || a.name.localeCompare(b.name, "vi"));
}

/**
 * Dấu vân tay: giống nhau thì lần làm mới chỉ cập nhật chữ (hạn tương đối, ngày, số tin đã lưu), không dựng lại DOM.
 * Không gồm data.messages: tin mới đến liên tục, vẽ lại cả trang sẽ đóng ô chọn giờ Hoãn và làm mất focus.
 */
function signature(data, now) {
  return JSON.stringify([data.tasks, data.rejected, data.me, data.tasks.map((t) => groupOf(t, now)),
    vnMidnight(now).getTime()]);
}

/* ---------- Trang ---------- */

/** Render trang Việc vào view (do router cấp). */
export async function renderTasks(view) {
  const s = {
    view,
    data: null,
    sig: "",
    seq: 0,
    openId: null,          // dòng đang mở (một dòng một lúc)
    snoozeOpen: false,     // khung Hoãn của dòng đang mở
    contexts: new Map(),   // id → tin ngữ cảnh đã tải
    body: null,            // {id, sig, node}: phần mở rộng đang hiện, giữ nguyên qua lần làm mới
    person: null,          // tên đang chọn ở "Mọi người"
    closedOpen: false,
    rejectedOpen: false,
    targetId: null,        // #viec/<id>
    pendingFocus: null,    // các data-focus-key thử focus sau lần vẽ tới
  };
  // đăng ký trước mọi await: handler gắn đúng vào trang này
  onRefresh(() => load(s));

  // đầu trang: tiêu đề cho trình đọc màn hình, lời chào + ngày thật to, 3 con số bên phải
  s.title = el("h1", { class: "visually-hidden", tabindex: "-1" }, "Việc của tôi");
  s.hello = el("span", { class: "mast-hello" }, "Hôm nay là");
  s.date = el("span", { class: "mast-day" }, fmtToday());
  s.tally = el("div", { class: "tally", hidden: true });
  s.content = el("div", { class: "tasks-content" }, loadingState());
  view.append(el("div", { class: "masthead" }, s.title, el("p", { class: "mast-date" }, s.hello, s.date), s.tally),
    s.content);

  const raw = routeParam();
  if (/^\d{1,19}$/.test(raw)) s.targetId = Number(raw);

  await load(s, { force: true });
}

/** Tải lại dữ liệu. force: luôn vẽ lại (sau thao tác); không thì chỉ vẽ khi dữ liệu đổi. */
async function load(s, { force = false } = {}) {
  const seq = ++s.seq;
  let data;
  try {
    data = await fetchAll();
  } catch (error) {
    if (seq !== s.seq || !s.view.isConnected) return;
    if (!s.data) {
      s.content.replaceChildren(errorState(error, () => {
        s.content.replaceChildren(loadingState());
        load(s, { force: true });
      }));
    } else if (force) {
      toast(error.message, "error");
    }
    return;
  }
  if (seq !== s.seq || !s.view.isConnected) return;   // có lần tải mới hơn, hoặc đã rời trang
  const first = !s.data;
  s.data = data;
  if (first && s.targetId !== null) aimAtTarget(s);
  const now = new Date();
  const sig = signature(data, now);
  if (!force && sig === s.sig) {
    updateLive(s, now);
    return;
  }
  s.sig = sig;
  paint(s, now);
  if (first && s.targetId !== null) scrollToTarget(s);
}

/* ---------- #viec/<id> ---------- */

function aimAtTarget(s) {
  const task = s.data.tasks.find((t) => t.id === s.targetId);
  if (!task) {
    toast(`Không tìm thấy việc #${s.targetId}.`, "error");
    s.targetId = null;
    return;
  }
  if (isMine(task) && task.status === "open") s.openId = task.id;
  else if (isMine(task)) s.closedOpen = true;
  else s.person = (task.assignees || [])[0] || null;
}

function scrollToTarget(s) {
  const row = s.view.querySelector(`[data-target-row="${s.targetId}"]`);
  if (!row) return;
  row.scrollIntoView?.({ block: "start" });
  const focusable = row.querySelector(".row-btn") || row;
  if (focusable === row) row.setAttribute("tabindex", "-1");
  focusable.focus({ preventScroll: true });
}

/* ---------- Vẽ ---------- */

function paint(s, now = new Date()) {
  const scrollY = window.scrollY;
  const active = document.activeElement;
  const activeInView = active && active !== document.body && s.view.contains(active) ? active : null;
  const focusKeys = s.pendingFocus || (activeInView && activeInView.dataset.focusKey
    ? [activeInView.dataset.focusKey] : []);
  s.pendingFocus = null;

  const { tasks } = s.data;
  const mine = tasks.filter((t) => isMine(t) && t.status === "open");
  if (s.openId !== null && !mine.some((t) => t.id === s.openId)) closeState(s);
  const buckets = new Map(GROUPS.map(([key]) => [key, []]));
  for (const task of mine) buckets.get(groupOf(task, now)).push(task);
  paintMast(s, buckets, now);

  const main = el("div", { class: "col-main" }, ...mainSections(s, buckets, now), ...closedSections(s));
  const side = el("aside", { class: "col-side", "aria-labelledby": "people-title" }, peoplePanel(s, now),
    aiNote(s));
  const sideTop = s.content.querySelector(".col-side")?.scrollTop || 0;
  s.content.replaceChildren(el("div", { class: "cols" }, main, side));
  side.scrollTop = sideTop;   // cột "Mọi người" cuộn riêng: vẽ lại không nhảy về đầu

  // giữ focus: phần mở rộng được dùng lại thì phần tử cũ còn trong DOM; nút khác tìm theo data-focus-key
  if (activeInView && activeInView.isConnected && !focusKeys.length) {
    activeInView.focus({ preventScroll: true });
  } else if (focusKeys.length) {
    focusByKey(s, focusKeys);
  }
  if (window.scrollY !== scrollY) window.scrollTo(0, scrollY);
}

function focusByKey(s, keys) {
  const nodes = [...s.view.querySelectorAll("[data-focus-key]")];
  for (const key of keys) {
    if (key === "title") {
      s.title.focus({ preventScroll: true });
      return;
    }
    const node = nodes.find((n) => n.dataset.focusKey === key);
    if (node) {
      node.focus({ preventScroll: true });
      return;
    }
  }
}

/** Lời chào, ngày hôm nay và 3 con số; cùng quy tắc nhóm với danh sách bên dưới. */
function paintMast(s, buckets, now) {
  s.hello.textContent = s.data.me ? `Chào ${s.data.me}, hôm nay là` : "Hôm nay là";
  s.date.textContent = fmtToday(now);
  s.tally.replaceChildren(...[["overdue", "Quá hạn"], ["today", "Hôm nay"], ["week", "Tuần này"]].map(([key, label]) => {
    const count = buckets.get(key).length;
    return el("p", { class: ["tally-item", key === "overdue" && count && "is-overdue"], "data-tally": key },
      el("span", { class: "tally-num" }, String(count)), el("span", { class: "tally-label" }, label));
  }));
  s.tally.hidden = false;
}

/** Lần làm mới mà dữ liệu không đổi: chỉ cập nhật chữ "còn …/quá hạn …" và các lựa chọn Hoãn. */
function updateLive(s, now) {
  for (const node of s.view.querySelectorAll("[data-deadline]")) {
    node.textContent = fmtRelative(node.dataset.deadline, now);
  }
  for (const node of s.view.querySelectorAll("[data-rel]")) {
    node.textContent = shortRelative(node.dataset.rel, now);
  }
  s.date.textContent = fmtToday(now);
  const saved = s.view.querySelector(".ai-note-saved");
  if (saved) saved.textContent = savedText(s.data.messages);
  const presetBox = s.view.querySelector(".snooze-presets");
  if (presetBox && s.body && s.snoozeOpen) {
    const task = s.data.tasks.find((t) => t.id === s.body.id);
    const keys = snoozePresets(now).map((p) => p.key).join();
    if (task && presetBox.dataset.keys !== keys) fillPresets(s, task, presetBox);
  }
}

function deadlineText(task, now) {
  if (!task.deadline) return null;
  const overdue = groupOf(task, now) === "overdue";
  return el("span", { class: overdue ? "overdue" : null, "data-deadline": task.deadline },
    fmtRelative(task.deadline, now));
}

function notes(task) {
  const list = [];
  if ((task.assignees || []).includes("All")) list.push("@All");
  if (task.needs_confirm) list.push("cần xác nhận");
  if (task.deadline_inferred && task.deadline) list.push("giờ ước đoán");
  if (task.urgent) list.push(el("span", { class: "note-urgent" }, "gấp"));
  if (task.source === "ai") list.push("AI xác nhận");
  return list;
}

/** Dòng phụ: "từ <b>Người</b> · Nhóm · ghi chú" (việc tôi giao: "bạn giao cho <b>Người</b>"). */
function mainMeta(task) {
  const who = task.kind === "delegated"
    ? el("span", null, "bạn giao cho ", el("b", null, (task.assignees || []).map(personLabel).join(", ") || "người nhận"))
    : task.assigner ? el("span", null, "từ ", el("b", null, task.assigner)) : null;
  return joinMeta(who, task.group_name, notes(task));
}

/**
 * Cột giờ của trục: dòng đậm + dòng nhỏ.
 * Quá hạn / hôm nay: giờ hạn (ngày khác thì dd/mm) + "quá 2 giờ"/"còn 2 giờ" (cập nhật mỗi lần làm mới);
 * tuần này: thứ + giờ; sau đó: ngày + thứ giờ; chưa có hạn: "—" + "chưa rõ".
 */
function whenCell(task, group, now) {
  const p = vnParts(task.deadline);
  if (!p) {
    return el("span", { class: "when" }, el("span", { class: "when-main" }, "—"),
      el("span", { class: "when-sub" }, "chưa rõ"));
  }
  const clock = `${p.hour}:${p.minute}`;
  const date = `${p.day}/${p.month}`;
  let main;
  let sub;
  if (group === "overdue" || group === "today") {
    const t = vnParts(now);
    main = p.year === t.year && p.month === t.month && p.day === t.day ? clock : date;
    sub = el("span", { class: "when-sub", "data-rel": task.deadline }, shortRelative(task.deadline, now));
  } else if (group === "week") {
    main = p.weekday;
    sub = el("span", { class: "when-sub" }, clock);
  } else {
    main = date;
    sub = el("span", { class: "when-sub" }, `${p.weekday} ${clock}`);
  }
  return el("span", { class: "when", title: `Hạn ${fmtTime(task.deadline)}` }, el("span", { class: "when-main" }, main), sub);
}

function mainSections(s, buckets, now) {
  if (![...buckets.values()].some((items) => items.length)) {
    return [el("section", { class: "section" }, emptyState("Chưa có việc nào của bạn."))];
  }
  const sections = [];
  for (const [key, label] of GROUPS) {
    const items = buckets.get(key);
    if (!items.length) continue;
    const titleId = `group-${key}`;
    sections.push(el("section", { class: "section", "aria-labelledby": titleId, "data-group": key },
      el("h2", { class: ["section-title", key === "overdue" && "is-overdue"], id: titleId },
        label, el("span", { class: "count" }, String(items.length))),
      el("ul", { class: "list timeline" }, items.map((task) => taskRow(s, task, key, now)))));
  }
  return sections;
}

function taskRow(s, task, group, now) {
  const open = s.openId === task.id;
  const button = el("button", {
    type: "button",
    class: "row-btn",
    "aria-expanded": String(open),
    "aria-controls": open ? `task-body-${task.id}` : null,
    "data-focus-key": `row-${task.id}`,
    onclick: () => toggleRow(s, task.id),
  },
  // thứ tự DOM: tên việc trước (trình đọc màn hình đọc tên trước), CSS đặt cột giờ sang trái
  el("span", { class: "row-title" }, task.title),
  el("span", { class: "row-meta" }, mainMeta(task)),
  whenCell(task, group, now));
  const row = el("li", { class: ["row", "task-row", group === "overdue" && "is-late",
    task.kind === "delegated" && "is-waiting", s.targetId === task.id && "is-target"],
  "data-task-row": task.id, "data-target-row": task.id }, button);
  if (open) row.append(bodyFor(s, task));
  return row;
}

function closeState(s) {
  s.openId = null;
  s.snoozeOpen = false;
  s.body = null;
}

function toggleRow(s, id) {
  const previous = s.openId;
  if (previous !== null) {
    const row = s.view.querySelector(`[data-task-row="${previous}"]`);
    row?.querySelector(".row-body")?.remove();
    const button = row?.querySelector(".row-btn");
    button?.setAttribute("aria-expanded", "false");
    button?.removeAttribute("aria-controls");
  }
  closeState(s);
  if (previous === id) return;
  const task = s.data.tasks.find((t) => t.id === id);
  const row = s.view.querySelector(`[data-task-row="${id}"]`);
  if (!task || !row) return;
  s.openId = id;
  const button = row.querySelector(".row-btn");
  button.setAttribute("aria-expanded", "true");
  button.setAttribute("aria-controls", `task-body-${id}`);
  row.append(bodyFor(s, task));
}

/* ---------- Phần mở rộng của một dòng ---------- */

const bodySig = (task) => JSON.stringify([task.status, task.kind, task.needs_confirm, task.deadline,
  task.deadline_inferred, task.ai_note]);

/** Dùng lại phần mở rộng cũ nếu việc không đổi: giữ ô ngày giờ đang nhập, khung Hoãn, focus. */
function bodyFor(s, task) {
  const sig = bodySig(task);
  if (s.body && s.body.id === task.id && s.body.sig === sig) return s.body.node;
  const node = buildBody(s, task);
  s.body = { id: task.id, sig, node };
  return node;
}

function buildBody(s, task) {
  const contextBox = el("div", { class: "task-context" });
  const cached = s.contexts.get(task.id);
  if (cached) contextBox.append(contextList(cached));
  else loadContext(s, task.id, contextBox);

  const facts = el("p", { class: "task-facts" }, joinMeta(
    task.deadline ? `Hạn ${fmtTime(task.deadline)}` : "Chưa có hạn",
    task.deadline && task.deadline_inferred ? "giờ ước đoán" : null,
    task.ai_note ? `AI: ${task.ai_note}` : null));

  const snoozeId = `snooze-${task.id}`;
  const snooze = buildSnooze(s, task, snoozeId);
  const snoozeButton = el("button", {
    type: "button", class: "btn", "aria-expanded": String(s.snoozeOpen), "aria-controls": snoozeId,
    onclick: () => {
      s.snoozeOpen = !s.snoozeOpen;
      snoozeButton.setAttribute("aria-expanded", String(s.snoozeOpen));
      snooze.hidden = !s.snoozeOpen;
      if (s.snoozeOpen) {
        fillPresets(s, task, snooze.querySelector(".snooze-presets"));
        snooze.querySelector("button")?.focus();
      }
    },
  }, "Hoãn");

  const actions = el("div", { class: "row-actions" },
    el("button", { type: "button", class: "btn btn-primary",
      onclick: (e) => act(s, task.id, { status: "done" }, "Đã đánh dấu xong.", e.currentTarget) }, "Xong"),
    snoozeButton,
    el("button", { type: "button", class: "btn",
      onclick: (e) => act(s, task.id, { status: "dismissed" }, "Đã bỏ qua: không phải task.", e.currentTarget) },
    "Không phải task"),
    task.needs_confirm
      ? el("button", { type: "button", class: "btn",
        onclick: (e) => act(s, task.id, { not_me: true }, "Đã chuyển sang việc của người khác.", e.currentTarget) },
      "Không phải tôi")
      : null);

  return el("div", { class: "row-body", id: `task-body-${task.id}` }, contextBox, facts, actions, snooze);
}

async function loadContext(s, id, box) {
  box.replaceChildren(loadingState("Đang tải tin…"));
  try {
    const data = await api(`/api/tasks/${id}/context`);
    const messages = Array.isArray(data && data.messages) ? data.messages : [];
    s.contexts.set(id, messages);
    box.replaceChildren(contextList(messages));
  } catch (error) {
    box.replaceChildren(errorState(error, () => loadContext(s, id, box)));
  }
}

function contextList(messages) {
  if (!messages.length) return el("p", { class: "muted" }, "Không tìm thấy tin gốc.");
  return el("ol", { class: "context", "aria-label": "Tin gốc và các tin trước đó" }, messages.map((m) =>
    el("li", { class: ["msg", m.is_target && "is-target"] },
      el("span", { class: "msg-meta" }, joinMeta(m.sender_name, fmtTime(m.timestamp), m.is_target ? "tin gốc" : null)),
      el("span", { class: "msg-text" }, m.message_content))));
}

function buildSnooze(s, task, id) {
  const inputId = `snooze-at-${task.id}`;
  const current = parseDate(task.deadline);
  const fallback = snoozePresets().find((p) => p.key === "tomorrow").iso;
  const input = el("input", { type: "datetime-local", id: inputId, step: "60",
    value: toLocalInput(current && current > new Date() ? current : new Date(fallback)) });
  const save = el("button", { type: "button", class: "btn", onclick: (e) => {
    const iso = fromLocalInput(input.value);
    if (!iso) {
      toast("Chọn ngày và giờ trước đã.", "error");
      input.focus();
      return;
    }
    if (new Date(iso) <= new Date()) {
      toast("Hãy chọn thời điểm trong tương lai.", "error");
      input.focus();
      return;
    }
    act(s, task.id, { deadline: iso }, `Đã dời hạn đến ${fmtTime(iso)}.`, e.currentTarget);
  } }, "Lưu hạn");
  const presets = el("div", { class: "snooze-presets" });
  if (s.snoozeOpen) fillPresets(s, task, presets);
  return el("div", { class: "snooze", id, role: "group", "aria-label": "Hoãn đến", hidden: !s.snoozeOpen },
    presets,
    el("div", { class: "snooze-custom" },
      el("label", { class: "field-label", for: inputId }, "Chọn ngày giờ"),
      el("div", { class: "inline" }, input, save)));
}

function fillPresets(s, task, box) {
  const presets = snoozePresets();
  box.dataset.keys = presets.map((p) => p.key).join();
  box.replaceChildren(...presets.map((p) => el("button", {
    type: "button", class: "btn", title: fmtTime(p.iso),
    onclick: (e) => {
      // tính lại lúc bấm: khung có thể đã mở từ lâu
      const fresh = snoozePresets().find((x) => x.key === p.key);
      if (!fresh) {
        toast("Đã qua 17:00 hôm nay, chọn mốc khác.", "error");
        fillPresets(s, task, box);
        return;
      }
      act(s, task.id, { deadline: fresh.iso }, `Đã dời hạn đến ${fmtTime(fresh.iso)}.`, e.currentTarget);
    },
  }, p.label)));
}

/* ---------- Thao tác ---------- */

/** Gửi thao tác, khoá các nút trong khối, toast kết quả rồi tải lại (giữ vị trí cuộn). */
async function act(s, id, body, message, trigger, path = `/api/tasks/${id}`) {
  const scope = trigger.closest(".row-body") || trigger.closest(".row") || trigger;
  const controls = [...scope.querySelectorAll("button, input")];
  for (const c of controls) c.disabled = true;
  // focus sau khi tải lại: chính dòng đó (nếu còn), dòng kế tiếp, dòng trước, rồi tiêu đề trang
  const row = trigger.closest(".row");
  const neighbour = (node) => node?.querySelector("[data-focus-key]")?.dataset.focusKey;
  const ownKey = row?.querySelector("[data-focus-key]")?.dataset.focusKey;
  const keys = [ownKey, neighbour(row?.nextElementSibling), neighbour(row?.previousElementSibling), "title"]
    .filter(Boolean);
  try {
    await api(path, body);
  } catch (error) {
    for (const c of controls) c.disabled = false;
    toast(error.message, "error");
    return;
  }
  toast(message);
  if (s.openId === id) closeState(s);
  s.pendingFocus = keys;
  await load(s, { force: true });
}

/* ---------- Đã xong / bỏ qua, AI loại ---------- */

function closedSections(s) {
  const out = [];
  const closed = s.data.tasks.filter((t) => isMine(t) && t.status !== "open")
    .sort((a, b) => String(b.updated_at).localeCompare(String(a.updated_at)));
  if (closed.length) {
    const details = el("details", { class: "expander", open: s.closedOpen,
      ontoggle: () => { s.closedOpen = details.open; } },
    el("summary", null, "Đã xong / bỏ qua ", el("span", { class: "count" }, `(${closed.length})`)),
    el("div", { class: "expander-body" }, el("ul", { class: "list" }, closed.map((task) =>
      el("li", { class: ["row", s.targetId === task.id && "is-target"], "data-target-row": task.id },
        el("div", { class: "row-split" },
          el("div", { class: "row-text" },
            el("span", { class: "row-title" }, task.title),
            el("span", { class: "row-meta" }, joinMeta(STATUS_LABEL[task.status] || task.status, task.group_name,
              fmtTime(task.updated_at)))),
          el("button", { type: "button", class: "btn", "data-focus-key": `reopen-${task.id}`,
            onclick: (e) => act(s, task.id, { status: "open" }, "Đã mở lại việc.", e.currentTarget) },
          "Mở lại")))))));
    out.push(details);
  }

  const rejected = s.data.rejected;
  if (rejected.length) {
    const details = el("details", { class: "expander", id: "ai-rejected", open: s.rejectedOpen,
      ontoggle: () => { s.rejectedOpen = details.open; } },
    el("summary", null, "AI cho là không phải task ", el("span", { class: "count" }, `(${rejected.length})`)),
    el("div", { class: "expander-body" },
      el("p", { class: "section-note" }, "Luật từng coi các tin này là việc nhưng AI loại ra. Bấm “Đây là task” nếu AI sai."),
      el("ul", { class: "list" }, rejected.map((item) => {
        const text = String(item.message_content || "");
        return el("li", { class: "row" },
          el("div", { class: "row-split" },
            el("div", { class: "row-text" },
              el("span", { class: "row-meta" }, joinMeta(item.sender_name, item.group_name, fmtTime(item.timestamp))),
              el("span", { class: "rejected-text" }, text.length > 300 ? `${text.slice(0, 300)}…` : text),
              item.reason ? el("span", { class: "row-meta" }, `AI: ${item.reason}`) : null),
            el("button", { type: "button", class: "btn", "data-focus-key": `override-${item.message_id}`,
              onclick: (e) => act(s, null, { message_id: item.message_id }, "Đã chuyển tin này thành việc.",
                e.currentTarget, "/api/ai/override") },
            "Đây là task")));
      }))));
    out.push(details);
  }
  return out.length ? [el("div", { class: "tasks-closed" }, out)] : [];
}

/* ---------- Mọi người ---------- */

function peoplePanel(s, now) {
  const stats = peopleStats(s.data.tasks, now);
  const panel = el("div", { class: "people" },
    el("h2", { class: "people-title", id: "people-title" }, "Mọi người"),
    el("p", { class: "section-note" }, "Việc đang mở của từng người, đỏ là phần quá hạn."));
  if (!stats.length) {
    panel.append(el("p", { class: "muted" }, "Chưa có dữ liệu."));
    return panel;
  }
  if (s.person !== null && !stats.some((p) => p.name === s.person)) s.person = null;
  // thanh dài nhất = người nhiều việc mở nhất; phần đen = đang mở chưa quá hạn, phần đỏ = quá hạn
  const most = Math.max(1, ...stats.map((p) => p.open));
  panel.append(el("ul", { class: "people-list", "aria-label": "Số việc của từng người" }, stats.map((p) => {
    const bar = el("span", { class: "person-bar", "aria-hidden": "true" },
      el("i", { class: "bar-open" }), el("i", { class: "bar-late" }));
    bar.style.setProperty("--open", `${((p.open - p.overdue) / most) * 100}%`);
    bar.style.setProperty("--late", `${(p.overdue / most) * 100}%`);
    const extra = joinMeta(p.overdue ? el("span", { class: "overdue" }, `${p.overdue} quá hạn`) : null,
      p.doneWeek ? `${p.doneWeek} xong tuần này` : null);
    // số quá hạn / xong tuần này: thanh đã cho thấy phần quá hạn; chữ đầy đủ cho trình đọc màn hình và khi rê chuột
    const detail = extra.length ? extra.map((x) => x.textContent ?? x).join("") : null;
    return el("li", { class: "person", "data-person": p.name },
      el("button", {
        type: "button", class: "link-btn person-name", "aria-pressed": String(s.person === p.name),
        "data-focus-key": `person-${p.name}`,
        onclick: () => {
          s.person = s.person === p.name ? null : p.name;
          s.pendingFocus = [`person-${p.name}`];
          paint(s);
        },
      }, personLabel(p.name)),
      el("span", { class: "person-count", title: detail }, String(p.open), el("span", { class: "visually-hidden" }, " việc đang mở")),
      bar,
      extra.length ? el("span", { class: "person-sub visually-hidden" }, ", ", extra) : null);
  })));

  const chosen = stats.find((p) => p.name === s.person);
  if (chosen) {
    const order = { open: 0, done: 1, dismissed: 2 };
    const items = [...chosen.tasks].sort((a, b) => (order[a.status] ?? 3) - (order[b.status] ?? 3)
      || (a.deadline ? 0 : 1) - (b.deadline ? 0 : 1) || String(a.deadline).localeCompare(String(b.deadline)));
    // danh sách việc mở ngay dưới tên người đó (danh sách người dài thì không bị đẩy xuống cuối cột)
    const host = [...panel.querySelectorAll(".person")].find((li) => li.dataset.person === chosen.name);
    host.append(el("div", { class: "person-tasks" },
      el("h3", { class: "section-title" }, `Việc của ${personLabel(chosen.name)}`,
        el("span", { class: "count" }, String(items.length))),
      el("ul", { class: "list" }, items.map((task) =>
        el("li", { class: ["row", s.targetId === task.id && "is-target"], "data-target-row": task.id },
          el("div", { class: "row-static" },
            el("span", { class: "row-title" }, task.title),
            el("span", { class: "row-meta" }, joinMeta(
              task.assigner ? `từ ${task.assigner}` : null,
              task.status === "open" ? deadlineText(task, now) || "chưa rõ hạn" : null,
              task.group_name,
              STATUS_LABEL[task.status] || task.status))))))));
  }
  return panel;
}

/* ---------- Ghi chú AI cuối cột phụ ---------- */

/** Hộp ghi chú: số tin đã lưu và số tin AI cho là không phải task; bấm để mở mục đó. */
function aiNote(s) {
  const count = s.data.rejected.length;
  if (!count) return null;
  return el("button", { type: "button", class: "ai-note", "data-focus-key": "ai-note", "aria-controls": "ai-rejected",
    onclick: () => {
      s.rejectedOpen = true;
      paint(s);
      const summary = s.view.querySelector("#ai-rejected > summary");
      summary?.scrollIntoView?.({ block: "start" });
      summary?.focus({ preventScroll: true });
    } },
  el("b", null, el("span", { class: "ai-note-saved" }, savedText(s.data.messages)),
    `AI cho là ${count} tin không phải task.`), " Bấm để xem lại.");
}

/** "Đã lưu 1.234 tin. " (cập nhật tại chỗ mỗi lần làm mới); không có số thì rỗng. */
function savedText(messages) {
  return messages !== null && messages !== undefined ? `Đã lưu ${messages.toLocaleString("vi-VN")} tin. ` : "";
}
