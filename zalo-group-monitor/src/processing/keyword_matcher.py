import re
from .normalizer import strip_accents

class KeywordMatcher:
    def __init__(self, keywords):
        self.keywords = [k for k in keywords if k["enabled"]]

    def match(self, message):
        text_folded = strip_accents(message)
        matches = []
        for kw in self.keywords:
            if kw["exclude"]:
                continue
            if kw["match_mode"] == "regex":
                try:
                    found = re.search(kw["keyword"], message, re.I)
                except re.error:
                    continue
                if found:
                    matches.append({**kw, "matched_text": found.group(0), "match_type": "regex"})
            elif kw["match_mode"] == "phrase":
                needle = strip_accents(str(kw["keyword"]))
                match = re.search(r"(?<!\w)" + re.escape(needle) + r"(?!\w)", text_folded)
                if match:
                    matches.append({**kw, "matched_text": str(kw["keyword"]), "match_type": "phrase"})
            else:
                needle = strip_accents(str(kw["keyword"]))
                pos = text_folded.find(needle)
                if pos >= 0:
                    matches.append({**kw, "matched_text": str(kw["keyword"]), "match_type": "contains"})

        excluded = [kw for kw in self.keywords if kw["exclude"]]
        if any(strip_accents(str(kw["keyword"])) in text_folded for kw in excluded):
            return []
        return matches
