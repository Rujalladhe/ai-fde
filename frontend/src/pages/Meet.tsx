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

  // Who is talking: the AI from Agora's audio level of its voice, the customer from their mic measured here in 20 ms
  // slices. The server uses it so the AI never talks over anyone, to notice speech that recognition missed, and to
  // carry on after a noise cut the AI off.
  // Barge-in: ~200 ms after the customer starts talking over the AI, its voice is turned down here. Agora's own stop
  // takes ~0.8-1.2 s (measured), so without this the customer would hear the AI talk over them meanwhile.
  // Speech vs noise (measured on a call, 20 ms slices): a voice is ~0.1 and above 0.06 in 60-70% of slices; a TV in the
  // room + typing + a fan were 0.02-0.05 and above 0.06 in 0-37%. So the customer counts as talking only when most of
  // the last 8 slices are well above the room's noise level (2.5x), which keeps adapting, and about as loud as their own
  // voice (a TV after the browser's gain control was 0.42x the customer's voice; the customer cutting in was 0.72x).
  useEffect(() => {
    if (!joined) return;
    type Sp = { talking: boolean; start: number; lastLoud: number; loudSince: number };
    const ai: Sp = { talking: false, start: 0, lastLoud: 0, loudSince: 0 };
    const me: Sp = { talking: false, start: 0, lastLoud: 0, loudSince: 0 };
    let ducked = 0;     // when the AI was turned down for the customer (0 = normal volume)
    // Hush: the customer just did what the AI was explaining (the server saw it on screen), so the AI stops mid-sentence
    // like a person would. Muted here at once; Agora's interrupt stops the line itself a little later. The voice comes
    // back once the old line has really stopped (no AI sound for 120 ms, measured on its audio in 20 ms slices, after
    // the server sent the next line), so the next line ("Oh, you're already there…") is heard in full and nothing of
    // the old one leaks through. Agora's own volume meter lags ~300 ms, too slow for this.
    let hushed = 0, hushStopped = 0, aiSoundAt = 0;
    let aiAn: AnalyserNode | null = null, aiTrackId = "";
    const aiBuf = new Float32Array(1024);
    const onHush = (e: Event) => {
      const phase = (e as CustomEvent).detail?.phase;
      if (phase === "now") { hushed = Date.now(); hushStopped = 0; volume(0); }
      else if (phase === "stopped" && hushed) hushStopped = Date.now();
    };
    window.addEventListener("ai-hush", onHush);
    let voice = 0;      // how loud this customer's own voice is (learned while they talk and the AI is quiet)
    const slices: number[] = [];                     // mic level of the last 1.5 s, in 20 ms slices
    const send = (who: string, talking: boolean, ms = 0, extra: Record<string, unknown> = {}) =>
      fetch(`/api/sessions/${sid}/talk`, { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ who, talking, ms: Math.round(ms), ...extra }) }).catch(() => {});
    const volume = (v: number) => { try { agentAudio.current?.setVolume(v); } catch {} };
    const step = (sp: Sp, loud: boolean, minMs: number, now: number): "start" | "stop" | null => {
      if (loud) {
        if (!sp.loudSince) sp.loudSince = now;
        sp.lastLoud = now;
        if (!sp.talking && now - sp.loudSince >= minMs) { sp.talking = true; sp.start = sp.loudSince; return "start"; }
      } else {
        sp.loudSince = 0;
        if (sp.talking && now - sp.lastLoud > 700) { sp.talking = false; return "stop"; }
      }
      return null;
    };
    let ctx: AudioContext | null = null, an: AnalyserNode | null = null;
    const buf = new Float32Array(1024);              // ~21 ms at 48 kHz
    try {
      const track = call.current?.mic?.getMediaStreamTrack();
      if (track) {
        ctx = new AudioContext();
        an = ctx.createAnalyser(); an.fftSize = buf.length;
        ctx.createMediaStreamSource(new MediaStream([track])).connect(an);
        void ctx.resume();
      }
    } catch { an = null; }
    const micSlice = () => {
      if (!an || muted) return 0;
      an.getFloatTimeDomainData(buf);
      let sum = 0;
      for (const v of buf) sum += v * v;
      return Math.sqrt(sum / buf.length);
    };
    const id = window.setInterval(() => {
      const now = Date.now();
      let aiLevel = 0;
      try { aiLevel = agentAudio.current?.getVolumeLevel() ?? 0; } catch {}
      // The AI's voice (Agora measures it before the playback volume, so turning it down doesn't hide it).
      const a = step(ai, aiLevel > 0.03, 150, now);
      try {                                          // the AI's audio itself, 20 ms slices (for the hush)
        const tr = agentAudio.current?.getMediaStreamTrack();
        if (ctx && tr && tr.id !== aiTrackId) {
          aiTrackId = tr.id;
          aiAn = ctx.createAnalyser(); aiAn.fftSize = aiBuf.length;
          ctx.createMediaStreamSource(new MediaStream([tr])).connect(aiAn);
        }
        if (aiAn) {
          aiAn.getFloatTimeDomainData(aiBuf);
          let sum = 0;
          for (const v of aiBuf) sum += v * v;
          if (Math.sqrt(sum / aiBuf.length) > 0.01) aiSoundAt = now;
        }
      } catch { aiAn = null; }
      if (hushed) {
        const silentFor = now - (aiAn ? aiSoundAt : ai.lastLoud);
        if ((hushStopped && silentFor > 120) || now - hushed > 2500) {
          hushed = 0; hushStopped = 0; volume(ducked ? 10 : 100);
        }
      }
      if (a === "start") { send("ai", true); setAiSpeaking(true); }
      if (a === "stop") {
        send("ai", false, ai.lastLoud - ai.start, { quiet_ms: now - ai.lastLoud });
        setAiSpeaking(false);
        if (ducked) { if (!hushed) volume(100); ducked = 0; }
      }
      // The customer. Room noise and the AI's echo = the quieter 30% of the last 1.5 s (speech always has gaps between
      // words, so this keeps adapting even while someone talks). Nothing counts in the first 300 ms of an AI line,
      // while its echo starts.
      slices.push(micSlice());
      if (slices.length > 75) slices.shift();
      const floor = [...slices].sort((x, y) => x - y)[Math.floor(slices.length * 0.3)] ?? 0;
      const need = Math.max(0.05, floor * 2.5);
      const learning = ai.talking && now - ai.start < 300;
      const last8 = slices.slice(-8);
      const typical = [...last8].sort((x, y) => x - y)[4] ?? 0;
      // A TV or a colleague is speech too: it counts only if about as loud as this customer's own voice.
      const aiOn = ai.talking || now - ai.lastLoud < 400;
      const voiced = !learning && last8.filter((v) => v > need).length >= 5 && (!voice || typical >= 0.5 * voice);
      if (voiced && me.talking && !aiOn) voice = voice ? voice * 0.98 + typical * 0.02 : typical;
      const c = step(me, voiced, 0, now);
      if (c === "start") {
        const barge = ai.talking;
        send("customer", true, 0, { barge });
        if (barge && !ducked) { if (!hushed) volume(10); ducked = now; }
      }
      if (c === "stop") send("customer", false, me.lastLoud - me.start);
      // Stay turned down while the customer talks (Agora's stop took 0.5-2.6 s with its speaker lock). If they've gone
      // quiet and the AI is still talking, Agora decided it wasn't the customer's voice (a cough, a knock): bring the
      // AI back up. Never longer than 3 s: by then Agora has stopped the AI if it's going to.
      if (ducked && ai.talking && now - ai.lastLoud < 150 &&
          ((!me.talking && now - ducked > 800) || now - ducked > 3000)) {
        if (!hushed) volume(100);
        ducked = 0;
      }
    }, 20);
    return () => { window.clearInterval(id); window.removeEventListener("ai-hush", onHush); volume(100); void ctx?.close(); };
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
