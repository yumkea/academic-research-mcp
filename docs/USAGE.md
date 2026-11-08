# 一键启动与使用指南

本文说明如何用 `start.sh` 一键启动 **单端口单进程** 服务（WebUI 观测台 + 内嵌 MCP + 临时 HTTP API），以及临时使用、Agent 接入与常见问题。

---

## 1. 一键启动

```bash
cd academic-research-mcp
./start.sh                # 启动（已在运行则重启，使新配置生效）
./start.sh stop           # 停止
./start.sh restart        # 重启
./start.sh status         # 查看状态与健康检查
```

启动成功会输出：

```
✔ 启动成功（单端口单进程：WebUI + MCP 内嵌）
  统一端点 : http://0.0.0.0:18765/mcp     （Agent 接入）
  WebUI    : http://0.0.0.0:18765/        （观测台 + 临时 HTTP API）
```

架构：**只有一个进程、一个端口 `18765`**。WebUI 进程内嵌 MCP 服务（进程内线程，经 Unix socket `.run/mcp.sock` 通信），同时提供：

| 路径 | 用途 |
|---|---|
| `/` | WebUI 观测台（Key 配置、检索测试、日志、Agent 接入） |
| `/mcp` | MCP Streamable HTTP 端点（Agent 接入） |
| `/api/search`、`/api/authors` | 临时 HTTP API（不注册 MCP 直接用） |

脚本行为：

- **优先 systemd 用户级单元**（自动写入 `~/.config/systemd/user/academic-mcp.service`，崩溃自动拉起、可开机自启）。开机自启需执行一次 `loginctl enable-linger $USER`。
- 会自动清理旧版双单元部署（停用并移除 `academic-mcp-webui.service`）。
- **无 systemd 环境自动降级**为 `nohup` 后台进程，PID 与日志在 `.run/webui.log`。
- 每次启动按当前端口配置重新生成单元文件，改端口后 `./start.sh restart` 即可。

## 2. 端口配置

| 项 | 默认 | 配置方式 |
|---|---|---|
| 统一对外端口 | `18765` | `.env` 的 `WEBUI_PORT` 或环境变量 `WEBUI_PORT` |
| 统一对外地址 | `0.0.0.0` | 环境变量 `WEBUI_HOST`（或手动启动时 `--host`） |
| MCP | 无独立端口 | 内嵌于 WebUI 进程，经 UDS `.run/mcp.sock`，不可也不需单独访问 |

```bash
WEBUI_PORT=28765 ./start.sh restart
```

手动启动（不经过脚本）：

```bash
uv run webui.py --host 0.0.0.0            # 单端口服务，默认 18765
uv run server.py                          # 仅 stdio MCP（客户端同机时用）
```

**Host 白名单**：内嵌模式下 MCP 收到的 Host 是 WebUI 回环转发，无需配置 `MCP_ALLOWED_HOSTS`（留空即可）。高级直连用法见 §7。

## 3. 临时使用一次（不加入 MCP 配置）

不想在客户端注册 MCP 服务器时，任何能执行命令的 Agent 都可以直接 curl HTTP 接口，即用即走：

```bash
# 论文检索（多源聚合去重）
curl -s -X POST http://<服务器IP>:18765/api/search \
  -H 'Content-Type: application/json' \
  -d '{"query":"trustzone side-channel","limit":5,"year":"2022-2026","sources":""}'

# 作者检索
curl -s -X POST http://<服务器IP>:18765/api/authors \
  -H 'Content-Type: application/json' \
  -d '{"query":"Yoshua Bengio","limit":5}'
```

参数：`year` 如 `"2022-2026"`；`sources` 可传 `"semantic_scholar"` 或 `"openalex"`（留空为聚合）。返回 `results` 数组含 `title/authors/year/venue/citation_count/doi/pdf_url/source` 字段。

WebUI「Agent 接入」页面可一键生成这段临时使用 Prompt（填入服务器地址后复制给对方 Agent 即可）。

## 4. WebUI：生成 Agent 接入 Prompt

打开 `http://<服务器IP>:18765/`，左侧导航 → **Agent 接入**：

1. 在「服务器地址」填入其他设备可达的 IP 或域名（默认自动填当前访问地址）；
2. 页面自动生成：
   - **方式一 · 正式接入**：整段 Prompt（含 `pi mcp add` 命令、工具清单、使用约定），复制给其他设备上的 Agent 即可长期接入；
   - **方式二 · 临时使用**：不加入 MCP 配置、直接 curl HTTP 接口的 Prompt；
   - Pi / Claude Code / 通用 JSON / mcp-remote 四种客户端的接入命令，逐条复制。

## 5. 手动接入速查

统一端点：`http://<服务器IP>:18765/mcp`

```bash
# Pi Agent
pi mcp add academic --url http://<服务器IP>:18765/mcp

# Claude Code
claude mcp add --transport http academic-research http://<服务器IP>:18765/mcp
```

通用 JSON（Cursor / Cline 等）：

```json
{
  "mcpServers": {
    "academic-research": { "type": "http", "url": "http://<服务器IP>:18765/mcp" }
  }
}
```

仅支持 stdio 的客户端（Claude Desktop 等）用 `mcp-remote` 桥接：

```json
{
  "mcpServers": {
    "academic-research": {
      "command": "npx",
      "args": ["-y", "mcp-remote", "http://<服务器IP>:18765/mcp"]
    }
  }
}
```

同机客户端也可走 stdio（不经 HTTP）：`uv run server.py`。

## 6. 防火墙

```bash
sudo ufw allow from 192.168.0.0/24 to any port 18765 proto tcp   # 唯一需要开放的端口
```

## 7. 高级：MCP 独立 TCP 直连（可选）

一般不需要。仅当想绕过 WebUI、让 MCP 独占一个 TCP 端口时：

```bash
# .env
MCP_ALLOWED_HOSTS=192.168.0.*:*

uv run server.py --transport http --host 0.0.0.0 --port 18000
# 端点 http://<服务器IP>:18000/mcp
```

## 8. 常见问题

| 现象 | 处理 |
|---|---|
| `/mcp` 返回 502 "MCP 服务未就绪" | 内嵌 MCP 还在启动，稍等重试；持续出现则查 `journalctl --user -u academic-mcp -n 50` 或 `.run/webui.log` |
| `start.sh` 提示服务未就绪 | `journalctl --user -u academic-mcp -n 50`；无 systemd 时看 `.run/webui.log` |
| 改了 `.env` 不生效 | `./start.sh restart`（WebUI 改 Key 后同样需重启） |
| 端口被占用 | 换 `WEBUI_PORT` 后重启，或 `ss -tlnp \| grep <端口>` 查占用 |
| 之前装过旧的 8000/18000 双端口版本 | 直接 `./start.sh restart`，脚本会自动停用旧单元；旧端口不再监听 |

> 安全提醒：WebUI 无登录鉴权（页面内可读写 API Key），仅限可信内网使用，不要暴露公网；如需公网，请置于带 TLS 与鉴权的反向代理之后，并配置 `MCP_AUTH_TOKEN`（对 `/mcp` 生效需配合 §7 直连模式或反代注入头）。
