"""全局配置：路径等。业务配置（API Key、模型等）存在数据库里，通过网页修改。"""
from pathlib import Path
import os

ROOT_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = Path(os.environ.get("ASTOCK_DATA_DIR", ROOT_DIR / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
LOG_DIR = DATA_DIR / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)

SQLITE_PATH = DATA_DIR / "app.db"
MARKET_DB_PATH = DATA_DIR / "market.db"
DUCKDB_PATH = DATA_DIR / "market.duckdb"
CACHE_DIR_DEFAULT = DATA_DIR / "cache"
FRONTEND_DIST = ROOT_DIR / "frontend" / "dist"

# 以后上服务器时可改为 postgresql+psycopg://user:pwd@host/db
DATABASE_URL = os.environ.get("ASTOCK_DATABASE_URL", f"sqlite:///{SQLITE_PATH}")

HOST = os.environ.get("ASTOCK_HOST", "127.0.0.1")
PORT = int(os.environ.get("ASTOCK_PORT", "8686"))
