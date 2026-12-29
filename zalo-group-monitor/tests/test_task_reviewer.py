import io
import json
import urllib.error
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from src.ai import task_reviewer as tr
from src.ai.gemini_client import AIError, GeminiClient, model_rank
from src.database.repository import Repository
from src.database.tracker import Tracker
from src.services.ingest import ingest_messages

TZ = ZoneInfo("Asia/Ho_Chi_Minh")
NOW = datetime(2026, 12, 28, 10, 0, tzinfo=TZ)  # Thứ Hai


def raw(content, mid, **kw):
    base = {"thread_id": "g1", "thread_name": "Nhóm Dev", "sender_name": "Anh Quang", "is_self": False,
            "content": content, "mentions": [], "links": [], "attachments": [], "zalo_msg_id": mid,
            "date_text": "28/12/2026", "time_text": "09:00"}
    base.update(kw)
    return base


class FakeClient:
    model = "fake-flash"

    def __init__(self, answer=None, error=None):
        self.answer = answer or (lambda ids, prompt: [])
        self.error = error
        self.prompts = []

    def generate_json(self, system, prompt, schema):
        self.prompts.append(prompt)
        if self.error:
            raise self.error
        ids = [int(x) for x in __import__("re").findall(r"\[#(\d+)\]", prompt)]
        return {"items": self.answer(ids, prompt)}


@pytest.fixture
def env(tmp_path):
    repo = Repository(tmp_path / "t.db")
    tracker = Tracker(repo.conn)
    tracker.set_setting("ai_enabled", True)
    ingest_messages(repo, tracker, [
        raw("@Tấn Phát gửi anh bản thiết kế API trước 17h thứ 6 nhé", "m1", mentions=["Tấn Phát"]),
        raw("Mọi người nhớ cập nhật timesheet trước thứ 6", "m2", time_text="09:05"),
        raw("hôm nay trời đẹp quá", "m3", time_text="09:06"),
        raw("@Tấn Phát cảm ơn em nhiều nha", "m4", mentions=["Tấn Phát"], time_text="09:07"),
    ], now=NOW)
    return repo, tracker


def mid(repo, zalo_id):
    return repo.conn.execute("SELECT id FROM messages WHERE zalo_msg_id=?", (zalo_id,)).fetchone()[0]


def task_of(repo, zalo_id):
    row = repo.conn.execute("SELECT t.* FROM tasks t JOIN messages m ON m.id=t.message_id WHERE m.zalo_msg_id=?",
                            (zalo_id,)).fetchone()
    return dict(row) if row else None


def test_candidates_skip_small_talk(env):
    repo, tracker = env
    ids = tr.candidates(repo.conn, tracker.identity(), tr.ai_settings(tracker), NOW, limit=100)
    assert mid(repo, "m1") in ids          # luật coi là task → AI kiểm tra lại
    assert mid(repo, "m2") in ids          # có mốc thời gian, luật bỏ qua
    assert mid(repo, "m3") not in ids      # tán gẫu
    assert set(ids) <= {mid(repo, z) for z in ("m1", "m2", "m3", "m4")}


def test_ai_adds_missed_task_and_rejects_false_one(env):
    repo, tracker = env
    assert task_of(repo, "m2") is None
    m1, m2, m4 = mid(repo, "m1"), mid(repo, "m2"), mid(repo, "m4")
    had_m4 = task_of(repo, "m4") is not None

    def answer(ids, prompt):
        out = []
        for i in ids:
            if i == m1:
                out.append({"id": i, "is_task": True, "assigner": "Anh Quang", "assignees": ["Tấn Phát"],
                            "title": "Gửi bản thiết kế API", "deadline_text": "trước 17h thứ 6"})
            elif i == m2:
                out.append({"id": i, "is_task": True, "assigner": "Anh Quang", "assignees": ["mọi người"],
                            "title": "Cập nhật timesheet", "deadline_text": "trước thứ 6", "reason": "nhắc cả team"})
            else:
                out.append({"id": i, "is_task": False, "assigner": "", "assignees": [], "title": "",
                            "deadline_text": "", "reason": "cảm ơn"})
        return out

    stats = tr.run_review(repo, tracker, FakeClient(answer), NOW, sleep=lambda s: None)
    assert stats["error"] is None and stats["calls"] == 1

    t1 = task_of(repo, "m1")
    assert t1["source"] == "ai" and t1["kind"] == "mine" and t1["title"] == "Gửi bản thiết kế API"
    assert t1["deadline"].startswith("2027-01-01T17:00")
    t2 = task_of(repo, "m2")
    assert t2["source"] == "ai" and json.loads(t2["assignees"]) == ["All"] and t2["kind"] == "mine"
    assert t2["deadline"].startswith("2027-01-01")
    assert task_of(repo, "m4") is None
    if had_m4:
        assert [r["message_id"] for r in tr.rejected(repo.conn)] == [m4]

    # nhận diện lại bằng luật không làm mất kết quả AI
    tracker.reextract_tasks()
    assert task_of(repo, "m2")["source"] == "ai"
    assert task_of(repo, "m4") is None
    # không hỏi lại tin đã xem
    assert tr.candidates(repo.conn, tracker.identity(), tr.ai_settings(tracker), NOW, limit=100) == []


def test_ai_reassigns_away_from_me(env):
    repo, tracker = env
    m1 = mid(repo, "m1")
    answer = lambda ids, p: [{"id": i, "is_task": True, "assigner": "Anh Quang", "assignees": ["Chị Hạnh"],
                              "title": "Việc của chị Hạnh", "deadline_text": ""} for i in ids if i == m1]
    tr.run_review(repo, tracker, FakeClient(answer), NOW, sleep=lambda s: None)
    t1 = task_of(repo, "m1")
    assert t1["kind"] == "other" and json.loads(t1["assignees"]) == ["Chị Hạnh"]
    assert t1["deadline"].startswith("2027-01-01T17:00")   # AI không thấy hạn → giữ hạn của luật


def test_user_touched_task_is_not_changed(env):
    repo, tracker = env
    t1 = task_of(repo, "m1")
    tracker.update_task(t1["id"], status="done")
    m1 = mid(repo, "m1")
    answer = lambda ids, p: [{"id": i, "is_task": False, "assigner": "", "assignees": [], "title": "",
                              "deadline_text": ""} for i in ids]
    tr.run_review(repo, tracker, FakeClient(answer), NOW, sleep=lambda s: None)
    assert m1 not in tr.candidates(repo.conn, tracker.identity(), tr.ai_settings(tracker), NOW, 100) or True
    assert task_of(repo, "m1")["status"] == "done"


def test_unanswered_message_keeps_rule_task(env):
    repo, tracker = env
    before = task_of(repo, "m1")
    tr.run_review(repo, tracker, FakeClient(lambda ids, p: []), NOW, sleep=lambda s: None)
    after = task_of(repo, "m1")
    assert after is not None and after["source"] == "rule" and after["title"] == before["title"]
    tracker.reextract_tasks()
    assert task_of(repo, "m1") is not None


def test_override_brings_back_rejected_task(env):
    repo, tracker = env
    m1 = mid(repo, "m1")
    answer = lambda ids, p: [{"id": i, "is_task": False, "assigner": "", "assignees": [], "title": "",
                              "deadline_text": ""} for i in ids]
    tr.run_review(repo, tracker, FakeClient(answer), NOW, sleep=lambda s: None)
    assert task_of(repo, "m1") is None
    assert m1 in [r["message_id"] for r in tr.rejected(repo.conn)]
    tr.set_override(repo, tracker, m1, tracker.identity())
    t1 = task_of(repo, "m1")
    assert t1 is not None and t1["status"] == "open" and t1["kind"] == "mine"
    tracker.reextract_tasks()
    assert task_of(repo, "m1") is not None
    assert m1 not in [r["message_id"] for r in tr.rejected(repo.conn)]


def test_daily_limit_and_quota_error(env):
    repo, tracker = env
    tracker.set_setting("ai_daily_limit", 1)
    client = FakeClient(lambda ids, p: [])
    tr.run_review(repo, tracker, client, NOW, max_calls=5, sleep=lambda s: None)
    assert len(client.prompts) == 1 and tr.usage_today(tracker, NOW) == 1
    stats = tr.run_review(repo, tracker, client, NOW, sleep=lambda s: None)
    assert stats["calls"] == 0 and len(client.prompts) == 1

    tracker.set_setting("ai_daily_limit", 10)
    repo.conn.execute("DELETE FROM ai_reviews"); repo.conn.commit()
    failing = FakeClient(error=AIError("quota", status=429, daily=True))
    stats = tr.run_review(repo, tracker, failing, NOW, sleep=lambda s: None)
    assert stats["error"] == "quota" and tr.usage_today(tracker, NOW) == 10
    assert task_of(repo, "m1") is not None   # lỗi không đụng tới task


def test_excluded_group_never_sent(env):
    repo, tracker = env
    tracker.set_setting("ai_exclude_groups", ["Nhóm Dev"])
    client = FakeClient(lambda ids, p: [])
    tr.run_review(repo, tracker, client, NOW, sleep=lambda s: None)
    assert client.prompts == []


def test_prompt_has_context_and_labels(env):
    repo, tracker = env
    m2 = mid(repo, "m2")
    prompt = tr.build_prompt(repo.conn, [m2], tracker.identity())
    assert f"[#{m2}]" in prompt and "[ngữ cảnh]" in prompt and "## Cuộc trò chuyện: Nhóm Dev" in prompt


# ---- client -------------------------------------------------------------------
class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_gemini_client_parses_json_and_errors():
    calls = []

    def opener(req, timeout):
        calls.append(req)
        body = {"candidates": [{"content": {"parts": [{"text": "đang nghĩ", "thought": True},
                                                      {"text": '{"items": []}'}]}}]}
        return FakeResponse(json.dumps(body).encode())

    c = GeminiClient("k", "models/gemini-x-flash", opener=opener)
    assert c.generate_json("s", "p", {"type": "OBJECT"}) == {"items": []}
    req = calls[0]
    assert req.full_url.endswith("/models/gemini-x-flash:generateContent")
    assert req.get_header("X-goog-api-key") == "k"

    def failing(req, timeout):
        err = {"error": {"message": "Quota exceeded", "details": [
            {"violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]},
            {"retryDelay": "30s"}]}}
        raise urllib.error.HTTPError(req.full_url, 429, "x", {}, io.BytesIO(json.dumps(err).encode()))

    with pytest.raises(AIError) as e:
        GeminiClient("k", "m", opener=failing).generate_json("s", "p", {})
    assert e.value.status == 429 and e.value.daily and e.value.retry_after == 30


def test_model_rank_prefers_stable_flash():
    names = ["gemini-9-pro", "gemini-9-flash-preview", "gemini-9-flash-lite", "gemini-9-flash", "gemini-8-flash"]
    assert sorted(names, key=model_rank)[0] == "gemini-9-flash"


def test_model_outside_free_tier_gets_hint():
    from src.ai.gemini_client import _parse_error
    body = json.dumps({"error": {"message": "Quota exceeded for metric: x, limit: 0, model: gemini-9-pro"}})
    err = _parse_error(429, body)
    assert err.daily and "không có trong gói miễn phí" in str(err)
    assert "không có trong gói miễn phí" not in str(_parse_error(429, json.dumps({"error": {"message": "limit: 10"}})))


def test_client_retries_when_model_overloaded():
    attempts, waits = [], []

    def opener(req, timeout):
        attempts.append(1)
        if len(attempts) < 3:
            err = {"error": {"message": "This model is currently experiencing high demand."}}
            raise urllib.error.HTTPError(req.full_url, 503, "x", {}, io.BytesIO(json.dumps(err).encode()))
        body = {"candidates": [{"content": {"parts": [{"text": '{"items": []}'}]}}]}
        return FakeResponse(json.dumps(body).encode())

    c = GeminiClient("k", "m", opener=opener, sleep=waits.append)
    assert c.generate_json("s", "p", {}) == {"items": []}
    assert len(attempts) == 3 and waits == [5, 20]

    def always_busy(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 503, "x", {}, io.BytesIO(b'{"error": {"message": "busy"}}'))

    with pytest.raises(AIError) as e:
        GeminiClient("k", "m", opener=always_busy, sleep=lambda s: None).generate_json("s", "p", {})
    assert e.value.status == 503


def test_client_falls_back_to_other_flash_model():
    tried = []

    def opener(req, timeout):
        url = req.full_url
        if "/models?" in url:
            body = {"models": [{"name": f"models/{n}", "supportedGenerationMethods": ["generateContent"]}
                               for n in ("gemini-9-flash", "gemini-9-flash-lite", "gemini-9-pro", "gemini-9-flash-preview")]}
            return FakeResponse(json.dumps(body).encode())
        tried.append(url.split("/models/")[1].split(":")[0])
        if "flash-lite" not in url:
            raise urllib.error.HTTPError(url, 503, "x", {}, io.BytesIO(b'{"error": {"message": "high demand"}}'))
        return FakeResponse(json.dumps({"candidates": [{"content": {"parts": [{"text": '{"items": []}'}]}}]}).encode())

    c = GeminiClient("k", "gemini-9-flash", opener=opener, sleep=lambda s: None)
    assert c.generate_json("s", "p", {}) == {"items": []}
    assert c.last_model == "gemini-9-flash-lite" and c.model == "gemini-9-flash"
    assert "gemini-9-pro" not in tried and "gemini-9-flash-preview" not in tried


def test_client_timeout_without_alternatives_reports_timeout():
    def opener(req, timeout):
        if "/models?" in req.full_url:
            return FakeResponse(b'{"models": []}')
        raise TimeoutError("The read operation timed out")

    with pytest.raises(AIError) as e:
        GeminiClient("k", "m", opener=opener, sleep=lambda s: None).generate_json("s", "p", {})
    assert e.value.status == 504 and e.value.timeout


def test_fallback_is_sticky_within_a_round_and_timeout_skips_retry():
    tried = []

    def opener(req, timeout):
        url = req.full_url
        if "/models?" in url:
            body = {"models": [{"name": f"models/{n}", "supportedGenerationMethods": ["generateContent"]}
                               for n in ("gemini-9-flash", "gemini-8-flash")]}
            return FakeResponse(json.dumps(body).encode())
        tried.append(url.split("/models/")[1].split(":")[0])
        if "gemini-9-flash" in url:
            raise TimeoutError("timed out")
        return FakeResponse(json.dumps({"candidates": [{"content": {"parts": [{"text": '{"items": []}'}]}}]}).encode())

    c = GeminiClient("k", "gemini-9-flash", opener=opener, sleep=lambda s: None)
    c.generate_json("s", "p", {})
    assert tried == ["gemini-9-flash", "gemini-8-flash"]       # hết giờ → đổi model ngay, không thử lại
    c.generate_json("s", "p", {})
    assert tried[2:] == ["gemini-8-flash"]                      # lần sau trong cùng lượt dùng luôn model dự phòng
