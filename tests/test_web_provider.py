"""Web provider 级联与相关性判定测试（不调用真实网络）。"""
import pytest

from academic_mcp.models import WebResult
from academic_mcp.providers import web_search as W


class FakeProvider:
    def __init__(self, name, results=None, error=None):
        self.name = name
        self.results = results or []
        self.error = error

    async def search(self, query, limit=5):
        if self.error:
            raise self.error
        return self.results

    async def extract(self, url):
        return self.results[0] if self.results else None


def r(title, snippet="", url=""):
    return WebResult(title=title, url=url or "https://x.test", snippet=snippet, source="fake")


def test_cascade_uses_first_good_source():
    p = W.HybridWebProvider([
        FakeProvider("first", [r("TrustZone attack paper")]),
        FakeProvider("second", [r("other")]),
    ])
    import asyncio

    out = asyncio.run(p.search("TrustZone attack", 5))
    assert len(out) == 1
    assert p.last_used == "first"


def test_cascade_falls_back_on_error():
    p = W.HybridWebProvider([
        FakeProvider("bad", error=RuntimeError("timeout")),
        FakeProvider("good", [r("TrustZone side channel paper")]),
    ])
    import asyncio

    out = asyncio.run(p.search("TrustZone side channel", 5))
    assert len(out) == 1 and p.last_used == "good"
    assert any("bad" in w for w in p.last_warnings)


def test_cascade_rejects_irrelevant_results():
    """上游返回热点页（与查询词无重合）时自动切下一个源。"""
    p = W.HybridWebProvider([
        FakeProvider("searxng", [r("Where intelligence goes next", url="https://arm.com")]),
        FakeProvider("tavily", [r("TrustZone side channel attack on ARM", url="https://paper.test")]),
    ])
    import asyncio

    out = asyncio.run(p.search("TrustZone side channel attack", 5))
    assert p.last_used == "tavily"
    assert any("不相关" in w for w in p.last_warnings)


def test_relevance_coverage():
    # 覆盖 ≥2 个查询词即认为相关（允许部分关键词缺失）
    good = [r("Side channel attack demo", url="https://github.com/x")]
    assert W._results_relevant(good, "TrustZone side channel attack github") is True
    # 只有 1 个词重合 → 判为风控/热点页
    junk = [r("Where intelligence goes next Arm", url="https://arm.com")]
    assert W._results_relevant(junk, "TrustZone side channel attack") is False
    # 纯中文查询不做启发式判定
    assert W._results_relevant(junk, "侧信道攻击研究") is True
    # 词典/释义降级页：命中通用词但漏掉全部技术词，仍应判为不相关
    dictionary = [
        r("TRUSTED Definition & Meaning", url="https://www.merriam-webster.com/dictionary/trusted"),
        r("TRUSTED | English meaning", url="https://dictionary.cambridge.org/dictionary/english/trusted"),
        r("Trusted Health — Get matched to flexible jobs", url="https://www.trustedhealth.com/"),
    ]
    assert W._results_relevant(
        dictionary, "trusted execution environment neural processing unit paper"
    ) is False


def test_get_web_provider_modes(monkeypatch):
    from academic_mcp import config

    monkeypatch.setattr(config, "SEARXNG_URL", "http://127.0.0.1:8888")
    monkeypatch.setattr(config, "TAVILY_API_KEY", "fake")

    monkeypatch.setattr(config, "WEB_SEARCH_PROVIDER", "auto")
    p = W.get_web_provider()
    assert isinstance(p, W.HybridWebProvider)
    assert [x.name for x in p.providers] == ["searxng", "tavily"]

    monkeypatch.setattr(config, "WEB_SEARCH_PROVIDER", "searxng")
    assert isinstance(W.get_web_provider(), W.SearXNGWebProvider)

    monkeypatch.setattr(config, "WEB_SEARCH_PROVIDER", "tavily")
    assert isinstance(W.get_web_provider(), W.TavilyWebProvider)


def test_searxng_search_params_use_science_categories(monkeypatch):
    """学术引擎位于 science 分类；provider 必须自动带上，否则 general 分类查不到。"""
    import httpx

    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(dict(request.url.params))
        return httpx.Response(200, json={"query": "q", "results": []})

    p = W.SearXNGWebProvider()
    p._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    import asyncio

    asyncio.run(p.search("TrustZone NPU", 5))
    assert captured.get("format") == "json"
    assert "science" in captured.get("categories", "")


def test_extract_text_from_html():
    raw = """<html><head><title>Test Page</title><style>.x{}</style></head>
    <body><script>alert(1)</script><nav>menu</nav>
    <h1>TrustZone</h1><p>Side channel &amp; attack</p><footer>foot</footer></body></html>"""
    title, text = W.extract_text_from_html(raw)
    assert title == "Test Page"
    assert "TrustZone" in text and "Side channel & attack" in text
    assert "alert" not in text and "menu" not in text and "foot" not in text
