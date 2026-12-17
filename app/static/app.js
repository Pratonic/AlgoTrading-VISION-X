/* Tripwire v5 web app (docs/CONTRACT_V5.md). No mock data: every number shown comes from the backend or is a
   plain calculation on live numbers it returned. If a feed fails the page says so and placing is turned off. */
(() => {
"use strict";

const $ = (id) => document.getElementById(id);
const qs = new URLSearchParams(location.search);
const EMBED = qs.get("embed") === "1";
const REDUCED = window.matchMedia("(prefers-reduced-motion: reduce)");
const WIDE = window.matchMedia("(min-width: 1024px)");
const SRC_PROD = "Delta live market";
const SRC_TEST = "Delta practice account";
const SRC_CALC = "Tripwire calculation";
const LEVERAGES = [1, 2, 3, 5, 10, 20, 25, 50, 100];
const STRIP_WANT = ["BTCUSD", "ETHUSD", "XAUTUSD", "NVDABUSD", "SPYBUSD"];
const GROUPS = [
  { id: "crypto", label: "Crypto", kinds: ["crypto_perp", "crypto_future"] },
  { id: "option", label: "Options", kinds: ["option"] },
  { id: "stock", label: "Stocks & ETFs", kinds: ["stock_perp", "etf_perp"] },
  { id: "gold", label: "Gold & commodities", kinds: ["commodity_perp"] },
];
const KIND_WORDS = {
  crypto_perp: "crypto · no expiry", crypto_future: "crypto · has an expiry date", option: "option",
  stock_perp: "tokenized stock · no expiry", etf_perp: "tokenized ETF · no expiry", commodity_perp: "gold / commodity · no expiry",
};
const OT_HELP = {
  market: "Fills now at the best price available.",
  limit: "Waits on the order book and fills only at your price or better.",
  stop_limit: "SL: when the price touches the trigger, a limit order at your price is placed.",
  stop_market: "SL-M: when the price touches the trigger, it fills at the market price.",
};
const OT_SHORT = { market: "Market", limit: "Limit", stop_limit: "SL", stop_market: "SL-M" };

const S = {
  status: null, clockOffset: 0, usdInr: null,
  markets: [], bySym: new Map(), group: "crypto", query: "", groupCounts: null,
  symbol: null,
  o: { side: "buy", ot: "market", size: 1, amount: null, amountDriven: false, leverage: 1,
       limit: null, trigger: null, slRaw: null, slUnit: "px", tpRaw: null, tpUnit: "px",
       tif: "gtc", postOnly: false, reduceOnly: false },
  ticks: {}, lastTickAt: 0, streamOk: false, es: null, streamSyms: "",
  tickerDetail: null,
  candles: [], res: "5m", candleErr: null,
  account: null, accountErr: null,
  v: null, vKey: "", vMode: null, vReplayAt: null, inflight: false, pendingKey: "", detailsOpen: false,
  whatIf: 0, detectedHow: null, placing: false, placed: null,
  limits: null, limitBounds: {}, limitHelp: {},
  protectOpen: null,
};

/* ---------------- formatting ---------------- */
const isNum = (x) => typeof x === "number" && isFinite(x);
const num = (s) => { if (s === "" || s == null) return null; const n = Number(s); return isFinite(n) ? n : null; };
function fmtPx(p) {
  if (!isNum(p)) return "—";
  const a = Math.abs(p);
  const d = a >= 1000 ? 1 : a >= 10 ? 2 : a >= 1 ? 3 : a >= 0.01 ? 4 : 6;
  return p.toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
}
function fmtInr(x) {
  if (!isNum(x)) return "—";
  const s = Math.abs(x) >= 100 ? Math.round(Math.abs(x)).toLocaleString("en-IN") : Math.abs(x).toLocaleString("en-IN", { maximumFractionDigits: 2 });
  return (x < 0 ? "−₹" : "₹") + s;
}
function fmtUsd(x) {
  if (!isNum(x)) return "—";
  return (x < 0 ? "−$" : "$") + Math.abs(x).toLocaleString("en-US", { maximumFractionDigits: Math.abs(x) >= 100 ? 0 : 2 });
}
function fmtPct(x, d = 2) { return isNum(x) ? `${x >= 0 ? "+" : "−"}${Math.abs(x).toFixed(d)}%` : "—"; }
function fmtProb(x) {          // engine gives probabilities 0..1 (risk.py); *_pct keys are already %
  if (!isNum(x)) return null;
  const p = x <= 1 ? x * 100 : x;
  return p < 0.1 ? "< 0.1%" : p >= 99.9 ? "> 99.9%" : `${p < 10 ? p.toFixed(1) : Math.round(p)}%`;
}
function fmtAge(s) {
  if (!isNum(s)) return "age unknown";
  if (s < 1) return "updated just now";
  if (s < 60) return `updated ${s.toFixed(s < 10 ? 1 : 0)} s ago`;
  return `updated ${Math.round(s / 60)} min ago`;
}
function hhmmss(t) {
  if (t == null) return "time unknown";
  const d = typeof t === "number" ? new Date(t * (t < 1e12 ? 1000 : 1)) : new Date(t);
  if (isNaN(d)) return String(t);
  return d.toLocaleTimeString("en-GB", { hour12: false });
}
function esc(s) { return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); }
function words(key) { return String(key).replace(/_/g, " ").replace(/\busd\b/gi, "($)").replace(/\binr\b/gi, "(₹)").replace(/\bpct\b/gi, "%").replace(/\bs\b$/, "(seconds)"); }
function pl(n, w) { return `${n} ${w}${Number(n) === 1 ? "" : "s"}`; }
function sig(v) { return !isNum(v) ? String(v ?? "") : Math.abs(v) >= 1000 ? Math.round(v).toLocaleString("en-US") : String(+v.toPrecision(4)); }
function nowServer() { return Date.now() / 1000 + S.clockOffset; }
function arrow(x) { return !isNum(x) ? "" : x >= 0 ? "▲" : "▼"; }
/* Replace engine jargon in sentences shown on the main screen. */
function plain(s) {
  return String(s ?? "")
    .replace(/\bliquidation price\b/gi, "auto-close price").replace(/\bliquidated\b/gi, "auto-closed")
    .replace(/\bliquidation\b/gi, "auto-close").replace(/\bmark price\b/gi, "fair price")
    .replace(/\btestnet\b/gi, "practice account").replace(/\bproduction\b/gi, "live market")
    .replace(/\bperpetual\b/gi, "no-expiry contract");
}

const ICONS = {
  GO: '<svg viewBox="0 0 40 40" aria-hidden="true"><circle cx="20" cy="20" r="17" fill="none" stroke="currentColor" stroke-width="3.5"/><path d="M12 20.5l5.5 5.5L28.5 14" fill="none" stroke="currentColor" stroke-width="3.8" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  REDUCE: '<svg viewBox="0 0 40 40" aria-hidden="true"><circle cx="20" cy="20" r="17" fill="none" stroke="currentColor" stroke-width="3.5"/><path d="M20 11v17M13 21.5l7 7 7-7" fill="none" stroke="currentColor" stroke-width="3.8" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  "ASK YOU": '<svg viewBox="0 0 40 40" aria-hidden="true"><circle cx="20" cy="20" r="17" fill="none" stroke="currentColor" stroke-width="3.5"/><path d="M15 15.5a5 5 0 1 1 7 4.6c-1.3.6-2 1.6-2 3v1.4" fill="none" stroke="currentColor" stroke-width="3.5" stroke-linecap="round"/><circle cx="20" cy="29.5" r="2.2" fill="currentColor"/></svg>',
  STOP: '<svg viewBox="0 0 40 40" aria-hidden="true"><path d="M13 3h14l10 10v14L27 37H13L3 27V13z" fill="none" stroke="currentColor" stroke-width="3.5" stroke-linejoin="round"/><rect x="13.5" y="13.5" width="13" height="13" rx="1.5" fill="currentColor"/></svg>',
  ERR: '<svg viewBox="0 0 40 40" aria-hidden="true"><circle cx="20" cy="20" r="17" fill="none" stroke="currentColor" stroke-width="3.5"/><path d="M20 11v12" stroke="currentColor" stroke-width="3.8" stroke-linecap="round"/><circle cx="20" cy="29" r="2.3" fill="currentColor"/></svg>',
};
const VCLASS = { GO: "go", REDUCE: "reduce", "ASK YOU": "ask", STOP: "stop" };
const ENGINE_WORD = { PASS: "GO", RESIZE: "REDUCE", CONFIRM: "ASK YOU", BLOCK: "STOP" };
const normVerdict = (v) => ENGINE_WORD[v] || v;
const STATUS_LABEL = { pass: ["✓", "Pass"], warn: ["!", "Watch"], fail: ["✕", "Fail"], info: ["i", "Info"] };
const SENTENCE_BY_WORD = {
  GO: "Within your limits.", REDUCE: "Too big for your limits — a smaller order fits.",
  "ASK YOU": "Allowed, but check this first.", STOP: "Don't send this order as it is.",
};

function badge(v) {
  v = normVerdict(v);
  const c = VCLASS[v];
  if (!c) return `<span class="badge">${esc(v || "no verdict")}</span>`;
  return `<span class="badge ${c}">${ICONS[v]}${esc(v)}</span>`;
}

/* ---------------- HTTP ---------------- */
const ADMIN = (() => {          // optional admin token from the link's #t= fragment (never sent in URLs)
  const m = location.hash.match(/[#&]t=([^&]+)/);
  if (m) { try { sessionStorage.setItem("tw.t", decodeURIComponent(m[1])); } catch {} history.replaceState(null, "", location.pathname + location.search); }
  try { return sessionStorage.getItem("tw.t") || ""; } catch { return ""; }
})();
async function api(path, opts = {}) {
  const headers = { "Content-Type": "application/json" };
  if (ADMIN) headers["x-admin-token"] = ADMIN;
  const r = await fetch(path, { headers, ...opts });
  let body = null;
  try { body = await r.json(); } catch { body = null; }
  if (!r.ok) {
    const d = body && (body.detail || body.error || body.message);
    let msg;
    if (typeof d === "string") msg = d;
    else if (Array.isArray(d)) msg = d.map((x) => (x && x.msg ? `${(x.loc || []).slice(-1)[0] || ""}: ${x.msg}` : String(x))).join("; ");
    else if (d) msg = Object.values(d).filter((x) => typeof x === "string").join(" ");
    const e = new Error(msg || `server answered ${r.status}`); e.status = r.status; e.body = body;
    const ra = Number(r.headers.get("Retry-After")); e.retryAfter = isFinite(ra) && ra > 0 ? ra : null; throw e;
  }
  return body;
}

/* ---------------- status + banners ---------------- */
function marketLive() {
  const st = S.status && S.status.market;
  const serverLive = st ? (st.live ?? st.ws_connected) : false;
  const streamFresh = S.streamOk && Date.now() - S.lastTickAt < 6000;
  return !!serverLive && streamFresh;
}
function selectedTick() { return S.symbol ? S.ticks[S.symbol] : null; }
function selectedLive() { return marketLive() && !!selectedTick(); }
function accountOk() { return !!(S.account && S.account.ok); }
function equityInr() {
  const a = S.account; if (!a || !a.ok) return null;
  return isNum(a.equity_inr) ? a.equity_inr : isNum(a.equity_usd) && isNum(S.usdInr) ? a.equity_usd * S.usdInr : null;
}

async function pollStatus() {
  try {
    const st = await api("/api/status");
    S.status = st;
    if (isNum(st.server_time)) S.clockOffset = st.server_time - Date.now() / 1000;
    if (isNum(st.usd_inr)) S.usdInr = st.usd_inr;
  } catch (e) { S.status = null; }
  renderStatus();
}
function renderStatus() {
  const live = marketLive();
  const aok = accountOk();
  const pending = S.account === null && S.accountErr === null;
  $("modePill").className = "pill " + (live && (aok || pending) ? "ok" : "bad");
  $("modePillText").textContent = !live ? "No live prices" : aok || pending ? "Practice mode · live prices" : "Practice account offline";

  let msg = "";
  if (!S.status) msg = "<b>No live prices.</b> Can't reach the Tripwire server. Placing is off until it answers.";
  else if (!live) {
    const age = S.lastTickAt ? ((Date.now() - S.lastTickAt) / 1000).toFixed(0) : null;
    msg = `<b>No live prices.</b> The price feed has been silent${age ? ` for ${age} s` : ""}. Placing is off until prices return.`;
  } else if (S.symbol && !selectedTick()) {
    msg = `<b>No live price</b> for ${esc(S.symbol)} right now. Placing on it is off until one arrives.`;
  } else if (!aok && !pending) {
    msg = EMBED ? "<b>Practice account offline</b> — checks still work"
      : `<b>Can't reach your practice account.</b> Placing is off. ${esc(S.accountErr || (S.account && S.account.error) || "")}`;
  }
  $("banner").classList.toggle("hidden", !msg);
  document.body.classList.toggle("has-banner", !!msg);
  $("bannerText").innerHTML = msg;
  $("strip").classList.toggle("dimmed", !live);
  $("chartWrap").classList.toggle("dimmed", !selectedLive() && S.candles.length > 0);
  renderTicketState();
}

/* ---------------- markets ---------------- */
function groupOf(kind) { const g = GROUPS.find((g) => g.kinds.includes(kind)); return g ? g.id : null; }
function plainLabel(t) {
  return String(t).split(",")[0].replace(/\s+(future|futures)\b.*$/i, "").replace(/\s+quoted in USD.*$/i, "").trim();
}
function marketLabel(m) {
  if (!m) return "";
  if (m.kind === "option" && isNum(m.strike)) {
    const d = m.expiry ? new Date(m.expiry) : null;
    const ds = d && !isNaN(d) ? d.toLocaleDateString("en-GB", { day: "numeric", month: "short" }) : "";
    return `${m.underlying || ""} ${m.strike.toLocaleString("en-US")} ${m.option_type === "call" ? "Call" : m.option_type === "put" ? "Put" : ""}${ds ? " · " + ds : ""}`.replace(/\s+/g, " ").trim();
  }
  if (m.label) return m.kind === "option" ? m.label : plainLabel(m.label);
  return plainLabel(m.description || KIND_WORDS[m.kind] || "");
}
function expiresToday(m) {
  if (!m || !m.expiry) return false;
  const d = new Date(m.expiry), n = new Date();
  return d.toDateString() === n.toDateString();
}
function tokenName(m) {
  if (!m || m.kind === "crypto_perp" || m.kind === "crypto_future" || m.kind === "option") return m ? (m.contract_unit || m.underlying || "") : "";
  const n = plainLabel(m.label || m.description || m.underlying || "").replace(/\(.*?\)/g, "").replace(/\b(bStocks|xStocks)\b/gi, "").replace(/\btokens?\b/gi, "").replace(/\s+/g, " ").trim();
  return `${n || m.underlying} tokens`;
}
async function loadMarkets() {
  try {
    const d = await api("/api/markets");
    const list = (d.markets || []).filter((m) => groupOf(m.kind));
    S.markets = list;
    S.bySym = new Map(list.map((m) => [m.symbol, m]));
    if (Array.isArray(d.groups)) {
      S.groupCounts = Object.fromEntries(GROUPS.map((g) => [g.id, 0]));
      for (const g of d.groups) { const id = groupOf(g.kind); if (id) S.groupCounts[id] += g.count || 0; }
    }
    $("symList").innerHTML = list.slice(0, 2000).map((m) => `<option value="${esc(m.symbol)}">${esc(marketLabel(m))}</option>`).join("");
    if (!S.symbol) {
      const want = qs.get("symbol");
      const first = (want && S.bySym.has(want.toUpperCase()) && want.toUpperCase()) || (S.bySym.has("BTCUSD") ? "BTCUSD" : list[0] && list[0].symbol);
      if (first) selectMarket(first, want ? "from the page you are on" : null);
    }
    if (EMBED && window.parent !== window && !S.readySent) { S.readySent = true; window.parent.postMessage({ type: "tripwire:ready" }, "*"); }
    renderKinds(); renderMarkets(); restartStream();
  } catch (e) {
    $("mlist").innerHTML = `<p class="empty">Can't load the market list (${esc(e.message)}). Retrying in 10 seconds.</p>`;
    setTimeout(loadMarkets, 10000);
  }
}
function renderKinds() {
  let counts = S.groupCounts;
  if (!counts) { counts = Object.fromEntries(GROUPS.map((g) => [g.id, 0])); for (const m of S.markets) counts[groupOf(m.kind)]++; }
  $("kinds").innerHTML = GROUPS.map((g) =>
    `<button type="button" data-g="${g.id}" aria-pressed="${S.group === g.id}">${esc(g.label)} · ${counts[g.id]}</button>`).join("");
}
function renderMarkets() {
  const q = S.query.trim().toLowerCase();
  let rows = S.markets.filter((m) => q ? (m.symbol.toLowerCase().includes(q) || marketLabel(m).toLowerCase().includes(q) || String(m.underlying || "").toLowerCase().includes(q)) : groupOf(m.kind) === S.group);
  const total = rows.length;
  if (!total) {
    const g = GROUPS.find((g) => g.id === S.group);
    $("mlist").innerHTML = `<p class="empty">${q ? `No market matches “${esc(S.query)}”. Delta Exchange India lists crypto, options, tokenized stocks and ETFs, and gold; not ordinary shares.` : `Delta Exchange India lists no ${esc(g.label.toLowerCase())} right now.`}</p>`;
    return;
  }
  rows.sort((a, b) => (a.kind === "option" && b.kind === "option") ? ((Date.parse(a.expiry) || 0) - (Date.parse(b.expiry) || 0)) || ((a.strike || 0) - (b.strike || 0)) : 0);
  rows = rows.slice(0, 300);
  const byGroup = new Map();
  for (const m of rows) { const k = groupOf(m.kind); if (!byGroup.has(k)) byGroup.set(k, []); byGroup.get(k).push(m); }
  let html = "";
  for (const g of GROUPS) {
    const ms = byGroup.get(g.id); if (!ms) continue;
    html += `<div class="mgroup">${esc(g.label)} · ${ms.length}${total > rows.length ? " shown" : ""}</div>`;
    for (const m of ms) {
      const t = S.ticks[m.symbol];
      const px = t ? t.mark_price : m.mark_price;
      const ch = t ? t.change_24h_pct : m.change_24h_pct;
      const isOpt = m.kind === "option";
      const title = isOpt ? marketLabel(m) : m.symbol;
      const sub = isOpt ? m.symbol : marketLabel(m);
      const today = isOpt && expiresToday(m);
      const aria = `${title}, ${isNum(px) ? fmtPx(px) : "no price yet"}${isNum(ch) ? `, ${ch >= 0 ? "up" : "down"} ${Math.abs(ch).toFixed(1)}% today` : ""}${today ? ", expires today" : ""}`;
      html += `<button type="button" class="mrow" data-sym="${esc(m.symbol)}" aria-current="${m.symbol === S.symbol}" aria-label="${esc(aria)}">
        <span class="sym">${esc(title)}</span><span class="px num">${isNum(px) ? fmtPx(px) : '<span class="src">no price yet</span>'}</span>
        <span class="lab">${esc(sub)}${today ? ' <span class="exp-today">⚠ expires today</span>' : ""}</span><span class="chg num ${isNum(ch) ? (ch >= 0 ? "up" : "down") : ""}">${isNum(ch) ? arrow(ch) + " " + fmtPct(ch) + " today" : ""}</span></button>`;
    }
  }
  if (total > rows.length) html += `<p class="empty">Showing 300 of ${total}. Type in the search box to narrow it down.</p>`;
  $("mlist").innerHTML = html;
}
let fetchSeq = 0;
async function fetchMore() {
  const seq = ++fetchSeq;
  const g = GROUPS.find((g) => g.id === S.group);
  const q = S.query.trim();
  const kinds = q ? [""] : g.kinds;
  try {
    for (const k of kinds) {
      const d = await api(`/api/markets?kind=${encodeURIComponent(k)}&q=${encodeURIComponent(q)}`);
      if (seq !== fetchSeq) return;
      for (const m of d.markets || []) if (groupOf(m.kind) && !S.bySym.has(m.symbol)) { S.markets.push(m); S.bySym.set(m.symbol, m); }
    }
    renderMarkets();
  } catch { /* the list already shown stays; nothing invented */ }
}
function selectMarket(sym, how) {
  if (!sym) return;
  sym = sym.toUpperCase();
  if (S.bySym.size && !S.bySym.has(sym)) { $("detHow").textContent = `(${sym} is not listed on Delta India)`; return; }
  const changed = sym !== S.symbol;
  S.symbol = sym;
  S.detectedHow = how || null;
  if (changed) {
    S.tickerDetail = null; S.candles = []; S.candleErr = null;
    clearVerdict();
    const o = S.o;
    o.size = 1; o.amount = null; o.amountDriven = false; o.limit = null; o.trigger = null; o.slRaw = null; o.tpRaw = null;
    o.leverage = 1;
    $("size").value = 1; $("amount").value = ""; $("limitPrice").value = ""; $("triggerPrice").value = ""; $("slIn").value = ""; $("tpIn").value = "";
    renderLev();
    loadCandles(); pollTickerDetail(); restartStream();
  }
  document.querySelectorAll(".mrow").forEach((b) => b.setAttribute("aria-current", String(b.dataset.sym === sym)));
  renderMarketHead(); renderTicket(); scheduleCheck();
}

/* ---------------- live stream (SSE) ---------------- */
function stripSymbols() {
  const out = STRIP_WANT.filter((s) => S.bySym.has(s));
  const stock = S.markets.find((m) => m.kind === "stock_perp");
  const etf = S.markets.find((m) => m.kind === "etf_perp");
  if (stock && !out.includes(stock.symbol)) out.push(stock.symbol);
  if (etf && !out.includes(etf.symbol)) out.push(etf.symbol);
  return out;
}
function restartStream() {
  if (!S.markets.length) return;
  const syms = [...new Set([...stripSymbols(), ...(S.symbol ? [S.symbol] : [])])];
  const key = syms.join(",");
  if (key === S.streamSyms && S.es && S.es.readyState !== 2) return;
  if (S.es) S.es.close();
  S.streamSyms = key;
  renderStripSkeleton();
  const es = new EventSource(`/api/stream?symbols=${encodeURIComponent(key)}`);
  S.es = es;
  es.onmessage = (ev) => {
    let d; try { d = JSON.parse(ev.data); } catch { return; }
    const wasLive = selectedLive();
    S.streamOk = true; S.lastTickAt = Date.now();
    for (const [sym, t] of Object.entries(d)) {
      const prev = S.ticks[sym];
      if (t && isNum(t.mark_price)) S.ticks[sym] = t; else delete S.ticks[sym];
      updateStrip(sym, prev, S.ticks[sym]);
    }
    renderMarketHead(); renderStatus(); drawChart();
    if (S.o.amountDriven) syncFromAmount(); else renderSizeHelp();
    renderFoot();
    if (!wasLive && selectedLive()) scheduleCheck();
  };
  es.onerror = () => { S.streamOk = false; renderStatus(); };
}
function renderStripSkeleton() {
  $("strip").innerHTML = stripSymbols().map((s) =>
    `<button type="button" class="tk" data-sym="${esc(s)}" aria-label="${esc(s)}, waiting for live price"><b>${esc(s)}</b><span class="num px"><span class="dead">waiting…</span></span><span class="num ch"></span></button>`).join("")
    + `<span class="strip-src src">Live, every second · ${SRC_PROD}</span>`;
}
function updateStrip(sym, prev, t) {
  const el = document.querySelector(`.strip .tk[data-sym="${CSS.escape(sym)}"]`);
  if (!el) return;
  if (!t) { el.querySelector(".px").innerHTML = '<span class="dead">no live price</span>'; el.querySelector(".ch").textContent = ""; el.setAttribute("aria-label", `${sym}, no live price`); return; }
  el.querySelector(".px").textContent = fmtPx(t.mark_price);
  el.setAttribute("aria-label", `${sym} ${fmtPx(t.mark_price)}${isNum(t.change_24h_pct) ? `, ${t.change_24h_pct >= 0 ? "up" : "down"} ${Math.abs(t.change_24h_pct).toFixed(1)}% today` : ""}. Open this market`);
  const ch = el.querySelector(".ch");
  ch.textContent = isNum(t.change_24h_pct) ? `${arrow(t.change_24h_pct)} ${fmtPct(t.change_24h_pct)}` : "";
  ch.className = "num ch " + (isNum(t.change_24h_pct) ? (t.change_24h_pct >= 0 ? "up" : "down") : "");
  if (prev && isNum(prev.mark_price) && prev.mark_price !== t.mark_price && !REDUCED.matches) {
    const cls = t.mark_price > prev.mark_price ? "up-flash" : "down-flash";
    el.classList.remove("up-flash", "down-flash"); void el.offsetWidth; el.classList.add(cls);
    setTimeout(() => el.classList.remove(cls), 300);
  }
}

/* ---------------- market header ---------------- */
async function pollTickerDetail() {
  if (!S.symbol) return;
  const sym = S.symbol;
  try { const d = await api(`/api/ticker/${encodeURIComponent(sym)}`); if (sym === S.symbol) S.tickerDetail = d; }
  catch { if (sym === S.symbol) S.tickerDetail = null; }
  renderMarketHead();
}
function tickAge(t) {
  if (!t) return null;
  if (isNum(t.received_at)) return Math.max(0, nowServer() - t.received_at);
  return isNum(t.age_s) ? t.age_s : null;
}
function renderMarketHead() {
  const m = S.bySym.get(S.symbol);
  const t = selectedTick();
  $("mTitle").textContent = S.symbol || "Pick a market";
  $("mSub").textContent = m ? `${marketLabel(m)} · ${KIND_WORDS[m.kind] || ""}` : "Choose any market on the left.";
  $("tSym").textContent = S.symbol || "no market picked";
  if (t) {
    $("mPx").textContent = fmtPx(t.mark_price);
    $("mAge").textContent = fmtAge(tickAge(t));
    $("mAsk").textContent = fmtPx(t.best_ask);
    $("mBid").textContent = fmtPx(t.best_bid);
  } else {
    $("mPx").textContent = "No live price";
    $("mAge").textContent = "nothing from the live market for this one";
    $("mAsk").textContent = "—"; $("mBid").textContent = "—";
  }
  const td = S.tickerDetail;
  const tm = td && td.testnet && td.testnet.mark_price;
  $("mTest").textContent = isNum(tm) ? fmtPx(tm) : "not on practice account";
  const gap = td && td.gap_pct;
  const lim = S.limits && S.limits.testnet_gap_pct;
  $("mGap").innerHTML = isNum(gap) ? (isNum(lim) && Math.abs(gap) > lim ? `<span class="gap-warn">⚠ ${Math.abs(gap).toFixed(2)}% off the live price</span>` : `${Math.abs(gap).toFixed(2)}% off the live price`) : "";
  $("detSym").textContent = S.symbol || "none yet";
  $("detHow").textContent = S.detectedHow ? `(detected ${S.detectedHow})` : "(picked by you)";
  $("detPx").textContent = t ? `Fair price ${fmtPx(t.mark_price)} · ${fmtAge(tickAge(t))}` : "No live price for this market";
}

/* ---------------- order ticket ---------------- */
const curMarket = () => S.bySym.get(S.symbol);
const isOption = () => { const m = curMarket(); return !!(m && m.kind === "option"); };
const isBuy = () => S.o.side === "buy";
/** Expected entry price: the same choice the engine makes (limit price, trigger, else the side of the book you hit). */
function entryPrice() {
  const o = S.o, t = selectedTick();
  if ((o.ot === "limit" || o.ot === "stop_limit") && isNum(o.limit) && o.limit > 0) return o.limit;
  if (o.ot === "stop_market" && isNum(o.trigger) && o.trigger > 0) return o.trigger;
  if (!t) return null;
  const book = isBuy() ? t.best_ask : t.best_bid;
  return isNum(book) && book > 0 ? book : t.mark_price;
}
function slPrice() {
  const o = S.o, E = entryPrice();
  if (!isNum(o.slRaw) || o.slRaw <= 0) return null;
  if (o.slUnit === "px") return o.slRaw;
  return isNum(E) ? E * (1 + (isBuy() ? -1 : 1) * o.slRaw / 100) : null;
}
function tpPrice() {
  const o = S.o, E = entryPrice();
  if (!isNum(o.tpRaw) || o.tpRaw <= 0) return null;
  if (o.tpUnit === "px") return o.tpRaw;
  return isNum(E) ? E * (1 + (isBuy() ? 1 : -1) * o.tpRaw / 100) : null;
}
function effLev() { return isOption() ? 1 : S.o.leverage; }
/** ₹ you put in for n contracts = n · contract value · entry ÷ leverage · USD/INR. */
function inrPerContract() {
  const m = curMarket(), E = entryPrice();
  if (!m || !isNum(m.contract_value) || !isNum(E) || !isNum(S.usdInr)) return null;
  return m.contract_value * E * S.usdInr / effLev();
}
function syncFromAmount() {
  const per = inrPerContract(), o = S.o;
  if (!isNum(o.amount) || !per) { renderSizeHelp(); return; }
  const n = Math.floor(o.amount / per + 1e-9);
  if (n >= 1 && n !== o.size) { o.size = n; $("size").value = n; onOrderChanged(); }
  renderSizeHelp();
}
function syncAmountFromSize() {
  const per = inrPerContract();
  S.o.amount = per ? Math.round(per * S.o.size * 100) / 100 : null;
  if (document.activeElement !== $("amount")) $("amount").value = isNum(S.o.amount) ? (S.o.amount >= 100 ? Math.round(S.o.amount) : S.o.amount) : "";
}
function renderSizeHelp() {
  const m = curMarket(), el = $("sizeHelp"), o = S.o;
  if (!m) { el.textContent = "Pick a market to see what one contract is worth."; return; }
  const per = inrPerContract();
  if (!o.amountDriven) syncAmountFromSize();
  const cv = m.contract_value, unit = tokenName(m);
  const qty = isNum(cv) ? `${+(o.size * cv).toPrecision(6)} ${unit}` : pl(o.size, "contract");
  if (!per) { el.textContent = `${pl(o.size, "contract")} = ${qty} · ₹ value needs a live price`; return; }
  const lev = effLev();
  if (o.amountDriven && isNum(o.amount) && o.amount < per) {
    el.innerHTML = `<span class="warn-t">${fmtInr(o.amount)} is less than one contract (${fmtInr(per)}${lev > 1 ? ` at ${lev}×` : ""}).</span>`;
    return;
  }
  const value = per * o.size * lev;
  el.textContent = isOption()
    ? `${pl(o.size, "contract")} = ${qty} · premium ≈ ${fmtInr(per * o.size)}`
    : `${pl(o.size, "contract")} = ${qty} · you put in ${fmtInr(per * o.size)}${lev > 1 ? ` · moves like ${fmtInr(value)}` : ""}`;
}
function renderLev() {
  const opt = isOption();
  $("levField").classList.toggle("hidden", opt);
  const L = S.o.leverage;
  $("lev").innerHTML = LEVERAGES.map((l) => `<button type="button" data-lev="${l}" aria-pressed="${l === L}" class="${l > 5 ? "hi" : ""}">${l}×</button>`).join("");
  $("levVal").textContent = `${L}×`;
  const ex = 1000 * L;
  $("levHelp").innerHTML = L === 1
    ? "1× = no borrowing. Your ₹1,000 moves like ₹1,000."
    : `${L}× = your ₹1,000 moves like ${fmtInr(ex)}; gains and losses are both ${L}× bigger.${L > 5 ? `<span class="warn-t"> Above 5×, a ${(100 / L).toFixed(L >= 20 ? 1 : 0)}% move against you can wipe out what you put in.</span>` : ""}`;
}
function renderTicket() {
  const o = S.o, t = selectedTick();
  document.querySelectorAll(".side button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.side === o.side)));
  document.querySelectorAll("#otabs button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.ot === o.ot)));
  const needPx = o.ot === "limit" || o.ot === "stop_limit", needTrig = o.ot === "stop_limit" || o.ot === "stop_market";
  $("priceField").classList.toggle("hidden", !needPx);
  $("triggerField").classList.toggle("hidden", !needTrig);
  $("priceRow").classList.toggle("hidden", !needPx && !needTrig);
  let help = OT_HELP[o.ot];
  if (o.ot === "limit" && t && isNum(o.limit)) {
    const crosses = isBuy() ? o.limit >= t.best_ask : o.limit <= t.best_bid;
    help += crosses ? " At this price it fills now (like a market order)." : ` It waits: ${isBuy() ? "below" : "above"} the best ${isBuy() ? "sell" : "buy"} price ${fmtPx(isBuy() ? t.best_ask : t.best_bid)}.`;
  }
  if (needTrig && t) help += ` Fair price now ${fmtPx(t.mark_price)}.`;
  $("otHelp").textContent = help;
  // Advanced
  document.querySelectorAll("[data-tif]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.tif === o.tif)));
  const poOk = o.ot === "limit" && o.tif === "gtc";
  $("postOnly").disabled = !poOk; if (!poOk) { $("postOnly").checked = false; o.postOnly = false; }
  $("advSum").textContent = [o.tif.toUpperCase(), o.postOnly ? "post-only" : "", o.reduceOnly ? "reduce-only" : ""].filter(Boolean).join(" · ");
  renderBracket(); renderSizeHelp(); renderFoot(); renderTicketState();
}
function renderBracket() {
  const o = S.o, E = entryPrice(), m = curMarket(), sl = slPrice(), tp = tpPrice();
  document.querySelectorAll("[data-unit]").forEach((b) => { const [k, u] = b.dataset.unit.split(":"); b.setAttribute("aria-pressed", String((k === "sl" ? o.slUnit : o.tpUnit) === u)); });
  $("slIn").placeholder = o.slUnit === "pct" ? "% against you, e.g. 2" : `price, e.g. ${isNum(E) ? fmtPx(E * (isBuy() ? 0.98 : 1.02)).replace(/,/g, "") : ""}`;
  $("tpIn").placeholder = o.tpUnit === "pct" ? "% in your favour, e.g. 4" : `price, e.g. ${isNum(E) ? fmtPx(E * (isBuy() ? 1.04 : 0.96)).replace(/,/g, "") : ""}`;
  const cv = m && m.contract_value, eq = equityInr();
  const perMove = (p) => isNum(p) && isNum(E) && isNum(cv) && isNum(S.usdInr) ? Math.abs(p - E) * cv * o.size * S.usdInr : null;
  if (isNum(sl)) {
    const wrong = isNum(E) && (isBuy() ? sl >= E : sl <= E);
    const loss = perMove(sl);
    $("slHelp").innerHTML = wrong ? `<span class="bad-t">A stop for a ${isBuy() ? "buy" : "sell"} must be ${isBuy() ? "below" : "above"} your entry ${fmtPx(E)}.</span>`
      : `At ${fmtPx(sl)} you lose about <b>${fmtInr(loss)}</b>${isNum(eq) && isNum(loss) ? ` (${(loss / eq * 100).toFixed(2)}% of your balance)` : ""} before fees.`;
  } else $("slHelp").textContent = "Closes the trade if the price goes against you. Caps your loss.";
  if (isNum(tp)) {
    const wrong = isNum(E) && (isBuy() ? tp <= E : tp >= E);
    $("tpHelp").innerHTML = wrong ? `<span class="bad-t">A target for a ${isBuy() ? "buy" : "sell"} must be ${isBuy() ? "above" : "below"} your entry ${fmtPx(E)}.</span>`
      : `At ${fmtPx(tp)} you gain about <b>${fmtInr(perMove(tp))}</b> before fees.`;
  } else $("tpHelp").textContent = "Closes the trade at a profit when the price reaches it.";
  const sug = S.v && S.vMode === "live" && isNum(S.v.suggested_stop) ? S.v.suggested_stop : null;
  const chip = $("useSuggested");
  chip.classList.toggle("hidden", !sug || (isNum(sl) && Math.abs(sl - sug) < 1e-9));
  if (sug) chip.textContent = `Use suggested stop ${fmtPx(sug)}${isNum(S.v.sigma_daily_pct) ? ` (one typical day: ${S.v.sigma_daily_pct.toFixed(1)}%)` : ""}`;
  $("bracketSum").textContent = [isNum(sl) ? `SL ${fmtPx(sl)}` : "", isNum(tp) ? `TGT ${fmtPx(tp)}` : ""].filter(Boolean).join(" · ");
}
function feesFromVerdict(v) {
  if (!v) return null;
  if (isNum(v.fees_inr)) return v.fees_inr;
  if (v.order && isNum(v.order.fees_inr)) return v.order.fees_inr;
  for (const c of v.cards || []) for (const [k, x] of Object.entries(c.maths || {})) if (/^fees?\b.*\(\$\)$|^fees?_usd$/i.test(k) && isNum(x)) return isNum(S.usdInr) ? x * S.usdInr : null;
  return null;
}
function renderFoot() {
  const o = S.o, E = entryPrice(), m = curMarket(), sl = slPrice(), tp = tpPrice();
  const per = inrPerContract();
  $("fMargin").textContent = per ? fmtInr(per * o.size) : "—";
  const fresh = S.v && S.vMode === "live" && S.vKey === orderKey();
  const v = fresh ? S.v : null;
  const fees = feesFromVerdict(v);
  $("fFees").textContent = isNum(fees) ? fmtInr(fees) : "after check";
  const liq = v && v.liquidation;
  $("fLiq").textContent = liq && isNum(liq.price) ? `${fmtPx(liq.price)}${isNum(liq.distance_pct) ? ` (${Math.abs(liq.distance_pct).toFixed(1)}%)` : ""}` : v ? "none" : "after check";
  const cv = m && m.contract_value, eq = equityInr();
  if (isNum(sl) && isNum(E) && isNum(cv) && isNum(S.usdInr)) {
    const loss = Math.abs(E - sl) * cv * o.size * S.usdInr + (isNum(fees) ? fees : 0);
    $("fLoss").textContent = `${fmtInr(loss)}${isNum(eq) ? ` · ${(loss / eq * 100).toFixed(2)}%` : ""}`;
  } else $("fLoss").textContent = "no stop set";
  const rr = v && v.reward && isNum(v.reward.rr) ? v.reward.rr : isNum(sl) && isNum(tp) && isNum(E) && Math.abs(E - sl) > 0 ? Math.abs(tp - E) / Math.abs(E - sl) : null;
  $("fRR").textContent = isNum(rr) ? `${rr.toFixed(2)} : 1` : "set SL + target";
}
/** What is wrong with the ticket before asking the server (null = ready). */
function ticketProblem() {
  const o = S.o;
  if (!S.symbol) return "Pick a market first.";
  if (!Number.isInteger(o.size) || o.size < 1) return "Qty must be at least 1 contract.";
  if ((o.ot === "limit" || o.ot === "stop_limit") && !(isNum(o.limit) && o.limit > 0)) return "Enter your limit price.";
  if ((o.ot === "stop_limit" || o.ot === "stop_market") && !(isNum(o.trigger) && o.trigger > 0)) return "Enter the trigger price.";
  if (o.slRaw != null && !(o.slRaw > 0)) return "The stop-loss must be a positive number.";
  if (o.tpRaw != null && !(o.tpRaw > 0)) return "The target must be a positive number.";
  return null;
}
function tick(p) {           // round to a sensible number of decimals; the server snaps to the exchange tick
  if (!isNum(p)) return null;
  const a = Math.abs(p), d = a >= 1000 ? 1 : a >= 10 ? 2 : a >= 1 ? 4 : 6;
  return Number(p.toFixed(d));
}
function orderBody(dropPct = 0) {
  const o = S.o;
  const body = { symbol: S.symbol, side: o.side, size: o.size, leverage: effLev(), order_type: o.ot,
    time_in_force: o.tif, post_only: !!o.postOnly, reduce_only: !!o.reduceOnly, what_if_drop_pct: dropPct };
  if (o.ot === "limit" || o.ot === "stop_limit") body.limit_price = o.limit;
  if (o.ot === "stop_limit" || o.ot === "stop_market") body.trigger_price = o.trigger;
  const sl = slPrice(), tp = tpPrice();
  if (isNum(sl)) body.stop_loss = tick(sl);
  if (isNum(tp)) body.take_profit = tick(tp);
  return body;
}
function orderKey() { return S.symbol ? JSON.stringify(orderBody(0)) : ""; }
function orderName(src) {
  const b = src || orderBody(0);
  const side = b.side === "sell" ? "SELL" : "BUY";
  const at = b.order_type === "market" ? "market" : b.order_type === "stop_market" ? `market if ${fmtPx(b.trigger_price)}` : fmtPx(b.limit_price);
  const parts = [`${side} ${b.size} ${b.symbol} @ ${at}`];
  if (b.order_type === "stop_limit") parts.push(`trigger ${fmtPx(b.trigger_price)}`);
  if (isNum(b.leverage) && b.leverage > 1) parts.push(`${b.leverage}×`);
  if (isNum(b.stop_loss)) parts.push(`SL ${fmtPx(b.stop_loss)}`);
  if (isNum(b.take_profit)) parts.push(`TGT ${fmtPx(b.take_profit)}`);
  return parts.join(" · ");
}
function renderTicketState() {
  const btn = $("checkBtn"), note = $("liveNote");
  const prob = ticketProblem();
  if (!S.symbol) { btn.disabled = true; btn.textContent = "Pick a market first"; return; }
  if (!selectedLive()) {
    btn.disabled = true; btn.textContent = "Waiting for a live price";
    note.className = "src bad-t"; note.textContent = "No live price for this market, so checking and placing are off. Tripwire never checks against old prices.";
    return;
  }
  btn.disabled = !!prob || S.inflight;
  btn.textContent = S.inflight ? "Checking…" : S.v && S.vMode === "live" && S.vKey === orderKey() ? "Check again" : "Check now";
  const m = curMarket();
  if (prob) { note.className = "src warn-t"; note.textContent = prob; }
  else if (m && m.on_testnet === false) { note.className = "src"; note.textContent = `${S.symbol} is not on the practice account, so you can check it here but not place it.`; }
  else if (S.account && !S.account.ok) { note.className = "src bad-t"; note.textContent = "Can't reach your practice account, so placing is off. Tripwire will not guess your balance."; }
  else { note.className = "src"; note.textContent = "Tripwire re-checks as you type. Nothing is sent until you press a place button."; }
}
function onOrderChanged() {
  renderBracket(); renderFoot(); renderTicketState();
  if (S.v && S.vMode === "live") markUpdating();
  scheduleCheck();
}

/* ---------------- live check (debounced) ---------------- */
let checkTimer = null;
function scheduleCheck(delay = 500) {
  clearTimeout(checkTimer);
  if (S.whatIf > 0 || S.vMode === "replay") return;
  checkTimer = setTimeout(() => runCheck(0, false), delay);
}
async function runCheck(dropPct = 0, force = false) {
  if (!S.symbol) return;
  if (!dropPct && (!selectedLive() || ticketProblem())) { renderTicketState(); return; }
  const body = { ...orderBody(dropPct), auto: !force };   // typing-time checks stay out of the history list
  const key = JSON.stringify(orderBody(0));
  if (!dropPct && !force && ((S.vKey === key && S.vMode === "live") || S.pendingKey === key)) { unmarkUpdating(); return; }
  if (!dropPct) { S.inflight = true; S.pendingKey = key; renderTicketState(); }
  try {
    const v = await api("/api/check", { method: "POST", body: JSON.stringify(body) });
    if (!dropPct) {
      if (key !== orderKey() || S.whatIf > 0) return;        // the ticket moved on; a newer check follows
      S.v = v; S.vKey = key; S.vMode = "live"; S.placed = null;
      showPanel();
    } else if (S.whatIf > 0) {
      S.v = v; S.vKey = key; S.vMode = "sim"; showPanel();
      $("whatifText").textContent = `Simulation: ${plain(v.sentence || "see the verdict.")}`;
    }
    if (!EMBED) loadHistory();
  } catch (e) {
    if (e.status === 429) showRateLimit(e.retryAfter || Number((String(e.message).match(/(\d+)\s*s/) || [])[1]) || 10);
    else showError(dropPct ? "The simulation could not run" : "Couldn't check this order", e.message);
  } finally {
    if (!dropPct) { S.inflight = false; if (S.pendingKey === key) S.pendingKey = ""; }
    renderTicketState(); renderBracket(); renderFoot();
  }
}

/* ---------------- verdict panel ---------------- */
function placeVerdict() {
  const p = $("verdict");
  const slot = !EMBED && WIDE.matches ? $("verdictSlotWide") : $("verdictSlotNarrow");
  if (p.parentElement !== slot) slot.appendChild(p);
}
function clearVerdict() {
  S.v = null; S.vKey = ""; S.vMode = null; S.placed = null;
  const p = $("verdict"); p.classList.add("hidden"); p.innerHTML = "";
}
function markUpdating() {
  const p = $("verdict");
  if (p.classList.contains("hidden")) return;
  p.classList.add("updating");
  p.querySelectorAll("button[data-place]").forEach((b) => { b.disabled = true; });
  const u = p.querySelector(".vupd"); if (u) u.textContent = "Updating for your changes…";
}
function unmarkUpdating() {
  const p = $("verdict");
  if (S.vKey === orderKey()) { p.classList.remove("updating"); const u = p.querySelector(".vupd"); if (u) u.textContent = ""; }
}
function showError(title, msg) {
  const p = $("verdict");
  p.className = "verdict v-err";
  p.innerHTML = `<div class="vhead">${ICONS.ERR}<span class="vword small">${esc(title)}</span>
    <button class="close" type="button" data-act="close">Close</button></div>
    <p class="vsentence" role="alert">${esc(plain(msg || "No reason given."))}</p>
    <p class="muted">Nothing was placed.</p>`;
  S.vMode = "err"; S.v = null; S.vKey = "";
}
let rlTimer = null;
function showRateLimit(sec) {
  const p = $("verdict");
  p.className = "verdict v-err"; S.vMode = "err";
  p.innerHTML = `<div class="vhead">${ICONS.ERR}<span class="vword small">Too many checks</span></div>
    <p class="vsentence" role="alert">Please wait <b id="rlSec">${sec}</b> s; Tripwire will check again by itself.</p>`;
  clearInterval(rlTimer);
  let left = sec;
  rlTimer = setInterval(() => { left--; const el = $("rlSec"); if (!el || left <= 0) { clearInterval(rlTimer); S.vKey = ""; scheduleCheck(0); return; } el.textContent = left; }, 1000);
}
/** The card that decided the verdict: a failing/warning card whose effect matches the verdict, else the worst card. */
function topCard(v, word) {
  const cards = Array.isArray(v.cards) ? v.cards : [];
  const rank = { fail: 0, warn: 1, info: 2, pass: 3 };
  const sorted = [...cards].sort((a, b) => (rank[a.status] ?? 4) - (rank[b.status] ?? 4));
  const match = sorted.find((c) => normVerdict(c.effect) === word && (c.status === "fail" || c.status === "warn"));
  if (match) return match;
  if (word === "GO") return cards.find((c) => c.key === "size" || c.key === "risk") || sorted.find((c) => c.status === "pass") || null;
  return sorted[0] || null;
}
function saferChanges(v) {
  const s = v.safer; if (!s) return [];
  const out = [];
  if (isNum(s.size) && s.size !== v.size) out.push(pl(s.size, "contract"));
  if (isNum(s.leverage) && isNum(v.leverage) && s.leverage !== v.leverage) out.push(`${s.leverage}×`);
  if (isNum(s.stop_loss)) out.push(`stop at ${fmtPx(s.stop_loss)}`);
  return out;
}
function hasSafer(v) { return !!(v && v.safer && (isNum(v.safer.size) || isNum(v.safer.leverage) || isNum(v.safer.stop_loss))); }
function saferBody(v) {
  const b = { ...(v.order || orderBody(0)) };
  b.symbol = b.symbol || v.symbol; b.side = b.side || v.side;
  const s = v.safer || {};
  if (isNum(s.size)) b.size = s.size;
  if (isNum(s.leverage)) b.leverage = s.leverage;
  if (isNum(s.stop_loss)) b.stop_loss = s.stop_loss;
  return b;
}
function showPanel() {
  const v = S.v, mode = S.vMode;
  if (!v) return;
  const p = $("verdict");
  const word = normVerdict(v.verdict);
  const cls = VCLASS[word] || "err";
  p.className = `verdict v-${cls}`;
  const stamps = [];
  if (mode === "sim" || (v.what_if && v.what_if.drop_pct)) stamps.push(`<span class="stamp-sim">SIMULATION — never sent · ${esc((v.what_if && v.what_if.label) || `price ${S.whatIf}% lower`)}</span>`);
  if (mode === "replay") stamps.push(`<span class="stamp-replay">REPLAY</span><span class="src">Checked at ${esc(hhmmss(S.vReplayAt ?? v.at))} — prices as they were then</span>`);

  const risk = v.risk || {}, liq = v.liquidation, eq = equityInr();
  const worst = isNum(risk.money_at_risk_inr) ? `<div class="kpi"><span>Worst case</span><b class="num">${fmtInr(risk.money_at_risk_inr)}</b>
      <small>${isNum(risk.share_pct) ? `${risk.share_pct.toFixed(2)}% of your balance${isNum(risk.limit_pct) ? ` · your limit ${sig(risk.limit_pct)}%` : ""}` : "balance unknown"}</small></div>` : "";
  const auto = `<div class="kpi"><span>Auto-close at</span><b class="num">${liq && isNum(liq.price) ? fmtPx(liq.price) : "none"}</b>
      <small>${liq && isNum(liq.distance_pct) ? `${Math.abs(liq.distance_pct).toFixed(1)}% away · Delta closes your trade and keeps your deposit` : liq ? "" : "this order can't be auto-closed"}</small></div>`;
  const rw = v.reward;
  const rewardLine = rw && isNum(rw.rr) ? `<p class="reward">Reward : risk <b class="num">${rw.rr.toFixed(1)}</b>${isNum(rw.breakeven_win_pct) ? ` · you need to win more than <b>${Math.round(rw.breakeven_win_pct)}%</b> of the time to break even` : ""}</p>` : "";

  const top = topCard(v, word);
  const reasonHtml = top ? `<div class="reason ${esc(top.status || "")}">
      <div class="rt">${esc(plain(top.title))}${top.value ? ` <span class="rv num">${esc(plain(top.value))}</span>` : ""}</div>
      ${top.why ? `<p><b>Why:</b> ${esc(plain(top.why))}</p>` : ""}
      ${top.why_not ? `<p><b>${word === "GO" ? "What would change it:" : "What would make it GO:"}</b> ${esc(plain(top.why_not))}</p>` : ""}
    </div>` : "";

  p.innerHTML = `
    ${stamps.length ? `<div class="stamps">${stamps.join("")}</div>` : ""}
    <div class="vhead">${ICONS[word] || ICONS.ERR}<span class="vword">${esc(word)}</span><span class="vupd" aria-live="polite"></span>
      ${mode !== "live" ? `<button class="close" type="button" data-act="close" aria-label="Close">Close</button>` : ""}</div>
    <div aria-live="polite"><p class="vsentence">${esc(plain(v.sentence || SENTENCE_BY_WORD[word] || ""))}</p></div>
    <div class="kpis">${worst}${auto}</div>
    ${rewardLine}
    ${reasonHtml}
    <div class="actions" id="vActions">${actionsHtml(v, word, mode)}</div>
    <div id="vResult">${S.placed || ""}</div>
    <button class="btn-link details-t" type="button" data-act="details" aria-expanded="${S.detailsOpen}">${S.detailsOpen ? "Hide details" : "Details — every check, the maths, before / after"}</button>
    ${S.detailsOpen ? detailsHtml(v) : ""}`;
  placeVerdict();
  p.classList.remove("hidden");
  if (mode === "live") unmarkUpdating();
  renderBracket(); renderFoot(); drawChart();
}
function actionsHtml(v, word, mode) {
  if (mode === "sim") return `<div class="notice">Simulation only. Nothing can be placed from it. Set the slider back to 0 to trade.</div>`;
  if (mode === "replay") return `<div class="notice">A replay of an old check. Close it to check your order at today's prices.</div>`;
  const acctBad = S.account && !S.account.ok;
  const why = v.blocked_reason ? `<div class="notice bad">${esc(plain(v.blocked_reason))}</div>` : acctBad ? `<div class="notice bad">Can't reach your practice account. Placing is off.</div>` : "";
  const mineOk = v.can_place && !acctBad;
  const saferOk = hasSafer(v) && !acctBad;
  const mineName = orderName(v.order || orderBody(0));
  const sName = hasSafer(v) ? orderName(saferBody(v)) : "";
  const note = `<div class="src">Sent to your Delta practice account only (practice money).</div>`;
  const mineBtn = (primary, label) => `<button class="${primary ? "btn-primary" : "btn-secondary"} place" type="button" data-place="mine" ${mineOk ? "" : "disabled"}><span>${label}</span><small>${esc(mineName)}</small></button>`;
  const saferBtn = (primary) => `<button class="${primary ? "btn-primary" : "btn-secondary"} place" type="button" data-place="safer" ${saferOk ? "" : "disabled"}><span>Place the safer order</span><small>${esc(sName)}</small></button>`;
  const load = hasSafer(v) ? `<button class="btn-link" type="button" data-act="loadsafer">Put the safer order in my ticket (${esc(saferChanges(v).join(", "))})</button>` : "";
  if (word === "GO") return `${mineBtn(true, "Place mine")}${why}${note}`;
  if (word === "REDUCE") return `${hasSafer(v) ? saferBtn(true) : ""}${mineBtn(!hasSafer(v), "Place mine anyway")}${load}${why}${note}`;
  if (word === "ASK YOU") return `${mineBtn(true, "Yes, place mine")}${hasSafer(v) ? saferBtn(false) : ""}${load}${why}${note}`;
  return `${hasSafer(v) ? saferBtn(true) : ""}<button class="btn-secondary" type="button" data-act="change">Change my order</button>${load}${why}${hasSafer(v) ? note : ""}`;
}
function detailsHtml(v) {
  const facts = [];
  const add = (k, val, f) => { if (val != null && val !== "") facts.push([k, val, f]); };
  const risk = v.risk || {};
  add("Worst case basis", risk.basis ? plain(risk.basis) : null, risk.how);
  add("Typical move in one day", isNum(v.sigma_daily_pct) ? `${v.sigma_daily_pct.toFixed(2)}%` : null, "σ_daily = EWMA(λ 0.99) of hourly log returns × √24");
  add("Chance of touching auto-close within a day", fmtProb(v.p_liquidation ?? v.p_liquidation_pct), "P = 2·(1 − Φ(ln(E/L) ÷ (k·σ_T)))");
  add("Chance your limit fills within a day", fmtProb(v.p_fill ?? v.p_fill_pct), "P = 2·(1 − Φ(|ln(mark/limit)| ÷ σ_T))");
  add("Suggested stop", isNum(v.suggested_stop) ? fmtPx(v.suggested_stop) : null, "entry ∓ one typical day's move");
  const rw = v.reward;
  if (rw) {
    add("Reward : risk", isNum(rw.rr) ? rw.rr.toFixed(2) : null, rw.formula);
    add("Break-even win rate", isNum(rw.breakeven_win_pct) ? `${rw.breakeven_win_pct.toFixed(1)}%` : null, "1 ÷ (1 + RR)");
    add("Chance target is hit before stop (no edge)", fmtProb(rw.p_target_first_no_edge), "d_stop ÷ (d_stop + d_target)");
    add("Expected value per contract (no edge)", isNum(rw.ev_per_contract_no_edge) ? fmtUsd(rw.ev_per_contract_no_edge) : null, "P·gain − (1 − P)·loss − fees");
  }
  if (v.liquidation && isNum(v.liquidation.price)) add("Auto-close price", `${fmtPx(v.liquidation.price)}${isNum(v.liquidation.distance_pct) ? ` (${Math.abs(v.liquidation.distance_pct).toFixed(2)}% away)` : ""}`, "isolated: E·(1 ∓ 1/Lev ± MM); cross: account level");
  const factsHtml = facts.length ? `<table class="mt facts"><tbody>${facts.map(([k, val, f]) => `<tr><th scope="row">${esc(k)}</th><td>${esc(val)}${f ? `<div class="fx">${esc(f)}</div>` : ""}</td></tr>`).join("")}</tbody></table>` : "";
  const cards = (v.cards || []).map((c) => {
    const [ic, w] = STATUS_LABEL[c.status] || ["i", c.status || "Info"];
    const mk = c.maths && Object.keys(c.maths).length;
    return `<div class="ccard ${esc(c.status)}">
      <div class="ch1"><span class="st"><span aria-hidden="true">${ic}</span> ${esc(w)}</span><span class="ct">${esc(c.title)}</span>${c.effect ? `<span class="ce">→ ${esc(normVerdict(c.effect))}</span>` : ""}</div>
      <div class="cv num">${esc(c.value || "")}${c.limit ? ` <span class="cl">· your limit ${esc(c.limit)}</span>` : ""}</div>
      ${c.why ? `<div class="cw"><b>Why:</b> ${esc(c.why)}</div>` : ""}
      ${c.why_not ? `<div class="cw"><b>Why not / what flips it:</b> ${esc(c.why_not)}</div>` : ""}
      ${c.formula ? `<div class="fx">${esc(c.formula)}</div>` : ""}
      <div class="cs">Source: ${esc(c.source || SRC_CALC)}</div>
      ${mk ? `<details class="maths"><summary>Numbers used</summary>${mathsTable(c.maths)}</details>` : ""}
    </div>`;
  }).join("");
  const models = Array.isArray(v.models) ? v.models.filter((x) => x && (x.name || x.headline)) : [];
  const modelsHtml = models.length ? `<h4>Models</h4><ul class="models">${models.map((x) => `<li><b>${esc(x.name)}</b> — ${esc(x.headline || "")}${x.value ? ` (${esc(x.value)})` : ""}</li>`).join("")}</ul>` : "";
  const t = v.timings_ms;
  return `<div class="details">
    ${factsHtml ? `<h4>The maths</h4>${factsHtml}` : ""}
    ${comparisonTable(v)}
    <h4>Every check</h4><div class="cards">${cards || '<p class="muted">The server returned no checks.</p>'}</div>
    ${modelsHtml}
    <div class="vfoot">Prices: ${SRC_PROD}${v.market_snapshot ? ` (fair price ${fmtPx(v.market_snapshot.mark)}, ${fmtAge(v.market_snapshot.age_s)} when checked)` : ""}. Balance and trades: ${SRC_TEST}.
      ${v.account_snapshot && v.account_snapshot.margin_mode ? ` Margin mode: ${esc(v.account_snapshot.margin_mode)}.` : ""}${t && isNum(t.total) ? ` Checked in ${Math.round(t.total)} ms.` : ""}${v.id ? ` Check ID ${esc(v.id)}.` : ""}</div>
  </div>`;
}
function mathsTable(maths) {
  const rows = [];
  const walk = (obj, prefix) => {
    for (const [k, x] of Object.entries(obj || {})) {
      const name = prefix ? `${prefix} › ${words(k)}` : words(k);
      if (x && typeof x === "object" && !Array.isArray(x)) walk(x, name);
      else if (Array.isArray(x)) rows.push([name, x.map((y) => (y && typeof y === "object") ? Object.entries(y).map(([a, b]) => `${words(a)}: ${fmtVal(b)}`).join(", ") : fmtVal(y)).join("; ")]);
      else rows.push([name, fmtVal(x, k)]);
    }
  };
  walk(maths, "");
  return `<table class="mt"><tbody>${rows.map(([a, b]) => `<tr><th scope="row">${esc(a)}</th><td>${esc(b)}</td></tr>`).join("")}</tbody></table>`;
}
function fmtVal(x, key = "") {
  if (x === null || x === undefined) return "—";
  if (typeof x === "boolean") return x ? "yes" : "no";
  if (isNum(x)) { if (x > 1e9 && x < 2e10 && /(^|_)(at|time|now|ts)$|received|_time/.test(String(key))) return hhmmss(x); return sig(x); }
  return String(x);
}
function comparisonTable(v) {
  const c = v.comparison;
  if (c && Array.isArray(c.columns) && Array.isArray(c.rows) && c.rows.length) {
    return `<h4>Before / after</h4><table class="ba"><thead><tr><th scope="col"></th>${c.columns.map((h) => `<th scope="col">${esc(h)}</th>`).join("")}</tr></thead><tbody>
      ${c.rows.map((r) => `<tr><td>${esc(plain(r.label))}</td>${(r.values || []).map((x) => `<td>${esc(x)}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
  }
  const rows = v.before_after;
  if (!Array.isArray(rows) || !rows.length) return "";
  return `<h4>Before / after</h4><table class="ba"><thead><tr><th scope="col"></th><th scope="col">Your order</th><th scope="col">Safer order</th></tr></thead><tbody>
    ${rows.map((r) => `<tr><td>${esc(plain(r.label))}</td><td>${esc(r.before)}</td><td>${esc(r.after)}</td></tr>`).join("")}</tbody></table>`;
}
function loadSaferIntoTicket() {
  const v = S.v; if (!hasSafer(v)) return;
  const s = v.safer, o = S.o;
  if (isNum(s.size)) { o.size = s.size; o.amountDriven = false; $("size").value = s.size; }
  if (isNum(s.leverage)) { o.leverage = s.leverage; renderLev(); }
  if (isNum(s.stop_loss)) { o.slUnit = "px"; o.slRaw = s.stop_loss; $("slIn").value = s.stop_loss; $("bracketBox").open = true; }
  renderTicket(); onOrderChanged();
}

async function place(choice) {
  const v = S.v;
  if (!v || !v.id || S.placing || S.vMode !== "live" || S.vKey !== orderKey()) return;
  S.placing = true;
  const res = $("vResult");
  $("vActions").querySelectorAll("button[data-place]").forEach((b) => (b.disabled = true));
  res.innerHTML = `<div class="notice">Re-checking live prices and sending to your practice account…</div>`;
  try {
    const r = await api("/api/place", { method: "POST", body: JSON.stringify({ check_id: v.id, choice }) });
    if (r.ok && r.order_id != null) {
      S.placed = `<div class="placed" role="status"><div>Placed on your practice account. Order ID</div>
        <div class="oid">${esc(r.order_id)}</div>
        <div>${esc(r.side === "sell" ? "Sell" : "Buy")} ${esc(pl(r.size, "contract"))} of ${esc(r.testnet_symbol || v.symbol)} · status: ${esc(r.status || "sent")}</div>
        <button class="btn-link" type="button" data-copy="${esc(r.order_id)}">Copy order ID</button></div>`;
      res.innerHTML = S.placed;
    } else {
      res.innerHTML = `<div class="placed bad" role="alert"><b>Not placed.</b> ${esc(plain(r.error || "Delta did not accept the order."))}</div>`;
      $("vActions").querySelectorAll("button[data-place]").forEach((b) => (b.disabled = false));
    }
  } catch (e) {
    res.innerHTML = `<div class="placed bad" role="alert"><b>Not placed.</b> ${esc(plain(e.message))}</div>`;
    $("vActions").querySelectorAll("button[data-place]").forEach((b) => (b.disabled = false));
  } finally {
    S.placing = false; loadAccount(); if (!EMBED) loadHistory();
  }
}

/* ---------------- chart (canvas, no libraries) ---------------- */
const RES_HOURS = { "1m": 3, "5m": 24, "1h": 168 };
async function loadCandles() {
  if (!S.symbol || EMBED) return;
  const sym = S.symbol, res = S.res;
  try {
    const d = await api(`/api/candles/${encodeURIComponent(sym)}?resolution=${res}&hours=${RES_HOURS[res]}`);
    if (sym !== S.symbol || res !== S.res) return;
    S.candles = (d.candles || []).filter((c) => isNum(c.open) && isNum(c.close)).sort((a, b) => a.time - b.time);
    S.candleErr = S.candles.length ? null : "No candles for this market in this window.";
  } catch (e) {
    if (sym !== S.symbol) return;
    S.candles = []; S.candleErr = `No live data: candles could not be loaded (${e.message}).`;
  }
  drawChart();
}
function drawChart() {
  if (EMBED) return;
  const cv = $("chart"), wrap = $("chartWrap"), msg = $("chartMsg");
  const W = wrap.clientWidth, H = wrap.clientHeight;
  if (!W || !H) return;
  const dpr = window.devicePixelRatio || 1;
  if (cv.width !== Math.round(W * dpr) || cv.height !== Math.round(H * dpr)) { cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr); }
  const g = cv.getContext("2d");
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, W, H);
  const cs = S.candles;
  if (!cs.length) { msg.classList.remove("hidden"); msg.textContent = S.candleErr || (S.symbol ? "Loading live candles…" : "Pick a market to see its chart."); return; }
  if (!selectedLive()) { msg.classList.remove("hidden"); msg.textContent = "No live price — placing is off. The candles behind this message are not current."; }
  else msg.classList.add("hidden");

  const t = selectedTick();
  const mark = t ? t.mark_price : null;
  const v = S.v && S.v.symbol === S.symbol ? S.v : null;
  const liqPx = v && v.liquidation && isNum(v.liquidation.price) ? v.liquidation.price : null;
  const pos = S.account && S.account.ok && (S.account.positions || []).find((p) => p.symbol === S.symbol);
  const entry = pos && isNum(pos.entry_price) ? pos.entry_price : null;
  const o = S.o;
  const lim = (o.ot === "limit" || o.ot === "stop_limit") && isNum(o.limit) ? o.limit : null;
  const trig = (o.ot === "stop_limit" || o.ot === "stop_market") && isNum(o.trigger) ? o.trigger : null;
  const sl = slPrice(), tp = tpPrice();

  const padL = 34, padR = 84, padT = 44, padB = 28;
  let lo = Math.min(...cs.map((c) => c.low ?? Math.min(c.open, c.close)));
  let hi = Math.max(...cs.map((c) => c.high ?? Math.max(c.open, c.close)));
  const simPx0 = isNum(mark) && S.whatIf > 0 ? mark * (1 - S.whatIf / 100) : null;
  for (const x of [mark, entry, liqPx, simPx0, lim, trig, sl, tp]) if (isNum(x) && x > lo * 0.75 && x < hi * 1.25) { lo = Math.min(lo, x); hi = Math.max(hi, x); }
  const span = hi - lo || hi * 0.01 || 1; lo -= span * 0.06; hi += span * 0.06;
  const y = (p) => padT + (hi - p) / (hi - lo) * (H - padT - padB);
  const n = cs.length, cw = (W - padL - padR) / n;
  const x = (i) => padL + i * cw + cw / 2;

  g.font = "13px Inter, system-ui, sans-serif"; g.textBaseline = "middle";
  g.strokeStyle = "#EEF2F7"; g.fillStyle = "#64748B"; g.lineWidth = 1;
  for (let k = 0; k <= 4; k++) {
    const p = lo + (hi - lo) * k / 4, yy = Math.round(y(p)) + .5;
    g.beginPath(); g.moveTo(padL, yy); g.lineTo(W - padR, yy); g.stroke();
    g.fillText(fmtPx(p), W - padR + 6, yy);
  }
  g.textAlign = "center";
  const every = Math.max(1, Math.floor(n / 5));
  for (let i = 0; i < n; i += every) {
    const d = new Date(cs[i].time * 1000);
    const lab = S.res === "1h" ? d.toLocaleDateString("en-GB", { day: "numeric", month: "short" }) : d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
    g.fillText(lab, x(i), H - padB / 2);
  }
  g.textAlign = "left";
  const bw = Math.max(1, Math.min(12, cw * 0.7));
  for (let i = 0; i < n; i++) {
    const c = cs[i], up = c.close >= c.open, col = up ? "#15803D" : "#B91C1C";
    g.strokeStyle = col; g.fillStyle = col;
    const xi = Math.round(x(i)) + .5;
    g.beginPath(); g.moveTo(xi, y(c.high ?? Math.max(c.open, c.close))); g.lineTo(xi, y(c.low ?? Math.min(c.open, c.close))); g.stroke();
    const top = y(Math.max(c.open, c.close)), bot = y(Math.min(c.open, c.close));
    g.fillRect(xi - bw / 2, top, bw, Math.max(1, bot - top));
  }
  const hline = (p, col, label, dash) => {
    if (!isNum(p) || p < lo || p > hi) return;
    const yy = Math.round(y(p)) + .5;
    g.save(); g.strokeStyle = col; g.lineWidth = 1.5; g.setLineDash(dash || []);
    g.beginPath(); g.moveTo(padL, yy); g.lineTo(W - padR, yy); g.stroke(); g.restore();
    g.fillStyle = col; g.fillRect(W - padR + 2, yy - 10, padR - 4, 20);
    g.fillStyle = "#fff"; g.fillText(fmtPx(p), W - padR + 6, yy);
    if (label) { g.fillStyle = col; g.fillText(label, padL + 6, yy - 10); }
  };
  if (isNum(mark)) hline(mark, "#1D4ED8", "Fair price now", [2, 3]);
  if (isNum(mark) && S.whatIf > 0) hline(mark * (1 - S.whatIf / 100), "#6D28D9", `Simulation: price ${S.whatIf}% lower (never sent)`, [8, 5]);
  if (entry) hline(entry, "#475569", "Your entry", [6, 4]);
  if (lim) hline(lim, "#0F172A", "Your limit price", [4, 3]);
  if (trig) hline(trig, "#A16207", "Your trigger", [4, 3]);
  if (isNum(sl)) hline(sl, "#C2410C", "Your stop-loss", [6, 3]);
  if (isNum(tp)) hline(tp, "#15803D", "Your target", [6, 3]);
  if (liqPx) {
    if (liqPx >= lo && liqPx <= hi) hline(liqPx, "#B91C1C", "Auto-close if you place this", [6, 4]);
    else { g.fillStyle = "#B91C1C"; g.fillText(`Auto-close ${fmtPx(liqPx)} is ${liqPx < lo ? "below" : "above"} this chart`, padL + 6, liqPx < lo ? H - padB - 12 : padT - 8); }
  }
}

/* ---------------- below the fold ---------------- */
async function loadAccount() {
  try {
    const a = await api("/api/account");
    S.account = a; S.accountErr = a.ok ? null : (a.error || "unknown error");
  } catch (e) {
    S.account = { ok: false, error: e.message, positions: [] }; S.accountErr = e.message;
  }
  renderAccount(); renderStatus(); drawChart();
}
function healthColour(p) { return p >= 60 ? "var(--go)" : p >= 30 ? "var(--reduce)" : "var(--stop)"; }
function renderAccount() {
  if (S.protectOpen && document.querySelector(".protect") && document.querySelector(".protect").contains(document.activeElement)) return;
  const a = S.account;
  const pf = document.querySelector(".protect");
  const keep = pf && pf.dataset.psym === S.protectOpen ? { sl: $("pSL").value, tp: $("pTP").value, out: (document.querySelector(".presult") || {}).innerHTML } : null;
  if (!a || !a.ok) {
    $("balance").textContent = "—";
    $("positions").innerHTML = `<p class="empty notice bad">Can't reach your practice account. Placing is off.${a && a.error ? ` Reason: ${esc(a.error)}` : ""}</p>`;
    return;
  }
  $("balance").textContent = `${fmtInr(equityInr())}${isNum(a.available_usd) && isNum(S.usdInr) ? ` · free ${fmtInr(a.available_usd * S.usdInr)}` : ""}`;
  const ps = a.positions || [];
  if (!ps.length) { $("positions").innerHTML = `<p class="empty">No open trades on your practice account yet. Place a checked order above and it shows here.</p>`; return; }
  $("positions").innerHTML = ps.map((p) => {
    const hp = isNum(p.health_pct) ? Math.max(0, Math.min(100, p.health_pct)) : null;
    const pnlInr = isNum(p.upnl_inr) ? p.upnl_inr : isNum(p.upnl_usd) && isNum(S.usdInr) ? p.upnl_usd * S.usdInr : null;
    const col = hp != null ? healthColour(hp) : "var(--ink-3)";
    const open = S.protectOpen === p.symbol;
    return `<div class="pos">
      <div><b>${esc(p.symbol)}</b><div class="src">${esc(KIND_WORDS[p.kind] || "")}</div></div>
      <div class="num">${p.size >= 0 ? "Bought" : "Sold"} ${pl(Math.abs(p.size), "contract")}<div class="src">${p.size >= 0 ? "gains if price goes up" : "gains if price goes down"} · entry ${fmtPx(p.entry_price)}</div></div>
      <div class="num ${isNum(pnlInr) ? (pnlInr >= 0 ? "up" : "down") : ""}">${pnlInr != null ? (pnlInr > 0 ? "+" : "") + fmtInr(pnlInr) : "—"}<div class="src">profit / loss so far</div></div>
      <div class="hm"><span class="hword" style="color:${col}">${esc(p.health_label || "")}</span>
        <div class="hbar" role="meter" aria-label="Distance from auto-close" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${hp ?? 0}"><div class="b" style="width:${hp ?? 0}%;background:${col}"></div></div></div>
      <div class="num">${isNum(p.liquidation_price) ? "Auto-close " + fmtPx(p.liquidation_price) : "Shared margin"}<div class="src">${isNum(p.liq_distance_pct) ? Math.abs(p.liq_distance_pct).toFixed(1) + "% away" : ""}</div></div>
      <div><button class="btn-ghost" type="button" data-protect="${esc(p.symbol)}" aria-expanded="${open}">Protect</button></div>
      ${open ? protectForm(p) : ""}
    </div>`;
  }).join("");
  if (keep && $("pSL")) { $("pSL").value = keep.sl; $("pTP").value = keep.tp; const o = document.querySelector(".presult"); if (o && keep.out) o.innerHTML = keep.out; }
}
function protectForm(p) {
  const long = p.size >= 0, mk = isNum(p.mark_price) ? p.mark_price : p.entry_price;
  return `<form class="protect" data-psym="${esc(p.symbol)}">
    <p class="src">Adds a stop-loss and/or target to this open trade on Delta (${long ? "stop below, target above" : "stop above, target below"} the price now ${fmtPx(mk)}).</p>
    <div class="grid2">
      <div class="field"><label for="pSL">Stop-loss price</label><input class="inp num" id="pSL" type="number" step="any" inputmode="decimal"${isNum(p.suggested_stop) ? ` value="${p.suggested_stop}"` : ""}></div>
      <div class="field"><label for="pTP">Target price</label><input class="inp num" id="pTP" type="number" step="any" inputmode="decimal"></div>
    </div>
    <div class="row2"><button class="btn-primary" type="submit">Protect ${esc(p.symbol)}</button><button class="btn-secondary" type="button" data-protect-cancel>Cancel</button></div>
    <div class="presult" role="status"></div>
  </form>`;
}
async function submitProtect(form) {
  const sym = form.dataset.psym, sl = num($("pSL").value), tp = num($("pTP").value), out = form.querySelector(".presult");
  if (sl == null && tp == null) { out.innerHTML = `<div class="notice bad">Enter a stop-loss, a target, or both.</div>`; return; }
  const body = { symbol: sym }; if (sl != null) body.stop_loss = sl; if (tp != null) body.take_profit = tp;
  const btn = form.querySelector("button[type=submit]"); btn.disabled = true;
  out.innerHTML = `<div class="notice">Sending to your practice account…</div>`;
  try {
    const r = await api("/api/protect", { method: "POST", body: JSON.stringify(body) });
    if (r && r.ok === false) out.innerHTML = `<div class="placed bad"><b>Not set.</b> ${esc(plain(r.error || "Delta did not accept it."))}</div>`;
    else out.innerHTML = `<div class="placed"><b>Done.</b> ${esc(plain((r && (r.message || r.status)) || "Delta accepted the stop-loss / target."))}${r && r.order_id != null ? ` Order ID ${esc(r.order_id)}.` : ""}</div>`;
  } catch (e) {
    out.innerHTML = `<div class="placed bad"><b>Not set.</b> ${esc(plain(e.status === 404 ? "This Tripwire server does not support protecting open trades yet." : e.message))}</div>`;
  } finally { btn.disabled = false; }
}
async function loadImpact() {
  try {
    const d = await api("/api/impact");
    const has = isNum(d.saved_inr) || isNum(d.cost_inr) || isNum(d.net_inr);
    if (!has) { $("impact").innerHTML = `<p class="empty">Nothing measured yet. Tripwire compares each verdict with what the price did afterwards.</p>`; return; }
    const items = Array.isArray(d.items) ? d.items.length : 0;
    $("impact").innerHTML = `<div class="impact">
      <div class="box"><div class="k">Saved (losses you avoided)</div><div class="v num ${d.saved_inr > 0 ? "up" : ""}">${fmtInr(d.saved_inr)}</div></div>
      <div class="box"><div class="k">Cost (gains you missed)</div><div class="v num ${d.cost_inr > 0 ? "down" : ""}">${fmtInr(d.cost_inr)}</div></div>
      <div class="box"><div class="k">Net for you</div><div class="v num ${d.net_inr > 0 ? "up" : d.net_inr < 0 ? "down" : ""}">${isNum(d.net_inr) ? (d.net_inr > 0 ? "+" : "") + fmtInr(d.net_inr) : "—"}</div></div></div>
      <p class="muted" style="margin:10px 0 0">${esc(plain(d.method || ""))}${items ? ` Based on ${items} measured verdict${items === 1 ? "" : "s"}.` : ""}</p>`;
  } catch (e) {
    $("impact").innerHTML = `<p class="empty">Can't load this right now (${esc(e.message)}).</p>`;
  }
}
async function loadHistory() {
  try {
    const d = await api("/api/history");
    const rows = Array.isArray(d) ? d : (d.items || d.history || []);
    if (!rows.length) { $("history").innerHTML = `<p class="empty">No checks yet. Every order you check appears here, and you can replay why it got its verdict.</p>`; return; }
    $("history").innerHTML = `<table class="hist"><thead><tr><th>Time</th><th>Order</th><th>Verdict and why</th><th>Placed?</th><th></th></tr></thead><tbody>
      ${rows.slice(0, 50).map((r) => `<tr class="click" data-hid="${esc(r.id)}">
        <td class="num">${esc(hhmmss(r.at))}</td>
        <td>${esc(r.symbol)} ${r.side === "sell" ? "Sell" : "Buy"} ${esc(r.size)}${r.order_type && r.order_type !== "market" ? ` · ${esc(OT_SHORT[r.order_type] || r.order_type)}` : ""}${r.what_if_drop_pct || r.simulated ? " (simulation)" : ""}</td>
        <td>${badge(r.verdict)} <span class="hwhy">${esc(plain(r.why || r.reason_short || r.sentence || normVerdict(r.verdict)))}</span></td>
        <td class="num">${r.order_id ? `Order ${esc(r.order_id)}` : '<span class="muted">no</span>'}</td>
        <td><button class="btn-ghost" type="button" data-replay="${esc(r.id)}" aria-label="Replay why ${esc(r.symbol)} got ${esc(normVerdict(r.verdict))}">Replay</button></td></tr>`).join("")}</tbody></table>`;
  } catch (e) {
    $("history").innerHTML = `<p class="empty">Can't load history right now (${esc(e.message)}).</p>`;
  }
}
async function replay(id) {
  try {
    const v = await api(`/api/history/${encodeURIComponent(id)}`);
    const rec = v.verdict && typeof v.verdict === "object" ? { ...v, ...v.verdict } : v;
    resetWhatIf();
    if (rec.symbol && rec.symbol !== S.symbol) { if (!S.bySym.has(rec.symbol)) { S.query = rec.symbol; await fetchMore(); S.query = ""; } selectMarket(rec.symbol); }
    clearTimeout(checkTimer);
    S.v = rec; S.vMode = "replay"; S.vReplayAt = rec.at; S.vKey = "";
    window.scrollTo({ top: 0, behavior: REDUCED.matches ? "auto" : "smooth" });
    showPanel();
  } catch (e) { showError("Couldn't replay this check", e.message); }
}

/* ---------------- how it works (3 steps) ---------------- */
const GUIDE = [
  ["Pick what to trade and how much in ₹.", "Choose a market, Buy (you think the price goes up) or Sell (you think it goes down), and type the rupees you want to put in. Leverage starts at 1× — no borrowing.", EMBED ? "#ticket" : ".markets"],
  ["Tripwire works out the most you could lose.", "As you type, it measures your worst case in ₹ and the price where Delta would auto-close your trade, using live prices and your own limits.", "#liveFoot"],
  ["It says GO, or suggests a safer order, before anything is sent.", "GO = fine. REDUCE = a smaller order fits your limits. ASK YOU = allowed, but read the reason. STOP = don't send it. Practice money only.", "#checkBtn"],
];
let gStep = 0;
function showGuide(i) {
  gStep = i;
  $("guide").classList.remove("hidden");
  $("guideStep").textContent = `Step ${i + 1} of 3`;
  $("guideH").textContent = GUIDE[i][0];
  $("guideP").textContent = GUIDE[i][1];
  $("guideNext").textContent = i === GUIDE.length - 1 ? "Start" : "Next";
  document.querySelectorAll(".spot").forEach((e) => e.classList.remove("spot"));
  const target = GUIDE[i][2] && document.querySelector(GUIDE[i][2]);
  if (target && !EMBED) target.classList.add("spot");
  $("guide").classList.toggle("at-right", i === 0 && !EMBED);
  $("guide").classList.toggle("at-left", i >= 1 && !EMBED);
  document.querySelectorAll(".guide .dots i").forEach((d, k) => d.classList.toggle("on", k <= i));
  $("guideNext").focus();
}
function endGuide() { document.querySelectorAll(".spot").forEach((e) => e.classList.remove("spot")); $("guide").classList.add("hidden"); try { localStorage.setItem("tripwire.guide.v5", "done"); } catch {} }

/* ---------------- your limits ---------------- */
const LIMIT_TEXT = {
  risk_pct: ["Most I'll lose on one order", "% of balance", "The biggest loss you accept on a single order, as a share of your balance."],
  liq_prob_max_pct: ["Highest chance of auto-close in a day", "%", "If you set no stop: the highest chance you accept that Delta auto-closes your trade within 24 hours."],
  max_total_leverage: ["All my trades together, at most", "× balance", "Everything you hold added up, divided by your balance."],
  max_age_s: ["Oldest price I'll trade on", "seconds", "Tripwire stops if the live price is older than this."],
  testnet_gap_pct: ["Practice vs live price gap", "%", "Warn when the practice account price is this far from the live market."],
  price_far_pct: ["Price far from market (typo guard)", "%", "A limit or trigger price this far from the market is probably a typo."],
  stop_slip_pct: ["Slippage when a stop fires", "%", "How much worse than your stop price you expect to be filled."],
  liq_buffer_pct: ["Stop must fire before auto-close by", "%", "Your stop has to be at least this far before the auto-close price."],
  option_expiry_ask_h: ["Ask before options this close to expiry", "hours", "Tripwire asks first when an option expires sooner than this."],
  spread_max_pct: ["Widest option buy/sell gap", "%", "Warn when an option's buy and sell prices are this far apart."],
};
const LIMIT_FIRST = ["risk_pct", "liq_prob_max_pct"];
async function loadLimits() {
  try {
    const d = await api("/api/limits");
    S.limits = d.limits || d; S.limitBounds = d.bounds || {}; S.limitHelp = d.help || {};
    renderLimits();
  } catch (e) { $("limitsSummary").textContent = "Your limits: can't load them right now"; }
}
function limitRow(k) {
  const L = S.limits || {}, b = S.limitBounds[k], t = LIMIT_TEXT[k] || [words(k), "", ""];
  const help = typeof S.limitHelp[k] === "string" ? S.limitHelp[k] : (S.limitHelp[k] && S.limitHelp[k].meaning) || t[2];
  return `<div class="lrow"><label for="lim_${esc(k)}">${esc(t[0])}${t[1] ? ` <span class="unit-t">(${esc(t[1])})</span>` : ""}</label>
    <input id="lim_${esc(k)}" data-lk="${esc(k)}" type="number" step="any" value="${isNum(L[k]) ? L[k] : ""}"${Array.isArray(b) ? ` min="${b[0]}" max="${b[1]}" title="Between ${b[0]} and ${b[1]}"` : ""}>
    ${help ? `<p class="lhelp">${esc(help)}${Array.isArray(b) ? ` <span class="src">(${b[0]}–${b[1]})</span>` : ""}</p>` : ""}</div>`;
}
function renderLimits() {
  const L = S.limits || {};
  const keys = Object.keys(L).filter((k) => isNum(L[k]));
  const first = LIMIT_FIRST.filter((k) => keys.includes(k));
  const rest = keys.filter((k) => !first.includes(k));
  const parts = [`risk ${sig(L.risk_pct)}% per order`];
  if (isNum(L.liq_prob_max_pct)) parts.push(`auto-close chance ≤ ${sig(L.liq_prob_max_pct)}%`);
  $("limitsSummary").innerHTML = `Your limits: ${esc(parts.join(" · "))} · <span class="edit">edit</span>`;
  if (document.activeElement && $("limitsForm").contains(document.activeElement) && document.activeElement.tagName === "INPUT") return;
  $("limitsMain").innerHTML = (first.length ? first : rest.slice(0, 1)).map(limitRow).join("");
  const more = first.length ? rest : rest.slice(1);
  $("limitsMore").innerHTML = more.map(limitRow).join("");
  $("limitsMoreBox").classList.toggle("hidden", !more.length);
  renderMarketHead();
}
async function saveLimits(e) {
  e.preventDefault();
  const body = {}, msg = $("limitsMsg");
  for (const el of $("limitsForm").querySelectorAll("input[data-lk]")) {
    const k = el.dataset.lk, x = Number(el.value), b = S.limitBounds[k];
    if (el.value === "" || !isFinite(x)) { msg.className = "lmsg bad"; msg.textContent = "Please fill in every limit with a number."; el.focus(); return; }
    if (Array.isArray(b) && (x < b[0] || x > b[1])) { msg.className = "lmsg bad"; msg.textContent = `That value must be between ${b[0]} and ${b[1]}.`; el.focus(); return; }
    body[k] = x;
  }
  msg.className = "lmsg"; msg.textContent = "Saving…";
  try {
    const d = await api("/api/limits", { method: "POST", body: JSON.stringify(body) });
    S.limits = d.limits || d; if (d.help) S.limitHelp = d.help;
    document.activeElement && document.activeElement.blur();
    renderLimits();
    msg.textContent = "Saved. Tripwire uses these limits from now on.";
    if (S.vMode === "live") { S.vKey = ""; scheduleCheck(0); }
  } catch (err) { msg.className = "lmsg bad"; msg.textContent = `Not saved: ${err.message}`; }
}

/* ---------------- what-if ---------------- */
const WHATIF_TEXT = "Slide to see what Tripwire would say if the price fell. Same checks; nothing is placed.";
function whatIfLabel(n) { $("whatifVal").innerHTML = n > 0 ? `If the price drops <b class="num">${n}%</b>` : "Off"; }
function resetWhatIf() { S.whatIf = 0; $("whatif").value = 0; whatIfLabel(0); $("whatifText").textContent = WHATIF_TEXT; drawChart(); }

/* ---------------- events ---------------- */
function wire() {
  let st = null;
  $("search").addEventListener("input", (e) => { S.query = e.target.value; renderMarkets(); clearTimeout(st); st = setTimeout(fetchMore, 300); });
  $("kinds").addEventListener("click", (e) => { const b = e.target.closest("button[data-g]"); if (!b) return; S.group = b.dataset.g; S.query = ""; $("search").value = ""; renderKinds(); renderMarkets(); fetchMore(); });
  $("mlist").addEventListener("click", (e) => { const b = e.target.closest(".mrow"); if (b) selectMarket(b.dataset.sym); });
  $("strip").addEventListener("click", (e) => { const b = e.target.closest(".tk"); if (b) selectMarket(b.dataset.sym); });

  document.querySelectorAll(".side button").forEach((b) => b.addEventListener("click", () => {
    if (S.o.side === b.dataset.side) return;
    S.o.side = b.dataset.side;
    if (S.o.ot === "limit") prefillLimit(true);
    renderTicket(); onOrderChanged();
  }));
  $("otabs").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-ot]"); if (!b || S.o.ot === b.dataset.ot) return;
    S.o.ot = b.dataset.ot;
    if (S.o.ot === "limit" || S.o.ot === "stop_limit") prefillLimit(false);
    renderTicket(); onOrderChanged();
  });
  $("otabs").addEventListener("keydown", (e) => {
    if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
    const bs = [...document.querySelectorAll("#otabs button")], i = bs.findIndex((x) => x.dataset.ot === S.o.ot);
    const nb = bs[(i + (e.key === "ArrowRight" ? 1 : bs.length - 1)) % bs.length]; nb.click(); nb.focus();
  });
  $("amount").addEventListener("input", (e) => { S.o.amount = num(e.target.value); S.o.amountDriven = S.o.amount != null; syncFromAmount(); renderFoot(); });
  $("amount").addEventListener("blur", () => { S.o.amountDriven = false; renderSizeHelp(); });
  const setSize = (x) => { x = Math.max(1, Math.floor(Number(x) || 1)); S.o.amountDriven = false; if (x !== S.o.size) { S.o.size = x; onOrderChanged(); } if (document.activeElement !== $("size") || Number($("size").value) !== x) $("size").value = x; renderSizeHelp(); };
  $("size").addEventListener("input", (e) => { if (e.target.value !== "") setSize(e.target.value); });
  $("size").addEventListener("blur", (e) => setSize(e.target.value));
  $("sizeUp").addEventListener("click", () => setSize(S.o.size + 1));
  $("sizeDown").addEventListener("click", () => setSize(S.o.size - 1));
  $("limitPrice").addEventListener("input", (e) => { S.o.limit = num(e.target.value); if (S.o.amountDriven) syncFromAmount(); renderTicket(); onOrderChanged(); });
  $("triggerPrice").addEventListener("input", (e) => { S.o.trigger = num(e.target.value); renderTicket(); onOrderChanged(); });
  $("lev").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-lev]"); if (!b) return;
    const L = Number(b.dataset.lev); if (L === S.o.leverage) return;
    S.o.leverage = L; renderLev(); if (S.o.amountDriven) syncFromAmount(); else renderSizeHelp(); onOrderChanged();
  });
  $("slIn").addEventListener("input", (e) => { S.o.slRaw = num(e.target.value); onOrderChanged(); drawChart(); });
  $("tpIn").addEventListener("input", (e) => { S.o.tpRaw = num(e.target.value); onOrderChanged(); drawChart(); });
  document.querySelectorAll("[data-unit]").forEach((b) => b.addEventListener("click", () => {
    const [k, u] = b.dataset.unit.split(":");
    const prop = k === "sl" ? "slUnit" : "tpUnit";
    if (S.o[prop] === u) return;
    // convert the typed value so the order does not silently change
    const px = k === "sl" ? slPrice() : tpPrice(), E = entryPrice();
    S.o[prop] = u;
    const raw = k === "sl" ? "slRaw" : "tpRaw";
    if (isNum(px) && isNum(E)) S.o[raw] = u === "px" ? tick(px) : Number((Math.abs(px - E) / E * 100).toFixed(2));
    $(k === "sl" ? "slIn" : "tpIn").value = S.o[raw] ?? "";
    renderBracket(); onOrderChanged();
  }));
  $("useSuggested").addEventListener("click", () => {
    if (!S.v || !isNum(S.v.suggested_stop)) return;
    S.o.slUnit = "px"; S.o.slRaw = S.v.suggested_stop; $("slIn").value = S.v.suggested_stop; onOrderChanged(); drawChart();
  });
  document.querySelectorAll("[data-tif]").forEach((b) => b.addEventListener("click", () => { if (S.o.tif === b.dataset.tif) return; S.o.tif = b.dataset.tif; renderTicket(); onOrderChanged(); }));
  $("postOnly").addEventListener("change", (e) => { S.o.postOnly = e.target.checked; renderTicket(); onOrderChanged(); });
  $("reduceOnly").addEventListener("change", (e) => { S.o.reduceOnly = e.target.checked; renderTicket(); onOrderChanged(); });
  $("checkBtn").addEventListener("click", () => { resetWhatIf(); clearTimeout(checkTimer); if (S.vMode !== "live") S.vMode = null; runCheck(0, true); });

  $("verdict").addEventListener("click", (e) => {
    const t = e.target.closest("button"); if (!t) return;
    if (t.dataset.place) place(t.dataset.place);
    else if (t.dataset.act === "close") { const was = S.vMode; clearVerdict(); if (was === "replay" || was === "sim" || was === "err") { resetWhatIf(); scheduleCheck(0); } drawChart(); }
    else if (t.dataset.act === "change") { $("size").focus(); $("size").select(); }
    else if (t.dataset.act === "loadsafer") loadSaferIntoTicket();
    else if (t.dataset.act === "details") { S.detailsOpen = !S.detailsOpen; showPanel(); const b = $("verdict").querySelector('[data-act="details"]'); if (b) b.focus({ preventScroll: true }); }
    else if (t.dataset.copy) { navigator.clipboard && navigator.clipboard.writeText(t.dataset.copy).then(() => { t.textContent = "Copied"; }); }
  });
  $("history").addEventListener("click", (e) => { const r = e.target.closest("[data-replay],[data-hid]"); if (r) replay(r.dataset.replay || r.dataset.hid); });
  $("positions").addEventListener("click", (e) => {
    const b = e.target.closest("[data-protect]");
    if (b) { S.protectOpen = S.protectOpen === b.dataset.protect ? null : b.dataset.protect; renderAccount(); const i = $("pSL"); if (i) i.focus(); return; }
    if (e.target.closest("[data-protect-cancel]")) { S.protectOpen = null; renderAccount(); }
  });
  $("positions").addEventListener("submit", (e) => { const f = e.target.closest(".protect"); if (f) { e.preventDefault(); submitProtect(f); } });

  let wt = null;
  $("whatif").addEventListener("input", (e) => {
    S.whatIf = Number(e.target.value); whatIfLabel(S.whatIf);
    clearTimeout(wt); clearTimeout(checkTimer);
    drawChart();
    if (!S.whatIf) { $("whatifText").textContent = WHATIF_TEXT; if (S.vMode === "sim") { clearVerdict(); scheduleCheck(0); } return; }
    if (!S.symbol) { $("whatifText").textContent = "Pick a market first."; return; }
    if (ticketProblem()) { $("whatifText").textContent = ticketProblem(); return; }
    $("whatifText").textContent = `Running the same checks with the price ${S.whatIf}% lower…`;
    wt = setTimeout(() => runCheck(S.whatIf), 350);
  });
  document.querySelectorAll(".chart-tools button").forEach((b) => b.addEventListener("click", () => {
    S.res = b.dataset.res; document.querySelectorAll(".chart-tools button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    S.candles = []; drawChart(); loadCandles();
  }));
  $("retryBtn").addEventListener("click", () => { S.streamSyms = ""; pollStatus(); restartStream(); loadAccount(); if (!S.markets.length) loadMarkets(); });
  $("helpBtn").addEventListener("click", () => showGuide(0));
  $("guideNext").addEventListener("click", () => (gStep < GUIDE.length - 1 ? showGuide(gStep + 1) : endGuide()));
  $("guideSkip").addEventListener("click", endGuide);
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    if (!$("guide").classList.contains("hidden")) endGuide();
  });
  $("limitsForm").addEventListener("submit", saveLimits);
  $("detForm").addEventListener("submit", (e) => { e.preventDefault(); const x = $("detInput").value.trim(); if (x) { selectMarket(x); $("detInput").value = ""; } });
  window.addEventListener("message", (e) => {
    if (e.source !== window.parent || window.parent === window || !/^chrome-extension:\/\//.test(e.origin)) return;
    const d = e.data;
    if (!d || typeof d !== "object" || d.type !== "tripwire:symbol" || typeof d.symbol !== "string") return;
    const sym = d.symbol.trim().toUpperCase();
    if (!/^[A-Z0-9_\-]{2,40}$/.test(sym)) return;
    selectMarket(sym, "on the Delta page");
  });
  window.addEventListener("resize", drawChart);
  WIDE.addEventListener ? WIDE.addEventListener("change", () => { placeVerdict(); drawChart(); }) : WIDE.addListener(() => { placeVerdict(); drawChart(); });
}
/** Limit / SL price box: prefill with the price you'd trade at now (best ask for a buy, best bid for a sell). */
function prefillLimit(force) {
  const t = selectedTick(); if (!t) return;
  if (!force && isNum(S.o.limit)) return;
  const p = isBuy() ? t.best_ask : t.best_bid;
  if (!isNum(p)) return;
  S.o.limit = p; $("limitPrice").value = p;
  if (S.o.ot === "stop_limit" && !isNum(S.o.trigger)) { S.o.trigger = p; $("triggerPrice").value = p; }
}

/* ---------------- boot ---------------- */
function boot() {
  if (EMBED) {
    document.body.classList.add("embed"); $("helpBtn").textContent = "?"; $("helpBtn").setAttribute("aria-label", "How it works");
  }
  placeVerdict();
  renderLev(); wire(); renderTicket();
  pollStatus(); loadMarkets(); loadAccount(); loadLimits();
  if (!EMBED) { loadImpact(); loadHistory(); }
  setInterval(pollStatus, 5000);
  setInterval(() => { renderStatus(); renderMarketHead(); }, 1000);
  setInterval(pollTickerDetail, 5000);
  setInterval(loadAccount, 10000);
  setInterval(() => { if (!EMBED) { loadCandles(); loadImpact(); loadHistory(); } }, 30000);
  setInterval(() => { if (!EMBED && !$("mlist").contains(document.activeElement)) renderMarkets(); }, 5000);
  let first = true; try { first = !localStorage.getItem("tripwire.guide.v5"); } catch {}
  if (first && !EMBED) showGuide(0);
}
boot();
})();
