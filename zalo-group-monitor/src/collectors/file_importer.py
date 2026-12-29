import csv
import json
import re
from pathlib import Path

from .base import BaseCollector
from ..processing.normalizer import normalize_timestamp

class ImportResult:
    def __init__(self, records=None, errors=None):
        self.records = records or []
        self.errors = errors or []

class FileImporter(BaseCollector):
    def collect(self, file=None, path=None, format=None, group_name="Imported Group"):
        if file is not None:
            name = getattr(file, "name", "uploaded")
            raw = file.getvalue()
            return self._parse_bytes(raw, name, format or Path(name).suffix.lower().lstrip("."), group_name)
        path = Path(path)
        return self._parse_bytes(path.read_bytes(), path.name, format or path.suffix.lower().lstrip("."), group_name)

    def _parse_bytes(self, raw, source, fmt, group_name):
        text = raw.decode("utf-8-sig")
        if fmt == "csv":
            return self._from_csv(text, source, group_name)
        if fmt == "json":
            return self._from_json(text, source, group_name)
        if fmt in ("txt", "text"):
            return self._from_txt(text, source, group_name)
        return ImportResult(errors=[{"row": 0, "error": f"Unsupported format: {fmt}"}])

    def _normalize(self, row, source, group_name):
        content = row.get("message_content") or row.get("content") or row.get("message")
        timestamp = row.get("timestamp") or row.get("date") or row.get("time")
        sender = row.get("sender_name") or row.get("sender") or "Unknown"
        group = row.get("group_name") or row.get("group") or group_name
        if content is None or not str(content).strip():
            raise ValueError("missing message_content/message/content")
        if timestamp is None:
            raise ValueError("missing timestamp/date/time")
        return {"group_name": str(group).strip(), "sender_name": str(sender).strip() or "Unknown",
                "message_content": str(content).strip(), "message_type": str(row.get("message_type") or "text"),
                "timestamp": normalize_timestamp(timestamp), "source_file": source}

    def _from_csv(self, text, source, group_name):
        records, errors = [], []
        reader = csv.DictReader(text.splitlines())
        for row_number, row in enumerate(reader, start=2):
            try:
                records.append(self._normalize(row, source, group_name))
            except Exception as exc:
                errors.append({"row": row_number, "error": str(exc)})
        return ImportResult(records, errors)

    def _from_json(self, text, source, group_name):
        records, errors = [], []
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            return ImportResult(errors=[{"row": exc.lineno, "error": f"Invalid JSON: {exc.msg}"}])
        rows = payload if isinstance(payload, list) else payload.get("messages", [])
        if not isinstance(rows, list):
            return ImportResult(errors=[{"row": 0, "error": "JSON must contain a list or a 'messages' list"}])
        for index, row in enumerate(rows, start=1):
            if not isinstance(row, dict):
                errors.append({"row": index, "error": "JSON record must be an object"})
                continue
            try:
                records.append(self._normalize(row, source, group_name))
            except Exception as exc:
                errors.append({"row": index, "error": str(exc)})
        return ImportResult(records, errors)

    def _from_txt(self, text, source, group_name):
        records, errors = [], []
        patterns = [r"^\[([^\]]+)\]\s*([^:]+):\s*(.*)$", r"^([^|]+)\|([^|]+)\|(.*)$"]
        for line_number, line in enumerate(text.splitlines(), start=1):
            line = line.strip()
            if not line:
                continue
            matched = None
            for pattern in patterns:
                match = re.match(pattern, line)
                if match:
                    matched = match
                    break
            if not matched:
                errors.append({"row": line_number, "error": "Expected '[timestamp] sender: message' or 'timestamp|sender|message'"})
                continue
            try:
                timestamp, sender, content = matched.groups()
                records.append({"group_name": group_name, "sender_name": sender.strip(),
                                "message_content": content.strip(), "message_type": "text",
                                "timestamp": normalize_timestamp(timestamp.strip()), "source_file": source})
            except Exception as exc:
                errors.append({"row": line_number, "error": str(exc)})
        return ImportResult(records, errors)
