# 测试说明

全部单元测试不发起真实网络请求（外部 API 用 mock / fixture），可离线运行。

## 运行

```bash
uv run pytest            # 全部 15 个
uv run pytest -q         # 安静模式
uv run pytest tests/test_cache.py   # 单文件
```

## 覆盖范围

| 文件 | 数量 | 覆盖内容 |
|---|---|---|
| `test_providers.py` | 3 | S2/OpenAlex 字段映射（fixture JSON）、DOI 优先去重键、标题归一化去重、OpenAlex 倒排摘要重建 |
| `test_http_retry.py` | 5 | 普通 4xx 不重试、429 重试后成功、`Retry-After` HTTP-date 兼容、重试耗尽抛错、POST JSON 请求 |
| `test_cache.py` | 3 | 缓存读写与 TTL 过期清理、日志与统计口径（`cache_hit` 不计失败）、日志裁剪 |
| `test_aggregator.py` | 4 | 单源失败降级、事件循环隔离、去重合并保留主源身份 |

## 约定

- fixture 放 `tests/fixtures/`，是真实 API 响应的最小化剪裁，用于锁定字段映射行为；
- mock httpx 时用 `httpx.Request` + `httpx.Response(request=...)` 构造，否则 `raise_for_status()` 抛错；
- 涉及 SQLite 的测试用 pytest 的 `tmp_path` + `monkeypatch` 重定向 `CACHE_DB_PATH`，不污染真实数据。

## 端到端验证（手动，不进 CI）

真实 API 的冒烟验证在开发时人工执行过，包括：多源聚合检索、年份过滤、作者检索与论文列表、缓存二次命中（`cache_hit`）、429 降级（S2 无 Key）、配额头捕获（OpenAlex）。若上游字段变更导致 fixture 过期，以真实响应为准更新 fixture。
