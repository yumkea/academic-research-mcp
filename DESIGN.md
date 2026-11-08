# Academic Research MCP — 设计文稿

版本：v1.2（2026-11-06）
状态：已通过头脑风暴审核（审核记录见 §8）；v1.2 补记 WebUI 与可观测性设计

---

## 1. 目标与定位

一个**通用的学术科研检索 MCP Server**，统一封装多个学术数据源（Semantic Scholar、OpenAlex、arXiv、Crossref 等）与通用网页检索能力，向**任意 MCP 客户端**（Pi Agent、Claude Desktop、Cursor、Cline、T3 Code 等）提供标准化工具。

**明确不做的事：**

- 不绑定任何具体 Agent。所有工具描述、返回结构、错误信息都不假设调用方是某个特定 Agent。
- 不下载盗版全文。只提供合法开放获取（OA）的 PDF 链接。
- 不做引用关系的主观判断（"A 是否改进了 B"由调用方 Agent 阅读正文自行判断）。

## 2. 对原设计的重新检验（发现的问题）

| # | 原设计问题 | 修正 |
|---|---|---|
| 1 | 名字与工具描述隐含 "为 Pi Agent 服务" | 改为通用命名，server name = `academic-research`，描述面向任何 MCP 客户端 |
| 2 | AnySearch 既想包进 Python 又建议单独装官方 MCP，方案自相矛盾 | 抽象出 `WebSearchProvider` 接口；AnySearch 作为一个可插拔实现（Tavily/Brave/SearXNG 同理），官方远程 MCP 是否另装由用户自行决定，与本 server 解耦 |
| 3 | `services/` 与 `providers/` 职责重叠，缓存藏在 service 里 | 缓存做成独立中间层（`cache.py`），provider 只管 API 调用与字段映射 |
| 4 | MVP 里 `year_from/year_to=0` 这类哨兵值不清晰 | 改为可选 `year: str`（如 `"2022-2026"` / `"2024"`），与 S2/OpenAlex 原生参数对齐 |
| 5 | 没有限流与重试设计，S2 无 key 时 429 频繁 | 统一 `httpx` 客户端 + 指数退避重试 + 对 429/5xx 的处理，各 provider 可配置 QPS |
| 6 | 去重"建议用 DOI"但没有落地位置 | 去重放在聚合层：优先 DOI，其次归一化标题（去标点、小写、去副标题空白），记录 `dedup_key` |
| 7 | 溯源字段不完整 | 每条结果强制携带 `source`（数据源名）、`retrieved_at`、`source_url`、`doi`、`oa_url` |
| 8 | stdio 传输被写死 | 默认 stdio，通过 `--transport http` 可切 Streamable HTTP，代码零改动 |
| 9 | 无测试、无可复现检索记录 | 提供 pytest 单测（provider 字段映射用录制 JSON fixture），缓存表兼作检索日志 |

## 3. 架构

```
MCP 客户端（任意 Agent）          浏览器（运维/观察）
        │  stdio / HTTP                │  HTTP
        ▼                              ▼
┌─────────────────────┐    ┌──────────────────────┐
│  server.py           │    │  webui.py             │
│  FastMCP 工具层      │    │  静态文件 + API       │
├─────────────────────┤    ├──────────────────────┤
│  aggregator（聚合）   │    │  读 stats/log/配额    │
├──────────┬──────────┤    │  写 .env（Key 配置）   │
│ cache.py │ providers │    └──────────┬───────────┘
│ SQLite   │ S2/OA/Web│               │
│ 缓存+日志+配额 │        │ 共享 data/cache.db   │
└──────────┴──────────┴───────────────┘
```

MCP Server 与 WebUI 为两个独立进程，通过共享 SQLite（WAL）交换观测数据；
WebUI 写 `.env`，MCP Server 重启后生效。

**核心原则：Provider 即插即用。** 新增数据源 = 新增一个实现 `PaperProvider` / `WebProvider` 协议的文件 + 在 `registry` 注册一行，server.py 与聚合层零改动。

## 4. 统一数据模型（`models/paper.py`）

```python
class Paper(BaseModel):
    title: str
    authors: list[str]
    year: int | None
    venue: str | None          # 会议/期刊
    doi: str | None
    abstract: str | None
    citation_count: int | None
    url: str | None            # 原始页面
    pdf_url: str | None        # 仅合法 OA 链接
    source: str                # 数据源标识，如 "semantic_scholar"
    source_id: str             # 数据源内唯一 id
    source_url: str            # 数据源 API 记录地址（溯源用）
    retrieved_at: datetime
```

作者与网页结果同样有对应模型（`Author`、`WebResult`），字段统一原则一致。

## 5. 工具清单（v1，7 个）

| 工具 | 功能 | 数据源 |
|---|---|---|
| `search_papers` | 关键词检索，多源聚合去重 | S2 + OpenAlex (+arXiv) |
| `get_paper` | 单篇详情（按 DOI/来源 id） | S2 |
| `get_citations` | 引用/被引列表，`direction=in|out` | S2 |
| `search_authors` | 研究人员检索 | OpenAlex |
| `get_author_works` | 某作者论文列表 | OpenAlex |
| `search_web` | 通用网页检索 | 可插拔 Web provider |
| `extract_webpage` | 网页正文提取 | 可插拔 Web provider |

通用性约定：

- 所有工具的 docstring 同时是给**任何** LLM 客户端的说明，写清楚参数语义、单位、失败行为。
- 错误不抛异常打断 Agent，而是返回 `{"error": "...", "hint": "..."}` 结构。
- 分页统一用 `limit`（1–100）+ `offset`。
- 返回 JSON 可序列化、无嵌套歧义；字段缺失为 `null` 而非空串。

## 6. 可靠性设计

- **缓存**：SQLite（WAL、每操作独立短连接、线程安全），key = `(provider, endpoint, 参数哈希)`，TTL 可配（默认 24h）；过期条目懒清理。
- **重试**：仅 429/5xx/网络错误重试；指数退避，尊重 `Retry-After`（秒数/毫秒/绝对时间/HTTP-date/相对秒五种格式）；普通 4xx 立即失败不重试；退避上限 30s。
- **超时**：单请求 30s，聚合层对每个 provider 独立超时，单源失败降级返回部分结果并注明。
- **日志**：每次对外调用记录状态（ok/cache_hit/error）、耗时、条数；自动裁剪保留最近 5000 条。
- **配额**：`X-RateLimit-*` 响应头实时捕获入库，WebUI 展示余量与重置时间。
- **并发**：provider 实例按事件循环隔离（contextvars），MCP Server 与 WebUI 各自循环互不干扰。
- **去重**：DOI 优先；无 DOI 用归一化标题。同篇多源命中时合并缺失字段，保留主源身份。
- **schema 迁移**：`meta.schema_version` 标记，结构变更时旧库自动重建。

## 6.1 WebUI（v1.2 新增）

定位：本地/内网运维台，非面向公网的产品。

- 后端 `webui.py`：仅标准库（`http.server`），提供 `/api/*` 与静态文件，无额外依赖。
- 前端 `web/static/`：原生 HTML/CSS/JS，无构建、无框架；简约低饱和风格。
- 分区：总览（统计卡片/趋势图/数据源明细）、API 配额、检索测试、检索日志、Key 配置、文档教程（含免费 API 申请入口与本仓库文档在线阅读）。
- 安全：Key 打码回传；静态与文档路由白名单 + 路径穿越防护；无鉴权，仅限可信内网。

## 7. 实施路线

1. **P0（已交付，v1）**：7 个工具 + 缓存 + 重试 + 去重 + 15 个测试 + 三份文档。
2. **P1（已交付，v1.2）**：WebUI（配置/测试/观测/文档）；配额捕获；24h 趋势。
3. **P2（计划）**：arXiv/Crossref provider；OA PDF 检索增强（Unpaywall）；引用网络分析工具；文献综述辅助。

## 8. 头脑风暴审核记录

参与视角：架构师、API 稳定性、科研用户、MCP 生态合规。

| 视角 | 提出的问题 | 处理 |
|---|---|---|
| 架构师 | 单文件 MVP 会随 provider 增长失控 | 采用 provider 注册表 + 协议接口（已纳入 §3） |
| 架构师 | `search_papers` 聚合多源时延迟不可控 | 每 provider 独立超时 + 降级（§6） |
| API 稳定性 | S2 匿名请求限流严格，聚合会放大调用量 | 缓存前置；`search_papers` 支持 `sources` 参数让调用方可只查单源 |
| API 稳定性 | AnySearch 若无官方稳定 API，包装层会假死 | Web provider 定义为接口 + 环境变量选择实现；未配置时工具返回明确"未配置"提示而非报错 |
| 科研用户 | 引用数取哪个源？ | 聚合时保留各源自带的 `citation_count`，主字段取 S2（其引用图谱最全），冲突不静默合并 |
| 科研用户 | 结果必须可溯源 | §4 强制溯源字段；缓存即检索日志 |
| MCP 合规 | 工具数量多会不会让客户端混淆？ | 7 个是上限；每个 docstring 首句写明"何时用我"，避免重叠描述 |
| MCP 合规 | 全文下载版权风险 | 只返回 OA 链接，不代理下载正文 |
| 通用性（用户核心诉求） | 设计不能假设调用方是 Pi | server 名、工具描述、配置文档全部 agent 中立；README 给出 Pi/Claude Desktop/Cursor 三种客户端的通用 stdio 配置片段 |

**审核结论**：原方案方向正确（统一封装优于装三个独立 MCP），按上表修正后进入实现。关键改动是 provider 可插拔架构、聚合层降级策略、以及彻底的 Agent 无关化。
