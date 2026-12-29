// Điểm vào: giao diện sáng/tối, trạng thái nhận tin ở header, đăng ký các trang rồi chạy router.
import { api, el, fmtClock, onRefresh, registerPage, startRouter } from "./core.js";
import { renderMessages } from "./messages.js";
import { renderResources } from "./resources.js";
import { renderSettings } from "./settings.js";
import { renderTasks } from "./tasks.js";

/* ---------- Sáng/tối: lưu localStorage.theme ("light" | "dark"); chưa chọn thì theo hệ thống ---------- */

const root = document.documentElement;
const darkQuery = matchMedia("(prefers-color-scheme: dark)");

function savedTheme() {
  try {
    const value = localStorage.getItem("theme");
    return value === "light" || value === "dark" ? value : null;
  } catch {
    return null;   // trình duyệt chặn localStorage
  }
}

function applyTheme(theme) {
  if (theme) root.dataset.theme = theme;
  else delete root.dataset.theme;
}

function toggleTheme() {
  const current = root.dataset.theme || (darkQuery.matches ? "dark" : "light");
  const next = current === "dark" ? "light" : "dark";
  applyTheme(next);
  try {
    localStorage.setItem("theme", next);
  } catch {
    /* không lưu được thì vẫn đổi trong phiên này */
  }
}

applyTheme(savedTheme());

// "Bỏ qua thanh điều hướng": chỉ chuyển focus vào nội dung, không đổi hash (đổi hash sẽ làm router chuyển trang)
document.querySelector(".skip-link")?.addEventListener("click", (event) => {
  event.preventDefault();
  document.getElementById("page")?.focus();
});
document.getElementById("theme-toggle")?.addEventListener("click", toggleTheme);

/* ---------- Trạng thái nhận tin ---------- */

const STALE_MS = 30 * 60_000;   // quá 30 phút không có tin mới thì coi như không còn nhận

async function updateIngestStatus() {
  const box = document.getElementById("ingest-status");
  const text = document.getElementById("ingest-text");
  if (!box || !text) return;
  let state;
  let parts;
  let title;
  try {
    const overview = await api("/api/overview");
    const now = new Date(overview.now || Date.now());
    const last = overview.last_ingest ? new Date(overview.last_ingest) : null;
    if (!last || Number.isNaN(last.getTime())) {
      state = "none";
      parts = ["Chưa nhận tin"];
      title = "Chưa nhận tin từ extension kể từ khi máy chủ chạy. Mở tab Zalo Web trong Brave.";
    } else {
      const clock = fmtClock(overview.last_ingest, now);
      const live = now - last < STALE_MS;
      state = live ? "live" : "stale";
      parts = live
        ? [el("span", { class: "ingest-long" }, "Đang nhận tin · "), `lúc ${clock}`]
        : [el("span", { class: "ingest-long" }, "Nhận tin lần cuối "), `lúc ${clock}`];
      title = live ? `Đang nhận tin, lần cuối lúc ${clock}` : `Đã hơn 30 phút chưa nhận tin, lần cuối lúc ${clock}`;
    }
  } catch {
    state = "offline";
    parts = ["Mất kết nối máy chủ"];
    title = "Không gọi được máy chủ trên máy này. Kiểm tra ./run.sh còn chạy không.";
  }
  box.dataset.state = state;
  box.title = title;
  text.replaceChildren(...parts);
}

onRefresh(updateIngestStatus);   // đăng ký trước startRouter: chạy suốt, không theo trang
updateIngestStatus();

/* ---------- Trang ---------- */

registerPage("#viec", "Việc", renderTasks);
registerPage("#tai-nguyen", "Tài nguyên", renderResources);
registerPage("#tin-nhan", "Tin nhắn", renderMessages);
registerPage("#cai-dat", "Cài đặt", renderSettings);

startRouter();
