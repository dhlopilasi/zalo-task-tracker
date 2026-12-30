# Zalo Task Tracker

Chương trình chạy trên máy mình: đọc tin nhắn Zalo Web (chat.zalo.me), tìm việc và hạn chót, nhắc việc, và gom link/tài nguyên vào một chỗ. Dữ liệu chỉ nằm trên máy (SQLite, 127.0.0.1).

- [`zalo-extension/`](zalo-extension/): tiện ích trình duyệt (Chromium/Brave), chỉ đọc tin nhắn trong tab Zalo Web rồi gửi về máy chủ cục bộ. Không gõ hay gửi tin.
- [`docs/`](docs/): các mẫu giao diện, xem trực tiếp ở https://dhlopilasi.github.io/zalo-task-tracker/
- [`zalo-group-monitor/`](zalo-group-monitor/): máy chủ cục bộ (Python), trích việc/hạn/tài nguyên, AI rà soát tuỳ chọn, giao diện web ở http://127.0.0.1:8765/. Xem [README](zalo-group-monitor/README.md) để cài và chạy.
