// Trang Tài nguyên: link và file được nhắc trong nhóm; lọc ngay trên trình duyệt, đổi danh mục tại dòng,
// mở "Chi tiết" để xem tin nhắc tới và đổi tên. Mọi chữ từ tin nhắn chỉ vào DOM qua el()/textContent.
import {
  api, el, emptyState, errorState, fmtTime, foldJs, highlight, joinMeta, loadingState, onRefresh, toast,
} from "./core.js";

const MAX_TITLE = 200;

/** Chỉ địa chỉ http(s) mới thành liên kết; javascript:, data:, đường dẫn file… hiện là chữ thường. */
const isWebUrl = (url) => typeof url === "string" && /^https?:\/\//i.test(url);

/** Render trang Tài nguyên vào view (do router cấp). */
export async function renderResources(view) {
  const s = {
    view,
    data: null,
    sig: "",
    seq: 0,
    q: "",
    kind: "",
    category: "",        // "" = tất cả, "none" = chưa xếp, "c:<tên>" = một danh mục
    openId: null,        // dòng đang mở chi tiết
    body: null,          // {id, mentions, node, input, contextBox}: giữ nguyên qua lần làm mới
  };
  onRefresh(() => load(s));   // đăng ký trước mọi await

  s.search = el("input", { type: "search", id: "res-q", autocomplete: "off",
    oninput: () => { s.q = s.search.value; paint(s); } });
  s.kindSelect = el("select", { id: "res-kind",
    onchange: () => { s.kind = s.kindSelect.value; paint(s); } });
  s.categorySelect = el("select", { id: "res-category",
    onchange: () => { s.category = s.categorySelect.value; paint(s); } });
  s.sub = el("p", { class: "page-sub", role: "status" });
  s.toolbar = el("div", { class: "toolbar", hidden: true },
    field("res-q", "Tìm tài nguyên", s.search, "field-grow"),
    field("res-kind", "Loại", s.kindSelect),
    field("res-category", "Danh mục", s.categorySelect));
  s.hint = el("p", { class: "section-note", hidden: true },
    "Chưa chọn nhóm công ty nên đang hiện tài nguyên của mọi nhóm. ",
    el("a", { href: "#cai-dat" }, "Chọn nhóm công ty trong Cài đặt"));
  s.content = el("div", { class: "res-content" }, loadingState());
  view.append(
    el("div", { class: "page-head" }, el("h1", { class: "page-title" }, "Tài nguyên"), s.sub),
    s.toolbar, s.hint, s.content);

  await load(s);
}

function field(id, label, control, extra) {
  return el("div", { class: ["field", extra] }, el("label", { class: "field-label", for: id }, label), control);
}

async function load(s, { force = false } = {}) {
  const seq = ++s.seq;
  let data;
  try {
    data = await api("/api/resources");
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
  if (seq !== s.seq || !s.view.isConnected) return;
  const sig = JSON.stringify(data);
  if (!force && sig === s.sig) return;
  s.sig = sig;
  s.data = {
    items: Array.isArray(data && data.items) ? data.items : [],
    categories: Array.isArray(data && data.categories) ? data.categories : [],
    filtered: Boolean(data && data.filtered_by_company),
  };
  s.toolbar.hidden = false;
  s.hint.hidden = s.data.filtered;
  fillFilters(s);
  paint(s);
}

/** Đổ lựa chọn cho select; chỉ dựng lại khi danh sách đổi để không đóng ô đang xổ. */
function setOptions(select, options, value) {
  const key = JSON.stringify(options);
  if (select.dataset.options !== key) {
    select.dataset.options = key;
    select.replaceChildren(...options.map(([v, label]) => el("option", { value: v }, label)));
  }
  select.value = value;
}

/** Danh mục đã cấu hình, cộng danh mục cũ còn gắn trên tài nguyên. */
function categoryNames(data) {
  return [...new Set([...data.categories, ...data.items.map((r) => r.category).filter(Boolean)])];
}

/** Lựa chọn của một dòng: danh mục đã cấu hình, cộng danh mục cũ của chính dòng đó. */
function rowCategories(data, r) {
  return [...new Set([...data.categories, r.category].filter(Boolean))];
}

function fillFilters(s) {
  const kinds = [...new Set(s.data.items.map((r) => r.kind).filter(Boolean))].sort((a, b) => a.localeCompare(b, "vi"));
  if (s.kind && !kinds.includes(s.kind)) s.kind = "";
  setOptions(s.kindSelect, [["", "Tất cả"], ...kinds.map((k) => [k, k])], s.kind);
  const names = categoryNames(s.data);
  if (s.category.startsWith("c:") && !names.includes(s.category.slice(2))) s.category = "";
  setOptions(s.categorySelect,
    [["", "Tất cả"], ["none", "Chưa xếp"], ...names.map((n) => [`c:${n}`, n])], s.category);
}

function matches(s, r) {
  if (s.kind && r.kind !== s.kind) return false;
  if (s.category === "none" && r.category) return false;
  if (s.category.startsWith("c:") && r.category !== s.category.slice(2)) return false;
  const needle = foldJs(s.q.trim());
  return !needle || [r.title, r.url, r.domain, r.first_sender, r.first_group, r.category]
    .some((value) => foldJs(value).includes(needle));
}

function paint(s) {
  if (!s.data) return;
  const active = document.activeElement;
  const focusKey = active && s.view.contains(active) ? active.dataset.focusKey : null;
  const { items } = s.data;
  const shown = items.filter((r) => matches(s, r));
  s.sub.textContent = !items.length ? ""
    : shown.length === items.length ? `${items.length} mục` : `${shown.length} trên ${items.length} mục`;
  if (!shown.length) {
    s.content.replaceChildren(emptyState(items.length
      ? "Không có tài nguyên nào khớp bộ lọc."
      : "Chưa có tài nguyên nào. Link và file gửi trong nhóm sẽ hiện ở đây."));
  } else {
    s.content.replaceChildren(el("ul", { class: "list" }, shown.map((r) => resourceRow(s, r))));
  }
  if (focusKey && !active.isConnected) {
    const next = [...s.view.querySelectorAll("[data-focus-key]")].find((n) => n.dataset.focusKey === focusKey);
    (next || s.search).focus({ preventScroll: true });
  } else if (focusKey) {
    active.focus({ preventScroll: true });
  }
}

function resourceRow(s, r) {
  const open = s.openId === r.id;
  const title = String(r.title || r.url || "Không tên");
  const q = s.q.trim();
  const name = isWebUrl(r.url)
    ? el("a", { class: "row-title", href: r.url, target: "_blank", rel: "noopener noreferrer" }, highlight(title, q))
    : el("span", { class: "row-title" }, highlight(title, q));
  const count = Number(r.mention_count) || 0;
  const meta = joinMeta(r.kind, r.domain, r.first_sender, r.first_group, fmtTime(r.first_seen),
    count ? `nhắc ${count} lần` : null);

  const select = el("select", { class: "res-cat", "aria-label": `Danh mục của ${title}`,
    "data-focus-key": `cat-${r.id}`, value: r.category || "",
    onchange: () => changeCategory(s, r, select) },
  el("option", { value: "" }, "Chưa xếp"),
  rowCategories(s.data, r).map((n) => el("option", { value: n }, n)));

  const toggle = el("button", { type: "button", class: "btn btn-quiet", "aria-expanded": String(open),
    "aria-controls": open ? `res-body-${r.id}` : null, "data-focus-key": `more-${r.id}`,
    onclick: () => {
      s.openId = open ? null : r.id;
      s.body = null;
      paint(s);
    } }, "Chi tiết");

  const row = el("li", { class: "row", "data-resource-row": r.id },
    el("div", { class: "row-split" },
      el("div", { class: "row-text" }, name, el("span", { class: "row-meta" }, meta)),
      el("div", { class: "res-controls" }, select, toggle)));
  if (open) row.append(bodyFor(s, r));
  return row;
}

async function changeCategory(s, r, select) {
  const value = select.value;
  const hadFocus = document.activeElement === select;
  select.disabled = true;
  try {
    await api(`/api/resources/${r.id}`, { category: value || null });
  } catch (error) {
    select.disabled = false;
    select.value = r.category || "";
    toast(error.message, "error");
    return;
  }
  select.disabled = false;
  toast(value ? `Đã xếp vào ${value}.` : "Đã bỏ xếp danh mục.");
  await load(s, { force: true });
  // trình duyệt bỏ focus khỏi ô bị khoá: trả về đúng dòng, dòng đã lọc mất thì về ô tìm
  if (hadFocus && (!document.activeElement || document.activeElement === document.body)) {
    const next = [...s.view.querySelectorAll("[data-focus-key]")].find((n) => n.dataset.focusKey === `cat-${r.id}`);
    (next || s.search).focus({ preventScroll: true });
  }
}

/* ---------- Chi tiết: tin nhắc tới và đổi tên ---------- */

/** Dùng lại phần mở rộng cũ để không mất chữ đang gõ; có lượt nhắc mới thì tải lại tin. */
function bodyFor(s, r) {
  const body = s.body;
  if (body && body.id === r.id) {
    if (body.input.value === body.input.defaultValue) {
      body.input.defaultValue = r.title || "";
      body.input.value = r.title || "";
    }
    if (body.mentions !== r.mention_count) {
      body.mentions = r.mention_count;
      loadContext(r.id, body.contextBox);
    }
    return body.node;
  }
  const inputId = `res-title-${r.id}`;
  const input = el("input", { type: "text", id: inputId, maxlength: MAX_TITLE, autocomplete: "off",
    "data-focus-key": `title-${r.id}` });
  input.defaultValue = r.title || "";
  const save = el("button", { type: "submit", class: "btn", "data-focus-key": `save-${r.id}` }, "Lưu");
  const form = el("form", { class: "res-rename", onsubmit: async (event) => {
    event.preventDefault();
    const title = input.value.trim();
    if (!title || title.length > MAX_TITLE) {
      toast(`Tên cần từ 1 đến ${MAX_TITLE} ký tự.`, "error");
      input.focus();
      return;
    }
    save.disabled = true;
    try {
      await api(`/api/resources/${r.id}`, { title });
    } catch (error) {
      save.disabled = false;
      toast(error.message, "error");
      return;
    }
    save.disabled = false;
    input.defaultValue = title;
    input.value = title;
    toast("Đã đổi tên.");
    await load(s, { force: true });
  } },
  el("label", { class: "field-label", for: inputId }, "Tên tài nguyên"),
  el("div", { class: "inline" }, input, save));
  const contextBox = el("div", { class: "res-context" });
  const node = el("div", { class: "row-body", id: `res-body-${r.id}` }, contextBox, form);
  s.body = { id: r.id, mentions: r.mention_count, node, input, contextBox };
  loadContext(r.id, contextBox);
  return node;
}

async function loadContext(id, box) {
  box.replaceChildren(loadingState("Đang tải tin…"));
  try {
    const data = await api(`/api/resources/${id}/context`);
    const messages = Array.isArray(data && data.messages) ? data.messages : [];
    box.replaceChildren(messages.length
      ? el("ol", { class: "context", "aria-label": "Các tin nhắc tới tài nguyên này" }, messages.map((m) =>
        el("li", { class: "msg" },
          el("span", { class: "msg-meta" }, joinMeta(m.sender_name, m.group_name, fmtTime(m.timestamp))),
          el("span", { class: "msg-text" }, m.message_content))))
      : el("p", { class: "muted" }, "Không tìm thấy tin nhắc tới."));
  } catch (error) {
    box.replaceChildren(errorState(error, () => loadContext(id, box)));
  }
}
