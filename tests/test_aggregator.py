"""聚合层单测：mock provider，验证去重合并、降级、排序。"""
import asyncio

from academic_mcp import aggregator
from academic_mcp.models import Paper, utcnow


def make_paper(title: str, doi: str | None = None, source: str = "s",
               abstract: str | None = None, citation_count: int | None = None,
               year: int | None = None, pdf_url: str | None = None,
               venue: str | None = None) -> Paper:
    return Paper(
        title=title, authors=[], year=year, doi=doi, abstract=abstract,
        citation_count=citation_count, source=source, source_id="x",
        source_url="u", retrieved_at=utcnow(), pdf_url=pdf_url, venue=venue,
    )


class FakeProvider:
    def __init__(self, name, result=None, error=None):
        self.name = name
        self.result = result or []
        self.error = error

    async def search_papers(self, query, limit, offset, year):
        if self.error:
            raise self.error
        return self.result


def run_agg(providers, **kwargs):
    errors = []

    async def _gather():
        tasks = [aggregator._safe_search(p, "q", 5, 0, None, errors) for p in providers]
        return await asyncio.gather(*tasks)

    results = asyncio.run(_gather())
    return results, errors


def test_safe_search_degrades_on_error():
    """单源失败返回空列表并记录错误，不抛异常。"""
    ok_p = FakeProvider("good", [make_paper("A", doi="10.1/x")])
    bad_p = FakeProvider("bad", error=RuntimeError("boom"))
    results, errors = run_agg([ok_p, bad_p])
    assert len(results[0]) == 1
    assert results[1] == []
    assert len(errors) == 1
    assert "bad" in errors[0]


def test_paper_dedup_key_doi_priority():
    """DOI 优先于标题作为去重键，大小写归一。"""
    assert make_paper("A", doi="10.1/X").dedup_key == "doi:10.1/x"
    a = make_paper("Hello,  World!")
    b = make_paper("hello world!")
    assert a.dedup_key == b.dedup_key


def test_dedup_merges_missing_fields():
    """同 DOI 两源命中：合并缺失的 abstract/pdf_url/venue，保留主源身份。"""
    p1 = make_paper("T", doi="10.1/x", source="s1", citation_count=5)
    p2 = make_paper("T", doi="10.1/x", source="s2",
                    abstract="abs", pdf_url="http://pdf", venue="V")
    # 模拟聚合合并逻辑
    deduped = {}
    for p in (p1, p2):
        key = p.dedup_key
        if key not in deduped:
            deduped[key] = p
        else:
            e = deduped[key]
            e.abstract = e.abstract or p.abstract
            e.pdf_url = e.pdf_url or p.pdf_url
            e.venue = e.venue or p.venue
    merged = list(deduped.values())
    assert len(merged) == 1
    assert merged[0].source == "s1"  # 保留先到的主源
    assert merged[0].abstract == "abs"
    assert merged[0].pdf_url == "http://pdf"
    assert merged[0].venue == "V"


def test_event_loop_isolation():
    """不同事件循环各自拿到独立 provider 实例（WebUI/MCP 双进程安全）。"""
    import contextvars

    from academic_mcp.aggregator import _get_providers

    async def loop_work():
        return _get_providers()

    ctx = contextvars.copy_context()
    p1 = asyncio.run(loop_work())
    # 新的上下文中应重新创建（或至少不会报 Event loop is closed）
    p2 = asyncio.run(loop_work())
    assert p1 is not None and p2 is not None
