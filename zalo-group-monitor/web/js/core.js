// Lõi dùng chung cho mọi trang: gọi API, dựng DOM an toàn, định dạng giờ, toast, router, làm mới định kỳ.
// Quy tắc: dữ liệu từ tin nhắn/tài nguyên chỉ vào DOM qua el()/textContent, không bao giờ qua HTML.

export const TZ = "Asia/Ho_Chi_Minh";
export const REFRESH_MS = 30_000;

/* ---------- API ---------- */

/** GET nếu không có body, ngược lại POST JSON. Lỗi HTTP ném Error(message từ {"error"}). */
export async function api(path, body) {
  const init = body === undefined
    ? { method: "GET", headers: { Accept: "application/json" } }
    : { method: "POST", headers: { Accept: "application/json", "Content-Type": "application/json" },
        body: JSON.stringify(body) };
  let res;
  try {
    res = await fetch(path, { ...init, cache: "no-store", credentials: "same-origin" });
  } catch {
    throw new Error("Không kết nối được máy chủ. Kiểm tra ./run.sh còn chạy không.");
  }
  let data = null;
  try {
    data = await res.json();
  } catch {
    data = null;
  }
  if (!res.ok) {
    const message = data && typeof data.error === "string" && data.error ? data.error : `Lỗi máy chủ (${res.status})`;
    const error = new Error(message);
    error.status = res.status;
    throw error;
  }
  return data;
}

/* ---------- DOM ---------- */

/**
 * Dựng phần tử: el("button", {class: "btn", onclick: fn, "aria-expanded": "false"}, "Xong").
 * - chuỗi/số con thành Text node (không bao giờ phân tích HTML)
 * - con null/undefined/false bị bỏ qua; mảng con được trải phẳng
 * - attrs: class (chuỗi hoặc mảng), on<sự kiện> (hàm), true → thuộc tính rỗng, false/null/undefined → bỏ
 */
export function el(tag, attrs, ...children) {
  const node = document.createElement(tag);
  let current;
  for (const [name, value] of Object.entries(attrs || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (name === "class" || name === "className") {
      const names = Array.isArray(value) ? value.filter(Boolean).join(" ") : String(value);
      if (names) node.className = names;
    } else if (name.startsWith("on") && name.length > 2) {
      if (typeof value !== "function") throw new TypeError(`${name} phải là hàm`);
      node.addEventListener(name.slice(2).toLowerCase(), value);
    } else if (name === "value") {
      current = String(value);              // đặt sau khi có con, để <select> chọn được <option>
    } else if (name === "checked" || name === "selected") {
      node[name] = Boolean(value);
      node.setAttribute(name, "");
    } else {
      node.setAttribute(name, value === true ? "" : String(value));
    }
  }
  append(node, children);
  if (current !== undefined) {
    if (node instanceof HTMLSelectElement) node.value = current;
    else if (node instanceof HTMLTextAreaElement) node.defaultValue = current;  // = textContent, không phải HTML
    else node.setAttribute("value", current);                                  // input/option: giá trị mặc định
  }
  return node;
}

function append(node, children) {
  for (const child of children) {
    if (child === null || child === undefined || child === false) continue;
    if (Array.isArray(child)) append(node, child);
    else if (child instanceof Node) node.append(child);
    else node.append(document.createTextNode(String(child)));
  }
}

/** Ghép các phần chữ bằng " · ", bỏ phần rỗng (dòng phụ). Phần là Node thì giữ nguyên. */
export function joinMeta(...parts) {
  const out = [];
  for (const part of parts.flat()) {
    if (part === null || part === undefined || part === false || part === "") continue;
    if (out.length) out.push(" · ");
    out.push(part);
  }
  return out;
}

/** Khối trạng thái dùng chung: trống, lỗi (có nút thử lại), đang tải. */
export function emptyState(text, ...extra) {
  return el("div", { class: "state" }, el("p", { class: "state-text" }, text), ...extra);
}

export function errorState(error, retry) {
  const detail = error instanceof Error ? error.message : String(error || "");
  return el("div", { class: "state state-error", role: "alert" },
    el("p", { class: "state-text" }, "Không tải được dữ liệu."),
    detail ? el("p", { class: "state-detail" }, detail) : null,
    retry ? el("button", { class: "btn", type: "button", onclick: retry }, "Thử lại") : null);
}

export function loadingState(text = "Đang tải…") {
  return el("p", { class: "loading", role: "status" }, text);
}

/* ---------- Tìm không phân biệt dấu ---------- */

/** Cùng quy tắc với api.fold ở máy chủ: NFD, bỏ dấu (\p{Mn}), NFC, chữ thường, đ/ð → d. */
export function foldJs(s) {
  return String(s ?? "").normalize("NFD").replace(/\p{Mn}/gu, "").normalize("NFC").toLowerCase()
    .replace(/[đð]/g, "d");
}

const graphemes = new Intl.Segmenter("vi", { granularity: "grapheme" });
const sameSigma = (s) => s.replaceAll("ς", "σ");   // chữ thường từng cụm không biết sigma cuối từ

/**
 * Chữ thành mảng Node/chuỗi, phần khớp query (theo foldJs) bọc <mark>.
 * Bản fold dài khác bản gốc, nên fold từng cụm ký tự và nhớ mỗi vị trí fold thuộc đoạn gốc nào.
 */
export function highlight(text, query) {
  const source = String(text ?? "");
  const needle = sameSigma(foldJs(query));
  if (!needle || !sameSigma(foldJs(source)).includes(needle)) return [source];
  let folded = "";
  const starts = [];
  const ends = [];
  for (const { segment, index } of graphemes.segment(source)) {
    const part = sameSigma(foldJs(segment));
    for (let i = 0; i < part.length; i++) {
      starts.push(index);
      ends.push(index + segment.length);
    }
    folded += part;
  }
  const out = [];
  let done = 0;
  for (let at = folded.indexOf(needle); at !== -1; at = folded.indexOf(needle, at + needle.length)) {
    const from = Math.max(starts[at], done);
    const to = ends[at + needle.length - 1];
    if (to <= from) continue;
    if (from > done) out.push(source.slice(done, from));
    out.push(el("mark", null, source.slice(from, to)));
    done = to;
  }
  if (done < source.length) out.push(source.slice(done));
  return out;
}

/* ---------- Giờ ---------- */

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

function parseIso(iso) {
  if (!iso) return null;
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? null : date;
}

function span(ms) {
  if (ms >= DAY) return `${Math.floor(ms / DAY)} ngày`;
  if (ms >= HOUR) {
    const hours = Math.floor(ms / HOUR);
    const minutes = Math.floor((ms % HOUR) / MINUTE);
    return minutes ? `${hours} giờ ${minutes} phút` : `${hours} giờ`;
  }
  return `${Math.floor(ms / MINUTE)} phút`;
}

/** Hạn tương đối: "còn 3 giờ 20 phút", "còn 2 ngày", "quá hạn 5 giờ", "quá hạn 2 ngày", "chưa rõ hạn". */
export function fmtRelative(iso, now = new Date()) {
  const date = parseIso(iso);
  if (!date) return "chưa rõ hạn";
  const diff = date.getTime() - now.getTime();
  if (diff >= 0) return diff < MINUTE ? "sắp đến hạn" : `còn ${span(diff)}`;
  return -diff < MINUTE ? "vừa quá hạn" : `quá hạn ${span(-diff)}`;
}

const WEEKDAYS = { Sun: "CN", Mon: "T2", Tue: "T3", Wed: "T4", Thu: "T5", Fri: "T6", Sat: "T7" };
const timeParts = new Intl.DateTimeFormat("en-GB", {
  timeZone: TZ, hourCycle: "h23", hour: "2-digit", minute: "2-digit",
  weekday: "short", day: "2-digit", month: "2-digit", year: "numeric",
});

/** Các phần ngày giờ theo giờ Việt Nam: {year, month, day, hour, minute, weekday: "T2".."CN"}. */
export function vnParts(iso) {
  const date = iso instanceof Date ? iso : parseIso(iso);
  if (!date || Number.isNaN(date.getTime())) return null;
  const parts = Object.fromEntries(timeParts.formatToParts(date).map((p) => [p.type, p.value]));
  return { year: parts.year, month: parts.month, day: parts.day, hour: parts.hour, minute: parts.minute,
           weekday: WEEKDAYS[parts.weekday] || parts.weekday };
}

/** "14:32 T2 04/01" theo giờ Việt Nam; rỗng nếu không có giờ. */
export function fmtTime(iso) {
  const p = vnParts(iso);
  return p ? `${p.hour}:${p.minute} ${p.weekday} ${p.day}/${p.month}` : "";
}

/** "14:32" nếu cùng ngày với now (giờ Việt Nam), ngược lại như fmtTime. */
export function fmtClock(iso, now = new Date()) {
  const p = vnParts(iso);
  const today = vnParts(now);
  if (!p) return "";
  const sameDay = p.year === today.year && p.month === today.month && p.day === today.day;
  return sameDay ? `${p.hour}:${p.minute}` : fmtTime(iso);
}

/* ---------- Toast ---------- */

const TOAST_MS = { ok: 3500, error: 7000 };
const MAX_TOASTS = 3;

/** Thông báo nổi ở góc dưới; kind "error" ở lâu hơn và được đọc ngay bởi trình đọc màn hình. */
export function toast(message, kind = "ok") {
  let box = document.getElementById("toasts");
  if (!box) {
    box = el("div", { class: "toasts", id: "toasts", "aria-live": "polite" });
    document.body.append(box);
  }
  const isError = kind === "error";
  const item = el("div", { class: ["toast", isError && "toast-error"], role: isError ? "alert" : "status" },
    el("span", null, message));
  const close = () => {
    if (!item.isConnected || item.classList.contains("is-leaving")) return;
    item.classList.add("is-leaving");
    setTimeout(() => item.remove(), 200);
  };
  item.addEventListener("click", close);
  box.append(item);
  while (box.children.length > MAX_TOASTS) box.firstElementChild.remove();
  setTimeout(close, TOAST_MS[isError ? "error" : "ok"]);
  return item;
}

/* ---------- Làm mới định kỳ ---------- */

// handler toàn cục (đăng ký trước khi router chạy, vd. trạng thái header) và handler của trang đang mở
const globalRefresh = new Set();
let pageRefresh = new Set();
let routerStarted = false;
let refreshing = false;

/**
 * Gọi fn mỗi 30 s khi tab đang hiện và ngay khi tab hiện lại.
 * Đăng ký trong lúc một trang đang mở thì tự huỷ khi chuyển trang. Trả hàm huỷ.
 */
export function onRefresh(fn) {
  const set = routerStarted ? pageRefresh : globalRefresh;
  set.add(fn);
  return () => set.delete(fn);
}

export async function refreshNow() {
  if (refreshing || document.visibilityState !== "visible") return;
  refreshing = true;
  try {
    await Promise.allSettled([...globalRefresh, ...pageRefresh].map(async (fn) => fn()));
  } finally {
    refreshing = false;
  }
}

let refreshTimer = null;
function startRefreshLoop() {
  if (refreshTimer) return;
  refreshTimer = setInterval(refreshNow, REFRESH_MS);
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") refreshNow();
  });
}

/* ---------- Router ---------- */

export const DEFAULT_PAGE = "#viec";
const APP_NAME = "Zalo Task Tracker";
const pages = new Map();
let renderSeq = 0;

/** Đăng ký trang: hash dạng "#viec"; render nhận phần tử gốc riêng của lần mở này. */
export function registerPage(hash, title, render) {
  const key = hash.startsWith("#") ? hash : `#${hash}`;
  pages.set(key, { title, render });
}

/** Tách location.hash: "#viec/12" → {page: "#viec", param: "12"}. */
export function parseHash(hash = location.hash) {
  const raw = (hash || "").replace(/^#/, "");
  const slash = raw.indexOf("/");
  const name = slash === -1 ? raw : raw.slice(0, slash);
  let param = "";
  if (slash !== -1) {
    try {
      param = decodeURIComponent(raw.slice(slash + 1));
    } catch {
      param = "";                          // "#viec/%" hỏng mã hoá: coi như không có tham số
    }
  }
  return { page: `#${name}`, param };
}

/** Phần sau dấu "/" của hash hiện tại ("#viec/12" → "12"), rỗng nếu không có. */
export function routeParam() {
  return parseHash().param;
}

export function currentPage() {
  const { page } = parseHash();
  return pages.has(page) ? page : DEFAULT_PAGE;
}

async function route() {
  const host = document.getElementById("page");
  if (!host) return;
  let { page } = parseHash();
  if (!pages.has(page)) {
    if (location.hash && location.hash !== "#") {
      history.replaceState(null, "", DEFAULT_PAGE);   // hash lạ → về trang mặc định, không thêm lịch sử
    }
    page = DEFAULT_PAGE;
  }
  const entry = pages.get(page);
  if (!entry) return;

  const seq = ++renderSeq;
  pageRefresh = new Set();                   // bỏ handler làm mới của trang cũ
  document.title = `${entry.title} | ${APP_NAME}`;
  for (const link of document.querySelectorAll("[data-page]")) {
    if (link.dataset.page === page) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }

  // mỗi lần mở một gốc mới: render cũ còn chạy dở sẽ ghi vào gốc đã bị gỡ, không lẫn sang trang mới
  const root = el("div", { class: "view", "data-view": page.slice(1) });
  host.replaceChildren(root);
  host.setAttribute("aria-busy", "true");
  try {
    await entry.render(root);
  } catch (error) {
    console.error(error);
    if (seq === renderSeq) root.replaceChildren(errorState(error, () => route()));
  } finally {
    if (seq === renderSeq) host.removeAttribute("aria-busy");
  }
}

let lastPage = null;
async function onHashChange() {
  const page = currentPage();
  const changedPage = page !== lastPage;
  lastPage = page;
  // cuộn lên trước khi render: trang tự cuộn tới dòng (vd. #viec/<id>) hay người dùng cuộn lúc đang tải thì giữ nguyên
  if (changedPage) window.scrollTo(0, 0);
  await route();
}

/** Bắt đầu router và vòng làm mới; gọi một lần sau khi đã registerPage cho mọi trang. */
export function startRouter() {
  if (routerStarted) return;
  routerStarted = true;
  window.addEventListener("hashchange", onHashChange);
  startRefreshLoop();
  return onHashChange();
}

/** Mở trang theo hash bằng code (vd. navigate("#viec/12")). */
export function navigate(hash) {
  if (location.hash === hash) route();
  else location.hash = hash;
}
