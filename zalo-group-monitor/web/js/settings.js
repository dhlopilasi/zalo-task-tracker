// Trang Cài đặt: tôi là ai, nhóm công ty, danh mục, nhận diện lại, AI + API dự phòng, trạng thái extension.
// Mỗi khối một <form>. Form chỉ dựng một lần: làm mới 30 s chỉ cập nhật các dòng chỉ đọc, không đụng ô đang gõ.
// Key API: chỉ gửi đi, xoá khỏi ô sau khi lưu; máy chủ chỉ trả 4 ký tự cuối.
import { api, el, errorState, fmtClock, joinMeta, loadingState, onRefresh, toast } from "./core.js";

const STALE_MS = 30 * 60_000;
const KEY_PATTERN = /^[\x21-\x7e]{10,300}$/;   // cùng quy tắc với máy chủ: ASCII, không khoảng trắng

// lượt "Chạy AI ngay" đang chờ: để ở module, chuyển trang rồi quay lại cũng không gửi được lần thứ hai
let aiRun = null;
let aiRunResult = "";

/** Render trang Cài đặt vào view (do router cấp). */
export async function renderSettings(view) {
  const s = { view, data: null, seq: 0, providers: new Map(), gemini: null };
  onRefresh(() => refresh(s));   // đăng ký trước mọi await

  s.content = el("div", null, loadingState());
  view.append(el("div", { class: "page-head" }, el("h1", { class: "page-title" }, "Cài đặt")), s.content);
  await load(s);
}

async function load(s) {
  let data;
  try {
    data = await api("/api/settings");
  } catch (error) {
    if (!s.view.isConnected) return;
    s.content.replaceChildren(errorState(error, () => {
      s.content.replaceChildren(loadingState());
      load(s);
    }));
    return;
  }
  if (!s.view.isConnected) return;
  s.data = data;
  build(s);
  paintStatus(s);
  await loadExtension(s);
}

/** Làm mới: chỉ các dòng trạng thái. */
async function refresh(s) {
  if (!s.data || !s.view.isConnected) return;
  await Promise.all([reload(s), loadExtension(s)]);
}

async function reload(s) {
  const seq = s.seq;
  let data;
  try {
    data = await api("/api/settings");
  } catch {
    return;                                   // header đã báo mất kết nối
  }
  if (seq !== s.seq || !s.view.isConnected) return;   // vừa lưu xong: bỏ câu trả lời cũ
  s.data = data;
  paintStatus(s);
}

/* ---------- Dùng chung ---------- */

/** Khoá nút trong lúc chạy (chống bấm hai lần), hiện "Đang gửi…", lỗi thì toast. Trả true nếu xong. */
async function busy(button, work) {
  if (button.disabled) return false;
  const label = button.textContent;
  const hadFocus = document.activeElement === button;
  button.disabled = true;
  button.textContent = "Đang gửi…";
  try {
    await work();
    return true;
  } catch (error) {
    toast(error.message, "error");
    return false;
  } finally {
    button.disabled = false;
    button.textContent = label;
    // trình duyệt bỏ focus khỏi nút bị khoá: trả lại
    if (hadFocus && (!document.activeElement || document.activeElement === document.body)) button.focus();
  }
}

async function saveSettings(s, changes) {
  const data = await api("/api/settings", changes);
  s.seq += 1;
  s.data = data;
  paintStatus(s);
}

/** <form> có nút Lưu; collect() trả thân request, hoặc null nếu dữ liệu chưa hợp lệ. */
function settingsForm(s, attrs, collect, done, ...children) {
  const save = el("button", { type: "submit", class: "btn btn-primary" }, attrs.saveLabel || "Lưu");
  return el("form", { class: "form", id: attrs.id, novalidate: true, onsubmit: (event) => {
    event.preventDefault();
    if (save.disabled) return;
    const changes = collect();
    if (!changes) return;
    busy(save, async () => {
      await saveSettings(s, changes);
      toast(done);
    });
  } }, ...children, el("div", { class: "form-actions" }, save));
}

function field(id, label, control, hint) {
  if (hint) control.setAttribute("aria-describedby", `${id}-hint`);
  control.id = id;
  return el("div", { class: "field" },
    el("label", { class: "field-label", for: id }, label),
    control,
    hint ? el("span", { class: "field-hint", id: `${id}-hint` }, hint) : null);
}

function textInput(value) {
  return el("input", { type: "text", value: value || "", autocomplete: "off" });
}

const splitComma = (text) => text.split(",").map((x) => x.trim()).filter(Boolean);
const splitLines = (text) => text.split("\n").map((x) => x.trim()).filter(Boolean);

/** Danh sách checkbox nhóm Zalo. Nhóm đã lưu mà chưa có trong danh sách vẫn hiện để không bị mất khi lưu. */
function groupChecks(legend, groups, selected) {
  const names = [...new Set([...groups, ...selected])];
  const boxes = names.map((name) =>
    el("input", { type: "checkbox", value: name, checked: selected.includes(name) }));
  const node = el("fieldset", { class: "set-groups" },
    el("legend", { class: "field-label" }, legend),
    names.length
      ? el("div", { class: "checks set-scroll" },
        names.map((name, i) => el("label", { class: "check" }, boxes[i], el("span", null, name))))
      : el("p", { class: "muted small" }, "Chưa thấy cuộc trò chuyện nào. Mở tab Zalo Web để tiện ích đọc tin."));
  return { node, values: () => boxes.filter((b) => b.checked).map((b) => b.value) };
}

function section(title, ...children) {
  return el("section", { class: "section" }, el("h2", { class: "section-title" }, title), ...children);
}

/* ---------- Dựng trang ---------- */

function build(s) {
  s.extension = el("div", { class: "stack", role: "status" }, loadingState());
  s.content.replaceChildren(el("div", { class: "cols" },
    el("div", { class: "col-main" },
      identitySection(s),
      companySection(s),
      categorySection(s),
      reextractSection(s),
      aiSection(s),
      backupSection(s),
      runSection(s)),
    el("aside", { class: "col-side panel" },
      el("h2", { class: "section-title" }, "Tiện ích trên Brave"),
      s.extension)));
}

function identitySection(s) {
  const { identity } = s.data;
  const name = textInput(identity.my_display_name);
  const strong = textInput((identity.strong_aliases || []).join(", "));
  const weak = textInput((identity.weak_aliases || []).join(", "));
  return section("Tôi là ai", settingsForm(s, { id: "set-identity" },
    () => {
      if (!name.value.trim()) {
        toast("Tên hiển thị không được để trống.", "error");
        name.focus();
        return null;
      }
      return { my_display_name: name.value.trim(), strong_aliases: splitComma(strong.value),
               weak_aliases: splitComma(weak.value) };
    },
    "Đã lưu. Tin mới sẽ dùng cài đặt này.",
    field("set-name", "Tên hiển thị", name),
    field("set-strong", "Cách gọi chắc chắn là tôi", strong, "Phân cách bằng dấu phẩy."),
    field("set-weak", "Cách gọi có thể trùng người khác", weak,
      "Phân cách bằng dấu phẩy. Việc khớp các tên này được đánh dấu \"cần xác nhận\".")));
}

function companySection(s) {
  const checks = groupChecks("Chọn các nhóm của công ty", s.data.groups, s.data.company_groups || []);
  return section("Nhóm công ty",
    el("p", { class: "section-note" }, "Trang Tài nguyên chỉ hiện link và file từ các nhóm này."),
    settingsForm(s, { id: "set-company" }, () => ({ company_groups: checks.values() }),
      "Đã lưu nhóm công ty.", checks.node));
}

function categorySection(s) {
  const area = el("textarea", { rows: 6, value: (s.data.resource_categories || []).join("\n") });
  return section("Danh mục tài nguyên",
    settingsForm(s, { id: "set-categories" }, () => ({ resource_categories: splitLines(area.value) }),
      "Đã lưu danh mục.", field("set-cats", "Mỗi dòng một danh mục", area)));
}

function reextractSection(s) {
  const result = el("p", { class: "form-result", role: "status" });
  const button = el("button", { type: "submit", class: "btn" }, "Nhận diện lại");
  const form = el("form", { class: "form", id: "set-reextract", onsubmit: (event) => {
    event.preventDefault();
    busy(button, async () => {
      result.textContent = "";
      const { result: r } = await api("/api/reextract", {});
      result.textContent = `Giữ ${r.kept} task đã chỉnh · tạo lại ${r.created} task (thay cho ${r.removed} task cũ).`;
      toast("Đã nhận diện lại task.");
      await reload(s);
    });
  } }, el("div", { class: "form-actions" }, button), result);
  return section("Nhận diện lại task",
    el("p", { class: "section-note prose" },
      "Chạy lại luật nhận diện trên mọi tin đã lưu (sau khi đổi tên, biệt danh hoặc khi luật được cập nhật). " +
      "Task bạn đã đánh dấu xong, bỏ qua hoặc sửa hạn được giữ nguyên."),
    form);
}

/* ---------- Key và model ---------- */

/** Form lưu key của một provider; key chỉ nằm trong ô password và bị xoá ngay khi lưu xong. */
function keyForm(s, provider, label, onSaved) {
  const input = el("input", { type: "password", id: `set-key-${provider}`,
    autocomplete: "new-password",
    spellcheck: "false" });
  const save = el("button", { type: "submit", class: "btn" }, "Lưu key");
  const status = el("span", { class: "field-hint", id: `set-key-${provider}-hint` });
  input.setAttribute("aria-describedby", status.id);
  const form = el("form", { class: "form", id: `set-keyform-${provider}`, novalidate: true, onsubmit: (event) => {
    event.preventDefault();
    if (save.disabled) return;
    const key = input.value.trim();
    if (!KEY_PATTERN.test(key)) {
      toast("Key cần từ 10 đến 300 ký tự không dấu, không có khoảng trắng.", "error");
      input.focus();
      return;
    }
    busy(save, async () => {
      const reply = await api("/api/keys", { provider, key });
      input.value = "";
      toast(`Đã lưu key …${reply.last4}.`);
      onSaved();
      s.seq += 1;
      await reload(s);
    });
  } },
  el("div", { class: "field" },
    el("label", { class: "field-label", for: input.id }, `API key ${label}`),
    el("div", { class: "set-inline" }, input, save),
    status));
  return { form, status };
}

/**
 * Ô model: chưa có danh sách thì là ô nhập, tải xong thì thành <select>.
 * "Tải model" không lưu gì; phải bấm Lưu của form chứa nó.
 */
function modelPicker(provider, label, saved, placeholder) {
  const id = `set-model-${provider}`;
  const box = el("div", { class: "set-model" });
  const error = el("p", { class: "form-result", role: "status" });
  const picker = { box, error, value: () => picker.control.value.trim() };

  picker.setModels = (models, current) => {
    const options = [...new Set([current, ...models].filter(Boolean))];
    picker.control = models.length || current
      ? el("select", { id, value: current || options[0] }, options.map((m) => el("option", { value: m }, m)))
      : el("input", { type: "text", id, autocomplete: "off", placeholder });
    box.replaceChildren(picker.control);
  };
  picker.setModels([], saved);

  picker.load = el("button", { type: "button", class: "btn", onclick: () => busy(picker.load, async () => {
    error.textContent = "";
    let models;
    try {
      ({ models } = await api("/api/models", { provider }));
    } catch (failure) {
      error.textContent = `Không lấy được danh sách model: ${failure.message}`;
      throw failure;
    }
    if (!models.length) {
      error.textContent = "Danh sách model trống.";
      return;
    }
    picker.setModels(models, picker.value());
    toast(`Đã tải ${models.length} model. Bấm Lưu để dùng model đang chọn.`);
  }) }, provider === "gemini" ? "Tải danh sách model" : "Tải model");

  picker.field = el("div", { class: "field" },
    el("label", { class: "field-label", for: id }, label),
    el("div", { class: "set-inline" }, box, picker.load),
    error);
  return picker;
}

function aiSection(s) {
  const { ai } = s.data;
  s.aiStatus = el("p", { class: "set-status", role: "status" });
  const picker = modelPicker("gemini", "Model Gemini", ai.ai_model, "bấm \"Tải danh sách model\"");
  const key = keyForm(s, "gemini", "Gemini", () => {
    picker.setModels([], picker.value());
    picker.error.textContent = "";
  });
  s.gemini = { picker, keyStatus: key.status };

  const enabled = el("input", { type: "checkbox", class: "switch", role: "switch", checked: ai.ai_enabled });
  const limit = el("input", { type: "number", min: 1, max: 500, step: 1, value: ai.ai_daily_limit });
  const days = el("input", { type: "number", min: 1, max: 90, step: 1, value: ai.ai_lookback_days });
  const exclude = groupChecks("Không gửi các cuộc trò chuyện này lên AI", s.data.groups, ai.ai_exclude_groups || []);

  const whole = (input, min, max, label) => {
    const n = Number(input.value);
    if (Number.isInteger(n) && n >= min && n <= max) return n;
    toast(`${label} phải là số nguyên từ ${min} đến ${max}.`, "error");
    input.focus();
    return null;
  };
  const form = settingsForm(s, { id: "set-ai", saveLabel: "Lưu cài đặt AI" },
    () => {
      const calls = whole(limit, 1, 500, "Số lần gọi mỗi ngày");
      if (calls === null) return null;
      const lookback = whole(days, 1, 90, "Số ngày xét lại");
      if (lookback === null) return null;
      return { ai_enabled: enabled.checked, ai_model: picker.value(), ai_daily_limit: calls,
               ai_lookback_days: lookback, ai_exclude_groups: exclude.values() };
    },
    "Đã lưu cài đặt AI.",
    el("label", { class: "check" }, enabled, el("span", null, "Bật AI kiểm tra task (server tự chạy mỗi 10 phút)")),
    picker.field,
    el("div", { class: "set-pair" },
      field("set-limit", "Số lần gọi tối đa mỗi ngày", limit, "Mỗi lần gọi xem khoảng 15 tin."),
      field("set-days", "Chỉ xem tin trong (ngày)", days)),
    exclude.node);

  return section("AI kiểm tra task",
    el("p", { class: "section-note prose" },
      "AI chạy trên máy chủ của nhà cung cấp, không chạy trên máy bạn. Luật nhận diện vẫn chạy trước. AI chỉ xem " +
      "lại tin luật coi là task và tin có tên, @tag hoặc hạn mà luật bỏ qua, mỗi lần gửi khoảng 15 tin kèm vài tin " +
      "trước đó làm ngữ cảnh. Gói miễn phí có thể dùng dữ liệu gửi lên để cải thiện sản phẩm, nên hãy loại các " +
      "cuộc trò chuyện riêng tư ở bên dưới."),
    s.aiStatus,
    el("div", { class: "stack set-gap" },
      key.form,
      el("p", { class: "field-hint" }, "Tạo key ở ", externalLink("https://aistudio.google.com/apikey"), "."),
      form));
}

function externalLink(url) {
  return el("a", { href: url, target: "_blank", rel: "noopener noreferrer" }, url.replace(/^https:\/\//, ""));
}

function providerBlock(s, p) {
  const picker = modelPicker(p.id, `Model ${p.label}`, p.model, "bấm \"Tải model\" sau khi lưu key");
  const key = keyForm(s, p.id, p.label, () => {
    picker.setModels([], picker.value());
    picker.error.textContent = "";
  });
  const enabled = el("input", { type: "checkbox", class: "switch", role: "switch", checked: p.enabled });
  s.providers.set(p.id, { picker, enabled, keyStatus: key.status });
  const form = settingsForm(s, { id: `set-backup-${p.id}` },
    () => ({ ai_backups: { [p.id]: { model: picker.value(), enabled: enabled.checked } } }),
    `Đã lưu ${p.label}.`,
    picker.field,
    el("label", { class: "check" }, enabled, el("span", null, "Dùng khi Gemini hết lượt")));
  return el("div", { class: "set-provider" },
    el("h3", null, p.label),
    el("p", { class: "field-hint" }, "Tạo key ở ", externalLink(p.key_url), "."),
    key.form,
    form);
}

function backupSection(s) {
  return section("API dự phòng",
    el("p", { class: "section-note" },
      "Dùng khi Gemini hết lượt hoặc quá tải, thử lần lượt từ trên xuống. Đều có gói miễn phí."),
    s.data.providers.map((p) => providerBlock(s, p)));
}

function runSection(s) {
  s.chain = el("p", { class: "set-status" });
  s.runResult = el("p", { class: "form-result", role: "status" }, aiRunResult);
  s.run = el("button", { type: "button", class: "btn", onclick: () => runAi(s) }, "Chạy AI ngay (1 lần gọi)");
  if (aiRun) follow(s);
  return section("Chạy thử AI", el("div", { class: "stack" },
    s.chain, el("div", { class: "form-actions" }, s.run), s.runResult));
}

function runAi(s) {
  if (aiRun) return;
  const hadFocus = document.activeElement === s.run;
  aiRunResult = "";
  s.runResult.textContent = "";
  aiRun = api("/api/ai/run", {}).then(({ stats }) => {
    aiRunResult = stats.error
      ? `AI chưa chạy xong: ${stats.error}`
      : `AI đã xem ${stats.reviewed} tin: ${stats.tasks} là task, ${stats.rejected} không phải.`;
    toast(aiRunResult, stats.error ? "error" : "ok");
  }, (error) => {
    aiRunResult = `AI chưa chạy được: ${error.message}`;
    toast(aiRunResult, "error");
  }).finally(() => {
    aiRun = null;
  });
  follow(s).then(() => {
    if (hadFocus && s.view.isConnected && document.activeElement === document.body) s.run.focus();
  });
}

/** Trang (có thể là lần mở mới) chờ lượt đang chạy rồi cập nhật lại nút và kết quả. */
async function follow(s) {
  const pending = aiRun;
  // s.run chưa có chain khi đang dựng trang: paintStatus vẽ ngay sau đó
  if (s.chain.textContent) paintRun(s);
  await pending;
  if (!s.view.isConnected) return;
  s.runResult.textContent = aiRunResult;
  paintRun(s);
  s.seq += 1;
  await reload(s);
}

/* ---------- Dòng chỉ đọc ---------- */

function paintRun(s) {
  const chain = s.data.chain || [];
  s.run.disabled = Boolean(aiRun) || !chain.length;
  s.run.textContent = aiRun ? "Đang gửi…" : "Chạy AI ngay (1 lần gọi)";
}

function keyText(info) {
  return info && info.has_key ? `Đang có key …${info.last4}` : "Chưa có key";
}

function paintKey(s, id, status, picker) {
  const info = s.data.keys[id];
  status.textContent = keyText(info);
  if (picker.load.textContent !== "Đang gửi…") picker.load.disabled = !(info && info.has_key);
}

/** Lỗi của nhà cung cấp thường rất dài: giữ câu đầu, tối đa 120 ký tự. */
function shortError(text) {
  const full = String(text).trim();
  const first = full.split(/(?<=[.!?])\s|\n/)[0];
  const cut = first.slice(0, 120).trimEnd();
  return cut === full ? full : `${cut.replace(/[.:,]$/, "")}…`;
}

function paintStatus(s) {
  const { ai, ai_last: last, chain } = s.data;
  s.aiStatus.textContent = joinMeta(
    `Hôm nay đã gọi ${s.data.usage_today}/${ai.ai_daily_limit} lần`,
    `còn ${s.data.pending} tin chờ AI xem`,
    last && last.at ? `lượt gần nhất ${fmtClock(last.at)}: xem ${last.reviewed || 0} tin` : null,
    last && last.error ? `lỗi: ${shortError(last.error)}` : null).join("");
  if (last && last.error) s.aiStatus.title = last.error;
  else s.aiStatus.removeAttribute("title");
  paintKey(s, "gemini", s.gemini.keyStatus, s.gemini.picker);
  for (const [id, p] of s.providers) {
    paintKey(s, id, p.keyStatus, p.picker);
    p.enabled.disabled = !(s.data.keys[id] && s.data.keys[id].has_key);
  }
  s.chain.textContent = chain.length
    ? `Thứ tự sẽ thử: ${chain.join(" → ")}`
    : "Chưa có API nào sẵn sàng. Cần lưu key và chọn model.";
  paintRun(s);
}

async function loadExtension(s) {
  let overview;
  try {
    overview = await api("/api/overview");
  } catch (error) {
    if (s.view.isConnected) s.extension.replaceChildren(el("p", null, error.message));
    return;
  }
  if (!s.view.isConnected) return;
  const now = new Date(overview.now || Date.now());
  const last = overview.last_ingest ? new Date(overview.last_ingest) : null;
  const known = last && !Number.isNaN(last.getTime());
  const stale = !known || now - last > STALE_MS;
  s.extension.replaceChildren(
    el("p", { class: "num" }, `Đã lưu ${overview.messages} tin.`),
    el("p", { class: "num" }, known
      ? `Lần nhận cuối: ${fmtClock(overview.last_ingest, now)}.`
      : "Chưa nhận tin kể từ khi máy chủ chạy."),
    stale ? el("p", { class: "strong" },
      known ? "Đã hơn 30 phút chưa nhận tin. " : null,
      "Mở tab Zalo Web (chat.zalo.me) trong Brave.") : null);
}
