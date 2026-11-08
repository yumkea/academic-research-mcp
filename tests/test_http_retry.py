"""http.py 重试逻辑单测：mock httpx 客户端，不发真实请求。"""
import asyncio

import httpx
import pytest

from academic_mcp import config
from academic_mcp.http import request_json, request_json_post


def make_client(handler):
    """构造一个 mock AsyncClient，handler(attempt, request) -> Response。"""

    class MockClient:
        def __init__(self):
            self.calls = 0

        async def get(self, url, params=None, headers=None, timeout=None):
            self.calls += 1
            return handler(self.calls, url)

        async def post(self, url, json=None, headers=None, timeout=None):
            self.calls += 1
            return handler(self.calls, url)

    return MockClient()


def resp(status: int, headers: dict | None = None) -> httpx.Response:
    request = httpx.Request("GET", "http://x/api")
    return httpx.Response(status, headers=headers or {}, json={"ok": True}, request=request)


def test_4xx_not_retried():
    """普通 4xx（如 400/404）不应重试。"""
    client = make_client(lambda attempt, url: resp(400))

    async def run():
        with pytest.raises(httpx.HTTPStatusError):
            await request_json(client, "http://x/api")
        assert client.calls == 1  # 只调一次

    asyncio.run(run())


def test_429_retried_then_success():
    """429 重试后成功，且尊重 Retry-After: 0。"""
    state = {"n": 0}

    def handler(attempt, url):
        state["n"] = attempt
        if attempt < 2:
            return resp(429, {"Retry-After": "0"})
        return resp(200)

    client = make_client(handler)

    async def run():
        data = await request_json(client, "http://x/api")
        assert data == {"ok": True}
        assert client.calls == 2

    asyncio.run(run())


def test_http_date_retry_after_accepted():
    """Retry-After 为 HTTP-date 格式时不崩，仍能重试。"""
    state = {"n": 0}

    def handler(attempt, url):
        state["n"] = attempt
        if attempt == 1:
            return resp(429, {"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"})
        return resp(200)

    client = make_client(handler)

    async def run():
        data = await request_json(client, "http://x/api")
        assert data == {"ok": True}

    asyncio.run(run())


def test_exhausted_retries_raises():
    """持续 429，重试耗尽后抛最后错误。"""
    client = make_client(lambda attempt, url: resp(429, {"Retry-After": "0"}))

    async def run():
        with pytest.raises(RuntimeError, match="429"):
            await request_json(client, "http://x/api")
        assert client.calls == config.MAX_RETRIES

    asyncio.run(run())


def test_post_json_works():
    client = make_client(lambda attempt, url: resp(200))

    async def run():
        data = await request_json_post(
            client, "http://x/api", json_body={"q": "test"}
        )
        assert data == {"ok": True}

    asyncio.run(run())
