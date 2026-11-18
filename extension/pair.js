// Runs on ImplementAI's own pages. Pairs the extension with the meeting the customer is in.
// The meeting page announces its session with window.postMessage (works even when the app changes pages
// without a reload). We also watch the URL as a fallback.
(() => {
  let paired = null;

  function pair(sid) {
    if (!sid || sid === paired) return reply(sid);
    paired = sid;
    chrome.storage.local.set({ session: { sid, origin: location.origin, ts: Date.now() } });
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
