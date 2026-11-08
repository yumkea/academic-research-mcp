"""OpenAlex provider（论文检索 + 作者检索）。"""
from __future__ import annotations

import time
from contextlib import closing

import httpx

from .. import cache, config
from ..http import request_json
from ..models import Author, Paper, utcnow
from .base import AuthorProvider

BASE_URL = "https://api.openalex.org"


def _count_results(data: object) -> int | None:
    """从响应里提取条目数（列表型接口）。"""
    if not isinstance(data, dict):
        return None
    if "results" in data and isinstance(data["results"], list):
        return len(data["results"])
    return None


def _params(extra: dict) -> dict:
    params = dict(extra)
    if config.OPENALEX_EMAIL:
        params["mailto"] = config.OPENALEX_EMAIL
    if config.OPENALEX_API_KEY:
        params["api_key"] = config.OPENALEX_API_KEY
    return params


def _to_paper(item: dict) -> Paper:
    best = item.get("best_oa_location") or {}
    primary = item.get("primary_location") or {}
    src = primary.get("source") or {}
    venue_name = src.get("display_name")
    return Paper(
        title=item.get("title") or item.get("display_name") or "(untitled)",
        authors=[
            a.get("author", {}).get("display_name", "")
            for a in item.get("authorships") or []
        ],
        year=item.get("publication_year"),
        venue=venue_name,
        doi=(item.get("doi") or "").replace("https://doi.org/", "") or None,
        abstract=None,  # OpenAlex 用 inverted index，在聚合层按需重建
        citation_count=item.get("cited_by_count"),
        url=item.get("id"),
        pdf_url=best.get("pdf_url"),
        source="openalex",
        source_id=item.get("id") or "",
        source_url=item.get("id") or "",
        retrieved_at=utcnow(),
    )


_COUNTRIES = None


def _normalize_work_id(paper_id: str) -> str | None:
    """归一化为 OpenAlex work 路径段：DOI 用 doi: 前缀，W 开头用纯 id。"""
    pid = (paper_id or "").strip()
    if not pid:
        return None
    pid = pid.replace("https://openalex.org/", "").replace("http://openalex.org/", "")
    if pid.lower().startswith("doi:"):
        return f"doi:{pid[4:].strip()}"
    if pid.startswith("10."):  # 裸 DOI
        return f"doi:{pid}"
    if pid.upper().startswith("W") and pid[1:].isdigit():
        return pid.upper()
    return None


def _reconstruct_abstract(item: dict) -> str | None:
    index = item.get("abstract_inverted_index")
    if not index:
        return None
    positions: list[tuple[int, str]] = []
    for word, idxs in index.items():
        positions.extend((i, word) for i in idxs)
    positions.sort()
    return " ".join(word for _, word in positions)


class OpenAlexProvider:
    name = "openalex"

    def __init__(self) -> None:
        self._client = httpx.AsyncClient(follow_redirects=True)

    async def _get(self, endpoint: str, params: dict) -> object:
        cached = cache.get(self.name, endpoint, params)
        if cached is not None:
            cache.log_query(self.name, endpoint, params, status="cache_hit")
            return cached
        start = time.monotonic()
        try:
            data = await request_json(
                self._client, f"{BASE_URL}{endpoint}", params=_params(params)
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
            result_count=_count_results(data),
        )
        cache.put(self.name, endpoint, params, data)
        return data

    async def get_paper(self, paper_id: str) -> Paper | None:
        """支持 DOI、OpenAlex id（W…）、完整 OpenAlex URL。"""
        key = _normalize_work_id(paper_id)
        if key is None:
            return None
        try:
            data = await self._get(f"/works/{key}", {})
        except Exception:
            return None
        if not data:
            return None
        paper = _to_paper(data)
        paper.abstract = _reconstruct_abstract(data)
        return paper

    async def get_citations(
        self, paper_id: str, direction: str = "in", limit: int = 20
    ) -> list[Paper]:
        """direction="in"：引用该文的文献（filter=cites:W…）；"out"：其参考文献。"""
        work = await self.get_paper(paper_id)
        if work is None:
            return []
        work_id = (work.source_id or "").split("/")[-1]
        if not work_id:
            return []

        if direction == "in":
            data = await self._get(
                "/works", {"filter": f"cites:{work_id}", "per-page": limit}
            )
            items = (data or {}).get("results") or []
        else:
            raw = await self._get(f"/works/{work_id}", {})
            refs = [
                (r or "").split("/")[-1]
                for r in (raw or {}).get("referenced_works") or []
            ][:50]
            if not refs:
                return []
            data = await self._get(
                "/works", {"filter": f"openalex_id:{'|'.join(refs)}", "per-page": limit}
            )
            items = (data or {}).get("results") or []

        papers = [_to_paper(it) for it in items]
        for paper, item in zip(papers, items):
            paper.abstract = _reconstruct_abstract(item)
        self._log_papers("/works", len(papers))
        return papers

    def _log_papers(self, endpoint: str, count: int) -> None:
        """把映射后的 Paper 数量补写进最近一条日志。"""
        with closing(cache._connect()) as conn, conn:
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

    async def search_papers(
        self, query: str, limit: int = 10, offset: int = 0, year: str | None = None
    ) -> list[Paper]:
        params: dict = {"search": query, "per-page": limit, "page": offset // max(limit, 1) + 1}
        if year:
            params["filter"] = f"publication_year:{year}"
        data = await self._get("/works", params)
        items = (data or {}).get("results") or []
        papers = [_to_paper(it) for it in items]
        for paper, raw in zip(papers, items):
            paper.abstract = _reconstruct_abstract(raw)
        self._log_papers("/works", len(papers))
        return papers

    async def get_author_works(
        self, author_id: str, limit: int = 20, offset: int = 0, year: str | None = None
    ) -> list[Paper]:
        filter_value = f"author.id:{author_id}"
        if year:
            filter_value += f",publication_year:{year}"
        params = {
            "filter": filter_value,
            "per-page": limit,
            "page": offset // max(limit, 1) + 1,
        }
        data = await self._get("/works", params)
        items = (data or {}).get("results") or []
        papers = [_to_paper(it) for it in items]
        for paper, raw in zip(papers, items):
            paper.abstract = _reconstruct_abstract(raw)
        self._log_papers("/works", len(papers))
        return papers

    async def search_authors(self, query: str, limit: int = 10) -> list[Author]:
        params = {"search": query, "per-page": limit}
        data = await self._get("/authors", params)
        items = (data or {}).get("results") or []
        return [
            Author(
                name=a.get("display_name") or "",
                author_id=a.get("id"),
                affiliation=(
                    (a.get("last_known_institution") or {}).get("display_name")
                ),
                works_count=a.get("works_count"),
                citation_count=a.get("cited_by_count"),
                url=a.get("id"),
                source="openalex",
                source_url=a.get("id") or "",
            )
            for a in items
        ]


def provider() -> OpenAlexProvider:
    return OpenAlexProvider()
