from src.database.repository import Repository


def test_duplicate_detection(tmp_path):
    repo = Repository(tmp_path / "test.db")
    record = {"group_name":"Test", "sender_name":"An", "message_content":"Họp lúc 20h", "timestamp":"2026-12-04T20:00:00+07:00", "source_file":"test.json"}
    assert repo.import_records([record])[0] == 1
    assert repo.import_records([record])[1] == 1


def test_persistence(tmp_path):
    repo = Repository(tmp_path / "test.db")
    repo.add_keyword("deadline", "Academic", "phrase", True, 2, False)
    repo.recompute_matches()
    assert repo.conn.execute("SELECT COUNT(*) FROM keywords").fetchone()[0] >= 1


def test_delete_all(tmp_path):
    repo = Repository(tmp_path / "test.db")
    repo.import_records([{"group_name":"G","sender_name":"A","message_content":"Thông báo","timestamp":"2026-12-04T20:00:00+07:00"}])
    repo.delete_all()
    assert repo.messages() == []
