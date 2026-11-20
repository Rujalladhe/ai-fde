// The AI's pointer and eyes on the customer's real page (any website; the SaaS product needs no changes).
// - Draws every instruction as it's said: dimmed page, red circle, bouncing arrow, "Click here" / "Step 2 of 6".
//   Finds the element by its visible text, follows it as the page scrolls or re-renders.
// - Tells the AI what the customer does: clicks (and whether it was the one we pointed at), typing (once they
//   pause; secrets never leave the page), dropdowns and switches, popups, the mouse resting on the right button.
// - Reads the page (text, positions, states) so the AI doesn't have to OCR the screen.
// - Shows a green tick / red cross, an arrow up at the tab strip, and flashes a tab's title, when the AI says so.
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
    if (el.checkVisibility && !el.checkVisibility({ opacityProperty: true, visibilityProperty: true })) return false;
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

  // ImplementAI's own pages (the meeting, the specialist view) are never read, pointed at or reported. The app can
  // move from Home to /meet/… without a reload, so this is checked at the moment, against the paired app's origin.
  let ourOrigin = "";
  try { chrome.storage.local.get("session").then(({ session }) => { ourOrigin = (session && session.origin) || ""; }); } catch {}
  // The floating call box (a Picture-in-Picture window of the meeting) is about:blank: never read, pointed at or
  // reported either (seen live, bf5ec77d: the arrow was drawn in it, and it counted as "the tab in front").
  const ours = () => location.protocol === "about:" || document.title === "ImplementAI call" ||
    !!document.body?.classList.contains("cb-body") ||
    (location.origin === ourOrigin && /^\/(meet|agent|teach|expert|oncall)(\/|$)/.test(location.pathname));

  // Open popups (modals, drawers, dialogs), topmost last. Things behind a modal can't be clicked, so the pointer
  // goes to the one in the popup (Playwright's "receives events" idea, plus a preference for the open dialog).
  const DIALOGS = "dialog[open],[role=dialog],[role=alertdialog],[aria-modal=true]";
  function openDialogs() {
    return [...document.querySelectorAll(DIALOGS)].filter((d) => visible(d) && !d.closest("#implementai-pointer-host"));
  }
  // Is `el` the thing a click at its centre would reach (not covered by a popup, a backdrop or a sticky bar)?
  // Playwright's "receives events" rule: the element hit must be the target or inside it. (Not an ancestor: behind a
  // modal that turns off pointer events on the page, the hit is <html>, which merely contains the target.)
  function hittable(el) {
    if (el.closest("[inert]")) return false;
    const r = (el.getClientRects()[0]) || el.getBoundingClientRect();
    if (r.bottom < 0 || r.top > innerHeight || r.right < 0 || r.left > innerWidth) return null;   // off screen: unknown
    const x = Math.min(Math.max(r.left + r.width / 2, 1), innerWidth - 2);
    const y = Math.min(Math.max(r.top + Math.min(r.height / 2, 20), 1), innerHeight - 2);
    let hit = document.elementFromPoint(x, y);
    while (hit && hit.shadowRoot && hit !== el) {           // look inside web components
      const inner = hit.shadowRoot.elementFromPoint(x, y);
      if (!inner || inner === hit) break;
      hit = inner;
    }
    for (let n = hit; n; n = n.assignedSlot || n.parentElement || (n.getRootNode() && n.getRootNode().host)) {
      if (n === el) return true;                        // climbed from the hit up to the target
    }
    return false;
  }
  // Hidden from assistive tech while a modal is open = the page behind it (modal libraries mark it so).
  const behindModal = (el) => !!el.closest("[aria-hidden=true]") && !!document.querySelector("[aria-modal=true],dialog:modal");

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
    const dialogs = openDialogs();
    const top = dialogs[dialogs.length - 1] || null;
    const modal = dialogs.some((d) => d.matches("dialog:modal,[aria-modal=true]"));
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
      if (top && top.contains(box)) score += 4;                  // the popup that just opened is where they are
      else if (modal || behindModal(box)) score -= 8;            // behind a modal: can't be clicked
      const hit = hittable(box);
      if (hit === true) score += 2;
      else if (hit === false) score -= 6;                        // covered by something else right now
      scored.push({ box, score, area: area(box) });
    }
    scored.sort((a, b) => b.score - a.score || a.area - b.area);
    return scored.length && scored[0].score > 0 ? scored[0].box : null;
  }

  // target may list alternative labels: "Create project|Create New" (consoles word things differently).
  function findAny(target) {
    for (const alt of String(target).split("|").map((x) => x.trim()).filter(Boolean)) {
      const el = find(alt);
      if (el) return [alt, el];
    }
    return null;
  }

  // ---- overlay: what a person would draw for a first-time user (shadow DOM so the product's CSS can't touch it) ----
  // A dimmed page with a hole around the target, a pulsing red circle, a big bouncing arrow and a label in the
  // customer's language ("Click here", "Step 2 of 6"). Nothing blocks clicks (pointer-events: none everywhere).
  const host = document.createElement("div");
  host.id = "implementai-pointer-host";
  host.setAttribute("aria-hidden", "true");
  host.style.cssText = "position:fixed;inset:0;width:100vw;height:100vh;margin:0;padding:0;border:0;background:transparent;" +
                       "overflow:visible;pointer-events:none;z-index:2147483647;";
  const root = host.attachShadow({ mode: "open" });
  root.innerHTML = `
    <style>
      :host { all: initial; }
      * { box-sizing: border-box; }
      .dim { position: fixed; inset: 0; width: 100vw; height: 100vh; opacity: 0; transition: opacity .35s; pointer-events: none; }
      .dim.on { opacity: 1; }
      .dim path { fill: rgba(15, 23, 42, var(--dim, .42)); transition: fill .6s; }
      .ring { position: fixed; border: 4px solid #ef4444; border-radius: 12px; opacity: 0; pointer-events: none;
              box-shadow: 0 0 0 4px rgba(239,68,68,.25), 0 0 24px rgba(239,68,68,.55); transition: opacity .2s; }
      .ring.on { opacity: 1; animation: pulse 1.1s ease-in-out infinite; }
      .ring.big { border-width: 6px; }
      @keyframes pulse { 50% { box-shadow: 0 0 0 14px rgba(239,68,68,0), 0 0 32px rgba(239,68,68,.7); } }
      .arrow { position: fixed; width: 56px; height: 64px; opacity: 0; pointer-events: none; transform-origin: 50% 100%;
               transition: opacity .2s; }
      .arrow.on { opacity: 1; }
      .arrow .in { width: 100%; height: 100%; animation: bob .8s ease-in-out infinite; transform-origin: 50% 100%; }
      .arrow.n1 .in { animation-duration: .55s; }
      .arrow.n2 .in { animation-duration: .4s; }
      @keyframes bob { 0%, 100% { transform: translateY(-14px) scale(var(--s, 1)); } 50% { transform: translateY(0) scale(var(--s, 1)); } }
      .bubble { position: fixed; max-width: 280px; padding: 10px 14px; border-radius: 14px; background: #ef4444; color: #fff;
                font: 700 17px/1.25 system-ui, -apple-system, "Segoe UI", "Noto Sans", "Noto Sans Devanagari", sans-serif;
                box-shadow: 0 6px 20px rgba(0,0,0,.3); opacity: 0; transition: opacity .2s; pointer-events: none;
                white-space: normal; text-align: center; }
      .bubble.on { opacity: 1; }
      .bubble.shake { animation: shake .5s ease-in-out 2; }
      .bubble .step { display: block; font-size: 12px; font-weight: 600; opacity: .9; margin-top: 3px; letter-spacing: .02em; }
      @keyframes shake { 25% { transform: translateX(-6px); } 75% { transform: translateX(6px); } }
      .fb { position: fixed; width: 64px; height: 64px; margin: -32px 0 0 -32px; border-radius: 50%; display: grid;
            place-items: center; color: #fff; font: 800 36px/1 system-ui, sans-serif; opacity: 0; pointer-events: none; }
      .fb.ok { background: #16a34a; animation: pop .9s ease-out forwards; }
      .fb.no { background: #dc2626; animation: nope .9s ease-out forwards; }
      @keyframes pop { 0% { opacity: 0; transform: scale(.3); } 25% { opacity: 1; transform: scale(1.15); } 70% { opacity: 1; transform: scale(1); } 100% { opacity: 0; transform: scale(1); } }
      @keyframes nope { 0% { opacity: 0; transform: scale(.4); } 20% { opacity: 1; transform: scale(1.1) translateX(0); }
                        35% { transform: translateX(-8px); } 50% { transform: translateX(8px); } 65% { transform: translateX(-4px); opacity: 1; } 100% { opacity: 0; } }
      .top { position: fixed; top: 4px; left: 50%; display: none; flex-direction: column; align-items: center; pointer-events: none; }
      .top.on { display: flex; }
      .top svg { width: 46px; height: 54px; animation: up .7s ease-in-out infinite; }
      @keyframes up { 0%, 100% { transform: translateY(10px); } 50% { transform: translateY(0); } }
      .top .bubble { position: static; opacity: 1; margin-top: 2px; }
      @media (prefers-reduced-motion: reduce) { .ring.on, .arrow .in, .top svg { animation: none; } }
    </style>
    <svg class="dim" xmlns="http://www.w3.org/2000/svg"><path fill-rule="evenodd"/></svg>
    <div class="ring"></div>
    <div class="arrow"><svg class="in" viewBox="0 0 56 64" xmlns="http://www.w3.org/2000/svg">
      <path d="M18 2 h20 v30 h14 L28 62 L4 32 h14 Z" fill="#ef4444" stroke="#fff" stroke-width="3" stroke-linejoin="round"/></svg></div>
    <div class="bubble"><span class="txt"></span><span class="step"></span></div>
    <div class="top"><svg viewBox="0 0 46 54" xmlns="http://www.w3.org/2000/svg">
      <path d="M15 52 h16 v-24 h12 L23 2 L3 28 h12 Z" fill="#ef4444" stroke="#fff" stroke-width="3" stroke-linejoin="round"/></svg>
      <div class="bubble"><span class="txt"></span></div></div>`;
  const $ = (sel) => root.querySelector(sel);
  const dim = $(".dim"), dimPath = $(".dim path"), ring = $(".ring"), arrow = $(".arrow"), bubble = $(".bubble");
  const bubbleTxt = $(".bubble .txt"), bubbleStep = $(".bubble .step"), top = $(".top"), topTxt = $(".top .txt");
  // Some apps rebuild the whole page as they load (React/Next hydrating <html>, e.g. Agora Console) and drop nodes they
  // didn't render, our layer included. Put it back whenever it's needed, and whenever it goes missing.
  const attach = () => {
    if (host.isConnected) return;
    (document.body || document.documentElement).appendChild(host);
    if (host.hasAttribute("popover")) { try { host.showPopover(); } catch { host.removeAttribute("popover"); } }
  };
  attach();
  new MutationObserver(() => { if (!host.isConnected) attach(); })
    .observe(document.documentElement, { childList: true, subtree: false });
  document.addEventListener("DOMContentLoaded", attach);
  addEventListener("load", attach);
  setInterval(attach, 1000);          // cheap: a single isConnected check
  // Above modal dialogs too: the browser's top layer (where <dialog> modals live), when available.
  const toTop = () => {
    try {
      if (!host.hasAttribute("popover")) host.setAttribute("popover", "manual");
      if (host.matches(":popover-open")) host.hidePopover();
      host.showPopover();
    } catch { host.removeAttribute("popover"); /* older browsers: the max z-index is enough */ }
  };

  let targetEl = null, targetLabel = "", fallbackBox = null, hideTimer = null, raf = null, refind = 0;
  let pointAction = "click", hovered = "", dimTimer = null;
  let pointBy = "";                   // "specialist": a person in the call tapped this spot on their copy of the screen
  const IS_TOP = window === window.top;
  let pending = null;   // { target, box, until, timer }
  const SHOW_MS = 120000;             // an instruction stays drawn until it's done (or replaced), up to 2 minutes

  function rectOf() {
    if (targetEl && targetEl.isConnected) return targetEl.getBoundingClientRect();
    if (fallbackBox) return { left: fallbackBox[0] * innerWidth, top: fallbackBox[1] * innerHeight,
                              width: fallbackBox[2] * innerWidth, height: fallbackBox[3] * innerHeight,
                              right: (fallbackBox[0] + fallbackBox[2]) * innerWidth,
                              bottom: (fallbackBox[1] + fallbackBox[3]) * innerHeight };
    return null;
  }

  let covered = false;
  function place() {
    if (targetEl && targetLabel && Date.now() - refind > 300) {
      refind = Date.now();
      // Re-rendered (detached) or now behind a popup: find it again (a popup's own button wins); if nothing
      // clickable has that label, keep the pointer out of sight instead of drawing it on something hidden.
      const gone = !targetEl.isConnected;
      const blocked = !gone && hittable(targetEl) === false;
      if (gone || blocked) {
        const hit = findAny(targetLabel);
        if (hit && hit[1] !== targetEl && hittable(hit[1]) !== false) { targetEl = hit[1]; covered = false; }
        else covered = gone || blocked;
      } else covered = false;
      for (const el of [ring, arrow, bubble, dim]) el.style.visibility = covered ? "hidden" : "";
    }
    const r = rectOf();
    if (!r || covered) return;
    const pad = 6, W = innerWidth, H = innerHeight;
    const x = r.left - pad, y = r.top - pad, w = r.width + pad * 2, h = r.height + pad * 2;
    Object.assign(ring.style, { left: x + "px", top: y + "px", width: w + "px", height: h + "px" });
    dim.setAttribute("viewBox", `0 0 ${W} ${H}`);
    const rr = 12;
    dimPath.setAttribute("d", `M0 0H${W}V${H}H0Z M${x + rr} ${y}H${x + w - rr}Q${x + w} ${y} ${x + w} ${y + rr}V${y + h - rr}` +
      `Q${x + w} ${y + h} ${x + w - rr} ${y + h}H${x + rr}Q${x} ${y + h} ${x} ${y + h - rr}V${y + rr}Q${x} ${y} ${x + rr} ${y}Z`);
    // The arrow comes from where there's room: above, below, left or right of the target.
    const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    let tipX, tipY, rot;
    if (r.top > 150) { tipX = cx; tipY = r.top - 8; rot = 0; }
    else if (H - r.bottom > 150) { tipX = cx; tipY = r.bottom + 8; rot = 180; }
    else if (r.left > 150) { tipX = r.left - 8; tipY = cy; rot = -90; }
    else { tipX = r.right + 8; tipY = cy; rot = 90; }
    const aw = 56, ah = 64;
    Object.assign(arrow.style, { left: tipX - aw / 2 + "px", top: tipY - ah + "px", transform: `rotate(${rot}deg)` });
    const bw = bubble.offsetWidth || 160, bh = bubble.offsetHeight || 44, gap = ah + 26;
    let bx, by;
    if (rot === 0) { bx = tipX - bw / 2; by = tipY - gap - bh; }
    else if (rot === 180) { bx = tipX - bw / 2; by = tipY + gap; }
    else if (rot === -90) { bx = tipX - gap - bw; by = tipY - bh / 2; }
    else { bx = tipX + gap; by = tipY - bh / 2; }
    bubble.style.left = Math.max(8, Math.min(W - bw - 8, bx)) + "px";
    bubble.style.top = Math.max(8, Math.min(H - bh - 8, by)) + "px";
  }
  function loop() { place(); raf = requestAnimationFrame(loop); }

  function show(target, box, opts = {}) {
    clearTimeout(hideTimer);
    if (pending) { clearInterval(pending.timer); pending = null; }
    pointAction = opts.action || "click";
    pointBy = opts.by || "";
    bubbleTxt.textContent = opts.label || "";
    bubbleStep.textContent = opts.step || "";
    bubbleStep.style.display = opts.step ? "block" : "none";
    if (opts.spot) {
      // The specialist tapped this very spot on their copy of the screen: draw on whatever is there (a button, a
      // link, an icon with no text, a field). Only the page itself can (frames would only guess from the words).
      if (!IS_TOP) return hide();
      const at = samePage(opts.url) ? atSpot(opts.spot) : null;
      if (at) return drawSpot(at, opts);
      if (!target) return hide();             // another page now: the words they tapped, if they're here
    }
    const hit = findAny(target);
    if (hit) return draw(hit[0], hit[1], null, opts);
    hide();
    console.info("[ImplementAI] pointer", JSON.stringify(target), "not on this page yet, watching for it…");
    // The page may still be loading, or the customer hasn't opened that screen yet: keep looking.
    pending = { target, box, opts, until: Date.now() + 30000 };
    pending.timer = setInterval(() => {
      const hit2 = findAny(pending.target);
      if (hit2) { const p = pending; clearInterval(p.timer); pending = null; return draw(hit2[0], hit2[1], null, p.opts); }
      if (Date.now() > pending.until) {
        // (No guessing from the shared screen's coordinates: with a whole-window share they don't match the page,
        // so a circle there lands on the wrong pixels. Better no pointer than a wrong one.)
        const p = pending; clearInterval(p.timer); pending = null;
        console.info("[ImplementAI] gave up on", JSON.stringify(p.target));
      }
    }, 500);
  }

  // ---- The specialist's tap: page coordinates (0..1 of this window) from their copy of the shared screen ----
  const samePage = (url) => !url || location.href.split("#")[0] === String(url).split("#")[0];
  // What's under the finger: the clickable thing there (button, link, icon, field), or the small thing itself
  // (words, a picture); on a big empty area, just a circle on that spot.
  function atSpot(spot) {
    const x = spot[0] * innerWidth, y = spot[1] * innerHeight;
    if (!(x >= 0 && y >= 0 && x <= innerWidth && y <= innerHeight)) return null;
    let el = document.elementFromPoint(x, y);
    while (el && el.shadowRoot) {                 // inside web components
      const inner = el.shadowRoot.elementFromPoint(x, y);
      if (!inner || inner === el) break;
      el = inner;
    }
    const around = { box: [(x - 28) / innerWidth, (y - 28) / innerHeight, 56 / innerWidth, 56 / innerHeight] };
    if (!el || el === document.documentElement || el === document.body || el.closest("#implementai-pointer-host")) return around;
    const c = clickable(el);
    const r = c.getBoundingClientRect();
    if (c.tagName === "IFRAME" || r.width < 4 || r.height < 4) return around;
    const a = r.width * r.height;
    if (c.matches(INTERACTIVE) ? a <= innerWidth * innerHeight * 0.25 : a <= 40000) return { el: c };
    return around;
  }
  function drawSpot(at, opts) {
    const label = at.el ? clean(textOf(at.el)) : "";
    draw(label, at.el || null, at.box || null, opts);
    // Tell the specialist what is circled and where: their copy of the screen shows the same red box.
    const r = at.el ? at.el.getBoundingClientRect() : rectOf();
    if (r) chrome.runtime.sendMessage({ type: "spot_drawn", id: opts.id || "", label,
      rect: [r.left / innerWidth, r.top / innerHeight, r.width / innerWidth, r.height / innerHeight] }).catch(() => {});
  }

  // Playwright's "stable" check: the target's box is the same over two animation frames (a popup sliding in, a smooth
  // scroll, a re-layout), at most 600 ms. Drawing before that puts the circle on the wrong pixels.
  let drawSeq = 0;
  function whenStable(el, cb) {
    const seq = ++drawSeq;
    let prev = null, same = 0;
    const t0 = performance.now();
    const step = () => {
      if (seq !== drawSeq) return;                  // a newer pointer replaced this one
      if (!el || !el.isConnected) return cb();
      const r = el.getBoundingClientRect();
      const still = prev && Math.abs(r.left - prev.left) < 0.5 && Math.abs(r.top - prev.top) < 0.5 &&
                    Math.abs(r.width - prev.width) < 0.5 && Math.abs(r.height - prev.height) < 0.5;
      same = still ? same + 1 : 0;
      prev = r;
      if (same >= 2 || performance.now() - t0 > 600) return cb();
      requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }

  function draw(label, el, box, opts = {}) {
    attach();
    toTop();
    targetEl = el; targetLabel = label; hovered = ""; covered = false;
    fallbackBox = el ? null : box;
    console.info("[ImplementAI] pointer on", JSON.stringify(label), el ? "found" : "using screen position");
    if (targetEl && !inView(targetEl)) targetEl.scrollIntoView({ block: "center", behavior: "smooth", inline: "nearest" });
    for (const x of [ring, arrow, bubble, dim]) x.style.visibility = "hidden";
    whenStable(el, () => reveal(opts));
  }

  function reveal(opts = {}) {
    if (!targetEl && !fallbackBox) return;
    for (const x of [ring, arrow, bubble, dim]) x.style.visibility = "";
    ring.classList.add("on");
    arrow.classList.add("on");
    arrow.classList.remove("n1", "n2");
    ring.classList.remove("big");
    arrow.style.setProperty("--s", "1");
    bubble.classList.toggle("on", !!bubbleTxt.textContent);
    // Dark for a moment so the eye goes there, then light enough to read the page.
    dim.classList.add("on");
    dim.style.setProperty("--dim", ".45");
    clearTimeout(dimTimer);
    dimTimer = setTimeout(() => dim.style.setProperty("--dim", ".18"), 3000);
    cancelAnimationFrame(raf); loop();
    hideTimer = setTimeout(hide, SHOW_MS);
  }

  function hide() {
    drawSeq++;                                      // a pending reveal must not bring it back
    cancelAnimationFrame(raf);
    ring.classList.remove("on", "big");
    arrow.classList.remove("on", "n1", "n2");
    bubble.classList.remove("on", "shake");
    dim.classList.remove("on");
    targetEl = null; fallbackBox = null; targetLabel = "";
  }

  // Still not done: make it bigger and louder (the server's help ladder).
  function nudge(level) {
    if (!ring.classList.contains("on")) return;
    arrow.classList.toggle("n1", level === 1);
    arrow.classList.toggle("n2", level >= 2);
    arrow.style.setProperty("--s", level >= 2 ? "1.6" : "1.3");
    ring.classList.toggle("big", level >= 2);
    dim.style.setProperty("--dim", ".45");
    clearTimeout(dimTimer);
    dimTimer = setTimeout(() => dim.style.setProperty("--dim", ".22"), 2500);
    bubble.classList.remove("shake"); void bubble.offsetWidth; bubble.classList.add("shake");
    if (targetEl && !inView(targetEl)) targetEl.scrollIntoView({ block: "center", behavior: "smooth" });
  }

  // A green tick on what they got right, a red cross where they clicked wrong.
  let lastDown = null;
  function feedback(ok) {
    if (!IS_TOP && !lastDown) return;
    let x, y;
    const r = ok ? rectOf() : null;
    if (r) { x = r.left + r.width / 2; y = r.top + r.height / 2; }
    else if (lastDown && Date.now() - lastDown.t < 4000) { x = lastDown.x; y = lastDown.y; }
    else { x = innerWidth / 2; y = innerHeight / 3; }
    attach();
    const el = document.createElement("div");
    el.className = "fb " + (ok ? "ok" : "no");
    el.textContent = ok ? "✓" : "✕";
    el.style.left = x + "px"; el.style.top = y + "px";
    root.appendChild(el);
    setTimeout(() => el.remove(), 1000);
    if (!ok && ring.classList.contains("on")) nudge(2);
  }

  // Pointing at the browser's tab strip (we can't draw on Chrome itself): an arrow at the top edge of the page.
  function topArrow(msg) {
    if (!IS_TOP) return;
    if (msg.off) { top.classList.remove("on"); return; }
    attach(); toTop();
    topTxt.textContent = msg.text || "";
    let x = innerWidth / 2;
    if (typeof msg.index === "number" && msg.count > 0) {
      const strip = Math.min(innerWidth - 160, msg.count * 240);       // tabs are ~240 px wide until they shrink
      x = 80 + strip * ((msg.index + 0.5) / msg.count);
    }
    top.style.left = Math.max(70, Math.min(innerWidth - 70, x)) + "px";
    top.style.transform = "translateX(-50%)";
    top.classList.add("on");
    setTimeout(() => top.classList.remove("on"), 60000);
  }

  // The tab we want them to go to (or close) flashes its title in the tab strip.
  let flash = null, flashTitle = "";
  function tabFlash(on, label) {
    if (!IS_TOP) return;
    if (flash) { clearInterval(flash); flash = null; document.title = flashTitle; }
    if (!on) return;
    flashTitle = document.title;
    let alt = false;
    flash = setInterval(() => { alt = !alt; document.title = alt ? "🔴 " + (label || "👉") : flashTitle; }, 800);
  }
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible" && flash) tabFlash(false);   // they came to this tab
  });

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
    if (!domOn || !IS_TOP || document.visibilityState !== "visible" || ours()) return;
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

  // ---- What the customer does, as a person watching would notice it (sent while a meeting is connected) ----
  function act(a) {
    if (ours()) return;
    chrome.runtime.sendMessage({ type: "act", act: { ...a, url: location.href } }).catch(() => {});
  }
  const isField = (el) => el.matches("input:not([type=button]):not([type=submit]):not([type=reset]):not([type=checkbox])" +
                                     ":not([type=radio]):not([type=range]):not([type=color]),textarea,[contenteditable=''],[contenteditable=true]");

  // Clicks: the pointer's own target ("pointed"), or anything else (with whether it navigates).
  document.addEventListener("pointerdown", (e) => {
    if (!e.isTrusted || e.button !== 0) return;
    lastDown = { x: e.clientX, y: e.clientY, t: Date.now() };
    const path = e.composedPath();
    if (targetEl && path.includes(targetEl)) {
      const label = targetLabel;
      if (domOn && !recording) act({ kind: "click", pointed: true, target: label, label: clean(textOf(targetEl)) || label, nav: true,
                                     ...(pointBy ? { by: pointBy } : {}) });
      else chrome.runtime.sendMessage({ type: "clicked", target: label }).catch(() => {});
      if (pointAction !== "typed") setTimeout(hide, 250);
      return;
    }
    if (!targetEl && fallbackBox && pointBy === "specialist") {
      const r = rectOf();                         // a spot the specialist circled: a click in it is them doing it
      if (r && e.clientX > r.left - 12 && e.clientX < r.right + 12 && e.clientY > r.top - 12 && e.clientY < r.bottom + 12) {
        setTimeout(hide, 250);
        const hit = path.find((n) => n instanceof Element && !n.closest?.("#implementai-pointer-host"));
        const t = hit ? clickable(hit) : null;
        if (domOn && !recording) act({ kind: "click", pointed: true, by: "specialist", nav: true,
          label: t ? clean(t.getAttribute("aria-label") || t.innerText || t.title || t.value || "") : "" });
        return;
      }
    }
    if (!domOn || recording) return;
    const el = path.find((n) => n instanceof Element && !n.closest?.("#implementai-pointer-host"));
    if (!el) return;
    const target = clickable(el);
    if (isField(target) || target.matches("select,[role=combobox],[role=listbox],[role=option]")) return;  // working, not navigating
    const nav = !!target.closest("a,[role=link],[role=tab],[role=menuitem],[role=treeitem],nav,aside,[role=navigation]");
    const label = clean(target.getAttribute("aria-label") || target.innerText || target.title || target.value || "");
    if (label) act({ kind: "click", label, nav, role: target.getAttribute("role") || target.tagName.toLowerCase() });
  }, true);

  // Typing: once they pause (1.5 s), press Enter or leave the field. Passwords and secrets never leave the page.
  const typing = new Map();          // element -> timer
  function sendTyped(el) {
    clearTimeout(typing.get(el)); typing.delete(el);
    const secret = el.matches("[type=password]") || /password|secret|token|api.?key|otp|pin|cvv/i.test((el.name || "") + " " + (el.id || ""));
    const value = el.isContentEditable ? el.innerText : el.value;
    act({ kind: "typed", field: fieldLabel(el) || clean(el.getAttribute("placeholder")), secret,
          value: secret ? "" : String(value || "").slice(0, 120) });
  }
  document.addEventListener("input", (e) => {
    const el = e.target;
    if (!domOn || recording || !e.isTrusted || !(el instanceof Element) || !isField(el)) return;
    clearTimeout(typing.get(el));
    typing.set(el, setTimeout(() => sendTyped(el), 1500));
    if (targetEl && (el === targetEl || targetEl.contains(el))) hovered = "x";   // they're at it: no "click it" nudge
  }, true);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && e.target instanceof Element && typing.has(e.target)) sendTyped(e.target);
  }, true);
  document.addEventListener("focusout", (e) => { if (e.target instanceof Element && typing.has(e.target)) sendTyped(e.target); }, true);
  document.addEventListener("change", (e) => {
    const el = e.target;
    if (!domOn || recording || !e.isTrusted || !(el instanceof Element)) return;
    if (el.matches("select")) act({ kind: "choose", field: fieldLabel(el), value: clean(el.selectedOptions[0]?.text) });
    else if (el.matches("[type=checkbox],[type=radio]")) act({ kind: "toggle", field: fieldLabel(el), on: !!el.checked });
    else if (typing.has(el)) sendTyped(el);
  }, true);

  // Popups opening and closing.
  let dialogs = 0, dialogTimer = null;
  function checkDialogs() {
    dialogTimer = null;
    const open = openDialogs();
    if (open.length > dialogs) {
      const d = open[open.length - 1];
      const h = d.querySelector("h1,h2,h3,h4,[role=heading],.ant-modal-title,.ant-drawer-title");
      // What's in it (button and link labels): the AI knows at once whether its next step is in this popup.
      const labels = [...d.querySelectorAll(INTERACTIVE)].filter(visible)
        .map((el) => clean(el.getAttribute("aria-label") || el.innerText || el.value || el.placeholder || "")).filter(Boolean);
      act({ kind: "dialog", open: true, title: clean(h ? h.innerText : d.getAttribute("aria-label")),
            labels: [...new Set(labels)].slice(0, 20) });
    } else if (open.length < dialogs) act({ kind: "dialog", open: false });
    dialogs = open.length;
    if (ring.classList.contains("on")) { toTop(); refind = 0; }   // stay above the popup, and re-check the target
  }
  // (Popups appear by being added to the page, or by a class / style change on one that's already there.)
  new MutationObserver(() => { if (domOn && IS_TOP && !dialogTimer) dialogTimer = setTimeout(checkDialogs, 250); })
    .observe(document.documentElement, { subtree: true, childList: true, attributes: true,
                                         attributeFilter: ["open", "aria-modal", "role", "class", "style", "hidden"] });

  // The mouse rests on the button we pointed at, but no click: "Yes, that one. Click it." (once per target).
  // A resting mouse sends no more events, so a timer decides; moving away or clicking cancels it.
  let moveAt = 0, hoverTimer = null;
  const stopHover = () => { clearTimeout(hoverTimer); hoverTimer = null; };
  document.addEventListener("pointermove", (e) => {
    if (!domOn || !targetEl || !ring.classList.contains("on") || pointAction === "typed" || hovered) return stopHover();
    const now = Date.now();
    if (now - moveAt < 100) return;
    moveAt = now;
    const r = targetEl.getBoundingClientRect();
    const inside = e.clientX > r.left - 12 && e.clientX < r.right + 12 && e.clientY > r.top - 12 && e.clientY < r.bottom + 12;
    if (!inside) return stopHover();
    if (hoverTimer) return;
    const label = targetLabel;
    hoverTimer = setTimeout(() => {
      hoverTimer = null;
      if (targetEl && targetLabel === label && !hovered && ring.classList.contains("on")) {
        hovered = label;
        act({ kind: "hover_target", label });
      }
    }, 900);
  }, { capture: true, passive: true });
  document.addEventListener("pointerdown", stopHover, true);

  // ---- Is their hand on the mouse or keyboard? Busy -> the AI watches quietly; 1 s without any input after being
  // busy -> "idle": the AI checks whether what it asked is done and says what's next (the customer never has to say
  // "done"). Like a voice turn ending, but for what they do.
  // Not a pause while a mouse button is held, while typing is mid-word (2 s after a key, like Whatfix's typing rule),
  // or while the page is still changing (300 ms after the last change), so the check sees the finished result.
  const IDLE_MS = 1000, TYPING_IDLE_MS = 2000, DOM_QUIET_MS = 300;
  let busySince = 0, lastInput = 0, idleTimer = null, busySent = 0, moveSeen = 0, buttonDown = false, lastKey = 0;
  let lastMutation = 0;
  new MutationObserver(() => { lastMutation = Date.now(); })
    .observe(document.documentElement, { subtree: true, childList: true, characterData: true });
  function armIdle(ms) {
    clearTimeout(idleTimer);
    idleTimer = setTimeout(() => {
      const now = Date.now();
      if (buttonDown) return armIdle(IDLE_MS);                       // dragging / holding: still busy
      const quietFor = now - lastMutation;
      if (quietFor < DOM_QUIET_MS) return armIdle(DOM_QUIET_MS - quietFor + 20);
      const ms = lastInput - busySince;
      busySince = 0;
      act({ kind: "idle", busy_ms: ms });
    }, ms);
  }
  function onInput(kind, e) {
    if (!domOn || recording || ours() || document.visibilityState !== "visible") return;
    const now = Date.now();
    if (kind === "move") { if (now - moveSeen < 100) return; moveSeen = now; }
    if (kind === "key") lastKey = now;
    if (!busySince) {
      busySince = now;
      if (now - busySent > 1500) { busySent = now; act({ kind: "busy" }); }
    }
    lastInput = now;
    armIdle(now - lastKey < TYPING_IDLE_MS || (e && e.isComposing) ? TYPING_IDLE_MS : IDLE_MS);
  }
  addEventListener("pointermove", () => onInput("move"), { capture: true, passive: true });
  addEventListener("pointerdown", () => { buttonDown = true; onInput("down"); }, { capture: true, passive: true });
  addEventListener("pointerup", () => { buttonDown = false; onInput("up"); }, { capture: true, passive: true });
  addEventListener("pointercancel", () => { buttonDown = false; }, { capture: true, passive: true });
  addEventListener("wheel", () => onInput("wheel"), { capture: true, passive: true });
  addEventListener("keydown", (e) => onInput("key", e), { capture: true, passive: true });
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState !== "visible") { clearTimeout(idleTimer); busySince = 0; }   // they went to another tab
  });

  chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
    if (ours()) { reply({ ok: false }); return; }      // our own pages and the floating call box: nothing drawn here
    if (msg.type === "point") show(msg.target, msg.box, { label: msg.label, step: msg.step, action: msg.action,
                                                          spot: msg.spot, url: msg.url, id: msg.id, by: msg.by });
    if (msg.type === "clear") { if (pending) { clearInterval(pending.timer); pending = null; } hide(); }
    if (msg.type === "nudge") nudge(msg.level || 1);
    if (msg.type === "feedback") feedback(!!msg.ok);
    if (msg.type === "top_arrow") topArrow(msg);
    if (msg.type === "tab_flash") tabFlash(!!msg.on, msg.label);
    if (msg.type === "record") { recording = !!msg.on; badgeEl.classList.toggle("on", recording && IS_TOP); }
    if (msg.type === "dom") { const was = domOn; domOn = !!msg.on; if (domOn && !was) { lastSnap = ""; scheduleSnap(50); } }
    reply({ ok: true });
  });
})();
