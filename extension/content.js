// Runs on Delta Exchange India pages. It only READS the address and the tab title to find the market
// symbol. It never reads balances, never touches Delta's order form and never clicks anything.
(function () {
  "use strict";
  const T = globalThis.TripwireSymbol;
  let last = "";

  function current() {
    return T.detect(location.href, document.title);
  }

  function report(force) {
    const d = current();
    const key = d ? d.symbol + "|" + d.how : "";
    if (!force && key === last) return;
    last = key;
    try {
      chrome.runtime.sendMessage({
        type: "tripwire:detected",
        symbol: d ? d.symbol : "",
        contractType: d ? d.contractType : "",
        how: d ? d.how : "",
        href: location.href
      }).catch(() => {}); // panel may be closed: nothing listening is fine
    } catch (e) { /* extension reloaded: page needs refresh */ }
  }

  // Delta is a single-page app: watch for client-side navigation.
  // 1) popstate/hashchange (back/forward), 2) title changes, 3) a cheap address poll, because
  //    history.pushState called by the page cannot be hooked from a content script's isolated world.
  window.addEventListener("popstate", () => report(false));
  window.addEventListener("hashchange", () => report(false));
  const titleEl = document.querySelector("head > title");
  const mo = new MutationObserver(() => report(false));
  if (titleEl) mo.observe(titleEl, { childList: true, characterData: true, subtree: true });
  else mo.observe(document.head || document.documentElement, { childList: true, subtree: true });
  let lastHref = location.href;
  setInterval(() => { if (location.href !== lastHref) { lastHref = location.href; report(false); } }, 700);

  // The panel asks when it opens or the tab changes.
  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (msg && msg.type === "tripwire:whatSymbol") {
      const d = current();
      sendResponse({ symbol: d ? d.symbol : "", contractType: d ? d.contractType : "", how: d ? d.how : "", href: location.href });
    }
  });

  report(true);
})();
