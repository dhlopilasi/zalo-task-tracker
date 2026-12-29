import json
import urllib.error
import urllib.request

import pytest

import ingest_server


def post(url, payload, origin=None):
    headers = {"Content-Type": "application/json"}
    if origin:
        headers["Origin"] = origin
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers)
    with urllib.request.urlopen(req, timeout=5) as r:
        return r.status, json.loads(r.read())


def test_extension_origin_can_ingest(server):
    app, base = server
    status, body = post(base + "/ingest", {"messages": [{
        "thread_id": "g", "thread_name": "Nhóm", "sender_name": "Lan", "content": "@Minh gửi báo cáo nhé",
        "mentions": ["Minh"], "date_text": "Hôm nay", "time_text": "09:00", "zalo_msg_id": "1"}]},
        origin=ingest_server.ALLOWED_ORIGIN)
    assert status == 200 and body["new"] == 1 and body["tasks"] == 1


def test_web_page_origin_is_rejected(server):
    _, base = server
    with pytest.raises(urllib.error.HTTPError) as err:
        post(base + "/ingest", {"messages": []}, origin="https://evil.example")
    assert err.value.code == 403


def test_reminder_text():
    from datetime import datetime
    now = datetime.fromisoformat("2027-01-01T14:40:00+07:00")
    title, body = ingest_server.format_reminder({
        "stage": "2h", "title": "gửi báo cáo", "deadline": "2027-01-01T17:00:00+07:00", "deadline_inferred": 0,
        "group_name": "Nhóm KD", "assigner": "Chị Lan", "kind": "mine", "assignees": ["Tấn Phát"]}, now)
    assert title == "Còn 2 giờ 20 phút: gửi báo cáo"
    assert body == "hạn 17:00 01/01 · Nhóm KD · từ Chị Lan"


def test_known_ids(server):
    _, base = server
    post(base + "/ingest", {"messages": [{"thread_name": "G", "sender_name": "A", "content": "xin chào",
                                          "zalo_msg_id": "555", "date_text": "Hôm nay", "time_text": "09:00"}]},
         origin=ingest_server.ALLOWED_ORIGIN)
    status, body = post(base + "/known", {"ids": ["555", "999"]}, origin=ingest_server.ALLOWED_ORIGIN)
    assert status == 200 and body == {"known": ["555"]}


def test_many_new_tasks_become_one_summary():
    from datetime import datetime
    now = datetime.fromisoformat("2027-01-01T10:00:00+07:00")
    base = {"deadline": None, "deadline_inferred": 0, "group_name": "G", "assigner": "Lan", "kind": "mine",
            "assignees": ["Tấn Phát"], "urgent": 0}
    due = [{**base, "id": i, "stage": "new", "title": f"việc {i}"} for i in range(5)]
    due.append({**base, "id": 9, "stage": "2h", "title": "nộp báo cáo", "deadline": "2027-01-01T12:00:00+07:00"})
    out = ingest_server.plan_notifications(due, now)
    assert len(out) == 2
    assert out[0][0].startswith("Còn 2 giờ") and out[1][0] == "5 task mới cho bạn"


def test_few_new_tasks_stay_separate():
    from datetime import datetime
    now = datetime.fromisoformat("2027-01-01T10:00:00+07:00")
    base = {"deadline": None, "deadline_inferred": 0, "group_name": "G", "assigner": "Lan", "kind": "mine",
            "assignees": ["Tấn Phát"], "urgent": 0, "stage": "new"}
    assert len(ingest_server.plan_notifications([{**base, "id": 1, "title": "a"}, {**base, "id": 2, "title": "b"}], now)) == 2


def test_health_reports_stable_db_id(tmp_path):
    import ingest_server
    a = ingest_server.App(tmp_path / "x.db")
    b = ingest_server.App(tmp_path / "x.db")
    assert a.db_id and a.db_id == b.db_id
    assert ingest_server.App(tmp_path / "y.db").db_id != a.db_id
