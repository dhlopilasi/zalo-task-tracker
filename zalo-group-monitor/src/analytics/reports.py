def summary_counts(repo, df):
    matched = repo.conn.execute("SELECT COUNT(DISTINCT message_id) FROM keyword_matches").fetchone()[0]
    active = repo.conn.execute("SELECT COUNT(*) FROM keywords WHERE enabled=1").fetchone()[0]
    groups = repo.conn.execute("SELECT COUNT(*) FROM groups").fetchone()[0]
    return len(df), matched, groups, active
