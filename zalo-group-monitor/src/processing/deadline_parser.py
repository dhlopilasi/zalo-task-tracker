"""Đọc deadline tiếng Việt trong tin nhắn, tính theo thời điểm gửi tin.

Quy ước khi tin không nói giờ (inferred_time=True):
  sáng → 11:00, trưa → 12:00, chiều/không nói gì → 17:00, tối → 21:00.
"cuối tuần" = 17:00 thứ Sáu (cuối tuần làm việc).
"""
import calendar
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from .normalizer import strip_accents

DEFAULT_HOUR = 17
PERIOD_DEFAULT_HOUR = {"sang": 11, "trua": 12, "chieu": 17, "toi": 21, "dem": 22}
WEEKDAY_WORDS = {"hai": 0, "ba": 1, "tu": 2, "nam": 3, "sau": 4, "bay": 5}
URGENT_WORDS = ("gấp", "asap", "khẩn", "ngay lập tức", "càng sớm càng tốt")
NAME_PREFIX = r"(?<!anh )(?<!chi )(?<!em )(?<!ban )(?<!c )(?<!a )(?<!e )(?<!@)"

B = r"(?<![a-z0-9])"   # biên trái của một từ
E = r"(?![a-z0-9])"    # biên phải của một từ


@dataclass
class Deadline:
    when: datetime | None
    text: str
    inferred_time: bool = False
    urgent: bool = False


class _Scanner:
    """Tìm lần lượt từng loại cụm; cụm đã dùng bị xóa khỏi chuỗi để không bị đọc hai lần."""

    def __init__(self, text):
        self.text = text
        self.found = []

    def take(self, pattern):
        match = re.search(pattern, self.text)
        if match:
            self.found.append(match.group(0).strip())
            start, end = match.span()
            self.text = self.text[:start] + " " * (end - start) + self.text[end:]
        return match


def _end_of_month(d):
    return date(d.year, d.month, calendar.monthrange(d.year, d.month)[1])


# "dời/hoãn/move ... sang thứ 4", "họp thay t6": mốc giờ của lịch được dời, không phải hạn chót
_TIME_START = r"(?:thu|t[2-7]|tuan|ngay|mai|dau|cuoi|chu nhat|cn|hom|sang|chieu|toi|\d)"
_RESCHEDULE_RE = re.compile(
    B + r"(?:doi|hoan|lui|move|chuyen)\s+(?:[^.,;!?\n]{0,40}?\s)?(?:sang|qua|wa|vao|to)\s+"
    + _TIME_START + r"[^.,;!?\n]*"
    + r"|" + B + r"thay\s+(?:cho\s+)?(?:thu\s*\w+|t[2-7]|chu nhat|cn)" + E)


def _blank(match):
    return " " * len(match.group(0))


def parse_deadline(text, ref):
    # "tới" (đến/sắp tới) và "tối" (buổi tối) trùng nhau khi bỏ dấu: đổi "tới" thành "đến" trước
    text = re.sub(r"(?i)(?<!\w)tới(?!\w)", "đến", text or "")
    folded = _RESCHEDULE_RE.sub(_blank, strip_accents(text))
    s = _Scanner(folded)
    urgent = any(word in (text or "").lower() for word in URGENT_WORDS)

    day = None          # date
    hour = minute = None
    exact = None        # datetime tuyệt đối (vd "3 tiếng nữa")
    week_shift = 0

    # 1. Khoảng tương đối: "3 tiếng nữa", "2 ngày nữa", "trong 2 ngày"
    m = s.take(B + r"(?:(?:trong|cho)\s+)?(\d{1,3})\s*(ngay|tieng|gio|phut|tuan)\s*(?:nua|toi|den)?" + E)
    if m and m.group(0).strip().startswith("cho") and re.search(r"(nua|toi|den)\s*$", m.group(0)):
        s.found.pop()  # "lập sprint cho 2 tuần tới": thời lượng, không phải hạn
    elif m and (m.group(0).strip().startswith("trong") or re.search(r"(nua|toi|den)\s*$", m.group(0))):
        n, unit = int(m.group(1)), m.group(2)
        if unit in ("tieng", "gio"):
            exact = ref + timedelta(hours=n)
        elif unit == "phut":
            exact = ref + timedelta(minutes=n)
        elif unit == "ngay":
            day = ref.date() + timedelta(days=n)
        else:
            day = ref.date() + timedelta(weeks=n)
    elif m:  # không phải khoảng tương đối: trả lại chuỗi
        s.found.pop()
        s.text = folded
        m = None

    # 2. Ngày tuyệt đối: "05/01/2027", "5/1", "5 thang 1", "ngay 15"
    if day is None and exact is None:
        m = s.take(r"(?<![\d.])(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?(?![\d/])")
        if not m:
            m = s.take(B + r"(\d{1,2})\s+thang\s+(\d{1,2})(?:\s+nam\s+(\d{4}))?" + E)
        if m:
            d_, mo = int(m.group(1)), int(m.group(2))
            year = int(m.group(3)) if m.group(3) else ref.year
            if year < 100:
                year += 2000
            try:
                day = date(year, mo, d_)
                if not m.group(3) and day < ref.date() - timedelta(days=30):
                    day = date(year + 1, mo, d_)
            except ValueError:
                day = None
        else:
            m = s.take(B + r"ngay\s+(\d{1,2})" + E)
            if m and 1 <= int(m.group(1)) <= 31:
                try:
                    day = ref.date().replace(day=int(m.group(1)))
                    if day < ref.date():
                        nxt = _end_of_month(ref.date()) + timedelta(days=1)
                        day = nxt.replace(day=int(m.group(1)))
                except ValueError:
                    day = None

    # 3. Tuần sau / tuần tới
    if s.take(B + r"tuan\s+(?:sau|toi|den)" + E):
        week_shift = 1

    # 4. Ngày tương đối bằng chữ
    if day is None and exact is None:
        if s.take(B + r"(?:hom nay|trong ngay|(?:sang|trua|chieu|toi|dem)\s+nay)" + E):
            day = ref.date()
            # giữ lại từ chỉ buổi để bước 6 đọc
            for p in PERIOD_DEFAULT_HOUR:
                if re.search(B + p + r"\s+nay", folded):
                    s.text += f" {p}"
        elif s.take(B + r"(?:ngay kia|ngay mot)" + E):
            day = ref.date() + timedelta(days=2)
        elif s.take(B + r"(?:ngay\s+)?" + NAME_PREFIX + r"mai" + E):
            day = ref.date() + timedelta(days=1)
        elif s.take(B + r"cuoi\s+thang" + E):
            day = _end_of_month(ref.date())
        elif s.take(B + r"cuoi\s+tuan" + E):
            day = _weekday_date(ref, 4, week_shift, allow_today=True)
        elif s.take(B + r"dau\s+tuan" + E):
            day = _weekday_date(ref, 0, max(week_shift, 1), allow_today=False)
        else:
            target = None
            m = s.take(B + r"(?:thu\s*|t)([2-7])" + E)
            if m:
                target = int(m.group(1)) - 2
            else:
                m = s.take(B + r"thu\s+(hai|ba|tu|nam|sau|bay)" + E)
                if m:
                    target = WEEKDAY_WORDS[m.group(1)]
                elif s.take(B + r"(?:chu\s+nhat|cn)" + E):
                    target = 6
            if target is not None:
                day = _weekday_date(ref, target, week_shift, allow_today=True)
            elif s.take(B + r"(?:(?:trong\s+)?tuan\s+nay|trong\s+tuan)" + E):
                day = _weekday_date(ref, 4, week_shift, allow_today=True)

    # 5. Giờ: "17h", "17h30", "9g", "10 gio", "17:30"
    if exact is None:
        m = s.take(r"(?<![\d.,/:])(\d{1,2})\s*(?:h|g|gio)\s*(\d{1,2})?\s*(?:p|phut)?" + E)
        if not m:
            m = s.take(r"(?<![\d.,/:])(\d{1,2}):(\d{2})(?![\d:])")
        if m and int(m.group(1)) <= 23 and int(m.group(2) or 0) <= 59:
            hour, minute = int(m.group(1)), int(m.group(2) or 0)
        elif m:
            s.found.pop()

    # 6. Buổi trong ngày
    period = None
    m = s.take(B + r"(sang|trua|chieu|toi|dem)" + E)
    if m:
        period = m.group(1)
        if hour is not None and period in ("chieu", "toi", "dem") and hour < 12:
            hour += 12
        elif hour is not None and period == "trua" and hour < 6:
            hour += 12

    if exact is not None:
        return Deadline(exact, " ".join(s.found), inferred_time=False, urgent=urgent)
    if day is None and hour is None and period is None:
        return Deadline(None, "", urgent=True) if urgent else None
    if day is None and hour is None:
        # chỉ có "chiều"/"tối" mà không có ngày: quá mơ hồ để làm deadline
        return Deadline(None, "", urgent=True) if urgent else None

    inferred = hour is None
    if hour is None:
        hour, minute = PERIOD_DEFAULT_HOUR.get(period, DEFAULT_HOUR), 0
    if day is None:
        day = ref.date()
        if datetime.combine(day, time(hour, minute), ref.tzinfo) <= ref:
            day += timedelta(days=1)
    when = datetime.combine(day, time(hour, minute), ref.tzinfo)
    if inferred and day == ref.date() and when <= ref:
        # "hôm nay" nói lúc 21h: giờ mặc định đã qua, lấy cuối ngày
        when = datetime.combine(day, time(23, 59), ref.tzinfo)
    return Deadline(when, " ".join(s.found), inferred_time=inferred, urgent=urgent)


def _weekday_date(ref, target, week_shift, allow_today):
    today = ref.date()
    if week_shift:
        monday_next = today - timedelta(days=today.weekday()) + timedelta(weeks=week_shift)
        return monday_next + timedelta(days=target)
    delta = (target - today.weekday()) % 7
    if delta == 0 and not allow_today:
        delta = 7
    return today + timedelta(days=delta)
