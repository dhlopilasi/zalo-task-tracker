from .base import BaseCollector
from ..processing.normalizer import normalize_timestamp

class ManualInput(BaseCollector):
    def collect(self, text, group_name, sender_name="Unknown", timestamp=None, message_type="text"):
        return [{
            "group_name": group_name.strip(),
            "sender_name": sender_name.strip() or "Unknown",
            "message_content": text.strip(),
            "message_type": message_type,
            "timestamp": normalize_timestamp(timestamp),
            "source_file": "manual paste",
        }]
