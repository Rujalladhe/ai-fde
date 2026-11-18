import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, teamKey, wsUrl } from "../lib/api";

type Incoming = { sid: string; customer: string; product: string; reason: string; ticket: string; at: number };

/** The free "app call": the specialist keeps this page open on their phone. When the AI escalates, it rings.
 *  Accept joins the live Agora call (the AI hands over with a spoken summary in the Murf voice). */
export default function OnCall() {
  const nav = useNavigate();
  const pack = new URLSearchParams(location.search).get("pack") || "invoiceflow";
  const [started, setStarted] = useState(false);
  const [online, setOnline] = useState(false);
  const [product, setProduct] = useState("");
  const [incoming, setIncoming] = useState<Incoming | null>(null);
  const [note, setNote] = useState("");
  const audio = useRef<AudioContext | null>(null);
  const ringTimer = useRef<number | null>(null);
  const missTimer = useRef<number | null>(null);
  const wake = useRef<any>(null);
  teamKey(); // remember ?key= on this device

  function ringOnce() {
    const ctx = audio.current;
    if (!ctx) return;
    const t = ctx.currentTime;
    for (const [start, len] of [[0, 0.4], [0.6, 0.4]]) {        // "ring-ring"
      for (const freq of [440, 480]) {
        const o = ctx.createOscillator();
        const g = ctx.createGain();
        o.frequency.value = freq;
        g.gain.setValueAtTime(0.0001, t + start);
        g.gain.exponentialRampToValueAtTime(0.25, t + start + 0.02);
        g.gain.setValueAtTime(0.25, t + start + len - 0.05);
        g.gain.exponentialRampToValueAtTime(0.0001, t + start + len);
        o.connect(g).connect(ctx.destination);
        o.start(t + start);
        o.stop(t + start + len);
      }
    }
    navigator.vibrate?.([400, 200, 400]);
  }

  function startRinging(inc: Incoming) {
    stopRinging();
    setIncoming(inc);
    setNote("");
    ringOnce();
    ringTimer.current = window.setInterval(ringOnce, 2000);
    missTimer.current = window.setTimeout(() => { stopRinging(); setIncoming(null); setNote(`Missed call from ${inc.product}: ${inc.customer}`); }, 60000);
    try {
      if ("Notification" in window && Notification.permission === "granted" && document.visibilityState !== "visible") {
        new Notification(`📞 ${inc.customer} needs help (${inc.product})`, { body: inc.reason, requireInteraction: true });
      }
    } catch {}
  }

  function stopRinging() {
    if (ringTimer.current) window.clearInterval(ringTimer.current);
    if (missTimer.current) window.clearTimeout(missTimer.current);
    ringTimer.current = missTimer.current = null;
    navigator.vibrate?.(0);
  }

  async function start() {
    // A tap is needed before a page may play sound; ask for notifications and keep the screen awake too.
    audio.current = new (window.AudioContext || (window as any).webkitAudioContext)();
    await audio.current.resume();
    try { if ("Notification" in window && Notification.permission === "default") await Notification.requestPermission(); } catch {}
    try { wake.current = await (navigator as any).wakeLock?.request("screen"); } catch {}
    setStarted(true);
  }

  useEffect(() => {
    if (!started) return;
    let stop = false;
    let ws: WebSocket | null = null;
    const connect = () => {
      ws = new WebSocket(wsUrl(`/ws/oncall/${pack}`));
      ws.onopen = () => setOnline(true);
      ws.onclose = () => { setOnline(false); if (!stop) setTimeout(connect, 2000); };
      ws.onmessage = (m) => {
        const { event, data } = JSON.parse(m.data);
        if (event === "hello") setProduct(data.product);
        if (event === "incoming") startRinging(data as Incoming);
        if (event === "cancel") setIncoming((cur) => { if (cur && cur.sid === data.sid) { stopRinging(); return null; } return cur; });
      };
    };
    connect();
    const ping = window.setInterval(() => { try { ws?.send("ping"); } catch {} }, 20000);
    return () => { stop = true; window.clearInterval(ping); ws?.close(); stopRinging(); };
  }, [started, pack]);

  async function accept() {
    if (!incoming) return;
    stopRinging();
    const r = await api(`/api/oncall/${incoming.sid}/accept`, { method: "POST" });
    nav(r.agent_url);
  }

  async function decline() {
    if (!incoming) return;
    stopRinging();
    await api(`/api/oncall/${incoming.sid}/decline`, { method: "POST" }).catch(() => {});
    setNote(`You declined. The AI told ${incoming.customer} the team will follow up.`);
    setIncoming(null);
  }

  return (
    <div className="oncall">
      <header className="oncall-top">
        <div className="brand">ImplementAI <span className="muted">· On-call</span></div>
        {started && <span className={`badge ${online ? "pointer-on" : "pointer-off"}`}>{online ? "● On call" : "○ Connecting…"}</span>}
      </header>

      {!started ? (
        <div className="oncall-center">
          <div className="oncall-icon">📞</div>
          <h1>Be the on-call specialist</h1>
          <p className="muted">When the AI can't solve a customer's issue, this page rings. Tap Accept to join the live call.</p>
          <button className="primary big" onClick={start}>Start on-call</button>
          <p className="small muted">Allows sound, vibration and notifications, and keeps the screen awake.</p>
        </div>
      ) : incoming ? (
        <div className="oncall-center ringing" role="alert">
          <div className="oncall-icon pulse">📞</div>
          <div className="muted">Incoming call · {incoming.product}</div>
          <h1>{incoming.customer} needs help</h1>
          <p className="oncall-reason">{incoming.reason}</p>
          {incoming.ticket && <p className="small muted">Ticket {incoming.ticket}</p>}
          <div className="oncall-actions">
            <button className="oncall-btn decline" onClick={decline} aria-label="Decline">✕<span>Decline</span></button>
            <button className="oncall-btn accept" onClick={accept} aria-label="Accept">✓<span>Accept</span></button>
          </div>
        </div>
      ) : (
        <div className="oncall-center">
          <div className="oncall-icon idle">🟢</div>
          <h1>You're on call{product ? ` for ${product}` : ""}</h1>
          <p className="muted">Keep this page open. It will ring when a customer needs you.</p>
          {note && <p className="oncall-note">{note}</p>}
        </div>
      )}
    </div>
  );
}
