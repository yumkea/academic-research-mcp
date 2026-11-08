#!/usr/bin/env bash
# ============================================================
# Academic Research MCP 一键启动脚本（单端口单进程）
#
# 一个进程同时提供：
#   - WebUI 观测台     http://<host>:18765/
#   - MCP 端点         http://<host>:18765/mcp（进程内嵌，经 Unix socket）
#   - 临时 HTTP API    http://<host>:18765/api/search 等
#
# 用法:
#   ./start.sh              # 启动（已启动则重启，使新配置生效）
#   ./start.sh start|stop|restart|status
#
# 端口可用环境变量覆盖（也可写入 .env 的 WEBUI_PORT）:
#   WEBUI_PORT=18765 WEBUI_HOST=0.0.0.0 ./start.sh
#
# 优先使用 systemd 用户级单元（开机自启、崩溃自动拉起）；
# 无 systemd 环境时自动降级为 nohup 后台进程（PID 与日志在 .run/ 下）。
# ============================================================
set -euo pipefail
cd "$(dirname "$0")"

WEBUI_HOST="${WEBUI_HOST:-0.0.0.0}"
WEBUI_PORT="${WEBUI_PORT:-18765}"

UV="${UV:-$HOME/.local/bin/uv}"
command -v "$UV" >/dev/null 2>&1 || UV="$(command -v uv || echo uv)"

RUN_DIR=".run"
UNIT="academic-mcp"
PID_FILE="$RUN_DIR/webui.pid"
LOG_FILE="$RUN_DIR/webui.log"

mkdir -p "$RUN_DIR"

have_systemd() {
  command -v systemctl >/dev/null 2>&1 \
    && { [[ "$(systemctl --user is-system-running 2>/dev/null)" == "running" ]] \
      || [[ "$(systemctl --user is-system-running 2>/dev/null)" == "degraded" ]]; }
}

write_unit() {
  mkdir -p ~/.config/systemd/user
  cat > ~/.config/systemd/user/${UNIT}.service <<EOF
[Unit]
Description=Academic Research MCP (WebUI + embedded MCP, :${WEBUI_PORT})
Documentation=file://$(pwd)/INTEGRATION.md
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=$(pwd)
Environment="PATH=$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin"
ExecStart=$UV run webui.py --host ${WEBUI_HOST} --port ${WEBUI_PORT}
Restart=always
RestartSec=3
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=default.target
EOF
  systemctl --user daemon-reload
}

# 旧的双单元部署：停用并移除 MCP 独立单元
cleanup_legacy_units() {
  if systemctl --user list-unit-files 2>/dev/null | grep -q "^academic-mcp-webui.service"; then
    systemctl --user disable --now academic-mcp-webui 2>/dev/null || true
    rm -f ~/.config/systemd/user/academic-mcp-webui.service
    LEGACY_CLEANED=1
  fi
}

sd_start() {
  write_unit
  systemctl --user enable --now "${UNIT}" 2>/dev/null || true
  systemctl --user restart "${UNIT}"
}

sd_stop() {
  systemctl --user stop "${UNIT}" 2>/dev/null || true
}

bg_stop() {
  if [[ -f "$PID_FILE" ]]; then
    kill "$(cat "$PID_FILE")" 2>/dev/null || true
    rm -f "$PID_FILE"
  fi
  pkill -f "uv run webui.py" 2>/dev/null || true
}

bg_start() {
  bg_stop
  nohup "$UV" run webui.py --host "$WEBUI_HOST" --port "$WEBUI_PORT" \
    >"$LOG_FILE" 2>&1 & echo $! >"$PID_FILE"
}

wait_healthy() {
  local ok=1
  # MCP：经统一端口发一次 initialize 握手；WebUI：查统计接口
  for _ in $(seq 1 30); do
    sleep 1
    if curl -sf -o /dev/null --max-time 2 "http://127.0.0.1:${WEBUI_PORT}/api/stats" \
       && curl -sf -o /dev/null --max-time 3 -X POST "http://127.0.0.1:${WEBUI_PORT}/mcp" \
          -H "Content-Type: application/json" \
          -H "Accept: application/json, text/event-stream" \
          -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"start-sh","version":"0"}}}'; then
      ok=0; break
    fi
  done
  if [[ $ok -eq 0 ]]; then
    echo
    echo "✔ 启动成功（单端口单进程：WebUI + MCP 内嵌）"
    echo "  统一端点 : http://${WEBUI_HOST}:${WEBUI_PORT}/mcp     （Agent 接入）"
    echo "  WebUI    : http://${WEBUI_HOST}:${WEBUI_PORT}/        （观测台 + 临时 HTTP API）"
    echo "  局域网接入提示：把 ${WEBUI_HOST} 换成本机局域网 IP 即可，无需配置 Host 白名单"
  else
    echo "⚠ 服务未就绪，请查看日志：" >&2
    have_systemd && journalctl --user -u "$UNIT" --no-pager -n 30 >&2 \
      || { tail -n 30 "$LOG_FILE" >&2; }
    return 1
  fi
}

status() {
  echo "== systemd 状态 =="
  systemctl --user status "$UNIT" --no-pager 2>/dev/null | grep -E '●|Active|Main PID' || echo "（未使用 systemd）"
  echo "== 端口监听 =="
  (command -v ss >/dev/null && ss -tln | grep -E ":${WEBUI_PORT}\b") || true
  echo "== 健康检查 =="
  curl -s -o /dev/null -w "WebUI -> HTTP %{http_code}\n" --max-time 3 "http://127.0.0.1:${WEBUI_PORT}/api/stats" || echo "WebUI 未响应"
  curl -s -o /dev/null -w "MCP   -> HTTP %{http_code}\n" --max-time 3 -X POST "http://127.0.0.1:${WEBUI_PORT}/mcp" \
    -H "Content-Type: application/json" -H "Accept: application/json, text/event-stream" \
    -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"start-sh","version":"0"}}}' || echo "MCP 未响应"
}

case "${1:-start}" in
  start)
    LEGACY_CLEANED=0
    have_systemd && { cleanup_legacy_units; sd_start; } || bg_start
    [[ $LEGACY_CLEANED -eq 1 ]] && echo "已停用并移除旧的 academic-mcp-webui 独立单元（现单进程）"
    wait_healthy ;;
  restart)
    LEGACY_CLEANED=0
    have_systemd && { cleanup_legacy_units; sd_start; } || bg_start
    [[ $LEGACY_CLEANED -eq 1 ]] && echo "已停用并移除旧的 academic-mcp-webui 独立单元（现单进程）"
    wait_healthy ;;
  stop)    have_systemd && sd_stop || bg_stop; echo "已停止" ;;
  status)  status ;;
  *)       echo "用法: $0 [start|stop|restart|status]"; exit 1 ;;
esac
