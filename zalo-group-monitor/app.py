import html
from datetime import datetime, timedelta

import streamlit as st

from config import DATABASE_PATH, HOST, PORT
from src.database.repository import Repository
from src.collectors.file_importer import FileImporter
from src.collectors.manual_input import ManualInput
from src.analytics.statistics import messages_dataframe, frequency_by_day, frequency_by_sender, keyword_frequency
from src.analytics.reports import summary_counts
from src.ui.tracker_pages import ai_summary_page, resources_page, settings_page, tasks_page

st.set_page_config(page_title="Zalo Task Tracker", page_icon=":material/task_alt:", layout="wide")
st.markdown("**Privacy reminder:** Process messages only with appropriate authorization and respect the privacy of group members.")
repo = Repository(DATABASE_PATH)


def highlight(content, terms):
    if not terms:
        return html.escape(content)
    escaped = html.escape(content)
    for term in sorted(set(terms), key=len, reverse=True):
        if term:
            escaped = __import__("re").sub(f"(?i){__import__('re').escape(html.escape(term))}", lambda m: f"<mark>{m.group(0)}</mark>", escaped)
    return escaped


def message_matches(message_id):
    rows = repo.conn.execute("""SELECT k.keyword,k.category,k.priority,km.matched_text,km.match_type
      FROM keyword_matches km JOIN keywords k ON k.id=km.keyword_id WHERE km.message_id=?""", (message_id,)).fetchall()
    return [dict(r) for r in rows]

page = st.sidebar.radio("Navigate", ["Task", "Kho tài nguyên", "Cài đặt Zalo", "Dashboard", "Message Explorer", "Keyword Manager", "Analytics", "Import Center", "Tóm tắt AI", "Privacy"], key="nav")

if page == "Task":
    tasks_page(repo)

elif page == "Kho tài nguyên":
    resources_page(repo)

elif page == "Cài đặt Zalo":
    settings_page(repo)

elif page == "Dashboard":
    st.title("Zalo Group Monitor")
    df = messages_dataframe(repo)
    total, matched, groups, active = summary_counts(repo, df)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Imported messages", total)
    c2.metric("Matched messages", matched)
    c3.metric("Monitored groups", groups)
    c4.metric("Active keywords", active)
    if not df.empty:
        left, right = st.columns(2)
        with left:
            st.subheader("Messages per day")
            st.bar_chart(frequency_by_day(df).set_index("date"))
        with right:
            st.subheader("Most active senders")
            st.bar_chart(frequency_by_sender(df).head(10).set_index("sender_name"))
        st.subheader("Frequently matched keywords")
        st.dataframe(keyword_frequency(repo), hide_index=True)

elif page == "Message Explorer":
    st.title("Message Explorer")
    df = messages_dataframe(repo)
    col1, col2, col3, col4, col5 = st.columns(5)
    groups = ["All"] + sorted(df["group_name"].dropna().unique().tolist()) if not df.empty else ["All"]
    senders = ["All"] + sorted(df["sender_name"].dropna().unique().tolist()) if not df.empty else ["All"]
    categories = ["All"] + sorted({kw["category"] for kw in repo.keywords()})
    group = col1.selectbox("Group", groups)
    sender = col2.selectbox("Sender", senders)
    search = col3.text_input("Search")
    keyword_filter = col4.text_input("Keyword")
    category_filter = col5.selectbox("Category", categories)
    c5, c6 = st.columns(2)
    date_min = df["timestamp"].min().date() if not df.empty else datetime.now().date() - timedelta(days=30)
    date_max = df["timestamp"].max().date() if not df.empty else datetime.now().date()
    start = c5.date_input("From", date_min)
    end = c6.date_input("To", date_max)

    filtered = df.copy()
    if not filtered.empty:
        if group != "All": filtered = filtered[filtered["group_name"] == group]
        if sender != "All": filtered = filtered[filtered["sender_name"] == sender]
        if search: filtered = filtered[filtered["message_content"].str.contains(search, case=False, regex=False, na=False)]
        if keyword_filter:
            ids = repo.conn.execute("""SELECT DISTINCT km.message_id FROM keyword_matches km JOIN keywords k ON k.id=km.keyword_id
              WHERE k.keyword LIKE ? COLLATE NOCASE""", (f"%{keyword_filter}%",)).fetchall()
            allowed = {r[0] for r in ids}
            filtered = filtered[filtered["id"].isin(allowed)]
        if category_filter != "All":
            ids = repo.conn.execute("""SELECT DISTINCT km.message_id FROM keyword_matches km JOIN keywords k ON k.id=km.keyword_id
              WHERE k.category=?""", (category_filter,)).fetchall()
            filtered = filtered[filtered["id"].isin({r[0] for r in ids})]
        filtered = filtered[(filtered["timestamp"].dt.date >= start) & (filtered["timestamp"].dt.date <= end)]
        filtered = filtered.sort_values("timestamp", ascending=False)

    st.caption(f"{len(filtered)} messages")
    for _, row in filtered.iterrows():
        matches = message_matches(row["id"])
        terms = [m["matched_text"] for m in matches]
        categories = ", ".join(sorted({m["category"] for m in matches})) or "No match"
        with st.container(border=True):
            st.markdown(f"**{html.escape(row['sender_name'])}** · {row['timestamp'].strftime('%Y-%m-%d %H:%M')} · {html.escape(row['group_name'])}", unsafe_allow_html=True)
            st.markdown(highlight(row["message_content"], terms), unsafe_allow_html=True)
            st.caption(f"Categories: {html.escape(categories)}")
            if st.button("Delete message", key=f"del-{row['id']}"):
                repo.delete_message(row["id"])
                st.rerun()

elif page == "Keyword Manager":
    st.title("Keyword Manager")
    with st.form("add_keyword"):
        keyword = st.text_input("Keyword or regular expression")
        category = st.text_input("Category", "Important")
        match_mode = st.selectbox("Matching rule", ["phrase", "contains", "regex"])
        priority = st.slider("Priority", 0, 3, 1)
        exclude = st.checkbox("Exclude keyword")
        enabled = st.checkbox("Enabled", True)
        if st.form_submit_button("Add"):
            if keyword.strip():
                repo.add_keyword(keyword, category, match_mode, enabled, priority, exclude)
                repo.recompute_matches()
                st.success("Keyword saved")

    st.subheader("Existing keywords")
    for kw in repo.keywords():
        c1, c2, c3, c4 = st.columns([3, 2, 2, 1])
        c1.write(kw["keyword"])
        c2.write(kw["category"])
        c3.write(f"{kw['match_mode']} · priority {kw['priority']}")
        enabled = c4.checkbox("On", bool(kw["enabled"]), key=f"kw-on-{kw['id']}")
        if enabled != bool(kw["enabled"]):
            repo.update_keyword(kw["id"], enabled=int(enabled))
            st.rerun()
        if c4.button("Delete", key=f"kw-del-{kw['id']}"):
            repo.delete_keyword(kw["id"])
            st.rerun()

elif page == "Analytics":
    st.title("Analytics")
    df = messages_dataframe(repo)
    if df.empty:
        st.info("Import messages to begin analytics.")
    else:
        c1, c2 = st.columns(2)
        with c1:
            st.subheader("Topic distribution")
            kdf = keyword_frequency(repo)
            if not kdf.empty:
                st.bar_chart(kdf.groupby("category")["count"].sum())
        with c2:
            st.subheader("Keyword frequency")
            st.dataframe(keyword_frequency(repo), hide_index=True)
        st.subheader("Messages by sender")
        st.bar_chart(frequency_by_sender(df).set_index("sender_name"))

elif page == "Import Center":
    st.title("Import Center")
    uploaded = st.file_uploader("Import file", type=["csv", "json", "txt"])
    group_name = st.text_input("Group name", "Imported Group")
    if uploaded:
        result = FileImporter().collect(file=uploaded, format=uploaded.name.rsplit(".", 1)[-1], group_name=group_name)
        st.write(f"Valid records: {len(result.records)} · Errors: {len(result.errors)}")
        if result.records:
            st.dataframe(result.records)
        if result.errors:
            st.error("Malformed rows")
            st.dataframe(result.errors)
        if st.button("Save valid records"):
            imported, duplicates, errors = repo.import_records(result.records)
            st.success(f"Imported {imported}; duplicates skipped {duplicates}; other errors {errors}")

    st.subheader("Manual paste")
    with st.form("manual"):
        paste_group = st.text_input("Group", group_name)
        sender = st.text_input("Sender", "Unknown")
        timestamp = st.text_input("Timestamp", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        text = st.text_area("Message")
        if st.form_submit_button("Import"):
            try:
                record = ManualInput().collect(text, paste_group, sender, timestamp)[0]
                imported, duplicates, errors = repo.import_records([record])
                st.success(f"Imported {imported}; duplicates {duplicates}; errors {errors}")
                if imported:
                    latest = repo.conn.execute("SELECT id FROM messages ORDER BY id DESC LIMIT 1").fetchone()
                    matches = message_matches(latest[0])
                    high_priority = [m for m in matches if m.get("priority", 0) >= 2]
                    if high_priority:
                        st.warning("High-priority match: " + ", ".join(m["keyword"] for m in high_priority))
            except Exception as exc:
                st.error(str(exc))

    st.subheader("Import history")
    st.dataframe(repo.import_history(), hide_index=True)

elif page == "Tóm tắt AI":
    ai_summary_page(repo)

elif page == "Privacy":
    st.title("Privacy and data controls")
    st.write("Database:")
    st.code(str(DATABASE_PATH))
    if st.button("Pseudonymize sender names"):
        repo.pseudonymize_senders()
        st.success("Sender names pseudonymized")
    st.subheader("Delete all stored data")
    confirm = st.checkbox("I understand this permanently deletes messages, matches, groups, and import history")
    if st.button("Delete all data", type="primary", disabled=not confirm):
        repo.delete_all()
        st.success("All private application data deleted")
