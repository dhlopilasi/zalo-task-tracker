// Chuyển dữ liệu từ tab Zalo về server trên máy. Nếu server tắt, giữ tạm (tối đa 20.000 tin) và gửi lại sau.
const SERVER = "http://127.0.0.1:8765";
const MAX_QUEUE = 20000;

async function post(path, body) {
  const r = await fetch(SERVER + path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  return r.json();
}

// hàng đợi trong storage được đọc-sửa-ghi → chạy tuần tự để hai lần gửi cùng lúc không làm mất tin
let lock = Promise.resolve();
const serial = (fn) => { const p = lock.then(fn, fn); lock = p.catch(() => {}); return p; };

const queue = (messages) => serial(async () => {
  const { pending = [] } = await chrome.storage.local.get("pending");
  const merged = pending.concat(messages).slice(-MAX_QUEUE);
  await chrome.storage.local.set({ pending: merged });
  return merged.length;
});

const drain = () => serial(async () => {
  const { pending = [] } = await chrome.storage.local.get("pending");
  if (!pending.length) return;
  try {
    for (let i = 0; i < pending.length; i += 300) await post("/ingest", { messages: pending.slice(i, i + 300) });
    await chrome.storage.local.set({ pending: [] });
  } catch (e) { /* server vẫn tắt */ }
});

chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  (async () => {
    try {
      if (msg.type === "ingest") {
        await drain();
        try { reply(await post("/ingest", { messages: msg.messages })); }
        catch (e) { reply({ queued: await queue(msg.messages), error: String(e) }); }
      } else if (msg.type === "diagnostic") {
        reply(await post("/diagnostic", msg.payload));
      } else if (msg.type === "known") {
        try { reply(await post("/known", { ids: msg.ids })); } catch (e) { reply({ known: [] }); }
      } else if (msg.type === "selectors") {
        const r = await fetch(SERVER + "/selectors");
        reply(r.ok ? await r.json() : {});
      } else if (msg.type === "health") {
        const { pending = [] } = await chrome.storage.local.get("pending");
        try {
          const r = await fetch(SERVER + "/health");
          reply({ ...(await r.json()), pending: pending.length });
        } catch (e) { reply({ ok: false, pending: pending.length }); }
      }
    } catch (e) { reply({ error: String(e) }); }
  })();
  return true;
});

chrome.alarms?.create?.("drain", { periodInMinutes: 2 });
chrome.alarms?.onAlarm?.addListener(drain);
