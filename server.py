"""MCP 入口：uv run server.py [--transport http]（HTTP 默认端口 18000，见 .env 的 MCP_HTTP_PORT）"""
from academic_mcp.server import main

if __name__ == "__main__":
    main()
