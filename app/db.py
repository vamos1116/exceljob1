"""SQLite 저장소. 모든 쿼리는 파라미터 바인딩만 사용한다."""
import os
import sqlite3
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
DB_PATH = Path(os.environ.get("APP_DB", BASE / "data" / "app.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS articles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pub_date TEXT NOT NULL,           -- YYYY-MM-DD
    seq INTEGER,
    category TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL,
    reporter TEXT NOT NULL,
    deep INTEGER NOT NULL DEFAULT 0,  -- 심층
    selfa INTEGER NOT NULL DEFAULT 0, -- 자체A
    selfb INTEGER NOT NULL DEFAULT 0, -- 자체B
    ext INTEGER NOT NULL DEFAULT 0,   -- 외부원고
    req INTEGER NOT NULL DEFAULT 0,   -- 요청(광고)
    source TEXT,
    uploaded_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_art_date ON articles(pub_date);
CREATE INDEX IF NOT EXISTS ix_art_rep ON articles(reporter);

-- 기자-부서 이력: start_date 이후 해당 부서 소속. 같은 기자에 여러 행 = 인사이동 이력
CREATE TABLE IF NOT EXISTS reporter_dept (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    reporter TEXT NOT NULL,
    dept TEXT NOT NULL,
    start_date TEXT NOT NULL DEFAULT '2000-01-01',
    UNIQUE(reporter, start_date)
);
"""

DEPT_SQL = (
    "COALESCE((SELECT d.dept FROM reporter_dept d WHERE d.reporter=a.reporter "
    "AND d.start_date<=a.pub_date ORDER BY d.start_date DESC LIMIT 1), '미지정')"
)


def conn() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    c.executescript(SCHEMA)
    return c
