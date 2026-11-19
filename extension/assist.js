// Help before the ticket. On pages of products ImplementAI has a pack for, and only while no call is open, this
// watches for the moments a person looking over the customer's shoulder would step in:
//   dead    - the same button clicked 3 times in 20 s and the page doesn't change at all (or it's greyed out)
//   error   - an error message appears right after they do something, twice in 3 minutes
//   circles - they keep coming back to pages they've already seen (3 returns in 2 minutes): looking for something
// Then a small card asks "Stuck? I can help." Nothing leaves the browser until they click "Yes, help me", which opens
// a meeting where the AI already knows what it saw (backend: session/assist.py). "No thanks" keeps it quiet on this
// site for 10 minutes.
// It never sends events into a call (pointer.js does that while a call is on). On ImplementAI's own pages it only
// remembers which sites have a pack (same-origin GET /api/assist/sites) and, on the meeting page, says "a call is
// open" every 5 s so the card never shows during a call.
(() => {
  if (window.__implementaiAssist || window.top !== window) return;
  window.__implementaiAssist = true;

  const OURS = "http://localhost:5173";          // where ImplementAI runs (as in pair.js's match)
  const CALL_STALE_MS = 75000;                   // a meeting tab in the background may only tick once a minute
  const MUTE_MS = 10 * 60 * 1000;
  const DEAD_WAIT_MS = 1500, DEAD_N = 3, DEAD_WINDOW_MS = 20000;
  const ERR_AFTER_MS = 4000, ERR_N = 2, ERR_WINDOW_MS = 3 * 60 * 1000;
  const CIRCLE_N = 3, CIRCLE_WINDOW_MS = 2 * 60 * 1000;
  const ERR_TEXT = /(fail(?:ed|ure)?|error|invalid|not verified|denied|declined|rejected|unable to|could ?n[o']t|cannot|can't|went wrong|not allowed|expired|not found|try again)/i;
  const ERR_LOOK = /(error|alert|toast|danger|warn|notif|snack|message|invalid|fail|banner)/i;
  const store = chrome.storage.local;

  const isOurOrigin = location.origin === OURS;
  if (isOurOrigin && /^\/meet\//.test(location.pathname)) {
    // The meeting page: a call is open. The card stays away until this tab is gone.
    const beat = () => { try { store.set({ assistCall: Date.now() }); } catch {} };
    beat();
    setInterval(beat, 5000);
    window.addEventListener("pagehide", () => { try { store.set({ assistCall: 0 }); } catch {} });
    return;
  }
  let origin = OURS, sites = [], started = false;
  const maybeStart = () => { if (!started && site()) { started = true; start(); } };
  if (isOurOrigin) {
    fetch("/api/assist/sites", { credentials: "same-origin" })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (!d || !Array.isArray(d.sites)) return;
        sites = d.sites; origin = location.origin;
        store.set({ assist: { origin, sites, ts: Date.now() } });
        maybeStart();
      })
      .catch(() => {});
  }
  store.get(["assist"]).then(({ assist }) => {
    if (!sites.length && assist && Array.isArray(assist.sites)) { sites = assist.sites; origin = assist.origin || OURS; }
    maybeStart();
  }).catch(() => {});

  function site() {
    const href = location.href.toLowerCase(), host = location.host.toLowerCase();
    for (const s of sites) {
      const m = String(s.match || "").toLowerCase();
      if (!m) continue;
      if (s.same_origin) {
        if (location.origin === origin && (location.pathname === m || location.pathname.startsWith(m.replace(/\/$/, "") + "/"))) return s;
      } else if (host === m || host.endsWith("." + m) || href.includes("//" + m)) return s;
    }
    return null;
  }

  // ---------- what is on the page ----------
  const clean = (t, n) => { t = (t || "").replace(/\s+/g, " ").trim(); return t.length > n ? t.slice(0, n - 1) + "…" : t; };
  let card = null;                                // our own card's host element: never counted as a page change
  const mine = (node) => !!(card && node && (node === card || card.contains(node)));

  // The button/link/tab they clicked. Form fields don't count (opening a dropdown changes no text: not "stuck"), and
  // neither does empty space. Apps that make buttons out of plain divs are caught by their pointer cursor.
  function control(el) {
    if (!(el instanceof Element)) return null;
    if (el.closest('select, textarea, option, [contenteditable=""], [contenteditable="true"], input:not([type="submit"]):not([type="button"])')) return null;
    const c = el.closest('button, a[href], [role="button"], [role="tab"], [role="menuitem"], [role="link"], input[type="submit"], input[type="button"], summary');
    if (c) return c;
    for (let x = el, i = 0; x && x !== document.body && i < 4; x = x.parentElement, i++) {
      try { if (getComputedStyle(x).cursor === "pointer") return x; } catch {}
    }
    return null;
  }
  function labelOf(el) {
    if (!el) return "";
    return clean(el.getAttribute("aria-label") || el.innerText || el.value || el.getAttribute("title") || el.getAttribute("alt") || "", 60);
  }
  function isDisabled(el) {
    return !!(el && (el.disabled || el.getAttribute("aria-disabled") === "true" || /\bdisabled\b/i.test(el.className || "")));
  }
  function pageText() { try { return document.body ? document.body.innerText : ""; } catch { return ""; } }
  function sig(t) { let h = 0; for (let i = 0; i < t.length; i++) h = (h * 31 + t.charCodeAt(i)) | 0; return t.length + ":" + h; }
  function pageName() {
    const h = [...document.querySelectorAll('h1, [role="tab"][aria-selected="true"], h2')]
      .find((e) => e.offsetParent !== null && clean(e.innerText, 40));
    return clean((h && h.innerText) || document.title || location.pathname, 40);
  }
  const visible = (el) => !!(el && el.getClientRects && el.getClientRects().length);

  // ---------- the three signs ----------
  let lastAction = null;                          // {label, at}
  const clicks = [];                              // labels, for context
  const dead = new Map();                         // label -> [times]
  const errors = [];                              // {text, label, at}
  const visits = [];                              // {key, name, at}
  let returns = [];                               // times they came back to a page already seen

  function start() {
    document.addEventListener("click", onClick, true);
    document.addEventListener("submit", (e) => {           // Enter in a form (a click on its button already counted)
      if (!lastAction || Date.now() - lastAction.at > 500) act(labelOf(e.target.querySelector('[type="submit"], button')) || "the form");
    }, true);
    new MutationObserver(onMutations).observe(document.documentElement, { childList: true, subtree: true, characterData: true });
    let href = location.href;
    visit();
    setInterval(() => { if (location.href !== href) { href = location.href; setTimeout(visit, 800); } }, 700);
  }

  function act(label) {
    lastAction = { label, at: Date.now() };
    if (label) { clicks.push(label); if (clicks.length > 8) clicks.shift(); }
  }

  function onClick(e) {
    if (!e.isTrusted || mine(e.target)) return;
    const el = control(e.target);
    if (!el) return;
    const label = labelOf(el);
    act(label);
    if (!label) return;
    const before = sig(pageText()), url = location.href, disabled = isDisabled(el);
    setTimeout(() => {
      if (location.href !== url || sig(pageText()) !== before) return;     // something happened: not stuck
      const now = Date.now();
      const times = (dead.get(label) || []).filter((t) => now - t < DEAD_WINDOW_MS);
      times.push(now);
      dead.set(label, times);
      if (times.length >= DEAD_N) { dead.delete(label); offer("dead", { label, count: times.length, disabled }); }
    }, DEAD_WAIT_MS);
  }

  function errorIn(node) {
    const el = node.nodeType === 3 ? node.parentElement : node;
    if (!(el instanceof Element) || mine(el) || !visible(el)) return "";
    const text = clean(el.innerText || el.textContent || "", 160);
    if (!text || text.length < 4 || !ERR_TEXT.test(text)) return "";
    const looks = el.closest('[role="alert"], [role="status"], [aria-live], [role="alertdialog"]') ||
      [el, el.parentElement].some((x) => x && ERR_LOOK.test(String(x.className || "")));
    return looks || text.length <= 120 ? text : "";
  }

  // The words to quote: the page's own error message (a toast/alert) if one is showing, else what just appeared (a
  // table row saying "Failed ..."). A toast re-shown with the same words changes nothing in the page, so the second
  // failure is often seen through the row: still quote the toast.
  function alertText(fallback) {
    for (const sel of ['[role="alert"], [role="alertdialog"], [role="status"], [aria-live]',
                       '[class*="toast" i], [class*="snack" i], [class*="alert" i], [class*="error" i], [class*="notif" i]']) {
      for (const el of document.querySelectorAll(sel)) {
        if (mine(el) || !visible(el)) continue;
        const t = clean(el.innerText, 160);
        if (t.length >= 4 && ERR_TEXT.test(t)) return t;
      }
    }
    return fallback;
  }

  function onMutations(list) {
    if (!lastAction || Date.now() - lastAction.at > ERR_AFTER_MS) return;
    for (const m of list) {
      const nodes = m.type === "characterData" ? [m.target] : [...m.addedNodes];
      for (const n of nodes) {
        const text = errorIn(n);
        if (!text) continue;
        const now = Date.now(), action = lastAction;
        lastAction = null;                        // one error per thing they did
        errors.push({ text: alertText(text), label: action.label, at: now });
        while (errors.length && now - errors[0].at > ERR_WINDOW_MS) errors.shift();
        if (errors.length >= ERR_N) {
          const last = errors[errors.length - 1];
          offer("error", { error: last.text, label: last.label, count: errors.length });
          errors.length = 0;
        }
        return;
      }
    }
  }

  function visit() {
    const key = location.origin + location.pathname + location.search;
    const now = Date.now();
    const prev = visits[visits.length - 1];
    if (prev && prev.key === key) return;
    if (visits.some((v) => v.key === key && now - v.at < CIRCLE_WINDOW_MS)) returns.push(now);
    visits.push({ key, name: pageName(), at: now });
    if (visits.length > 20) visits.shift();
    returns = returns.filter((t) => now - t < CIRCLE_WINDOW_MS);
    const names = [...new Set(visits.filter((v) => now - v.at < CIRCLE_WINDOW_MS).map((v) => v.name))];
    if (returns.length >= CIRCLE_N && names.length >= 2) {
      returns = [];
      offer("circles", { pages: names.slice(-4), count: CIRCLE_N });
    }
  }

  // ---------- the card ----------
  const HI = (navigator.languages || [navigator.language || ""]).some((l) => /^hi\b/i.test(l));
  const T = HI ? {
    title: "अटक गए? मैं मदद करूँ?", yes: "हाँ, मदद कीजिए", no: "अभी नहीं",
    dead: (d) => d.disabled ? `“${d.label}” अभी बंद (greyed out) है।` : `“${d.label}” पर ${d.count} बार क्लिक किया, कुछ नहीं हुआ।`,
    error: (d) => `ये error ${d.count} बार आया: “${d.error}”`,
    circles: () => "कुछ ढूँढ रहे हैं? आप उन्हीं pages पर बार-बार लौट रहे हैं।",
    opening: "आपकी help call खुल रही है… AI को पहले से पता है क्या हुआ।", foot: "ImplementAI · AI support engineer, voice call",
  } : {
    title: "Stuck? I can help.", yes: "Yes, help me", no: "No thanks",
    dead: (d) => d.disabled ? `“${d.label}” is greyed out.` : `“${d.label}” isn't doing anything (${d.count} clicks).`,
    error: (d) => `This error came up ${d.count} times: “${d.error}”`,
    circles: () => "Looking for something? You keep coming back to the same pages.",
    opening: "Opening your help call… the AI already knows what happened.", foot: "ImplementAI · AI support engineer, voice call",
  };

  let shownAt = 0;
  async function offer(kind, data) {
    if (card || Date.now() - shownAt < 2 * 60 * 1000) return;
    let st = {};
    try { st = await store.get(["assistCall", "assistMute"]); } catch { return; }
    if (st.assistCall && Date.now() - st.assistCall < CALL_STALE_MS) return;          // a call is open
    const mute = (st.assistMute || {})[location.host];
    if (mute && Date.now() < mute) return;
    shownAt = Date.now();
    show(kind, data);
  }

  function show(kind, data) {
    card = document.createElement("implementai-assist");
    card.style.cssText = "all: initial; position: fixed; right: 24px; bottom: 96px; z-index: 2147483647;";
    const root = card.attachShadow({ mode: "open" });
    root.innerHTML = `
      <style>
        .c { font: 15px/1.4 -apple-system, "Segoe UI", Roboto, "Noto Sans", sans-serif; width: 320px; background: #fff;
             color: #111827; border-radius: 16px; box-shadow: 0 12px 40px rgba(0,0,0,.25), 0 0 0 1px rgba(0,0,0,.06);
             padding: 16px 16px 12px; animation: in .35s cubic-bezier(.2,.9,.3,1.2); }
        @keyframes in { from { transform: translateY(16px) scale(.96); opacity: 0 } to { transform: none; opacity: 1 } }
        .top { display: flex; align-items: center; gap: 10px; }
        .dot { width: 36px; height: 36px; border-radius: 50%; background: linear-gradient(135deg,#6366f1,#ec4899);
               display: grid; place-items: center; color: #fff; font-size: 18px; flex: none; position: relative; }
        .dot::after { content: ""; position: absolute; inset: -4px; border-radius: 50%; border: 2px solid #ec4899;
                      animation: ring 1.6s ease-out infinite; }
        @keyframes ring { from { opacity: .8; transform: scale(.9) } to { opacity: 0; transform: scale(1.35) } }
        .t { font-weight: 700; font-size: 16px; flex: 1; }
        .x { border: 0; background: none; font-size: 20px; color: #6b7280; cursor: pointer; padding: 0 4px; }
        .d { margin: 10px 0 12px; color: #374151; word-break: break-word; }
        .b { display: flex; gap: 8px; }
        button.y { flex: 1; border: 0; border-radius: 10px; padding: 10px 12px; font: inherit; font-weight: 700;
                   background: #4f46e5; color: #fff; cursor: pointer; }
        button.y:hover { background: #4338ca; }
        button.n { border: 0; border-radius: 10px; padding: 10px 12px; font: inherit; background: #f3f4f6;
                   color: #374151; cursor: pointer; }
        .f { margin-top: 10px; font-size: 12px; color: #9ca3af; }
      </style>
      <div class="c" role="dialog" aria-label="ImplementAI help">
        <div class="top"><div class="dot">👋</div><div class="t"></div><button class="x" aria-label="Close">×</button></div>
        <div class="d"></div>
        <div class="b"><button class="y"></button><button class="n"></button></div>
        <div class="f"></div>
      </div>`;
    root.querySelector(".t").textContent = T.title;
    root.querySelector(".d").textContent = T[kind](data);
    root.querySelector(".y").textContent = T.yes;
    root.querySelector(".n").textContent = T.no;
    root.querySelector(".f").textContent = T.foot;
    root.querySelector(".y").addEventListener("click", () => yes(kind, data, root));
    root.querySelector(".n").addEventListener("click", () => no());
    root.querySelector(".x").addEventListener("click", () => no());
    document.documentElement.appendChild(card);
    setTimeout(() => { if (card && !card.dataset.opening) hide(); }, 30000);
  }

  function hide() { if (card) { card.remove(); card = null; } }

  function no() {
    store.get(["assistMute"]).then(({ assistMute }) => {
      store.set({ assistMute: { ...(assistMute || {}), [location.host]: Date.now() + MUTE_MS } });
    }).catch(() => {});
    hide();
  }

  function yes(kind, data, root) {
    const q = new URLSearchParams({
      kind, url: location.href, title: pageName(), count: String(data.count || 2),
      n: Math.random().toString(36).slice(2) + Date.now().toString(36),
    });
    if (data.label) q.set("label", data.label);
    if (data.error) q.set("error", data.error);
    if (data.disabled) q.set("disabled", "true");
    if (data.pages) q.set("pages", data.pages.join("|"));
    if (clicks.length) q.set("clicks", clicks.slice(-6).join("|"));
    if (HI) q.set("lang", "hi");                 // the card spoke Hindi: so does the AI, from its first word
    window.open(origin + "/api/assist/start?" + q.toString(), "_blank");
    try { store.set({ assistCall: Date.now() }); } catch {}
    card.dataset.opening = "1";
    root.querySelector(".d").textContent = T.opening;
    root.querySelector(".b").remove();
    setTimeout(hide, 6000);
  }
})();
