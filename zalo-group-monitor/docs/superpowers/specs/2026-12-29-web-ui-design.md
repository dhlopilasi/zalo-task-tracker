# Giao diện web riêng cho Zalo Task Tracker

Ngày: 2026-12-29 · Trạng thái: đã duyệt hướng, chờ duyệt bản viết

## Vì sao làm

Giao diện Streamlit hiện tại chậm (mỗi thao tác chạy lại cả trang), nhìn chung chung, và có 10 mục, trong đó
6 mục là phần thừa của dự án gốc (Dashboard, Message Explorer, Keyword Manager, Analytics, Import Center,
Privacy), phần lớn tiếng Anh. Người dùng (Tấn Phát) muốn một trang web riêng, đẹp và nhanh, mở ra là thấy
ngay việc của mình. Dữ liệu vẫn chỉ ở trên máy.

## Mục tiêu

- Mở `http://127.0.0.1:8765/` là vào thẳng **Việc của tôi**, không có trang bìa.
- Thao tác (Xong, Hoãn, Không phải task, sửa hạn) phản hồi ngay, không tải lại cả trang.
- Đủ 4 màn hình: Việc, Tài nguyên, Tin nhắn, Cài đặt. Toàn bộ tiếng Việt.
- Sáng/tối (theo hệ thống, có nút đổi), dùng tốt khi thu nhỏ cửa sổ (tới 390 px).
- Máy chỉ có CPU + card tích hợp: trang phải nhẹ, không animation chạy nền, không thư viện nặng.

## Không làm

- Không bỏ Streamlit ngay: chạy song song tới khi người dùng thấy bản mới đủ dùng; xoá là một việc sau.
- Không làm lại Keyword Manager, Import Center, Analytics, Dashboard cũ.
- Không thêm tính năng mới về nhận diện task/AI; chỉ đưa tính năng đang có lên giao diện mới.

## Coi là thất bại nếu

- Mở được giao diện từ một website khác (CSRF) hoặc đọc được dữ liệu qua DNS rebinding.
- Có bước build/npm, hoặc tải script/font từ CDN (trang phải chạy khi offline, không lộ dữ liệu ra ngoài).
- Một thao tác làm hỏng dữ liệu mà Streamlit đang dùng chung (cùng một SQLite).

## Cách làm đã chọn

Đã cân nhắc:
1. **Làm đẹp trên Streamlit**: ít rủi ro nhưng vẫn chậm và bị giới hạn bố cục. Người dùng không chọn.
2. **Web riêng bằng HTML/CSS/JS thuần, phục vụ bởi ingest server** (đã chọn): không thêm phụ thuộc, không
   build, cùng tiến trình với server nên dùng chung khoá DB (`app.lock`).
3. Web bằng framework (Next.js/Vue): đẹp nhưng cần Node, build, tiến trình thứ ba; quá nặng cho máy và cho
   một app một người dùng.

## Thiết kế

### Server (ingest_server.py)

- Phục vụ file tĩnh từ thư mục `web/` (index.html, app.css, app.js, icon SVG) ở `/`, `/app.css`, `/app.js`.
  Chỉ phục vụ danh sách file cố định, không ghép đường dẫn từ URL.
- Thêm API JSON dưới `/api/`:
  - `GET /api/overview`: me, trạng thái nhận tin (số tin, lần nhận cuối, extension còn gửi không), số việc.
  - `GET /api/tasks`: toàn bộ task (như `Tracker.tasks()`), kèm `message_content`, `sender_name`.
  - `GET /api/tasks/<id>/context`: tin gốc + tối đa 5 tin trước đó cùng cuộc trò chuyện.
  - `POST /api/tasks/<id>`: sửa `status` (open/done/dismissed), `deadline`, hoặc "không phải tôi"
    (kind=other, involves_me=0, needs_confirm=0). Chỉ nhận các trường trong danh sách cho phép.
  - `GET /api/ai/rejected`, `POST /api/ai/override` (message_id): như expander hiện tại.
  - `GET /api/resources`, `GET /api/resources/<id>/context`, `POST /api/resources/<id>` (category, title).
  - `GET /api/messages?q=&group=&sender=&days=`: tìm tin, không phân biệt dấu (chuẩn hoá unicode bỏ dấu
    trong Python), tối đa 200 kết quả mới nhất.
  - `GET /api/settings`, `POST /api/settings`: identity, company_groups, resource_categories, cài đặt AI,
    ai_backups; `POST /api/keys` (provider, key) lưu key, không bao giờ trả key về (chỉ trả "đã có key");
    `POST /api/models` (provider) tải danh sách model; `POST /api/ai/run` chạy AI một lần;
    `POST /api/reextract` nhận diện lại task.
- Bảo mật:
  - Thêm origin hợp lệ `http://127.0.0.1:8765` (và `http://localhost:8765`) cho `/api/*`.
  - Kiểm tra header `Host` phải là `127.0.0.1:8765` hoặc `localhost:8765` cho mọi request (chặn DNS
    rebinding).
  - Mọi `POST /api/*` bắt buộc có Origin là trang này (không chấp nhận "không có Origin" cho API sửa dữ liệu),
    và `Content-Type: application/json` (form HTML của site khác không gửi được JSON không qua preflight).
  - Header `Content-Security-Policy: default-src 'self'` cho trang, `X-Frame-Options: DENY`.
  - Endpoint cũ của extension giữ nguyên hành vi.
- Mỗi request API cầm `app.lock` khi chạm DB, như `/ingest`.

### Trang web (web/)

- Một trang, điều hướng bằng hash (`#viec`, `#tai-nguyen`, `#tin-nhan`, `#cai-dat`), thanh trên cùng một dòng:
  tên app lớn hơn các mục, trạng thái nhận tin (chấm xanh/xám + "nhận lúc 14:32"), nút sáng/tối.
- **Việc** (mặc định):
  - Cột chính "Việc của tôi": nhóm Quá hạn · Hôm nay · Tuần này · Sau đó · Chưa có hạn. Mỗi việc một dòng:
    tên việc, ai giao, nhóm Zalo, hạn tương đối ("còn 3 giờ", "quá 2 ngày"); đánh dấu @All, cần xác nhận,
    giờ ước đoán, gấp, AI xác nhận bằng chữ/màu nhẹ, không dùng chip trang trí.
  - Bấm dòng: mở rộng tại chỗ, hiện tin gốc + ngữ cảnh, nút **Xong**, **Hoãn** (menu: 1 giờ, tối nay 17:00,
    mai 9:00, tuần sau, chọn ngày giờ — tức là dời hạn), **Không phải task**, và **Không phải tôi** khi
    needs_confirm. Việc mình giao cho người khác hiện "đang chờ <tên>".
  - Cột phụ "Mọi người": bảng người · đang mở · quá hạn · xong tuần này; bấm tên để lọc danh sách task
    của người đó (hiện dưới bảng).
  - Cuối trang: "Đã xong / bỏ qua" (thu gọn, có Mở lại) và "AI cho là không phải task" (có Đây là task).
  - Tự làm mới mỗi 30 giây khi tab đang hiện (dừng khi tab ẩn).
- **Tài nguyên**: ô tìm (không dấu), lọc loại và danh mục, danh sách xếp theo số lần nhắc; mỗi dòng: tên
  (link mở tab mới, `rel=noopener`), loại, domain, người gửi đầu, nhóm, ngày; đổi danh mục bằng `<select>`;
  mở rộng để xem ngữ cảnh và đổi tên.
- **Tin nhắn**: ô tìm + lọc nhóm, người gửi, khoảng thời gian (7/30/tất cả); kết quả theo thời gian giảm dần,
  tô đậm chữ khớp; tin đã thành task có đường dẫn sang việc đó.
- **Cài đặt**: tôi là ai, nhóm công ty, danh mục tài nguyên, nhận diện lại task; AI (bật, model, giới hạn/ngày,
  số ngày xét lại, nhóm loại trừ, dùng hôm nay), key Gemini, API dự phòng (key, tải model, chọn model, bật),
  thứ tự sẽ thử, chạy AI ngay; trạng thái extension.
- Phong cách (theo gemini-frontend-design): công cụ làm việc nên vào thẳng nội dung; 1 họ chữ hệ thống
  (không tải font ngoài), tối đa 3 cỡ chữ cho thân trang, `tabular-nums` cho giờ/số; nền + một bề mặt phụ +
  chữ chính + chữ mờ đạt AA + một màu nhấn; đỏ chỉ cho quá hạn. Chuyển động 140–240 ms, tôn trọng
  `prefers-reduced-motion`. Mọi nội dung từ tin nhắn chèn bằng `textContent`, không bao giờ `innerHTML`.

### Chạy

- `run.sh` giữ nguyên; in thêm dòng "Giao diện mới: http://127.0.0.1:8765/". Streamlit vẫn ở 8501.

## Kiểm thử

- Python: test cho từng API (đọc, sửa, trường không cho phép bị từ chối), test bảo mật (Host lạ → 403,
  Origin lạ → 403, POST không Origin → 403, path lạ → 404), test tìm không dấu.
- Trang: kiểm tra trên trình duyệt thật (Brave qua Claude in Chrome) ở 1440×900 và 390×844, sáng và tối;
  xem console không lỗi.
- Bộ test cũ (157) phải vẫn đạt.

## Quyết định do mình tự chọn (người dùng có thể sửa)

- "Hoãn" = dời hạn, không thêm trạng thái mới (lời nhắc tự chạy lại theo hạn mới).
- Tự làm mới 30 giây thay vì đẩy dữ liệu realtime (đơn giản, đủ cho một người dùng).
- Danh sách "Mọi người" tính trên task kind=other như hiện nay.
- Giữ Streamlit song song; xoá sau khi người dùng xác nhận.
