"use strict";
const DEFAULT_BACKEND = "http://127.0.0.1:8790";
const $ = (id) => document.getElementById(id);

chrome.storage.local.get({ backend: DEFAULT_BACKEND }).then((s) => { $("backend").value = s.backend; });

async function save(value) {
  let u;
  try { u = new URL(value.trim()); } catch (e) { $("msg").textContent = "Enter a full address such as http://127.0.0.1:8790"; return; }
  if (!/^https?:$/.test(u.protocol)) { $("msg").textContent = "Use an http or https address."; return; }
  const origin = u.origin;
  // The default backend is already allowed in the manifest; any other address needs your permission
  // so the panel can read its status and market list.
  const builtIn = ["http://127.0.0.1:8790", "http://localhost:8790"].includes(origin);
  if (!builtIn) {
    const ok = await chrome.permissions.request({ origins: [origin + "/*"] }).catch(() => false);
    if (!ok) $("msg").textContent = "Saved, but without permission the panel can only tell whether the backend is up.";
  }
  await chrome.storage.local.set({ backend: origin + u.pathname.replace(/\/+$/, "") });
  if (builtIn || !$("msg").textContent) $("msg").textContent = "Saved. The panel now uses " + origin + ".";
}

$("f").addEventListener("submit", (ev) => { ev.preventDefault(); $("msg").textContent = ""; save($("backend").value); });
$("reset").addEventListener("click", () => { $("backend").value = DEFAULT_BACKEND; $("msg").textContent = ""; save(DEFAULT_BACKEND); });
