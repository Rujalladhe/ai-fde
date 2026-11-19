// Holds one WebSocket to the ImplementAI session and relays "point here" messages to the tab the customer is using.
// MV3 service workers sleep after ~30 s of quiet, so we ping the socket and use an alarm to wake back up.
let ws = null;
let current = null;
let pingTimer = null;
let lastPoint = null;            // re-sent when the customer switches to another tab
let lastMode = null;
let recording = false;           // teach mode: the extension records the expert's clicks

const isOurPage = (url = "") => /\/(meet|agent|expert|teach)\//.test(url);

function badge(text, color) {
  chrome.action.setBadgeText({ text });
  if (color) chrome.action.setBadgeBackgroundColor({ color });
}

function connect(session) {
  if (ws) { try { ws.onclose = null; ws.close(); } catch {} }
  clearInterval(pingTimer);
  current = session;
  if (!session) { badge(""); return; }
  const url = session.origin.replace(/^http/, "ws") + "/ws/sessions/" + session.sid + "?client=extension";
  chrome.action.setTitle({ title: "ImplementAI Pointer: meeting " + session.sid });
  ws = new WebSocket(url);
  ws.onopen = () => {
    badge("ON", "#16a34a");
    sendToActive({ type: "dom", on: true });     // start reading the product page for the AI
    pingTimer = setInterval(() => { try { ws.send("ping"); } catch {} }, 20000);   // keeps the worker awake
  };
  ws.onclose = () => {
    badge("…", "#d97706");
    clearInterval(pingTimer);
    if (current && current.sid === session.sid) setTimeout(() => connect(current), 2000);
  };
  ws.onmessage = (msg) => {
    let data;
    try { data = JSON.parse(msg.data); } catch { return; }
    if (data.event === "point") {
      lastPoint = { type: "point", ...data.data, at: Date.now() };
      sendToActive(lastPoint);
    } else if (data.event === "state" && data.data) {
      // Clear only when the session *becomes* done (not on every update of an already-finished session).
      if (data.data.mode === "done" && lastMode && lastMode !== "done") {
        lastPoint = null;
        sendToActive({ type: "clear" });
      }
      lastMode = data.data.mode;
      const rec = data.data.kind === "teach" && data.data.teach && data.data.teach.status === "recording";
      if (rec !== recording) { recording = rec; sendToActive({ type: "record", on: recording }); }
    }
  };
}

async function deliver(tabId, message) {
  try {
    await chrome.tabs.sendMessage(tabId, message);
  } catch {
    // No pointer script in this tab yet (opened before install, or reloaded): inject it, then retry.
    try {
      await chrome.scripting.executeScript({ target: { tabId }, files: ["pointer.js"] });
      await chrome.tabs.sendMessage(tabId, message);
    } catch { /* chrome:// pages etc. can't be scripted */ }
  }
}

async function sendToActive(message) {
  const tabs = await chrome.tabs.query({ active: true });
  for (const t of tabs) {
    if (t.id && !isOurPage(t.url)) deliver(t.id, message);
  }
}

// The customer clicked the highlighted element: tell the server (the AI thanks them and moves forward).
// In teach mode, every click / typed field the expert makes is forwarded too.
chrome.runtime.onMessage.addListener((msg) => {
  if (msg && msg.type === "dom" && msg.snap && ws && ws.readyState === 1) {
    ws.send(JSON.stringify({ type: "dom", snap: msg.snap }));
    return;
  }
  if (msg && msg.type === "recorded" && recording && ws && ws.readyState === 1) {
    ws.send(JSON.stringify({ type: "recorded", action: msg.action }));
    return;
  }
  if (msg && msg.type === "customer_click" && ws && ws.readyState === 1) {
    ws.send(JSON.stringify({ type: "customer_click", label: msg.label, nav: !!msg.nav, url: msg.url }));
    return;
  }
  if (msg && msg.type === "clicked" && ws && ws.readyState === 1) {
    ws.send(JSON.stringify({ type: "clicked", target: msg.target }));
    lastPoint = null;   // done with that highlight; don't re-show it on tab switch
  }
});

// Customer switches to the product tab after the AI highlighted something: show it there.
chrome.tabs.onActivated.addListener(async ({ tabId }) => {
  const t0 = await chrome.tabs.get(tabId).catch(() => null);
  if (t0 && !isOurPage(t0.url)) {
    deliver(tabId, { type: "record", on: recording });
    deliver(tabId, { type: "dom", on: !!(ws && ws.readyState === 1) });
  }
  if (!lastPoint || Date.now() - lastPoint.at > 90000) return;
  const tab = await chrome.tabs.get(tabId).catch(() => null);
  if (tab && !isOurPage(tab.url)) deliver(tabId, lastPoint);
});
chrome.tabs.onUpdated.addListener((tabId, info, tab) => {
  if (info.status === "complete" && tab.active && !isOurPage(tab.url)) {
    if (recording) deliver(tabId, { type: "record", on: true });
    if (ws && ws.readyState === 1) deliver(tabId, { type: "dom", on: true });
  }
  if (info.status !== "complete" || !lastPoint || Date.now() - lastPoint.at > 90000) return;
  if (tab.active && !isOurPage(tab.url)) deliver(tabId, lastPoint);   // page navigated: re-point
});

function wake() {
  chrome.storage.local.get("session").then(({ session }) => {
    if (session && (!ws || ws.readyState > 1 || !current || current.sid !== session.sid)) connect(session);
  });
}
chrome.alarms.create("keepalive", { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener(wake);
chrome.runtime.onStartup.addListener(wake);
chrome.runtime.onInstalled.addListener(wake);
chrome.storage.onChanged.addListener((changes) => {
  const next = changes.session && changes.session.newValue;
  if (next && (!current || current.sid !== next.sid)) { lastPoint = null; lastMode = null; recording = false; connect(next); }
});
wake();
