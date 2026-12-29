"""Luật cho/không của giao diện web cục bộ: Host, Origin, Content-Type và danh sách file tĩnh."""
from pathlib import Path

STATIC_TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
                ".js": "text/javascript; charset=utf-8", ".svg": "image/svg+xml"}


def allowed_hosts(port: int) -> set[str]:
    return {f"127.0.0.1:{port}", f"localhost:{port}"}


def page_origins(port: int) -> set[str]:
    return {f"http://{host}" for host in allowed_hosts(port)}


def check_api(method: str, host: str | None, origin: str | None, content_type: str | None, port: int) -> int | None:
    """Trả mã lỗi (403/415) cho request /api/*, hoặc None nếu được phép."""
    if host not in allowed_hosts(port):
        return 403
    # GET cùng nguồn của trình duyệt có thể không gửi Origin; POST thì bắt buộc
    if origin not in page_origins(port) and not (method == "GET" and origin is None):
        return 403
    if method == "POST" and not (content_type or "").startswith("application/json"):
        return 415
    return None


def static_files(root: Path) -> dict[str, Path]:
    """Lập danh sách cố định URL → file; đường dẫn ngoài danh sách không bao giờ được đọc."""
    files = {"/" + p.relative_to(root).as_posix(): p
             for p in root.rglob("*") if p.is_file() and p.suffix in STATIC_TYPES}
    files["/"] = root / "index.html"
    return files
