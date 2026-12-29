import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DATABASE_PATH = Path(os.getenv("ZGM_DATABASE", DATA_DIR / "zalo-group-monitor.db"))
TZ_NAME = "Asia/Ho_Chi_Minh"
HOST = "127.0.0.1"
PORT = int(os.getenv("ZGM_PORT", "8501"))
