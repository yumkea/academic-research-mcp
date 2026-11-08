<div align="center">

<img src="assets/icon.svg" width="72" height="72" alt="">

# Academic Research MCP

**通用的学术科研检索 MCP Server**

统一封装 **Semantic Scholar**、**OpenAlex** 与可插拔 Web 检索，向任意 MCP 客户端（Pi Agent、Claude Desktop、Cursor、Cline 等）提供标准化工具。

单端口单进程：一个 `18765` 端口同时提供 MCP 端点、WebUI 观测台与免注册的临时 HTTP API。

</div>

---

## 特性

- **Agent 无关** — 标准 MCP 协议，任何客户端可接入；错误以 `{"error", "hint"}` 返回而非抛异常
- **多源聚合** — Semantic Scholar + OpenAlex 并发检索，DOI/标题去重，单源限流自动降级
- **可插拔 Web 检索** — 自建 SearXNG（免费无 Key）→ Tavily 级联，含相关性校验与自动兜底
- **可靠性** — 429/5xx 指数退避重试（尊重 Retry-After）、SQLite 缓存、检索日志自动裁剪
- **可观测** — WebUI 实时展示数据源健康、API 配额（响应头捕获）、24h 趋势、调用日志
- **单端口部署** — `./start.sh` 一键启动；MCP 内嵌于 WebUI 进程（Unix socket），对外仅一个端口

## 工具

| 工具 | 功能 | 数据源 |
|---|---|---|
| `search_papers` | 关键词检索，多源聚合 + 去重 | S2 + OpenAlex |
| `get_paper` | 单篇详情（摘要、DOI、OA PDF） | S2 → OpenAlex 兜底 |
| `get_citations` | 引用/参考文献列表 | S2 → OpenAlex 兜底 |
| `search_authors` | 研究人员检索 | OpenAlex |
| `get_author_works` | 某作者论文列表 | OpenAlex |
| `search_web` | 网页/项目/代码检索 | SearXNG → Tavily 级联 |
| `extract_webpage` | 网页正文提取 | SearXNG → Tavily 级联 |

所有结果统一携带 `doi`、`citation_count`、`pdf_url`（仅合法 OA）、`source`、`source_url`、`retrieved_at`，保证可溯源。

## 快速开始

要求 Python 3.11+ 与 [uv](https://docs.astral.sh/uv/)。

```bash
git clone git@github.com:yumkea/academic-research-mcp.git
cd academic-research-mcp
uv sync
cp .env.example .env    # 按需填写 Key（也可用 WebUI 在线配置）

./start.sh              # 一键启动：http://<本机IP>:18765
```

启动成功后（`./start.sh status` 可随时检查）：

| 入口 | 地址 | 用途 |
|---|---|---|
| MCP 端点 | `http://<IP>:18765/mcp` | Agent 接入（Streamable HTTP） |
| WebUI | `http://<IP>:18765/` | Key 配置、检索测试、配额监测、生成接入 Prompt |
| 临时 API | `http://<IP>:18765/api/search` | 不注册 MCP，curl 直接检索一次 |

> API Key 均非必需：OpenAlex 免费无 Key 即可用全部论文工具；S2 Key 与 Web 检索 Key 为增强项，申请入口见 WebUI「文档教程」。

### Agent 接入

WebUI 左侧「Agent 接入」填入服务器地址，即可复制现成 Prompt 或命令：

```bash
# Pi Agent
pi mcp add academic --url http://<IP>:18765/mcp

# Claude Code
claude mcp add --transport http academic-research http://<IP>:18765/mcp
```

通用 JSON（Cursor / Cline 等）：

```json
{
  "mcpServers": {
    "academic-research": { "type": "http", "url": "http://<IP>:18765/mcp" }
  }
}
```

同机客户端也可走 stdio：`pi mcp add academic -- uv run --directory /path/to/academic-research-mcp server.py`

### 临时使用（不加入 MCP 配置）

```bash
curl -s -X POST http://<IP>:18765/api/search \
  -H 'Content-Type: application/json' \
  -d '{"query":"trustzone side-channel","limit":5,"year":"2022-2026"}'
```

## 配置

全部通过环境变量（`.env`），WebUI 可在线修改：

| 变量 | 默认 | 说明 |
|---|---|---|
| `WEBUI_PORT` | `18765` | 统一对外端口（WebUI + MCP + 临时 API） |
| `SEMANTIC_SCHOLAR_API_KEY` | 空 | 建议：匿名限流严格 |
| `OPENALEX_EMAIL` | 空 | 推荐填：进入礼貌池 |
| `WEB_SEARCH_PROVIDER` | `none` | `auto` / `searxng` / `tavily` / `none` |
| `SEARXNG_URL` | 空 | 自建实例（免费），如 `http://127.0.0.1:8888` |
| `TAVILY_API_KEY` | 空 | 兜底 Web 检索源 |
| `MCP_AUTH_TOKEN` | 空 | `/mcp` 的 Bearer 鉴权（增强安全） |
| `CACHE_TTL_SECONDS` | `86400` | 缓存 TTL（24h） |

完整清单见 [`.env.example`](.env.example)。

## 项目结构

```
academic-research-mcp/
├── start.sh                    # 一键启动（单端口单进程）
├── server.py                   # MCP 入口（stdio / 独立 TCP 直连）
├── webui.py                    # 统一服务：WebUI + 内嵌 MCP（UDS）
├── web/static/                 # WebUI 前端（原生 HTML/CSS/JS）
├── deploy/academic-mcp.service # systemd 用户级单元
├── docs/USAGE.md               # 一键启动与使用指南
├── src/academic_mcp/
│   ├── server.py               # 7 个 MCP 工具注册
│   ├── aggregator.py           # 多源聚合、去重、降级
│   ├── cache.py                # SQLite 缓存 + 日志 + 配额
│   ├── http.py                 # 重试/退避、配额头捕获
│   ├── models.py               # Paper/Author/WebResult 统一模型
│   ├── config.py               # 环境变量配置
│   └── providers/              # 数据源（协议 + 实现）
└── tests/                      # 26 个单元测试（mock，不发真实请求）
```

## 测试与文档

```bash
uv run pytest    # 26 个测试：字段映射、重试、缓存、聚合去重/降级、Web provider
```

- [docs/USAGE.md](docs/USAGE.md) — 一键启动、端口、防火墙、临时使用、常见问题
- [INTEGRATION.md](INTEGRATION.md) — Agent 接入指南（各客户端配置、远程 HTTP、多机共享）
- [DESIGN.md](DESIGN.md) — 设计文稿（架构、数据模型、可靠性、评审记录）
- [BENCHMARK.md](BENCHMARK.md) — 与 SearXNG 直连的对比测试报告

## 扩展新数据源

1. 在 `src/academic_mcp/providers/` 新建文件，实现 `base.py` 中的协议，输出统一 `Paper` 模型；
2. 在 `aggregator.py` 注册一行。

缓存、日志、配额捕获、去重全部自动生效，零改动。

## 安全提醒

- `.env` 含 Key，已在 `.gitignore`，不要提交或分享
- WebUI 与临时 API 无登录鉴权，仅限**可信内网**；不要暴露公网
- 如需公网：置于带 TLS 与鉴权的反向代理之后，并配置 `MCP_AUTH_TOKEN`

## License

MIT
