from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from src.processing.deadline_parser import parse_deadline

TZ = ZoneInfo("Asia/Ho_Chi_Minh")
# Thứ Hai 28/12/2026, 10:00
REF = datetime(2026, 12, 28, 10, 0, tzinfo=TZ)


def at(y, m, d, hh, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=TZ)


@pytest.mark.parametrize("text,expected", [
    ("Nộp báo cáo trước 17h thứ 6 nhé", at(2027, 1, 1, 17)),
    ("@Minh gửi file trước 17:30 thứ sáu", at(2027, 1, 1, 17, 30)),
    ("mai gửi anh bản thiết kế", at(2026, 12, 29, 17)),
    ("9h sáng mai họp", at(2026, 12, 29, 9)),
    ("chiều nay check lại giúp chị", at(2026, 12, 28, 17)),
    ("8h tối nay chốt", at(2026, 12, 28, 20)),
    ("5h chiều mai", at(2026, 12, 29, 17)),
    ("hạn 5/1", at(2027, 1, 5, 17)),
    ("deadline ngày 05/01/2027 lúc 10h", at(2027, 1, 5, 10)),
    ("thứ 2 tuần sau nộp", at(2027, 1, 4, 17)),
    ("t3 họp", at(2026, 12, 29, 17)),
    ("chủ nhật gửi", at(2027, 1, 3, 17)),
    ("cuối tuần gửi bản final", at(2027, 1, 1, 17)),
    ("cuối tháng chốt số", at(2026, 12, 31, 17)),
    ("2 ngày nữa xong nhé", at(2026, 12, 30, 17)),
    ("3 tiếng nữa gửi", at(2026, 12, 28, 13)),
    ("hôm nay xong nha", at(2026, 12, 28, 17)),
    ("trong ngày hôm nay", at(2026, 12, 28, 17)),
    ("trước 15h gửi", at(2026, 12, 28, 15)),
])
def test_parses_vietnamese_deadlines(text, expected):
    result = parse_deadline(text, REF)
    assert result is not None and result.when == expected, (text, result)


def test_hour_already_passed_today_means_tomorrow():
    result = parse_deadline("trước 9h gửi", REF)
    assert result.when == at(2026, 12, 29, 9)


def test_same_weekday_means_today_if_not_passed():
    assert parse_deadline("thứ 2 nộp", REF).when == at(2026, 12, 28, 17)


def test_inferred_time_flag():
    assert parse_deadline("mai gửi", REF).inferred_time is True
    assert parse_deadline("17h mai gửi", REF).inferred_time is False


def test_urgent_without_date():
    result = parse_deadline("gửi gấp giúp anh", REF)
    assert result is not None and result.urgent and result.when is None


def test_no_deadline():
    assert parse_deadline("cảm ơn mọi người nhé", REF) is None


def test_does_not_read_quantities_as_hours():
    assert parse_deadline("mua 2 hộp mực in", REF) is None
    assert parse_deadline("phiên bản 1.2 ổn rồi", REF) is None


def test_matched_text_is_returned():
    result = parse_deadline("Nộp báo cáo trước 17h thứ 6 nhé", REF)
    assert "17h" in result.text and "thu 6" in result.text


def test_name_mai_is_not_tomorrow():
    assert parse_deadline("chị Mai gửi giúp em file", REF) is None
    assert parse_deadline("@Mai check nhé", REF) is None


def test_gap_meaning_meet_is_not_urgent():
    assert parse_deadline("anh gặp khách xong rồi", REF) is None


def test_plain_hour_is_not_relative():
    assert parse_deadline("10 giờ họp", REF).when == at(2026, 12, 29, 10)


def test_toi_meaning_until_or_upcoming_is_not_evening():
    # "tới" (đến / sắp tới) trùng "tối" khi bỏ dấu
    assert parse_deadline("sắp tới cần tạo account, làm trước t6 nhé", REF).when == at(2027, 1, 1, 17)
    assert parse_deadline("cho tui xin dl tới 5h chiều nay", REF).when == at(2026, 12, 28, 17)
    assert parse_deadline("tối nay gửi", REF).when == at(2026, 12, 28, 21)


def test_duration_is_not_a_deadline():
    assert parse_deadline("mn lập sprint 8 cho 2 tuần tới nha", REF) is None
    assert parse_deadline("đặt phòng cho 10 giờ sáng mai", REF).when == at(2026, 12, 29, 10)


def test_rescheduled_date_is_not_a_deadline():
    assert parse_deadline("anh dời tất cả demo qua đầu tuần sau", REF) is None
    assert parse_deadline("move sang T4 luôn", REF) is None
    assert parse_deadline("hôm nay họp thay t6", REF).when == at(2026, 12, 28, 17)


def test_this_week_means_friday():
    assert parse_deadline("làm xong trong tuần này nhé", REF).when == at(2027, 1, 1, 17)


def test_today_said_late_means_end_of_day():
    late = datetime(2026, 12, 28, 21, 10, tzinfo=TZ)
    assert parse_deadline("sprint end hôm nay", late).when == at(2026, 12, 28, 23, 59)
