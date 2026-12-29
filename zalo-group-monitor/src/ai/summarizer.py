from datetime import datetime, timedelta


def build_prompt(messages, question):
    references = "\n".join(
        f"[message_id={m['id']} | timestamp={m['timestamp']}] {m['sender_name']}: {m['message_content']}"
        for m in messages
    )
    return f"""Analyze only the supplied messages. Respond with sections: Explicit announcements, Upcoming deadlines,
Tasks and responsible members, Meetings, Decisions, Unresolved questions. Label each finding 'Explicit fact' or 'Inference'.
Every item must end with at least one [message_id=...] [timestamp=...] reference. Do not invent facts.

User request: {question}

Messages:
{references}
"""


def filter_days(messages, days):
    cutoff = datetime.now().astimezone() - timedelta(days=days)
    return [m for m in messages if datetime.fromisoformat(m["timestamp"]).astimezone() >= cutoff]
