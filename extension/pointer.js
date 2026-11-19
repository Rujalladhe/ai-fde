// Draws a pulsing border on the real page around the UI element the AI is talking about.
// Shown only when the customer asks ("where is it?"). No arrow, no hover text.
// Finds the element by its visible text in the page, so the SaaS product needs no changes.
// When the customer clicks it, tells the AI (which says thanks and moves forward).
(() => {
  if (window.__implementaiPointer) return;
  window.__implementaiPointer = true;

  const compact = (s) => (s || "").toLowerCase().replace(/[^a-z0-9@.]/g, "");
  const SELECTOR = "button,a,[role=button],[role=tab],[role=menuitem],[role=link],[role=option],[role=switch],[role=checkbox]," +
                   "label,input,textarea,select,summary,h1,h2,h3,h4,th,td,li,span,p,div,dt,dd";
  const INTERACTIVE = "a,button,[role=button],[role=tab],[role=menuitem],[role=link],[role=option],[role=switch]," +
                      "[role=checkbox],input,select,textarea,summary,label,[tabindex]:not([tabindex='-1'])";

  function visible(el) {
    const r = el.getBoundingClientRect();
    if (r.width < 4 || r.height < 4) return false;
    const cs = getComputedStyle(el);
    return cs.visibility !== "hidden" && cs.display !== "none" && +cs.opacity > 0.05;
  }

  function textOf(el) {
    if (el.matches("input,textarea,select")) return el.value || el.placeholder || el.getAttribute("aria-label") || "";
    return el.getAttribute("aria-label") || el.innerText || "";
  }

  // Cheap text (no layout) used to skip most elements before the expensive checks.
  function quickText(el) {
    if (el.matches("input,textarea,select")) return (el.value || "") + " " + (el.placeholder || "") + " " + (el.getAttribute("aria-label") || "");
    return (el.getAttribute("aria-label") || "") + " " + (el.textContent || "");
  }

  // All candidate elements, including inside open shadow roots (web-component UIs).
  function candidates() {
    const out = [];
    const walk = (root) => {
      for (const el of root.querySelectorAll("*")) {
        if (el.matches(SELECTOR)) out.push(el);
        if (el.shadowRoot && el.id !== "implementai-pointer-host") walk(el.shadowRoot);
      }
    };
    walk(document);
    return out;
  }

  const area = (el) => { const r = el.getBoundingClientRect(); return r.width * r.height; };
  const inView = (el) => { const r = el.getBoundingClientRect(); return r.bottom > 0 && r.right > 0 && r.top < innerHeight && r.left < innerWidth; };

  // The thing to put the border on: the clickable element around the text (a link/button/tab), if it's not huge.
  function clickable(el) {
    if (el.tagName === "LABEL" && el.control) return el.control;
    const c = el.closest(INTERACTIVE);
    if (c && c !== el && area(c) <= Math.max(area(el) * 8, 60000)) return c.tagName === "LABEL" && c.control ? c.control : c;
    return el;
  }

  function find(target) {
    const t = compact(target);
    if (!t) return null;
    const scored = [];
    for (const el of candidates()) {
      if (el.closest("#implementai-pointer-host")) continue;
      if (!compact(quickText(el)).includes(t)) continue;          // fast reject (no layout)
      if (!visible(el)) continue;
      const c = compact(textOf(el));
      if (!c) continue;
      let score;
      if (c === t) score = 3;
      else if (c.includes(t) && c.length <= t.length * 3) score = 1;
      else continue;
      const box = clickable(el);
      if (box.matches(INTERACTIVE)) score += 2;                  // prefer things you can actually click
      if (inView(box)) score += 1;
      scored.push({ box, score, area: area(box) });
    }
    scored.sort((a, b) => b.score - a.score || a.area - b.area);
    return scored.length ? scored[0].box : null;
  }

  // target may list alternative labels: "Create project|Create New" (consoles word things differently).
  function findAny(target) {
    for (const alt of String(target).split("|").map((x) => x.trim()).filter(Boolean)) {
      const el = find(alt);
      if (el) return [alt, el];
    }
    return null;
  }

  // ---- overlay: just a pulsing border (shadow DOM so the product's CSS can't touch it) ----
  const host = document.createElement("div");
  host.id = "implementai-pointer-host";
  host.style.cssText = "position:fixed;inset:0;pointer-events:none;z-index:2147483647;";
  const root = host.attachShadow({ mode: "open" });
  root.innerHTML = `
    <style>
      .ring { position: fixed; border: 3px solid #ef4444; border-radius: 10px; opacity: 0; pointer-events: none;
              box-shadow: 0 0 0 3px rgba(239,68,68,.25); transition: opacity .2s; }
      .ring.on { opacity: 1; animation: pulse 1.2s ease-in-out infinite; }
      @keyframes pulse { 50% { box-shadow: 0 0 0 10px rgba(239,68,68,0); } }
      @media (prefers-reduced-motion: reduce) { .ring.on { animation: none; } }
    </style>`;
  const ring = document.createElement("div"); ring.className = "ring"; root.appendChild(ring);
  // Some apps rebuild the whole page as they load (React/Next hydrating <html>, e.g. Agora Console) and drop nodes they
  // didn't render, our border layer included. Put it back whenever it's needed, and whenever it goes missing.
  const attach = () => { if (!host.isConnected) (document.body || document.documentElement).appendChild(host); };
  attach();
  new MutationObserver(() => { if (!host.isConnected) attach(); })
    .observe(document.documentElement, { childList: true, subtree: false });
  document.addEventListener("DOMContentLoaded", attach);
  addEventListener("load", attach);
  setInterval(attach, 1000);          // cheap: a single isConnected check

  let targetEl = null, targetLabel = "", fallbackBox = null, hideTimer = null, raf = null;
  const IS_TOP = window === window.top;
  let pending = null;   // { target, box, until, timer }

  function place() {
    let r;
    if (targetEl && targetEl.isConnected) r = targetEl.getBoundingClientRect();
    else if (fallbackBox) r = { left: fallbackBox[0] * innerWidth, top: fallbackBox[1] * innerHeight,
                                width: fallbackBox[2] * innerWidth, height: fallbackBox[3] * innerHeight };
    else return;
    const pad = 5;
    Object.assign(ring.style, { left: r.left - pad + "px", top: r.top - pad + "px",
                                width: r.width + pad * 2 + "px", height: r.height + pad * 2 + "px" });
  }
  function loop() { place(); raf = requestAnimationFrame(loop); }

  function show(target, box) {
    clearTimeout(hideTimer);
    if (pending) { clearInterval(pending.timer); pending = null; }
    const hit = findAny(target);
    if (hit) return draw(hit[0], hit[1], null);
    hide();
    console.info("[ImplementAI] highlight", JSON.stringify(target), "not on this page yet, watching for it…");
    // The page may still be loading, or the customer hasn't opened that screen yet: keep looking.
    pending = { target, box, until: Date.now() + 20000 };
    pending.timer = setInterval(() => {
      const hit2 = findAny(pending.target);
      if (hit2) { clearInterval(pending.timer); pending = null; return draw(hit2[0], hit2[1], null); }
      if (Date.now() > pending.until) {
        const p = pending; clearInterval(p.timer); pending = null;
        const first = String(p.target).split("|")[0].trim();
        if (IS_TOP && p.box) return draw(first, null, p.box);   // last resort: where OCR saw it on the shared screen
        const t = compact(first);
        const near = candidates().map((x) => compact(quickText(x))).filter((c) => c && c.length < 60 &&
          (c.includes(t.slice(0, 5)) || t.includes(c.slice(0, 5)))).slice(0, 8);
        console.info("[ImplementAI] gave up on", JSON.stringify(p.target), "- similar texts on page:", JSON.stringify(near));
      }
    }, 500);
  }

  function draw(label, el, box) {
    attach();
    targetEl = el; targetLabel = label;
    fallbackBox = el ? null : box;
    console.info("[ImplementAI] highlight", JSON.stringify(label), el ? "found" : "using screen position");
    if (targetEl && !inView(targetEl)) targetEl.scrollIntoView({ block: "center", behavior: "smooth", inline: "nearest" });
    ring.classList.add("on");
    cancelAnimationFrame(raf); loop();
    hideTimer = setTimeout(hide, 20000);
  }

  function hide() {
    cancelAnimationFrame(raf);
    ring.classList.remove("on");
    targetEl = null; fallbackBox = null;
  }

  // ---- Teach mode: record what the expert clicks and types, so the AI can learn the task ----
  let recording = false;
  const badgeEl = document.createElement("div");
  badgeEl.className = "rec";
  badgeEl.textContent = "● AI is learning: recording clicks";
  root.appendChild(badgeEl);
  const recStyle = document.createElement("style");
  recStyle.textContent = `.rec { position: fixed; bottom: 12px; left: 12px; background: #dc2626; color: #fff; font: 600 12px/1 system-ui, sans-serif;
    padding: 7px 10px; border-radius: 99px; display: none; box-shadow: 0 2px 8px rgba(0,0,0,.25); }
    .rec.on { display: block; } .rec.flash { background: #16a34a; }`;
  root.appendChild(recStyle);

  const clean = (s) => (s || "").replace(/\s+/g, " ").trim().slice(0, 120);
  function fieldLabel(el) {
    if (el.id) { const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`); if (l) return clean(l.innerText); }
    const wrap = el.closest("label"); if (wrap) return clean(wrap.innerText.replace(el.value || "", ""));
    return clean(el.getAttribute("aria-label") || el.placeholder || el.name || "");
  }
  function send(action) {
    if (!IS_TOP && !recording) return;
    chrome.runtime.sendMessage({ type: "recorded", action: { ...action, url: location.href } }).catch(() => {});
    badgeEl.classList.add("flash"); setTimeout(() => badgeEl.classList.remove("flash"), 400);
  }
  document.addEventListener("pointerdown", (e) => {
    if (!recording || e.button !== 0) return;
    const el = e.composedPath().find((n) => n instanceof Element && !n.closest?.("#implementai-pointer-host"));
    if (!el) return;
    const target = clickable(el);
    if (target.matches("input:not([type=button]):not([type=submit]):not([type=checkbox]):not([type=radio]),textarea,select")) return; // recorded on change
    const label = clean(target.matches("input") ? (target.value || fieldLabel(target)) : (target.getAttribute("aria-label") || target.innerText || target.title));
    if (label) send({ kind: "click", label: label.split(" · ")[0] });
  }, true);
  document.addEventListener("change", (e) => {
    if (!recording) return;
    const el = e.target;
    if (!(el instanceof Element) || !el.matches("input,textarea,select")) return;
    if (el.matches("[type=checkbox],[type=radio]")) return send({ kind: "click", label: fieldLabel(el) });
    const secret = el.matches("[type=password]") || /password|secret|token|key/i.test(el.name || "");
    const value = secret ? "(hidden)" : el.matches("select") ? clean(el.selectedOptions[0]?.text) : clean(el.value);
    send({ kind: "input", label: fieldLabel(el), field: fieldLabel(el), value });
  }, true);

  // ---- Page reading: the page's real text, positions and states, so the AI doesn't have to OCR the screen ----
  // Sent (debounced) when the page changes, scrolls or comes to the front, only while a meeting is connected.
  let domOn = false, snapTimer = null, lastSnap = "", lastSent = 0;
  const RED = (c) => { const m = /rgba?\((\d+), (\d+), (\d+)/.exec(c || ""); return !!m && +m[1] > 150 && +m[2] < 120 && +m[3] < 120 && +m[1] - Math.max(+m[2], +m[3]) > 50; };
  function roots() {
    const out = [document];
    for (const el of document.querySelectorAll("*")) if (el.shadowRoot && el.id !== "implementai-pointer-host") out.push(el.shadowRoot);
    return out;
  }
  function stateOf(el) {
    const a = el.closest ? el.closest(INTERACTIVE) : null;
    const o = {};
    if (a) {
      if (a.disabled || a.getAttribute("aria-disabled") === "true") o.d = 1;
      if (a.matches("[type=checkbox],[type=radio],[role=switch],[role=checkbox]"))
        o.c = (a.checked || a.getAttribute("aria-checked") === "true") ? 1 : 0;
      o.k = a.getAttribute("role") || a.tagName.toLowerCase();
    }
    const h = el.closest ? el.closest("h1,h2,h3") : null;
    if (h) o.h = +h.tagName[1];
    return o;
  }
  function snapshot() {
    const vh = innerHeight, items = [];
    const push = (text, r, extra) => {
      text = (text || "").replace(/\s+/g, " ").trim();
      if (!text || r.width < 2 || r.height < 2 || items.length > 700) return;
      const it = { t: text.slice(0, 200), b: [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)], ...extra };
      if (r.bottom < 0) it.o = "above"; else if (r.top > vh) it.o = "below";
      items.push(it);
    };
    for (const root of roots()) {
      const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
      const parents = new Set();
      for (let n = walker.nextNode(); n; n = walker.nextNode()) {
        const p = n.parentElement;
        if (!p || parents.has(p) || !n.textContent.trim() || p.closest("#implementai-pointer-host,script,style,noscript")) continue;
        parents.add(p);
        const cs = getComputedStyle(p);
        if (cs.visibility === "hidden" || cs.display === "none" || +cs.opacity < 0.05) continue;
        const own = [...p.childNodes].filter((c) => c.nodeType === 3).map((c) => c.textContent).join(" ");
        const range = document.createRange(); range.selectNodeContents(n);
        const r = range.getBoundingClientRect();
        push(own, r, { ...stateOf(p), ...(RED(cs.color) || RED(cs.backgroundColor) ? { r: 1 } : {}) });
      }
      for (const el of root.querySelectorAll("input:not([type=hidden]),textarea,select")) {
        const r = el.getBoundingClientRect();
        const secret = el.matches("[type=password]") || /password|secret|token|api.?key/i.test(el.name || el.id || "");
        const value = secret ? (el.value ? "[hidden]" : "") : el.matches("select") ? (el.selectedOptions[0]?.text || "") : (el.value || "");
        push(value || el.placeholder || "", r, { ...stateOf(el), f: fieldLabel(el) || undefined, v: value ? 1 : 0, req: el.required ? 1 : undefined });
      }
    }
    return { url: location.href, title: document.title, vw: innerWidth, vh, dpr: devicePixelRatio,
             sy: Math.round(scrollY), dh: document.documentElement.scrollHeight, items };
  }
  function sendSnapshot() {
    snapTimer = null;
    if (!domOn || !IS_TOP || document.visibilityState !== "visible") return;
    const snap = snapshot();
    const key = snap.sy + "|" + snap.items.map((i) => i.t + i.b.join(",") + (i.d || "") + (i.c ?? "")).join("|");
    if (key === lastSnap && Date.now() - lastSent < 5000) return;
    lastSnap = key; lastSent = Date.now();
    chrome.runtime.sendMessage({ type: "dom", snap }).catch(() => {});
  }
  const scheduleSnap = (ms = 120) => { if (domOn && !snapTimer) snapTimer = setTimeout(sendSnapshot, ms); };
  new MutationObserver(() => scheduleSnap()).observe(document.documentElement, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ["disabled", "aria-disabled", "aria-checked", "class", "style", "value"] });
  addEventListener("scroll", () => scheduleSnap(200), { passive: true, capture: true });
  addEventListener("resize", () => scheduleSnap(300));
  addEventListener("input", () => scheduleSnap(300), true);
  document.addEventListener("visibilitychange", () => scheduleSnap(50));
  addEventListener("focus", () => scheduleSnap(50));
  setInterval(() => scheduleSnap(0), 5000);

  // The customer clicked the highlighted element: tell the AI (it thanks them and moves on), then remove the border.
  document.addEventListener("pointerdown", (e) => {
    if (targetEl && e.composedPath().includes(targetEl)) {
      chrome.runtime.sendMessage({ type: "clicked", target: targetLabel }).catch(() => {});
      setTimeout(hide, 250);
      return;
    }
    // Any other click during a help call: the AI says at once "Yes, that one" or "Not that one" (it only reacts to
    // navigation: links, tabs, menu items; clicks in fields and dropdowns are just working).
    if (!domOn || recording || !IS_TOP || e.button !== 0) return;
    const el = e.composedPath().find((n) => n instanceof Element && !n.closest?.("#implementai-pointer-host"));
    if (!el) return;
    const target = clickable(el);
    if (target.matches("input,textarea,select,[role=combobox],[role=option],[role=listbox]")) return;
    const nav = !!target.closest("a,[role=link],[role=tab],[role=menuitem],[role=treeitem],nav,aside,[role=navigation]");
    const label = clean(target.getAttribute("aria-label") || target.innerText || target.title);
    if (label) chrome.runtime.sendMessage({ type: "customer_click", label, nav, url: location.href }).catch(() => {});
  }, true);

  chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
    if (msg.type === "point") show(msg.target, msg.box);
    if (msg.type === "clear") { if (pending) { clearInterval(pending.timer); pending = null; } hide(); }
    if (msg.type === "record") { recording = !!msg.on; badgeEl.classList.toggle("on", recording && IS_TOP); }
    if (msg.type === "dom") { const was = domOn; domOn = !!msg.on; if (domOn && !was) { lastSnap = ""; scheduleSnap(50); } }
    reply({ ok: true });
  });
})();
