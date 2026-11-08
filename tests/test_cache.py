"""cache.py 单测：TTL 过期清理、日志裁剪、统计口径。"""
import time

from academic_mcp import cache


def test_cache_roundtrip_and_ttl(tmp_path, monkeypatch):
    monkeypatch.setattr(cache.config, "CACHE_DB_PATH", str(tmp_path / "c.db"))
    monkeypatch.setattr(cache.config, "CACHE_TTL_SECONDS", 3600)

    cache.put("p", "/e", {"q": "x"}, {"hits": 1})
    assert cache.get("p", "/e", {"q": "x"}) == {"hits": 1}
    # 不同参数不命中
    assert cache.get("p", "/e", {"q": "y"}) is None

    # 过期后不命中，且触发清理
    monkeypatch.setattr(cache.config, "CACHE_TTL_SECONDS", 0)
    assert cache.get("p", "/e", {"q": "x"}) is None
    # 过期条目已被清理
    assert cache.stats()["cache_entries"] == 0


def test_log_query_and_stats(tmp_path, monkeypatch):
    monkeypatch.setattr(cache.config, "CACHE_DB_PATH", str(tmp_path / "c.db"))

    cache.log_query("p", "/e", {"q": "a"}, status="ok", duration_ms=10)
    cache.log_query("p", "/e", {"q": "b"}, status="cache_hit")
    cache.log_query("p", "/e", {"q": "c"}, status="error", error="boom")

    queries = cache.recent_queries()
    assert len(queries) == 3
    assert queries[0]["status"] == "error"  # 最新在前

    stats = cache.stats()
    assert stats["total_queries"] == 3
    assert stats["ok_queries"] == 1
    assert stats["failed_queries"] == 1  # cache_hit 不算失败
    assert stats["cache_hit_queries"] == 1
    assert stats["by_provider"][0]["provider"] == "p"
    assert stats["by_provider"][0]["queries"] == 3
    assert "trend_24h" in stats


def test_log_trimmed_to_max(tmp_path, monkeypatch):
    monkeypatch.setattr(cache.config, "CACHE_DB_PATH", str(tmp_path / "c.db"))
    monkeypatch.setattr(cache, "LOG_MAX_ROWS", 10)
    for i in range(15):
        cache.log_query("p", "/e", {"i": i})
    assert len(cache.recent_queries(limit=100)) == 10
