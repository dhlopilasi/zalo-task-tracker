# Zalo Task Tracker — thiết kế (2026-12-28)

## Mục đích
Tự đọc tin nhắn Zalo của Tấn Phát (dùng chat.zalo.me trên Brave, profile "Work"), nhận ra task + deadline,
nhắc Tấn Phát trước hạn; đồng thời gom mọi link/tài nguyên công ty vào một kho vì công ty chưa có quy trình lưu trữ.

## Mục tiêu
- Đọc tin tự động, kể cả lịch sử cũ (nạp một lần).
- Task: tin có tên riêng hoặc @All; xác định người giao / người nhận / người được nhờ.
- Theo dõi task của mọi người; task của Tấn Phát (kể cả @All và task Phát giao cho người khác) lên đầu; người khác chỉ thống kê.
- Nhắc bằng thông báo desktop chỉ cho task của Tấn Phát: 24h trước, 2h trước, lúc tới hạn.
- Kho tài nguyên: mọi link + file từ "nhóm công ty", gộp trùng, đếm số lần nhắc, phân loại tự động + danh mục tự tạo, tìm kiếm.
- Drive: lấy tên thật của link Drive riêng tư qua Google Drive API quyền chỉ-đọc-metadata (giai đoạn 2).

## Không làm / chống mục tiêu
- Không bao giờ gửi tin Zalo. Không mở phiên Zalo Web thứ hai (sẽ đá tab của người dùng).
- Không gửi dữ liệu lên cloud; mọi thứ ở máy (SQLite + Ollama local tùy chọn).
- Không tự gán task cho "Phát" khi tên đứng một mình có thể trùng → đánh dấu "cần xác nhận".

## Cách tiếp cận (đã chọn: B-tiện ích)
- A. zca-js (phiên Zalo Web riêng, dữ liệu có cấu trúc) — loại: chiếm phiên web, người dùng hay dùng chat.zalo.me; chạy 1h/ngày thì nhắc trễ.
- B. Playwright mở trình duyệt riêng — loại: cũng là phiên thứ hai, xung đột như A.
- **B-tiện ích (chọn):** tiện ích Chrome/Brave chạy *trong* tab chat.zalo.me của người dùng, đọc DOM, gửi về server localhost.
  Đánh đổi: chỉ đọc khi tab mở; tag @ là chữ; phải sửa khi Zalo đổi giao diện.
- C. Nhập file thủ công — loại: không tự động.

## Kiến trúc
- `zalo-extension/` (MV3): content script trên chat.zalo.me → background worker → POST `http://127.0.0.1:8765/ingest`.
  Popup: trạng thái, "Nạp lịch sử cuộc trò chuyện đang mở", "Nạp lịch sử tất cả", bật/tắt "đọc nhóm chưa đọc khi rảnh", "Chẩn đoán".
  ID tiện ích cố định (khóa trong manifest); server chỉ nhận request có Origin của đúng tiện ích đó.
- `ingest_server.py` (stdlib): nhận tin → chuẩn hóa thời gian → lưu → trích task + tài nguyên; luồng nhắc mỗi phút gọi `notify-send`.
- Python: `processing/deadline_parser.py`, `processing/task_extractor.py`, `processing/resource_extractor.py`; bảng mới `tasks`, `task_reminders`, `resources`, `resource_sightings`, `settings`.
- Streamlit: trang Tasks, Kho tài nguyên, Cài đặt (tên/biệt danh của tôi, nhóm công ty).
- Ollama: tùy chọn, xác nhận lại task do luật bắt được (giai đoạn sau).

## Để người xây quyết
- Bộ selector DOM của Zalo Web: viết theo heuristic, hiệu chỉnh bằng dữ liệu nút "Chẩn đoán".
- Từ khóa hành động tiếng Việt cho nhận diện task.
