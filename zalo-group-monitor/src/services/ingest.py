"""Nhận tin từ tiện ích trình duyệt: chuẩn hóa thời gian, lưu, trích task và tài nguyên."""
import json
import re
from difflib import SequenceMatcher
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from config import TZ_NAME
from ..processing.normalizer import content_hash, strip_accents
from ..processing.resource_extractor import extract_resources
from ..ai.task_reviewer import adjust_task
from ..processing.task_extractor import extract_task

TZ = ZoneInfo(TZ_NAME)
WEEKDAYS = {"thu hai": 0, "thu ba": 1, "thu tu": 2, "thu nam": 3, "thu sau": 4, "thu bay": 5, "chu nhat": 6}


def parse_zalo_time(date_text, time_text, now, ts_ms=None):
    """Zalo Web hiện giờ dạng '14:05' và vạch ngày 'Hôm nay' / 'Hôm qua' / 'Thứ Sáu' / '25/12/2026'."""
    if ts_ms:
        return datetime.fromtimestamp(int(ts_ms) / 1000, TZ)
    now = now.astimezone(TZ)
    text = strip_accents(f"{date_text or ''} {time_text or ''}")
    day = None
    m = re.search(r"(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?", text)
    if m:
        year = int(m.group(3)) if m.group(3) else now.year
        year = year + 2000 if year < 100 else year
        try:
            day = datetime(year, int(m.group(2)), int(m.group(1)), tzinfo=TZ).date()
            if not m.group(3) and day > now.date():
                day = day.replace(year=year - 1)
        except ValueError:
            day = None
    elif "hom qua" in text:
        day = now.date() - timedelta(days=1)
    elif "hom nay" in text:
        day = now.date()
    else:
        for word, weekday in WEEKDAYS.items():
            if word in text:
                delta = (now.weekday() - weekday) % 7 or 7
                day = now.date() - timedelta(days=delta)
                break
    t = re.search(r"(?<!\d)(\d{1,2}):(\d{2})(?!\d)", text)
    if day is None and t is None:
        return now
    day = day or now.date()
    hour, minute = (int(t.group(1)), int(t.group(2))) if t else (0, 0)
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=TZ)


def group_participants(conn, group):
    """Tên mọi người từng gửi tin hoặc được tag trong nhóm — để gộp 'Sơn' với 'Son Pham'."""
    names = {r[0] for r in conn.execute(
        "SELECT DISTINCT sender_name FROM messages WHERE group_name=? AND sender_name NOT IN ('', 'Unknown')", (group,))}
    for (mentions,) in conn.execute("SELECT mentions FROM messages WHERE group_name=? AND mentions IS NOT NULL", (group,)):
        names.update(n for n in json.loads(mentions or "[]") if n and n != "All")
    return sorted(names)


GENERIC_TITLES = {"google drive", "google docs", "google sheets", "google slides", "google forms", "google",
                  "sign in", "đăng nhập", "figma", "canva", "notion", "youtube", "zalo", "facebook", "untitled"}


def good_preview_title(title):
    t = (title or "").strip()
    return len(t) >= 3 and t.lower().removesuffix(" - google drive").strip() not in GENERIC_TITLES


def extract_for_message(repo, tracker, message_id, me, resources=True):
    """Chạy nhận diện task + tài nguyên cho một tin đã lưu (dùng cả khi nhận diện lại).
    Kết quả AI đã lưu cho tin này (nếu có) được áp lên kết quả của luật."""
    row = dict(repo.conn.execute("SELECT * FROM messages WHERE id=?", (message_id,)).fetchone())
    mentions = json.loads(row.get("mentions") or "[]")
    links = json.loads(row.get("links") or "[]")
    attachments = json.loads(row.get("attachments") or "[]")
    found = {"task": 0, "resources": 0}
    text = row["message_content"] if not row["message_content"].startswith("[đính kèm]") else ""
    participants = group_participants(repo.conn, row["group_name"])
    task = extract_task({"message_content": text, "sender_name": row["sender_name"], "is_self": bool(row["is_self"]),
                         "mentions": mentions, "group_name": row["group_name"], "timestamp": row["timestamp"]},
                        me, participants=participants)
    task = adjust_task(repo.conn, row, task, me, participants)
    if task:
        tracker.insert_task(message_id, task)
        found["task"] = 1
    if not resources:
        return found
    link_title = (row.get("link_title") or "").strip()
    used_preview = False
    for res in extract_resources(text, links=links, attachments=attachments):
        preview = bool(not used_preview and res["url"] and not res["key"].startswith("file:")
                       and good_preview_title(link_title))
        if preview:
            res = {**res, "title": link_title[:120]}
            used_preview = True
        tracker.add_resource_sighting(message_id, res, row["sender_name"], row["group_name"], row["timestamp"],
                                      preview_title=preview)
        found["resources"] += 1
    return found


def _same_message(old, new, mentions=()):
    """Bản cũ (có thể thiếu @tag, thiếu đoạn link) có phải cùng tin với bản mới không."""
    a, b = _squash(old, mentions, drop_links=True), _squash(new, mentions, drop_links=True)
    if not a or not b:
        return False
    if a == b or (len(a) >= 6 and a in b):
        return True
    return min(len(a), len(b)) >= 20 and SequenceMatcher(None, a, b, autojunk=False).ratio() >= 0.9


def _squash(text, mentions=(), drop_links=False):
    for name in sorted(mentions, key=len, reverse=True):
        text = text.replace("@" + name, " ")
    if drop_links:
        text = re.sub(r"https?://\S+", " ", text)
    return re.sub(r"\s+", "", text)


_WS = str.maketrans({"\xa0": " ", "\u202f": " ", "\u2007": " ", "\u200b": "", "\ufeff": ""})


def clean_text(text):
    """Bỏ dấu cách đặc biệt (NBSP…) mà Zalo Web chèn vào tên — nếu không, một người thành hai tên."""
    return (text or "").translate(_WS)


def clean_name(text):
    return re.sub(r"\s+", " ", clean_text(text)).strip()


def _find_legacy(conn, group, sender, ts, content, mentions):
    """Tin lưu từ bản tiện ích cũ (chưa đọc được mã tin, có thể sai giờ/ngày, chat 1-1 thì người gửi 'Unknown'):
    cùng nhóm, cùng người gửi (hoặc 'Unknown'), cùng nội dung sau khi bỏ @tag. Nhiều bản khớp → lấy bản gần giờ nhất."""
    target = datetime.fromisoformat(ts)
    best = None
    for row in conn.execute("""SELECT id, message_content, timestamp FROM messages WHERE zalo_msg_id IS NULL
                               AND group_name=? AND (sender_name=? OR sender_name IN ('Unknown', ''))""",
                            (group, sender)):
        if _same_message(row[1], content, mentions):
            gap = abs((datetime.fromisoformat(row[2]) - target).total_seconds())
            if best is None or gap < best[0]:
                best = (gap, row[0])
    return best[1] if best else None


def _normalise_stored_names(conn):
    """Sửa dữ liệu đã lưu có NBSP (từ trước khi chuẩn hóa)."""
    nb = "char(160)"
    for table, cols in {"messages": ["sender_name", "group_name", "message_content", "mentions"],
                        "tasks": ["assigner", "assignees", "group_name", "title"],
                        "resources": ["first_sender", "first_group", "title"],
                        "resource_sightings": ["group_name"]}.items():
        for col in cols:
            conn.execute(f"UPDATE {table} SET {col}=replace({col}, {nb}, ' ') WHERE instr({col}, {nb}) > 0")
    for gid, name in conn.execute("SELECT id, group_name FROM groups WHERE instr(group_name, char(160)) > 0").fetchall():
        clean = clean_name(name)
        existing = conn.execute("SELECT id FROM groups WHERE group_name=?", (clean,)).fetchone()
        if existing:
            conn.execute("UPDATE messages SET group_id=? WHERE group_id=?", (existing[0], gid))
            conn.execute("DELETE FROM groups WHERE id=?", (gid,))
        else:
            conn.execute("UPDATE groups SET group_name=? WHERE id=?", (clean, gid))


def merge_legacy_duplicates(repo):
    """Xóa bản cũ (không mã) của những tin đã có bản mới (có mã). Trả về số bản đã gộp."""
    conn = repo.conn
    _normalise_stored_names(conn)
    merged = 0
    legacy = conn.execute("""SELECT id, group_name, sender_name, message_content, timestamp FROM messages
                             WHERE zalo_msg_id IS NULL""").fetchall()
    for lid, group, sender, content, ts in legacy:
        best = None
        for nid, ncontent, nts, nmentions in conn.execute(
                """SELECT id, message_content, timestamp, mentions FROM messages WHERE zalo_msg_id IS NOT NULL
                   AND group_name=? AND (sender_name=? OR ?='Unknown')""", (group, sender, sender)):
            if _same_message(content, ncontent, json.loads(nmentions or "[]")):
                gap = abs((datetime.fromisoformat(nts) - datetime.fromisoformat(ts)).total_seconds())
                if best is None or gap < best[0]:
                    best = (gap, nid)
        if not best:
            continue
        nid = best[1]
        for (rid,) in conn.execute("SELECT resource_id FROM resource_sightings WHERE message_id=?", (lid,)).fetchall():
            if conn.execute("SELECT 1 FROM resource_sightings WHERE message_id=? AND resource_id=?", (nid, rid)).fetchone():
                conn.execute("UPDATE resources SET mention_count=MAX(mention_count-1, 0) WHERE id=?", (rid,))
            else:
                conn.execute("UPDATE resource_sightings SET message_id=? WHERE message_id=? AND resource_id=?",
                             (nid, lid, rid))
        touched = conn.execute("SELECT id FROM tasks WHERE message_id=? AND (status!='open' OR created_at!=updated_at)",
                               (lid,)).fetchone()
        if touched:  # giữ task bạn đã chỉnh: chuyển sang bản mới
            conn.execute("DELETE FROM tasks WHERE message_id=?", (nid,))
            conn.execute("UPDATE tasks SET message_id=? WHERE id=?", (nid, touched[0]))
        conn.execute("DELETE FROM messages WHERE id=?", (lid,))
        merged += 1
    conn.commit()
    return merged


def _has_explicit_date(raw):
    return bool(raw.get("ts_ms")) or bool(re.search(r"\d{1,2}/\d{1,2}/\d{4}", raw.get("date_text") or ""))


def _correct_known(repo, tracker, me, known, ts, sender, raw):
    """Tin đã có (cùng mã) nhưng bản cũ đọc sai ngày/giờ hoặc người gửi 'Unknown': sửa lại và nhận diện lại task."""
    message_id, old_ts, old_sender = known
    fix = {}
    if _has_explicit_date(raw) and abs((datetime.fromisoformat(old_ts) - datetime.fromisoformat(ts)).total_seconds()) >= 60:
        fix["timestamp"] = ts
    if old_sender in ("Unknown", "") and sender not in ("Unknown", ""):
        fix["sender_name"] = sender
    if not fix:
        return False
    repo.conn.execute(f"UPDATE messages SET {', '.join(f'{k}=?' for k in fix)} WHERE id=?", (*fix.values(), message_id))
    untouched = repo.conn.execute("DELETE FROM tasks WHERE message_id=? AND status='open' AND created_at=updated_at",
                                  (message_id,)).rowcount
    if untouched or not repo.conn.execute("SELECT 1 FROM tasks WHERE message_id=?", (message_id,)).fetchone():
        extract_for_message(repo, tracker, message_id, me)
    repo.conn.execute("""UPDATE resources SET
        first_seen=(SELECT MIN(m.timestamp) FROM resource_sightings s JOIN messages m ON m.id=s.message_id
                    WHERE s.resource_id=resources.id),
        last_seen=(SELECT MAX(m.timestamp) FROM resource_sightings s JOIN messages m ON m.id=s.message_id
                   WHERE s.resource_id=resources.id)
        WHERE id IN (SELECT resource_id FROM resource_sightings WHERE message_id=?)""", (message_id,))
    return True


def ingest_messages(repo, tracker, raws, now=None):
    now = now or datetime.now(TZ)
    me = tracker.identity()
    stats = {"received": len(raws), "new": 0, "upgraded": 0, "corrected": 0, "tasks": 0, "resources": 0}
    for raw in raws:
        raw = {**raw, "content": clean_text(raw.get("content")), "sender_name": clean_name(raw.get("sender_name")),
               "thread_name": clean_name(raw.get("thread_name")), "thread_id": clean_name(raw.get("thread_id")),
               "link_title": clean_name(raw.get("link_title")),
               "mentions": [clean_name(m) for m in (raw.get("mentions") or []) if clean_name(m)],
               "attachments": [{**a, "name": clean_name(a.get("name"))} for a in (raw.get("attachments") or [])]}
        content = (raw.get("content") or "").strip()
        attachments = raw.get("attachments") or []
        links = raw.get("links") or []
        if not content and attachments:
            content = "[đính kèm] " + ", ".join(a.get("name", "") for a in attachments)
        if not content and links:
            content = " ".join(links)
        if not content:
            continue
        group = (raw.get("thread_name") or "Không rõ").strip()
        thread_id = raw.get("thread_id") or group
        is_self = bool(raw.get("is_self"))
        sender = me.display_name if is_self else ((raw.get("sender_name") or "").strip() or "Unknown")
        ts = parse_zalo_time(raw.get("date_text"), raw.get("time_text"), now, raw.get("ts_ms")).isoformat()
        zalo_id = raw.get("zalo_msg_id")
        mentions_json = json.dumps(raw.get("mentions") or [], ensure_ascii=False)
        links_json = json.dumps(links, ensure_ascii=False)
        attachments_json = json.dumps(attachments, ensure_ascii=False)

        if zalo_id:
            known = repo.conn.execute("""SELECT id, timestamp, sender_name FROM messages WHERE zalo_msg_id=?
                                         AND (thread_id=? OR group_name=?)""", (zalo_id, thread_id, group)).fetchone()
            if known:
                if _correct_known(repo, tracker, me, known, ts, sender, raw):
                    stats["corrected"] += 1
                continue
            legacy_id = _find_legacy(repo.conn, group, sender, ts, content, raw.get("mentions") or [])
            if legacy_id:
                repo.conn.execute("""UPDATE messages SET zalo_msg_id=?, thread_id=?, message_content=?, mentions=?,
                    links=?, attachments=?, is_self=?, content_hash=?, link_title=?, sender_name=?, timestamp=?
                    WHERE id=?""",
                                  (zalo_id, thread_id, content, mentions_json, links_json, attachments_json,
                                   int(is_self), content_hash(thread_id, zalo_id, "", ""),
                                   (raw.get("link_title") or "").strip() or None, sender, ts, legacy_id))
                untouched = repo.conn.execute("""DELETE FROM tasks WHERE message_id=? AND status='open'
                    AND created_at=updated_at""", (legacy_id,)).rowcount
                has_task = repo.conn.execute("SELECT 1 FROM tasks WHERE message_id=?", (legacy_id,)).fetchone()
                if untouched or not has_task:
                    found = extract_for_message(repo, tracker, legacy_id, me)
                    stats["tasks"] += found["task"]
                    stats["resources"] += found["resources"]
                stats["upgraded"] += 1
                continue
        h = content_hash(group, sender, content, ts) if not zalo_id else content_hash(thread_id, zalo_id, "", "")
        if repo.conn.execute("SELECT 1 FROM messages WHERE content_hash=?", (h,)).fetchone():
            continue

        group_id = repo.upsert_group(group)
        cur = repo.conn.execute("""INSERT INTO messages(group_id,group_name,sender_id,sender_name,message_content,message_type,
            timestamp,source_file,content_hash,created_at,zalo_msg_id,thread_id,is_self,mentions,links,attachments,link_title)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                                (group_id, group, raw.get("sender_id"), sender, content, raw.get("message_type", "text"),
                                 ts, "zalo-web", h, datetime.now(timezone.utc).isoformat(), zalo_id, thread_id,
                                 int(is_self), mentions_json, links_json, attachments_json,
                                 (raw.get("link_title") or "").strip() or None))
        message_id = cur.lastrowid
        stats["new"] += 1
        repo._match_message(message_id, content)
        found = extract_for_message(repo, tracker, message_id, me)
        stats["tasks"] += found["task"]
        stats["resources"] += found["resources"]
    repo.conn.commit()
    if stats["new"] and repo.conn.execute("SELECT 1 FROM messages WHERE zalo_msg_id IS NULL LIMIT 1").fetchone():
        stats["merged"] = merge_legacy_duplicates(repo)
    return stats
