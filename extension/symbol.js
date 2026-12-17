// Shared symbol parser (used by content.js on Delta pages and by panel.js as a fallback).
// Route patterns verified from Delta India's own web bundle (www.delta.exchange/app, Dec 2026):
//   /app/:contractType/trade/:assetSymbol/:productSymbol           e.g. /app/futures/trade/BTC/BTCUSD
//   /app/tradingview/:chartType/:contractType/:asset/:productSymbol
//   /app/expired_charts/:symbol
// contractType seen in the bundle: futures, options_chain, move_options, turbo_options, spot.
(function (root) {
  "use strict";

  const DELTA_HOSTS = ["www.delta.exchange", "india.delta.exchange", "demo.delta.exchange", "testnet.delta.exchange"];

  // A Delta product symbol: BTCUSD, ETHUSD, C-BTC-47200-191226, P-ETH-3000-261226, MV-BTC-..., NVDAXUSD, PAXGUSD ...
  const SYMBOL_RE = /^[A-Z0-9][A-Z0-9._-]{1,39}$/;
  const OPTION_IN_TEXT = /\b((?:C|P|MV)-[A-Z0-9]{2,12}-\d+(?:\.\d+)?-\d{6})\b/;
  const PERP_IN_TEXT = /\b([A-Z0-9]{2,15}USDT?)\b/;

  function clean(s) {
    if (!s) return "";
    let v = s;
    try { v = decodeURIComponent(s); } catch (e) { /* keep raw */ }
    v = v.trim().toUpperCase();
    return SYMBOL_RE.test(v) ? v : "";
  }

  function isDeltaHost(hostname) {
    return DELTA_HOSTS.includes(hostname);
  }

  // Returns {symbol, contractType, how} or null.
  function fromUrl(href) {
    let url;
    try { url = new URL(href); } catch (e) { return null; }
    if (!isDeltaHost(url.hostname)) return null;
    const q = url.searchParams.get("symbol");
    if (clean(q)) return { symbol: clean(q), contractType: "", how: "page address" };
    const seg = url.pathname.split("/").filter(Boolean);
    const i = seg.indexOf("app");
    const p = i >= 0 ? seg.slice(i + 1) : seg;
    // /:contractType/trade/:asset/:product
    if (p.length >= 4 && p[1] === "trade") {
      const s = clean(p[3]);
      if (s) return { symbol: s, contractType: p[0], how: "page address" };
    }
    // /tradingview/:chartType/:contractType/:asset/:product
    if (p[0] === "tradingview" && p.length >= 5) {
      const s = clean(p[4]);
      if (s) return { symbol: s, contractType: p[2], how: "page address" };
    }
    // /expired_charts/:symbol
    if (p[0] === "expired_charts" && p.length >= 2) {
      const s = clean(p[1]);
      if (s) return { symbol: s, contractType: "expired", how: "page address" };
    }
    return null;
  }

  // Fallback: look for a symbol in the tab title, e.g. "71,234.5 | BTCUSD | Delta Exchange".
  function fromTitle(title) {
    if (!title) return null;
    const t = String(title).toUpperCase();
    const o = t.match(OPTION_IN_TEXT);
    if (o) return { symbol: o[1], contractType: "", how: "page title" };
    const f = t.match(PERP_IN_TEXT);
    if (f) return { symbol: f[1], contractType: "", how: "page title" };
    return null;
  }

  function detect(href, title) {
    return fromUrl(href) || fromTitle(title);
  }

  root.TripwireSymbol = { DELTA_HOSTS, isDeltaHost, fromUrl, fromTitle, detect, clean };
})(typeof globalThis !== "undefined" ? globalThis : this);
