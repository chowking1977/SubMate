"""SQLite 存储层：projects / segments / jobs / settings / glossary。"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from ..config import DEFAULT_SETTINGS, db_path

_local = threading.local()
_write_lock = threading.RLock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL,
    media_path    TEXT NOT NULL,
    duration      REAL NOT NULL DEFAULT 0,
    language      TEXT NOT NULL DEFAULT 'en',
    asr_model     TEXT NOT NULL DEFAULT 'base.en',
    source_lang   TEXT NOT NULL DEFAULT 'en',
    status        TEXT NOT NULL DEFAULT 'new',
    error         TEXT,
    media_hash    TEXT,
    created_at    REAL NOT NULL,
    updated_at    REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS segments (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id    INTEGER NOT NULL,
    idx           INTEGER NOT NULL,
    start         REAL NOT NULL,
    end           REAL NOT NULL,
    text          TEXT NOT NULL DEFAULT '',
    translation   TEXT NOT NULL DEFAULT '',
    source        TEXT NOT NULL DEFAULT 'asr',
    created_at    REAL NOT NULL,
    updated_at    REAL NOT NULL,
    FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_segments_project ON segments(project_id, idx);

CREATE TABLE IF NOT EXISTS jobs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id    INTEGER,
    kind          TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'queued',
    progress      REAL NOT NULL DEFAULT 0,
    message       TEXT NOT NULL DEFAULT '',
    error         TEXT,
    params        TEXT NOT NULL DEFAULT '{}',
    result        TEXT,
    created_at    REAL NOT NULL,
    started_at    REAL,
    finished_at   REAL
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS glossary (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    source     TEXT NOT NULL,
    target     TEXT NOT NULL,
    note       TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_glossary_source ON glossary(source);
"""


def _connect() -> sqlite3.Connection:
    path = db_path()
    conn = sqlite3.connect(str(path), timeout=30, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def get_conn() -> sqlite3.Connection:
    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = _connect()
        _local.conn = conn
    return conn


@contextmanager
def tx():
    """写事务（同进程串行化，避免 SQLite 忙等待）。"""
    with _write_lock:
        conn = get_conn()
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        else:
            conn.execute("COMMIT")


def init_db() -> None:
    with _write_lock:
        conn = get_conn()
        conn.executescript(SCHEMA)
        # 升级兼容：旧库补 projects.source_lang（默认英文源，不影响已有项目）
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(projects)")}
        if "source_lang" not in columns:
            conn.execute(
                "ALTER TABLE projects ADD COLUMN source_lang TEXT NOT NULL DEFAULT 'en'")
        for key, value in DEFAULT_SETTINGS.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings(key, value) VALUES(?,?)", (key, value)
            )


def reset_connection() -> None:
    """测试切换数据库时清掉线程内连接。"""
    conn = getattr(_local, "conn", None)
    if conn is not None:
        try:
            conn.close()
        finally:
            _local.conn = None


# ---------------------------------------------------------------- settings

def get_settings() -> Dict[str, str]:
    rows = get_conn().execute("SELECT key, value FROM settings").fetchall()
    merged = dict(DEFAULT_SETTINGS)
    merged.update({r["key"]: r["value"] for r in rows})
    return merged


def get_setting(key: str, default: str = "") -> str:
    row = get_conn().execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    if row is None:
        return DEFAULT_SETTINGS.get(key, default)
    return row["value"]


def set_settings(values: Dict[str, Any]) -> Dict[str, str]:
    if not values:
        return get_settings()
    with tx() as conn:
        for key, value in values.items():
            if key not in DEFAULT_SETTINGS:
                continue
            conn.execute(
                "INSERT INTO settings(key, value) VALUES(?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, "" if value is None else str(value)),
            )
    return get_settings()


# ---------------------------------------------------------------- projects

def _project_row(row: sqlite3.Row) -> Dict[str, Any]:
    d = dict(row)
    d["media_name"] = Path(d["media_path"]).name
    return d


def create_project(
    name: str,
    media_path: str,
    duration: float,
    language: str = "en",
    asr_model: str = "base.en",
    source_lang: str = "en",
) -> Dict[str, Any]:
    now = time.time()
    with tx() as conn:
        cur = conn.execute(
            "INSERT INTO projects(name, media_path, duration, language, asr_model,"
            " source_lang, status, created_at, updated_at)"
            " VALUES(?,?,?,?,?,?,'new',?,?)",
            (name, media_path, duration, language, asr_model, source_lang, now, now),
        )
        pid = int(cur.lastrowid)
    return get_project(pid)


def get_project(pid: int) -> Optional[Dict[str, Any]]:
    row = get_conn().execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()
    if row is None:
        return None
    return _project_row(row)


def list_projects() -> List[Dict[str, Any]]:
    rows = get_conn().execute(
        "SELECT p.*, (SELECT COUNT(*) FROM segments s WHERE s.project_id=p.id) AS segment_count"
        " FROM projects p ORDER BY p.updated_at DESC"
    ).fetchall()
    return [_project_row(r) for r in rows]


def unique_project_name(base: str) -> str:
    """批量导入同名文件时按 (2)(3) 递增，避免覆盖。"""
    names = {
        r["name"]
        for r in get_conn().execute("SELECT name FROM projects").fetchall()
    }
    if base not in names:
        return base
    i = 2
    while "%s (%d)" % (base, i) in names:
        i += 1
    return "%s (%d)" % (base, i)


def update_project(pid: int, **fields: Any) -> Optional[Dict[str, Any]]:
    allowed = {
        "name", "media_path", "duration", "language", "asr_model",
        "status", "error", "media_hash",
    }
    sets = {k: v for k, v in fields.items() if k in allowed}
    if not sets:
        return get_project(pid)
    sets["updated_at"] = time.time()
    cols = ", ".join("%s=?" % k for k in sets)
    with tx() as conn:
        conn.execute(
            "UPDATE projects SET %s WHERE id=?" % cols, tuple(sets.values()) + (pid,)
        )
    return get_project(pid)


def delete_project(pid: int) -> bool:
    with tx() as conn:
        conn.execute("DELETE FROM segments WHERE project_id=?", (pid,))
        conn.execute("DELETE FROM jobs WHERE project_id=?", (pid,))
        cur = conn.execute("DELETE FROM projects WHERE id=?", (pid,))
    return cur.rowcount > 0


def touch_project(pid: int) -> None:
    with tx() as conn:
        conn.execute("UPDATE projects SET updated_at=? WHERE id=?", (time.time(), pid))


# ---------------------------------------------------------------- segments

def _seg_row(row: sqlite3.Row) -> Dict[str, Any]:
    return dict(row)


def list_segments(pid: int) -> List[Dict[str, Any]]:
    rows = get_conn().execute(
        "SELECT * FROM segments WHERE project_id=? ORDER BY idx ASC", (pid,)
    ).fetchall()
    return [_seg_row(r) for r in rows]


def get_segment(pid: int, sid: int) -> Optional[Dict[str, Any]]:
    row = get_conn().execute(
        "SELECT * FROM segments WHERE project_id=? AND id=?", (pid, sid)
    ).fetchone()
    return _seg_row(row) if row else None


def replace_segments(pid: int, items: Iterable[Dict[str, Any]], source: str = "asr") -> int:
    """整体替换项目字幕（转写/批量重跑时使用）。"""
    now = time.time()
    rows = list(items)
    with tx() as conn:
        conn.execute("DELETE FROM segments WHERE project_id=?", (pid,))
        for i, item in enumerate(rows):
            conn.execute(
                "INSERT INTO segments(project_id, idx, start, end, text, translation,"
                " source, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    pid, i,
                    float(item["start"]), float(item["end"]),
                    item.get("text", ""), item.get("translation", ""),
                    item.get("source", source), now, now,
                ),
            )
        conn.execute("UPDATE projects SET updated_at=?, status='ready' WHERE id=?", (now, pid))
    return len(rows)


def update_segment(pid: int, sid: int, **fields: Any) -> Optional[Dict[str, Any]]:
    allowed = {"start", "end", "text", "translation", "idx"}
    sets = {k: v for k, v in fields.items() if k in allowed}
    if not sets:
        return get_segment(pid, sid)
    sets["updated_at"] = time.time()
    cols = ", ".join("%s=?" % k for k in sets)
    with tx() as conn:
        conn.execute(
            "UPDATE segments SET %s WHERE project_id=? AND id=?" % cols,
            tuple(sets.values()) + (pid, sid),
        )
        conn.execute("UPDATE projects SET updated_at=? WHERE id=?", (time.time(), pid))
    return get_segment(pid, sid)


def delete_segment(pid: int, sid: int) -> bool:
    with tx() as conn:
        cur = conn.execute(
            "DELETE FROM segments WHERE project_id=? AND id=?", (pid, sid)
        )
        renumber(conn, pid)
    return cur.rowcount > 0


def insert_segment(
    pid: int, after_idx: int, start: float, end: float, text: str,
    translation: str = "", source: str = "manual",
) -> Dict[str, Any]:
    now = time.time()
    with tx() as conn:
        conn.execute(
            "UPDATE segments SET idx = idx + 1 WHERE project_id=? AND idx > ?",
            (pid, after_idx),
        )
        cur = conn.execute(
            "INSERT INTO segments(project_id, idx, start, end, text, translation,"
            " source, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (pid, after_idx + 1, start, end, text, translation, source, now, now),
        )
        sid = int(cur.lastrowid)
        conn.execute("UPDATE projects SET updated_at=? WHERE id=?", (now, pid))
    return get_segment(pid, sid)


def renumber(conn: sqlite3.Connection, pid: int) -> None:
    rows = conn.execute(
        "SELECT id FROM segments WHERE project_id=? ORDER BY idx ASC, start ASC", (pid,)
    ).fetchall()
    for i, row in enumerate(rows):
        conn.execute("UPDATE segments SET idx=? WHERE id=?", (i, row["id"]))


def bulk_set_segments(pid: int, items: List[Dict[str, Any]]) -> None:
    """编辑器批量写回（合并/拆分/全局偏移）。items 需带 id。"""
    now = time.time()
    with tx() as conn:
        for i, item in enumerate(items):
            conn.execute(
                "UPDATE segments SET idx=?, start=?, end=?, text=?, translation=?,"
                " updated_at=? WHERE project_id=? AND id=?",
                (
                    i, float(item["start"]), float(item["end"]),
                    item.get("text", ""), item.get("translation", ""),
                    now, pid, int(item["id"]),
                ),
            )
        conn.execute("UPDATE projects SET updated_at=? WHERE id=?", (now, pid))


# ---------------------------------------------------------------- jobs

def create_job(kind: str, project_id: Optional[int], params: Dict[str, Any]) -> Dict[str, Any]:
    now = time.time()
    with tx() as conn:
        cur = conn.execute(
            "INSERT INTO jobs(project_id, kind, status, progress, message, params,"
            " created_at) VALUES(?,?, 'queued', 0, '', ?, ?)",
            (project_id, kind, json.dumps(params), now),
        )
        jid = int(cur.lastrowid)
    return get_job(jid)


def get_job(jid: int) -> Optional[Dict[str, Any]]:
    row = get_conn().execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone()
    if row is None:
        return None
    d = dict(row)
    d["params"] = json.loads(d["params"] or "{}")
    d["result"] = json.loads(d["result"]) if d["result"] else None
    return d


def list_jobs(limit: int = 50) -> List[Dict[str, Any]]:
    rows = get_conn().execute(
        "SELECT * FROM jobs ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
    out = []
    for row in rows:
        d = dict(row)
        d["params"] = json.loads(d["params"] or "{}")
        d["result"] = json.loads(d["result"]) if d["result"] else None
        out.append(d)
    return out


def update_job(jid: int, **fields: Any) -> None:
    allowed = {
        "status", "progress", "message", "error", "result",
        "started_at", "finished_at",
    }
    sets = {k: v for k, v in fields.items() if k in allowed}
    if not sets:
        return
    if "result" in sets and not isinstance(sets["result"], str):
        sets["result"] = json.dumps(sets["result"], ensure_ascii=False)
    cols = ", ".join("%s=?" % k for k in sets)
    with tx() as conn:
        conn.execute("UPDATE jobs SET %s WHERE id=?" % cols, tuple(sets.values()) + (jid,))


def fail_stale_jobs() -> int:
    """进程重启后把挂起的任务标记为中断，避免前端卡在 running。"""
    with tx() as conn:
        cur = conn.execute(
            "UPDATE jobs SET status='failed', error='服务重启导致任务中断',"
            " finished_at=? WHERE status IN ('queued','running')",
            (time.time(),),
        )
    return cur.rowcount


# ---------------------------------------------------------------- glossary

def list_glossary() -> List[Dict[str, Any]]:
    rows = get_conn().execute("SELECT * FROM glossary ORDER BY id ASC").fetchall()
    return [dict(r) for r in rows]


def upsert_glossary(source: str, target: str, note: str = "") -> Dict[str, Any]:
    now = time.time()
    with tx() as conn:
        conn.execute(
            "INSERT INTO glossary(source, target, note, created_at) VALUES(?,?,?,?)"
            " ON CONFLICT(source) DO UPDATE SET target=excluded.target, note=excluded.note",
            (source, target, note, now),
        )
    row = get_conn().execute("SELECT * FROM glossary WHERE source=?", (source,)).fetchone()
    return dict(row)


def delete_glossary(gid: int) -> bool:
    with tx() as conn:
        cur = conn.execute("DELETE FROM glossary WHERE id=?", (gid,))
    return cur.rowcount > 0
