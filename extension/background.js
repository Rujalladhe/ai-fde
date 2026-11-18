// Holds one WebSocket to the ImplementAI session and relays "point here" messages to the tab the customer is using.
let ws = null;
let current = null;

function badge(text, color) {
  chrome.action.setBadgeText({ text });
  if (color) chrome.action.setBadgeBackgroundColor({ color });
}

function connect(session) {
  if (ws) { try { ws.close(); } catch {} }
  current = session;
  if (!session) { badge(""); return; }
  const url = session.origin.replace(/^http/, "ws") + "/ws/sessions/" + session.sid;
  ws = new WebSocket(url);
  ws.onopen = () => badge("ON", "#16a34a");
  ws.onclose = () => {
    badge("…", "#d97706");
    if (current && current.sid === session.sid) setTimeout(() => connect(current), 2000);
  };
  ws.onmessage = async (msg) => {
    let data;
    try { data = JSON.parse(msg.data); } catch { return; }
    if (data.event === "point") return send({ type: "point", ...data.data });
    if (data.event === "state" && data.data && data.data.mode === "done") return send({ type: "clear" });
  };
}

async function send(message) {
  // The customer's product tab is the active tab of their window (the meeting tab sits in the background).
  const tabs = await chrome.tabs.query({ active: true });
  for (const t of tabs) {
    if (!t.id || (t.url || "").includes("/meet/") || (t.url || "").includes("/agent/")) continue;
    chrome.tabs.sendMessage(t.id, message).catch(() => {});
  }
}

chrome.storage.local.get("session").then(({ session }) => session && connect(session));
chrome.storage.onChanged.addListener((changes) => {
  if (changes.session) connect(changes.session.newValue);
});
