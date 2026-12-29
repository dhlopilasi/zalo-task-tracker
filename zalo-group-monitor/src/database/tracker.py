"""Truy cập dữ liệu cho task, nhắc việc, kho tài nguyên và cài đặt."""
import json
from datetime import datetime, timedelta, timezone

from ..processing.task_extractor import Identity

DEFAULT_SETTINGS = {
    "my_display_name": "Tấn Phát",
    "strong_aliases": ["Tấn Phát"],
    "weak_aliases": ["Phát"],
    "company_groups": [],
    "resource_categories": ["Hợp đồng", "Brand", "Quy trình", "Báo cáo", "Khách hàng"],
}
REMINDER_STAGES = [("due", timedelta(0)), ("2h", timedelta(hours=2)), ("24h", timedelta(hours=24))]
OVERDUE_GRACE = timedelta(hours=6)
NEW_TASK_WINDOW = timedelta(hours=24)


def _now_iso():
    return datetime.now(timezone.utc).isoformat()


class Tracker:
    def __init__(self, conn):
        self.conn = conn

    # ---- cài đặt -------------------------------------------------------
    def get_setting(self, key):
        row = self.conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else DEFAULT_SETTINGS.get(key)

    def set_setting(self, key, value):
        self.conn.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                          (key, json.dumps(value, ensure_ascii=False)))
        self.conn.commit()

    def identity(self):
        return Identity(display_name=self.get_setting("my_display_name"),
                        strong_aliases=self.get_setting("strong_aliases"),
                        weak_aliases=self.get_setting("weak_aliases"))

    def known_groups(self):
        return [r[0] for r in self.conn.execute("SELECT group_name FROM groups ORDER BY group_name")]

    # ---- task ----------------------------------------------------------
    def insert_task(self, message_id, task):
        now = _now_iso()
        self.conn.execute("""INSERT OR IGNORE INTO tasks(message_id,group_name,title,assigner,assignees,kind,involves_me,
            needs_confirm,deadline,deadline_text,deadline_inferred,urgent,status,created_at,updated_at,source,ai_note)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?, 'open', ?, ?, ?, ?)""",
                          (message_id, task["group_name"], task["title"], task["assigner"],
                           json.dumps(task["assignees"], ensure_ascii=False), task["kind"], int(task["involves_me"]),
                           int(task["needs_confirm"]), task["deadline"], task["deadline_text"],
                           int(task["deadline_inferred"]), int(task["urgent"]), now, now,
                           task.get("source", "rule"), task.get("ai_note")))

    def tasks(self, status=None):
        sql = """SELECT t.*, m.timestamp AS message_time, m.message_content, m.sender_name, m.thread_id
                 FROM tasks t JOIN messages m ON m.id=t.message_id"""
        args = ()
        if status:
            sql += " WHERE t.status=?"
            args = (status,)
        sql += " ORDER BY t.deadline IS NULL, t.deadline, m.timestamp DESC"
        rows = []
        for r in self.conn.execute(sql, args):
            d = dict(r)
            d["assignees"] = json.loads(d["assignees"])
            rows.append(d)
        return rows

    def reextract_tasks(self):
        """Chạy lại nhận diện cho mọi tin. Task bạn đã đụng tới (xong, bỏ qua, sửa hạn…) được giữ nguyên."""
        from ..ai.task_reviewer import adjust_task
        from ..services.ingest import extract_task, group_participants
        me = self.identity()
        removed = self.conn.execute("DELETE FROM tasks WHERE status='open' AND created_at=updated_at").rowcount
        kept = self.conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
        created = 0
        participants = {}
        rows = self.conn.execute("""SELECT m.* FROM messages m LEFT JOIN tasks t ON t.message_id=m.id
                                    WHERE t.id IS NULL ORDER BY m.timestamp""").fetchall()
        for row in rows:
            row = dict(row)
            if row["group_name"] not in participants:
                participants[row["group_name"]] = group_participants(self.conn, row["group_name"])
            text = "" if row["message_content"].startswith("[đính kèm]") else row["message_content"]
            task = extract_task({"message_content": text, "sender_name": row["sender_name"],
                                 "is_self": bool(row["is_self"]), "mentions": json.loads(row.get("mentions") or "[]"),
                                 "group_name": row["group_name"], "timestamp": row["timestamp"]},
                                me, participants=participants[row["group_name"]])
            task = adjust_task(self.conn, row, task, me, participants[row["group_name"]])
            if task:
                self.insert_task(row["id"], task)
                created += 1
        self.conn.commit()
        return {"removed": removed, "kept": kept, "created": created}

    def update_task(self, task_id, **fields):
        allowed = {"status", "deadline", "title", "kind", "involves_me", "needs_confirm", "deadline_inferred"}
        fields = {k: v for k, v in fields.items() if k in allowed}
        if not fields:
            return
        fields["updated_at"] = _now_iso()
        set_sql = ",".join(f"{k}=?" for k in fields)
        self.conn.execute(f"UPDATE tasks SET {set_sql} WHERE id=?", (*fields.values(), task_id))
        if "deadline" in fields:
            self.conn.execute("DELETE FROM task_reminders WHERE task_id=? AND stage!='new'", (task_id,))
        self.conn.commit()

    # ---- nhắc việc -----------------------------------------------------
    def due_reminders(self, now):
        sent = {(r[0], r[1]) for r in self.conn.execute("SELECT task_id, stage FROM task_reminders")}
        due = []
        for t in self.tasks(status="open"):
            if t["kind"] not in ("mine", "delegated"):
                continue
            stage = None
            if t["deadline"]:
                deadline = datetime.fromisoformat(t["deadline"])
                if now > deadline + OVERDUE_GRACE:
                    continue
                for name, offset in REMINDER_STAGES:
                    if now >= deadline - offset:
                        stage = name
                        break
                if t["kind"] == "delegated" and stage != "due":
                    stage = None
            if stage is None and t["kind"] == "mine":
                age = now - datetime.fromisoformat(t["message_time"])
                # giờ ở tương lai = ngày bị đọc sai → không coi là task mới
                if timedelta(minutes=-5) <= age <= NEW_TASK_WINDOW:
                    stage = "new"
            if stage and (t["id"], stage) not in sent and not (stage == "new" and any(
                    (t["id"], s) in sent for s, _ in REMINDER_STAGES)):
                due.append({**t, "stage": stage})
        return due

    def mark_reminded(self, task_id, stage, now):
        self.conn.execute("INSERT OR IGNORE INTO task_reminders(task_id,stage,sent_at) VALUES(?,?,?)",
                          (task_id, stage, now.isoformat()))
        self.conn.commit()

    # ---- tài nguyên ----------------------------------------------------
    def add_resource_sighting(self, message_id, res, sender, group_name, seen_at, preview_title=False):
        row = self.conn.execute("SELECT id, first_seen FROM resources WHERE key=?", (res["key"],)).fetchone()
        if row is not None and preview_title:  # tên xem trước của Zalo (tên thật của trang/file) thắng tên đoán
            self.conn.execute("UPDATE resources SET title=? WHERE id=? AND title_locked=0", (res["title"], row[0]))
        if row is None:
            cur = self.conn.execute("""INSERT INTO resources(key,url,title,kind,domain,first_seen,last_seen,first_sender,
                first_group,mention_count) VALUES(?,?,?,?,?,?,?,?,?,0)""",
                                    (res["key"], res["url"], res["title"], res["kind"], res["domain"], seen_at, seen_at,
                                     sender, group_name))
            resource_id = cur.lastrowid
        else:
            resource_id = row[0]
            if seen_at < row[1]:  # nạp lịch sử: tin cũ hơn thì nó mới là người gửi đầu tiên
                self.conn.execute("""UPDATE resources SET first_seen=?, first_sender=?, first_group=?,
                    title=CASE WHEN title_locked THEN title ELSE ? END WHERE id=?""",
                                  (seen_at, sender, group_name, res["title"], resource_id))
        added = self.conn.execute("INSERT OR IGNORE INTO resource_sightings(resource_id,message_id,group_name) VALUES(?,?,?)",
                                  (resource_id, message_id, group_name)).rowcount
        if added:
            self.conn.execute("""UPDATE resources SET mention_count=mention_count+1,
                last_seen=MAX(last_seen, ?) WHERE id=?""", (seen_at, resource_id))
        return resource_id

    def resources(self, groups=None):
        rows = [dict(r) for r in self.conn.execute(
            "SELECT * FROM resources ORDER BY mention_count DESC, last_seen DESC")]
        if groups:
            allowed = set(groups)
            in_groups = {r[0] for r in self.conn.execute(
                f"SELECT DISTINCT resource_id FROM resource_sightings WHERE group_name IN ({','.join('?' * len(allowed))})",
                tuple(allowed))}
            rows = [r for r in rows if r["id"] in in_groups]
        return rows

    def resource_contexts(self, resource_id, limit=5):
        return [dict(r) for r in self.conn.execute("""SELECT m.sender_name, m.timestamp, m.group_name, m.message_content
            FROM resource_sightings s JOIN messages m ON m.id=s.message_id WHERE s.resource_id=?
            ORDER BY m.timestamp DESC LIMIT ?""", (resource_id, limit))]

    def update_resource(self, resource_id, **fields):
        allowed = {"title", "category", "kind"}
        fields = {k: v for k, v in fields.items() if k in allowed}
        if "title" in fields:
            fields["title_locked"] = 1
        if fields:
            set_sql = ",".join(f"{k}=?" for k in fields)
            self.conn.execute(f"UPDATE resources SET {set_sql} WHERE id=?", (*fields.values(), resource_id))
            self.conn.commit()
