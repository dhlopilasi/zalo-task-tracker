// Chạy trong tab chat.zalo.me của bạn. CHỈ ĐỌC: không gõ, không gửi tin.
// Thao tác duy nhất trên trang: cuộn vùng tin nhắn, và (khi bạn bật/bấm) mở một cuộc trò chuyện trong danh sách bên trái.
(() => {
  "use strict";
  let SEL = { ...ZTT_DEFAULT_SELECTORS };
  const sentKeys = new Set();
  const SENT_KEYS_MAX = 60000;                // giới hạn bộ nhớ chống gửi trùng (xóa bớt cái cũ nhất)
  const PERSIST_MAX = 20000;                  // số mã tin đã gửi được nhớ qua các lần tải lại tab
  let persistTimer = null;
  let markReady;
  const ready = new Promise((r) => { markReady = r; });   // đã nạp danh sách tin đã gửi từ lần trước
  const state = { backfilling: false, stop: false, autoRead: false, autoScroll: true, days: 90,
                  lastActivity: Date.now(), pauseUntil: 0, status: "đang chờ" };
  const AUTO_SCROLL_IDLE_MS = 60 * 1000;      // rảnh 1 phút → tự cuộn nhóm đang mở
  const CATCH_UP_EVERY_MS = 10 * 60 * 1000;   // nhóm đã nạp xong: đọc bù mỗi 10 phút
  const ALL_GROUPS_IDLE_MS = 5 * 60 * 1000;   // rảnh 5 phút → (tùy chọn) đi qua các nhóm khác
  const STOP_PAUSE_MS = 10 * 60 * 1000;       // bấm "Dừng" → tạm nghỉ tự động 10 phút
  const MAX_ROUNDS = 2000;
  const STABLE_ROUNDS = 4;                    // 4 vòng liền không tải thêm gì → đã tới đầu cuộc trò chuyện
  // phần ngày trong vạch ngày; trang thật có "Hôm nay", "T6 18/12/2026", "16:16  18/12/2026", "09:29  Hôm nay"
  const DATE_PART_RE = /(hôm nay|hôm qua|thứ (?:hai|ba|tư|năm|sáu|bảy)|chủ nhật|\d{1,2}\/\d{1,2}(?:\/\d{2,4})?)/i;
  const WEEKDAYS = { "chủ nhật": 0, "thứ hai": 1, "thứ ba": 2, "thứ tư": 3, "thứ năm": 4, "thứ sáu": 5, "thứ bảy": 6 };
  const TIME_RE = /^\d{1,2}:\d{2}$/;
  const TIME_ANY_RE = /(?<!\d)(\d{1,2}:\d{2})(?!\d)/;
  const URL_RE = /https?:\/\/[^\s<>"']+/g;

  // ---------- tiện ích DOM ----------
  const q = (root, key) => { for (const s of SEL[key] || []) { try { const el = root.querySelector(s); if (el) return el; } catch (e) {} } return null; };
  const qa = (root, key) => { for (const s of SEL[key] || []) { try { const els = root.querySelectorAll(s); if (els.length) return [...els]; } catch (e) {} } return []; };
  const matchesAny = (el, key) => (SEL[key] || []).some((s) => { try { return el.matches(s) || !!el.closest(s); } catch (e) { return false; } });
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const send = (msg) => new Promise((resolve) => {
    try {
      chrome.runtime.sendMessage(msg, (resp) => {
        const err = chrome.runtime.lastError;   // đọc để Chrome không báo "Unchecked runtime.lastError"
        resolve(err ? { error: err.message || String(err) } : (resp || {}));
      });
    } catch (e) { resolve({ error: String(e) }); }
  });

  function threadName() {
    const el = q(document, "threadTitle");
    return el ? el.textContent.trim() : "";
  }

  // Phần tử thật sự cuộn được. Nếu selector trúng một khung không cuộn (vd #messageViewScroll), đi lên tổ tiên cuộn được.
  function scrollBox() {
    const el = q(document, "messageScroll");
    for (let e = el; e && e !== document.body && e !== document.documentElement; e = e.parentElement) {
      if (e.scrollHeight > e.clientHeight + 4) return e;
    }
    return el;
  }

  // ---------- ngày ----------
  const pad = (n) => String(n).padStart(2, "0");
  const fmtDate = (d) => `${pad(d.getDate())}/${pad(d.getMonth() + 1)}/${d.getFullYear()}`;
  // "T6 18/12/2026" → "18/12/2026"; "09:29  Hôm nay" → "Hôm nay"; không phải vạch ngày → ""
  function datePart(text) {
    const t = (text || "").trim();
    if (!t || t.length >= 40) return "";
    const m = t.match(DATE_PART_RE);
    return m ? m[1] : "";
  }
  // đổi ngày tương đối sang dd/mm/yyyy ngay lúc đọc (tin xếp hàng chờ server sẽ không bị lệch "Hôm nay")
  function absoluteDate(part, nowMs = Date.now()) {
    const today = new Date(nowMs); today.setHours(0, 0, 0, 0);
    const p = (part || "").toLowerCase();
    const m = p.match(/(\d{1,2})\/(\d{1,2})(?:\/(\d{2,4}))?/);
    if (m) {
      let y = m[3] ? +m[3] : today.getFullYear();
      if (y < 100) y += 2000;
      let d = new Date(y, +m[2] - 1, +m[1]);
      if (!m[3] && d > today) d = new Date(y - 1, +m[2] - 1, +m[1]);
      return fmtDate(d);
    }
    if (p.includes("hôm qua")) return fmtDate(new Date(today.getFullYear(), today.getMonth(), today.getDate() - 1));
    if (p.includes("hôm nay")) return fmtDate(today);
    for (const [word, wd] of Object.entries(WEEKDAYS)) {
      if (p.includes(word)) {   // giống server: cùng thứ với hôm nay = 7 ngày trước
        const delta = ((today.getDay() - wd + 7) % 7) || 7;
        return fmtDate(new Date(today.getFullYear(), today.getMonth(), today.getDate() - delta));
      }
    }
    return "";
  }
  const dateMs = (abs) => { const m = (abs || "").match(/(\d{1,2})\/(\d{1,2})\/(\d{4})/); return m ? new Date(+m[3], +m[2] - 1, +m[1]).getTime() : NaN; };

  // ---------- đọc tin nhắn ----------
  function scan() {
    const box = scrollBox();
    const thread = threadName();
    if (!box || !thread) return [];
    // selector tin nhắn đầu tiên có kết quả + vạch ngày, xếp theo thứ tự trên trang
    const dates = new Set(qa(box, "dateSeparator"));
    const nodes = [...qa(box, "message"), ...dates].sort((a, b) =>
      a === b ? 0 : (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1));
    // nhóm 1-1 không có tên người gửi trên tin → người gửi tin nhận được chính là tên cuộc trò chuyện
    const hasSenderNames = !!q(box, "senderName");
    const hasDates = [...dates].some((d) => datePart(d.textContent));
    const now = Date.now();

    const out = [];
    let dateText = "", sepTime = "", lastSender = "", segment = [];
    // giờ chỉ hiện ở tin CUỐI của một loạt tin liên tiếp → tin không có giờ lấy giờ của tin SAU nó
    // trong cùng đoạn (giữa hai vạch); không có thì lấy giờ tin trước / giờ của vạch
    const closeSegment = () => {
      let next = "";
      for (let i = segment.length - 1; i >= 0; i--) {
        if (segment[i]._ownTime) next = segment[i]._ownTime;
        else if (next) segment[i].time_text = next;
      }
      let prev = "";
      for (const m of segment) {
        if (!m.time_text) m.time_text = prev || m._sepTime || "";
        prev = m.time_text;
        delete m._ownTime; delete m._sepTime;
      }
      segment = [];
    };
    for (const node of nodes) {
      if (dates.has(node)) {
        const part = datePart(node.textContent);
        if (part) {
          closeSegment();
          dateText = absoluteDate(part, now) || dateText;
          const t = node.textContent.match(TIME_ANY_RE);
          sepTime = t ? t[1] : "";
        }
        continue;
      }
      const raw = readMessage(node, thread, dateText || fmtDate(new Date(now)), lastSender, hasSenderNames);
      if (!raw) continue;
      raw._sepTime = sepTime;
      // tin ở mép trên của vùng đang hiển thị: chưa chắc người gửi/ngày (tin trước nó chưa tải) → để vòng sau
      if ((!raw.is_self && hasSenderNames && !raw._hasSender && !lastSender) || (hasDates && !dateText)) raw._unsure = true;
      delete raw._hasSender;
      if (!raw.is_self) lastSender = raw.sender_name;
      segment.push(raw);
      out.push(raw);
    }
    closeSegment();
    return out;
  }

  function readMessage(node, thread, dateText, lastSender, hasSenderNames) {
    const isSelf = matchesAny(node, "selfMessage") || 
      !!node.querySelector("[data-id^='div_SentMsg'],[data-id^='btn_SentMsg'],[data-id^='btn_LastSentMsg'],.floating-menu-wrapper--me");
    const senderEl = q(node, "senderName");
    const sender = senderEl ? senderEl.textContent.trim()
      : isSelf ? "" : (lastSender || (hasSenderNames ? "" : thread));
    const textEls = qa(node, "text");
    let content = textEls.map((e) => (e.innerText || e.textContent || "").trim()).filter(Boolean).join("\n");
    const mentions = qa(node, "mention").map((e) => e.textContent.trim().replace(/^@/, "")).filter(Boolean);
    const links = new Set([...node.querySelectorAll("a[href^='http']")].map((a) => a.href).filter((h) => !h.includes("chat.zalo.me")));
    (content.match(URL_RE) || []).forEach((u) => links.add(u));
    const titleEl = q(node, "linkTitle");
    const linkTitle = titleEl ? titleEl.textContent.trim() : "";
    const attachments = [];
    const fileEl = q(node, "fileName");
    if (fileEl) {
      const sizeEl = q(node, "fileSize");
      attachments.push({ name: fileEl.textContent.trim(), size: sizeEl ? sizeEl.textContent.trim() : "" });
    }
    if (!content && !attachments.length && !links.size) return null;
    let ownTime = "";
    const timeEl = q(node, "time");
    if (timeEl && TIME_RE.test(timeEl.textContent.trim())) ownTime = timeEl.textContent.trim();
    const idEl = node.id ? node : node.querySelector("[id^='bb_msg_id_']");
    const idMatch = ((idEl && idEl.id) || "").match(/(\d{6,})/);
    const zaloId = idMatch ? idMatch[1] : null;
    return {
      zalo_msg_id: zaloId, thread_id: thread, thread_name: thread, sender_name: sender, is_self: isSelf,
      content, mentions, links: [...links], link_title: linkTitle, attachments, date_text: dateText, time_text: ownTime,
      _ownTime: ownTime, _hasSender: !!senderEl
    };
  }

  const keyOf = (m) => m.zalo_msg_id ? `${m.thread_id}|${m.zalo_msg_id}` : `${m.thread_id}|${m.sender_name}|${m.content}|${m.date_text}|${m.time_text}`;

  // opts.final: gửi cả tin "chưa chắc" (đã tới đầu cuộc trò chuyện, không còn gì để tải thêm)
  // lưu mã tin đã gửi (gom 15 giây một lần) → tải lại tab không gửi lại tin cũ
  function persistSent() {
    if (persistTimer) return;
    persistTimer = setTimeout(async () => {
      persistTimer = null;
      const keys = [...sentKeys].filter((k) => /\|\d+$/.test(k)).slice(-PERSIST_MAX);
      try { await chrome.storage.local.set({ sentKeys: keys }); } catch (e) {}
    }, 15000);
  }

  async function flush(messages, opts = {}) {
    await ready;
    const fresh = [];
    for (const m of messages) {
      if (m._unsure && !opts.final) continue;
      const key = keyOf(m);
      if (sentKeys.has(key)) continue;
      sentKeys.add(key);
      const { _unsure, ...clean } = m;
      fresh.push([key, clean]);
    }
    if (sentKeys.size > SENT_KEYS_MAX) {   // Set giữ thứ tự thêm vào → xóa phần cũ nhất
      let n = sentKeys.size - SENT_KEYS_MAX + 5000;
      for (const k of sentKeys) { if (n-- <= 0) break; sentKeys.delete(k); }
    }
    if (!fresh.length) return { new: 0 };
    let sent = 0;
    for (let i = 0; i < fresh.length; i += 200) {
      const batch = fresh.slice(i, i + 200);
      const r = await send({ type: "ingest", messages: batch.map((x) => x[1]) });
      // lỗi mà nền cũng không xếp hàng được → bỏ đánh dấu để lần quét sau gửi lại
      if (r.error && r.queued == null) batch.forEach((x) => sentKeys.delete(x[0]));
      else sent += batch.length;
    }
    if (sent) persistSent();
    return { sent };
  }

  // ---------- theo dõi trực tiếp ----------
  let timer = null;
  const observer = new MutationObserver(() => {
    if (timer) return;
    timer = setTimeout(() => { timer = null; if (!state.backfilling) flush(scan()); }, 1500);
  });
  observer.observe(document.body, { childList: true, subtree: true, characterData: true });

  // chỉ sự kiện thật của người dùng (isTrusted) mới tính là "đang dùng"
  ["mousemove", "keydown", "mousedown", "wheel", "touchstart"].forEach((ev) =>
    window.addEventListener(ev, (e) => { if (e.isTrusted) state.lastActivity = Date.now(); }, { passive: true, capture: true }));

  // ---------- nạp lịch sử (cuộn ngược) ----------
  const validDays = (d) => Math.max(1, Math.min(3650, Math.round(+d) || state.days || 90));

  // cuộn lên đầu sao cho chắc chắn phát sinh sự kiện scroll (đặt scrollTop=0 khi đã ở 0 thì trình duyệt không báo gì)
  async function scrollToTop(box) {
    if (box.scrollTop <= 0) { box.scrollTop = Math.min(200, box.scrollHeight); await sleep(100); }
    box.scrollTop = 0;
  }

  // opts.interruptible: dừng ngay khi bạn chạm chuột/bàn phím
  // opts.untilKnown: dừng khi tin trên cùng đã có trong app (đọc bù phần bị sót)
  async function backfillCurrent(maxDays = 90, opts = {}) {
    maxDays = validDays(maxDays);
    const box = scrollBox();
    if (!box) return { error: "không tìm thấy vùng tin nhắn (cần Chẩn đoán)" };
    const thread = threadName();
    const cutoff = Date.now() - maxDays * 864e5;
    const startActivity = state.lastActivity;
    const userBack = () => opts.interruptible && state.lastActivity !== startActivity;
    // Tin đang hiện lúc bắt đầu và tin do chính lần chạy này gửi không được dùng làm mốc "đã có trong app":
    // chúng vừa được gửi lên bởi lần quét trực tiếp/lần chạy này nên không chứng minh phần cũ hơn đã đủ.
    const notAnchor = new Set(scan().map((m) => m.zalo_msg_id).filter(Boolean));
    let stable = 0, rounds = 0, reachedEnd = false, interrupted = false, caughtUp = false, stopped = false;
    let lastTop = null;
    while (rounds < MAX_ROUNDS) {
      if (state.stop) { stopped = true; break; }
      if (userBack() || threadName() !== thread) { interrupted = true; break; }
      rounds++;
      const before = box.scrollHeight;
      await scrollToTop(box);
      // chờ Zalo tải thêm; kiểm tra Dừng/hoạt động mỗi 200 ms để dừng nhanh
      const wait = 1200 + Math.random() * 600;
      for (let t = 0; t < wait && !state.stop && !userBack() && threadName() === thread; t += 200) await sleep(Math.min(200, wait - t));
      if (state.stop) { stopped = true; break; }
      if (threadName() !== thread) { interrupted = true; break; }   // bạn đã chuyển nhóm: kết quả quét không thuộc nhóm này
      const scanned = scan();
      const top = scanned.find((m) => m.zalo_msg_id);
      // hỏi TRƯỚC khi gửi: tin trên cùng đã có sẵn trong app (hoặc đã gửi ở phiên này) chưa
      let topKnown = false;
      if (opts.untilKnown && top && !notAnchor.has(top.zalo_msg_id)) {
        if (sentKeys.has(keyOf(top))) topKnown = true;
        else {
          const known = await send({ type: "known", ids: [top.zalo_msg_id] });
          topKnown = !!(known.known && known.known.length);
        }
      }
      scanned.forEach((m) => m.zalo_msg_id && notAnchor.add(m.zalo_msg_id));
      await flush(scanned);
      if (topKnown) { caughtUp = true; break; }
      if (oldestDateBefore(cutoff)) { reachedEnd = true; break; }
      // không tải thêm: chiều cao không đổi VÀ tin trên cùng không đổi (Zalo có thể ảo hóa, chiều cao giữ nguyên)
      const topId = top ? top.zalo_msg_id : null;
      stable = box.scrollHeight === before && topId === lastTop ? stable + 1 : 0;
      lastTop = topId;
      if (stable >= STABLE_ROUNDS) { reachedEnd = true; await flush(scan(), { final: true }); break; }
      state.status = `${opts.untilKnown ? "đọc bù" : "nạp lịch sử"} "${thread}" — vòng ${rounds}`;
    }
    box.scrollTop = box.scrollHeight;  // trả về cuối cuộc trò chuyện như Zalo mặc định
    return { thread, rounds, reachedEnd, interrupted, caughtUp, stopped };
  }

  const progressKey = (thread) => `bf:${thread}`;
  async function getProgress(thread) {
    const key = progressKey(thread);
    return (await chrome.storage.local.get(key))[key] || {};
  }
  async function saveProgress(thread, patch) {
    if (!thread) return;
    const key = progressKey(thread);
    await chrome.storage.local.set({ [key]: { ...(await getProgress(thread)), ...patch } });
  }

  // nạp lịch sử nếu chưa đủ, ngược lại đọc bù; trả về kết quả của lần chạy
  async function syncCurrent(opts = {}) {
    const thread = threadName();
    if (!thread || !scrollBox()) return null;
    const prog = await getProgress(thread);
    if (!prog.done || (prog.days || 0) < state.days) {
      state.status = `tự nạp lịch sử "${thread}"`;
      const r = await backfillCurrent(state.days, opts);
      if (r.reachedEnd && r.thread === thread) await saveProgress(thread, { done: true, days: state.days, at: Date.now(), caught: Date.now() });
      return r;
    }
    if (Date.now() - (prog.caught || 0) >= CATCH_UP_EVERY_MS) {
      const r = await backfillCurrent(state.days, { ...opts, untilKnown: true });
      if ((r.caughtUp || r.reachedEnd) && r.thread === thread) await saveProgress(thread, { caught: Date.now() });
      return r;
    }
    return null;
  }

  const autoPaused = () => Date.now() < state.pauseUntil;

  // ---------- tự cuộn khi bạn rảnh ----------
  async function autoScrollTick() {
    if (!state.autoScroll || state.backfilling || autoPaused()) return;
    if (Date.now() - state.lastActivity < AUTO_SCROLL_IDLE_MS) return;
    state.backfilling = true; state.stop = false;
    try {
      const r = await syncCurrent({ interruptible: true });
      if (r && r.interrupted) state.status = "tạm dừng tự cuộn (bạn đang dùng)";
      else if (r && r.stopped) state.status = "đã dừng";
      else if (r) state.status = "đang theo dõi";
    } finally { state.backfilling = false; }
  }
  setInterval(autoScrollTick, 30 * 1000);

  function oldestDateBefore(cutoffMs) {
    const box = scrollBox();
    if (!box) return false;
    for (const sep of qa(box, "dateSeparator")) {   // vạch đầu tiên có ngày (bỏ qua vạch không đọc được)
      const abs = absoluteDate(datePart(sep.textContent));
      if (abs) return dateMs(abs) < cutoffMs;
    }
    return false;
  }

  function convItems() {
    const list = q(document, "convList") || document;
    return qa(list, "convItem");
  }
  const convName = (item) => { const el = q(item, "convItemName"); return el ? el.textContent.trim() : ""; };
  const findConv = (name) => convItems().find((it) => convName(it) === name) || null;

  // Zalo bỏ qua item.click(); cần chuỗi pointer/mouse trên phần tiêu đề của mục (đã thử trên trang thật).
  // Chỉ dùng để MỞ một cuộc trò chuyện trong danh sách bên trái — không chạm vào gì khác.
  function pressConversation(item) {
    const el = item.querySelector(".conv-item-title__name") || item;
    const r = el.getBoundingClientRect();
    const init = { bubbles: true, cancelable: true, view: window, clientX: r.left + 30,
                   clientY: r.top + Math.min(r.height / 2, 30), button: 0, buttons: 1 };
    const PE = typeof PointerEvent === "function" ? PointerEvent : MouseEvent;
    for (const t of ["pointerover", "mouseover", "pointerdown", "mousedown", "pointerup", "mouseup", "click"]) {
      el.dispatchEvent(new (t.startsWith("pointer") ? PE : MouseEvent)(t, init));
    }
  }

  // nhận tên (tìm lại phần tử lúc mở vì danh sách có thể đã vẽ lại) hoặc phần tử
  async function openConversation(target) {
    const name = typeof target === "string" ? target : convName(target);
    const item = findConv(name) || (typeof target === "string" ? null : target);
    if (!item || !item.isConnected) return false;
    if (threadName() === name) return true;
    item.scrollIntoView({ block: "center" });
    pressConversation(item);
    for (let i = 0; i < 20; i++) { await sleep(300); if (threadName() === name) break; }
    await sleep(1500);
    return threadName() === name;
  }

  async function backfillAll(maxDays = 90, onlyNames = null) {
    maxDays = validDays(maxDays);
    const done = new Set();
    const list = q(document, "convList");
    let idle = 0;
    while (!state.stop && idle < 3) {
      const names = convItems().map(convName).filter((n) => n && !done.has(n));
      if (!names.length) {
        if (!list) break;
        const before = list.scrollTop;
        list.scrollTop += list.clientHeight * 0.8;
        await sleep(1200);
        idle = list.scrollTop === before ? idle + 1 : 0;
        continue;
      }
      for (const name of names) {
        if (state.stop) break;
        done.add(name);
        if (onlyNames && onlyNames.length && !onlyNames.includes(name)) continue;
        state.status = `mở "${name}" (${done.size})`;
        if (await openConversation(name)) {
          const r = await backfillCurrent(maxDays);
          if (r.reachedEnd && r.thread === name) await saveProgress(name, { done: true, days: maxDays, at: Date.now(), caught: Date.now() });
        }
      }
    }
    return { conversations: done.size };
  }

  // ---------- (tùy chọn) đi qua các nhóm khác khi bạn rảnh lâu ----------
  async function readOthersWhenIdle() {
    if (!state.autoRead || state.backfilling || autoPaused()) return;
    if (Date.now() - state.lastActivity < ALL_GROUPS_IDLE_MS) return;
    const startActivity = state.lastActivity;
    const original = threadName();
    const todo = [];
    for (const it of convItems()) {
      const name = convName(it);
      if (!name || name === original || todo.includes(name)) continue;
      const prog = await getProgress(name);
      if (q(it, "convUnread") || !prog.done || (prog.days || 0) < state.days ||
          Date.now() - (prog.caught || 0) >= CATCH_UP_EVERY_MS) todo.push(name);
    }
    // trong lúc chờ đọc tiến độ, việc khác có thể đã bắt đầu hoặc bạn đã quay lại
    if (!todo.length || state.backfilling || state.lastActivity !== startActivity || autoPaused()) return;
    state.backfilling = true; state.stop = false;
    try {
      for (const name of todo.slice(0, 10)) {
        if (state.stop || state.lastActivity !== startActivity) break; // bạn quay lại → dừng ngay
        state.status = `tự đọc: ${name}`;
        if (await openConversation(name)) {
          await flush(scan());
          const r = await syncCurrent({ interruptible: true });
          if (r && (r.interrupted || r.stopped)) break;
        }
      }
      if (state.lastActivity === startActivity && !state.stop && original && threadName() !== original) {
        await openConversation(original);
      }
    } finally { state.backfilling = false; state.status = "đang theo dõi"; }
  }
  setInterval(readOthersWhenIdle, 60 * 1000);

  // ---------- chẩn đoán: chỉ cấu trúc, không có nội dung chat ----------
  function skeleton(el, depth = 0, budget = { n: 0 }) {
    if (!el || depth > 30 || budget.n > 8000) return null;
    budget.n++;
    const mask = (s) => (s || "").replace(/\d{3,}/g, "#");
    const node = { t: el.tagName.toLowerCase() };
    if (el.id) node.id = mask(el.id);
    if (el.classList.length) node.c = [...el.classList].slice(0, 8).join(" ");
    const data = {};
    for (const a of el.attributes) if (a.name.startsWith("data-")) data[a.name] = mask(a.value).slice(0, 60);
    if (Object.keys(data).length) node.d = data;
    const ownText = [...el.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent.trim()).join(" ").trim();
    if (ownText) node.txt = TIME_RE.test(ownText) || (datePart(ownText) && ownText.length < 25) ? ownText : `<${ownText.length} ký tự>`;
    const kids = [...el.children].map((c) => skeleton(c, depth + 1, budget)).filter(Boolean);
    if (kids.length) node.k = kids;
    return node;
  }

  function selectorReport() {
    const report = {};
    for (const [key, list] of Object.entries(SEL)) {
      report[key] = list.map((s) => { try { return [s, document.querySelectorAll(s).length]; } catch (e) { return [s, "lỗi"]; } });
    }
    return report;
  }

  // ---------- nhận lệnh từ popup ----------
  chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
    (async () => {
      if (msg.type === "status") {
        const box = scrollBox();
        const scanned = scan();
        reply({ thread: threadName(), found: !!box, scanned: scanned.length, mine: scanned.filter((m) => m.is_self).length,
                withId: scanned.filter((m) => m.zalo_msg_id).length, status: state.status,
                autoScroll: state.autoScroll, days: state.days, progress: await getProgress(threadName()),
                backfilling: state.backfilling, autoRead: state.autoRead,
                pausedFor: Math.max(0, Math.round((state.pauseUntil - Date.now()) / 1000)) });
      } else if (msg.type === "backfillCurrent" || msg.type === "backfillAll") {
        if (state.backfilling) return reply({ error: "đang chạy" });
        state.backfilling = true; state.stop = false; state.pauseUntil = 0;
        reply({ started: true });
        try {
          const days = validDays(msg.days);
          let r;
          if (msg.type === "backfillAll") r = await backfillAll(days, msg.onlyNames);
          else {
            r = await backfillCurrent(days);
            if (r.reachedEnd) await saveProgress(r.thread, { done: true, days, at: Date.now(), caught: Date.now() });
          }
          state.status = `xong: ${JSON.stringify(r)}`;
        } finally { state.backfilling = false; }
      } else if (msg.type === "stop") {
        // "Dừng" phải có hiệu lực thật: bấm ở popup không phải hoạt động trên trang, nên tạm nghỉ tự động 10 phút
        state.stop = true; state.pauseUntil = Date.now() + STOP_PAUSE_MS; state.status = "đã dừng (tạm nghỉ tự động 10 phút)";
        reply({ ok: true });
      } else if (msg.type === "setAutoRead") {
        state.autoRead = !!msg.value; reply({ ok: true });
      } else if (msg.type === "setAutoScroll") {
        state.autoScroll = !!msg.value; if (state.autoScroll) state.pauseUntil = 0; reply({ ok: true });
      } else if (msg.type === "setDays") {
        state.days = Math.max(1, Math.min(3650, Math.round(+msg.value) || 90)); reply({ ok: true });
      } else if (msg.type === "diagnostic") {
        const r = await send({ type: "diagnostic", payload: {
          url: location.href.replace(/[?#].*/, ""), at: new Date().toISOString(), selectors: selectorReport(),
          thread_found: !!threadName(), sample_scan: scan().slice(-3).map((m) => ({ ...m, content: `<${m.content.length} ký tự>`,
            sender_name: m.sender_name ? "<có>" : "", thread_name: "<có>", thread_id: "<có>", link_title: m.link_title ? "<có>" : "",
            mentions: m.mentions.length, links: m.links.length })),
          tree: skeleton(document.body) } });
        reply(r);
      } else {
        reply({ error: "lệnh không rõ" });
      }
    })().catch((e) => { try { reply({ error: String(e) }); } catch (_) {} });
    return true;
  });

  // ---------- khởi động ----------
  // nạp mã tin đã gửi từ lần trước; nếu server báo DB khác (đã xóa/thay DB) thì bỏ đi để gửi lại toàn bộ
  async function loadSent() {
    try {
      const saved = await chrome.storage.local.get(["sentKeys", "sentDb"]);
      const health = await send({ type: "health" });
      const dbId = health && health.db_id;
      const sameDb = !dbId || !saved.sentDb || saved.sentDb === dbId;
      if (sameDb) for (const k of saved.sentKeys || []) sentKeys.add(k);
      if (dbId && saved.sentDb !== dbId) await chrome.storage.local.set({ sentDb: dbId, ...(sameDb ? {} : { sentKeys: [] }) });
    } catch (e) { /* không nạp được thì gửi lại như cũ — server tự bỏ tin trùng */ }
    markReady();
  }

  (async () => {
    await loadSent();
    const stored = await chrome.storage.local.get(["autoRead", "autoScroll", "days"]);
    state.autoRead = !!stored.autoRead;
    state.autoScroll = stored.autoScroll !== false;  // mặc định bật
    state.days = Math.max(1, Math.min(3650, Math.round(+stored.days) || 90));
    const overrides = await send({ type: "selectors" });
    if (overrides && !overrides.error) for (const [k, v] of Object.entries(overrides)) if (Array.isArray(v)) SEL[k] = v;
    state.status = "đang theo dõi";
    flush(scan());
  })();
})();
