// Side panel. Embeds Tripwire's own compact page (backend /?embed=1) so the verdict cards are exactly the
// web app's. This file holds no keys, computes no numbers and shows no numbers of its own.
"use strict";
const T = globalThis.TripwireSymbol;
const $ = (id) => document.getElementById(id);
const DEFAULT_BACKEND = "http://127.0.0.1:8790";

const state = {
  backend: DEFAULT_BACKEND,
  origin: new URL(DEFAULT_BACKEND).origin,
  up: null,            // null = not checked yet
  downWhy: "",
  tabId: null,
  detected: null,      // {symbol, how, contractType}
  manual: "",          // sticks until the user clears it
  frameSrcFor: "",     // backend the iframe was loaded from
  frameReady: false,
  frameAck: false,     // true once the embedded page says it listens for tripwire:symbol messages
  sent: ""             // last symbol posted to the iframe
};

function effective() {
  if (state.manual) return { symbol: state.manual, how: "chosen by you" };
  if (state.detected && state.detected.symbol) return state.detected;
  return null;
}

// ---------- settings ----------
async function loadSettings() {
  const s = await chrome.storage.local.get({ backend: DEFAULT_BACKEND, manualSymbol: "" });
  let b = (s.backend || DEFAULT_BACKEND).trim().replace(/\/+$/, "");
  try { state.origin = new URL(b).origin; } catch (e) { b = DEFAULT_BACKEND; state.origin = new URL(b).origin; }
  state.backend = b;
  state.manual = T.clean(s.manualSymbol);
}

chrome.storage.onChanged.addListener((changes, area) => {
  if (area !== "local") return;
  if (changes.backend) { loadSettings().then(() => { state.frameSrcFor = ""; checkBackend(); }); }
});

// ---------- backend reachability (no fake data: if it does not answer, we say so) ----------
async function fetchWithTimeout(url, opts, ms) {
  const ctl = new AbortController();
  const t = setTimeout(() => ctl.abort(), ms);
  try { return await fetch(url, { ...opts, signal: ctl.signal, cache: "no-store" }); }
  finally { clearTimeout(t); }
}

async function checkBackend() {
  const url = state.backend + "/api/status";
  let up = false, why = "";
  try {
    const r = await fetchWithTimeout(url, {}, 3000);
    up = r.ok; if (!up) why = "It answered with HTTP " + r.status + ".";
  } catch (e) {
    // Readable fetch can fail only because we lack permission for a custom backend URL; an opaque
    // request still proves the server is listening.
    try { await fetchWithTimeout(url, { mode: "no-cors" }, 3000); up = true; }
    catch (e2) { up = false; why = e2.name === "AbortError" ? "It did not answer within 3 seconds." : "Nothing is listening there."; }
  }
  const changed = up !== state.up;
  state.up = up; state.downWhy = why;
  if (up && changed) loadMarketList();
  render();
}

async function loadMarketList() {
  try {
    const r = await fetchWithTimeout(state.backend + "/api/markets", {}, 5000);
    if (!r.ok) return;
    const data = await r.json();
    const list = $("symList");
    list.textContent = "";
    for (const m of (data.markets || []).slice(0, 2000)) {
      if (!m || !T.clean(m.symbol)) continue;
      const o = document.createElement("option");
      o.value = m.symbol;
      if (m.label) o.label = m.label;
      list.appendChild(o);
    }
    $("pickNote").textContent = list.children.length
      ? list.children.length + " markets listed by Delta India (from Tripwire's live market list)."
      : "";
  } catch (e) { /* list is only a convenience; typing a symbol still works */ }
}

// ---------- symbol detection from the active Delta tab ----------
async function refreshActiveTab() {
  let tab;
  try { [tab] = await chrome.tabs.query({ active: true, currentWindow: true }); } catch (e) { tab = null; }
  state.tabId = tab ? tab.id : null;
  let host = "";
  try { host = tab && tab.url ? new URL(tab.url).hostname : ""; } catch (e) { host = ""; }
  if (!T.isDeltaHost(host)) {
    state.detected = null; render(); return;
  }
  let d = null;
  try {
    d = await chrome.tabs.sendMessage(tab.id, { type: "tripwire:whatSymbol" });
  } catch (e) {
    // Content script not in this tab yet (tab opened before the extension loaded): read the URL ourselves.
    d = T.detect(tab.url, tab.title);
  }
  state.detected = d && d.symbol ? { symbol: d.symbol, how: d.how, contractType: d.contractType } : null;
  render();
}

chrome.runtime.onMessage.addListener((msg, sender) => {
  if (!msg || msg.type !== "tripwire:detected" || !sender.tab) return;
  if (sender.tab.id !== state.tabId) return;
  state.detected = msg.symbol ? { symbol: T.clean(msg.symbol), how: msg.how, contractType: msg.contractType } : null;
  render();
});
chrome.tabs.onActivated.addListener(refreshActiveTab);
chrome.tabs.onUpdated.addListener((id, info) => { if (id === state.tabId && (info.url || info.title || info.status === "complete")) refreshActiveTab(); });

// ---------- iframe bridge ----------
function frameUrl(symbol) {
  const u = new URL(state.backend + "/");
  u.searchParams.set("embed", "1");
  if (symbol) u.searchParams.set("symbol", symbol);
  return u.toString();
}

function postSymbol(force) {
  const e = effective();
  const frame = $("app");
  if (!e || !state.frameReady || !frame.contentWindow) return;
  if (!force && state.sent === e.symbol) return;
  frame.contentWindow.postMessage({ type: "tripwire:symbol", symbol: e.symbol, how: e.how }, state.origin);
  state.sent = e.symbol;
}

$("app").addEventListener("load", () => { state.frameReady = true; postSymbol(true); });

window.addEventListener("message", (ev) => {
  if (ev.origin !== state.origin || !ev.data || typeof ev.data !== "object") return;
  if (ev.data.type === "tripwire:ready") { state.frameReady = true; state.frameAck = true; postSymbol(true); }
});

// ---------- render ----------
function render() {
  const e = effective();
  $("sym").textContent = e ? e.symbol : "none yet";
  const how = $("how");
  how.textContent = e ? "(" + (state.manual ? "chosen by you" : "detected from " + e.how) + ")" : "";
  how.className = "how" + (state.manual ? " manual" : "");
  $("clear").hidden = !state.manual;

  const down = state.up === false;
  $("down").hidden = !down;
  $("downUrl").textContent = state.backend;
  $("downWhy").textContent = state.downWhy;
  $("nomarket").hidden = down || state.up === null || !!e;

  const frame = $("app");
  const showFrame = state.up === true && !!e;
  frame.hidden = !showFrame;
  if (showFrame) {
    // Reload when the backend changed, or when the page never confirmed it listens for messages.
    const needLoad = state.frameSrcFor !== state.backend || (!state.frameAck && state.sent !== e.symbol);
    if (needLoad) {
      state.frameSrcFor = state.backend; state.frameReady = false; state.sent = e.symbol;
      frame.src = frameUrl(e.symbol);
    } else {
      postSymbol(false);
    }
  } else if (down && state.frameSrcFor) {
    frame.removeAttribute("src"); state.frameSrcFor = ""; state.frameReady = false; state.frameAck = false; state.sent = "";
  }
}

// ---------- manual override ----------
$("change").addEventListener("click", () => {
  const e = effective();
  $("pick").hidden = false;
  $("symIn").value = e ? e.symbol : "";
  $("symIn").focus(); $("symIn").select();
});
$("cancel").addEventListener("click", () => { $("pick").hidden = true; });
$("pick").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const s = T.clean($("symIn").value);
  if (!s) { $("pickNote").textContent = "That does not look like a Delta market symbol, for example BTCUSD."; return; }
  state.manual = s;
  await chrome.storage.local.set({ manualSymbol: s });
  $("pick").hidden = true;
  render();
});
$("clear").addEventListener("click", async () => {
  state.manual = "";
  await chrome.storage.local.set({ manualSymbol: "" });
  $("pick").hidden = true;
  render();
});
$("retry").addEventListener("click", checkBackend);

// ---------- start ----------
(async function start() {
  await loadSettings();
  render();
  await Promise.all([checkBackend(), refreshActiveTab()]);
  setInterval(checkBackend, 10000);
})();
