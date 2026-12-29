import json

import ingest_server
from conftest import req
from src.web import security


def test_index_served_with_csp(server):
    _, base = server
    status, headers, body = req(base + "/")
    assert status == 200 and b"Zalo Task Tracker" in body
    assert headers["Content-Type"].startswith("text/html")
    assert "default-src 'self'" in headers["Content-Security-Policy"]
    assert headers["X-Frame-Options"] == "DENY"
    assert headers["X-Content-Type-Options"] == "nosniff"


def test_cache_control_headers(server):
    _, base = server
    for path in ("/", "/js/main.js"):
        status, headers, _ = req(base + path)
        assert status == 200 and headers["Cache-Control"] == "no-cache", path
    assert req(base + "/api/tasks")[1]["Cache-Control"] == "no-store"


def test_unknown_static_path_404(server):
    _, base = server
    for path in ("/../config.py", "/web/index.html", "/x.py"):
        assert req(base + path)[0] == 404, path


def test_foreign_host_rejected(server):
    _, base = server
    for path, method in (("/", "GET"), ("/health", "GET"), ("/ingest", "POST"), ("/ingest", "OPTIONS")):
        body = b"{}" if method == "POST" else None
        status = req(base + path, method, {"Host": "evil.example:8765"}, body)[0]
        assert status == 403, (method, path)


def test_api_post_requires_page_origin(server):
    _, base = server
    url = base + "/api/tasks/1"
    json_type = {"Content-Type": "application/json"}
    assert req(url, "POST", {**json_type, "Origin": "https://evil.example"}, b"{}")[0] == 403
    assert req(url, "POST", json_type, b"{}")[0] == 403
    assert req(url, "POST", {**json_type, "Origin": ingest_server.ALLOWED_ORIGIN}, b"{}")[0] == 403
    assert req(url, "POST", {"Content-Type": "text/plain", "Origin": base}, b"{}")[0] == 415
    assert req(url, "POST", {**json_type, "Origin": base}, b"{}")[0] == 404


def test_api_get_checks_origin(server):
    _, base = server
    assert req(base + "/api/tasks")[0] == 200
    assert req(base + "/api/tasks", headers={"Origin": base})[0] == 200
    assert req(base + "/api/tasks", headers={"Origin": "https://evil.example"})[0] == 403


def test_localhost_origin_allowed():
    assert security.check_api("POST", "localhost:9", "http://localhost:9", "application/json", 9) is None


def test_extension_still_ingests(server):
    _, base = server
    payload = {"messages": [{
        "thread_id": "g", "thread_name": "Nhóm", "sender_name": "Lan", "content": "@Minh gửi báo cáo nhé",
        "mentions": ["Minh"], "date_text": "Hôm nay", "time_text": "09:00", "zalo_msg_id": "1"}]}
    status, _, body = req(base + "/ingest", "POST",
                          {"Content-Type": "application/json", "Origin": ingest_server.ALLOWED_ORIGIN},
                          json.dumps(payload).encode())
    body = json.loads(body)
    assert status == 200 and body["new"] == 1 and body["tasks"] == 1


def test_static_files_lists_only_known_types(tmp_path):
    (tmp_path / "js").mkdir()
    for name in ("index.html", "js/x.js", "notes.txt", "secret.py", "js/x.js.map"):
        (tmp_path / name).write_text("x")
    files = security.static_files(tmp_path)
    assert set(files) == {"/", "/index.html", "/js/x.js"}
    assert files["/js/x.js"] == tmp_path / "js" / "x.js"
    assert files["/"] == tmp_path / "index.html"


def test_handler_has_socket_timeout(server):
    app, _ = server
    assert ingest_server.make_handler(app).timeout == 10
