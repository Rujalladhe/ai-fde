// Runs on the ImplementAI meeting page: pair the extension with this session automatically.
(() => {
  const m = location.pathname.match(/^\/meet\/([a-z0-9]+)/i);
  if (!m) return;
  chrome.storage.local.set({ session: { sid: m[1], origin: location.origin, ts: Date.now() } });
  document.documentElement.dataset.implementaiPointer = "paired";   // the meeting page shows "arrow on"
})();
