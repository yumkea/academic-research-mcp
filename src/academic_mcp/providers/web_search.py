"""可插拔 Web 检索 provider：按 WEB_SEARCH_PROVIDER 环境变量选择实现。

支持：
- tavily  ：官方 API（需 Key，每月免费额度）
- searxng ：自建/本地 SearXNG 实例（免费，需在实例配置中开放 json 格式）
- none    ：禁用

未配置时 search/extract 返回明确的"未配置"提示，而不是抛错。
Brave、AnySearch 等均可按同一接口接入。
"""
from __future__ import annotations

import html
import json
import re

import httpx

from .. import config
from ..http import request_json, request_json_post
from ..models import WebResult


class TavilyWebProvider:
    name = "tavily"

    def __init__(self) -> None:
        self._client = httpx.AsyncClient(follow_redirects=True)

    async def search(self, query: str, limit: int = 5) -> list[WebResult]:
        if not config.TAVILY_API_KEY:
            return []
        # Tavily API 为 POST + JSON body
        data = await request_json_post(
            self._client,
            "https://api.tavily.com/search",
            json_body={"query": query, "max_results": limit},
            headers={"Authorization": f"Bearer {config.TAVILY_API_KEY}"},
        )
        return [
            WebResult(
                title=item.get("title") or "",
                url=item.get("url") or "",
                snippet=item.get("content"),
                source="tavily",
            )
            for item in (data or {}).get("results") or []
        ]

    async def extract(self, url: str) -> WebResult | None:
        if not config.TAVILY_API_KEY:
            return None
        data = await request_json_post(
            self._client,
            "https://api.tavily.com/extract",
            json_body={"urls": url},
            headers={"Authorization": f"Bearer {config.TAVILY_API_KEY}"},
        )
        results = (data or {}).get("results") or []
        if not results:
            return None
        item = results[0]
        return WebResult(
            title=item.get("url") or url,
            url=url,
            content=item.get("raw_content"),
            source="tavily",
        )


# ---------- 纯标准库的正文抽取（无第三方依赖） ----------

_DROP_BLOCKS = re.compile(
    r"<(script|style|noscript|svg|iframe|header|footer|nav|form|aside)\b[^>]*>.*?</\1>",
    re.IGNORECASE | re.DOTALL,
)
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_TAG = re.compile(r"<[^>]+>")
_BLOCK_TAG = re.compile(r"</?(p|div|br|li|tr|h[1-6]|section|article|blockquote)\b[^>]*>", re.I)
_TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_MULTI_NL = re.compile(r"\n{3,}")


def extract_text_from_html(raw: str, max_chars: int = 20000) -> tuple[str | None, str]:
    """返回 (标题, 正文纯文本)。仅做轻量清洗，不引入 readability 依赖。"""
    title_match = _TITLE.search(raw)
    title = html.unescape(title_match.group(1)).strip() if title_match else None

    body = _COMMENT.sub(" ", raw)
    body = _DROP_BLOCKS.sub(" ", body)
    body = _BLOCK_TAG.sub("\n", body)
    body = _TAG.sub(" ", body)
    body = html.unescape(body)
    body = re.sub(r"[ \t\u00a0]+", " ", body)
    body = "\n".join(line.strip() for line in body.splitlines() if line.strip())
    body = _MULTI_NL.sub("\n\n", body).strip()
    return title, body[:max_chars]


class SearXNGWebProvider:
    """连接自建 SearXNG 实例；无需 API Key。

    前提：实例的 settings.yml 中 search.formats 含 json（否则 /search?format=json 返回 403）。
    """

    name = "searxng"

    def __init__(self) -> None:
        self.base = (config.SEARXNG_URL or "http://127.0.0.1:8888").rstrip("/")
        self._client = httpx.AsyncClient(
            follow_redirects=True,
            headers={"User-Agent": "AcademicResearchMCP/0.1 (+searxng)"},
        )

    async def search(self, query: str, limit: int = 5) -> list[WebResult]:
        params = {
            "q": query,
            "format": "json",
            "language": config.SEARXNG_LANGUAGE or "auto",
        }
        # 学术引擎位于 science / scientific publications 分类，默认 general 查不到
        categories = config.SEARXNG_CATEGORIES or "science,scientific publications"
        params["categories"] = categories
        if config.SEARXNG_ENGINES:
            params["engines"] = config.SEARXNG_ENGINES
        data = await request_json(self._client, f"{self.base}/search", params=params)
        results = []
        for item in (data or {}).get("results") or []:
            url = item.get("url")
            if not url:
                continue
            results.append(
                WebResult(
                    title=(item.get("title") or url).strip(),
                    url=url,
                    snippet=(item.get("content") or "").strip() or None,
                    source="searxng",
                )
            )
            if len(results) >= limit:
                break
        return results

    async def extract(self, url: str) -> WebResult | None:
        resp = await self._client.get(url, timeout=config.HTTP_TIMEOUT)
        resp.raise_for_status()
        ctype = resp.headers.get("content-type", "")
        if "html" not in ctype and "text" not in ctype:
            return None
        title, text = extract_text_from_html(resp.text)
        if not text:
            return None
        return WebResult(
            title=title or url,
            url=url,
            content=text,
            source="searxng",
        )


def _relevance_anchor(query: str) -> str | None:
    """提取查询中最长的实词作为相关性锚点，用于识别上游返回的错误/热点页。"""
    tokens = re.findall(r"[A-Za-z0-9][A-Za-z0-9._-]*", query or "")
    tokens = [t.lower() for t in tokens if len(t) >= 4]
    return max(tokens, key=len) if tokens else None


def _results_relevant(results: list[WebResult], query: str) -> bool:
    """查询词覆盖率判据：识别上游风控返回的热点/错误页。

    取查询中的实词（长度≥4），统计结果文本中出现了几个；覆盖率需过半
    （至少 2 个词），否则视为上游风控/词典/热点降级页。纯中文查询不判定。
    """
    tokens = {
        t.lower()
        for t in re.findall(r"[A-Za-z0-9][A-Za-z0-9._-]*", query or "")
        if len(t) >= 4
    }
    if not tokens or not results:
        return True

    text = " ".join(
        f"{r.title or ''} {r.snippet or ''} {r.url or ''}".lower()
        for r in results
    )
    covered = sum(1 for t in tokens if t in text)
    need = max(2, (len(tokens) + 1) // 2)  # 覆盖率过半
    return covered >= need


class HybridWebProvider:
    """级联 Web provider：按优先级依次尝试，前一个无结果/失败/结果不相关时自动切换下一个。

    典型组合：本地 SearXNG（免费）优先 → Tavily（有免费额度）兜底。
    """

    name = "hybrid"

    def __init__(self, providers: list) -> None:
        self.providers = providers
        self.last_warnings: list[str] = []
        self.last_used: str | None = None

    async def search(self, query: str, limit: int = 5) -> list[WebResult]:
        self.last_warnings = []
        self.last_used = None
        for p in self.providers:
            try:
                results = await p.search(query, limit)
                if results and _results_relevant(results, query):
                    self.last_used = p.name
                    return results
                if results:
                    self.last_warnings.append(
                        f"{p.name}: 结果与检索词不相关（疑似上游风控/降级页），改用下一源"
                    )
                else:
                    self.last_warnings.append(f"{p.name}: 无结果")
            except Exception as exc:
                self.last_warnings.append(f"{p.name}: {type(exc).__name__}: {exc}"[:200])
        return []

    async def extract(self, url: str) -> WebResult | None:
        self.last_warnings = []
        self.last_used = None
        for p in self.providers:
            try:
                result = await p.extract(url)
                if result:
                    self.last_used = p.name
                    return result
            except Exception as exc:
                self.last_warnings.append(f"{p.name}: {type(exc).__name__}: {exc}"[:200])
        return None


def available_providers() -> list[str]:
    """返回当前配置可用的 Web provider 名称列表。"""
    names = []
    if config.SEARXNG_URL:
        names.append("searxng")
    if config.TAVILY_API_KEY:
        names.append("tavily")
    return names


def get_web_provider():
    """返回配置的 Web provider；未配置有效实现时返回 None。

    - WEB_SEARCH_PROVIDER=searxng / tavily：只用指定源
    - WEB_SEARCH_PROVIDER=auto（或 none 但有可用源）：按 SearXNG → Tavily 级联
    """
    choice = (config.WEB_SEARCH_PROVIDER or "none").lower()

    searxng_ready = bool(config.SEARXNG_URL)
    tavily_ready = bool(config.TAVILY_API_KEY)

    if choice == "searxng":
        return SearXNGWebProvider() if searxng_ready else None
    if choice == "tavily":
        return TavilyWebProvider() if tavily_ready else None
    if choice in ("auto", "none", ""):
        chain = []
        if searxng_ready:
            chain.append(SearXNGWebProvider())
        if tavily_ready:
            chain.append(TavilyWebProvider())
        if not chain:
            return None
        return chain[0] if len(chain) == 1 else HybridWebProvider(chain)
    return None


def provider_hint() -> str:
    """未配置时给调用方的具体建议。"""
    return (
        "设置 WEB_SEARCH_PROVIDER=auto 并至少配置其一："
        "SEARXNG_URL=http://127.0.0.1:8888（自建免费）或 TAVILY_API_KEY=..."
    )
