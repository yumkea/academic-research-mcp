# 学术调研能力对比测试报告

| 项目 | 内容 |
|---|---|
| 报告版本 | v1.0（2026-11-06） |
| 测试主题 | TEE / TrustZone 上的 NPU 推理 |
| A 组 | MCP 学术源：Semantic Scholar + OpenAlex，聚合去重 |
| B 组 | 仅 SearXNG：本机自建实例（修复后，学术 API 引擎） |
| 结论 | **A 组综合胜出**；B 组仅在速度上领先，定位为补漏源；两者并集可提升召回 69% |
| 原始数据 | `BENCHMARK_DATA.json`、`/tmp/bench_perquery.json`、`/tmp/repeat.json` |

---

## 1. 摘要

在相同检索式、相同条数、全新缓存条件下，A 组（MCP 学术源）在**元数据完整度、引用网络、跨源去重、主题保真度**四个维度决定性领先；B 组（SearXNG）仅在**响应速度**（2.32 s vs 3.79 s）与**错误数**（0 vs 5）上占优。

关键数字：

- A：52 篇去重论文，96% 有 DOI，98% 有会议/期刊，100% 有引用数，75% 有 OA 全文
- B：44 条结果，7% 的 URL 含 DOI，0 条有会议/期刊与引用数，只有搜索摘要
- 同一查询下，A 返回严格命中 "TrustZone/TEE" 的论文，B 返回泛 NPU 推理论文（丢失主题约束）
- 两组合并去重约 88 篇，比单用 A 提升 69%

---

## 2. 测试背景

本项目的 Web 检索原先依赖通用搜索引擎。排障中发现本机 SearXNG 实例的通用引擎（Google/Bing/DDG/Brave/百度/搜狗）被上游风控软降级：Bing 返回 `HTTP 200` 且页面结构正常，但内容是随机的热点页（同一查询三次分别返回 CNN、Yahoo Mail、Tamiflu），其余引擎 403/CAPTCHA。

修复方式是只启用基于官方学术 API 的引擎（arXiv、Crossref、Semantic Scholar、Google Scholar、PubMed、GitHub、Wikipedia），并让 provider 自动请求 `science` 分类（学术引擎不在默认 `general` 分类中）。

因此本次对比的是**修复后、处于可用状态**的 SearXNG，避免把"配置故障"误判为"方案劣势"。

---

## 3. 被测对象

### 3.1 A 组：MCP 学术源

```
search_papers(query, limit=8)
  → 并发请求 Semantic Scholar /paper/search + OpenAlex /works
  → 各自映射为统一 Paper 模型
  → 按 DOI（优先）或归一化标题去重
  → 返回结构化论文列表 + errors（单源失败降级信息）
```

- 每源最多 `limit` 条，聚合后可能超过 `limit`（去重前是两源之和）
- 无 Key 时 S2 限流（429），由 OpenAlex 接管

### 3.2 B 组：SearXNG

```
SearXNGWebProvider.search(query, limit=8)
  → GET {SEARXNG_URL}/search?q=...&format=json&categories=science,scientific publications
  → 实例内并行查询 arXiv / Crossref / Semantic Scholar / Google Scholar / PubMed / GitHub / Wikipedia
  → 映射为 WebResult（title/url/snippet/source/retrieved_at）
```

- 实例无缓存，每次请求实时回源
- `limit` 为总条数上限

### 3.3 参数与环境

| 项目 | 取值 |
|---|---|
| 检索式 | 两方完全相同的 6 条（附录 A） |
| 每条上限 | 8 |
| 缓存 | A 组使用全新缓存库；B 组实例无缓存 |
| 并发 | 顺序执行，避免相互干扰 |
| 环境 | 同一台机器、同一时段、同一网络出口 |
| Python / 依赖 | Python 3.11，httpx，mcp 1.30 |

---

## 4. 测试设计

### 4.1 指标定义

| 指标 | 定义 / 计算方式 |
|---|---|
| 去重结果数 | 按 DOI（A）或 URL（B）去重后的唯一条目数 |
| 学术链接占比 | 结果 URL/来源 URL 命中 arXiv、doi.org、ACM、IEEE、NDSS、USENIX、Springer、PubMed 等学术域名的比例 |
| DOI 覆盖率 | 结构化字段中含 DOI 的比例（B 以 URL 中出现 DOI 计） |
| 元数据完整度 | DOI、venue、year 三项覆盖率的算术平均 |
| 引用数据覆盖 | `citation_count` 非空的比例 |
| 摘要覆盖 | A 取 `abstract`，B 取 `snippet` 非空比例 |
| OA 全文覆盖 | `pdf_url` 非空比例 |
| 主题保真度 | 结果文本（标题 + 摘要/URL + 摘要片段）命中主题词表的比例；≥1 词与 ≥2 词两档 |
| 响应速度 | 单次查询墙钟时间，单位秒 |
| 错误数 | 抛异常或返回错误的查询/源次数 |
| 可重复性 | 同一查询执行 3 次，结果 URL 集合的两两 Jaccard 相似度 |
| 交叉重叠 | A 论文标题与 B 结果标题标准化后相同或前缀匹配的比例 |

主题词表：`trustzone, tee, npu, inference, accelerator, confidential, trusted execution, on-device, neural processing, enclave, arm`

### 4.2 采集方式

- A 组：`aggregator.search_papers_aggregated()`，与 MCP 工具 `search_papers` 同一代码路径
- B 组：`SearXNGWebProvider().search()`，与 MCP 工具 `search_web`（`WEB_SEARCH_PROVIDER=searxng`）同一代码路径
- 脚本：`/tmp/bench.py`（主测）、`/tmp/perquery.py`（逐查询）、重复性测试为内联脚本
- 原始输出：`/tmp/bench.json`、`/tmp/bench_perquery.json`、`/tmp/repeat.json`；主测数据已归档为仓库内 `BENCHMARK_DATA.json`

---

## 5. 结果

### 5.1 总览

| 指标 | A · MCP 学术源 | B · 仅 SearXNG | 胜出 |
|---|---|---|---|
| 去重后结果 | 52 篇 | 44 条 | A |
| 学术站点链接 | 52（100%） | 32（73%） | A |
| 带 DOI | 50（96%） | 3（7%） | A |
| 带会议/期刊 | 51（98%） | 0 | A |
| 带年份 | 52（100%） | 0 | A |
| 带引用数 | 52（100%） | 0 | A |
| 带摘要 | 51（98%） | 28（64%，仅搜索摘要） | A |
| OA 全文链接 | 39（75%） | 0 | A |
| 溯源字段 | 源记录 URL + 检索时间 | 结果 URL + 检索时间 | 平手 |
| 引用关系查询 | 支持 | 不支持 | A |
| 跨源去重 | DOI / 标题 | 无 | A |
| 结构化字段数 | 13 | 6 | A |
| 总耗时 | 22.76 s | 13.94 s | B |
| 单次平均 | 3.79 s | 2.32 s | B |
| 错误数 | 5（S2 限流，均降级成功） | 0 | B |
| 主题词命中 ≥1 | 96%（50/52） | 84%（37/44） | A |
| 主题词命中 ≥2 | 73%（38/52） | 68%（30/44） | A |

### 5.2 归一化评分（0–100）

| 维度 | A | B | 计分依据 |
|---|---|---|---|
| 召回量 | 100 | 85 | 以较大值为 100 |
| 学术链接占比 | 100 | 73 | 覆盖率 |
| 元数据完整度 | 97 | 0 | DOI/venue/year 均值 |
| 引用数据 | 100 | 0 | 覆盖率 |
| OA 全文 | 75 | 0 | 覆盖率 |
| 摘要/正文 | 98 | 64 | 覆盖率 |
| 响应速度 | 61 | 100 | 以较快者为 100（反比） |
| 学术网络 | 100 | 0 | 是否支持被引/参考文献 |

### 5.3 逐查询明细（全新缓存）

| # | 检索式 | A 条数 | A 耗时 | A 错误 | B 条数 | B 耗时 | B 错误 | 同题交集 |
|---|---|---|---|---|---|---|---|---|
| 1 | TrustZone NPU inference | 12 | 1.45 s | 0 | 8 | 2.30 s | 0 | 0 |
| 2 | trusted execution environment neural processing unit | 8 | 3.80 s | 1 | 8 | 1.04 s | 0 | 0 |
| 3 | TEE secure AI accelerator inference | 8 | 4.29 s | 1 | 8 | 2.22 s | 0 | 0 |
| 4 | TrustZone on-device machine learning inference | 8 | 4.23 s | 1 | 8 | 2.00 s | 0 | 0 |
| 5 | confidential computing NPU inference | 8 | 4.26 s | 1 | 8 | 1.55 s | 0 | 2 |
| 6 | secure machine learning ARM TrustZone accelerator | 8 | 4.08 s | 1 | 8 | 0.92 s | 0 | 0 |
| — | **合计 / 均值** | — | **3.69 s** | **5** | — | **1.67 s** | **0** | **2** |

说明：本表来自独立的逐查询批次（各自全新缓存），与 §5.1 主测批次的聚合值（22.76 s / 3.79 s）略有差异，属批次波动。

- A 组第 1 条返回 12 条，是两源各返 8 条后仅部分去重的结果（`limit` 语义为「每源上限」），并非异常。
- A 组每次 S2 429 触发重试（指数退避），是其单次耗时高于 B 的主要原因。
- 同题交集在不同批次间波动（0–3 条/查询），见 §5.6。

### 5.4 元数据完整度

| 字段 | A（52 篇） | B（44 条） |
|---|---|---|
| DOI | 50（96%） | 3（7%，仅 URL 中出现） |
| 会议/期刊 | 51（98%） | 0 |
| 年份 | 52（100%） | 0 |
| 作者列表 | 52（100%） | 0 |
| 引用数 | 52（100%） | 0 |
| 摘要 | 51（98%） | 28（64%） |
| OA PDF | 39（75%） | 0 |
| 源记录 URL | 52（100%） | 44（100%） |
| 检索时间 | 52（100%） | 44（100%） |

字段清单对比：

- `Paper`（A）：`title, authors, year, venue, doi, abstract, citation_count, url, pdf_url, source, source_id, source_url, retrieved_at`（13 项）
- `WebResult`（B）：`title, url, snippet, content, source, retrieved_at`（6 项）

> 注：SearXNG 原始 JSON 实际返回 `pubdate`、`author`、`metadata` 等字段，但当前 `WebResult` 适配层未映射，这是 B 组可改进项（§8）。

### 5.5 主题保真度

同一查询 `TrustZone NPU inference` 的返回对比：

**A 组**（严格贴合 TrustZone/TEE + NPU 推理）

| 年份 | 标题 | 出处 | 引用 |
|---|---|---|---|
| 2024 | Ascend-CC: Confidential Computing on Heterogeneous NPU for Emerging Generative AI Workloads | arXiv | 4 |
| 2026 | TZ-LLM: Protecting On-Device Large Language Models with Arm TrustZone | EuroSys | 2 |
| 2026 | Cross-Core Inference Offload as an Operating-System Service on Dual-Core | arXiv | 0 |
| 2026 | FlexServe: A Fast and Secure LLM Serving System for Mobile Devices | arXiv | 0 |

**B 组**（均为 NPU 推理，但丢失 TrustZone/TEE 约束）

| 标题 | 链接域名 |
|---|---|
| Latency Prediction for LLM Inference on NPU Systems | arxiv.org |
| Development of NPU Operating System Platform for Inference of Multiple Neural Networks | dbpia.co.kr |
| When NPUs Are Not Always Faster: A Stage-Level Analysis | arxiv.org |
| Hanguang 800 NPU – The Ultimate AI Inference Solution for Data Centers | ieeexplore.ieee.org |
| Efficient On-Device Diffusion LLM Inference with Mobile NPU | arxiv.org |

差异原因：SearXNG 的学术引擎按相关性排序，不做「所有词必须同时出现」的约束；S2/OpenAlex 对多词学术短语的排序更贴近研究者意图。

### 5.6 交叉重叠与并集收益

主测批次中，B 的 44 条里有 **7 篇**与 A 论文标题完全一致：

1. TZ-LLM: Protecting On-Device Large Language Models with Arm TrustZone
2. Cross-Core Inference Offload as an Operating-System Service on Dual-Core Microcontrollers
3. Bifrost: Hybrid TEE-FHE Inference for Privacy-Preserving Transformer and LLM Serving
4. Privacy preserving layer partitioning for Deep Neural Network models
5. Bridging HDL Bits and Caffe: An Educational Path to AI Accelerator Design
6. Ascend-CC: Confidential Computing on Heterogeneous NPU for Emerging Generative AI Workloads
7. Machine Learning with Confidential Computing: A Systematization of Knowledge

（标题标准化后用相似度 ≥0.9 匹配，7 篇全部为 1.00 完全一致。）

并集估算：

```
并集 ≈ A(52) + B(44) − 交集(7) ≈ 88 篇
相对单用 A 提升 ≈ (88 − 52) / 52 ≈ 69%
```

**但注意交集不稳定**：重复测试中，单查询交集在 0–3 之间波动，说明 B 的结果集合有明显随机性（见 §5.7）。

### 5.7 可重复性

同一查询 `TZ-LLM TrustZone NPU inference` 连续执行 3 次（B 组）：

| 指标 | 结果 |
|---|---|
| 每次条数 | 8 / 8 / 8 |
| 两两 Jaccard（1-2 / 1-3 / 2-3） | 1.00 / 0.45 / 0.45 |
| 三次共同结果 | 5 条 |
| 首条结果 | 三次均为 TZ-LLM 论文（排序稳定） |

结论：**首条与头部结果稳定，长尾波动明显**。A 组有 24h 缓存，同一检索式二次调用直接命中缓存，可重复性更高。

### 5.8 稳定性与降级

| 场景 | A 组 | B 组 |
|---|---|---|
| 上游限流 | S2 429 → 自动降级 OpenAlex，查询仍成功 | 实例内部引擎 suspend，未返回错误的查询结果为 0 条 |
| 上游风控 | 不适用（学术 API 无软降级） | 曾出现：HTTP 200 + 随机热点页（修复前 96 条中 0 篇论文） |
| 结果为空 | 返回空列表 + errors 说明 | 返回空列表，无原因说明 |
| 可观测 | `source`/`source_url`/`errors` | 仅 `source=searxng` |

### 5.9 成本

| 项目 | A 组 | B 组 |
|---|---|---|
| 费用 | 免费（OpenAlex 10 万次/天，匿名可用） | 免费（自建实例） |
| 额度消耗 | 每次查询消耗 1–2 次 OpenAlex/S2 调用 | 不占用外部配额，但实例内部仍调用 arXiv/Crossref/S2 公共接口 |
| 部署成本 | 无需部署 | 需维护 SearXNG 实例（含引擎 suspend 监控） |

---

## 6. 分析

1. **为什么 A 的元数据碾压**：S2/OpenAlex 是元数据数据库，天然提供 DOI、venue、引用数、OA 链接；SearXNG 是搜索结果聚合器，只保证标题/URL/摘要，元数据需二次抓取（且需解析页面）。

2. **为什么 B 会丢主题约束**：搜索型引擎按整句相关性召回，`TrustZone` 作为低频词权重不足，被 `NPU inference` 主导；而 S2/OpenAlex 的检索对短语命中更敏感。

3. **为什么 B 更快**：A 每次并发两个源，且 S2 无 Key 时限流重试（退避 2–4 s）拉高均值；B 的单次请求由实例内多引擎并行完成，且无重试开销。

4. **为什么 B 仍有价值**：B 覆盖 arXiv 全文页与 IEEE/ACM 落地页，能发现 A 尚未收录的新预印本（`Cross-Core Inference Offload`、`Bifrost` 等即由 B 补入）；并集收益 69%。

5. **稳定性不是"错误少"**：B 的 0 错误是"不报错"，但修复前会静默返回垃圾结果；A 的 5 次错误是显式、可降级、可观测的。

---

## 7. 结论与选型

| 场景 | 推荐 | 理由 |
|---|---|---|
| 文献发现、综述、Related Work | **A** | 元数据与引用网络不可替代 |
| 生成参考文献条目 | **A** | 唯一提供权威 DOI/venue/年份 |
| 追踪研究脉络 | **A** | 支持被引/参考文献查询 |
| 找 OA PDF / 代码 / 项目主页 | **B** 或 Tavily | 网页覆盖面更广 |
| 极高召回（不漏关键工作） | **A + B 并集** | 召回 +69% |
| 低延迟、轻量查询 | **B** | 快 1.6 倍 |
| 离线/内网无 Key 环境 | **B** | 自建、无外部配额依赖 |

**推荐工作流**

```
search_papers（A，结构化论文 + 元数据）
   → search_web（B，补 arXiv 新作 / 代码 / 全文链接）
   → 按 DOI 或归一化标题合并去重
   → get_citations（A，追被引/参考文献）
   → extract_webpage（B，读全文正文）
```

---

## 8. 改进建议

1. **B 组补元数据**：把 SearXNG 返回的 `pubdate`、`author`、`metadata` 映射进 `WebResult`，可将元数据完整度从 0 提升到约 40–50 分。
2. **A 组配 S2 Key**：可消除 429 重试，单次耗时预计从 3.8 s 降到 1.5 s 以内。
3. **A 组暴露 `limit` 语义**：当前 `limit` 是"每源上限"，实际返回可能翻倍，建议文档明确或改为总上限。
4. **B 组实例监控**：定期检查引擎 suspend 状态；`/api/health` 的 HTTP 200 不代表结果质量，建议增加"抽样查询质量检测"。
5. **并集检索工具**：可新增一个工具，内部同时查 A/B 并按 DOI 去重，减少 Agent 侧编排成本。

---

## 9. 局限

- 单主题、6 条检索式，样本量有限，结论不代表所有学科；
- 主题相关度为关键词启发式判定，非人工标注；
- A 组处于 S2 匿名限流状态，配 Key 后延迟与召回会更好；
- B 组结果受各引擎单次返回上限（约 10 条）与引擎 suspend 状态影响，批次间波动明显（§5.7）；
- 时间点为 2026-11-06，两方上游数据与接口可能变化。

---

## 10. 复现步骤

```bash
cd academic-mcp

# 1) 确认 B 组实例可用（学术引擎）
curl -s -G "http://127.0.0.1:8888/search" \
  --data-urlencode "q=TrustZone NPU inference" \
  -d "format=json" -d "categories=science" | head -c 300

# 2) 主测（全新缓存）
rm -f /tmp/bench_cache.db
uv run python /tmp/bench.py

# 3) 逐查询明细
rm -f /tmp/perquery_cache.db
uv run python /tmp/perquery.py

# 4) 可重复性（同一查询 ×3，计算 Jaccard）
#    见 §5.7 脚本逻辑：对结果 URL 集合求两两交集/并集
```

环境变量要点：`WEB_SEARCH_PROVIDER=searxng`（或 `auto`）、`SEARXNG_URL=http://127.0.0.1:8888`、`SEARXNG_CATEGORIES` 留空（默认 `science,scientific publications`）。

---

## 附录 A：检索式

1. `TrustZone NPU inference`
2. `trusted execution environment neural processing unit`
3. `TEE secure AI accelerator inference`
4. `TrustZone on-device machine learning inference`
5. `confidential computing NPU inference`
6. `secure machine learning ARM TrustZone accelerator`

## 附录 B：B 组域名分布（44 条）

| 域名 | 条数 |
|---|---|
| arxiv.org | 19 |
| ieeexplore.ieee.org | 8 |
| linkinghub.elsevier.com | 4 |
| scitepress.org | 2 |
| dbpia.co.kr | 1 |
| dl.acm.org | 1 |
| techrxiv.org | 1 |
| theses.fr | 1 |
| 其他 | 7 |

## 附录 C：修复前的 B 组基线（对照）

| 指标 | 修复前 | 修复后 |
|---|---|---|
| 检索式 | 12 条 | 6 条 |
| 返回条数 | 96 | 44（去重） |
| 指向论文页 | 0 | 32（73% 学术站点） |
| 相关性判定 | 6/7 查询判为不相关 | 5/6 查询可返回主题结果 |
| 典型噪声 | 词典释义、营销页、NSFW 8 条 | 无 |

修复前数据来自 `/tmp/research_b.json`、`/tmp/research_b2.json`。