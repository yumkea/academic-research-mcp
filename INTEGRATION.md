# Agent 接入指南

Academic Research MCP 是**客户端无关**的 MCP Server：任何支持 Model Context Protocol 的 Agent 都能接入。本文覆盖常见客户端的接入方式、传输选择与故障排查。

---

## 1. 前置条件

- Python 3.11+、[uv](https://docs.astral.sh/uv/)
- 已完成安装：

```bash
git clone <repo-url> && cd academic-mcp
uv sync
cp .env.example .env   # 按需填写 Key（可用 WebUI 配置，见 §5）
```

**验证服务可启动**（应列出 7 个工具后随 stdin 关闭退出）：

```bash
cd academic-mcp && echo | uv run server.py
```

## 2. 传输方式选择

| 传输 | 适用场景 | 命令 |
|---|---|---|
| **stdio**（默认） | 同机客户端：Pi、Claude Desktop、Cursor、Cline 等 | `uv run server.py` |
| **Streamable HTTP** | 远程/多机共享、Docker、Web Agent | `uv run server.py --transport http` |

推荐部署方式：`./start.sh` 启动**单端口单进程**服务——WebUI 进程内嵌 MCP（经 Unix socket），对外仅 `18765` 一个端口，**统一端点**为 `http://<host>:18765/mcp`。独立 TCP 直连为高级用法（见 §8.2）。

## 3. 各客户端接入

### 3.1 Pi Agent（CLI）

```bash
pi mcp add academic -- uv run --directory /绝对路径/academic-mcp server.py
pi mcp list        # 应看到 academic 已连接
```

TUI 内 `/mcp` 可确认工具加载。

### 3.2 Claude Desktop

编辑配置文件（菜单 → Settings → Developer → Edit Config）：

- macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`
- Windows: `%APPDATA%\Claude\claude_desktop_config.json`

```json
{
  "mcpServers": {
    "academic-research": {
      "command": "uv",
      "args": ["run", "--directory", "/绝对路径/academic-mcp", "server.py"]
    }
  }
}
```

Windows 路径写法：`"args": ["run", "--directory", "C:\\path\\to\\academic-mcp", "server.py"]`。重启 Claude Desktop，工具图标应出现 academic-research。

### 3.3 Cursor

Settings → MCP → Add new global MCP server，`~/.cursor/mcp.json`：

```json
{
  "mcpServers": {
    "academic-research": {
      "command": "uv",
      "args": ["run", "--directory", "/绝对路径/academic-mcp", "server.py"]
    }
  }
}
```

### 3.4 Cline / 其他 stdio 客户端

任何接受 `{command, args, env}` 格式的客户端都一样：

```json
{
  "command": "uv",
  "args": ["run", "--directory", "/绝对路径/academic-mcp", "server.py"],
  "env": { "SEMANTIC_SCHOLAR_API_KEY": "可选：也可留在 .env" }
}
```

### 3.5 远程 HTTP 接入

推荐：用 `./start.sh` 启动（单端口单进程），端点 `http://<host>:18765/mcp`。

高级：MCP 独立 TCP 直连（绕过 WebUI）：`uv run server.py --transport http --host 0.0.0.0 --port 18000`，端点 `http://<host>:18000/mcp`，需在 `.env` 配置 `MCP_ALLOWED_HOSTS`。

客户端（支持 Streamable HTTP 的均可）：

```bash
pi mcp add academic --url http://<host>:18765/mcp
```

Claude Code：

```bash
claude mcp add --transport http academic-research http://<host>:18765/mcp
```

临时使用而不注册 MCP（直接调 WebUI 的 HTTP 接口）：

```bash
curl -s -X POST http://<host>:18765/api/search \
  -H 'Content-Type: application/json' \
  -d '{"query":"trustzone side-channel","limit":5,"year":"2022-2026"}'
```

## 4. 工具清单与调用建议

| 工具 | 何时用 | 关键参数 |
|---|---|---|
| `search_papers` | 文献调研、找代表性工作 | `year="2022-2026"`；`sources="semantic_scholar"` 可只查单源 |
| `get_paper` | 已知 id/DOI 查详情 | 支持 DOI、S2 paperId、`arXiv:2301.00001` |
| `get_citations` | 追踪后续工作/参考文献 | `direction: in=被引, out=参考文献` |
| `search_authors` | 找学者的 OpenAlex id | 先搜姓名拿 id |
| `get_author_works` | 某作者论文列表 | id 用 OpenAlex URL 或纯 id 均可 |
| `search_web` | 找代码仓库、项目主页、技术报告 | 需配置 Web provider |
| `extract_webpage` | 读网页正文 | 需配置 Web provider |

给 Agent 的提示词建议：

- 检索学术论文一律先 `search_papers`，不要用 `search_web` 搜论文（覆盖差）。
- 需要可复现论文时：`search_papers` → 从结果取 `pdf_url`/`url` → `extract_webpage` 或 `search_web` 找 GitHub。
- 引用数、年份、venue 以返回字段为准；结果均带 `source`/`source_url`/`retrieved_at`，生成综述时应保留出处。

## 5. 配置与观测（WebUI）

```bash
uv run webui.py                 # http://127.0.0.1:18765
uv run webui.py --host 0.0.0.0  # 局域网访问（无鉴权，仅限可信内网）
```

六个分区：总览（统计/趋势/数据源明细）、API 配额（响应头实时捕获）、检索测试、检索日志、Key 配置、文档教程（免费 API 申请入口与本仓库文档在线阅读）。

注意：WebUI 修改 `.env` 后，**已启动的 MCP server 需重启**才读取新 Key（stdio 模式下客户端每次会话重启 server，通常自动生效）。

## 6. 故障排查

| 现象 | 原因与处理 |
|---|---|
| 客户端里看不到工具 | `cd academic-mcp && echo \| uv run server.py` 手动验证；检查路径是否绝对路径、`uv` 是否在客户端可见的 PATH 中 |
| S2 频繁 429 / 报错 | 匿名额度低；申请 Key 填入 `.env`，或用 `sources="openalex"` 只查 OpenAlex |
| `search_web` 返回"未配置" | 设置 `WEB_SEARCH_PROVIDER=tavily` + `TAVILY_API_KEY`，重启 server |
| OpenAlex 提示礼貌池 | 填 `OPENALEX_EMAIL` 即可 |
| 结果为空 | 学术检索用英文关键词效果好；检查 `year` 格式（`2022-2026`） |
| 缓存返回旧数据 | 删除 `data/cache.db` 或调低 `CACHE_TTL_SECONDS` |

## 7. 安全与合规

- `.env` 含 Key，已在 `.gitignore` 中，不要提交或分享。
- HTTP 传输无内置鉴权，仅限可信内网。
- `pdf_url` 只返回合法开放获取链接；工具不代理下载受版权保护的全文。

---

## 8. 多服务器共享（常驻 HTTP 服务）

把 MCP Server 部署在一台机器上常驻，其他机器（同局域网/VPN）通过 Streamable HTTP 共用同一份服务、缓存与配额。

### 8.1 本机部署（systemd 用户级，已配置）

推荐直接使用一键脚本（自动生成/更新单元文件并启动）：`./start.sh`，详见 [docs/USAGE.md](docs/USAGE.md)。

也可手动安装：仓库内提供一个单元文件 `deploy/academic-mcp.service`（单进程：WebUI + 内嵌 MCP，端口 18765）。

```bash
mkdir -p ~/.config/systemd/user
sed 's/^User=.*$//' deploy/academic-mcp.service > ~/.config/systemd/user/academic-mcp.service
systemctl --user daemon-reload
systemctl --user enable --now academic-mcp
loginctl enable-linger $USER      # 开机自启（登出后仍运行）
```

> 旧版双单元（`academic-mcp` + `academic-mcp-webui`）部署：直接 `./start.sh restart` 会自动停用并移除多余单元。

常用命令：

```bash
systemctl --user status academic-mcp      # 状态
systemctl --user restart academic-mcp     # 改完 .env 后重启
journalctl --user -u academic-mcp -f      # 实时日志
```

如需系统级单元（以 root 运行），直接 `sudo cp deploy/*.service /etc/systemd/system/`（保留 `User=` 行并改成本机用户名）。

### 8.2 Host 白名单与鉴权

默认的单端口内嵌模式**无需配置白名单**（MCP 经 UDS 由 WebUI 内部转发）。仅独立 TCP 直连模式需要：

```bash
# 允许的 Host（逗号分隔，支持通配）；不直连局域网则留空
MCP_ALLOWED_HOSTS=192.168.0.152:*,192.168.0.*:*,academic-mcp:*

# 强烈建议：设置后客户端须带 Authorization: Bearer <token>
MCP_AUTH_TOKEN=<随机长字符串，如 openssl rand -hex 32 生成>
```

### 8.3 其他服务器接入

端点：`http://<服务器IP>:18765/mcp`（单端口单进程；独立 TCP 直连为 `:18000`）

**Pi Agent**

```bash
pi mcp add academic --url http://192.168.0.152:18765/mcp
# 设置了 MCP_AUTH_TOKEN 时另加 --bearer-token-env-var ACADEMIC_TOKEN
```

**Claude Code**

```bash
claude mcp add --transport http academic-research http://192.168.0.152:18765/mcp
```

**通用 JSON 客户端**（支持带 headers 的客户端）

```json
{
  "mcpServers": {
    "academic-research": {
      "type": "http",
      "url": "http://192.168.0.152:18765/mcp",
      "headers": { "Authorization": "Bearer <你的 token>" }
    }
  }
}
```

**仅支持 stdio 的客户端**（Claude Desktop 等）可用 `mcp-remote` 桥接：

```json
{
  "mcpServers": {
    "academic-research": {
      "command": "npx",
      "args": ["-y", "mcp-remote", "http://192.168.0.152:18765/mcp",
               "--header", "Authorization: Bearer <你的 token>"]
    }
  }
}
```

### 8.4 防火墙

```bash
sudo ufw allow from 192.168.0.0/24 to any port 18765 proto tcp   # 唯一需要开放的端口
```

注意：WebUI 无登录鉴权（页面内可读写 API Key），**不要**对公网开放；如需公网访问，请置于带 TLS 与鉴权的反向代理之后。

### 8.5 多实例取舍

- **单实例（推荐）**：所有服务器共用一个进程，共享缓存与配额统计，API 额度利用率最高。
- **多实例**：各机器独立部署时，各自维护 `data/cache.db`，配额与缓存不共享；单机资源隔离更好。

---

## 9. Web 检索：SearXNG 自建实例

`search_web` / `extract_webpage` 支持两种数据源，可单独使用也可级联。

### 9.1 配置

```bash
# .env
WEB_SEARCH_PROVIDER=auto                    # auto | searxng | tavily | none
SEARXNG_URL=http://127.0.0.1:8888          # 自建实例地址
SEARXNG_LANGUAGE=auto
# 可选：限定分类/引擎
# SEARXNG_CATEGORIES=general,it,science
# SEARXNG_ENGINES=google,bing,github

TAVILY_API_KEY=...                         # 兜底源
```

SearXNG 实例需在 `settings.yml` 开启 JSON 格式：

```yaml
search:
  formats:
    - html
    - json
```

验证：`curl "http://127.0.0.1:8888/search?q=test&format=json"` 应返回 JSON。

### 9.2 级联策略（auto）

1. 先请求 SearXNG（免费、低延迟）；
2. 若请求失败、无结果，或**返回结果与查询词无重合**（上游风控/验证码页面常返回热点内容），自动切换 Tavily；
3. 响应中 `provider_used` 标明实际生效源，`warnings` 说明降级原因。

仅支持 stdio 但需要自建实例的客户端无特殊要求，MCP Server 直接请求 SearXNG 即可。

### 9.3 修复后的实例配置（2026-11-06）

原实例的通用引擎（Google/Bing/DDG/Brave/Baidu/Sogou 等）被上游风控：Bing 会返回 200 + 正常搜索页结构，但结果是随机的热门/词典内容（同一查询三次返回 CNN、Yahoo、Tamiflu），其余引擎 403/CAPTCHA。经容器内直连验证，代理链路本身正常，问题在于这些引擎对数据中心出口 IP 的软降级。

修复方式：在 `settings.yml` 中**只启用基于官方学术 API 的引擎**（不经通用搜索引擎）：

```yaml
use_default_settings:
  engines:
    keep_only: [arxiv, crossref, semantic scholar, google scholar, pubmed, github, wikipedia]
engines:
  - name: arxiv
    engine: arxiv
    disabled: false
  # ... 同上逐个声明，engine 字段必填
```

学术引擎位于 `science` / `scientific publications` 分类，默认 `general` 分类查不到任何结果。本项目的 `SearXNGWebProvider` 已默认请求 `categories=science,scientific publications`（可用 `SEARXNG_CATEGORIES` 覆盖）。

修复后实测：查询 `TZ-LLM TrustZone` 返回 ACM 的 TZ-LLM 论文、`trusted execution environment neural processing unit` 返回 IEEE 的 TNPU 论文，`search_web` 的 `provider_used=searxng`，无需 Tavily 兜底。

提示：`/api/health` 的 HTTP 200 只代表实例在线，不代表结果质量；`auto` 模式仍保留相关性判定与 Tavily 兜底，防止上游再次降级。
