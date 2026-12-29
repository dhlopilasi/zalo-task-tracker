"""Server cục bộ nhận tin từ tiện ích Zalo và gửi thông báo nhắc việc.

Chạy:  .venv/bin/python ingest_server.py
Chỉ lắng nghe 127.0.0.1; chỉ nhận request từ đúng tiện ích (Origin) hoặc từ chương trình trên máy (không có Origin).
Cũng phục vụ giao diện web (file trong web/ và /api/*) tại http://127.0.0.1:<port>; mọi request phải đúng Host.
"""
import json
import logging
import os
import shutil
import subprocess
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from config import DATA_DIR, DATABASE_PATH, TZ_NAME
from src.database.repository import Repository
from src.database.tracker import Tracker
from src.ai.providers import build_chain
from src.ai.task_reviewer import ai_settings, run_review
from src.services.ingest import ingest_messages
from src.web import api, security

EXTENSION_ID = "gkhkneeaccgaaadfkjhgfamibbifbdee"
ALLOWED_ORIGIN = f"chrome-extension://{EXTENSION_ID}"
INGEST_PORT = int(os.getenv("ZGM_INGEST_PORT", "8765"))
MAX_BODY = 20 * 1024 * 1024
WEB_DIR = Path(__file__).parent / "web"
PAGE_HEADERS = {"Content-Security-Policy": "default-src 'self'; img-src 'self' data:; style-src 'self'",
                "X-Frame-Options": "DENY"}
TZ = ZoneInfo(TZ_NAME)
SELECTORS_FILE = DATA_DIR / "selectors.json"
DIAG_DIR = DATA_DIR / "diagnostics"
STAGE_LABEL = {"new": "Task mới", "24h": "Còn 1 ngày", "2h": "Còn 2 giờ", "due": "Đến hạn"}

log = logging.getLogger("zalo-ingest")
AI_INTERVAL = 10 * 60      # AI xem lại tin mỗi 10 phút, mỗi lượt tối đa AI_CALLS_PER_ROUND lần gọi
AI_CALLS_PER_ROUND = 3


class App:
    def __init__(self, db_path):
        self.repo = Repository(db_path)
        self.tracker = Tracker(self.repo.conn)
        self.lock = threading.Lock()
        self.last_ingest = None
        # mã riêng của cơ sở dữ liệu: tiện ích dùng để biết khi nào DB bị xóa/thay → gửi lại toàn bộ
        self.db_id = self.tracker.get_setting("install_id")
        if not self.db_id:
            import uuid
            self.db_id = uuid.uuid4().hex
            self.tracker.set_setting("install_id", self.db_id)


def origin_allowed(origin):
    return origin is None or origin == ALLOWED_ORIGIN


def make_handler(app):
    static = security.static_files(WEB_DIR)

    class Handler(BaseHTTPRequestHandler):
        timeout = 10   # client không gửi đủ thân đã khai báo thì không giữ luồng mãi

        def log_message(self, fmt, *args):
            log.debug(fmt, *args)

        def _send(self, status, payload):
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            if self.path.startswith("/api/"):
                self.send_header("Cache-Control", "no-store")
            if self.headers.get("Origin") == ALLOWED_ORIGIN:
                self.send_header("Access-Control-Allow-Origin", ALLOWED_ORIGIN)
            self.end_headers()
            self.wfile.write(body)

        def _send_file(self, path):
            body = path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", security.STATIC_TYPES[path.suffix])
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-cache")   # trình duyệt phải hỏi lại, không chạy JS/CSS cũ
            for name, value in PAGE_HEADERS.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def _reject(self, status, error):
            # đọc bỏ thân request trước khi đóng, nếu không client có thể bị reset thay vì nhận mã lỗi
            length = self.headers.get("Content-Length") or ""
            if length.isdecimal() and int(length) <= MAX_BODY:
                self.rfile.read(int(length))
            self._send(status, {"error": error})

        def _host_ok(self):
            if self.headers.get("Host") not in security.allowed_hosts(self.server.server_port):
                self._reject(403, "host not allowed")
                return False
            return True

        def _api(self, url):
            status = security.check_api(self.command, self.headers.get("Host"), self.headers.get("Origin"),
                                        self.headers.get("Content-Type"), self.server.server_port)
            if status:
                self._reject(status, "request not allowed")
                return
            body = None
            if self.command == "POST":
                try:
                    body = self._json_body()
                except Exception as exc:
                    self._send(400, {"error": str(exc)})
                    return
                if not isinstance(body, dict):
                    self._send(400, {"error": "body must be a JSON object"})
                    return
            self._send(*api.handle(app, self.command, url.path, parse_qs(url.query), body, datetime.now(TZ)))

        def _guard(self):
            if not origin_allowed(self.headers.get("Origin")):
                self._send(403, {"error": "origin not allowed"})
                return False
            return True

        def _json_body(self):
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 <= length <= MAX_BODY:
                raise ValueError("bad body length")
            return json.loads(self.rfile.read(length) or b"{}")

        def do_OPTIONS(self):
            if not self._host_ok() or not self._guard():
                return
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", ALLOWED_ORIGIN)
            self.send_header("Access-Control-Allow-Methods", "GET, POST")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.end_headers()

        def do_GET(self):
            if not self._host_ok():
                return
            url = urlsplit(self.path)
            if url.path in static:
                self._send_file(static[url.path])
                return
            if url.path.startswith("/api/"):
                self._api(url)
                return
            if not self._guard():
                return
            if self.path == "/health":
                with app.lock:
                    msgs = app.repo.conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
                    tasks = app.repo.conn.execute("SELECT COUNT(*) FROM tasks WHERE status='open'").fetchone()[0]
                self._send(200, {"ok": True, "messages": msgs, "open_tasks": tasks, "last_ingest": app.last_ingest,
                                 "db_id": app.db_id})
            elif self.path == "/selectors":
                data = json.loads(SELECTORS_FILE.read_text("utf-8")) if SELECTORS_FILE.exists() else {}
                self._send(200, data)
            else:
                self._send(404, {"error": "not found"})

        def do_POST(self):
            if not self._host_ok():
                return
            url = urlsplit(self.path)
            if url.path.startswith("/api/"):
                self._api(url)
                return
            if not self._guard():
                return
            try:
                payload = self._json_body()
            except Exception as exc:
                self._send(400, {"error": str(exc)})
                return
            if self.path == "/ingest":
                messages = payload.get("messages") or []
                if not isinstance(messages, list):
                    self._send(400, {"error": "messages must be a list"})
                    return
                with app.lock:
                    stats = ingest_messages(app.repo, app.tracker, messages)
                app.last_ingest = datetime.now(TZ).isoformat()
                if any(stats.get(k) for k in ("new", "upgraded", "corrected", "merged")):
                    log.info("ingest %s", stats)
                self._send(200, stats)
            elif self.path == "/known":
                ids = [str(i) for i in (payload.get("ids") or [])][:500]
                with app.lock:
                    rows = app.repo.conn.execute(
                        f"SELECT zalo_msg_id FROM messages WHERE zalo_msg_id IN ({','.join('?' * len(ids))})",
                        ids).fetchall() if ids else []
                self._send(200, {"known": [r[0] for r in rows]})
            elif self.path == "/diagnostic":
                DIAG_DIR.mkdir(parents=True, exist_ok=True)
                path = DIAG_DIR / f"{datetime.now(TZ).strftime('%Y%m%d-%H%M%S')}.json"
                path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), "utf-8")
                log.info("diagnostic saved to %s", path)
                self._send(200, {"saved": str(path)})
            elif self.path == "/log":
                log.info("extension: %s", str(payload.get("message"))[:500])
                self._send(200, {"ok": True})
            else:
                self._send(404, {"error": "not found"})

    return Handler


def _remaining(deadline, now):
    secs = (deadline - now).total_seconds()
    if secs >= 86400:
        return f"Còn {int(secs // 86400)} ngày"
    hours, minutes = int(secs // 3600), int(secs % 3600 // 60)
    return f"Còn {hours} giờ {minutes} phút" if hours else f"Còn {minutes} phút"


def format_reminder(task, now=None):
    now = now or datetime.now(TZ)
    when = ""
    if task["deadline"]:
        d = datetime.fromisoformat(task["deadline"]).astimezone(TZ)
        when = f"hạn {d.strftime('%H:%M %d/%m')}" + (" (giờ ước đoán)" if task["deadline_inferred"] else "")
    who = f"từ {task['assigner']}" if task["kind"] == "mine" else f"giao cho {', '.join(task['assignees'])}"
    label = STAGE_LABEL[task["stage"]]
    if task["stage"] in ("24h", "2h") and task["deadline"]:
        label = _remaining(datetime.fromisoformat(task["deadline"]), now)
    title = f"{label}: {task['title'][:80]}"
    body = " · ".join(x for x in (when, task["group_name"], who) if x)
    return title, body


MAX_SEPARATE_NEW = 3


def plan_notifications(due, now):
    """Mỗi mốc hạn một thông báo; 'task mới' quá 3 cái (vd sau khi nạp lịch sử) gộp thành 1 thông báo tóm tắt."""
    new = [t for t in due if t["stage"] == "new"]
    rest = [t for t in due if t["stage"] != "new"]
    out = []
    for task in rest + (new if len(new) <= MAX_SEPARATE_NEW else []):
        title, body = format_reminder(task, now)
        out.append((title, body, task["stage"] in ("due", "2h") or bool(task["urgent"])))
    if len(new) > MAX_SEPARATE_NEW:
        names = " · ".join(t["title"][:40] for t in new[:3])
        out.append((f"{len(new)} task mới cho bạn", f"{names} … — xem trang Task", False))
    return out


def notify(title, body, urgent=False):
    if not shutil.which("notify-send"):
        log.warning("notify-send not found: %s — %s", title, body)
        return
    subprocess.run(["notify-send", "-a", "Zalo Tasks", "-u", "critical" if urgent else "normal", title, body],
                   check=False, timeout=10)


def reminder_loop(app, stop_event, interval=60):
    while not stop_event.is_set():
        try:
            now = datetime.now(TZ)
            with app.lock:
                due = app.tracker.due_reminders(now)
            for title, body, urgent in plan_notifications(due, now):
                notify(title, body, urgent=urgent)
            with app.lock:
                for task in due:
                    app.tracker.mark_reminded(task["id"], task["stage"], now)
        except Exception:
            log.exception("reminder loop error")
        stop_event.wait(interval)


def ai_round(app, now, chain_factory=build_chain):
    """Một lượt AI xem lại tin; bỏ qua nếu chưa bật hoặc chưa có API nào dùng được."""
    with app.lock:
        settings = ai_settings(app.tracker)
        chain = chain_factory(app.tracker)
    if not (settings["ai_enabled"] and chain.clients):
        return None
    return run_review(app.repo, app.tracker, chain, now, max_calls=AI_CALLS_PER_ROUND, lock=app.lock)


def ai_loop(app, stop_event, interval=AI_INTERVAL):
    stop_event.wait(60)   # để server nhận tin trước
    while not stop_event.is_set():
        try:
            ai_round(app, datetime.now(TZ))
        except Exception:
            log.exception("ai loop error")
        stop_event.wait(interval)


def serve(db_path=DATABASE_PATH, port=INGEST_PORT, reminders=True, ai=True):
    app = App(Path(db_path))
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(app))
    stop = threading.Event()
    if reminders:
        threading.Thread(target=reminder_loop, args=(app, stop), daemon=True).start()
    if ai:
        threading.Thread(target=ai_loop, args=(app, stop), daemon=True).start()
    return app, server, stop


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    app, server, stop = serve()
    log.info("Zalo ingest server on http://127.0.0.1:%s (db %s)", server.server_port, DATABASE_PATH)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        server.server_close()


if __name__ == "__main__":
    main()
