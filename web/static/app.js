/* Academic Research MCP WebUI 前端逻辑 */
const $ = (id) => document.getElementById(id);
const esc = (s) => (s ?? "").toString().replace(/[&<>"]/g, (c) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;",
}[c]));
const fmtMs = (ms) => ms == null ? "–" : ms >= 1000 ? (ms / 1000).toFixed(1) + "s" : ms + "ms";
const fmtNum = (n) => n == null ? "–" : n.toLocaleString();

const KEY_FIELDS = [
  ["S2", "SEMANTIC_SCHOLAR_API_KEY"],
  ["OAK", "OPENALEX_API_KEY"],
  ["TAV", "TAVILY_API_KEY"],
];
const MASK = "······";
const START_AT = Date.now();

const TITLES = {
  overview: "总览", quota: "API 配额", search: "检索测试",
  logs: "检索日志", config: "Key 配置", docs: "文档教程", arch: "架构配置",
  connect: "Agent 接入",
};
const LOADERS = {
  overview: () => { loadStats(); },
  quota: () => { loadRateLimits(); },
  logs: () => { loadLog(); },
  config: () => { loadEnv(); },
  arch: () => { loadArch(); },
  connect: () => { loadConnect(); },
};

let current = "overview";

/* ---------- 分区导航 ---------- */

function showSection(name) {
  if (!TITLES[name]) name = "overview";
  current = name;
  for (const el of document.querySelectorAll(".section")) {
    el.hidden = el.id !== `s-${name}`;
  }
  for (const a of document.querySelectorAll(".nav-item")) {
    a.classList.toggle("active", a.dataset.target === name);
  }
  $("page-title").textContent = TITLES[name];
  (LOADERS[name] || (() => {}))();
}

function initNav() {
  for (const a of document.querySelectorAll(".nav-item")) {
    a.addEventListener("click", (e) => {
      e.preventDefault();
      location.hash = a.dataset.target;
    });
  }
  window.addEventListener("hashchange", () => {
    showSection(location.hash.replace("#", ""));
  });
  showSection(location.hash.replace("#", "") || "overview");
}

function refreshAll() {
  loadEnv(true);
  (LOADERS[current] || (() => {}))();
}

/* ---------- Key 配置 ---------- */

async function loadEnv(silent = false) {
  const d = await (await fetch("/api/env")).json();
  for (const [id, key] of KEY_FIELDS) {
    $(id).value = d._configured[key] ? MASK : "";
    $(id).placeholder = d._configured[key] ? "已配置，留空保持不变" : "未配置";
  }
  $("OAE").value = d.OPENALEX_EMAIL || "";
  $("WSP").value = d.WEB_SEARCH_PROVIDER || "auto";
  $("SXURL").value = d.SEARXNG_URL || "";
  $("SXLANG").value = d.SEARXNG_LANGUAGE || "auto";
  $("env-badges").innerHTML = KEY_FIELDS.map(([, key]) =>
    `<span class="tag ${d._configured[key] ? "" : "dim"}">` +
    `${key.split("_")[0].toLowerCase()} ${d._configured[key] ? "已配置" : "未配置"}</span>`
  ).join(" ");
  // 侧边栏状态点：S2 / OpenAlex / Web
  $("env-dots").innerHTML = [
    d._configured.SEMANTIC_SCHOLAR_API_KEY,
    d._configured.OPENALEX_API_KEY || !!d.OPENALEX_EMAIL,
    d._configured.TAVILY_API_KEY,
  ].map((on) => `<i class="${on ? "on" : ""}"></i>`).join("");
  if (!silent) return d;
}

async function saveEnv() {
  const body = {
    OPENALEX_EMAIL: $("OAE").value,
    WEB_SEARCH_PROVIDER: $("WSP").value,
    SEARXNG_URL: $("SXURL").value,
    SEARXNG_LANGUAGE: $("SXLANG").value,
  };
  for (const [id, key] of KEY_FIELDS) {
    if ($(id).value && $(id).value !== MASK) body[key] = $(id).value;
  }
  await fetch("/api/env", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  loadEnv();
}

/* ---------- 检索测试 ---------- */

async function doSearch() {
  $("results").innerHTML = '<div class="meta">检索中…</div>';
  const d = await (await fetch("/api/search", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      query: $("q").value, limit: +$("limit").value,
      year: $("year").value, sources: $("src").value,
    }),
  })).json();
  if (d.error) {
    $("results").innerHTML = `<div class="err">${esc(d.error)}</div>`;
    return;
  }
  $("results").innerHTML = (d.results || []).map((p) => `<div class="paper">
    <b>${esc(p.title)}</b>
    <div class="meta">${esc((p.authors || []).slice(0, 4).join(", "))} ${p.year ? "· " + p.year : ""} ${p.venue ? "· " + esc(p.venue) : ""} · 引用 ${p.citation_count ?? "-"}</div>
    <div class="meta">${p.doi ? "DOI: " + esc(p.doi) + " · " : ""}${p.pdf_url ? `<a href="${esc(p.pdf_url)}" target="_blank" rel="noopener">OA PDF</a> · ` : ""}来源 ${esc(p.source)}</div>
  </div>`).join("")
    + (d.errors || []).map((e) => `<div class="err">${esc(e)}</div>`).join("");
}

async function doAuthors() {
  $("results").innerHTML = '<div class="meta">检索中…</div>';
  const d = await (await fetch("/api/authors", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ query: $("q").value, limit: +$("limit").value }),
  })).json();
  if (d.error) {
    $("results").innerHTML = `<div class="err">${esc(d.error)}</div>`;
    return;
  }
  $("results").innerHTML = (d.results || []).map((a) => `<div class="paper">
    <b>${esc(a.name)}</b>
    <div class="meta">${esc(a.affiliation || "-")} · 论文 ${a.works_count ?? "-"} · 引用 ${a.citation_count ?? "-"}</div>
    <div class="meta">${a.author_id ? `<a href="${esc(a.author_id)}" target="_blank" rel="noopener">${esc(a.author_id)}</a>` : ""}</div>
  </div>`).join("");
}

/* ---------- Agent 接入 ---------- */

let connPorts = { mcp: 18000, webui: 18765 };

async function loadConnect() {
  // 从后端拿实际生效的端口（.env 可改）；统一外部端点 = WebUI 端口
  try {
    const cfg = await (await fetch("/api/config")).json();
    connPorts = { mcp: cfg.transport.http_port, webui: Number(location.port) || 18765 };
  } catch { /* 用默认值 */ }
  // 地址默认填当前访问用的主机名（非本机回环时）
  const hostInput = $("conn-host");
  if (!hostInput.value) {
    const saved = localStorage.getItem("conn-host");
    const cur = location.hostname;
    hostInput.value = saved || (cur && cur !== "localhost" && cur !== "127.0.0.1" ? cur : "");
  }
  renderConnect();
}

function connEndpoint() {
  const host = ($("conn-host").value || "<服务器IP>").trim();
  return { host, base: `http://${host}:${connPorts.webui}` };
}

function renderConnect() {
  localStorage.setItem("conn-host", $("conn-host").value);
  const { host, base } = connEndpoint();
  const url = `${base}/mcp`;
  $("conn-endpoint-note").textContent =
    `统一端点 ${url} ：MCP 与 WebUI 共用端口 ${connPorts.webui}，外部只需开放这一个端口（MCP 内部监听 127.0.0.1:${connPorts.mcp}，不对外）`;

  const tools = "search_papers / get_paper / get_citations / search_authors / get_author_works / search_web / extract_webpage";
  $("conn-prompt").textContent =
`请把我部署在局域网的学术检索 MCP 服务接入你，长期使用：

1. 执行以下命令把服务添加为 MCP 服务器：

   pi mcp add academic --url ${url}

2. 执行 pi mcp list 确认 academic 已连接；如失败，检查能否访问 ${url}（网络/防火墙）。
3. 接入后可用工具：${tools}。
4. 使用约定：检索学术论文一律用 search_papers（不要用 search_web 搜论文）；需要全文时从结果取 pdf_url；引用/年份以返回字段为准，生成综述时保留 source_url 出处。

服务地址：${url}（服务器 ${host}，如不可达请告诉我）。`;

  $("conn-once").textContent =
`请帮我检索学术文献。不必注册 MCP 服务器，直接用 curl 调用我部署的学术检索 HTTP 接口（服务器 ${host}）：

# 论文检索（多源聚合去重）
curl -s -X POST ${base}/api/search \\
  -H 'Content-Type: application/json' \\
  -d '{"query":"<检索词，英文效果更好>","limit":5,"year":"","sources":""}'

# 作者检索
curl -s -X POST ${base}/api/authors \\
  -H 'Content-Type: application/json' \\
  -d '{"query":"<作者姓名>","limit":5}'

参数说明：year 可传如 "2022-2026"；sources 可传 "semantic_scholar" 或 "openalex"（留空为聚合）。
返回 JSON 的 results 数组含 title/authors/year/venue/citation_count/doi/pdf_url/source 字段。
请根据我的实际检索需求填好参数执行，并汇总结果（保留出处链接）给我。`;

  const snippets = [
    ["Pi Agent", `pi mcp add academic --url ${url}`],
    ["Claude Code", `claude mcp add --transport http academic-research ${url}`],
    ["通用 JSON（Cursor / Cline 等）", JSON.stringify({ mcpServers: { "academic-research": { type: "http", url } } }, null, 2)],
    ["仅支持 stdio 的客户端（mcp-remote 桥接）", JSON.stringify({ mcpServers: { "academic-research": { command: "npx", args: ["-y", "mcp-remote", url] } } }, null, 2)],
  ];
  $("conn-snippets").innerHTML = snippets.map(([label, code]) => `
    <div class="snippet-row">
      <div class="snippet-head"><span class="meta">${esc(label)}</span>
        <button class="sec small" onclick="copySnippet(this.closest('.snippet-row').querySelector('pre'), this)">复制</button></div>
      <pre class="snippet">${esc(code)}</pre>
    </div>`).join("");
}

async function copySnippet(pre, btn) {
  const text = pre.textContent;
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const ta = document.createElement("textarea");
    ta.value = text; document.body.appendChild(ta); ta.select();
    document.execCommand("copy"); ta.remove();
  }
  if (btn) { const old = btn.textContent; btn.textContent = "已复制 ✓"; setTimeout(() => (btn.textContent = old), 1500); }
}

/* ---------- 统计 / 配额 / 日志 ---------- */

async function loadStats() {
  const s = await (await fetch("/api/stats")).json();
  $("s-papers").textContent = fmtNum(s.papers_total);
  $("s-queries").textContent = fmtNum(s.total_queries);
  $("s-avg").textContent = fmtMs(s.avg_duration_ms);
  $("s-cached").textContent = fmtNum(s.cache_entries);
  $("s-hits").textContent = fmtNum(s.cache_hit_queries);
  $("s-errors").textContent = fmtNum(s.failed_queries);
  $("s-errors").style.color = s.failed_queries > 0 ? "var(--err)" : "";

  $("providers").innerHTML = (s.by_provider || []).map((p) => `<tr>
    <td>${esc(p.provider)}</td>
    <td>${fmtNum(p.queries)}</td>
    <td>${fmtMs(p.avg_ms)}</td>
    <td>${fmtNum(p.papers)}</td>
    <td>${fmtNum(p.api_results)}</td>
  </tr>`).join("") || '<tr><td colspan="5" class="meta">暂无数据</td></tr>';

  renderTrend(s.trend_24h || []);
}

function renderTrend(trend) {
  const el = $("trend");
  if (!trend.length) {
    el.innerHTML = '<span class="meta">暂无数据</span>';
    return;
  }
  const now = Date.now();
  const startHour = Math.floor((now - 23 * 3600e3) / 3600e3) * 3600e3;
  const byHour = Object.fromEntries(trend.map((t) => [t.hour * 1000, t]));
  const max = Math.max(...trend.map((t) => t.total), 1);

  let html = "";
  let i = 0;
  for (let h = startHour; h <= now; h += 3600e3) {
    const t = byHour[h] || { ok: 0, cache_hit: 0, error: 0, total: 0, papers: 0 };
    const hh = new Date(h).getHours().toString().padStart(2, "0");
    const pct = (v) => (v / max) * 100;
    html += `<div class="col" style="animation-delay:${i * 18}ms" data-tip="${hh}:00 · 成功${t.ok} 命中${t.cache_hit} 失败${t.error} · 文献${t.papers}">
      ${t.error ? `<i class="err" style="height:${pct(t.error)}%"></i>` : ""}
      ${t.cache_hit ? `<i class="hit" style="height:${pct(t.cache_hit)}%"></i>` : ""}
      ${t.ok ? `<i class="ok" style="height:${pct(t.ok)}%"></i>` : ""}

    </div>`;
    i++;
  }
  el.innerHTML = html;
}

async function loadRateLimits() {
  const d = await (await fetch("/api/rate_limits")).json();
  const items = d.limits || [];
  if (!items.length) return;
  $("rate-limits").innerHTML = items.map((r) => {
    const used = r.used_percent ?? null;
    const cls = used == null ? "" : used >= 80 ? "low" : used >= 50 ? "mid" : "";
    const remaining = r.remaining == null ? "–" : fmtNum(r.remaining);
    const reset = r.reset_in_minutes == null ? "" : ` · ${r.reset_in_minutes} 分钟后重置`;
    return `<div class="rate-item">
      <div class="host">${esc(r.host)}</div>
      <div class="nums"><span>剩余 <b>${remaining}</b></span><span class="meta">额度 ${fmtNum(r.limit)}${reset}</span></div>
      <div class="bar">${used != null ? `<i class="${cls}" style="width:${100 - used}%"></i>` : ""}</div>
    </div>`;
  }).join("");
}

async function loadLog() {
  const d = await (await fetch("/api/log")).json();
  $("log").innerHTML = (d.queries || []).map((q) => `<tr>
    <td>${new Date(q.created_at * 1000).toLocaleString()}</td>
    <td>${esc(q.provider)}</td>
    <td>${esc(q.endpoint)}</td>
    <td style="max-width:220px;overflow:hidden;text-overflow:ellipsis">${esc(JSON.stringify(q.params).slice(0, 60))}</td>
    <td class="st-${esc(q.status)}">${esc(q.status)}</td>
    <td>${fmtMs(q.duration_ms)}</td>
    <td>${q.result_count ?? "-"}</td>
  </tr>`).join("") || '<tr><td colspan="7" class="meta">暂无记录</td></tr>';
}

/* ---------- 架构配置（含实时健康） ---------- */

function fmtBytes(n) {
  if (!n) return "0 B";
  const u = ["B", "KB", "MB"];
  let i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return n.toFixed(n < 10 && i > 0 ? 1 : 0) + " " + u[i];
}

const kv = (label, value, cls = "") =>
  `<div class="kv"><dt>${esc(label)}</dt><dd class="${cls}">${esc(value)}</dd></div>`;

const STATUS_TEXT = {
  ok: "可用", degraded: "限流中", down: "不可用",
  auth: "需鉴权", unconfigured: "未配置",
};

async function loadArch() {
  const [cfg, health] = await Promise.all([
    (await fetch("/api/config")).json(),
    (await fetch("/api/health")).json(),
  ]);

  renderHealth(health);
  renderArchConfig(cfg, health);
}

function renderHealth(h) {
  if (!h || h.error) {
    $("arch-live").textContent = "探测失败";
    return;
  }
  const byKey = Object.fromEntries((h.providers || []).map((p) => [p.key, p]));
  // Web 检索链节点取两个源中较好的状态
  const rank = { ok: 0, degraded: 1, auth: 2, down: 3, unconfigured: 4 };
  const webCandidates = [byKey.searxng, byKey.tavily].filter(Boolean)
    .sort((a, b) => (rank[a.status] ?? 5) - (rank[b.status] ?? 5));
  if (webCandidates.length) {
    byKey.web = { ...webCandidates[0], key: "web",
                  label: "Web 检索链",
                  recent: webCandidates[0].recent };
  }
  const stamp = new Date(h.checked_at * 1000).toLocaleTimeString();
  $("arch-live").textContent = `探测于 ${stamp} · 每 10 秒刷新`;

  // 顶部状态摘要
  const activeLabel = h.active_path === "semantic_scholar" ? "Semantic Scholar"
    : h.active_path === "openalex" ? "OpenAlex" : "无可用源";
  const chips = [
    `<span class="chip ${h.fallback_active ? "warn" : "ok"}">当前生效路径：<b>${esc(activeLabel)}</b>${
      h.fallback_active ? "（主源已降级）" : ""}</span>`,
  ];
  for (const p of h.providers || []) {
    const cls = p.status === "ok" ? "ok" : p.status === "degraded" ? "warn"
      : p.status === "unconfigured" ? "" : "bad";
    const r = p.recent || {};
    const detail = p.status === "unconfigured" ? "未配置"
      : `${STATUS_TEXT[p.status] || p.status}${p.latency_ms != null ? " · " + p.latency_ms + "ms" : ""}${
          r.success_rate != null ? " · 近期成功率 " + r.success_rate + "%" : ""}`;
    chips.push(`<span class="chip ${cls}">${esc(p.label)}：${esc(detail)}</span>`);
  }
  $("arch-status").innerHTML = chips.join("");

  // 图中节点状态
  const nodes = { semantic_scholar: ["s2", "dg-prov-s2", "dg-api-s2"],
                  openalex: ["oa", "dg-prov-oa", "dg-api-oa"],
                  web: ["web", "dg-prov-web", "dg-api-web"] };

  for (const [key, [short, provGroup, apiGroup]] of Object.entries(nodes)) {
    const p = byKey[key];
    const dot = $("dot-" + short);
    const badge = $("badge-" + short);
    const api = $("api-" + short);
    if (!p) continue;

    dot.setAttribute("class", "dg-dot " + p.status);
    const node = document.querySelector(`#${provGroup} rect`);
    node.setAttribute("class",
      "dg-node dg-prov" + (p.status === "unconfigured" ? " dg-dim" : " state-" + p.status));
    document.querySelector(`#${apiGroup} rect`).setAttribute("class",
      "dg-node dg-api" + (p.status === "unconfigured" ? " dg-dim" : " state-" + p.status));

    const r = p.recent || {};
    if (p.status === "unconfigured") {
      badge.textContent = "未配置";
      api.textContent = "未配置";
    } else {
      badge.textContent = `${STATUS_TEXT[p.status] || p.status} · ${p.http_status ?? "—"} · ${
        p.latency_ms ?? "—"}ms`;
      api.textContent = p.http_status ? `HTTP ${p.http_status}` : "连接失败";
      if (r.calls) api.textContent += ` · ${r.calls} 次调用`;
    }
  }

  // 连线：活跃路径动画，其余 standby / dead
  const edgeState = (id, mode) => {
    const el = $(id);
    if (!el) return;
    el.setAttribute("class", "dg-edge" + (mode === "active" ? " active"
      : mode === "dead" ? " dead" : mode === "dim" ? " dg-edge-dim" : " standby"));
  };

  const s2 = byKey.semantic_scholar, oa = byKey.openalex, web = byKey.web;
  const live = (p) => p && ["ok", "degraded"].includes(p.status);

  edgeState("edge-client", "active");
  edgeState("edge-core-agg", "active");

  if (h.active_path === "semantic_scholar") {
    edgeState("edge-agg-s2", "active");
    edgeState("edge-s2-api", "active");
    edgeState("edge-agg-oa", "standby");
    edgeState("edge-oa-api", "standby");
  } else if (h.active_path === "openalex") {
    edgeState("edge-agg-s2", live(s2) ? "standby" : "dead");
    edgeState("edge-s2-api", live(s2) ? "standby" : "dead");
    edgeState("edge-agg-oa", "active");
    edgeState("edge-oa-api", "active");
  } else {
    edgeState("edge-agg-s2", "dead");
    edgeState("edge-s2-api", "dead");
    edgeState("edge-agg-oa", "dead");
    edgeState("edge-oa-api", "dead");
  }

  if (live(web)) {
    edgeState("edge-agg-web", "standby");
    edgeState("edge-web-api", "standby");
  } else {
    edgeState("edge-agg-web", "dim");
    edgeState("edge-web-api", "dim");
  }
}

async function renderArchConfig(d, health) {
  const live = Object.fromEntries(
    ((health && health.providers) || []).map((p) => [p.key, p]));
  $("arch-runtime").innerHTML = [
    kv("Python", d.runtime.python),
    kv("MCP SDK", d.runtime.mcp_sdk),
    kv("包版本", d.runtime.package),
    kv("stdio 传输", "可用", "ok"),
    kv("HTTP 端点", d.transport.endpoint),
    kv(`HTTP :${d.transport.http_port} 监听`, d.transport.http_listening ? "运行中" : "未启动",
       d.transport.http_listening ? "ok" : "off"),
    kv("Bearer 鉴权", d.transport.auth_enabled ? "已启用" : "未设置",
       d.transport.auth_enabled ? "ok" : "warn"),
    kv("允许的 Host", (d.transport.allowed_hosts || []).join(", ") || "未配置",
       d.transport.allowed_hosts && d.transport.allowed_hosts.length ? "" : "warn"),
  ].join("");

  $("arch-cache").innerHTML = [
    kv("缓存路径", d.cache.path),
    kv("TTL", (d.cache.ttl_seconds / 3600) + " 小时"),
    kv("缓存条目", fmtNum(d.cache.entries)),
    kv("数据库大小", fmtBytes(d.cache.size_bytes)),
    kv("日志模式", d.cache.journal_mode),
    kv("请求超时", d.network.http_timeout_s + " s"),
    kv("最大重试", d.network.max_retries + " 次"),
    kv("重试范围", d.network.retry_on),
  ].join("");

  $("arch-providers").innerHTML = d.providers.map((p) => {
    const l = live[p.key];
    const st = l ? (STATUS_TEXT[l.status] || l.status) : "—";
    const cls = !l ? "" : l.status === "ok" ? "st-ok"
      : l.status === "degraded" ? "st-hit"
      : l.status === "unconfigured" ? "" : "st-err";
    const lat = l && l.latency_ms != null ? ` · ${l.latency_ms}ms` : "";
    const rate = l && l.recent && l.recent.success_rate != null
      ? ` · 成功率 ${l.recent.success_rate}%` : "";
    return `<tr>
      <td>${esc(p.name)}</td>
      <td class="meta">${esc(p.role)}</td>
      <td class="mono" style="font-size:11.5px">${esc(p.endpoint)}</td>
      <td class="${cls}">${esc(st)}${esc(lat)}</td>
      <td class="meta">${esc(rate ? rate.slice(3) + " · " : "")}${esc(p.note)}</td>
    </tr>`;
  }).join("");

  $("arch-tools").innerHTML = d.tools.map((t) => `<tr>
    <td class="mono" style="font-size:12px">${esc(t.name)}</td>
    <td class="meta">${esc(t.source)}</td>
    <td class="meta">${esc(t.desc)}</td>
  </tr>`).join("");

  if ($("dg-cache-badge")) {
    $("dg-cache-badge").textContent =
      `${fmtNum(d.cache.entries)} 条 · ${fmtBytes(d.cache.size_bytes)}`;
  }
}

/* ---------- 计时器与自动刷新 ---------- */

function tick() {
  const s = Math.floor((Date.now() - START_AT) / 1000);
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
  $("uptime").textContent = `运行 ${h ? h + "h " : ""}${m ? m + "m " : ""}${sec}s`;
}

initNav();
tick();
setInterval(tick, 1000);
setInterval(() => {
  // 只刷新当前可见分区的数据
  (LOADERS[current] || (() => {}))();
}, 10000);
