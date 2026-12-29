// Trang Tin nhắn: tìm không phân biệt dấu ở máy chủ, tô phần khớp, lọc theo nhóm, người gửi, thời gian.
// Mọi chữ từ tin nhắn chỉ vào DOM qua el()/textContent.
import {
  api, el, emptyState, errorState, fmtTime, highlight, joinMeta, loadingState, onRefresh, toast,
} from "./core.js";

const DEBOUNCE_MS = 300;
const MAX_ITEMS = 200;     // bằng MAX_MESSAGES ở máy chủ

/** Render trang Tin nhắn vào view (do router cấp). */
export async function renderMessages(view) {
  const s = {
    view,
    query: { q: "", group: "", sender: "", days: "" },
    sig: "",
    shownQuery: null,  // câu tìm của kết quả đang hiện
    seq: 0,          // chỉ câu trả lời của lần gọi mới nhất được vẽ
    timer: null,
  };
  onRefresh(() => load(s));   // đăng ký trước mọi await

  s.search = el("input", { type: "search", id: "msg-q", autocomplete: "off", oninput: () => {
    clearTimeout(s.timer);
    s.timer = setTimeout(() => commit(s), DEBOUNCE_MS);
  } });
  s.group = el("select", { id: "msg-group", onchange: () => commit(s) }, el("option", { value: "" }, "Tất cả"));
  s.sender = el("select", { id: "msg-sender", onchange: () => commit(s) }, el("option", { value: "" }, "Tất cả"));
  s.days = el("select", { id: "msg-days", onchange: () => commit(s) },
    el("option", { value: "" }, "Tất cả"),
    el("option", { value: "7" }, "7 ngày"),
    el("option", { value: "30" }, "30 ngày"));
  s.sub = el("p", { class: "page-sub", role: "status" });
  s.content = el("div", { class: "msg-results" }, loadingState());
  view.append(
    el("div", { class: "page-head" }, el("h1", { class: "page-title" }, "Tin nhắn"), s.sub),
    el("div", { class: "toolbar", role: "search" },
      field("msg-q", "Tìm tin nhắn", s.search, "field-grow"),
      field("msg-group", "Nhóm", s.group),
      field("msg-sender", "Người gửi", s.sender),
      field("msg-days", "Thời gian", s.days)),
    s.content);

  await load(s);
}

function field(id, label, control, extra) {
  return el("div", { class: ["field", extra] }, el("label", { class: "field-label", for: id }, label), control);
}

/** Nhận giá trị các ô làm câu tìm mới. */
function commit(s) {
  clearTimeout(s.timer);
  if (!s.view.isConnected) return;
  s.query = { q: s.search.value.trim(), group: s.group.value, sender: s.sender.value, days: s.days.value };
  load(s, { force: true });
}

async function load(s, { force = false } = {}) {
  const seq = ++s.seq;
  const query = s.query;
  const params = new URLSearchParams(Object.entries(query).filter(([, value]) => value));
  let data;
  try {
    data = await api(`/api/messages${params.size ? `?${params}` : ""}`);
  } catch (error) {
    if (seq !== s.seq || !s.view.isConnected) return;
    if (force || query !== s.shownQuery) {
      // kết quả cũ không còn đúng với câu tìm mới nên thay bằng lỗi
      s.sig = "";
      s.sub.textContent = "";
      s.content.replaceChildren(errorState(error, () => {
        s.content.replaceChildren(loadingState());
        load(s, { force: true });
      }));
      if (s.shownQuery) toast(error.message, "error");
      s.shownQuery = null;
    }
    return;
  }
  if (seq !== s.seq || !s.view.isConnected) return;
  const sig = JSON.stringify([query, data]);
  s.shownQuery = query;
  if (sig === s.sig) return;
  s.sig = sig;
  fillSelect(s.group, data && data.groups);
  fillSelect(s.sender, data && data.senders);
  paint(s, Array.isArray(data && data.items) ? data.items : [], query);
}

/** Giữ lựa chọn hiện tại; chỉ dựng lại khi danh sách đổi để không đóng ô đang xổ. */
function fillSelect(select, names) {
  const value = select.value;
  const list = Array.isArray(names) ? [...names] : [];
  if (value && !list.includes(value)) list.push(value);
  const key = JSON.stringify(list);
  if (select.dataset.options === key) return;
  select.dataset.options = key;
  select.replaceChildren(el("option", { value: "" }, "Tất cả"),
    ...list.map((name) => el("option", { value: name }, name)));
  select.value = value;
}

function paint(s, items, query) {
  const active = document.activeElement;
  const focusKey = active && s.content.contains(active) ? active.dataset.focusKey : null;
  const filtered = Object.values(query).some(Boolean);
  s.sub.textContent = !items.length ? ""
    : items.length >= MAX_ITEMS ? `Hiện ${MAX_ITEMS} tin mới nhất${filtered ? " khớp" : ""}`
      : `${items.length} tin`;
  if (!items.length) {
    s.content.replaceChildren(emptyState(filtered ? "Không có tin nào khớp." : "Chưa có tin nhắn nào."));
    return;
  }
  s.content.replaceChildren(el("ol", { class: "list" }, items.map((m) =>
    el("li", { class: "row" },
      el("div", { class: "row-static" },
        el("span", { class: "msg-meta" }, joinMeta(m.sender_name, m.group_name, fmtTime(m.timestamp))),
        el("span", { class: "msg-text" }, highlight(m.message_content, query.q)),
        Number.isInteger(m.task_id)
          ? el("a", { class: "link-btn msg-task", href: `#viec/${m.task_id}`, "data-focus-key": `task-${m.task_id}` },
            "Xem việc")
          : null)))));
  if (focusKey) {
    [...s.content.querySelectorAll("[data-focus-key]")].find((n) => n.dataset.focusKey === focusKey)
      ?.focus({ preventScroll: true });
  }
}
