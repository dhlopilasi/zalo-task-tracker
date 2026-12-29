import tempfile
from pathlib import Path
from src.collectors.file_importer import FileImporter


def test_csv_import():
    p = Path(tempfile.mktemp(suffix=".csv")); p.write_text("timestamp,sender_name,message_content\n2026-12-04T08:30:00+07:00,An,Báo cáo", encoding="utf-8")
    result = FileImporter().collect(path=p)
    assert len(result.records) == 1


def test_json_import():
    p = Path(tempfile.mktemp(suffix=".json")); p.write_text('{"messages":[{"timestamp":"2026-12-04T08:30:00+07:00","sender_name":"An","message_content":"Họp"}]}', encoding="utf-8")
    result = FileImporter().collect(path=p)
    assert len(result.records) == 1


def test_txt_import_reports_malformed_line():
    p = Path(tempfile.mktemp(suffix=".txt")); p.write_text("bad line\n[2026-12-04T08:30:00+07:00] An: Hello", encoding="utf-8")
    result = FileImporter().collect(path=p)
    assert len(result.records) == 1 and len(result.errors) == 1
