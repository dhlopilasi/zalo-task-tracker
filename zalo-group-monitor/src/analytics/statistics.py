import pandas as pd


def messages_dataframe(repo):
    rows = repo.messages()
    if not rows:
        return pd.DataFrame(columns=["id", "group_name", "sender_name", "message_content", "timestamp"])
    df = pd.DataFrame(rows)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True).dt.tz_convert("Asia/Ho_Chi_Minh")
    return df


def frequency_by_day(df):
    if df.empty:
        return pd.DataFrame(columns=["date", "count"])
    out = df.assign(date=df["timestamp"].dt.date).groupby("date").size().reset_index(name="count")
    return out


def frequency_by_sender(df):
    if df.empty:
        return pd.DataFrame(columns=["sender_name", "count"])
    return df.groupby("sender_name").size().reset_index(name="count").sort_values("count", ascending=False)


def keyword_frequency(repo):
    rows = repo.conn.execute("""
      SELECT k.keyword, k.category, COUNT(*) AS count
      FROM keyword_matches km JOIN keywords k ON k.id=km.keyword_id
      GROUP BY k.id ORDER BY count DESC
    """).fetchall()
    return pd.DataFrame([dict(r) for r in rows]) if rows else pd.DataFrame(columns=["keyword", "category", "count"])
