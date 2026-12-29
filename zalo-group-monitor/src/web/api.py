"""API JSON của giao diện web: định tuyến /api/* sang các hàm đọc/ghi DB.

Mọi hàm nhận (app, match, query, body, now), trả dict và cầm app.lock khi chạm DB.
Lỗi của request được báo bằng ApiError(status, message).
"""
import json
import logging
import re
from datetime import datetime, timedelta
from itertools import islice
from zoneinfo import ZoneInfo

from config import TZ_NAME
from ..ai import task_reviewer
from ..ai.gemini_client import AIError, GeminiClient, load_key, save_key
from ..ai.providers import PROVIDERS, OpenAICompatClient, build_chain
from ..processing.normalizer import strip_accents

TZ = ZoneInfo(TZ_NAME)
STATUSES = ("open", "done", "dismissed")
CONTEXT_BEFORE = 5
MAX_ID = 2 ** 63 - 1      # lớn hơn nữa thì sqlite báo OverflowError
ID = r"(?P<id>\d{1,19})"  # dài hơn không thể là id; chuỗi quá dài còn làm int() báo lỗi
MAX_TITLE = 200
MAX_MESSAGES = 200
KEY_PROVIDERS = ("gemini", *PROVIDERS)
MIN_KEY, MAX_KEY = 10, 300
TEXT_SETTINGS = ("my_display_name", "ai_model")
LIST_SETTINGS = ("strong_aliases", "weak_aliases", "company_groups", "resource_categories", "ai_exclude_groups")
INT_SETTINGS = {"ai_daily_limit": (1, 500), "ai_lookback_days": (1, 90)}
log = logging.getLogger("zalo-ingest")


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def _task(app, task_id):
    """Gọi khi đang cầm app.lock."""
    for task in app.tracker.tasks():
        if task["id"] == task_id:
            return task
    raise ApiError(404, "task not found")


def overview(app, match, query, body, now):
    with app.lock:
        conn = app.repo.conn
        return {"me": app.tracker.get_setting("my_display_name"),
                "messages": conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0],
                "open_tasks": conn.execute("SELECT COUNT(*) FROM tasks WHERE status='open'").fetchone()[0],
                "last_ingest": app.last_ingest, "now": now.isoformat()}


def list_tasks(app, match, query, body, now):
    with app.lock:
        return {"tasks": app.tracker.tasks()}


def task_context(app, match, query, body, now):
    with app.lock:
        conn = app.repo.conn
        task = _task(app, int(match["id"]))
        # tin cũ không có mã cuộc trò chuyện thì gom theo tên nhóm
        column, value = (("thread_id", task["thread_id"]) if task["thread_id"]
                         else ("group_name", task["group_name"]))
        columns = "id, sender_name, timestamp, message_content"
        target = conn.execute(f"SELECT {columns} FROM messages WHERE id=?", (task["message_id"],)).fetchone()
        before = conn.execute(f"""SELECT {columns} FROM messages WHERE {column}=? AND (timestamp, id) < (?, ?)
                                  ORDER BY timestamp DESC, id DESC LIMIT ?""",
                              (value, target["timestamp"], target["id"], CONTEXT_BEFORE)).fetchall()
    return {"messages": [{**dict(row), "is_target": row["id"] == target["id"]}
                         for row in [*reversed(before), target]]}


def _task_changes(body):
    """Đổi thân request thành các cột cần sửa; chỉ nhận đúng một thao tác."""
    if len(body) == 1:
        (key, value), = body.items()
        if key == "status" and value in STATUSES:
            return {"status": value}
        if key == "deadline" and isinstance(value, str):
            try:
                deadline = datetime.fromisoformat(value)
                if deadline.tzinfo:
                    # cùng một múi giờ để sắp xếp theo chuỗi vẫn đúng thứ tự
                    return {"deadline": deadline.astimezone(TZ).isoformat(), "deadline_inferred": 0}
            except (ValueError, OverflowError):
                pass
        if key == "not_me" and value is True:
            return {"kind": "other", "involves_me": 0, "needs_confirm": 0}
    raise ApiError(400, "body must be exactly one of: status, deadline (ISO with offset), not_me")


def update_task(app, match, query, body, now):
    task_id = int(match["id"])
    with app.lock:
        _task(app, task_id)
        app.tracker.update_task(task_id, **_task_changes(body))
        return {"task": _task(app, task_id)}


def ai_rejected(app, match, query, body, now):
    with app.lock:
        rows = task_reviewer.rejected(app.repo.conn)
    for row in rows:
        row["reason"] = json.loads(row.pop("verdict")).get("reason") or ""
    return {"items": rows}


def ai_override(app, match, query, body, now):
    message_id = body.get("message_id")
    if set(body) != {"message_id"} or type(message_id) is not int:
        raise ApiError(400, "body must be {\"message_id\": int}")
    with app.lock:
        conn = app.repo.conn
        if not (0 < message_id <= MAX_ID and conn.execute(
                "SELECT 1 FROM ai_reviews WHERE message_id=? AND is_task=0", (message_id,)).fetchone()):
            raise ApiError(404, "rejected message not found")
        # đã có task (vd bấm hai lần) thì để nguyên, không mở lại task đã xong
        if not conn.execute("SELECT 1 FROM tasks WHERE message_id=?", (message_id,)).fetchone():
            task_reviewer.set_override(app.repo, app.tracker, message_id, app.tracker.identity())
    return {"ok": True}


def fold(text: str | None) -> str:
    """Chữ thường, bỏ dấu, đ→d — để tìm không phân biệt dấu."""
    return strip_accents(text or "")


def _resource(app, resource_id):
    """Gọi khi đang cầm app.lock."""
    if not app.repo.conn.execute("SELECT 1 FROM resources WHERE id=?", (resource_id,)).fetchone():
        raise ApiError(404, "resource not found")


def list_resources(app, match, query, body, now):
    with app.lock:
        company = app.tracker.get_setting("company_groups")
        return {"items": app.tracker.resources(groups=company or None),
                "categories": app.tracker.get_setting("resource_categories"),
                "company_groups": company, "filtered_by_company": bool(company)}


def resource_context(app, match, query, body, now):
    resource_id = int(match["id"])
    with app.lock:
        _resource(app, resource_id)
        return {"messages": app.tracker.resource_contexts(resource_id)}


def update_resource(app, match, query, body, now):
    resource_id = int(match["id"])
    if not body or set(body) - {"category", "title"}:
        raise ApiError(400, "body may only contain: category, title")
    changes = dict(body)
    if "title" in changes:
        title = changes["title"].strip() if isinstance(changes["title"], str) else ""
        if not 0 < len(title) <= MAX_TITLE:
            raise ApiError(400, f"title must be 1-{MAX_TITLE} characters")
        changes["title"] = title
    with app.lock:
        _resource(app, resource_id)
        if changes.get("category") is not None \
                and changes["category"] not in app.tracker.get_setting("resource_categories"):
            raise ApiError(400, "unknown category")
        app.tracker.update_resource(resource_id, **changes)
    return {"ok": True}


def search_messages(app, match, query, body, now):
    q, group, sender, days = (query.get(key, [""])[0] for key in ("q", "group", "sender", "days"))
    if days not in ("", "7", "30"):
        raise ApiError(400, "days must be 7 or 30")
    where, args = [], []
    if group:
        where.append("m.group_name=?")
        args.append(group)
    if sender:
        where.append("m.sender_name=?")
        args.append(sender)
    if days:
        where.append("m.timestamp>=?")
        args.append((now.astimezone(TZ) - timedelta(days=int(days))).isoformat())
    sql = f"""SELECT m.id, m.group_name, m.sender_name, m.timestamp, m.message_content, t.id AS task_id
              FROM messages m LEFT JOIN tasks t ON t.message_id=m.id
              {"WHERE " + " AND ".join(where) if where else ""} ORDER BY m.timestamp DESC, m.id DESC"""
    needle = fold(q)
    with app.lock:
        conn = app.repo.conn
        rows = conn.execute(sql, args).fetchall()
        groups, senders = ([row[0] for row in conn.execute(
            f"SELECT DISTINCT {column} FROM messages WHERE {column}<>'' ORDER BY {column}")]
            for column in ("group_name", "sender_name"))
    # bỏ dấu từng tin khá chậm nên lọc sau khi đã nhả khoá
    matches = (dict(row) for row in rows if needle in fold(row["message_content"]))
    items = list(islice(matches, MAX_MESSAGES))
    return {"items": items, "groups": groups, "senders": senders}


def _settings(app, now):
    """Gọi khi đang cầm app.lock. Key chỉ lộ 4 ký tự cuối."""
    tracker = app.tracker
    ai = task_reviewer.ai_settings(tracker)
    backups = tracker.get_setting("ai_backups") or {}
    keys = {pid: load_key(pid) for pid in KEY_PROVIDERS}
    providers = []
    for pid, info in PROVIDERS.items():
        cfg = backups.get(pid) or {}
        providers.append({"id": pid, "label": info["label"], "key_url": info["key_url"],
                          "default_model": info["default_model"],
                          "model": cfg.get("model") or info["default_model"],
                          "enabled": bool(cfg.get("enabled"))})
    return {"identity": {key: tracker.get_setting(key)
                         for key in ("my_display_name", "strong_aliases", "weak_aliases")},
            "company_groups": tracker.get_setting("company_groups"),
            "resource_categories": tracker.get_setting("resource_categories"),
            "groups": tracker.known_groups(),
            "ai": ai,
            "usage_today": task_reviewer.usage_today(tracker, now),
            "pending": task_reviewer.pending_count(app.repo.conn, tracker.identity(), ai, now),
            "ai_last": tracker.get_setting("ai_last"),
            "keys": {pid: {"has_key": bool(key), "last4": key[-4:] or None} for pid, key in keys.items()},
            "providers": providers,
            "chain": [f"{getattr(c, 'provider', 'gemini')}:{c.model}" for c in build_chain(tracker).clients]}


def get_settings(app, match, query, body, now):
    with app.lock:
        return _settings(app, now)


def _backup_value(pid, cfg):
    if not (pid in PROVIDERS and isinstance(cfg, dict) and set(cfg) == {"model", "enabled"}
            and isinstance(cfg["model"], str) and isinstance(cfg["enabled"], bool)):
        raise ApiError(400, "ai_backups must be {provider: {\"model\": str, \"enabled\": bool}}")
    return {"model": cfg["model"].strip(), "enabled": cfg["enabled"]}


def _setting_value(key, value):
    """Kiểm tra và chuẩn hoá một cài đặt gửi lên."""
    if key in TEXT_SETTINGS and isinstance(value, str):
        return value.strip()
    if key in LIST_SETTINGS and isinstance(value, list) and all(isinstance(x, str) for x in value):
        return [x.strip() for x in value if x.strip()]
    if key == "ai_enabled" and isinstance(value, bool):
        return value
    if key in INT_SETTINGS and type(value) is int and INT_SETTINGS[key][0] <= value <= INT_SETTINGS[key][1]:
        return value
    if key == "ai_backups" and isinstance(value, dict):
        return {pid: _backup_value(pid, cfg) for pid, cfg in value.items()}
    raise ApiError(400, f"invalid setting: {key}")


def update_settings(app, match, query, body, now):
    # kiểm tra hết rồi mới lưu: một giá trị sai thì không đổi gì
    changes = {key: _setting_value(key, value) for key, value in body.items()}
    with app.lock:
        if "ai_backups" in changes:
            changes["ai_backups"] = {**(app.tracker.get_setting("ai_backups") or {}), **changes["ai_backups"]}
        for key, value in changes.items():
            app.tracker.set_setting(key, value)
        return _settings(app, now)


def _provider(body, *fields):
    """Thân request phải có đúng "provider" và các trường fields."""
    if set(body) != {"provider", *fields} or body["provider"] not in KEY_PROVIDERS:
        raise ApiError(400, "body must be: " + ", ".join(("provider", *fields)))
    return body["provider"]


def store_key(app, match, query, body, now):
    provider = _provider(body, "key")
    key = body["key"].strip() if isinstance(body["key"], str) else ""
    # key đi vào header HTTP: ký tự lạ làm lỗi khi gọi API và có thể in key ra log
    if not (MIN_KEY <= len(key) <= MAX_KEY and key.isascii() and key.isprintable() and " " not in key):
        raise ApiError(400, f"key must be {MIN_KEY}-{MAX_KEY} ASCII characters without spaces")
    with app.lock:      # hai request cùng ghi file key sẽ đè mất nhau
        save_key(key, provider)
    return {"ok": True, "last4": key[-4:]}


def list_models(app, match, query, body, now):
    provider = _provider(body)
    key = load_key(provider)
    if not key:
        raise ApiError(400, "chưa có key")
    client = GeminiClient(key) if provider == "gemini" else OpenAICompatClient(provider, key)
    try:
        return {"models": client.list_models()}     # gọi mạng, không cầm khoá
    except AIError as exc:
        raise ApiError(502, str(exc)) from None


def ai_run(app, match, query, body, now):
    with app.lock:
        chain = build_chain(app.tracker)
    if not chain.clients:
        raise ApiError(400, "chưa cấu hình API AI nào (cần key và model)")
    # run_review tự cầm khoá khi chạm DB và nhả ra khi chờ mạng
    return {"stats": task_reviewer.run_review(app.repo, app.tracker, chain, now, max_calls=1, lock=app.lock)}


def reextract(app, match, query, body, now):
    with app.lock:
        return {"result": app.tracker.reextract_tasks()}


ROUTES = [(method, re.compile(pattern, re.ASCII), view) for method, pattern, view in (
    ("GET", r"/api/overview", overview),
    ("GET", r"/api/tasks", list_tasks),
    ("GET", rf"/api/tasks/{ID}/context", task_context),
    ("POST", rf"/api/tasks/{ID}", update_task),
    ("GET", r"/api/resources", list_resources),
    ("GET", rf"/api/resources/{ID}/context", resource_context),
    ("POST", rf"/api/resources/{ID}", update_resource),
    ("GET", r"/api/messages", search_messages),
    ("GET", r"/api/ai/rejected", ai_rejected),
    ("POST", r"/api/ai/override", ai_override),
    ("POST", r"/api/ai/run", ai_run),
    ("GET", r"/api/settings", get_settings),
    ("POST", r"/api/settings", update_settings),
    ("POST", r"/api/keys", store_key),
    ("POST", r"/api/models", list_models),
    ("POST", r"/api/reextract", reextract),
)]


def handle(app, method: str, path: str, query: dict[str, list[str]], body: dict | None,
           now: datetime) -> tuple[int, dict]:
    for route_method, pattern, view in ROUTES:
        match = pattern.fullmatch(path) if route_method == method else None
        if match:
            try:
                if "id" in pattern.groupindex and int(match["id"]) > MAX_ID:
                    raise ApiError(404, "not found")
                return 200, view(app, match, query, body or {}, now)
            except ApiError as exc:
                return exc.status, {"error": str(exc)}
            except Exception:       # không để một lỗi lạ làm rớt kết nối
                log.exception("lỗi khi xử lý %s %s", method, path)
                return 500, {"error": "lỗi máy chủ"}
    return 404, {"error": "not found"}
