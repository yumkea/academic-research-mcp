"""Academic Research MCP — 通用学术检索 MCP Server。

不绑定任何特定 Agent 客户端；stdio（默认）或 Streamable HTTP 传输。
启动：uv run server.py（stdio，默认）  /  uv run server.py --transport http
HTTP 模式默认经 Unix socket（.run/mcp.sock，由 WebUI 单端口模式内部调用）；
需要独立 TCP 直连时传 --port（高级用法，一般统一走 WebUI 端口 18765）。
"""
from __future__ import annotations

import argparse

from mcp.server.fastmcp import FastMCP

from . import aggregator, config
from .models import ToolError
from .providers import web_search

mcp = FastMCP("academic-research")


def _ok(data) -> dict:
    return {"results": data}


def _err(message: str, hint: str | None = None) -> dict:
    return ToolError(error=message, hint=hint).model_dump()


@mcp.tool()
async def search_papers(
    query: str,
    limit: int = 10,
    offset: int = 0,
    year: str = "",
    sources: str = "",
) -> dict:
    """按关键词搜索学术论文，聚合 Semantic Scholar 与 OpenAlex 并去重。

    适用：文献调研、related work 检索、找某主题的代表性论文。
    参数：query 为检索词（英文效果最佳）；limit 每源返回条数(1-100)；
    year 可选，格式 "2022-2026" 或 "2024"；sources 可选，逗号分隔
    ("semantic_scholar,openalex")，缺省查全部源。单源失败会降级并在
    errors 字段注明。结果含 DOI、引用数、OA PDF 链接与溯源字段。
    """
    if not query.strip():
        return _err("query 不能为空", "请提供检索关键词")
    limit = max(1, min(limit, 100))
    src_list = [s.strip() for s in sources.split(",") if s.strip()] or None
    papers, errors = await aggregator.search_papers_aggregated(
        query, limit, offset, year or None, src_list
    )
    return {
        "results": [p.model_dump(mode="json") for p in papers],
        "errors": errors,
        "count": len(papers),
    }


@mcp.tool()
async def get_paper(paper_id: str) -> dict:
    """获取单篇论文详情（摘要、DOI、引用数、OA PDF 链接）。

    paper_id 接受 DOI（如 "10.1234/abc"）、Semantic Scholar paperId、
    arXiv id（如 "arXiv:2301.00001"）或 OpenAlex id（如 "W4402264091"）。
    无需 Semantic Scholar Key 也可用（自动回退 OpenAlex）。
    """
    paper, err = await aggregator.get_paper_unified(paper_id)
    if paper is None:
        return _err(
            "未找到该论文" + (f"（{err}）" if err else ""),
            "确认 id 格式：DOI / OpenAlex W-id / S2 paperId / arXiv:xxxx",
        )
    return _ok(paper.model_dump(mode="json"))


@mcp.tool()
async def get_citations(paper_id: str, direction: str = "in", limit: int = 20) -> dict:
    """获取引用关系：direction="in" 返回引用该论文的文献，"out" 返回其参考文献。

    用于追踪论文的后续工作与学术脉络。paper_id 格式同 get_paper。
    优先 Semantic Scholar，限流或无 Key 时自动回退 OpenAlex（免费）。
    """
    if direction not in ("in", "out"):
        return _err("direction 只能是 in 或 out")
    limit = max(1, min(limit, 100))
    papers, err = await aggregator.get_citations_unified(paper_id, direction, limit)
    result = {"results": [p.model_dump(mode="json") for p in papers], "count": len(papers)}
    if err:
        result["errors"] = [err]
    return result


@mcp.tool()
async def search_authors(query: str, limit: int = 10) -> dict:
    """按姓名搜索研究人员（OpenAlex），返回机构、论文数、引用数。

    用于确定某位学者的 OpenAlex author_id，再用 get_author_works 列出其论文。
    """
    if not query.strip():
        return _err("query 不能为空")
    limit = max(1, min(limit, 100))
    try:
        authors = await aggregator.search_authors_unified(query, limit)
    except Exception as exc:
        return _err(f"作者检索失败: {exc}")
    return {"results": [a.model_dump(mode="json") for a in authors], "count": len(authors)}


@mcp.tool()
async def get_author_works(
    author_id: str, limit: int = 20, offset: int = 0, year: str = ""
) -> dict:
    """列出某作者的论文（OpenAlex）。

    author_id 为 OpenAlex 作者 URL 或纯 id
    （如 "https://openalex.org/A5089265349" 或 "A5089265349"）。
    year 可选，如 "2020-2026"。
    """
    openalex_id = author_id.rstrip("/").split("/")[-1]
    limit = max(1, min(limit, 100))
    try:
        papers = await aggregator.get_author_works_unified(
            openalex_id, limit, offset, year or None
        )
    except Exception as exc:
        return _err(f"获取作者论文失败: {exc}")
    return {"results": [p.model_dump(mode="json") for p in papers], "count": len(papers)}


@mcp.tool()
async def search_web(query: str, limit: int = 5) -> dict:
    """通用网页搜索（技术资料、项目主页、开源代码）。

    需要配置 WEB_SEARCH_PROVIDER 与对应 API Key；未配置时返回配置提示。
    学术论文请优先用 search_papers，本工具用于找 GitHub 仓库、文档、报告等。
    """
    provider = web_search.get_web_provider()
    if provider is None:
        return _err("Web 检索未配置", web_search.provider_hint())
    limit = max(1, min(limit, 20))
    try:
        results = await provider.search(query, limit)
    except Exception as exc:
        return _err(f"网页搜索失败: {exc}")
    out = {"results": [r.model_dump(mode="json") for r in results], "count": len(results)}
    if isinstance(provider, web_search.HybridWebProvider):
        out["provider_used"] = provider.last_used
        if provider.last_warnings:
            out["warnings"] = provider.last_warnings
    return out


@mcp.tool()
async def extract_webpage(url: str) -> dict:
    """提取网页正文文本（论文页、博客、README 等的完整内容）。

    需要 Web provider 配置，同 search_web。
    """
    provider = web_search.get_web_provider()
    if provider is None:
        return _err("Web 检索未配置", web_search.provider_hint())
    if not url.startswith(("http://", "https://")):
        return _err("url 必须以 http(s):// 开头")
    try:
        result = await provider.extract(url)
    except Exception as exc:
        return _err(f"网页提取失败: {exc}")
    if result is None:
        return _err("未能提取该页面内容")
    out = _ok(result.model_dump(mode="json"))
    if isinstance(provider, web_search.HybridWebProvider):
        out["provider_used"] = provider.last_used
    return out


def _http_app():
    """构建 Streamable HTTP app，可选 Bearer Token 鉴权。"""
    app = mcp.streamable_http_app()
    token = config.MCP_AUTH_TOKEN
    if not token:
        return app

    from starlette.middleware.base import BaseHTTPMiddleware
    from starlette.responses import JSONResponse

    class BearerAuth(BaseHTTPMiddleware):
        async def dispatch(self, request, call_next):
            supplied = request.headers.get("authorization", "")
            if supplied != f"Bearer {token}":
                return JSONResponse({"error": "unauthorized"}, status_code=401)
            return await call_next(request)

    app.add_middleware(BearerAuth)
    return app


def main() -> None:
    parser = argparse.ArgumentParser(description="Academic Research MCP Server")
    parser.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=config.MCP_HTTP_PORT,
                        help="TCP 监听端口（高级用法：独立直连模式）；缺省经 Unix socket 由 WebUI 拉起")
    parser.add_argument("--uds", default=config.MCP_UDS_PATH,
                        help="Unix socket 路径（单进程/单端口模式的内部通道）")
    args = parser.parse_args()

    if args.transport == "http":
        import uvicorn

        mcp.settings.host = args.host
        mcp.settings.port = args.port
        # 允许局域网/已知地址访问：默认仅回环会拒绝其他 Host（421 Misdirected Request）
        allowed = [
            h.strip()
            for h in config.MCP_ALLOWED_HOSTS.split(",")
            if h.strip()
        ]
        if allowed:
            from mcp.server.transport_security import TransportSecuritySettings

            mcp.settings.transport_security = TransportSecuritySettings(
                enable_dns_rebinding_protection=True,
                allowed_hosts=["127.0.0.1:*", "localhost:*", *allowed],
                allowed_origins=[f"http://{h}" for h in allowed]
                + ["http://127.0.0.1:*", "http://localhost:*"],
            )
        if args.port:
            uvicorn.run(_http_app(), host=args.host, port=args.port, log_level="info")
        else:
            # 单端口模式：仅监听 Unix socket，不占 TCP 端口。
            # 请求由 WebUI 进程内部转发（Host 头为占位名），仅信任回环来源，
            # 关闭 DNS-rebinding 校验（无 TCP 监听，无该攻击面）。
            from mcp.server.transport_security import TransportSecuritySettings

            mcp.settings.transport_security = TransportSecuritySettings(
                enable_dns_rebinding_protection=False,
            )
            from pathlib import Path

            sock = Path(args.uds)
            sock.parent.mkdir(parents=True, exist_ok=True)
            sock.unlink(missing_ok=True)
            uvicorn.run(_http_app(), uds=str(sock), log_level="warning")
    else:
        mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
