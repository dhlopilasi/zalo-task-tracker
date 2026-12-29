from datetime import datetime, timezone
import hashlib

from .connection import connect
from ..processing.normalizer import content_hash
from ..processing.keyword_matcher import KeywordMatcher

DEFAULT_KEYWORDS = {
 "Academic": ["deadline", "hạn nộp", "bài tập", "đồ án", "báo cáo", "thuyết trình", "kiểm tra", "thi"],
 "Tasks": ["phân công", "nhiệm vụ", "hoàn thành", "phụ trách", "cập nhật", "tiến độ"],
 "Scheduling": ["họp", "lịch", "thời gian", "ngày mai", "thứ hai", "deadline"],
 "Important": ["khẩn cấp", "quan trọng", "thay đổi", "thông báo"],
}

class Repository:
    def __init__(self, db_path):
        self.conn = connect(db_path)
        self.seed_keywords()

    def seed_keywords(self):
        if self.conn.execute("SELECT COUNT(*) FROM keywords").fetchone()[0]:
            return
        now = datetime.now(timezone.utc).isoformat()
        for category, words in DEFAULT_KEYWORDS.items():
            for word in words:
                priority = 2 if category == "Important" else 1
                self.conn.execute("INSERT INTO keywords(keyword,category,enabled,match_mode,priority,exclude,created_at) VALUES(?,?,?,?,?,?,?)",
                                  (word, category, 1, "phrase", priority, 0, now))
        self.conn.commit()

    def upsert_group(self, name, description=""):
        now = datetime.now(timezone.utc).isoformat()
        row = self.conn.execute("SELECT id FROM groups WHERE group_name=?", (name,)).fetchone()
        if row:
            return row[0]
        cur = self.conn.execute("INSERT INTO groups(group_name,description,created_at) VALUES(?,?,?)", (name, description, now))
        self.conn.commit()
        return cur.lastrowid

    def import_records(self, records):
        imported = duplicates = errors = 0
        for record in records:
            try:
                group_id = self.upsert_group(record["group_name"])
                sender = record.get("sender_name") or "Unknown"
                h = content_hash(record["group_name"], sender, record["message_content"], record["timestamp"])
                if self.conn.execute("SELECT 1 FROM messages WHERE content_hash=?", (h,)).fetchone():
                    duplicates += 1
                    continue
                now = datetime.now(timezone.utc).isoformat()
                cur = self.conn.execute("""INSERT INTO messages(group_id,group_name,sender_id,sender_name,message_content,message_type,timestamp,source_file,content_hash,created_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?)""", (group_id, record["group_name"], record.get("sender_id"), sender,
                    record["message_content"], record.get("message_type", "text"), record["timestamp"], record.get("source_file"), h, now))
                self._match_message(cur.lastrowid, record["message_content"])
                imported += 1
            except Exception:
                errors += 1
        self.conn.commit()
        now = datetime.now(timezone.utc).isoformat()
        self.conn.execute("INSERT INTO import_history(source_name,format,imported_count,duplicate_count,error_count,created_at) VALUES(?,?,?,?,?,?)",
                          (records[0].get("source_file", "manual") if records else "manual", "mixed", imported, duplicates, errors, now))
        self.conn.commit()
        return imported, duplicates, errors

    def _match_message(self, message_id, content):
        keywords = [dict(r) for r in self.conn.execute("SELECT * FROM keywords WHERE enabled=1")]
        for match in KeywordMatcher(keywords).match(content):
            self.conn.execute("INSERT INTO keyword_matches(message_id,keyword_id,matched_text,match_type) VALUES(?,?,?,?)",
                              (message_id, match["id"], match["matched_text"], match["match_type"]))

    def recompute_matches(self):
        self.conn.execute("DELETE FROM keyword_matches")
        for row in self.conn.execute("SELECT id,message_content FROM messages"):
            self._match_message(row["id"], row["message_content"])
        self.conn.commit()

    def keywords(self):
        return [dict(r) for r in self.conn.execute("SELECT * FROM keywords ORDER BY category, keyword")]

    def add_keyword(self, keyword, category, match_mode="phrase", enabled=True, priority=1, exclude=False):
        now = datetime.now(timezone.utc).isoformat()
        self.conn.execute("INSERT INTO keywords(keyword,category,enabled,match_mode,priority,exclude,created_at) VALUES(?,?,?,?,?,?,?)",
                          (keyword.strip(), category.strip(), int(enabled), match_mode, priority, int(exclude), now))
        self.conn.commit()

    def update_keyword(self, keyword_id, **fields):
        allowed = {"keyword", "category", "enabled", "match_mode", "priority", "exclude"}
        fields = {k: v for k, v in fields.items() if k in allowed}
        if fields:
            set_sql = ",".join(f"{k}=?" for k in fields)
            self.conn.execute(f"UPDATE keywords SET {set_sql} WHERE id=?", (*fields.values(), keyword_id))
            self.conn.commit()
            self.recompute_matches()

    def delete_keyword(self, keyword_id):
        self.conn.execute("DELETE FROM keywords WHERE id=?", (keyword_id,))
        self.conn.commit()
        self.recompute_matches()

    def messages(self):
        return [dict(r) for r in self.conn.execute("SELECT * FROM messages ORDER BY timestamp DESC")]

    def delete_message(self, message_id):
        self.conn.execute("DELETE FROM messages WHERE id=?", (message_id,))
        self.conn.commit()

    def delete_all(self):
        self.conn.execute("DELETE FROM keyword_matches")
        self.conn.execute("DELETE FROM messages")
        self.conn.execute("DELETE FROM groups")
        self.conn.execute("DELETE FROM import_history")
        self.conn.commit()

    def pseudonymize_senders(self):
        names = [r[0] for r in self.conn.execute("SELECT DISTINCT sender_name FROM messages")]
        for index, name in enumerate(sorted(names), start=1):
            self.conn.execute("UPDATE messages SET sender_name=? WHERE sender_name=?", (f"Member {index}", name))
        self.conn.commit()

    def import_history(self):
        return [dict(r) for r in self.conn.execute("SELECT * FROM import_history ORDER BY created_at DESC")]
