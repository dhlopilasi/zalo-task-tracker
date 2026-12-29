from dataclasses import dataclass
from typing import Optional

@dataclass
class Message:
    group_name: str
    sender_name: str
    message_content: str
    timestamp: str
    sender_id: Optional[str] = None
    message_type: str = "text"
    source_file: Optional[str] = None
