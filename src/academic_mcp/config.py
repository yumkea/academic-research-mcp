"""配置管理：全部通过环境变量，.env 可选。"""
from __future__ import annotations

import os

from dotenv import load_dotenv

load_dotenv()


def _get(key: str, default: str = "") -> str:
    return os.getenv(key, default)


SEMANTIC_SCHOLAR_API_KEY = _get("SEMANTIC_SCHOLAR_API_KEY")
OPENALEX_API_KEY = _get("OPENALEX_API_KEY")
OPENALEX_EMAIL = _get("OPENALEX_EMAIL")  # 礼貌池：mailto 联系方式
# Web 检索 provider 选择：tavily | brave | none
WEB_SEARCH_PROVIDER = _get("WEB_SEARCH_PROVIDER", "none").lower()
TAVILY_API_KEY = _get("TAVILY_API_KEY")
BRAVE_API_KEY = _get("BRAVE_API_KEY")

CACHE_DB_PATH = _get("CACHE_DB_PATH", "data/cache.db")
CACHE_TTL_SECONDS = int(_get("CACHE_TTL_SECONDS", "86400"))  # 24h
HTTP_TIMEOUT = float(_get("HTTP_TIMEOUT", "30"))
MAX_RETRIES = int(_get("MAX_RETRIES", "3"))

# HTTP 传输鉴权：设置后客户端须携带 Authorization: Bearer <token>
# 留空表示不鉴权，此时请确保仅监听可信内网地址
MCP_AUTH_TOKEN = _get("MCP_AUTH_TOKEN")

# HTTP 模式允许的 Host 白名单（逗号分隔，支持 host:* 通配端口）
# 例：MCP_ALLOWED_HOSTS=192.168.0.152:*,academic.internal
MCP_ALLOWED_HOSTS = _get("MCP_ALLOWED_HOSTS", "")

# 服务端口（高位端口，避免与常用服务冲突）
MCP_HTTP_PORT = int(_get("MCP_HTTP_PORT", "18000"))   # MCP 直连 TCP（高级用法，一般不用）
WEBUI_PORT = int(_get("WEBUI_PORT", "18765"))         # 统一对外端口（WebUI + MCP）
# 单进程模式：MCP 以线程形式挂在 WebUI 内，经 Unix socket 内部通信，无额外 TCP 端口
MCP_UDS_PATH = _get("MCP_UDS_PATH", ".run/mcp.sock")

# SearXNG 自建实例（免费、无需 Key）。
# 前提：实例 settings.yml 的 search.formats 含 json。
SEARXNG_URL = _get("SEARXNG_URL")
SEARXNG_LANGUAGE = _get("SEARXNG_LANGUAGE", "auto")
SEARXNG_CATEGORIES = _get("SEARXNG_CATEGORIES")   # 如 general,it,science
SEARXNG_ENGINES = _get("SEARXNG_ENGINES")         # 如 google,bing,github
