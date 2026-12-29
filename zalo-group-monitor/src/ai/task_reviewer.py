"""Cho AI (Gemini, chạy trên máy chủ) xem lại những tin mà luật nhận diện không chắc.

Luật vẫn chạy trước và là nguồn chính. AI chỉ xem: tin luật đã coi là task (để loại nhầm, sửa người nhận/hạn)
và tin có tên/@tag/mốc thời gian mà luật bỏ qua. Kết quả AI được lưu trong bảng ai_reviews và áp lại mỗi khi
tin được nhận diện lại, nên "Nhận diện lại" hay sửa ngày tin không làm mất kết quả AI.
"""
import json
import logging
import time
from datetime import datetime, timedelta

from ..processing.deadline_parser import parse_deadline
from ..processing.task_extractor import _contains_word, _fold, _has_cue, canonical_name, match_me

log = logging.getLogger("zgm.ai")

AI_DEFAULTS = {
    "ai_enabled": False,
    "ai_model": "",
    "ai_daily_limit": 20,        # số lần gọi Gemini tối đa mỗi ngày (mỗi lần xem ~15 tin)
    "ai_lookback_days": 14,      # chỉ xem tin trong N ngày gần nhất
    "ai_exclude_groups": [],     # cuộc trò chuyện không gửi lên AI
}
BATCH_SIZE = 15
CONTEXT_BEFORE = 3
MAX_CHARS = 600
PAUSE_BETWEEN_CALLS = 6          # giây — gói miễn phí giới hạn số lần gọi mỗi phút

RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "properties": {"items": {"type": "ARRAY", "items": {
        "type": "OBJECT",
        "properties": {
            "id": {"type": "INTEGER"},
            "is_task": {"type": "BOOLEAN"},
            "assigner": {"type": "STRING"},
            "assignees": {"type": "ARRAY", "items": {"type": "STRING"}},
            "title": {"type": "STRING"},
            "deadline_text": {"type": "STRING"},
            "reason": {"type": "STRING"},
        },
        "required": ["id", "is_task", "assigner", "assignees", "title", "deadline_text"],
    }}},
    "required": ["items"],
}


def system_prompt(me):
    aliases = ", ".join(dict.fromkeys([me.display_name, *me.strong_aliases, *me.weak_aliases]))
    return f"""Bạn đọc tin nhắn Zalo công việc của một nhóm phần mềm Việt Nam (tiếng Việt lẫn tiếng Anh, văn nói miền Nam).
Người dùng là "{me.display_name}" (có thể được gọi: {aliases}).

Với MỖI tin có nhãn [#id], quyết định đó có phải là GIAO VIỆC / NHỜ VIỆC không: một người yêu cầu một hoặc nhiều
người làm một việc cụ thể (làm, sửa, gửi, review, kiểm tra, chuẩn bị, tham gia họp có yêu cầu…).
KHÔNG phải task: báo cáo trạng thái (đã xong, đang làm, Did/Doing), cảm ơn, chào, trả lời "dạ/ok/vâng" không kèm yêu cầu mới,
câu hỏi chỉ để hỏi thông tin, thông báo không yêu cầu ai làm gì, cc/FYI, tự nhận việc về mình ("để em làm") trừ khi có hạn rõ.
Các dòng [ngữ cảnh] chỉ để hiểu cuộc trò chuyện, KHÔNG trả kết quả cho chúng.

Trả về cho từng [#id]:
- is_task: true/false.
- assigner: người giao (thường là người gửi; nếu tin nói "anh X nhờ em…" thì là X).
- assignees: những người phải làm, viết đúng tên như trong tin/danh bạ; tag @All hoặc "mọi người/cả team" → "All";
  nếu việc giao cho người dùng thì ghi "{me.display_name}". Rỗng nếu không phải task.
- title: tóm tắt việc cần làm, tiếng Việt, ≤ 80 ký tự, giữ tên riêng/thuật ngữ.
- deadline_text: CHÉP NGUYÊN VĂN cụm chỉ thời hạn trong tin (vd "trước 17h thứ 6", "mai", "cuối tuần"); rỗng nếu không có.
- reason: lý do ngắn (≤ 15 từ)."""


# ---- chọn tin cần xem -----------------------------------------------------
_COMMON_TOKENS = {"anh", "chi", "em", "ban", "team", "nhom", "cong", "ty", "admin", "user", "the", "van", "thi"}


def _names_for(conn, group, me):
    from ..services.ingest import group_participants
    names = set()
    for p in group_participants(conn, group):
        names.add(_fold(p))
        names.update(t for t in _fold(p).split() if len(t) >= 3 and t not in _COMMON_TOKENS)
    names.update(_fold(a) for a in [me.display_name, *me.strong_aliases, *me.weak_aliases])
    return names


def _worth_asking(row, names):
    text = row["message_content"] or ""
    if text.startswith("[đính kèm]") or len(text.strip()) < 12:
        return False
    if json.loads(row["mentions"] or "[]") or "@" in text:
        return True
    folded = _fold(text)
    if any(_contains_word(folded, n) for n in names if n):
        return True
    # chỉ có mốc thời gian ("hôm nay", "mai") thì phải kèm từ chỉ hành động mới đáng hỏi
    ref = datetime.fromisoformat(row["timestamp"])
    if not _has_cue(text):
        return False
    found = parse_deadline(text, ref)
    return bool(found and found.when)


def candidates(conn, me, settings, now, limit):
    """Id các tin chưa được AI xem, mới nhất trước."""
    since = (now - timedelta(days=int(settings["ai_lookback_days"]))).isoformat()
    excluded = set(settings["ai_exclude_groups"] or [])
    rows = conn.execute("""SELECT m.*, t.id AS task_id, t.status AS task_status,
                                  (t.created_at = t.updated_at) AS untouched
                           FROM messages m LEFT JOIN ai_reviews r ON r.message_id = m.id
                           LEFT JOIN tasks t ON t.message_id = m.id
                           WHERE r.message_id IS NULL AND m.timestamp >= ?
                           ORDER BY m.timestamp DESC""", (since,)).fetchall()
    names_by_group, picked = {}, []
    for row in rows:
        if row["group_name"] in excluded:
            continue
        if row["task_id"] is not None:
            if row["task_status"] == "open" and row["untouched"]:
                picked.append(row["id"])     # luật coi là task → kiểm tra lại
        else:
            if row["group_name"] not in names_by_group:
                names_by_group[row["group_name"]] = _names_for(conn, row["group_name"], me)
            if _worth_asking(row, names_by_group[row["group_name"]]):
                picked.append(row["id"])     # luật bỏ qua nhưng có dấu hiệu giao việc
        if len(picked) >= limit:
            break
    return picked


# ---- dựng nội dung gửi AI --------------------------------------------------
def _line(row, me, label):
    who = row["sender_name"] + (" (chính người dùng)" if row["is_self"] else "")
    ts = datetime.fromisoformat(row["timestamp"]).strftime("%a %d/%m/%Y %H:%M")
    text = (row["message_content"] or "").replace("\n", " ⏎ ")
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS] + "…"
    mentions = json.loads(row["mentions"] or "[]")
    tag = f" (tag: {', '.join('@' + m for m in mentions)})" if mentions else ""
    return f"{label} {ts} — {who}{tag}: {text}"


def build_prompt(conn, ids, me):
    rows = [conn.execute("SELECT * FROM messages WHERE id=?", (i,)).fetchone() for i in ids]
    rows = sorted((r for r in rows if r), key=lambda r: (r["group_name"], r["timestamp"]))
    wanted = {r["id"] for r in rows}
    out, current, shown = [], None, set()
    for r in rows:
        if r["group_name"] != current:
            current = r["group_name"]
            out.append(f"\n## Cuộc trò chuyện: {current}")
        context = conn.execute("""SELECT * FROM messages WHERE group_name=? AND timestamp<=? AND id!=?
                                  ORDER BY timestamp DESC, id DESC LIMIT ?""",
                               (r["group_name"], r["timestamp"], r["id"], CONTEXT_BEFORE)).fetchall()
        for c in reversed(context):
            if c["id"] not in shown and c["id"] not in wanted:
                out.append(_line(c, me, "[ngữ cảnh]"))
                shown.add(c["id"])
        out.append(_line(r, me, f"[#{r['id']}]"))
        shown.add(r["id"])
    return "Hôm nay: " + datetime.now().strftime("%a %d/%m/%Y") + "\n" + "\n".join(out)


# ---- áp kết quả AI ----------------------------------------------------------
def _norm_person(name, me, participants):
    n = (name or "").strip().lstrip("@").strip()
    if not n:
        return ""
    if _fold(n) in ("all", "tat ca", "moi nguoi", "ca team", "everyone"):
        return "All"
    if match_me(n, me):
        return me.display_name
    return canonical_name(n, participants)


def task_from_verdict(row, verdict, me, participants, rule_task=None):
    assignees = list(dict.fromkeys(p for p in (_norm_person(a, me, participants)
                                               for a in verdict.get("assignees") or []) if p))
    if not assignees:
        return rule_task
    assigner = _norm_person(verdict.get("assigner"), me, participants) or row["sender_name"]
    if row["is_self"] and not verdict.get("assigner"):
        assigner = me.display_name
    i_am_assignee = me.display_name in assignees or "All" in assignees
    i_am_assigner = match_me(assigner, me) == "strong" or (row["is_self"] and assigner == me.display_name)
    kind = "delegated" if i_am_assigner and not i_am_assignee else "mine" if i_am_assignee else "other"

    deadline = None
    if verdict.get("deadline_text"):
        deadline = parse_deadline(verdict["deadline_text"], datetime.fromisoformat(row["timestamp"]))
    if deadline and deadline.when:
        when, text, inferred, urgent = (deadline.when.isoformat(), deadline.text or verdict["deadline_text"],
                                        deadline.inferred_time, deadline.urgent)
    elif rule_task and rule_task.get("deadline"):
        when, text, inferred, urgent = (rule_task["deadline"], rule_task["deadline_text"],
                                        rule_task["deadline_inferred"], rule_task["urgent"])
    else:
        when, text, inferred, urgent = None, verdict.get("deadline_text") or "", False, False
    if rule_task and rule_task.get("urgent"):
        urgent = True
    return {
        "title": (verdict.get("title") or "").strip()[:200] or (rule_task or {}).get("title")
        or (row["message_content"] or "")[:200],
        "assigner": assigner,
        "assignees": assignees,
        "kind": kind,
        "involves_me": kind != "other",
        "needs_confirm": False,
        "deadline": when,
        "deadline_text": text,
        "deadline_inferred": bool(inferred),
        "urgent": bool(urgent),
        "group_name": row["group_name"],
        "source": "ai",
        "ai_note": (verdict.get("reason") or "").strip()[:200] or None,
    }


def adjust_task(conn, row, rule_task, me, participants):
    """Kết hợp kết quả luật với kết quả AI đã lưu (nếu có) → task cuối cùng hoặc None."""
    review = conn.execute("SELECT is_task, verdict, user_override FROM ai_reviews WHERE message_id=?",
                          (row["id"],)).fetchone()
    if review is None:
        return rule_task
    if review["user_override"] == "skip":
        return rule_task
    verdict = json.loads(review["verdict"])
    if review["user_override"] == "task":
        if rule_task:
            return {**rule_task, "source": "user"}
        t = task_from_verdict(row, {**verdict, "assignees": verdict.get("assignees") or [me.display_name]},
                              me, participants)
        return {**t, "source": "user"} if t else None
    if not review["is_task"]:
        return None
    return task_from_verdict(row, verdict, me, participants, rule_task)


def store_verdicts(conn, verdicts, model, now):
    for v in verdicts:
        conn.execute("""INSERT INTO ai_reviews(message_id, reviewed_at, model, is_task, verdict) VALUES(?,?,?,?,?)
                        ON CONFLICT(message_id) DO UPDATE SET reviewed_at=excluded.reviewed_at, model=excluded.model,
                        is_task=excluded.is_task, verdict=excluded.verdict""",
                     (v["id"], now.isoformat(), model, int(bool(v.get("is_task"))), json.dumps(v, ensure_ascii=False)))


def reapply(repo, tracker, message_id, me):
    """Tạo lại task (chưa bị bạn chỉnh) cho một tin sau khi có kết quả AI mới."""
    from ..services.ingest import extract_for_message
    touched = repo.conn.execute("SELECT 1 FROM tasks WHERE message_id=? AND (status!='open' OR created_at!=updated_at)",
                                (message_id,)).fetchone()
    if touched:
        return
    repo.conn.execute("DELETE FROM tasks WHERE message_id=?", (message_id,))
    extract_for_message(repo, tracker, message_id, me, resources=False)


def set_override(repo, tracker, message_id, me, value="task"):
    """Bạn bảo 'đây là task' cho tin AI đã loại."""
    repo.conn.execute("UPDATE ai_reviews SET user_override=? WHERE message_id=?", (value, message_id))
    reapply(repo, tracker, message_id, me)
    row = repo.conn.execute("SELECT id FROM tasks WHERE message_id=?", (message_id,)).fetchone()
    if row:
        tracker.update_task(row[0], status="open")   # đánh dấu "đã chỉnh" để nhận diện lại không xóa
    repo.conn.commit()


def rejected(conn, limit=200):
    """Tin luật có thể đã coi là task nhưng AI loại — để bạn xem lại."""
    return [dict(r) for r in conn.execute("""SELECT r.message_id, r.verdict, m.group_name, m.sender_name, m.timestamp,
                                                    m.message_content
                                             FROM ai_reviews r JOIN messages m ON m.id=r.message_id
                                             LEFT JOIN tasks t ON t.message_id=m.id
                                             WHERE r.is_task=0 AND r.user_override IS NULL AND t.id IS NULL
                                               AND json_extract(r.verdict, '$._rule') = 1
                                             ORDER BY m.timestamp DESC LIMIT ?""", (limit,))]


# ---- một lượt chạy ----------------------------------------------------------
def ai_settings(tracker):
    return {k: (tracker.get_setting(k) if tracker.get_setting(k) is not None else v) for k, v in AI_DEFAULTS.items()}


def usage_today(tracker, now):
    u = tracker.get_setting("ai_usage") or {}
    return u.get("calls", 0) if u.get("date") == now.date().isoformat() else 0


def _add_usage(tracker, now, n=1, exhaust=None):
    calls = exhaust if exhaust is not None else usage_today(tracker, now) + n
    tracker.set_setting("ai_usage", {"date": now.date().isoformat(), "calls": calls})


def pending_count(conn, me, settings, now):
    return len(candidates(conn, me, settings, now, limit=10_000))


def run_review(repo, tracker, client, now, max_calls=3, lock=None, sleep=time.sleep):
    """Gửi tối đa max_calls lô tin cho AI. lock: khóa DB dùng chung với server (không giữ khóa khi chờ mạng)."""
    from contextlib import nullcontext
    guard = lock or nullcontext()
    with guard:
        settings = ai_settings(tracker)
        me = tracker.identity()
        remaining = int(settings["ai_daily_limit"]) - usage_today(tracker, now)
        calls = max(0, min(max_calls, remaining))
        ids = candidates(repo.conn, me, settings, now, limit=calls * BATCH_SIZE) if calls else []
    stats = {"calls": 0, "reviewed": 0, "tasks": 0, "rejected": 0, "error": None}
    if not ids:
        stats["error"] = "Hết lượt gọi hôm nay" if remaining <= 0 else None
        return stats
    system = system_prompt(me)
    for start in range(0, len(ids), BATCH_SIZE):
        batch = ids[start:start + BATCH_SIZE]
        with guard:
            prompt = build_prompt(repo.conn, batch, me)
            had_task = {r[0] for r in repo.conn.execute(
                f"SELECT message_id FROM tasks WHERE message_id IN ({','.join('?' * len(batch))})", batch)}
        if stats["calls"]:
            sleep(PAUSE_BETWEEN_CALLS)
        try:
            result = client.generate_json(system, prompt, RESPONSE_SCHEMA)
        except Exception as exc:   # AIError hoặc lỗi mạng: dừng lượt này, lần sau thử lại
            stats["error"] = str(exc)[:300]
            if getattr(exc, "daily", False):
                with guard:
                    _add_usage(tracker, now, exhaust=int(settings["ai_daily_limit"]))
            break
        verdicts = [{**v, "_rule": v["id"] in had_task} for v in result.get("items", [])
                    if isinstance(v, dict) and v.get("id") in batch]
        with guard:
            _add_usage(tracker, now)
            stats["calls"] += 1
            store_verdicts(repo.conn, verdicts, getattr(client, "last_model", client.model), now)
            # tin AI không trả lời: ghi "không rõ" để khỏi hỏi lại mãi; giữ nguyên kết quả luật
            answered = {v["id"] for v in verdicts}
            for mid in batch:
                if mid not in answered:
                    repo.conn.execute("""INSERT OR IGNORE INTO ai_reviews(message_id, reviewed_at, model, is_task, verdict,
                                         user_override) VALUES(?,?,?,?,?, 'skip')""",
                                      (mid, now.isoformat(), client.model, 0, "{}"))
            for v in verdicts:
                reapply(repo, tracker, v["id"], me)
                stats["reviewed"] += 1
                stats["tasks" if v.get("is_task") else "rejected"] += 1
            repo.conn.commit()
    with guard:
        tracker.set_setting("ai_last", {"at": now.isoformat(), **stats})
    log.info("ai review %s", stats)
    return stats
