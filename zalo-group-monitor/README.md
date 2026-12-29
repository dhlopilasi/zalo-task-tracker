# Zalo Group Monitor

## Zalo Task Tracker (tiện ích Brave + nhắc việc)

Đọc tin trong tab chat.zalo.me của bạn bằng tiện ích `../zalo-extension`, tự nhận ra task + deadline, nhắc bằng thông báo desktop, và gom link/file vào **Kho tài nguyên**. Mọi thứ ở trên máy; tiện ích chỉ đọc, không bao giờ gửi tin.

**Cài tiện ích (Brave, profile Work):** mở `brave://extensions` → bật *Developer mode* → *Load unpacked* → chọn thư mục `zalo-extension`. Tải lại tab chat.zalo.me (F5).

**Chạy:** `./run.sh` → mở http://127.0.0.1:8501 (trang **Task**, **Kho tài nguyên**, **Cài đặt Zalo**).

- Task = tin có tag @tên / @All / gọi tên ("anh Minh", "Phát ơi") **và** có hành động hoặc deadline.
- Deadline tiếng Việt: "17h thứ 6", "mai", "chiều nay", "5/1", "cuối tuần" (= 17:00 thứ Sáu), "2 ngày nữa"… Không có giờ → 17:00 (đánh dấu "giờ ước đoán").
- Nhắc (chỉ task của bạn): khi có task mới, còn 1 ngày, còn 2 giờ, đến hạn. Task bạn giao cho người khác: nhắc lúc đến hạn.
- **Tự cuộn** (mặc định bật): rảnh 1 phút → tự cuộn ngược nạp lịch sử nhóm đang mở; nạp đủ rồi thì mỗi 10 phút đọc bù tới tin đã lưu. Chạm chuột/bàn phím là dừng và về cuối. Nút **Dừng** tạm ngưng tự cuộn 10 phút.
- Popup tiện ích: nạp lịch sử (cuộc trò chuyện đang mở hoặc tất cả), tự mở các nhóm khác khi rảnh 5 phút (tùy chọn, sẽ đánh dấu "đã xem"), **Chẩn đoán** (gửi cấu trúc trang — không có nội dung chat — vào `data/diagnostics/`).
- Tin lưu từ bản tiện ích cũ (chưa có mã tin) tự được gộp khi bản mới đọc lại; trang **Cài đặt Zalo → Nhận diện lại** chạy lại luật trên mọi tin (giữ task bạn đã chỉnh).
- Selector đọc trang có thể ghi đè ở `data/selectors.json` mà không cần cài lại tiện ích.
- Server chỉ nghe 127.0.0.1:8765. Ngoài việc nhận tin, nó phục vụ giao diện web ở http://127.0.0.1:8765/; API của giao diện chỉ nhận request từ chính trang đó (cùng origin). Các endpoint của tiện ích không đổi: chỉ tiện ích này (ID cố định `gkhkneeaccgaaadfkjhgfamibbifbdee`) được gọi từ trình duyệt.

### Giao diện web

Địa chỉ: http://127.0.0.1:8765/ (hoặc http://localhost:8765/), do chính server nhận tin phục vụ, gồm 4 trang **Việc**, **Tài nguyên**, **Tin nhắn**, **Cài đặt**. Giao diện Streamlit ở cổng 8501 vẫn chạy song song và dùng chung dữ liệu. Sau khi cập nhật mã, dừng rồi chạy lại `./run.sh` để server nạp giao diện mới.

---

A local, privacy-first Streamlit application for importing, searching, filtering, and analyzing ordinary Zalo personal-group conversations.

> Process messages only with authorization from the group and respect every member's privacy. There is no Zalo account login, telemetry, cloud synchronization, or hidden monitoring.

## Official data-acquisition findings

The official Zalo For Developers documentation is oriented toward Zalo Official Accounts, Zalo Mini Apps, Zalo Login, and other documented platform products. Zalo OA APIs and GMF APIs do not provide ordinary personal Zalo group conversation export or a documented personal-group message collection interface. The repository therefore does not implement an unofficial Zalo API, browser-cookie extraction, database access, traffic interception, or authentication bypass.

A compatible official personal-chat export was not verified. This first version uses only user-authorized imports:

- CSV
- JSON
- Plain TXT
- Manual paste

Additional adapters can be added only when a legitimate source format or API is documented and the user has authorization.

## Import formats

CSV fields: `timestamp`, `sender_name`/`sender`, `message_content`/`content`/`message`, optional `group_name`/`group`, and `message_type`. Missing `timestamp` or message content is reported, not silently discarded.

JSON: a JSON array of objects or an object with a `messages` array. Object field names are the same as CSV. Example: `sample_data/example_messages.json`.

TXT supports two documented lines only:

```text
[2026-12-04T08:30:00+07:00] An: Nộp báo cáo ngày mai
2026-12-04T08:30:00+07:00|Binh|Cuộc họp lúc 19h
```

No Zalo native export format is assumed. TXT/CSV/JSON are templates supplied by this application.

## Install on Ubuntu

```bash
cd "zalo-group-monitor"
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```

The app defaults to `127.0.0.1:8501`. Open `http://127.0.0.1:8501`.

## Use

1. Open **Import Center** and import one of the example files or paste a message.
2. Preview valid records and validation errors before saving.
3. Use **Keyword Manager** to edit categories, matching modes, priorities, exclusions, and enabled state.
4. Use **Message Explorer** for full-text search and sender/group/date/keyword filters.
5. Use **Analytics** for sender and keyword trends.
6. Use **AI Analysis** only after starting Ollama locally. The application sends only selected local messages to Ollama on `127.0.0.1:11434`.
7. Use **Privacy** to pseudonymize sender names or permanently delete all application data.

## Keyword behavior

- `phrase`: accent-insensitive exact phrase with word boundaries.
- `contains`: accent-insensitive substring match.
- `regex`: regular expression against original text.
- Exclusion keywords suppress the whole message if present.

Timestamps are normalized to `Asia/Ho_Chi_Minh`. Duplicate imports are detected with a SHA-256 hash of group, sender, content, and timestamp.

## AI kiểm tra task (Gemini, chạy trên máy chủ)

Máy chỉ có CPU + card tích hợp nên không chạy model trên máy. AI dùng Gemini API (gói miễn phí của Google):

1. Tạo key ở https://aistudio.google.com/apikey.
2. Mở **Cài đặt Zalo** → mục *AI kiểm tra task* → dán key → **Lưu key** (lưu ở `data/secrets.json`, quyền 600;
   hoặc đặt biến môi trường `GEMINI_API_KEY`).
3. **Tải danh sách model** → chọn model (Flash bản ổn định nằm đầu) → bật **AI kiểm tra task** → **Lưu cài đặt AI**.

Luật nhận diện vẫn chạy trước. Server gửi cho AI mỗi 10 phút (tối đa 3 lần gọi, mỗi lần ~15 tin kèm 3 tin trước làm
ngữ cảnh): các tin luật coi là task và tin có tên/@tag/hạn mà luật bỏ qua, trong N ngày gần nhất. Kết quả lưu ở bảng
`ai_reviews` và được áp lại khi nhận diện lại. Task bạn đã chỉnh không bị AI đổi. Tin AI loại nằm trong mục
*AI cho là không phải task* ở trang Task, bấm **Đây là task** nếu AI sai. Giới hạn số lần gọi/ngày và danh sách cuộc trò
chuyện không gửi lên AI chỉnh trong Cài đặt. Gói miễn phí của Google có thể dùng dữ liệu gửi lên để cải thiện sản phẩm.

**API dự phòng:** khi Gemini hết lượt/quá tải, AI tự thử các model Flash khác của Gemini, rồi lần lượt Groq →
Cerebras → OpenRouter (model `:free`, mặc định `openrouter/free`) → Mistral — chỉ những API đã dán key, chọn model và
bật "Dùng khi Gemini hết lượt" trong Cài đặt. Key lưu chung `data/secrets.json` (hoặc biến `GROQ_API_KEY`,
`CEREBRAS_API_KEY`, `OPENROUTER_API_KEY`, `MISTRAL_API_KEY`).

Trang **Tóm tắt AI** tóm tắt tin của 1–14 ngày gần nhất bằng cùng key và model.

## Tests

```bash
pytest -q
```

Tests use synthetic messages only and cover CSV/JSON/TXT parsing, malformed rows, accent/case matching, exact and regex matching, exclusions, duplicate detection, timestamp normalization, database persistence, deletion, and analytics.

## Data locations

SQLite and imported chat files must remain local. The database is `data/zalo-group-monitor.db`. Database and import directories are excluded in `.gitignore`. Never commit real private chat data.

## Unsupported

The app intentionally does not:

- Interact with Zalo personal account APIs (the extension only reads the page you already have open)
- Extract cookies, sessions, passwords, or internal databases
- Intercept or decrypt network traffic
- Send private message content to cloud services
- Assume that Zalo desktop/mobile has a supported export format
