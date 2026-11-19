import { useEffect, useRef, useState } from "react";
import { useParams } from "react-router-dom";
import { IAgoraRTCRemoteUser } from "agora-rtc-sdk-ng";
import { api } from "../lib/api";
import { Call, joinCall, leaveCall, startScreen, stopScreen } from "../lib/agora";
import { startFrameCapture } from "../lib/frames";
import { useSession } from "../lib/useSession";
import { Highlight, ModeBadge, Steps, Transcript } from "../components/Panels";
import { Markdown, downloadText } from "../components/Markdown";
import { FloatingHelper, useFloatingWindow } from "../components/FloatingHelper";
import { LangPicker } from "../components/LangPicker";
import { AgentGraph } from "../components/AgentGraph";

export default function Meet() {
  const { sid = "" } = useParams();
  const { session, guide, pointerConnected, runs } = useSession(sid);
  const call = useRef<Call | null>(null);
  const stopFrames = useRef<(() => void) | null>(null);
  const [joined, setJoined] = useState(false);
  const [joining, setJoining] = useState(false);
  const [sharing, setSharing] = useState(false);
  const [aiSpeaking, setAiSpeaking] = useState(false);
  const [humanIn, setHumanIn] = useState(false);
  const [muted, setMuted] = useState(false);
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");
  const [typed, setTyped] = useState("");
  const [showReport, setShowReport] = useState(true);
  const floating = useFloatingWindow();
  const [extensionVersion, setExtensionVersion] = useState<string | null>(null);
  useEffect(() => {
    // Tell our pointer extension which meeting this is (works without a page reload), and hear back from it.
    const onMsg = (e: MessageEvent) => {
      if (e.source === window && e.data?.source === "implementai-extension" && e.data.type === "paired" && e.data.sid === sid)
        setExtensionVersion(e.data.version || "?");
    };
    window.addEventListener("message", onMsg);
    const announce = () => window.postMessage({ source: "implementai-page", type: "pair", sid }, location.origin);
    announce();
    const t = window.setInterval(announce, 3000);
    return () => { window.removeEventListener("message", onMsg); window.clearInterval(t); };
  }, [sid]);

  useEffect(() => () => { stopFrames.current?.(); leaveCall(call.current); }, []);

  // Who is talking, from Agora's live audio levels: the AI's voice and the customer's mic. The server uses it so the
  // AI never talks over anyone, and to notice speech that recognition missed (wrong language, bad mic).
  useEffect(() => {
    if (!joined) return;
    type Sp = { talking: boolean; start: number; lastLoud: number; loudSince: number };
    const ai: Sp = { talking: false, start: 0, lastLoud: 0, loudSince: 0 };
    const me: Sp = { talking: false, start: 0, lastLoud: 0, loudSince: 0 };
    const send = (who: string, talking: boolean, ms = 0) =>
      fetch(`/api/sessions/${sid}/talk`, { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ who, talking, ms: Math.round(ms) }) }).catch(() => {});
    const step = (who: "ai" | "customer", sp: Sp, level: number, threshold: number, blocked: boolean) => {
      const now = Date.now();
      if (level > threshold && !blocked) {
        if (!sp.loudSince) sp.loudSince = now;
        sp.lastLoud = now;
        if (!sp.talking && now - sp.loudSince >= 150) {
          sp.talking = true; sp.start = sp.loudSince; send(who, true);
          if (who === "ai") setAiSpeaking(true);
        }
      } else {
        sp.loudSince = 0;
        if (sp.talking && now - sp.lastLoud > 700) {
          sp.talking = false; send(who, false, sp.lastLoud - sp.start);
          if (who === "ai") setAiSpeaking(false);
        }
      }
    };
    const id = window.setInterval(() => {
      let aiLevel = 0, micLevel = 0;
      try { aiLevel = agentAudio.current?.getVolumeLevel() ?? 0; } catch {}
      try { micLevel = muted ? 0 : call.current?.mic?.getVolumeLevel() ?? 0; } catch {}
      step("ai", ai, aiLevel, 0.03, false);
      // While the AI talks (and just after), the mic may pick up its echo: don't count that as the customer.
      step("customer", me, micLevel, 0.12, ai.talking || Date.now() - ai.lastLoud < 400);
    }, 100);
    return () => window.clearInterval(id);
  }, [joined, muted, sid]);

  const agentAudio = useRef<IAgoraRTCRemoteUser["audioTrack"] | null>(null);
  const onUser = (u: IAgoraRTCRemoteUser, kind: string, on: boolean) => {
    if (!call.current) return;
    if (u.uid === call.current.info.agent_uid && kind === "audio") agentAudio.current = on ? u.audioTrack || null : null;
    if (u.uid === call.current.info.human_uid && kind === "audio") setHumanIn(on);
  };

  async function join() {
    setError("");
    setJoining(true);
    try {
      call.current = await joinCall(sid, "customer", onUser);
      setJoined(true);
      await api(`/api/sessions/${sid}/agent/start`, { method: "POST" }).catch((e) => setError(`AI could not join: ${e.message}`));
    } catch (e: any) {
      setError(e.message || String(e));
    } finally {
      setJoining(false);
    }
  }

  async function share() {
    if (!call.current) return;
    try {
      const track = await startScreen(call.current, () => unshare());
      stopFrames.current = startFrameCapture(track.getMediaStreamTrack(), sid);
      setSharing(true);
      await api(`/api/sessions/${sid}/screen`, { method: "POST", json: { shared: true } });
    } catch (e: any) {
      if (!String(e?.message).includes("Permission denied")) setError(`Screen share failed: ${e.message}`);
    }
  }

  async function unshare() {
    stopFrames.current?.();
    stopFrames.current = null;
    if (call.current) await stopScreen(call.current);
    setSharing(false);
    await api(`/api/sessions/${sid}/screen`, { method: "POST", json: { shared: false } });
  }

  async function toggleMute() {
    if (!call.current?.mic) return;
    await call.current.mic.setEnabled(muted);
    setMuted(!muted);
  }

  async function leave() {
    stopFrames.current?.();
    if (sharing) await api(`/api/sessions/${sid}/screen`, { method: "POST", json: { shared: false } });
    await api(`/api/sessions/${sid}/agent/stop`, { method: "POST" }).catch(() => {});
    await leaveCall(call.current);
    call.current = null;
    setJoined(false);
    setSharing(false);
  }

  async function sendTyped(e: React.FormEvent) {
    e.preventDefault();
    if (!typed.trim()) return;
    const t = typed;
    setTyped("");
    await api(`/api/sessions/${sid}/chat`, { method: "POST", json: { text: t } }).catch((err) => setError(err.message));
  }

  if (!session) return <div className="page center muted">Loading meeting…</div>;

  return (
    <div className="meet">
      <header className="topbar">
        <div className="brand">ImplementAI <span className="muted">· help session</span></div>
        <div className="row">
          <span className={`badge ${pointerConnected ? "pointer-on" : "pointer-off"}`}
                title={pointerConnected ? "The pointer extension is listening to this meeting" : "Pointer extension not connected to this meeting"}>
            🎯 Highlighter {pointerConnected ? "on" : "off"}
          </span>
          <LangPicker sid={sid} value={session.language} onError={setError} />
          <ModeBadge mode={session.mode} />
        </div>
      </header>

      <main className="stage">
        {!joined ? (
          <div className="lobby card">
            <h1>Hi {session.customer_name} 👋</h1>
            {session.returning && <p className="badge">Welcome back! The AI remembers your last call ({session.returning.last_topic}).</p>}
            <p>An AI implementation engineer will guide you by voice. You'll share your screen, and it will tell you
              exactly where to click. You stay in control: it never clicks for you.</p>
            <button className="primary big" onClick={join} disabled={joining}>{joining ? "Joining…" : "Join the call"}</button>
            <p className="muted small">Your browser will ask to use your microphone.</p>
          </div>
        ) : (
          <div className="call-area">
            <div className={`avatar ${aiSpeaking ? "speaking" : ""}`}>
              <div className="orb" />
              <div>{session.agent_id ? (aiSpeaking ? "AI is speaking…" : "AI is listening") : "AI not in the call"}</div>
            </div>
            {humanIn && <div className="human-in">🙋 A specialist joined the call</div>}
            <div className="controls">
              {!sharing
                ? <button className="primary" onClick={share}>🖥 Share screen</button>
                : <button onClick={unshare}>Stop sharing</button>}
              <button onClick={toggleMute}>{muted ? "🔇 Unmute" : "🎙 Mute"}</button>
              <button onClick={() => api(`/api/sessions/${sid}/point`, { method: "POST", json: {} }).then((r) => setInfo(r.pointer_connected
                ? `Highlight sent to "${r.target}". Switch to the product tab to see it.`
                : `Highlight sent to "${r.target}", but the extension is not connected to this meeting. Reload the extension and this page.`)).catch((e) => setError(e.message))}>🎯 Test highlight</button>
              {floating.supported && !floating.win && (
                <button onClick={floating.open}>📌 Keep steps on top</button>
              )}
              <button onClick={() => api(`/api/sessions/${sid}/call-human`, { method: "POST" })}>🙋 Talk to a person</button>
              <button className="danger" onClick={leave}>Leave</button>
            </div>
            {!sharing && <div className="hint">Tip: click <b>Share screen</b> and pick the browser tab with the product.</div>}
            <div className="hint" role="status">{pointerConnected
              ? "✅ Highlighter connected. Ask \"where is it?\" and the AI will put a border around it on your screen."
              : extensionVersion
                ? "Highlighter found, connecting to this meeting…"
                : <>Highlights on your screen need the ImplementAI Pointer extension. Without it, use <b>📌 Keep steps on top</b>.</>}</div>
            <form className="typed" onSubmit={sendTyped}>
              <input value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="Or type a message to the AI…" aria-label="Message to the AI" />
              <button type="submit">Send</button>
            </form>
          </div>
        )}
        {error && <div className="error" role="alert">{error}</div>}
        {info && <div className="hint" role="status">{info}</div>}
      </main>

      <aside className="side">
        <section>
          <h3>{guide ? guide.title : "Your steps"}</h3>
          <Steps session={session} guide={guide} />
        </section>
        <Highlight session={session} />
        {runs.find((r) => r.graph === "investigate" && r.status === "running") && (
          <AgentGraph run={runs.find((r) => r.graph === "investigate" && r.status === "running")!} compact />
        )}
        {session.ticket && (
          <section className="ticket">🎫 Ticket <b>{session.ticket.key || session.ticket.local_id}</b> created</section>
        )}
        <section className="grow">
          <h3>Conversation</h3>
          <Transcript lines={session.transcript} />
        </section>
      </aside>

      {floating.win && <FloatingHelper win={floating.win} session={session} guide={guide} />}

      {session.report && showReport && (
        <div className="modal" role="dialog" aria-label="Session report">
          <div className="card report">
            <Markdown text={session.report} />
            {runs.find((r) => r.graph === "reflect") && <AgentGraph run={runs.find((r) => r.graph === "reflect")!} />}
            <div className="row">
              <button className="primary" onClick={() => downloadText(`report-${sid}.md`, session.report!)}>Download report</button>
              <button onClick={() => window.print()}>Print / PDF</button>
              <button onClick={() => setShowReport(false)}>Close</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
