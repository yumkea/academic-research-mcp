"""WebUI：配置 API Key、测试检索、查看检索日志与统计。

前端为独立静态文件（web/static/：index.html + style.css + app.js），
后端仅提供 API 与静态文件，零额外依赖（标准库 http.server）。
启动：uv run webui.py [--port 18765]
"""
from __future__ import annotations

import asyncio
import json
import mimetypes
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from academic_mcp import aggregator, cache, config
from academic_mcp.providers import web_search

WEBUI_PATH = Path(__file__).parent / ".env"
STATIC_DIR = Path(__file__).parent / "web" / "static"

# MCP 内部通道：单进程模式下经 Unix socket 通信（WebUI 启动时拉起 MCP 线程）
MCP_UDS = Path(__file__).parent / config.MCP_UDS_PATH
# 逐跳头/身份头不转发：Host 保持 127.0.0.1 以通过上游 DNS-rebinding 校验
HOP_HEADERS = {
    "host", "connection", "content-length", "transfer-encoding", "keep-alive",
    "proxy-authenticate", "proxy-authorization", "te", "trailers", "upgrade",
    "origin", "accept-encoding",
}
ALLOWED_DOCS = {"DESIGN.md", "INTEGRATION.md", "README.md", "docs/USAGE.md"}
ENV_KEYS = {
    "SEMANTIC_SCHOLAR_API_KEY", "OPENALEX_API_KEY", "OPENALEX_EMAIL",
    "WEB_SEARCH_PROVIDER", "TAVILY_API_KEY",
    "SEARXNG_URL", "SEARXNG_LANGUAGE", "SEARXNG_CATEGORIES", "SEARXNG_ENGINES",
    "CACHE_TTL_SECONDS", "HTTP_TIMEOUT", "MAX_RETRIES",
}
SECRET_RE = re.compile(r"([A-Z_]+)\s*=\s*(.*)")

# ---------- 业务操作 ----------


def read_env() -> dict:
    values = {k: "" for k in ENV_KEYS}
    if WEBUI_PATH.exists():
        for line in WEBUI_PATH.read_text(encoding="utf-8").splitlines():
            m = SECRET_RE.match(line.strip())
            if m and m.group(1) in values and m.group(2).strip():
                values[m.group(1)] = m.group(2).strip()
    return values


def write_env(update: dict) -> None:
    """更新 .env，未提到的行原样保留，并同步运行时 config。"""
    lines = WEBUI_PATH.read_text(encoding="utf-8").splitlines() if WEBUI_PATH.exists() else []
    seen: set[str] = set()
    out = []
    for line in lines:
        m = SECRET_RE.match(line.strip())
        if m and m.group(1) in update:
            out.append(f"{m.group(1)}={update[m.group(1)]}")
            seen.add(m.group(1))
        else:
            out.append(line)
    for k, v in update.items():
        if k not in seen:
            out.append(f"{k}={v}")
    WEBUI_PATH.write_text("\n".join(out) + "\n", encoding="utf-8")
    for k, v in update.items():
        if hasattr(config, k):
            current = getattr(config, k)
            try:
                setattr(config, k, type(current)(v) if not isinstance(current, str) else v)
            except (ValueError, TypeError):
                setattr(config, k, v)


def run_search(query: str, limit: int, year: str, sources: str) -> dict:
    async def _run():
        return await aggregator.search_papers_aggregated(
            query, limit, 0, year or None,
            [s.strip() for s in sources.split(",") if s.strip()] or None,
        )
    papers, errors = asyncio.run(_run())
    return {
        "count": len(papers),
        "errors": errors,
        "results": [p.model_dump(mode="json") for p in papers],
    }


def run_authors(query: str, limit: int) -> dict:
    async def _run():
        return await aggregator.search_authors_unified(query, limit)
    authors = asyncio.run(_run())
    return {"count": len(authors), "results": [a.model_dump(mode="json") for a in authors]}


def _port_open(host: str, port: int, timeout: float = 0.5) -> bool:
    import socket

    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def architecture_config() -> dict:
    """导出非敏感的有效配置 + 运行环境，供 WebUI 展示。"""
    import sqlite3
    import sys

    db = Path(config.CACHE_DB_PATH)
    db_size = db.stat().st_size if db.exists() else 0

    cache_entries = 0
    if db.exists():
        try:
            with sqlite3.connect(db) as conn:
                cache_entries = conn.execute("SELECT COUNT(*) FROM cache").fetchone()[0]
        except sqlite3.Error:
            pass

    try:
        import importlib.metadata as md

        mcp_ver = md.version("mcp")
    except Exception:
        mcp_ver = "unknown"

    providers = [
        {
            "name": "Semantic Scholar",
            "key": "semantic_scholar",
            "role": "检索/引用（首选）",
            "endpoint": "api.semanticscholar.org/graph/v1",
            "configured": bool(config.SEMANTIC_SCHOLAR_API_KEY),
            "note": "无 Key 时限流较严，自动降级到 OpenAlex",
        },
        {
            "name": "OpenAlex",
            "key": "openalex",
            "role": "检索/作者/引用（兜底）",
            "endpoint": "api.openalex.org",
            "configured": True,
            "note": (
                f"礼貌池邮箱已配置" if config.OPENALEX_EMAIL else "建议填 OPENALEX_EMAIL 进入礼貌池"
            ),
        },
    ]
    if config.SEARXNG_URL:
        providers.append(
            {
                "name": "SearXNG",
                "key": "searxng",
                "role": "网页检索（自建 · 免费）",
                "endpoint": config.SEARXNG_URL.replace("http://", "").replace("https://", ""),
                "configured": True,
                "note": "WEB_SEARCH_PROVIDER=searxng 单独启用；auto 时为首选源",
            }
        )
    if config.TAVILY_API_KEY and config.WEB_SEARCH_PROVIDER != "none":
        providers.append(
            {
                "name": "Tavily",
                "key": "tavily",
                "role": "网页/代码检索",
                "endpoint": "api.tavily.com",
                "configured": bool(config.TAVILY_API_KEY),
                "note": "auto 模式下的兜底源；search_web / extract_webpage",
            }
        )

    return {
        "runtime": {
            "python": sys.version.split()[0],
            "mcp_sdk": mcp_ver,
            "package": "academic-research-mcp 0.1.0",
        },
        "transport": {
            "stdio": True,
            "http_port": config.MCP_HTTP_PORT,
            "http_listening": MCP_UDS.exists(),
            "http_mode": "单端口内嵌（UDS）",
            "endpoint": f"http://<host>:{config.WEBUI_PORT}/mcp",
            "endpoint_note": f"统一端点：MCP 内嵌于 WebUI 进程（UDS {config.MCP_UDS_PATH}），对外仅 {config.WEBUI_PORT} 一个端口",
            "auth_enabled": bool(config.MCP_AUTH_TOKEN),
            "allowed_hosts": [
                h.strip() for h in config.MCP_ALLOWED_HOSTS.split(",") if h.strip()
            ],
        },
        "cache": {
            "path": str(db),
            "ttl_seconds": config.CACHE_TTL_SECONDS,
            "entries": cache_entries,
            "size_bytes": db_size,
            "journal_mode": "WAL",
        },
        "network": {
            "http_timeout_s": config.HTTP_TIMEOUT,
            "max_retries": config.MAX_RETRIES,
            "retry_on": "429 / 5xx / 传输错误（尊重 Retry-After）",
        },
        "providers": providers,
        "tools": [
            {"name": "search_papers", "source": "S2 + OpenAlex", "desc": "关键词检索，聚合去重"},
            {"name": "get_paper", "source": "S2 → OpenAlex", "desc": "单篇详情（DOI/OA PDF）"},
            {"name": "get_citations", "source": "S2 → OpenAlex", "desc": "被引/参考文献"},
            {"name": "search_authors", "source": "OpenAlex", "desc": "研究人员检索"},
            {"name": "get_author_works", "source": "OpenAlex", "desc": "作者论文列表"},
            {"name": "search_web", "source": "可插拔 Web", "desc": "网页/代码检索"},
            {"name": "extract_webpage", "source": "可插拔 Web", "desc": "网页正文提取"},
        ],
    }


# ---------- HTTP Handler ----------


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # 静默默认访问日志
        pass

    def _send(self, code: int, body: bytes, ctype: str = "application/json",
              cache: bool = False) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        # 静态资源禁用缓存，避免改样式后浏览器仍用旧文件
        self.send_header(
            "Cache-Control",
            "public, max-age=3600" if cache else "no-store, must-revalidate",
        )
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code: int = 200) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode())

    def _asset_version(self) -> str:
        """按静态资源 mtime 生成版本号，用于天然绕过浏览器缓存。"""
        stamps = [
            int((STATIC_DIR / f).stat().st_mtime)
            for f in ("style.css", "app.js")
            if (STATIC_DIR / f).exists()
        ]
        return str(max(stamps) if stamps else 1)

    def _static(self, filename: str) -> None:
        path = (STATIC_DIR / filename).resolve()
        if not path.is_relative_to(STATIC_DIR) or not path.is_file():
            return self._json({"error": "not found"}, 404)
        ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
        body = path.read_bytes()
        if filename == "index.html":
            body = body.replace(b"__ASSET_VERSION__", self._asset_version().encode())
        self._send(200, body, f"{ctype}; charset=utf-8")

    def _doc(self, filename: str) -> None:
        """提供仓库根目录的 Markdown 文档（仅供浏览，路径限白名单）。"""
        if filename not in ALLOWED_DOCS:
            return self._json({"error": "not found"}, 404)
        path = Path(__file__).parent / filename
        if not path.is_file():
            return self._json({"error": "not found"}, 404)
        self._send(200, path.read_bytes(), "text/plain; charset=utf-8")

    def _proxy_mcp(self) -> None:
        """把 /mcp* 请求透传给内嵌 MCP（Unix socket），流式回传（兼容 SSE）。"""
        import http.client

        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else None
        if not _uds_open():
            return self._json({"error": "MCP 服务未就绪（UDS 未监听）"}, 502)
        conn = http.client.HTTPConnection("academic-mcp")
        conn.sock = _make_uds_socket()
        headers = {
            k: v for k, v in self.headers.items()
            if k.lower() not in HOP_HEADERS and v
        }
        try:
            conn.request(self.command, self.path, body=body, headers=headers)
            resp = conn.getresponse()
            self.send_response(resp.status)
            self.send_header("Cache-Control", "no-store")
            for k, v in resp.getheaders():
                if k.lower() in HOP_HEADERS | {"content-length", "server", "date"}:
                    continue
                self.send_header(k, v)
            # HTTP/1.0 下无 Content-Length 即以连接关闭作为响应结束，流式可用
            self.end_headers()
            while True:
                chunk = resp.read(4096)
                if not chunk:
                    break
                self.wfile.write(chunk)
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except OSError as exc:
            try:
                self._json({"error": f"MCP 上游不可达: {exc}"}, 502)
            except Exception:
                pass
        finally:
            conn.close()

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            self._static("index.html")
        elif path == "/api/env":
            env = read_env()
            # 打码：只回传是否已配置
            self._json({
                k: ("●●●●●●" if v and "KEY" in k else v) for k, v in env.items()
            } | {"_configured": {k: bool(v) for k, v in env.items()}})
        elif path == "/api/log":
            self._json({"queries": cache.recent_queries(100)})
        elif path == "/api/stats":
            self._json(cache.stats())
        elif path == "/api/config":
            self._json(architecture_config())
        elif path == "/api/health":
            try:
                self._json(live_health())
            except Exception as exc:
                self._json({"error": str(exc)}, 500)
        elif path == "/api/rate_limits":
            self._json({"limits": cache.get_rate_limits()})
        elif path.startswith("/static/"):
            self._static(path[len("/static/"):])
        elif path.startswith("/docs/"):
            self._doc(path[len("/docs/"):])
        elif path == "/mcp" or path.startswith("/mcp/"):
            self._proxy_mcp()
        else:
            self._json({"error": "not found"}, 404)

    def do_DELETE(self):
        path = urlparse(self.path).path
        if path == "/mcp" or path.startswith("/mcp/"):
            self._proxy_mcp()  # MCP 会话终止用 DELETE
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/mcp" or path.startswith("/mcp/"):
            return self._proxy_mcp()
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            return self._json({"error": "invalid json"}, 400)

        if path == "/api/env":
            write_env({k: str(v).strip() for k, v in body.items() if k in ENV_KEYS})
            return self._json({"ok": True})
        if path == "/api/search":
            try:
                result = run_search(
                    body.get("query", ""), int(body.get("limit", 5)),
                    body.get("year", ""), body.get("sources", ""),
                )
                return self._json(result)
            except Exception as exc:
                return self._json({"error": str(exc)}, 500)
        if path == "/api/authors":
            try:
                return self._json(run_authors(body.get("query", ""), int(body.get("limit", 5))))
            except Exception as exc:
                return self._json({"error": str(exc)}, 500)
        return self._json({"error": "not found"}, 404)



# ---------- 内嵌 MCP（单进程/单端口模式） ----------

_mcp_started = False


def start_embedded_mcp() -> None:
    """在 WebUI 进程内拉起 MCP Streamable HTTP（仅监听 Unix socket）。

    子线程跑 uvicorn；MCP 的 /mcp 端点经 UDS 反代，全程不占 TCP 端口。
    """
    global _mcp_started
    if _mcp_started:
        return
    import sys
    import threading

    from academic_mcp.server import main as mcp_main

    def _run():
        sys.argv = [
            "server.py", "--transport", "http",
            "--port", "0", "--uds", str(MCP_UDS),
        ]
        mcp_main()  # port=0 → UDS-only 模式（见 server.main）

    threading.Thread(target=_run, name="embedded-mcp", daemon=True).start()
    _mcp_started = True


def _uds_open(timeout: float = 10.0) -> bool:
    """等待并探测 UDS 可连接（首次请求可能早于 MCP 线程就绪）。"""
    import socket as _s
    import time as _t

    deadline = _t.monotonic() + timeout
    while _t.monotonic() < deadline:
        if MCP_UDS.exists():
            try:
                with _s.socket(_s.AF_UNIX, _s.SOCK_STREAM) as c:
                    c.settimeout(1.0)
                    c.connect(str(MCP_UDS))
                return True
            except OSError:
                pass
        _t.sleep(0.2)
    return False


def _make_uds_socket():
    import socket as _s

    s = _s.socket(_s.AF_UNIX, _s.SOCK_STREAM)
    s.settimeout(600)  # SSE 长连接，给足超时
    s.connect(str(MCP_UDS))
    return s


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Academic Research MCP WebUI")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=config.WEBUI_PORT)
    parser.add_argument(
        "--with-mcp", action="store_true", default=True,
        help="在进程内拉起 MCP（单端口模式，默认开启）",
    )
    args = parser.parse_args()

    if args.with_mcp:
        start_embedded_mcp()

    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"Academic Research MCP 单端口服务: http://{args.host}:{args.port}"
          f"（页面 + /mcp；MCP 经 UDS {config.MCP_UDS_PATH} 内嵌）")
    server.serve_forever()


# ---------- 实时健康探测 ----------

_PROBE_TTLS = 20.0  # 探测结果缓存秒数，避免频繁打外部 API
_probe_cache: dict[str, tuple[float, dict]] = {}


def _probe_one(name: str, url: str, headers: dict | None = None) -> dict:
    """单次轻量探测；仅用状态码判断可用性，不消耗检索额度。"""
    import time as _t

    import httpx

    start = _t.monotonic()
    try:
        with httpx.Client(timeout=6.0, follow_redirects=True) as client:
            resp = client.get(url, headers=headers or {})
        latency = int((_t.monotonic() - start) * 1000)
        code = resp.status_code
        if code == 200:
            status = "ok"
        elif code == 429:
            status = "degraded"   # 限流：可用但易失败
        elif code in (401, 403):
            status = "auth"       # 需鉴权/Key 无效
        elif code >= 500:
            status = "down"
        else:
            status = "degraded"
        return {"status": status, "http_status": code, "latency_ms": latency,
                "error": None, "checked_at": _t.time()}
    except Exception as exc:
        latency = int((_t.monotonic() - start) * 1000)
        return {"status": "down", "http_status": None, "latency_ms": latency,
                "error": f"{type(exc).__name__}: {exc}"[:160], "checked_at": _t.time()}


def _probe_cached(key: str, url: str, headers: dict | None = None) -> dict:
    import time as _t

    hit = _probe_cache.get(key)
    if hit and _t.time() - hit[0] < _PROBE_TTLS:
        return hit[1]
    result = _probe_one(key, url, headers)
    _probe_cache[key] = (_t.time(), result)
    return result


def _recent_stats(provider: str, limit: int = 30) -> dict:
    """最近 N 次调用的成功/失败情况，反映实际运行状态。"""
    import sqlite3

    db = Path(config.CACHE_DB_PATH)
    if not db.exists():
        return {"calls": 0, "ok": 0, "errors": 0, "cache_hits": 0,
                "last_error": None, "last_seen": None, "success_rate": None}
    try:
        with sqlite3.connect(db) as conn:
            rows = conn.execute(
                "SELECT status, error, created_at FROM query_log"
                " WHERE provider = ? ORDER BY id DESC LIMIT ?",
                (provider, limit),
            ).fetchall()
    except sqlite3.Error:
        return {"calls": 0, "ok": 0, "errors": 0, "cache_hits": 0,
                "last_error": None, "last_seen": None, "success_rate": None}
    ok = sum(1 for r in rows if r[0] == "ok")
    hits = sum(1 for r in rows if r[0] == "cache_hit")
    errs = sum(1 for r in rows if r[0] == "error")
    last_err = next((r[1] for r in rows if r[0] == "error"), None)
    real = ok + errs
    return {
        "calls": len(rows),
        "ok": ok,
        "errors": errs,
        "cache_hits": hits,
        "last_error": last_err,
        "last_seen": rows[0][2] if rows else None,
        "success_rate": round(100 * ok / real) if real else None,
    }


def live_health() -> dict:
    """实时数据源健康状态 + 当前生效的降级链。"""
    import concurrent.futures as cf

    s2_headers = (
        {"x-api-key": config.SEMANTIC_SCHOLAR_API_KEY}
        if config.SEMANTIC_SCHOLAR_API_KEY
        else {}
    )
    oa_params = "?per-page=1"
    if config.OPENALEX_EMAIL:
        oa_params += f"&mailto={config.OPENALEX_EMAIL}"

    probes = {
        "semantic_scholar": (
            "https://api.semanticscholar.org/graph/v1/paper/search"
            "?query=mcp&limit=1&fields=title",
            s2_headers,
        ),
        "openalex": (f"https://api.openalex.org/works{oa_params}", None),
    }
    if config.SEARXNG_URL:
        probes["searxng"] = (config.SEARXNG_URL.rstrip("/") + "/", None)

    results: dict[str, dict] = {}
    with cf.ThreadPoolExecutor(max_workers=3) as pool:
        futures = {
            pool.submit(_probe_cached, key, url, hdr): key
            for key, (url, hdr) in probes.items()
        }
        for fut in cf.as_completed(futures):
            key = futures[fut]
            try:
                results[key] = fut.result()
            except Exception as exc:  # 理论上不会发生
                results[key] = {"status": "down", "http_status": None,
                                "latency_ms": None, "error": str(exc)[:160],
                                "checked_at": 0}

    if config.TAVILY_API_KEY:
        results["tavily"] = _probe_cached(
            "tavily", "https://api.tavily.com/",
            {"Authorization": f"Bearer {config.TAVILY_API_KEY}"},
        )

    providers = []
    for key, role, label, endpoint in (
        ("semantic_scholar", "primary", "Semantic Scholar", "api.semanticscholar.org"),
        ("openalex", "fallback", "OpenAlex", "api.openalex.org"),
        ("searxng", "web", "SearXNG", (config.SEARXNG_URL or "").replace("http://", "")),
        ("tavily", "optional", "Tavily 网页检索", "api.tavily.com"),
    ):
        probe = results.get(key)
        if probe is None:
            providers.append({
                "key": key, "label": label, "role": role, "endpoint": endpoint,
                "status": "unconfigured", "http_status": None, "latency_ms": None,
                "error": None, "checked_at": None,
                "recent": _recent_stats(key),
            })
            continue
        providers.append({
            "key": key, "label": label, "role": role, "endpoint": endpoint,
            **probe, "recent": _recent_stats(key),
        })

    # 计算当前生效路径：primary 完全正常才优先，降级(限流)时改走 fallback
    by_key = {p["key"]: p for p in providers}
    s2p, oap = by_key.get("semantic_scholar"), by_key.get("openalex")
    active = None
    if s2p and s2p["status"] == "ok":
        active = "semantic_scholar"
    elif oap and oap["status"] in ("ok", "degraded"):
        active = "openalex"
    elif s2p and s2p["status"] == "degraded":
        active = "semantic_scholar"

    web_ok = any(
        p["status"] in ("ok", "degraded")
        for p in providers if p["role"] == "web" or p["key"] == "tavily"
    )
    return {
        "checked_at": __import__("time").time(),
        "providers": providers,
        "active_path": active,
        "fallback_active": active == "openalex",
        "web_available": web_ok,
    }


if __name__ == "__main__":
    main()
