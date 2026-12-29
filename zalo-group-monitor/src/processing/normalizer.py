import hashlib
import unicodedata
from datetime import datetime
from zoneinfo import ZoneInfo

def strip_accents(text: str) -> str:
    normalized = unicodedata.normalize("NFD", text)
    without_marks = "".join(c for c in normalized if unicodedata.category(c) != "Mn")
    folded = unicodedata.normalize("NFC", without_marks).lower()
    return folded.translate(str.maketrans({"đ": "d", "ð": "d"}))

def normalize_timestamp(value, tz_name="Asia/Ho_Chi_Minh"):
    if isinstance(value, datetime):
        dt = value
    elif value is None:
        raise ValueError("timestamp is required")
    else:
        text = str(value).strip()
        if text.isdigit():
            dt = datetime.fromtimestamp(int(text) if int(text) < 10_000_000_000 else int(text) / 1000)
        else:
            try:
                dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
            except ValueError:
                from dateutil import parser
                dt = parser.parse(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=ZoneInfo(tz_name))
    else:
        dt = dt.astimezone(ZoneInfo(tz_name))
    return dt.isoformat()

def content_hash(group_name, sender, content, timestamp):
    payload = f"{group_name}|{sender}|{content}|{timestamp}".strip()
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
