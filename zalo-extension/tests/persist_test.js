// Chạy: JSDOM_PATH=<đường dẫn tới node_modules/jsdom> node tests/persist_test.js
// Kiểm tra: content.js nhớ tin đã gửi qua lần tải lại tab; DB đổi thì gửi lại.
const { JSDOM } = require(process.env.JSDOM_PATH || "jsdom");
const fs = require("fs");
const EXT = process.argv[2] || require("path").resolve(__dirname, "..");
const code = fs.readFileSync(EXT + "/selectors.js", "utf8") + "\n" + fs.readFileSync(EXT + "/content.js", "utf8");
const storage = {};
let dbId = "db-A";
const html = `<div id="header"><div class="header-title">Nhóm Thử</div></div>
<div id="messageViewContainer"><div class="transform-gpu"><div id="messageViewScroll">
 <div class="block-date"><div class="chat-date">T2 28/12/2026</div>
  <div class="chat-item"><div id="bb_msg_id_7300000000001"><div class="message-sender-name-content">Người A</div>
   <div data-id="div_ReceivedMsg_Text">nhờ em kiểm tra bản build</div><div class="card-send-time__sendTime">09:00</div></div></div>
  <div class="chat-item"><div id="bb_msg_id_7300000000002"><div data-id="div_ReceivedMsg_Text">thêm phần login nữa nha</div>
   <div class="card-send-time__sendTime">09:01</div></div></div>
 </div></div></div></div>`;

async function boot() {
  const ingested = [];
  const dom = new JSDOM(html, { runScripts: "outside-only", pretendToBeVisual: true });
  const w = dom.window;
  w.chrome = {
    runtime: {
      lastError: null,
      onMessage: { addListener() {} },
      sendMessage(msg, cb) {
        setTimeout(() => {
          if (msg.type === "ingest") { ingested.push(...msg.messages); cb({ new: msg.messages.length }); }
          else if (msg.type === "health") cb({ ok: true, db_id: dbId });
          else if (msg.type === "known") cb({ known: [] });
          else cb({});
        }, 1);
      },
    },
    storage: { local: {
      async get(keys) { const o = {}; for (const k of [].concat(keys)) if (k in storage) o[k] = JSON.parse(JSON.stringify(storage[k])); return o; },
      async set(obj) { Object.assign(storage, JSON.parse(JSON.stringify(obj))); },
    } },
  };
  // giờ chạy nhanh: setTimeout dài (15 s lưu, 30 s tự cuộn) rút còn 5 ms; setInterval bỏ qua
  const realST = w.setTimeout.bind(w);
  w.setTimeout = (fn, ms, ...a) => realST(fn, ms >= 10000 ? 5 : ms, ...a);
  w.setInterval = () => 0;
  w.eval(code);
  await new Promise((r) => setTimeout(r, 300));
  dom.window.close();
  return ingested;
}

(async () => {
  const fail = (m) => { console.error("FAIL:", m); process.exit(1); };
  const first = await boot();
  if (first.length !== 2) fail(`lần đầu phải gửi 2 tin, gửi ${first.length}`);
  if (!storage.sentKeys || storage.sentKeys.length !== 2) fail("chưa lưu mã tin đã gửi: " + JSON.stringify(storage.sentKeys));
  if (storage.sentDb !== "db-A") fail("chưa lưu mã DB");
  const second = await boot();
  if (second.length !== 0) fail(`tải lại tab vẫn gửi lại ${second.length} tin`);
  dbId = "db-B";
  const third = await boot();
  if (third.length !== 2) fail(`DB mới phải gửi lại 2 tin, gửi ${third.length}`);
  if (storage.sentDb !== "db-B") fail("chưa cập nhật mã DB mới");
  console.log("OK: lần đầu gửi 2, tải lại gửi 0, đổi DB gửi lại 2");
})();
