import json
from datetime import datetime

import pytest

import ingest_server
from conftest import req
from src.ai import gemini_client
from src.ai.gemini_client import AIError, GeminiClient
from src.ai.providers import PROVIDERS, OpenAICompatClient
from src.services.ingest import ingest_messages
from src.web import api

NOW = datetime.fromisoformat("2027-01-04T09:00:00+07:00")
TASK_TEXT = "@Tôi Test gửi báo cáo trước 17h nhé"


def raw(content, n, **kw):
    return {"thread_id": "g1", "thread_name": "Nhóm Thử", "sender_name": "Người A", "content": content,
            "mentions": [], "date_text": "04/01/2027", "time_text": f"08:{n:02d}", "zalo_msg_id": str(n), **kw}


def seed(app, messages):
    app.tracker.set_setting("my_display_name", "Tôi Test")
    app.tracker.set_setting("strong_aliases", ["Tôi Test"])
    app.tracker.set_setting("weak_aliases", [])
    ingest_messages(app.repo, app.tracker, messages, now=NOW)


def three_messages():
    return [raw("Chào cả nhà", 1), raw("Hôm qua họp xong rồi", 2), raw(TASK_TEXT, 3, mentions=["Tôi Test"])]


@pytest.fixture
def app(tmp_path):
    app = ingest_server.App(tmp_path / "a.db")
    seed(app, three_messages())
    return app


def call(app, method, path, body=None):
    return api.handle(app, method, path, {}, body, NOW)


def only_task(app):
    status, body = call(app, "GET", "/api/tasks")
    assert status == 200 and len(body["tasks"]) == 1
    return body["tasks"][0]


def test_overview(app):
    assert call(app, "GET", "/api/overview") == (200, {
        "me": "Tôi Test", "messages": 3, "open_tasks": 1, "last_ingest": None, "now": NOW.isoformat()})


def test_tasks_list_and_context(app):
    task = only_task(app)
    assert task["kind"] == "mine" and task["assignees"] == ["Tôi Test"]
    assert task["sender_name"] == "Người A" and task["thread_id"] == "g1"
    assert task["message_content"] == TASK_TEXT and task["message_time"].startswith("2027-01-04T08:03")
    status, body = call(app, "GET", f"/api/tasks/{task['id']}/context")
    assert status == 200
    assert [m["is_target"] for m in body["messages"]] == [False, False, True]
    assert body["messages"][-1]["message_content"] == TASK_TEXT
    assert set(body["messages"][0]) == {"id", "sender_name", "timestamp", "message_content", "is_target"}


@pytest.mark.parametrize("thread_id", ["g1", None])
def test_context_is_limited_to_same_conversation(tmp_path, thread_id):
    app = ingest_server.App(tmp_path / "c.db")
    seed(app, [raw(f"Tin số {n}", n) for n in range(1, 8)]
         + [raw(TASK_TEXT, 8, mentions=["Tôi Test"]), raw("Tin sau đó", 9),
            raw("Tin nhóm khác", 7, thread_id="g2", thread_name="Nhóm Khác", zalo_msg_id="x")])
    if thread_id is None:   # tin cũ không có mã cuộc trò chuyện → gom theo tên nhóm
        app.repo.conn.execute("UPDATE messages SET thread_id=NULL")
    messages = call(app, "GET", f"/api/tasks/{only_task(app)['id']}/context")[1]["messages"]
    assert [m["message_content"] for m in messages] == [f"Tin số {n}" for n in range(3, 8)] + [TASK_TEXT]


def test_update_task_status(app):
    url = f"/api/tasks/{only_task(app)['id']}"
    status, body = call(app, "POST", url, {"status": "done"})
    assert status == 200 and body["task"]["status"] == "done"
    assert only_task(app)["status"] == "done"
    assert call(app, "GET", "/api/overview")[1]["open_tasks"] == 0
    for bad in ("xyz", None, ["done"]):
        assert call(app, "POST", url, {"status": bad})[0] == 400, bad


def test_update_task_deadline_clears_inferred(app):
    task = only_task(app)
    app.repo.conn.execute("UPDATE tasks SET deadline=NULL, deadline_inferred=1")
    url = f"/api/tasks/{task['id']}"
    status, body = call(app, "POST", url, {"deadline": "2027-01-05T09:00:00+07:00"})
    assert status == 200 and body["task"]["deadline"] == "2027-01-05T09:00:00+07:00"
    assert body["task"]["deadline_inferred"] == 0
    # múi giờ khác được quy về giờ Việt Nam
    assert call(app, "POST", url, {"deadline": "2027-01-05T03:00:00Z"})[1]["task"]["deadline"] \
        == "2027-01-05T10:00:00+07:00"
    for bad in ("ngày mai", "2027-01-05T09:00:00", "9999-12-31T23:00:00-12:00", 5, None):
        assert call(app, "POST", url, {"deadline": bad})[0] == 400, bad


def test_not_me(app):
    url = f"/api/tasks/{only_task(app)['id']}"
    app.repo.conn.execute("UPDATE tasks SET needs_confirm=1")
    status, body = call(app, "POST", url, {"not_me": True})
    task = body["task"]
    assert status == 200 and (task["kind"], task["involves_me"], task["needs_confirm"]) == ("other", 0, 0)
    assert call(app, "POST", url, {"not_me": False})[0] == 400


def test_unknown_fields_rejected(app):
    url = f"/api/tasks/{only_task(app)['id']}"
    for body in ({"title": "x"}, {"status": "done", "kind": "other"}, {}, None):
        assert call(app, "POST", url, body)[0] == 400, body
    assert only_task(app)["status"] == "open"


def test_unknown_route_and_ids(app):
    assert call(app, "GET", "/api/nope")[0] == 404
    assert call(app, "POST", "/api/tasks", {})[0] == 404
    huge = "9" * 30
    assert call(app, "GET", f"/api/tasks/{huge}/context")[0] == 404
    assert call(app, "POST", f"/api/tasks/{huge}", {"status": "done"})[0] == 404
    assert call(app, "POST", "/api/ai/override", {"message_id": int(huge)})[0] == 404
    assert call(app, "POST", "/api/ai/override", {"message_id": 999999})[0] == 404
    for bad in ({}, {"message_id": "1"}, {"message_id": True}, {"message_id": 1, "x": 1}):
        assert call(app, "POST", "/api/ai/override", bad)[0] == 400, bad


def test_api_bad_json_and_missing_ids(server):
    _, base = server
    headers = {"Content-Type": "application/json", "Origin": base}
    for body in (b"{", b"[]", b"5"):
        assert req(base + "/api/tasks/1", "POST", headers, body)[0] == 400, body
    assert req(base + "/api/tasks/999999", "POST", headers, b'{"status":"done"}')[0] == 404
    assert req(base + "/api/tasks/abc/context")[0] == 404
    status, _, body = req(base + "/api/overview?x=1")
    assert status == 200 and json.loads(body)["messages"] == 0


def test_override_restores_task(app):
    task = only_task(app)
    message_id = task["message_id"]
    app.repo.conn.execute("INSERT INTO ai_reviews(message_id, reviewed_at, model, is_task, verdict) VALUES(?,?,?,0,?)",
                          (message_id, NOW.isoformat(), "m", json.dumps({"_rule": 1, "reason": "r"})))
    app.repo.conn.execute("DELETE FROM tasks")
    app.repo.conn.commit()
    status, body = call(app, "GET", "/api/ai/rejected")
    assert status == 200 and len(body["items"]) == 1
    item = body["items"][0]
    assert set(item) == {"message_id", "group_name", "sender_name", "timestamp", "message_content", "reason"}
    assert item["message_id"] == message_id and item["reason"] == "r"

    assert call(app, "POST", "/api/ai/override", {"message_id": message_id}) == (200, {"ok": True})
    restored = only_task(app)
    assert restored["message_id"] == message_id
    assert call(app, "GET", "/api/ai/rejected")[1]["items"] == []
    # bấm lại không được mở lại task đã xong
    call(app, "POST", f"/api/tasks/{restored['id']}", {"status": "done"})
    assert call(app, "POST", "/api/ai/override", {"message_id": message_id}) == (200, {"ok": True})
    assert only_task(app)["status"] == "done"


def test_overlong_numeric_ids_are_404(app):
    huge = "9" * 5000
    assert call(app, "GET", f"/api/tasks/{huge}/context")[0] == 404
    assert call(app, "POST", f"/api/tasks/{huge}", {"status": "done"})[0] == 404
    assert call(app, "GET", f"/api/resources/{huge}/context")[0] == 404
    assert call(app, "POST", f"/api/resources/{huge}", {"title": "x"})[0] == 404
    for over_int64 in ("9" * 19, str(2 ** 63)):
        assert call(app, "GET", f"/api/tasks/{over_int64}/context")[0] == 404


def test_unexpected_error_is_500_and_logged(app, monkeypatch, caplog):
    def boom():
        raise RuntimeError("hỏng")

    monkeypatch.setattr(app.tracker, "tasks", boom)
    assert call(app, "GET", "/api/tasks") == (500, {"error": "lỗi máy chủ"})
    record, = caplog.records
    assert record.name == "zalo-ingest" and record.exc_info[0] is RuntimeError


def search(app, **params):
    status, body = api.handle(app, "GET", "/api/messages", {k: [v] for k, v in params.items()}, None, NOW)
    assert status == 200, body
    return body


def test_fold_strips_vietnamese_marks():
    assert api.fold("Báo Cáo ĐẦY đủ") == "bao cao day du"
    assert api.fold(None) == ""


def test_messages_search_accent_insensitive(tmp_path):
    app = ingest_server.App(tmp_path / "m.db")
    seed(app, [raw("Báo cáo tuần", 1),
               raw("họp lúc 9h", 2, sender_name="Người B"),
               raw("Đơn hàng cũ", 3, date_text="25/12/2026", thread_id="g2", thread_name="Nhóm Khác"),
               raw(TASK_TEXT, 4, mentions=["Tôi Test"])])

    def contents(**params):
        return [m["message_content"] for m in search(app, **params)["items"]]

    everything = search(app)
    assert contents() == [TASK_TEXT, "họp lúc 9h", "Báo cáo tuần", "Đơn hàng cũ"]     # mới nhất trước
    assert everything["groups"] == ["Nhóm Khác", "Nhóm Thử"]
    assert everything["senders"] == ["Người A", "Người B"]
    assert set(everything["items"][0]) == {"id", "group_name", "sender_name", "timestamp",
                                           "message_content", "task_id"}
    assert everything["items"][0]["task_id"] == only_task(app)["id"]
    assert everything["items"][1]["task_id"] is None

    assert contents(q="BAO CAO TUAN") == ["Báo cáo tuần"]
    assert contents(q="bao cao") == [TASK_TEXT, "Báo cáo tuần"]
    assert contents(q="đơn") == contents(q="don") == ["Đơn hàng cũ"]
    assert contents(group="Nhóm Khác") == ["Đơn hàng cũ"]
    assert contents(sender="Người B") == ["họp lúc 9h"]
    assert "Đơn hàng cũ" not in contents(days="7") and len(contents(days="7")) == 3
    assert len(contents(days="30")) == 4 and len(contents(days="")) == 4
    for bad in ("8", "x", "9" * 5000):
        assert api.handle(app, "GET", "/api/messages", {"days": [bad]}, None, NOW)[0] == 400


def test_messages_search_returns_at_most_200_newest(tmp_path):
    app = ingest_server.App(tmp_path / "n.db")
    seed(app, [raw(f"Tin {n}", n % 60, zalo_msg_id=str(n), time_text=f"{n // 60:02d}:{n % 60:02d}")
               for n in range(205)])
    for params in ({}, {"q": "tin"}):
        items = search(app, **params)["items"]
        assert len(items) == 200
        assert (items[0]["message_content"], items[-1]["message_content"]) == ("Tin 204", "Tin 5")


DOC_URL = "https://docs.google.com/document/d/abc123/edit"


def test_resources_update_and_validate(app):
    ingest_messages(app.repo, app.tracker, [raw(f"Biểu mẫu đây: {DOC_URL}", 4)], now=NOW)
    app.tracker.set_setting("resource_categories", ["Biểu mẫu"])
    status, body = call(app, "GET", "/api/resources")
    assert status == 200 and len(body["items"]) == 1
    assert body["categories"] == ["Biểu mẫu"]
    assert body["company_groups"] == [] and body["filtered_by_company"] is False
    item = body["items"][0]
    assert item["url"] == DOC_URL and item["mention_count"] == 1
    url = f"/api/resources/{item['id']}"

    status, context = call(app, "GET", url + "/context")
    assert status == 200 and [m["message_content"] for m in context["messages"]] == [f"Biểu mẫu đây: {DOC_URL}"]

    def stored():
        return call(app, "GET", "/api/resources")[1]["items"][0]

    for bad in ({"category": "Không có"}, {"category": ["Biểu mẫu"]}, {"title": ""}, {"title": "  "},
                {"title": "x" * 201}, {"title": None}, {"title": 5}, {"kind": "Khác"},
                {"title": "Mẫu B", "category": "Không có"}, {"title": "Mẫu B", "url": "x"}, {}, None):
        assert call(app, "POST", url, bad)[0] == 400, bad
    assert stored() == item

    assert call(app, "POST", url, {"category": "Biểu mẫu"}) == (200, {"ok": True})
    assert stored()["category"] == "Biểu mẫu" and stored()["title_locked"] == 0
    assert call(app, "POST", url, {"title": "Mẫu A"}) == (200, {"ok": True})
    assert stored()["title"] == "Mẫu A" and stored()["title_locked"] == 1
    assert call(app, "POST", url, {"category": None, "title": "x" * 200}) == (200, {"ok": True})
    assert stored()["category"] is None and stored()["title"] == "x" * 200
    assert call(app, "GET", "/api/resources/999999/context")[0] == 404
    assert call(app, "POST", "/api/resources/999999", {"title": "x"})[0] == 404


def test_resources_filtered_by_company_groups(app):
    ingest_messages(app.repo, app.tracker,
                    [raw(DOC_URL, 4), raw("https://example.com/x", 5, thread_id="g2", thread_name="Nhóm Khác")],
                    now=NOW)
    app.tracker.set_setting("company_groups", ["Nhóm Khác"])
    body = call(app, "GET", "/api/resources")[1]
    assert [r["url"] for r in body["items"]] == ["https://example.com/x"]
    assert body["company_groups"] == ["Nhóm Khác"] and body["filtered_by_company"] is True


PROVIDER_IDS = ("gemini", *PROVIDERS)


@pytest.fixture
def keys(tmp_path, monkeypatch):
    """File key tạm, không có biến môi trường, và chặn mọi lần gọi mạng tới API AI."""
    monkeypatch.setattr(gemini_client, "KEY_FILE", tmp_path / "secrets.json")
    for pid in PROVIDER_IDS:
        monkeypatch.delenv(f"{pid.upper()}_API_KEY", raising=False)

    def offline(*args, **kwargs):
        raise AssertionError("test không được gọi mạng")

    monkeypatch.setattr(GeminiClient, "_request", offline)
    monkeypatch.setattr(OpenAICompatClient, "_request", offline)
    return tmp_path / "secrets.json"


def settings(app):
    status, body = call(app, "GET", "/api/settings")
    assert status == 200, body
    return body


def test_settings_shape(app, keys):
    body = settings(app)
    assert set(body) == {"identity", "company_groups", "resource_categories", "groups", "ai", "usage_today",
                         "pending", "ai_last", "keys", "providers", "chain"}
    assert body["identity"] == {"my_display_name": "Tôi Test", "strong_aliases": ["Tôi Test"], "weak_aliases": []}
    assert body["groups"] == ["Nhóm Thử"] and body["ai"]["ai_daily_limit"] == 20
    assert body["usage_today"] == 0 and body["pending"] >= 1 and body["ai_last"] is None and body["chain"] == []
    assert body["keys"] == {pid: {"has_key": False, "last4": None} for pid in PROVIDER_IDS}
    assert [p["id"] for p in body["providers"]] == list(PROVIDERS)
    openrouter = body["providers"][list(PROVIDERS).index("openrouter")]
    assert openrouter == {"id": "openrouter", "label": PROVIDERS["openrouter"]["label"],
                          "key_url": PROVIDERS["openrouter"]["key_url"], "default_model": "openrouter/free",
                          "model": "openrouter/free", "enabled": False}


def test_settings_roundtrip(app, keys):
    status, body = call(app, "POST", "/api/settings", {"ai_daily_limit": 30, "company_groups": ["G"]})
    assert status == 200 and body == settings(app)
    assert body["ai"]["ai_daily_limit"] == 30 and body["company_groups"] == ["G"]

    status, body = call(app, "POST", "/api/settings", {
        "my_display_name": "  Tên Mới ", "strong_aliases": [" A ", ""], "weak_aliases": ["B"],
        "resource_categories": ["Mẫu"], "ai_exclude_groups": ["Nhóm Thử"], "ai_enabled": True,
        "ai_model": " gemini-x-flash ", "ai_lookback_days": 90,
        "ai_backups": {"groq": {"model": " llama-70b ", "enabled": True}}})
    assert status == 200, body
    assert body["identity"] == {"my_display_name": "Tên Mới", "strong_aliases": ["A"], "weak_aliases": ["B"]}
    assert body["resource_categories"] == ["Mẫu"] and body["ai"]["ai_exclude_groups"] == ["Nhóm Thử"]
    assert body["ai"]["ai_enabled"] is True and body["ai"]["ai_model"] == "gemini-x-flash"
    assert body["ai"]["ai_lookback_days"] == 90 and body["pending"] == 0
    # sửa một API dự phòng không xoá cấu hình của API khác
    body = call(app, "POST", "/api/settings", {"ai_backups": {"mistral": {"model": "m", "enabled": False}}})[1]
    by_id = {p["id"]: p for p in body["providers"]}
    assert (by_id["groq"]["model"], by_id["groq"]["enabled"]) == ("llama-70b", True)
    assert (by_id["mistral"]["model"], by_id["mistral"]["enabled"]) == ("m", False)


@pytest.mark.parametrize("bad", [
    {"ai_daily_limit": 0}, {"ai_daily_limit": 501}, {"ai_daily_limit": True}, {"ai_daily_limit": "30"},
    {"ai_lookback_days": 0}, {"ai_lookback_days": 91}, {"ai_lookback_days": 1.5},
    {"evil": 1}, {"ai_usage": {}}, {"my_display_name": 5}, {"ai_model": None}, {"ai_enabled": 1},
    {"company_groups": "G"}, {"strong_aliases": [1]}, {"ai_exclude_groups": None},
    {"ai_backups": {"nope": {}}}, {"ai_backups": []}, {"ai_backups": {"groq": {}}},
    {"ai_backups": {"groq": {"model": "m", "enabled": 1}}},
    {"ai_backups": {"groq": {"model": 1, "enabled": True}}},
    {"ai_backups": {"groq": {"model": "m", "enabled": True, "x": 1}}},
])
def test_settings_rejects_bad_values(app, keys, bad):
    before = settings(app)
    # một giá trị sai thì không lưu gì cả
    assert call(app, "POST", "/api/settings", {"company_groups": ["G"], **bad})[0] == 400
    assert settings(app) == before


def test_keys_never_returned(app, keys):
    key = "k" * 20 + "WXYZ"
    assert call(app, "POST", "/api/keys", {"provider": "groq", "key": f"  {key} "}) \
        == (200, {"ok": True, "last4": "WXYZ"})
    assert json.loads(keys.read_text()) == {"groq_api_key": key}
    body = settings(app)
    assert body["keys"]["groq"] == {"has_key": True, "last4": "WXYZ"}
    assert body["keys"]["gemini"] == {"has_key": False, "last4": None}
    assert key not in json.dumps(body)


def test_keys_validation(app, keys):
    good = "k" * 10
    for bad in ({}, {"provider": "groq"}, {"provider": "nope", "key": good}, {"provider": ["groq"], "key": good},
                {"provider": "groq", "key": "k" * 9}, {"provider": "groq", "key": "k" * 301},
                {"provider": "groq", "key": " " * 20}, {"provider": "groq", "key": 1234567890},
                {"provider": "groq", "key": "kkkkk\nkkkkk"}, {"provider": "groq", "key": "khoá-có-dấu-dài"},
                {"provider": "groq", "key": good, "x": 1}):
        assert call(app, "POST", "/api/keys", bad)[0] == 400, bad
    assert not keys.exists()
    for ok in (good, "k" * 300):
        assert call(app, "POST", "/api/keys", {"provider": "gemini", "key": ok})[0] == 200


def test_models(app, keys, monkeypatch):
    monkeypatch.setattr(OpenAICompatClient, "list_models", lambda self: [f"{self.provider}-a"])
    monkeypatch.setattr(GeminiClient, "list_models", lambda self: ["gemini-a"])
    for pid in ("gemini", "groq"):
        assert call(app, "POST", "/api/models", {"provider": pid})[0] == 400     # chưa có key
        gemini_client.save_key("k" * 12, pid)
        assert call(app, "POST", "/api/models", {"provider": pid}) == (200, {"models": [f"{pid}-a"]})
    for bad in ({}, {"provider": "nope"}, {"provider": "groq", "x": 1}):
        assert call(app, "POST", "/api/models", bad)[0] == 400, bad


def test_models_error_is_502(app, keys, monkeypatch):
    def fail(self):
        assert not app.lock.locked()      # không giữ khoá khi chờ mạng
        raise AIError("error code: 1010", 403)

    monkeypatch.setattr(OpenAICompatClient, "list_models", fail)
    gemini_client.save_key("k" * 12, "groq")
    status, body = call(app, "POST", "/api/models", {"provider": "groq"})
    assert status == 502 and "1010" in body["error"]


def test_ai_run_without_chain_is_400(app, keys):
    assert call(app, "POST", "/api/ai/run", {})[0] == 400


def test_ai_run_calls_once_without_holding_lock(app, keys, monkeypatch):
    calls = []

    def generate(self, system, prompt, schema):
        assert not app.lock.locked()
        calls.append(self.model)
        return {"items": []}

    monkeypatch.setattr(OpenAICompatClient, "generate_json", generate)
    gemini_client.save_key("k" * 12, "groq")
    call(app, "POST", "/api/settings", {"ai_backups": {"groq": {"model": "llama-70b", "enabled": True}}})
    assert settings(app)["chain"] == ["groq:llama-70b"]
    status, body = call(app, "POST", "/api/ai/run", {})
    assert status == 200 and calls == ["llama-70b"]
    assert body["stats"]["calls"] == 1 and body["stats"]["error"] is None
    after = settings(app)
    assert after["usage_today"] == 1 and after["ai_last"]["calls"] == 1


def test_reextract(app):
    app.repo.conn.execute("DELETE FROM tasks")
    app.repo.conn.commit()
    assert call(app, "POST", "/api/reextract", {}) == (200, {"result": {"removed": 0, "kept": 0, "created": 1}})


def test_messages_filtering_runs_outside_lock(app, monkeypatch):
    held, real = [], api.fold

    def spy(text):
        held.append(app.lock.locked())
        return real(text)

    monkeypatch.setattr(api, "fold", spy)
    assert len(search(app, q="bao cao")["items"]) == 1
    assert held and not any(held)
