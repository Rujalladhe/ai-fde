import { MutableRefObject, ReactNode, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Icon } from "./meet/Icon";

/** The specialist's tap on the customer's screen: where (0..1 across and down) and, once their browser drew the
 *  pointer, the box around what it circled (same units). */
export type Mark = {
  id: string; u: number; v: number; box?: number[] | null; label?: string;
  tab?: boolean;                                       // one of their browser tabs (it turns red in their tab strip)
  state: "sending" | "sent" | "shown" | "done" | "missed";
};

const MAX_ZOOM = 6;

/** The customer's shared screen, big: pinch (or scroll) to zoom, drag to move around when zoomed, tap a button to
 *  point at it on their real screen. The red ring on this copy shows what they see circled. */
export function ScreenStage({ live, videoBox, snapshot, mark, onTap, waiting, children }: {
  live: boolean;                                       // the call's video plays in videoBox
  videoBox: MutableRefObject<HTMLDivElement | null>;
  snapshot: string | null;                             // the latest picture of their screen, when there's no video
  mark: Mark | null;
  onTap: (u: number, v: number) => void;
  waiting: string;                                     // shown when there's nothing to show yet
  children?: ReactNode;                                // badges drawn over the screen (not zoomed)
}) {
  const stage = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLDivElement>(null);
  const ring = useRef<HTMLDivElement>(null);
  const zoomTxt = useRef<HTMLSpanElement>(null);
  const z = useRef({ s: 1, tx: 0, ty: 0 });
  const raf = useRef(0);
  const [zoomed, setZoomed] = useState(false);
  const [full, setFull] = useState(false);
  const [used, setUsed] = useState(false);             // the hint goes once they've zoomed or tapped
  const [ratio, setRatio] = useState(16 / 10);
  const liveRef = useRef(live); liveRef.current = live;
  const markRef = useRef(mark); markRef.current = mark;
  const tapRef = useRef(onTap); tapRef.current = onTap;

  // The picture inside the stage (object-fit: contain): its size, and where it sits at zoom 1.
  const media = () => {
    const el = stage.current?.querySelector(liveRef.current ? "video" : "img.sp-shot") as (HTMLVideoElement & HTMLImageElement) | null;
    const w = el ? el.videoWidth || el.naturalWidth || 0 : 0, h = el ? el.videoHeight || el.naturalHeight || 0 : 0;
    return w && h ? { w, h } : null;
  };
  const content = () => {
    const st = stage.current, m = media();
    if (!st || !m) return null;
    const W = st.clientWidth, H = st.clientHeight, k = Math.min(W / m.w, H / m.h);
    return { x: (W - m.w * k) / 2, y: (H - m.h * k) / 2, w: m.w * k, h: m.h * k };
  };
  const bound = () => {
    const st = stage.current, c = z.current;
    if (!st) return;
    const W = st.clientWidth, H = st.clientHeight;
    c.s = Math.min(MAX_ZOOM, Math.max(1, c.s));
    c.tx = Math.min(0, Math.max(W - W * c.s, c.tx));
    c.ty = Math.min(0, Math.max(H - H * c.s, c.ty));
  };
  const placeRing = () => {
    const el = ring.current, mk = markRef.current, c = content();
    if (!el) return;
    if (!mk || !c || mk.state === "missed" || mk.state === "done") { el.style.display = "none"; return; }
    const { s, tx, ty } = z.current;
    const X = (u: number) => tx + (c.x + u * c.w) * s, Y = (v: number) => ty + (c.y + v * c.h) * s;
    el.style.display = "block";
    if (mk.box) {
      const pad = 4, x = X(mk.box[0]) - pad, y = Y(mk.box[1]) - pad;
      const w = Math.max(16, X(mk.box[0] + mk.box[2]) - X(mk.box[0]) + pad * 2);
      const h = Math.max(16, Y(mk.box[1] + mk.box[3]) - Y(mk.box[1]) + pad * 2);
      Object.assign(el.style, { left: `${x}px`, top: `${y}px`, width: `${w}px`, height: `${h}px` });
      el.classList.add("is-box");
    } else {
      const d = 38;
      Object.assign(el.style, { left: `${X(mk.u) - d / 2}px`, top: `${Y(mk.v) - d / 2}px`, width: `${d}px`, height: `${d}px` });
      el.classList.remove("is-box");
    }
  };
  const apply = () => {
    cancelAnimationFrame(raf.current);
    raf.current = requestAnimationFrame(() => {
      const { s, tx, ty } = z.current;
      if (canvas.current) canvas.current.style.transform = `translate3d(${tx}px, ${ty}px, 0) scale(${s})`;
      if (zoomTxt.current) zoomTxt.current.textContent = `${s < 1.05 ? "1" : s.toFixed(1)}×`;
      placeRing();
      setZoomed(s > 1.02);
    });
  };
  const zoomAt = (px: number, py: number, s2: number) => {
    const c = z.current, cx = (px - c.tx) / c.s, cy = (py - c.ty) / c.s;
    c.s = Math.min(MAX_ZOOM, Math.max(1, s2));
    c.tx = px - cx * c.s; c.ty = py - cy * c.s;
    bound(); apply(); setUsed(true);
  };
  const zoomBy = (f: number) => {
    const st = stage.current;
    if (st) zoomAt(st.clientWidth / 2, st.clientHeight / 2, z.current.s * f);
  };
  const fit = () => { z.current = { s: 1, tx: 0, ty: 0 }; apply(); };

  // Fingers, mouse and pen in one: one finger taps (points) or drags (moves around when zoomed); two fingers pinch.
  useEffect(() => {
    const st = stage.current;
    if (!st) return;
    const pts = new Map<number, { x: number; y: number }>();
    type G = { mode: "tap" | "pan" | "pinch"; x0: number; y0: number; t0: number; tx0: number; ty0: number;
               d0: number; s0: number; cx: number; cy: number; multi: boolean };
    let g: G | null = null;
    const pos = (e: { clientX: number; clientY: number }) => {
      const r = st.getBoundingClientRect();
      return { x: e.clientX - r.left, y: e.clientY - r.top };
    };
    const pinch = () => {
      const [a, b] = [...pts.values()], c = z.current;
      const m = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
      g = { mode: "pinch", x0: m.x, y0: m.y, t0: 0, tx0: c.tx, ty0: c.ty, d0: Math.max(10, Math.hypot(a.x - b.x, a.y - b.y)),
            s0: c.s, cx: (m.x - c.tx) / c.s, cy: (m.y - c.ty) / c.s, multi: true };
    };
    const down = (e: PointerEvent) => {
      if ((e.pointerType === "mouse" && e.button !== 0) || (e.target as Element).closest?.(".sp-ui")) return;
      e.preventDefault();
      try { st.setPointerCapture(e.pointerId); } catch {}
      const p = pos(e);
      pts.set(e.pointerId, p);
      const c = z.current;
      if (pts.size === 1) g = { mode: "tap", x0: p.x, y0: p.y, t0: performance.now(), tx0: c.tx, ty0: c.ty, d0: 0, s0: c.s, cx: 0, cy: 0, multi: false };
      else if (pts.size === 2) pinch();
    };
    const move = (e: PointerEvent) => {
      if (!pts.has(e.pointerId) || !g) return;
      pts.set(e.pointerId, pos(e));
      const c = z.current;
      if (g.mode === "pinch" && pts.size >= 2) {
        const [a, b] = [...pts.values()];
        const m = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
        c.s = Math.min(MAX_ZOOM, Math.max(1, g.s0 * Math.hypot(a.x - b.x, a.y - b.y) / g.d0));
        c.tx = m.x - g.cx * c.s; c.ty = m.y - g.cy * c.s;
        bound(); apply(); setUsed(true);
      } else if (pts.size === 1) {
        const p = pos(e), dx = p.x - g.x0, dy = p.y - g.y0;
        if (g.mode === "tap" && Math.hypot(dx, dy) > 9) g.mode = "pan";
        if (g.mode === "pan" && c.s > 1) { c.tx = g.tx0 + dx; c.ty = g.ty0 + dy; bound(); apply(); }
      }
    };
    const up = (e: PointerEvent) => {
      if (!pts.has(e.pointerId)) return;
      const p = pos(e);
      pts.delete(e.pointerId);
      if (!g) return;
      if (e.type === "pointerup" && g.mode === "tap" && !g.multi && pts.size === 0 && performance.now() - g.t0 < 800) {
        const c = content(), zz = z.current;
        if (c) {
          const u = ((p.x - zz.tx) / zz.s - c.x) / c.w, v = ((p.y - zz.ty) / zz.s - c.y) / c.h;
          if (u >= 0 && u <= 1 && v >= 0 && v <= 1) { setUsed(true); tapRef.current(u, v); }
        }
      }
      if (pts.size === 0) g = null;
      else if (pts.size === 1) {                 // one finger left the pinch: keep moving with the other, never a tap
        const [q] = [...pts.values()], c = z.current;
        g = { ...g, mode: "pan", x0: q.x, y0: q.y, tx0: c.tx, ty0: c.ty, multi: true };
      }
    };
    const wheel = (e: WheelEvent) => {
      if ((e.target as Element).closest?.(".sp-ui")) return;
      e.preventDefault();
      const p = pos(e);
      zoomAt(p.x, p.y, z.current.s * Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0025)));
    };
    const noPageZoom = (e: Event) => e.preventDefault();      // Safari's own pinch would zoom the whole page
    st.addEventListener("pointerdown", down);
    st.addEventListener("pointermove", move);
    st.addEventListener("pointerup", up);
    st.addEventListener("pointercancel", up);
    st.addEventListener("wheel", wheel, { passive: false });
    st.addEventListener("gesturestart", noPageZoom);
    const ro = new ResizeObserver(() => { bound(); apply(); });
    ro.observe(st);
    return () => {
      st.removeEventListener("pointerdown", down);
      st.removeEventListener("pointermove", move);
      st.removeEventListener("pointerup", up);
      st.removeEventListener("pointercancel", up);
      st.removeEventListener("wheel", wheel);
      st.removeEventListener("gesturestart", noPageZoom);
      ro.disconnect();
      cancelAnimationFrame(raf.current);
    };
  }, []);

  // The stage takes the shape of their screen (no black bars); checked as the video starts or changes size.
  useEffect(() => {
    const t = window.setInterval(() => {
      const m = media();
      if (m) setRatio((r) => (Math.abs(r - m.w / m.h) > 0.01 ? m.w / m.h : r));
      placeRing();
    }, 600);
    return () => window.clearInterval(t);
  }, []);

  useLayoutEffect(() => { placeRing(); }, [mark, live, snapshot, full, ratio]);
  useLayoutEffect(() => {                        // a new tap: the ring pops
    const el = ring.current;
    if (!el || !mark) return;
    el.classList.remove("pop"); void el.offsetWidth; el.classList.add("pop");
  }, [mark?.id]);
  useEffect(() => {
    if (!full) return;
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setFull(false); };
    addEventListener("keydown", esc);
    return () => removeEventListener("keydown", esc);
  }, [full]);

  const hasPicture = live || !!snapshot;
  const coarse = typeof matchMedia === "function" && matchMedia("(pointer: coarse)").matches;   // a finger, not a mouse
  return (
    <div ref={stage} className={`sp-stage${full ? " is-full" : ""}${hasPicture ? "" : " is-empty"}`}
         style={{ ["--ratio" as string]: ratio } as React.CSSProperties}>
      <div ref={canvas} className="sp-canvas">
        <div ref={videoBox} className="sp-video" style={{ display: live ? "block" : "none" }} />
        {!live && snapshot && <img className="sp-shot" src={snapshot} alt="The customer's screen (latest picture)"
                                   draggable={false} onLoad={() => apply()} />}
      </div>
      <div ref={ring} className="sp-ring" aria-hidden="true" />
      {!hasPicture && <div className="sp-waiting">{waiting}</div>}
      {children}
      {hasPicture && !used && (
        <div className="sp-hint" aria-hidden="true"><Icon name="target" size={18} />
          <span>Tap a button to point at it<br /><small>{coarse ? "Pinch to zoom in" : "Scroll to zoom in"}</small></span></div>
      )}
      {hasPicture && (
        <div className="sp-ui sp-zoom">
          {zoomed && <button className="sp-fit" onClick={fit} title="Show the whole screen">Fit</button>}
          <button onClick={() => zoomBy(1 / 1.5)} aria-label="Zoom out" disabled={!zoomed}>−</button>
          <span ref={zoomTxt} className="sp-zoom-n">1×</span>
          <button onClick={() => zoomBy(1.5)} aria-label="Zoom in">+</button>
          <button onClick={() => setFull((f) => !f)} aria-label={full ? "Exit full screen" : "Full screen"}
                  title={full ? "Exit full screen" : "Full screen"}><Icon name={full ? "fullscreenExit" : "fullscreen"} size={20} /></button>
        </div>
      )}
    </div>
  );
}
