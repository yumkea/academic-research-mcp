"""聚合层：多源并发查询 → 统一模型 → 去重 → 保留全部来源。"""
from __future__ import annotations

import asyncio
import contextvars

from .models import Paper
from .providers import openalex as oa
from .providers import semantic_scholar as s2
from .providers.base import AuthorProvider, PaperProvider

# 每个事件循环独立的 provider 实例（httpx.AsyncClient 绑定创建时的循环，
# 跨循环复用会报 "Event loop is closed"，MCP server 与 WebUI 各有自己的循环）
_providers: contextvars.ContextVar[dict[str, object] | None] = (
    contextvars.ContextVar("_providers", default=None)
)


def _get_providers() -> dict[str, object]:
    p = _providers.get()
    if p is None:
        p = {"S2": s2.provider(), "OA": oa.provider()}
        _providers.set(p)
    return p


async def _safe_search(paper_provider, query, limit, offset, year, errors):
    try:
        return await paper_provider.search_papers(query, limit, offset, year)
    except Exception as exc:  # 单源失败不影响其他源
        errors.append(f"{paper_provider.name}: {exc}")
        return []


async def search_papers_aggregated(
    query: str,
    limit: int = 10,
    offset: int = 0,
    year: str | None = None,
    sources: list[str] | None = None,
) -> tuple[list[Paper], list[str]]:
    """返回 (去重后的论文列表, 错误信息列表)。

    sources 为 None 时查全部学术源；指定 ["semantic_scholar"] 等可只查单源。
    """
    errors: list[str] = []
    providers = _get_providers()
    s2p: PaperProvider = providers["S2"]  # type: ignore[assignment]
    oap: PaperProvider = providers["OA"]  # type: ignore[assignment]
    tasks = []
    if sources is None or "semantic_scholar" in sources:
        tasks.append(_safe_search(s2p, query, limit, offset, year, errors))
    if sources is None or "openalex" in sources:
        tasks.append(_safe_search(oap, query, limit, offset, year, errors))
    results = await asyncio.gather(*tasks)

    deduped: dict[str, Paper] = {}
    order: list[str] = []
    for papers in results:
        for paper in papers:
            key = paper.dedup_key
            if key not in deduped:
                deduped[key] = paper
                order.append(key)
            else:
                existing = deduped[key]
                # 合并：信息更全的字段优先，DOI 主键不变
                if existing.abstract is None and paper.abstract:
                    existing.abstract = paper.abstract
                if existing.pdf_url is None and paper.pdf_url:
                    existing.pdf_url = paper.pdf_url
                if existing.venue is None and paper.venue:
                    existing.venue = paper.venue

    papers = [deduped[k] for k in order]
    # 有引用数数据的排前，其次按年份降序
    papers.sort(
        key=lambda p: (
            -(p.citation_count or 0),
            -(p.year or 0),
        )
    )
    return papers, errors


async def get_paper_unified(paper_id: str) -> tuple[Paper | None, str | None]:
    """获取单篇详情。S2 优先（元数据更全），失败或无结果时回退 OpenAlex。

    返回 (paper, error)；error 仅在两个源都失败时非空。
    """
    providers = _get_providers()
    errors: list[str] = []
    for key in ("S2", "OA"):
        p = providers[key]
        try:
            paper = await p.get_paper(paper_id)  # type: ignore[attr-defined]
            if paper is not None:
                return paper, None
        except Exception as exc:
            errors.append(f"{p.name}: {exc}")
    return None, "; ".join(errors) or None


async def get_citations_unified(
    paper_id: str, direction: str = "in", limit: int = 20
) -> tuple[list[Paper], str | None]:
    """获取引用/参考文献，S2 优先，失败时回退 OpenAlex（免 Key）。"""
    providers = _get_providers()
    errors: list[str] = []
    for key in ("S2", "OA"):
        p = providers[key]
        try:
            papers = await p.get_citations(paper_id, direction, limit)  # type: ignore[attr-defined]
            if papers:
                return papers, None
        except Exception as exc:
            errors.append(f"{p.name}: {exc}")
    return [], ("; ".join(errors) or None)


async def search_authors_unified(query: str, limit: int = 10):
    oap: AuthorProvider = _get_providers()["OA"]  # type: ignore[assignment]
    return await oap.search_authors(query, limit)


async def get_author_works_unified(
    author_id: str, limit: int = 20, offset: int = 0, year: str | None = None
):
    oap: AuthorProvider = _get_providers()["OA"]  # type: ignore[assignment]
    return await oap.get_author_works(author_id, limit, offset, year)
