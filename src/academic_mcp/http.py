"""Provider 公共基础设施：带重试/退避的 HTTP 请求。"""
from __future__ import annotations

import asyncio
import time
from email.utils import parsedate_to_datetime

import httpx

from . import config

# 退避上限，避免 Retry-After 给出离谱值时挂死
MAX_BACKOFF_SECONDS = 30.0


def capture_rate_limit(url: str, resp: httpx.Response) -> None:
    """从响应头捕获 API 配额（X-RateLimit-* / X-Rate-Limit-*），持久化供 WebUI 展示。"""
    from . import cache  # 局部导入避免潜在循环依赖

    headers = {k.replace("-", "").lower(): v for k, v in resp.headers.items()}
    limit = remaining = reset = None
    for key, value in headers.items():
        if key.endswith("ratelimitlimit"):
            limit = value
        elif key.endswith("ratelimitremaining"):
            remaining = value
        elif key.endswith("ratelimitreset"):
            reset = value
    if limit is None and remaining is None:
        return
    reset_at = None
    if reset:
        try:
            ts = float(reset)
            if ts > 1e12:          # 毫秒时间戳
                reset_at = ts / 1000
            elif ts > 1e9:         # 绝对 Unix 秒
                reset_at = ts
            else:                  # 相对秒数（如 OpenAlex 的 X-RateLimit-Reset）
                reset_at = time.time() + ts
        except ValueError:
            try:
                reset_at = parsedate_to_datetime(reset).timestamp()
            except (TypeError, ValueError):
                pass

    def _int(v):
        try:
            return int(float(v))
        except (TypeError, ValueError):
            return None

    cache.save_rate_limit(
        host=httpx.URL(url).host,
        limit=_int(limit),
        remaining=_int(remaining),
        reset_at=reset_at,
    )


def _retry_delay(resp: httpx.Response | None, attempt: int) -> float:
    """429 时优先尊重 Retry-After（支持秒数与 HTTP-date 两种格式）。"""
    if resp is not None:
        retry_after = resp.headers.get("Retry-After")
        if retry_after:
            try:
                return min(float(retry_after), MAX_BACKOFF_SECONDS)
            except ValueError:
                pass  # 可能是 HTTP-date 格式
            try:
                http_date = parsedate_to_datetime(retry_after)
                delay = http_date.timestamp() - asyncio.get_event_loop().time()
                return min(max(delay, 0.0), MAX_BACKOFF_SECONDS)
            except (TypeError, ValueError):
                pass
    return min(2**attempt, MAX_BACKOFF_SECONDS)


async def request_json(
    client: httpx.AsyncClient,
    url: str,
    *,
    params: dict | None = None,
    headers: dict | None = None,
) -> object:
    """GET 请求。仅对 429/5xx/网络错误指数退避重试；其余 4xx 立即抛错。"""
    last_error: Exception | None = None
    for attempt in range(config.MAX_RETRIES):
        try:
            resp = await client.get(
                url, params=params, headers=headers, timeout=config.HTTP_TIMEOUT
            )
            capture_rate_limit(url, resp)
            if resp.status_code == 429:
                last_error = RuntimeError(f"429 rate limited: {url}")
                if attempt < config.MAX_RETRIES - 1:
                    await asyncio.sleep(_retry_delay(resp, attempt))
                continue
            if resp.status_code >= 500:
                last_error = RuntimeError(f"{resp.status_code} from {url}")
                if attempt < config.MAX_RETRIES - 1:
                    await asyncio.sleep(_retry_delay(resp, attempt))
                continue
            resp.raise_for_status()  # 其余 4xx 直接抛 HTTPStatusError，不重试
            return resp.json()
        except httpx.TransportError as exc:
            last_error = exc
            if attempt < config.MAX_RETRIES - 1:
                await asyncio.sleep(_retry_delay(None, attempt))
    raise last_error  # type: ignore[misc]


async def request_json_post(
    client: httpx.AsyncClient,
    url: str,
    *,
    json_body: dict,
    headers: dict | None = None,
) -> object:
    """POST JSON 请求，重试策略同 request_json。"""
    last_error: Exception | None = None
    for attempt in range(config.MAX_RETRIES):
        try:
            resp = await client.post(
                url, json=json_body, headers=headers, timeout=config.HTTP_TIMEOUT
            )
            capture_rate_limit(url, resp)
            if resp.status_code == 429:
                last_error = RuntimeError(f"429 rate limited: {url}")
                if attempt < config.MAX_RETRIES - 1:
                    await asyncio.sleep(_retry_delay(resp, attempt))
                continue
            if resp.status_code >= 500:
                last_error = RuntimeError(f"{resp.status_code} from {url}")
                if attempt < config.MAX_RETRIES - 1:
                    await asyncio.sleep(_retry_delay(resp, attempt))
                continue
            resp.raise_for_status()
            return resp.json()
        except httpx.TransportError as exc:
            last_error = exc
            if attempt < config.MAX_RETRIES - 1:
                await asyncio.sleep(_retry_delay(None, attempt))
    raise last_error  # type: ignore[misc]
