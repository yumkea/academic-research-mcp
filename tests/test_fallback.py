"""OpenAlex 作为 S2 兜底源的测试（无需 S2 Key）。"""

from academic_mcp import aggregator
from academic_mcp.models import Paper, utcnow


class BrokenS2:
    """模拟无 Key / 被限流的 Semantic Scholar。"""

    name = "semantic_scholar"

    async def get_paper(self, paper_id):
        raise RuntimeError("429 rate limited")

    async def get_citations(self, paper_id, direction, limit):
        raise RuntimeError("429 rate limited")


class FakeOA:
    name = "openalex"

    def __init__(self):
        self.calls = []

    async def get_paper(self, paper_id):
        self.calls.append(("get_paper", paper_id))
        return Paper(
            title="Fallback Paper", source="openalex", source_id="W123",
            source_url="https://openalex.org/W123", retrieved_at=utcnow(),
        )

    async def get_citations(self, paper_id, direction, limit):
        self.calls.append(("get_citations", direction))
        if direction == "in":
            return [Paper(title="Citing", source="openalex", source_id="W1",
                          source_url="u", retrieved_at=utcnow())]
        return []


def test_get_paper_falls_back_to_openalex(monkeypatch):
    providers = aggregator._get_providers()
    monkeypatch.setitem(providers, "S2", BrokenS2())
    fake = FakeOA()
    monkeypatch.setitem(providers, "OA", fake)

    import asyncio

    paper, err = asyncio.run(aggregator.get_paper_unified("10.1/x"))
    assert paper is not None
    assert paper.source == "openalex"   # 已回退
    assert err is None


def test_get_citations_falls_back_to_openalex(monkeypatch):
    providers = aggregator._get_providers()
    monkeypatch.setitem(providers, "S2", BrokenS2())
    fake = FakeOA()
    monkeypatch.setitem(providers, "OA", fake)

    import asyncio

    papers, err = asyncio.run(aggregator.get_citations_unified("10.1/x", "in", 5))
    assert len(papers) == 1
    assert papers[0].source == "openalex"


def test_both_sources_fail_reports_error(monkeypatch):
    class BrokenOA(BrokenS2):
        name = "openalex"

    providers = aggregator._get_providers()
    monkeypatch.setitem(providers, "S2", BrokenS2())
    monkeypatch.setitem(providers, "OA", BrokenOA())

    import asyncio

    paper, err = asyncio.run(aggregator.get_paper_unified("10.1/x"))
    assert paper is None
    assert err and "429" in err


def test_normalize_work_id():
    from academic_mcp.providers.openalex import _normalize_work_id

    assert _normalize_work_id("10.1109/SP54263.2024.00062") == "doi:10.1109/SP54263.2024.00062"
    assert _normalize_work_id("doi:10.1234/abc") == "doi:10.1234/abc"
    assert _normalize_work_id("https://openalex.org/W4402264091") == "W4402264091"
    assert _normalize_work_id("W4402264091") == "W4402264091"
    assert _normalize_work_id("arXiv:2301.00001") is None
