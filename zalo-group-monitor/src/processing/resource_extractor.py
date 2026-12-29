"""Gom link và file đính kèm trong tin nhắn thành 'tài nguyên', kèm khóa để gộp trùng."""
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

URL_RE = re.compile(r"https?://[^\s<>\"']+", re.I)
TRAILING = ".,;:!?)]}>\"'…"
TRACKING = re.compile(r"^(utm_\w+|fbclid|gclid|zarsrc|zalo_\w+|usp|si|ref)$", re.I)
GDRIVE_ID = [
    re.compile(r"docs\.google\.com/(?:document|spreadsheets|presentation|forms|drawings)/(?:u/\d+/)?d/(?:e/)?([\w-]+)"),
    re.compile(r"drive\.google\.com/(?:drive/(?:u/\d+/)?folders|file/d)/([\w-]+)"),
    re.compile(r"drive\.google\.com/drive/(?:u/\d+/)?folders/([\w-]+)"),
]

FILE_KINDS = {
    "Tài liệu": ("pdf", "doc", "docx", "txt", "md", "rtf", "odt"),
    "Bảng tính": ("xls", "xlsx", "csv", "ods"),
    "Trình chiếu": ("ppt", "pptx", "key", "odp"),
    "Thiết kế": ("psd", "ai", "fig", "sketch", "xd", "svg"),
    "Hình ảnh": ("png", "jpg", "jpeg", "gif", "webp", "heic"),
    "Video": ("mp4", "mov", "avi", "mkv"),
    "Nén": ("zip", "rar", "7z"),
}


def _clean(url):
    return url.rstrip(TRAILING)


def resource_key(url):
    for pattern in GDRIVE_ID:
        m = pattern.search(url)
        if m:
            return f"gdrive:{m.group(1)}"
    parts = urlsplit(url)
    if parts.netloc.endswith("drive.google.com") and parts.path == "/open":
        file_id = dict(parse_qsl(parts.query)).get("id")
        if file_id:
            return f"gdrive:{file_id}"
    if "figma.com" in parts.netloc:
        m = re.search(r"/(?:file|design|proto|board)/([\w-]+)", parts.path)
        if m:
            return f"figma:{m.group(1)}"
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query) if not TRACKING.match(k)])
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip("/") or "/", query, ""))


def url_kind(url):
    u = url.lower()
    if "drive.google.com" in u and "/folders/" in u:
        return "Thư mục"
    if "docs.google.com/document" in u or "notion.so" in u or "notion.site" in u:
        return "Tài liệu"
    if "docs.google.com/spreadsheets" in u:
        return "Bảng tính"
    if "docs.google.com/presentation" in u:
        return "Trình chiếu"
    if "docs.google.com/forms" in u or "forms.gle" in u:
        return "Biểu mẫu"
    if any(d in u for d in ("figma.com", "canva.com", "miro.com")):
        return "Thiết kế"
    if any(d in u for d in ("youtube.com", "youtu.be", "vimeo.com")):
        return "Video"
    ext = urlsplit(u).path.rsplit(".", 1)[-1] if "." in urlsplit(u).path else ""
    return file_kind(ext) if ext else "Khác"


def file_kind(ext):
    ext = ext.lower().lstrip(".")
    for kind, exts in FILE_KINDS.items():
        if ext in exts:
            return kind
    return "Khác"


def _context_title(text, url):
    rest = re.sub(r"@\w+", " ", URL_RE.sub(" ", text))
    rest = re.sub(r"\s+", " ", rest).strip(" :-–—\n\t")
    if len(rest) >= 3:
        return rest[:120]
    parts = urlsplit(url)
    path = parts.path.rstrip("/")
    return (parts.netloc.removeprefix("www.") + path)[:120]


def extract_resources(text, links=(), attachments=()):
    text = text or ""
    found = {}
    for url in [_clean(u) for u in URL_RE.findall(text)] + [_clean(u) for u in links]:
        key = resource_key(url)
        if key in found:
            continue
        found[key] = {"key": key, "url": url, "kind": url_kind(url), "title": _context_title(text, url),
                      "domain": urlsplit(url).netloc.lower().removeprefix("www.")}
    for att in attachments:
        name = (att.get("name") or "").strip()
        if not name:
            continue
        key = f"file:{name.lower()}|{att.get('size') or ''}"
        if key in found:
            continue
        ext = name.rsplit(".", 1)[-1] if "." in name else ""
        found[key] = {"key": key, "url": att.get("url") or "", "kind": file_kind(ext), "title": name,
                      "domain": "file đính kèm"}
    return list(found.values())
