from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from src.database.repository import Repository
from src.database.tracker import Tracker
from src.services.ingest import ingest_messages, parse_zalo_time

TZ = ZoneInfo("Asia/Ho_Chi_Minh")
NOW = datetime(2026, 12, 28, 10, 0, tzinfo=TZ)  # Thứ Hai


def test_zalo_time_variants():
    assert parse_zalo_time("Hôm nay", "08:15", NOW) == datetime(2026, 12, 28, 8, 15, tzinfo=TZ)
    assert parse_zalo_time("Hôm qua", "23:59", NOW) == datetime(2026, 12, 27, 23, 59, tzinfo=TZ)
    assert parse_zalo_time("25/12/2026", "14:05", NOW) == datetime(2026, 12, 25, 14, 5, tzinfo=TZ)
    assert parse_zalo_time("Thứ Sáu", "09:00", NOW) == datetime(2026, 12, 25, 9, 0, tzinfo=TZ)
    assert parse_zalo_time("", "14:05 20/12/2026", NOW) == datetime(2026, 12, 20, 14, 5, tzinfo=TZ)
    assert parse_zalo_time("", "", NOW) == NOW
    assert parse_zalo_time("", "", NOW, ts_ms=1798427700000) == datetime.fromtimestamp(1798427700, TZ)


def make(tmp_path):
    repo = Repository(tmp_path / "t.db")
    tracker = Tracker(repo.conn)
    return repo, tracker


def raw(content, **kw):
    base = {"thread_id": "g1", "thread_name": "Nhóm KD", "sender_name": "Chị Lan", "is_self": False,
            "content": content, "mentions": [], "links": [], "attachments": [],
            "date_text": "Hôm nay", "time_text": "09:30"}
    base.update(kw)
    return base


def test_ingest_creates_message_task_and_resource(tmp_path):
    repo, tracker = make(tmp_path)
    result = ingest_messages(repo, tracker, [
        raw("@Tấn Phát gửi chị báo cáo trước 17h thứ 6 nhé", mentions=["Tấn Phát"], zalo_msg_id="m1"),
        raw("Folder hợp đồng: https://drive.google.com/drive/folders/1AbC", zalo_msg_id="m2"),
    ], now=NOW)
    assert result == {"received": 2, "new": 2, "upgraded": 0, "corrected": 0, "tasks": 1, "resources": 1}
    tasks = tracker.tasks()
    assert tasks[0]["kind"] == "mine" and tasks[0]["deadline"].startswith("2027-01-01T17:00")
    res = tracker.resources()
    assert res[0]["title"] == "Folder hợp đồng" and res[0]["mention_count"] == 1


def test_ingest_is_idempotent_by_zalo_id(tmp_path):
    repo, tracker = make(tmp_path)
    batch = [raw("@Minh làm slide nhé", mentions=["Minh"], zalo_msg_id="m1")]
    ingest_messages(repo, tracker, batch, now=NOW)
    again = ingest_messages(repo, tracker, batch, now=NOW + timedelta(days=1))
    assert again["new"] == 0
    assert len(tracker.tasks()) == 1


def test_same_link_counted_across_messages(tmp_path):
    repo, tracker = make(tmp_path)
    ingest_messages(repo, tracker, [
        raw("https://docs.google.com/spreadsheets/d/1XyZ/edit", zalo_msg_id="a"),
        raw("lại link này https://docs.google.com/spreadsheets/d/1XyZ/edit#gid=0", zalo_msg_id="b",
            sender_name="Minh"),
    ], now=NOW)
    res = tracker.resources()
    assert len(res) == 1 and res[0]["mention_count"] == 2 and res[0]["first_sender"] == "Chị Lan"


def test_self_messages_use_my_display_name(tmp_path):
    repo, tracker = make(tmp_path)
    ingest_messages(repo, tracker, [raw("@Minh làm slide giúp anh", mentions=["Minh"], is_self=True,
                                        sender_name="", zalo_msg_id="s1")], now=NOW)
    t = tracker.tasks()[0]
    assert t["assigner"] == "Tấn Phát" and t["kind"] == "delegated"


def test_settings_defaults_and_update(tmp_path):
    _, tracker = make(tmp_path)
    me = tracker.identity()
    assert me.display_name == "Tấn Phát" and "Phát" in me.weak_aliases
    tracker.set_setting("company_groups", ["Nhóm KD"])
    assert tracker.get_setting("company_groups") == ["Nhóm KD"]


def test_due_reminders_pick_latest_stage_only(tmp_path):
    repo, tracker = make(tmp_path)
    ingest_messages(repo, tracker, [raw("@Tấn Phát gửi báo cáo trước 11h nhé", mentions=["Tấn Phát"],
                                        zalo_msg_id="r1")], now=NOW)
    # 10:00, hạn 11:00 → đã vào mốc 2h, bỏ qua mốc 24h
    due = tracker.due_reminders(NOW)
    assert [(d["stage"]) for d in due] == ["2h"]
    tracker.mark_reminded(due[0]["id"], "2h", NOW)
    assert tracker.due_reminders(NOW) == []
    later = tracker.due_reminders(datetime(2026, 12, 28, 11, 0, tzinfo=TZ))
    assert [d["stage"] for d in later] == ["due"]


def test_no_reminder_for_other_peoples_tasks_or_long_overdue(tmp_path):
    repo, tracker = make(tmp_path)
    ingest_messages(repo, tracker, [
        raw("@Minh gửi báo cáo trước 11h nhé", mentions=["Minh"], zalo_msg_id="o1"),
        raw("@Tấn Phát gửi file 20/12", mentions=["Tấn Phát"], zalo_msg_id="o2", date_text="18/12/2026"),
    ], now=NOW)
    assert tracker.due_reminders(NOW) == []


def test_new_task_without_deadline_notifies_once_if_recent(tmp_path):
    repo, tracker = make(tmp_path)
    ingest_messages(repo, tracker, [raw("@Tấn Phát check giúp chị hợp đồng", mentions=["Tấn Phát"],
                                        zalo_msg_id="n1")], now=NOW)
    assert [d["stage"] for d in tracker.due_reminders(NOW)] == ["new"]


def test_legacy_message_without_id_is_upgraded_not_duplicated(tmp_path):
    repo, tracker = make(tmp_path)
    ingest_messages(repo, tracker, [raw("gửi chị báo cáo trước 17h thứ 6 nhé", mentions=["Tấn Phát"])], now=NOW)
    result = ingest_messages(repo, tracker, [raw("@Tấn Phát gửi chị báo cáo trước 17h thứ 6 nhé",
                                                 mentions=["Tấn Phát"], zalo_msg_id="123")], now=NOW)
    assert result["new"] == 0 and result["upgraded"] == 1
    rows = repo.messages()
    assert len(rows) == 1 and rows[0]["zalo_msg_id"] == "123" and rows[0]["message_content"].startswith("@Tấn Phát")
    assert len(tracker.tasks()) == 1


def test_short_names_merged_with_group_members(tmp_path):
    repo, tracker = make(tmp_path)
    ingest_messages(repo, tracker, [
        raw("ok anh", sender_name="Son Pham", zalo_msg_id="1"),
        raw("anh Sơn review giúp em bản này trước mai nhé", sender_name="Long", zalo_msg_id="2"),
    ], now=NOW)
    assert tracker.tasks()[0]["assignees"] == ["Son Pham"]


def test_reextract_keeps_tasks_user_touched(tmp_path):
    repo, tracker = make(tmp_path)
    ingest_messages(repo, tracker, [
        raw("@Minh làm slide nhé", mentions=["Minh"], zalo_msg_id="a"),
        raw("@Hà làm báo cáo nhé", mentions=["Hà"], zalo_msg_id="b"),
    ], now=NOW)
    first = tracker.tasks()[0]
    tracker.update_task(first["id"], status="done")
    stats = tracker.reextract_tasks()
    assert stats["kept"] == 1
    assert {t["status"] for t in tracker.tasks()} == {"done", "open"} and len(tracker.tasks()) == 2


def test_legacy_match_with_mention_in_middle(tmp_path):
    repo, tracker = make(tmp_path)
    ingest_messages(repo, tracker, [raw("Deploy giúp tui nha\ncc:", mentions=["Văn Bình"])], now=NOW)
    r = ingest_messages(repo, tracker, [raw("Deploy giúp tui nha cc: @Văn Bình", mentions=["Văn Bình"],
                                            zalo_msg_id="9")], now=NOW)
    assert r["upgraded"] == 1 and len(repo.messages()) == 1


def test_link_preview_title_names_the_resource(tmp_path):
    repo, tracker = make(tmp_path)
    ingest_messages(repo, tracker, [raw("https://docs.google.com/spreadsheets/d/1Q/edit", zalo_msg_id="L1",
                                        link_title="QA/QC checklist 2027")], now=NOW)
    assert tracker.resources()[0]["title"] == "QA/QC checklist 2027"


def test_generic_preview_title_is_ignored(tmp_path):
    repo, tracker = make(tmp_path)
    ingest_messages(repo, tracker, [raw("Folder hợp đồng: https://drive.google.com/drive/folders/1Z",
                                        zalo_msg_id="L2", link_title="Google Drive")], now=NOW)
    assert tracker.resources()[0]["title"] == "Folder hợp đồng"


def test_later_preview_title_upgrades_guessed_title(tmp_path):
    repo, tracker = make(tmp_path)
    ingest_messages(repo, tracker, [raw("https://example.com/x", zalo_msg_id="L3")], now=NOW)
    ingest_messages(repo, tracker, [raw("https://example.com/x", zalo_msg_id="L4", link_title="Báo giá 2027")], now=NOW)
    assert tracker.resources()[0]["title"] == "Báo giá 2027"


def test_non_breaking_spaces_are_normalised(tmp_path):
    repo, tracker = make(tmp_path)
    ingest_messages(repo, tracker, [raw("@Minh\xa0Anh làm slide nhé", sender_name="Lê\xa0Hoàng\xa0Long",
                                        thread_name="Nhóm\xa0KD", mentions=["Minh\xa0Anh"], zalo_msg_id="n1")], now=NOW)
    m = repo.messages()[0]
    assert m["sender_name"] == "Lê Hoàng Long" and m["group_name"] == "Nhóm KD"
    assert "\xa0" not in m["message_content"] and tracker.tasks()[0]["assignees"] == ["Minh Anh"]


def test_legacy_with_wrong_time_is_merged_and_corrected(tmp_path):
    repo, tracker = make(tmp_path)
    # bản cũ: không có mã, ngày/giờ sai (vạch ngày chưa được nhận ra), thiếu @tag
    ingest_messages(repo, tracker, [raw("gửi báo cáo tuần nhé", time_text="00:00")], now=NOW)
    r = ingest_messages(repo, tracker, [raw("@Minh gửi báo cáo tuần nhé", mentions=["Minh"], zalo_msg_id="77",
                                            date_text="25/12/2026", time_text="11:53")], now=NOW)
    assert r["upgraded"] == 1
    rows = repo.messages()
    assert len(rows) == 1 and rows[0]["timestamp"].startswith("2026-12-25T11:53")


def test_unknown_sender_legacy_from_one_to_one_chat_is_merged(tmp_path):
    repo, tracker = make(tmp_path)
    ingest_messages(repo, tracker, [raw("mai gặp nha", sender_name="", thread_name="Thùy")], now=NOW)
    r = ingest_messages(repo, tracker, [raw("mai gặp nha", sender_name="Thùy", thread_name="Thùy", zalo_msg_id="5")],
                        now=NOW)
    assert r["upgraded"] == 1 and repo.messages()[0]["sender_name"] == "Thùy"


def test_cleanup_merges_existing_duplicates(tmp_path):
    from src.services.ingest import merge_legacy_duplicates
    repo, tracker = make(tmp_path)
    ingest_messages(repo, tracker, [raw("Folder: https://drive.google.com/drive/folders/1A", time_text="00:00")], now=NOW)
    # bản có mã lọt vào trực tiếp (ví dụ do người gửi có NBSP khi đó) → 2 dòng
    repo.conn.execute("UPDATE messages SET sender_name='Chị\xa0Lan'")
    r = ingest_messages(repo, tracker, [raw("Folder: https://drive.google.com/drive/folders/1A", zalo_msg_id="9",
                                            time_text="10:05")], now=NOW)
    # bản có mã được lưu riêng (người gửi lệch NBSP) rồi bộ gộp chạy ngay sau đó
    assert r["new"] == 1 and r["merged"] == 1
    assert len(repo.messages()) == 1 and repo.messages()[0]["zalo_msg_id"] == "9"
    assert tracker.resources()[0]["mention_count"] == 1
    assert merge_legacy_duplicates(repo) == 0


def test_legacy_missing_link_in_the_middle_is_merged(tmp_path):
    repo, tracker = make(tmp_path)
    ingest_messages(repo, tracker, [raw("mình vừa bổ sung 3 tab mới vào sheet QA để hỗ trợ bạn, bạn xem qua và triển khai "
                                        "nhé, có gì chưa rõ cứ nhắn mình\nFYI:")], now=NOW)
    r = ingest_messages(repo, tracker, [raw("@Tấn Phát mình vừa bổ sung 3 tab mới vào sheet QA "
                                            "https://docs.google.com/spreadsheets/d/1Q/edit để hỗ trợ bạn, bạn xem qua và "
                                            "triển khai nhé, có gì chưa rõ cứ nhắn mình\nFYI: @Lan",
                                            mentions=["Tấn Phát", "Lan"], zalo_msg_id="88")], now=NOW)
    assert r["upgraded"] == 1 and len(repo.messages()) == 1 and len(tracker.tasks()) == 1


def test_known_message_with_corrected_date_is_updated(tmp_path):
    repo, tracker = make(tmp_path)
    # bản cũ đọc sai ngày ("Hôm nay") cho tin thật ra gửi 23/12; giao việc "mai"
    ingest_messages(repo, tracker, [raw("@Tấn Phát mai gửi báo cáo nhé", mentions=["Tấn Phát"], zalo_msg_id="c1",
                                        date_text="Hôm nay", time_text="09:00")], now=NOW)
    assert tracker.tasks()[0]["deadline"].startswith("2026-12-29")
    r = ingest_messages(repo, tracker, [raw("@Tấn Phát mai gửi báo cáo nhé", mentions=["Tấn Phát"], zalo_msg_id="c1",
                                            date_text="23/12/2026", time_text="09:00")], now=NOW)
    assert r["corrected"] == 1 and r["new"] == 0
    assert repo.messages()[0]["timestamp"].startswith("2026-12-23T09:00")
    assert tracker.tasks()[0]["deadline"].startswith("2026-12-24")


def test_correction_keeps_task_the_user_touched(tmp_path):
    repo, tracker = make(tmp_path)
    ingest_messages(repo, tracker, [raw("@Tấn Phát mai gửi báo cáo nhé", mentions=["Tấn Phát"], zalo_msg_id="c2",
                                        date_text="Hôm nay", time_text="09:00")], now=NOW)
    tracker.update_task(tracker.tasks()[0]["id"], status="done")
    ingest_messages(repo, tracker, [raw("@Tấn Phát mai gửi báo cáo nhé", mentions=["Tấn Phát"], zalo_msg_id="c2",
                                        date_text="23/12/2026", time_text="09:00")], now=NOW)
    t = tracker.tasks()
    assert len(t) == 1 and t[0]["status"] == "done"


def test_same_known_message_without_change_is_not_corrected(tmp_path):
    repo, tracker = make(tmp_path)
    batch = [raw("ok", zalo_msg_id="c3", date_text="23/12/2026", time_text="09:00")]
    ingest_messages(repo, tracker, batch, now=NOW)
    assert ingest_messages(repo, tracker, batch, now=NOW)["corrected"] == 0


def test_task_dated_in_the_future_is_not_announced_as_new(tmp_path):
    repo, tracker = make(tmp_path)
    ingest_messages(repo, tracker, [raw("@Tấn Phát check giúp chị hợp đồng", mentions=["Tấn Phát"],
                                        zalo_msg_id="f1", time_text="21:00")], now=NOW)  # NOW = 10:00
    assert tracker.due_reminders(NOW) == []
