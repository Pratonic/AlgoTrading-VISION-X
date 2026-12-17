# Tripwire Chrome extension (Manifest V3 side panel)

Shows Tripwire's verdict (GO / REDUCE / ASK YOU / STOP, with the reason cards) beside Delta Exchange India.
The panel embeds Tripwire's own compact page (`<backend>/?embed=1&symbol=SYMBOL`) in an iframe, so the cards,
numbers and design are exactly the web app's. The extension computes nothing and shows no numbers of its own.

**Limit:** Tripwire checks; you still place the order on Delta or from Tripwire's testnet button.
The extension does not intercept, block or click Delta's own Buy/Sell buttons, and it does not read your
Delta balance or order form. The web app works fully without the extension.

## Load it

1. Start the backend from the project root: `python -m uvicorn app.main:app --port 8790`
2. Open `chrome://extensions`, switch on **Developer mode** (top right).
3. Click **Load unpacked** and select this `extension` folder.
4. Open a Delta Exchange India trade page, e.g. `https://www.delta.exchange/app/futures/trade/BTC/BTCUSD`
   (or the demo site `https://demo.delta.exchange/app/futures/trade/BTC/BTCUSD`).
5. Click the Tripwire toolbar icon (pin it from the puzzle menu). The side panel opens.

Chrome 116 or newer is needed (side panel API). If you change the backend address, use the extension's
**Settings** link (options page); a non-default address asks for permission to that origin.

## Verified Delta India domains (checked 17 Dec 2026 with curl)

| Host | Evidence | Used for |
|---|---|---|
| `www.delta.exchange` | `GET /app` → 200; page loads `/app/favicon-india…` and mentions India throughout. This is Delta Exchange India's trading UI. | content script + panel enabled |
| `india.delta.exchange` | `GET /` → **301** to `https://www.delta.exchange/`; `/app` → 301 to `www.delta.exchange/app` | included in case of old links |
| `demo.delta.exchange` | `GET /` → 301 to `/app`; `/app` → 200, same India build (`favicon-india`), app version 4.55.6 | demo (testnet) trading UI |
| `testnet.delta.exchange` | `GET /` → **302** to `https://demo.delta.exchange/` | included as an alias of the demo |
| `global.delta.exchange` | `GET /` → 200, the separate non-India Delta site | **excluded** on purpose |

Data hosts (`api.india.delta.exchange`, `cdn-ind.testnet.deltaex.org`) are used only by the backend, never by the extension.

## Supported URL patterns (from Delta's own router, read from its web bundle `appEntry.*.chunk.js`)

The router defines `path: "/:contractType/trade/:assetSymbol/:productSymbol"` under the `/app` base, plus
`/tradingview/:chartType/:contractType/:assetSymbol/:productSymbol` and `/expired_charts/:symbol`. Route builders in
the bundle use `contractType` values `futures`, `options_chain`, `move_options`, `turbo_options`, `spot`.

| Page address | Detected symbol |
|---|---|
| `/app/futures/trade/BTC/BTCUSD` | `BTCUSD` |
| `/app/options_chain/trade/BTC/C-BTC-47200-191226` | `C-BTC-47200-191226` |
| `/app/move_options/trade/BTC/MV-BTC-90000-191226` | `MV-BTC-90000-191226` |
| `/app/tradingview/<chart>/futures/BTC/BTCUSD` | `BTCUSD` |
| `/app/expired_charts/<symbol>` | `<symbol>` |
| any `/app/...` page whose title contains `ETHUSD` or `C-BTC-…-DDMMYY` | from the page title (fallback) |

Delta is a single-page app, so the content script re-detects on back/forward, on `<title>` changes and with a light
address poll (700 ms), because the page's own `history.pushState` cannot be hooked from an isolated content script.
Detection reads only `location.href` and `document.title`.

**Manual override:** the panel header shows `Market: BTCUSD (detected from page address) change`. A market you
choose sticks (saved in `chrome.storage.local`) until you press "Go back to the market Delta's page shows".
The picker lists the markets from the backend's `/api/markets` (live Delta India catalogue).

## How the panel talks to the embedded page

* First load: iframe `src = <backend>/?embed=1&symbol=SYMBOL`.
* Later changes: `iframe.contentWindow.postMessage({type: "tripwire:symbol", symbol, how}, backendOrigin)`.
* The embedded page should send `window.parent.postMessage({type: "tripwire:ready"}, "*")` once it listens.
  Until it does, the panel reloads the iframe with the new `symbol=` instead of posting, so it works either way.
* Messages from any origin other than the backend's are ignored.

If `<backend>/api/status` does not answer within 3 s the panel shows **"Tripwire backend not running — start it
with: python -m uvicorn app.main:app --port 8790"**, hides the iframe and retries every 10 s. No placeholder numbers.

## Security and permissions

* No API keys, tokens or secrets anywhere in the extension. Keys live only in the backend's `.env`.
* No remote code: all scripts are local files; CSP `script-src 'self'`. Only the iframe loads a remote (local backend) page.
* Permissions: `sidePanel`, `storage`. Host permissions: the four Delta India hosts above and `http://127.0.0.1:8790`,
  `http://localhost:8790`. Any other backend origin is an optional permission requested on save.
* The side panel is enabled per tab only on the Delta India hosts (`chrome.sidePanel.setOptions`), elsewhere disabled.

## Files

`manifest.json`, `background.js` (panel enable/disable per tab), `symbol.js` (shared URL/title parser),
`content.js` (detection on Delta pages), `panel.html/.css/.js` (side panel), `options.html/.js` (backend address),
`icons/icon16|48|128.png`.

## Not tested

* Not loaded in a real Chrome here (no way to load an unpacked extension from this environment). Load it and check.
* The real Delta page titles were not observed while logged in; title fallback is a regex guess.
* Options URLs: the options chain route's product symbol was read from the router code, not from a live click.
* The embed page (`/?embed=1`) and the `tripwire:ready` handshake depend on the frontend; without it the iframe reload path is used.
