// Draws an animated trailing arrow on the real page, at the UI element the AI is talking about.
// Finds the element by its visible text in the page (exact), so the SaaS product needs no changes.
(() => {
  if (window.__implementaiPointer) return;
  window.__implementaiPointer = true;

  const compact = (s) => (s || "").toLowerCase().replace(/[^a-z0-9@.]/g, "");
  const SELECTOR = "button,a,[role=button],[role=tab],[role=menuitem],[role=link],label,input,textarea,select,h1,h2,h3,h4,th,td,li,span,p,div";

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

  function find(target) {
    const t = compact(target);
    if (!t) return null;
    const exact = [], contains = [];
    for (const el of candidates()) {
      if (el.closest("#implementai-pointer-host") || !visible(el)) continue;
      const c = compact(textOf(el));
      if (!c) continue;
      if (c === t) exact.push(el);
      else if (c.includes(t) && c.length <= t.length * 3) contains.push(el);
    }
    const area = (el) => { const r = el.getBoundingClientRect(); return r.width * r.height; };
    let el = exact.sort((a, b) => area(a) - area(b))[0] || contains.sort((a, b) => area(a) - area(b))[0] || null;
    if (el && el.tagName === "LABEL" && el.control) el = el.control;   // point at the box, not its label
    return el;
  }

  // ---- overlay (shadow DOM so the product's CSS can't touch it) ----
  const host = document.createElement("div");
  host.id = "implementai-pointer-host";
  host.style.cssText = "position:fixed;inset:0;pointer-events:none;z-index:2147483647;";
  const root = host.attachShadow({ mode: "open" });
  root.innerHTML = `
    <style>
      .arrow { position: fixed; left: 0; top: 0; width: 64px; height: 64px; opacity: 0;
               transition: transform .7s cubic-bezier(.2,.8,.2,1), opacity .3s; will-change: transform; }
      .arrow.ghost { transition-duration: .9s, .3s; }
      .arrow.ghost.g2 { transition-duration: 1.1s, .3s; }
      .arrow svg { width: 100%; height: 100%; filter: drop-shadow(0 3px 6px rgba(0,0,0,.35)); }
      .ring { position: fixed; border: 4px solid #ef4444; border-radius: 12px; opacity: 0; pointer-events: none;
              transition: opacity .3s; box-shadow: 0 0 0 4px rgba(239,68,68,.25); }
      .ring.on { opacity: 1; animation: pulse 1.2s ease-in-out infinite; }
      .label { position: fixed; background: #111827; color: #fff; font: 600 14px/1.3 -apple-system, system-ui, sans-serif;
               padding: 6px 10px; border-radius: 8px; opacity: 0; transition: opacity .3s; white-space: nowrap; }
      @keyframes pulse { 50% { box-shadow: 0 0 0 12px rgba(239,68,68,.0); transform: scale(1.03); } }
      @keyframes bob { 50% { translate: -6px -6px; } }
      .arrow.main.on svg { animation: bob .9s ease-in-out infinite; }
      @media (prefers-reduced-motion: reduce) { .arrow, .ring.on, .arrow.main.on svg { transition: none; animation: none; } }
    </style>`;
  const svg = `<svg viewBox="0 0 64 64"><path d="M6 6 L58 26 L36 32 L52 52 L46 58 L30 38 L24 58 Z"
      fill="#ef4444" stroke="#fff" stroke-width="3" stroke-linejoin="round"/></svg>`;
  const mk = (cls) => { const d = document.createElement("div"); d.className = cls; d.innerHTML = svg; root.appendChild(d); return d; };
  const ghosts = [mk("arrow ghost g2"), mk("arrow ghost")];
  ghosts[0].style.opacity = "0"; ghosts[1].style.opacity = "0";
  const arrow = mk("arrow main");
  const ring = document.createElement("div"); ring.className = "ring"; root.appendChild(ring);
  const label = document.createElement("div"); label.className = "label"; root.appendChild(label);
  document.documentElement.appendChild(host);

  let targetEl = null, fallbackBox = null, hideTimer = null, raf = null;
  let pos = { x: innerWidth - 80, y: innerHeight - 80 };   // arrows fly in from the bottom-right the first time

  function place() {
    let r;
    if (targetEl && targetEl.isConnected) r = targetEl.getBoundingClientRect();
    else if (fallbackBox) r = { left: fallbackBox[0] * innerWidth, top: fallbackBox[1] * innerHeight,
                                width: fallbackBox[2] * innerWidth, height: fallbackBox[3] * innerHeight };
    else return;
    const pad = 6;
    Object.assign(ring.style, { left: r.left - pad + "px", top: r.top - pad + "px", width: r.width + pad * 2 + "px", height: r.height + pad * 2 + "px" });
    // Arrow tip (top-left of the SVG) sits just below-right of the element's centre-left area.
    const x = Math.min(innerWidth - 70, r.left + Math.min(r.width * 0.6, r.width - 4));
    const y = Math.min(innerHeight - 70, r.top + r.height * 0.6);
    pos = { x, y };
    const t = `translate(${x}px, ${y}px)`;
    arrow.style.transform = t; ghosts.forEach((g) => (g.style.transform = t));
    label.style.left = Math.max(8, Math.min(innerWidth - 220, r.left)) + "px";
    label.style.top = Math.max(8, r.top - 40) + "px";
  }

  function loop() { place(); raf = requestAnimationFrame(loop); }

  const IS_TOP = window === window.top;
  let pending = null;   // { target, box, until, timer }

  // target may list alternative labels: "Create project|Create New" (consoles word things differently).
  function findAny(target) {
    for (const alt of String(target).split("|").map((x) => x.trim()).filter(Boolean)) {
      const el = find(alt);
      if (el) return [alt, el];
    }
    return null;
  }

  function show(target, box) {
    clearTimeout(hideTimer);
    if (pending) { clearInterval(pending.timer); pending = null; }
    const hit = findAny(target);
    if (hit) return draw(hit[0], hit[1], null);
    hide();   // don't leave the arrow on the previous target while we look for the new one
    console.info("[ImplementAI] point at", JSON.stringify(target), "not on this page yet, watching for it…");
    // The page may still be loading, or the customer hasn't opened that screen yet: keep looking.
    pending = { target, box, until: Date.now() + 20000 };
    pending.timer = setInterval(() => {
      const hit2 = findAny(pending.target);
      if (hit2) { clearInterval(pending.timer); pending = null; return draw(hit2[0], hit2[1], null); }
      if (Date.now() > pending.until) {
        const p = pending; clearInterval(p.timer); pending = null;
        // Last resort, top frame only: the spot where OCR saw the text on the shared screen.
        const first = String(p.target).split("|")[0].trim();
        if (IS_TOP && p.box) return draw(first, null, p.box);
        const t = compact(first);
        const near = candidates().map((x) => compact(textOf(x))).filter((c) => c && (c.includes(t.slice(0, 5)) || t.includes(c.slice(0, 5)))).slice(0, 8);
        console.info("[ImplementAI] gave up on", JSON.stringify(p.target), "- similar texts on page:", JSON.stringify(near));
      }
    }, 500);
  }

  function draw(target, el, box) {
    targetEl = el;
    fallbackBox = el ? null : box;
    console.info("[ImplementAI] point at", JSON.stringify(target), el ? "found" : "using screen position");
    if (targetEl) targetEl.scrollIntoView({ block: "center", behavior: "smooth", inline: "nearest" });
    // start from the previous position so the arrow (and its trail) travels to the new target
    const start = `translate(${pos.x}px, ${pos.y}px)`;
    [arrow, ...ghosts].forEach((a) => { a.style.transition = "none"; a.style.transform = start; });
    requestAnimationFrame(() => {
      [arrow, ...ghosts].forEach((a) => (a.style.transition = ""));
      arrow.style.opacity = "1"; ghosts[1].style.opacity = ".45"; ghosts[0].style.opacity = ".2";
      arrow.classList.add("on"); ring.classList.add("on");
      label.textContent = "Click here: " + target; label.style.opacity = "1";
      setTimeout(() => ghosts.forEach((g) => (g.style.opacity = "0")), 1200);   // trail fades after arriving
      cancelAnimationFrame(raf); loop();
    });
    hideTimer = setTimeout(hide, 15000);
  }

  function hide() {
    cancelAnimationFrame(raf);
    [arrow, ...ghosts].forEach((a) => (a.style.opacity = "0"));
    arrow.classList.remove("on"); ring.classList.remove("on"); label.style.opacity = "0";
    targetEl = null; fallbackBox = null;
  }

  // The customer clicked the thing we pointed at (or typed into it): done pointing.
  document.addEventListener("pointerdown", (e) => {
    if (targetEl && e.composedPath().includes(targetEl)) setTimeout(hide, 300);   // works inside shadow DOM too
  }, true);

  chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
    if (msg.type === "point") show(msg.target, msg.box);
    if (msg.type === "clear") { if (pending) { clearInterval(pending.timer); pending = null; } hide(); }
    reply({ ok: true });
  });
})();
