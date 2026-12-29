def high_priority_matches(matches):
    return [m for m in matches if m.get("priority", 0) >= 2]
