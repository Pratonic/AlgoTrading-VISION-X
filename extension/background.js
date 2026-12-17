// Service worker: opens the side panel on toolbar click and enables it only on Delta Exchange India tabs.
importScripts("symbol.js");
const T = globalThis.TripwireSymbol;

chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true }).catch(() => {});

function isDelta(url) {
  try { return T.isDeltaHost(new URL(url).hostname); } catch (e) { return false; }
}

async function applyTab(tabId, url) {
  // tab.url is only visible to us on hosts we have permission for, so "unknown" means "not Delta".
  const on = !!url && isDelta(url);
  try {
    if (on) await chrome.sidePanel.setOptions({ tabId, path: "panel.html", enabled: true });
    else await chrome.sidePanel.setOptions({ tabId, enabled: false });
    await chrome.action.setTitle({
      tabId,
      title: on ? "Open Tripwire" : "Tripwire works on Delta Exchange India pages (www.delta.exchange, demo.delta.exchange)"
    });
  } catch (e) { /* tab closed meanwhile */ }
}

chrome.tabs.onUpdated.addListener((tabId, info, tab) => {
  if (info.url || info.status === "complete") applyTab(tabId, tab.url);
});
chrome.tabs.onActivated.addListener(async ({ tabId }) => {
  try { const tab = await chrome.tabs.get(tabId); applyTab(tabId, tab.url); } catch (e) {}
});

async function applyAll() {
  const tabs = await chrome.tabs.query({});
  for (const t of tabs) applyTab(t.id, t.url);
}
chrome.runtime.onInstalled.addListener(applyAll);
chrome.runtime.onStartup.addListener(applyAll);
