"""Semantic Scholar provider。"""
from __future__ import annotations

import time
from urllib.parse import quote

import httpx

from .. import cache, config
from ..http import request_json
from ..models import Paper, utcnow
from .base import PaperProvider

BASE_URL = "https://api.semanticscholar.org/graph/v1"
FIELDS = (
    "title,authors,year,venue,externalIds,abstract,citationCount,url,"
    "openAccessPdf"
)


def _headers() -> dict:
    if config.SEMANTIC_SCHOLAR_API_KEY:
        return {"x-api-key": config.SEMANTIC_SCHOLAR_API_KEY}
    return {}


def _count_results(endpoint: str, data: object) -> int | None:
    """从响应里提取条目数（列表型接口），详情型返回 None。"""
    if not isinstance(data, dict):
        return None
    if "data" in data and isinstance(data["data"], list):
        return len(data["data"])
    if "results" in data and isinstance(data["results"], list):
        return len(data["results"])
    return None


def _to_paper(item: dict) -> Paper:
    external = item.get("externalIds") or {}
    oa = item.get("openAccessPdf") or {}
    return Paper(
        title=item.get("title") or "(untitled)",
        authors=[a.get("name", "") for a in item.get("authors") or []],
        year=item.get("year"),
        venue=item.get("venue") or None,
        doi=external.get("DOI"),
        abstract=item.get("abstract"),
        citation_count=item.get("citationCount"),
        url=item.get("url"),
        pdf_url=oa.get("url"),
        source="semantic_scholar",
        source_id=item.get("paperId") or "",
        source_url=f"{BASE_URL}/paper/{item.get('paperId')}",
        retrieved_at=utcnow(),
    )


class SemanticScholarProvider:
    name = "semantic_scholar"

    def __init__(self) -> None:
        self._client: httpx.AsyncClient | None = None

    async def _get(self, endpoint: str, params: dict) -> object:
        if self._client is None:
            self._client = httpx.AsyncClient(
                headers=_headers(), follow_redirects=True
            )
        cached = cache.get(self.name, endpoint, params)
        if cached is not None:
            cache.log_query(self.name, endpoint, params, status="cache_hit")
            return cached
        start = time.monotonic()
        try:
            data = await request_json(
                self._client, f"{BASE_URL}{endpoint}", params=params
            )
        except Exception as exc:
            cache.log_query(
                self.name, endpoint, params, status="error", error=str(exc)
            )
            raise
        cache.log_query(
            self.name,
            endpoint,
            params,
            status="ok",
            duration_ms=int((time.monotonic() - start) * 1000),
            result_count=_count_results(endpoint, data),
        )
        cache.put(self.name, endpoint, params, data)
        return data

    async def search_papers(
        self, query: str, limit: int = 10, offset: int = 0, year: str | None = None
    ) -> list[Paper]:
        params: dict = {"query": query, "limit": limit, "offset": offset, "fields": FIELDS}
        if year:
            params["year"] = year
        data = await self._get("/paper/search", params)
        items = (data or {}).get("data") or []
        papers = [_to_paper(it) for it in items]
        self._log_papers("/paper/search", params, len(papers))
        return papers

    def _log_papers(self, endpoint: str, params: dict, count: int) -> None:
        """把映射后的 Paper 数量补写进最近一条日志（同线程同事务语义，简化实现）。"""
        from .. import cache as _cache
        # log_query 已写入一条 ok 日志，这里再写一条轻量补充记录会重复；
        # 改为直接更新最近一条同参数日志的 papers_found
        with _cache.closing(_cache._connect()) as conn, conn:
            conn.execute(
                """
                UPDATE query_log SET papers_found = ?
                WHERE id = (
                    SELECT id FROM query_log WHERE provider = ? AND endpoint = ?
                    ORDER BY id DESC LIMIT 1
                )
                """,
                (count, self.name, endpoint),
            )

    async def get_paper(self, paper_id: str) -> Paper | None:
        # paper_id 可能是 DOI（含 /）或外部 id，必须编码后再拼 path
        endpoint = f"/paper/{quote(paper_id, safe='')}"
        data = await self._get(endpoint, {"fields": FIELDS})
        return _to_paper(data) if data else None

    async def get_citations(
        self, paper_id: str, direction: str = "in", limit: int = 20
    ) -> list[Paper]:
        encoded = quote(paper_id, safe="")
        endpoint = (
            f"/paper/{encoded}/citations"
            if direction == "in"
            else f"/paper/{encoded}/references"
        )
        params = {"fields": FIELDS, "limit": limit}
        data = await self._get(endpoint, params)
        items = (data or {}).get("data") or []
        papers = []
        for entry in items:
            raw = entry.get("citingPaper" if direction == "in" else "citedPaper")
            if raw and raw.get("paperId"):
                papers.append(_to_paper(raw))
        return papers


def provider() -> PaperProvider:
    return SemanticScholarProvider()
