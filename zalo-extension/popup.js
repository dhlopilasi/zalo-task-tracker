const $ = (id) => document.getElementById(id);

async function zaloTab() {
  const tabs = await chrome.tabs.query({ url: "https://chat.zalo.me/*" });
  return tabs.find((t) => t.active) || tabs[0];
}

async function toTab(msg) {
  const tab = await zaloTab();
  if (!tab) return { error: "Chưa mở chat.zalo.me" };
  try { return await chrome.tabs.sendMessage(tab.id, msg); }
  catch (e) { return { error: "Tải lại tab chat.zalo.me (F5) để tiện ích bắt đầu chạy" }; }
}

async function refresh() {
  const h = await chrome.runtime.sendMessage({ type: "health" });
  if (h && h.ok) {
    $("server").textContent = "đang chạy"; $("server").className = "ok";
    $("count").textContent = h.messages; $("tasks").textContent = h.open_tasks;
  } else {
    $("server").textContent = "chưa chạy" + (h && h.pending ? ` (${h.pending} tin chờ gửi)` : "");
    $("server").className = "bad";
  }
  const s = (await toTab({ type: "status" })) || {};
  if (s.error) { $("status").textContent = s.error; return; }
  $("thread").textContent = s.thread || "(không nhận ra)";
  $("scanned").textContent = s.found ? `${s.scanned} tin · ${s.mine} của bạn · ${s.withId} có mã` : "không thấy vùng tin nhắn";
  $("status").textContent = s.status || "";
  $("autoRead").checked = !!s.autoRead;
  $("autoScroll").checked = !!s.autoScroll;
  if (document.activeElement !== $("days")) $("days").value = s.days || 90;
  const p = s.progress || {};
  const hhmm = (ms) => new Date(ms).toLocaleTimeString("vi-VN", { hour: "2-digit", minute: "2-digit" });
  let prog = !p.done ? "chưa nạp đủ"
    : (p.days || 0) < (s.days || 90) ? `đã nạp ${p.days} ngày (cần ${s.days})` : `đã nạp đủ ${p.days} ngày`;
  if (p.done && p.caught) prog += ` · đọc bù ${hhmm(p.caught)}`;
  if (s.pausedFor > 0) prog += ` · tạm nghỉ ${Math.ceil(s.pausedFor / 60)} phút`;
  $("progress").textContent = prog;
}

$("bfCurrent").onclick = async () => { $("status").textContent = JSON.stringify(await toTab({ type: "backfillCurrent", days: +$("days").value })); };
$("bfAll").onclick = async () => { $("status").textContent = JSON.stringify(await toTab({ type: "backfillAll", days: +$("days").value })); };
$("stop").onclick = async () => { await toTab({ type: "stop" }); refresh(); };
$("autoScroll").onchange = async (e) => {
  await chrome.storage.local.set({ autoScroll: e.target.checked });
  await toTab({ type: "setAutoScroll", value: e.target.checked });
};
$("days").onchange = async (e) => {
  await chrome.storage.local.set({ days: +e.target.value });
  await toTab({ type: "setDays", value: +e.target.value });
};
$("autoRead").onchange = async (e) => {
  await chrome.storage.local.set({ autoRead: e.target.checked });
  await toTab({ type: "setAutoRead", value: e.target.checked });
};
$("diag").onclick = async () => {
  $("status").textContent = "đang gửi…";
  const r = await toTab({ type: "diagnostic" });
  $("status").textContent = r.saved ? "Đã lưu chẩn đoán. Báo Claude để hiệu chỉnh." : (r.error || JSON.stringify(r));
};

refresh();
setInterval(refresh, 3000);
