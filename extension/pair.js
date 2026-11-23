// Runs on ImplementAI's own pages. Pairs the extension with the meeting the customer is in.
// The meeting page announces its session with window.postMessage (works even when the app changes pages
// without a reload). We also watch the URL as a fallback.
(() => {
  let paired = null, pairedWith = "";

  // On the public link (a trycloudflare address) the server lets in only the team key or a signed-in visitor's
  // token: take what the meeting page itself uses, so the extension's socket gets in too (63bb2bd1 never paired).
  // The address first: on a first visit this script can run before the page has saved ?key= to its storage.
  function credentials() {
    const q = new URLSearchParams(location.search);
    let key = q.get("key") || "", auth = q.get("auth") || "";
    try { key = key || localStorage.getItem("teamKey") || ""; auth = auth || localStorage.getItem("ia.auth") || ""; } catch {}
    return { key, auth };
  }

  function pair(sid) {
    if (!sid) return reply(sid);
    const { key, auth } = credentials();
    if (sid === paired && pairedWith === key + " " + auth) return reply(sid);
    paired = sid; pairedWith = key + " " + auth;   // same meeting, sign-in arrived later: store it, so it reconnects
    chrome.storage.local.set({ session: { sid, origin: location.origin, key, auth, ts: Date.now() } });
    reply(sid);
  }

  function reply(sid) {
    window.postMessage({ source: "implementai-extension", type: "paired", sid,
                         version: chrome.runtime.getManifest().version }, location.origin);
  }

  window.addEventListener("message", (e) => {
    if (e.source !== window || e.origin !== location.origin) return;
    const d = e.data;
    if (d && d.source === "implementai-page" && d.type === "pair" && typeof d.sid === "string") pair(d.sid);
  });

  // Fallback: the URL itself (/meet/<id>), checked now and whenever it changes.
  let lastPath = "";
  setInterval(() => {
    if (location.pathname === lastPath) return;
    lastPath = location.pathname;
    const m = lastPath.match(/^\/(?:meet|teach)\/([a-z0-9]+)/i);
    if (m) pair(m[1]);
  }, 500);
})();
