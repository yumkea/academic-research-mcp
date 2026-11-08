"""SQLite 缓存 + 检索日志。

缓存 key = (provider, endpoint, 参数规范化哈希)；缓存表同时作为检索日志，
记录原始查询参数与时间，可导出 JSONL 复现检索过程。

并发说明：每次操作独立连接（WAL 模式），用完即关，多线程安全。
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from . import config

LOG_MAX_ROWS = 5000  # query_log 保留上限，写入时裁剪

SCHEMA_VERSION = 2  # 变更 schema 时 +1，旧库自动重建

_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS meta (
        key TEXT PRIMARY KEY, value TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS cache (
        key TEXT PRIMARY KEY,
        provider TEXT NOT NULL,
        endpoint TEXT NOT NULL,
        params TEXT NOT NULL,
        payload TEXT NOT NULL,
        created_at REAL NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS query_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        provider TEXT NOT NULL,
        endpoint TEXT NOT NULL,
        params TEXT NOT NULL,
        status TEXT NOT NULL,
        error TEXT,
        duration_ms INTEGER,
        result_count INTEGER,
        papers_found INTEGER,
        created_at REAL NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS rate_limit (
        host TEXT PRIMARY KEY,
        "limit" INTEGER,
        remaining INTEGER,
        reset_at REAL,
        updated_at REAL NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_query_log_created ON query_log(created_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_cache_created ON cache(created_at)",
)


def _connect() -> sqlite3.Connection:
    path = Path(config.CACHE_DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.execute("PRAGMA journal_mode=WAL")
    has_meta = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='meta'"
    ).fetchone()
    if not has_meta:
        # 旧版库（有 cache/query_log 但没有 meta）：schema 变更，重建
        conn.executescript(
            "DROP TABLE IF EXISTS cache; DROP TABLE IF EXISTS query_log;"
            " DROP TABLE IF EXISTS rate_limit;"
        )
    for stmt in _SCHEMA:
        conn.execute(stmt)
    conn.execute(
        "INSERT OR REPLACE INTO meta VALUES ('schema_version', ?)",
        (str(SCHEMA_VERSION),),
    )
    conn.commit()
    return conn


def cache_key(provider: str, endpoint: str, params: dict) -> str:
    canonical = json.dumps(params, sort_keys=True, ensure_ascii=False)
    digest = hashlib.sha256(canonical.encode()).hexdigest()
    return f"{provider}:{endpoint}:{digest}"


def get(provider: str, endpoint: str, params: dict) -> object | None:
    key = cache_key(provider, endpoint, params)
    with closing(_connect()) as conn, conn:
        row = conn.execute(
            "SELECT payload, created_at FROM cache WHERE key = ?", (key,)
        ).fetchone()
    if row is None:
        return None
    payload, created_at = row
    if time.time() - created_at > config.CACHE_TTL_SECONDS:
        # 顺手清理过期条目（低频）
        cleanup_expired()
        return None
    return json.loads(payload)


def put(provider: str, endpoint: str, params: dict, payload: object) -> None:
    key = cache_key(provider, endpoint, params)
    with closing(_connect()) as conn, conn:
        conn.execute(
            "INSERT OR REPLACE INTO cache VALUES (?, ?, ?, ?, ?, ?)",
            (
                key,
                provider,
                endpoint,
                json.dumps(params, ensure_ascii=False),
                json.dumps(payload, ensure_ascii=False),
                time.time(),
            ),
        )


def cleanup_expired() -> int:
    """删除超过 TTL 的缓存条目，返回删除数量。"""
    cutoff = time.time() - config.CACHE_TTL_SECONDS
    with closing(_connect()) as conn, conn:
        cur = conn.execute("DELETE FROM cache WHERE created_at < ?", (cutoff,))
        return cur.rowcount


def log_query(
    provider: str,
    endpoint: str,
    params: dict,
    status: str = "ok",
    error: str | None = None,
    duration_ms: int | None = None,
    result_count: int | None = None,
    papers_found: int | None = None,
) -> None:
    """检索日志：每次对外 API 调用都记录，供 WebUI 观察与复现检索过程。

    result_count: API 返回的原始条目数；papers_found: 映射为 Paper 后的条数。
    """
    with closing(_connect()) as conn, conn:
        conn.execute(
            "INSERT INTO query_log (provider, endpoint, params, status, error, duration_ms, result_count, papers_found, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                provider,
                endpoint,
                json.dumps(params, ensure_ascii=False),
                status,
                error,
                duration_ms,
                result_count,
                papers_found,
                time.time(),
            ),
        )
        # 裁剪日志，保留最近 LOG_MAX_ROWS 条
        conn.execute(
            """
            DELETE FROM query_log WHERE id NOT IN (
                SELECT id FROM query_log ORDER BY id DESC LIMIT ?
            )
            """,
            (LOG_MAX_ROWS,),
        )
        # 裁剪日志，保留最近 LOG_MAX_ROWS 条
        conn.execute(
            """
            DELETE FROM query_log WHERE id NOT IN (
                SELECT id FROM query_log ORDER BY id DESC LIMIT ?
            )
            """,
            (LOG_MAX_ROWS,),
        )


def save_rate_limit(
    host: str,
    limit: int | None,
    remaining: int | None,
    reset_at: float | None,
) -> None:
    """记录某 host 的 API 配额快照（每次响应头更新）。"""
    with closing(_connect()) as conn, conn:
        conn.execute(
            "INSERT OR REPLACE INTO rate_limit VALUES (?, ?, ?, ?, ?)",
            (host, limit, remaining, reset_at, time.time()),
        )


def get_rate_limits() -> list[dict]:
    now = time.time()
    with closing(_connect()) as conn:
        rows = conn.execute(
            "SELECT host, \"limit\", remaining, reset_at, updated_at FROM rate_limit"
        ).fetchall()
    return [
        {
            "host": r[0],
            "limit": r[1],
            "remaining": r[2],
            "reset_at": r[3],
            "reset_in_minutes": (
                round((r[3] - now) / 60, 1)
                if r[3] and r[3] > now
                else None
            ),
            "updated_at": r[4],
            "used_percent": (
                round(100 * (r[1] - r[2]) / r[1])
                if r[1] and r[2] is not None and r[1] > 0
                else None
            ),
        }
        for r in rows
    ]
    with closing(_connect()) as conn:
        rows = conn.execute(
            "SELECT provider, endpoint, params, status, error, duration_ms, created_at"
            " FROM query_log ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [
        {
            "provider": r[0],
            "endpoint": r[1],
            "params": json.loads(r[2]),
            "status": r[3],
            "error": r[4],
            "duration_ms": r[5],
            "created_at": r[6],
        }
        for r in rows
    ]


def recent_queries(limit: int = 50) -> list[dict]:
    with closing(_connect()) as conn:
        rows = conn.execute(
            "SELECT provider, endpoint, params, status, error, duration_ms, result_count, papers_found, created_at"
            " FROM query_log ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [
        {
            "provider": r[0],
            "endpoint": r[1],
            "params": json.loads(r[2]),
            "status": r[3],
            "error": r[4],
            "duration_ms": r[5],
            "result_count": r[6],
            "papers_found": r[7],
            "created_at": r[8],
        }
        for r in rows
    ]


def stats() -> dict:
    now = time.time()
    with closing(_connect()) as conn:
        cached = conn.execute("SELECT COUNT(*) FROM cache").fetchone()[0]
        has_log = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='query_log'"
        ).fetchone()
        if not has_log:
            row = (0, 0, 0)
            by_provider: list[tuple] = []
            papers_total = 0
            avg_ms = None
            trend: list[tuple] = []
        else:
            row = conn.execute(
                "SELECT COUNT(*),"
                " SUM(CASE WHEN status = 'ok' THEN 1 ELSE 0 END),"
                " SUM(CASE WHEN status = 'error' THEN 1 ELSE 0 END)"
                " FROM query_log"
            ).fetchone()
            by_provider = conn.execute(
                "SELECT provider, COUNT(*), IFNULL(AVG(duration_ms),0),"
                " IFNULL(SUM(papers_found),0), IFNULL(SUM(result_count),0)"
                " FROM query_log GROUP BY provider"
            ).fetchall()
            papers_total = conn.execute(
                "SELECT IFNULL(SUM(papers_found),0) FROM query_log"
            ).fetchone()[0]
            avg = conn.execute(
                "SELECT AVG(duration_ms) FROM query_log WHERE duration_ms IS NOT NULL"
            ).fetchone()[0]
            avg_ms = round(avg) if avg is not None else None
            trend = conn.execute(
                ""
                "SELECT CAST(created_at/3600 AS INTEGER)*3600 AS hour,"  
                " COUNT(*),"
                " SUM(CASE WHEN status='ok' THEN 1 ELSE 0 END),"
                " SUM(CASE WHEN status='cache_hit' THEN 1 ELSE 0 END),"
                " SUM(CASE WHEN status='error' THEN 1 ELSE 0 END),"
                " IFNULL(SUM(papers_found),0)"
                " FROM query_log WHERE created_at > ?"
                " GROUP BY hour ORDER BY hour",
                (now - 24 * 3600,),
            ).fetchall()
    total, ok, failed = row[0], row[1] or 0, row[2] or 0
    return {
        "cache_entries": cached,
        "total_queries": total,
        "ok_queries": ok,
        "failed_queries": failed,
        "cache_hit_queries": total - ok - failed,
        "papers_total": papers_total,
        "avg_duration_ms": avg_ms,
        "by_provider": [
            {
                "provider": p[0],
                "queries": p[1],
                "avg_ms": round(p[2]) if p[1] else 0,
                "papers": p[3],
                "api_results": p[4],
            }
            for p in by_provider
        ],
        "trend_24h": [
            {"hour": t[0], "total": t[1], "ok": t[2], "cache_hit": t[3],
             "error": t[4], "papers": t[5]}
            for t in trend
        ],
    }
