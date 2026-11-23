// Holds one WebSocket to the ImplementAI session. Two jobs:
// 1. The AI's eyes on the browser: every tab opened, closed, switched to or navigated, plus the list of open tabs
//    (like Claude in Chrome's tab context), and the page actions the content script reports (clicks, typing, popups).
// 2. The AI's hands for pointing: the arrow/circle on the page (content script), and marking a TAB red in the tab
//    strip (a red tab group, "👉 CLICK THIS TAB" / "✕ CLOSE THIS TAB"), since nothing can be drawn on Chrome's own UI.
// MV3 service workers sleep after ~30 s of quiet: an open WebSocket with a ping every 20 s keeps it awake (Chrome 116+),
// and an alarm wakes it back up. All listeners are registered at the top level, as MV3 requires.
let ws = null;
let current = null;
let pingTimer = null;
let lastPoint = null;            // re-sent when the customer switches to another tab
let lastMode = null;
let recording = false;           // teach mode: the extension records the expert's clicks
let tabMark = null;              // { tabId, groupId, prevGroup, action, blink } the tab we marked red

// Our own pages, and anything about:blank (the meeting's floating call box is a Picture-in-Picture window with no
// address of its own): never pointed at, and never "the tab they're on" (seen live, bf5ec77d).
const isOurPage = (url = "") => /\/(meet|agent|expert|teach|oncall)\//.test(url) || !url || url.startsWith("about:");
const norm = (s) => (s || "").toLowerCase().replace(/[^a-z0-9@.]/g, "");

function badge(text, color) {
  chrome.action.setBadgeText({ text });
  if (color) chrome.action.setBadgeBackgroundColor({ color });
}

function send(obj) {
  if (ws && ws.readyState === 1) { try { ws.send(JSON.stringify(obj)); } catch {} }
}

function connect(session) {
  if (ws) { try { ws.onclose = null; ws.close(); } catch {} }
  clearInterval(pingTimer);
  current = session;
  if (!session) { badge(""); return; }
  const url = session.origin.replace(/^http/, "ws") + "/ws/sessions/" + session.sid + "?client=extension" +
    (session.key ? "&key=" + encodeURIComponent(session.key) : "") +
    (session.auth ? "&auth=" + encodeURIComponent(session.auth) : "");
  chrome.action.setTitle({ title: "ImplementAI Pointer: meeting " + session.sid });
  ws = new WebSocket(url);
  ws.onopen = () => {
    badge("ON", "#16a34a");
    sendToActive({ type: "dom", on: true });     // start reading the product page for the AI
    sendTabs();                                  // what's open right now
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
    const d = data.data || {};
    if (data.event === "point") {
      lastPoint = { type: "point", ...d, at: Date.now() };
      sendToActive(lastPoint);
    } else if (data.event === "unpoint") {
      lastPoint = null;
      sendToActive({ type: "clear" });
    } else if (data.event === "point_tab") {
      markTab(d);
    } else if (data.event === "clear_tab") {
      unmarkTab();
    } else if (data.event === "feedback") {
      sendToActive({ type: "feedback", ok: !!d.ok });
    } else if (data.event === "nudge") {
      sendToActive({ type: "nudge", level: d.level || 1 });
    } else if (data.event === "state" && d) {
      // Clear only when the session *becomes* done (not on every update of an already-finished session).
      if (d.mode === "done" && lastMode && lastMode !== "done") {
        lastPoint = null;
        sendToActive({ type: "clear" });
        unmarkTab();
      }
      lastMode = d.mode;
      const rec = d.kind === "teach" && d.teach && d.teach.status === "recording";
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
      await chrome.scripting.executeScript({ target: { tabId, allFrames: true }, files: ["pointer.js"] });
      await chrome.tabs.sendMessage(tabId, message);
    } catch { /* chrome:// pages etc. can't be scripted */ }
  }
}

async function sendToActive(message) {
  const tabs = await chrome.tabs.query({ active: true, windowType: "normal" });
  for (const t of tabs) {
    if (t.id && !isOurPage(t.url)) deliver(t.id, message);
  }
}

// ---------------- the customer's tabs: every change, and the full list ----------------

let tabsTimer = null;
function sendTabs() {
  clearTimeout(tabsTimer);
  tabsTimer = setTimeout(async () => {
    if (!ws || ws.readyState !== 1) return;
    // Normal browser windows only: the floating call box is a window of its own, not a tab they're working in.
    const [tabs, win] = await Promise.all([chrome.tabs.query({ windowType: "normal" }),
      chrome.windows.getLastFocused({ windowTypes: ["normal"] }).catch(() => null)]);
    send({ type: "tabs", tabs: tabs.map((t) => ({ id: t.id, title: t.title, url: t.url, active: t.active,
      windowId: t.windowId, index: t.index, focused: win ? t.windowId === win.id : true })) });
  }, 150);
}

function tabEvent(kind, tab, extra = {}) {
  if (!tab) return;
  if ((kind === "activated" || kind === "url" || kind === "created") && tab.url !== undefined && isOurPage(tab.url) &&
      !/\/(meet|agent|expert|teach|oncall)\//.test(tab.url)) {
    sendTabs();                                              // about:blank (the floating call box): not a page change
    return;
  }
  send({ type: "tab", kind, tabId: tab.id, windowId: tab.windowId, title: tab.title, url: tab.url,
         index: tab.index, ...extra });
  sendTabs();
}

chrome.tabs.onCreated.addListener((tab) => tabEvent("created", tab));

chrome.tabs.onRemoved.addListener((tabId, info) => {
  send({ type: "tab", kind: "removed", tabId, windowId: info.windowId, isWindowClosing: !!info.isWindowClosing });
  sendTabs();
  if (tabMark && tabMark.tabId === tabId) { clearInterval(tabMark.blink); tabMark = null; }
});

// Customer switches tabs: tell the AI at once (with the address), and bring the pointer along.
chrome.tabs.onActivated.addListener(async ({ tabId, windowId }) => {
  const tab = await chrome.tabs.get(tabId).catch(() => null);
  tabEvent("activated", tab || { id: tabId, windowId });
  if (tabMark && tabMark.tabId === tabId && tabMark.action === "open") unmarkTab(true);   // they found it
  if (tab && !isOurPage(tab.url)) {
    deliver(tabId, { type: "record", on: recording });
    deliver(tabId, { type: "dom", on: !!(ws && ws.readyState === 1) });
  }
  if (!lastPoint || Date.now() - lastPoint.at > 120000) return;
  if (tab && !isOurPage(tab.url)) deliver(tabId, lastPoint);
});

chrome.tabs.onUpdated.addListener((tabId, info, tab) => {
  if (info.url) tabEvent("url", tab);                       // includes in-app (SPA) address changes
  else if (info.title) sendTabs();
  if (info.status === "complete" && tab.active && !isOurPage(tab.url)) {
    if (recording) deliver(tabId, { type: "record", on: true });
    if (ws && ws.readyState === 1) deliver(tabId, { type: "dom", on: true });
    if (tabMark && tabMark.tabId === tabId) deliver(tabId, { type: "tab_flash", on: true, label: tabMark.label });
  }
  if (info.status !== "complete" || !lastPoint || Date.now() - lastPoint.at > 120000) return;
  if (tab.active && !isOurPage(tab.url)) deliver(tabId, lastPoint);   // page navigated: re-point
});

let focusTimer = null;
chrome.windows.onFocusChanged.addListener((windowId) => {
  clearTimeout(focusTimer);                  // some systems report "no window" between two windows: wait a moment
  focusTimer = setTimeout(async () => {
    if (windowId !== chrome.windows.WINDOW_ID_NONE) {
      const w = await chrome.windows.get(windowId).catch(() => null);
      if (w && w.type !== "normal") return;  // the floating call box got focus: they're still on the same page
    }
    send({ type: "tab", kind: "focus", windowId }); sendTabs();
  }, 300);
});

// ---------------- pointing at a TAB: a red tab group in the tab strip ----------------

function tabMatches(tab, match) {
  const hay = norm((tab.title || "") + " " + (tab.url || ""));
  return String(match || "").split("|").some((alt) => norm(alt) && hay.includes(norm(alt)));
}

async function markTab(d) {
  await unmarkTab();
  let tab = null;
  if (d.tab_id) tab = await chrome.tabs.get(d.tab_id).catch(() => null);
  if (!tab && d.match) {
    const all = await chrome.tabs.query({});
    tab = all.find((t) => !isOurPage(t.url) && tabMatches(t, d.match)) || null;
  }
  if (!tab && d.action === "close") [tab] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  if (!tab) return;
  if (d.action === "open" && tab.active) return;            // already there
  const mark = { tabId: tab.id, groupId: null, prevGroup: tab.groupId, action: d.action, label: d.group, blink: null };
  try {
    mark.groupId = await chrome.tabs.group({ tabIds: [tab.id] });
    await chrome.tabGroups.update(mark.groupId, { color: "red", title: d.group || "👉", collapsed: false });
    let on = true;                           // blink red/orange so it catches the eye
    mark.blink = setInterval(() => {
      on = !on;
      chrome.tabGroups.update(mark.groupId, { color: on ? "red" : "orange" }).catch(() => clearInterval(mark.blink));
    }, 700);
  } catch (e) { /* the user may be dragging a tab; the title flash and the arrow still show it */ }
  tabMark = mark;
  deliver(tab.id, { type: "tab_flash", on: true, label: d.group });
  // On the page they're looking at: an arrow at the top edge, pointing up at the tab strip.
  const [active] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  if (active && !isOurPage(active.url)) {
    const count = (await chrome.tabs.query({ windowId: active.windowId })).length;
    deliver(active.id, { type: "top_arrow", text: d.hint || d.group, count,
                         index: tab.windowId === active.windowId ? tab.index : null });
  }
}

async function unmarkTab(found = false) {
  const m = tabMark;
  tabMark = null;
  if (!m) return;
  clearInterval(m.blink);
  try {
    if (m.prevGroup !== undefined && m.prevGroup !== -1) await chrome.tabs.group({ tabIds: [m.tabId], groupId: m.prevGroup });
    else await chrome.tabs.ungroup([m.tabId]);
  } catch { /* tab gone or group gone */ }
  deliver(m.tabId, { type: "tab_flash", on: false });
  sendToActive({ type: "top_arrow", off: true });
  if (found) deliver(m.tabId, { type: "feedback", ok: true });
}

// ---------------- from the content script ----------------

chrome.runtime.onMessage.addListener((msg, sender) => {
  if (!msg) return;
  if (msg.type === "dom" && msg.snap) { send({ type: "dom", snap: msg.snap }); return; }
  if (msg.type === "recorded" && recording) { send({ type: "recorded", action: msg.action }); return; }
  if (msg.type === "act" && msg.act) {
    send({ type: "act", ...msg.act, tabId: sender.tab && sender.tab.id });
    if (msg.act.pointed) lastPoint = null;   // done with that pointer; don't re-show it on tab switch
    return;
  }
  if (msg.type === "spot_drawn") { send({ type: "spot_drawn", id: msg.id, label: msg.label, rect: msg.rect }); return; }
  if (msg.type === "customer_click") { send({ type: "customer_click", label: msg.label, nav: !!msg.nav, url: msg.url }); return; }
  if (msg.type === "clicked") { send({ type: "clicked", target: msg.target }); lastPoint = null; }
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
  if (next && (!current || current.sid !== next.sid)) {
    lastPoint = null; lastMode = null; recording = false; unmarkTab(); connect(next);
  } else if (next && (current.key !== next.key || current.auth !== next.auth)) {
    connect(next);                       // same meeting, now with the key the public link needs
  }
});
wake();
