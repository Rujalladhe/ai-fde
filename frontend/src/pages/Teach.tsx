import { FormEvent, ReactNode, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { IAgoraRTCRemoteUser, IRemoteAudioTrack } from "agora-rtc-sdk-ng";
import { api, Doubt, Fact, Guide, Pack, Step, TeachAction } from "../lib/api";
import { Call, joinCall, leaveCall, startScreen, stopScreen } from "../lib/agora";
import { startFrameCapture } from "../lib/frames";
import { useSession } from "../lib/useSession";
import { useCamera } from "../lib/useCamera";
import { AgentGraph } from "../components/AgentGraph";
import { LangPicker } from "../components/LangPicker";
import { FloatingHelper, useFloatingWindow } from "../components/FloatingHelper";
import { AiPerson } from "../components/meet/AiPerson";
import { Icon, IconName } from "../components/meet/Icon";
import { Avatar, ChatList, Logo, Notice, Person, SelfVideo, Tile } from "./Meet";
import "../meet.css";
import "../teach.css";

/*
 * Teach mode as a meeting of its own (Rujal: "like a real meeting where we're teaching it; professional like our
 * normal one, but a little different so it feels like a new product; light white; an End button; the small box while
 * sharing the screen"). Same building blocks as the customer meeting (meet.css), light (teach.css).
 */

const AI_NAME = "AI apprentice";
type Panel = "questions" | "recorded" | "chat" | "info";
const PANELS: { id: Panel; icon: IconName; label: string }[] = [
  { id: "questions", icon: "help", label: "The AI's questions" },
  { id: "recorded", icon: "history", label: "What you did" },
  { id: "chat", icon: "chat", label: "Conversation" },
  { id: "info", icon: "info", label: "Session details" },
];

function Brand() {
  return <div className="tc-brand"><Logo /><span className="tc-badge">Teach</span></div>;
}

/** /teach: pick the product and name what you're going to show. */
export function TeachStart() {
  const [packs, setPacks] = useState<Pack[]>([]);
  const [packId, setPackId] = useState("invoiceflow");
  const [title, setTitle] = useState("");
  const [name, setName] = useState("Rujal");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const nav = useNavigate();
  useEffect(() => { api<Pack[]>("/api/packs").then(setPacks).catch((e) => setError(e.message)); }, []);
  async function start(e: FormEvent) {
    e.preventDefault();
    setBusy(true); setError("");
    try {
      const s = await api("/api/teach", { method: "POST", json: { pack_id: packId, title, expert_name: name } });
      nav(`/teach/${s._id}`);
    } catch (err: any) { setError(err.message); setBusy(false); }
  }
  return (
    <div className="gm-lobby tc tc-page">
      <header className="gm-lobby-top"><Brand /><Link className="tc-link" to="/">Home</Link></header>
      <main className="tc-start">
        <section className="tc-start-intro">
          <span className="tc-eyebrow"><Icon name="school" size={16} /> Teach mode</span>
          <h1>Teach the AI something new</h1>
          <p>Show it once, the way you'd onboard a new colleague. Share your screen, do the task and talk it through.
            The AI watches, asks about anything it doesn't understand yet, and turns your demo into a guide it can walk
            every customer through, in any language.</p>
          <ol className="tc-steps">
            <li><b>1</b><span>Join the call. The AI first asks what this is for.</span></li>
            <li><b>2</b><span>Share the product's tab and do the task once, saying why.</span></li>
            <li><b>3</b><span>Answer its questions. It asks in your pauses, never over you.</span></li>
            <li><b>4</b><span>Review the guide it writes, then publish it.</span></li>
          </ol>
        </section>
        <form className="tc-card" onSubmit={start}>
          <h2>New teaching session</h2>
          <label>Product
            <select value={packId} onChange={(e) => setPackId(e.target.value)}>
              {packs.map((p) => <option key={p._id} value={p._id}>{p.name}</option>)}
            </select>
          </label>
          <label>What are you going to show?
            <input value={title} placeholder="e.g. Outbound calls" onChange={(e) => setTitle(e.target.value)} />
          </label>
          <label>Your name<input value={name} onChange={(e) => setName(e.target.value)} /></label>
          <button className="tc-primary" type="submit" disabled={!title.trim() || busy}>
            {busy ? <><span className="gm-spinner light" /> Starting…</> : "Start teaching"}
          </button>
          {error && <p className="tc-error" role="alert">{error}</p>}
        </form>
      </main>
    </div>
  );
}

/** /teach/:sid: the teaching call → the agents write the guide → the expert approves it. */
export default function Teach() {
  const { sid = "" } = useParams();
  const { session, runs, actions, pointerConnected } = useSession(sid);
  const call = useRef<Call | null>(null);
  const stopFrames = useRef<(() => void) | null>(null);
  const screenEl = useRef<HTMLDivElement>(null);
  const aiTrack = useRef<IRemoteAudioTrack | null>(null);
  const aiLevel = useRef(0);
  const [joined, setJoined] = useState(false);
  const [joining, setJoining] = useState(false);
  const [ended, setEnded] = useState(false);
  const [sharing, setSharing] = useState(false);
  const [aiIn, setAiIn] = useState(false);
  const [aiSpeaking, setAiSpeaking] = useState(false);
  const [meSpeaking, setMeSpeaking] = useState(false);
  const [muted, setMuted] = useState(false);
  const [captions, setCaptions] = useState(true);
  const [panel, setPanel] = useState<Panel | null>(() => (window.innerWidth >= 1100 ? "questions" : null));
  const [confirmEnd, setConfirmEnd] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [now, setNow] = useState(() => new Date());
  const cam = useCamera();
  const floating = useFloatingWindow();
  useTalkReporter(sid, call, aiTrack, joined, { aiLevel, onAi: setAiSpeaking, onMe: setMeSpeaking });

  useEffect(() => {   // pair the extension with this session, so it records clicks on the product tab
    const announce = () => window.postMessage({ source: "implementai-page", type: "pair", sid }, location.origin);
    announce();
    const t = window.setInterval(announce, 3000);
    return () => window.clearInterval(t);
  }, [sid]);
  useEffect(() => () => { stopFrames.current?.(); leaveCall(call.current); }, []);
  useEffect(() => { void cam.start(); }, []);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const id = window.setInterval(() => setNow(new Date()), 10_000);
    return () => window.clearInterval(id);
  }, []);
  // The call comes along to the product's tab: Chrome opens the small floating box when a page in a call is left.
  useEffect(() => {
    if (!joined || !floating.supported) return;
    const ms = navigator.mediaSession as any;
    try { ms?.setActionHandler("enterpictureinpicture", () => { void floating.open("Teaching the AI").catch(() => {}); }); } catch { /* older Chrome */ }
    return () => { try { ms?.setActionHandler("enterpictureinpicture", null); } catch { /* older Chrome */ } };
  }, [joined]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {   // your presentation, shown back to you
    const t = call.current?.screen;
    if (sharing && t && screenEl.current) t.play(screenEl.current, { fit: "contain" });
  }, [sharing]);

  const onUser = (u: IAgoraRTCRemoteUser, kind: string, on: boolean) => {
    if (call.current && u.uid === call.current.info.agent_uid && kind === "audio") {
      setAiIn(on);
      aiTrack.current = on ? u.audioTrack || null : null;
    }
  };

  async function join() {
    setError(""); setJoining(true); setEnded(false);
    try {
      call.current = await joinCall(sid, "customer", onUser, { onAiSilent: aiSilent });
      if (muted) await call.current.mic?.setEnabled(false);
      setJoined(true);
      await api(`/api/sessions/${sid}/agent/start`, { method: "POST" })
        .catch((e) => setError(`The AI could not join (recording still works): ${e.message}`));
    } catch (e: any) { setError(e.message || String(e)); } finally { setJoining(false); }
  }
  // The AI joined but no sound came from it (lib/agora.ts): the server swaps in a new one with the same first words.
  function aiSilent() {
    api<{ skipped?: string }>(`/api/sessions/${sid}/agent/silent`, { method: "POST" })
      .then((r) => { if (r.skipped === "gave up") setError("The AI's voice isn't coming through. Leave and join again."); })
      .catch(() => {});
  }
  async function share() {
    if (!call.current) return;
    try {
      const track = await startScreen(call.current, () => unshare());
      stopFrames.current = startFrameCapture(track.getMediaStreamTrack(), sid, 1000);
      setSharing(true);
      void floating.open("Teaching the AI").catch(() => {});   // the small box comes along to the product's tab
      await api(`/api/sessions/${sid}/screen`, { method: "POST", json: { shared: true } });
    } catch (e: any) { if (!String(e?.message).includes("Permission denied")) setError(`Screen share failed: ${e.message}`); }
  }
  async function unshare() {
    stopFrames.current?.(); stopFrames.current = null;
    if (call.current) await stopScreen(call.current);
    setSharing(false);
    await api(`/api/sessions/${sid}/screen`, { method: "POST", json: { shared: false } }).catch(() => {});
  }
  async function toggleMute() {
    const mic = call.current?.mic;
    if (!mic) { setMuted((m) => !m); return; }   // in the green room: join muted or not
    await mic.setEnabled(muted);
    setMuted(!muted);
  }
  async function mark() {
    await api(`/api/teach/${sid}/mark`, { method: "POST", json: {} }).catch((e) => setError(e.message));
  }
  async function bringBack() {
    await api(`/api/sessions/${sid}/agent/start`, { method: "POST" }).catch((e) => setError(e.message));
  }
  async function leave() {
    floating.close();
    if (sharing) await unshare();
    await api(`/api/sessions/${sid}/agent/stop`, { method: "POST" }).catch(() => {});
    await leaveCall(call.current); call.current = null; setJoined(false);
  }
  /** Done teaching: if the AI still has questions it asks them first (status "questions", the call stays on);
   *  otherwise, or with skip ("Write the guide now"), the guide gets written. */
  async function finish(skip = false) {
    setError(""); setBusy(true);
    try {
      const r = await api<{ status: string }>(`/api/teach/${sid}/finish`, { method: "POST", json: { skip_questions: skip } });
      if (r.status === "drafting" && !skip) await leave();
    } catch (e: any) { setError(e.message); } finally { setBusy(false); }
  }
  /** End: leave the call. What was shown so far becomes the guide (nothing recorded: just leave). */
  async function end() {
    setConfirmEnd(false);
    if (actions.length && (status === "recording" || status === "questions")) await finish(true);
    await leave();
    setEnded(true);
  }

  const status = session?.teach?.status || "recording";
  const prevStatus = useRef(status);
  useEffect(() => {   // the questions are done (or skipped): let the AI finish its last line, then hang up
    const was = prevStatus.current;
    prevStatus.current = status;
    if (was === "questions" && status === "drafting" && call.current) {
      const t = window.setTimeout(() => { void leave(); }, 4500);
      return () => window.clearTimeout(t);
    }
  }, [status]);   // eslint-disable-line react-hooks/exhaustive-deps

  if (!session) return <div className="gm-loading tc"><span className="gm-spinner" /> Loading…</div>;
  const me = session.customer_name || "You";
  const title = session.teach?.title || "New guide";
  const learnRun = runs.find((r) => r.graph === "learn");
  const doubts = session.teach?.doubts || [];
  const left = doubts.filter((d) => d.status === "open" || (d.status === "asked" && d.asks < 2)).length;
  const live = status === "recording" || status === "questions";

  // ---------- after the call: the agents write the guide, the expert approves it ----------
  if (!live) {
    return (
      <div className="tc tc-page">
        <header className="tc-head"><Brand /><span className="tc-head-title">{title}</span><Link className="tc-link" to="/">Home</Link></header>
        <main className="tc-after">
          {(status === "drafting" || status === "failed") && (
            <>
              <h1>{status === "failed" ? "The guide couldn't be written" : "Writing your guide"}</h1>
              <p>{status === "failed" ? "Try again, or record a bit more." :
                "A team of agents turns your demo and your answers into steps, and checks each one against your screens."}</p>
              <div className="card">{learnRun ? <AgentGraph run={learnRun} /> : <div className="muted">Starting the learning team…</div>}</div>
              {status === "failed" && (
                <div className="row">
                  <button className="tc-primary" onClick={() => finish(true)}>Try again</button>
                  <button className="tc-ghost" onClick={() => api(`/api/teach/${sid}/resume`, { method: "POST" })}>Record more</button>
                </div>
              )}
            </>
          )}
          {status === "draft" && (
            <>
              <h1>Review the guide</h1>
              <p>Edit anything that's off, then publish it. Every customer who needs it gets guided this way.</p>
              <DraftEditor sid={sid} run={learnRun} />
            </>
          )}
          {status === "published" && (
            <div className="card stack tc-done-card">
              <span className="tc-big"><Icon name="school" size={30} /></span>
              <h1>The AI learned it</h1>
              <p className="muted">The guide is live. Every customer who needs it gets guided step by step, in their own
                language, with the circled screenshots from your demo.</p>
              <div className="row">
                <Link className="tc-primary" to="/" style={{ textDecoration: "none" }}>Start a help session</Link>
                <Link className="tc-ghost" to="/learning" style={{ textDecoration: "none" }}>What the AI learned</Link>
              </div>
            </div>
          )}
          {error && <p className="tc-error" role="alert">{error}</p>}
        </main>
      </div>
    );
  }

  // ---------- the green room ----------
  if (!joined) {
    return (
      <div className="gm-lobby tc tc-page">
        <header className="gm-lobby-top">
          <Brand />
          <div className="gm-lobby-me"><span>{me}</span><Avatar name={me} size="sm" /></div>
        </header>
        <main className="gm-lobby-main">
          <div className="gm-preview">
            {cam.stream ? <SelfVideo stream={cam.stream} />
              : <div className="gm-preview-off">{cam.starting ? "Camera is starting" : cam.error || "Camera is off"}</div>}
            <div className="gm-preview-name">{me}</div>
            <div className="gm-preview-ctrls">
              <button className={`gm-round ${muted ? "is-off" : ""}`} onClick={toggleMute}
                      aria-label={muted ? "Turn on microphone" : "Turn off microphone"}>
                <Icon name={muted ? "micOff" : "mic"} />
              </button>
              <button className={`gm-round ${cam.on || cam.starting ? "" : "is-off"}`} onClick={() => cam.toggle()}
                      aria-label={cam.on ? "Turn off camera" : "Turn on camera"}>
                <Icon name={cam.on || cam.starting ? "cam" : "camOff"} />
              </button>
            </div>
          </div>
          <div className="gm-ready">
            <span className="tc-eyebrow"><Icon name="school" size={16} /> {ended ? "You left the session" : "Teaching session"}</span>
            <h1>{ended ? "Back to teaching?" : "Ready to teach?"}</h1>
            <p className="gm-ready-topic">{title}</p>
            <div className="gm-ready-who">
              <span className="gm-mini-ai"><AiPerson level={aiLevel} /></span>
              Your AI apprentice is ready to learn
            </div>
            <button className="gm-join" onClick={join} disabled={joining}>
              {joining ? <><span className="gm-spinner light" /> Joining…</> : ended ? "Rejoin" : "Join and start teaching"}
            </button>
            {actions.length > 0 && (
              <button className="tc-ghost" onClick={() => finish(true)} disabled={busy}>
                <Icon name="doneAll" size={18} /> Write the guide from what's recorded ({actions.length})
              </button>
            )}
            <p className="gm-fine">It asks what this is for first. Then share the product's tab, do the task once and say
              why. It asks about anything unclear in your pauses.</p>
            <p className="tc-recorder"><span className={`gm-dot ${pointerConnected ? "on" : ""}`} />
              {pointerConnected ? "Click recorder connected" : "Click recorder not connected: use Mark step after each step"}</p>
            {error && <p className="gm-lobby-error" role="alert">{error}</p>}
          </div>
        </main>
      </div>
    );
  }

  // ---------- in the call ----------
  const lines = session.transcript;
  const last = lines[lines.length - 1];
  const who = (role: string) => (role === "ai" ? AI_NAME : role === "expert" || role === "customer" ? "You" : role);
  const aiHere = !!session.agent_id && aiIn;
  const aiTile = (
    <Tile key="ai" name={AI_NAME} tag speaking={aiSpeaking && aiHere}>
      <AiPerson level={aiLevel} speaking={aiSpeaking} />
      {!aiHere && <div className="gm-tile-status">{session.agent_id ? <><span className="gm-spinner light" /> Joining…</> : "Not in the call"}</div>}
    </Tile>
  );
  const selfTile = (
    <Tile key="me" name="You" muted={muted} speaking={meSpeaking && !muted} className="is-self">
      {cam.stream ? <SelfVideo stream={cam.stream} /> : <Avatar name={me} />}
    </Tile>
  );
  const notices: ReactNode[] = [];
  if (!sharing) notices.push(
    <Notice key="share" icon="present" action={{ label: "Present now", onClick: share }}>
      Share the product's tab so the AI can watch what you do
    </Notice>);
  if (status === "questions") notices.push(
    <Notice key="q" icon="help" action={{ label: "Write the guide now", onClick: () => void finish(true) }}>
      {left > 0 ? `The AI has ${left} question${left === 1 ? "" : "s"} before it writes the guide` : "Wrapping up…"}
    </Notice>);
  if (!session.agent_id) notices.push(
    <Notice key="ai" icon="sparkle" action={{ label: "Bring it back", onClick: () => void bringBack() }}>
      The AI isn't in the call. Recording still works
    </Notice>);
  if (!pointerConnected && sharing) notices.push(
    <Notice key="rec" icon="flag" action={{ label: "Mark step", onClick: () => void mark() }}>
      Click recorder is off: mark each step yourself
    </Notice>);

  return (
    <>
      <div className="gm tc">
        <div className="gm-body">
          <main className="gm-main">
            {sharing ? (
              <div className="gm-stage is-present">
                <div className="gm-tile gm-presenting">
                  <div ref={screenEl} className="gm-screen" />
                  <div className="gm-present-bar">
                    <Icon name="present" size={18} />
                    <span>You're showing your screen to the AI</span>
                    <button onClick={unshare}>Stop presenting</button>
                  </div>
                </div>
                <div className="gm-strip">{aiTile}{selfTile}</div>
              </div>
            ) : (
              <div className="gm-stage is-solo">
                {aiTile}
                <div className="gm-pip">{selfTile}</div>
              </div>
            )}

            {notices.length > 0 && <div className="gm-notices">{notices}</div>}

            {captions && last && (
              <div className={`gm-captions ${sharing ? "" : "beside-pip"}`}>
                <span className="gm-cap-face">
                  {last.role === "ai" ? <span className="gm-mini-ai"><AiPerson level={aiLevel} /></span> : <Avatar name={me} size="sm" />}
                </span>
                <div><b>{who(last.role)}</b><p>{captionTail(last.text)}</p></div>
              </div>
            )}

            {error && (
              <div className="gm-snack is-error" role="alert">
                <Icon name="error" size={20} /><span>{error}</span>
                <button aria-label="Dismiss" onClick={() => setError("")}><Icon name="close" size={18} /></button>
              </div>
            )}
          </main>

          {panel && (
            <aside className="gm-panel" aria-label={PANELS.find((p) => p.id === panel)!.label}>
              <header className="gm-panel-head">
                <h2>{PANELS.find((p) => p.id === panel)!.label}</h2>
                <button className="gm-x" aria-label="Close" onClick={() => setPanel(null)}><Icon name="close" /></button>
              </header>
              {panel === "questions" && (
                <div className="gm-panel-body">
                  <p className="tc-intro">The AI asks in your pauses, never over you, until it has no doubts left. Skip
                    any that don't matter.</p>
                  <Doubts sid={sid} doubts={doubts} />
                </div>
              )}
              {panel === "recorded" && (
                <div className="gm-panel-body">
                  <p className="tc-intro">Every click and value you type on the product's tab, with the screen before it.</p>
                  <Timeline actions={actions} />
                  <button className="gm-text-btn" onClick={mark}><Icon name="flag" size={18} /> Mark a step yourself</button>
                </div>
              )}
              {panel === "chat" && (
                <div className="gm-panel-body gm-chat">
                  <ChatList lines={lines} who={who} />
                </div>
              )}
              {panel === "info" && (
                <div className="gm-panel-body">
                  <section className="gm-sec"><h3>Teaching</h3><p>{title}</p></section>
                  <section className="gm-sec">
                    <h3>In the call</h3>
                    <ul className="gm-people">
                      <Person name={`${me} (You)`} sub={sharing ? "Presenting" : "Teaching"} muted={muted}
                              speaking={meSpeaking && !muted} face={<Avatar name={me} size="sm" />} />
                      <Person name={AI_NAME} sub="Learning" speaking={aiSpeaking}
                              face={<span className="gm-mini-ai"><AiPerson level={aiLevel} /></span>} />
                    </ul>
                  </section>
                  <section className="gm-sec">
                    <h3>The AI's language</h3>
                    <LangPicker sid={sid} value={session.language} onError={setError} />
                  </section>
                  <section className="gm-sec">
                    <h3>Click recorder</h3>
                    <p className="gm-status"><span className={`gm-dot ${pointerConnected ? "on" : ""}`} />
                      {pointerConnected ? "Connected" : "Not connected"}</p>
                    <p className="gm-note">{pointerConnected ? "Your clicks and typing on the product's tab are recorded."
                      : "Install the ImplementAI extension, or press Mark step after each step."}</p>
                  </section>
                </div>
              )}
            </aside>
          )}
        </div>

        <footer className="gm-bar">
          <div className="gm-bar-left">
            <span>{now.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}</span>
            <span className="gm-sep" />
            <span className="gm-title">{title}</span>
            <span className={`tc-rec ${status === "questions" ? "is-asking" : ""}`}>
              <i />{status === "questions" ? "AI asking" : `Recording · ${actions.length}`}
            </span>
          </div>

          <div className="gm-bar-center">
            <button className={`gm-btn ${muted ? "is-off" : ""}`} onClick={toggleMute}
                    aria-label={muted ? "Turn on microphone" : "Turn off microphone"} data-tip={muted ? "Turn on microphone" : "Turn off microphone"}>
              <Icon name={muted ? "micOff" : "mic"} />
            </button>
            <button className={`gm-btn gm-opt ${cam.on || cam.starting ? "" : "is-off"}`} onClick={() => cam.toggle()}
                    aria-label={cam.on ? "Turn off camera" : "Turn on camera"} data-tip={cam.on ? "Turn off camera" : "Turn on camera"}>
              <Icon name={cam.on || cam.starting ? "cam" : "camOff"} />
            </button>
            <button className={`gm-btn ${sharing ? "is-on" : ""}`} onClick={sharing ? unshare : share}
                    aria-label={sharing ? "Stop presenting" : "Present now"} data-tip={sharing ? "Stop presenting" : "Present now"}>
              <Icon name={sharing ? "presentOff" : "present"} />
            </button>
            {floating.supported && (
              <button className={`gm-btn gm-opt ${floating.win ? "is-on" : ""}`} aria-pressed={!!floating.win}
                      onClick={() => (floating.win ? floating.close() : void floating.open("Teaching the AI").catch(() => {}))}
                      aria-label="Pop out the call" data-tip={floating.win ? "Close the small call box" : "Pop out: a small call box on top"}>
                <Icon name="popout" />
              </button>
            )}
            <button className={`gm-btn gm-opt ${captions ? "is-on" : ""}`} aria-pressed={captions} onClick={() => setCaptions((c) => !c)}
                    aria-label="Captions" data-tip={captions ? "Turn off captions" : "Turn on captions"}>
              <Icon name="cc" />
            </button>
            <button className="gm-btn gm-opt" onClick={mark} aria-label="Mark a step" data-tip="Mark a step">
              <Icon name="flag" />
            </button>
            {status === "recording" ? (
              <button className="tc-done" onClick={() => finish()} disabled={busy || actions.length === 0}
                      title={actions.length ? "The AI asks what's still unclear, then writes the guide" : "Do at least one step first"}>
                <Icon name="doneAll" size={20} /><span>Done teaching</span>
              </button>
            ) : (
              <button className="tc-done" onClick={() => finish(true)} disabled={busy}>
                <Icon name="doneAll" size={20} /><span>Write the guide now</span>
              </button>
            )}
            <button className="gm-btn gm-leave" onClick={() => setConfirmEnd(true)} aria-label="End teaching" data-tip="End teaching">
              <Icon name="callEnd" />
            </button>
          </div>

          <div className="gm-bar-right">
            {PANELS.map((p) => (
              <button key={p.id} className={`gm-ibtn ${panel === p.id ? "is-on" : ""}`} aria-pressed={panel === p.id}
                      aria-label={p.label} data-tip={p.label} onClick={() => setPanel(panel === p.id ? null : p.id)}>
                <Icon name={p.icon} />
                {p.id === "questions" && left > 0 && <span className="gm-count">{left}</span>}
                {p.id === "recorded" && actions.length > 0 && <span className="gm-count">{actions.length}</span>}
              </button>
            ))}
          </div>
        </footer>
      </div>

      {confirmEnd && (
        <div className="gm-modal tc" role="dialog" aria-modal="true" aria-label="End teaching">
          <div className="gm-modal-card">
            <h2 style={{ margin: 0, fontWeight: 500 }}>End teaching?</h2>
            <p className="muted" style={{ marginBottom: 0 }}>{actions.length
              ? `You'll leave the call, and the AI writes the guide from the ${actions.length} step${actions.length === 1 ? "" : "s"} you showed. You can record more later.`
              : "Nothing was recorded yet, so there's no guide to write. You can rejoin any time."}</p>
            <div className="gm-modal-actions">
              <button className="tc-ghost" onClick={() => setConfirmEnd(false)}>Keep teaching</button>
              <button className="tc-primary" style={{ background: "#dc2626" }} onClick={() => void end()}>End teaching</button>
            </div>
          </div>
        </div>
      )}

      {floating.win && (
        <FloatingHelper win={floating.win} session={session} guide={null} assistant={AI_NAME} me={me}
                        aiLevel={aiLevel} aiSpeaking={aiSpeaking && aiHere} face={null}
                        camStream={cam.stream} meSpeaking={meSpeaking} muted={muted} sharing={sharing} copy={null}
                        theme="light" youLabel="You" leaveLabel="End teaching"
                        status={status === "questions"
                          ? <><Icon name="help" size={14} /> {left} question{left === 1 ? "" : "s"} left</>
                          : <><i /> Recording · {actions.length} step{actions.length === 1 ? "" : "s"}</>}
                        onMute={() => void toggleMute()} onStopShare={() => void unshare()} onLeave={() => void end()} />
      )}
    </>
  );
}

function captionTail(text: string) {
  if (text.length <= 220) return text;
  const cut = text.slice(-220);
  return "…" + cut.slice(cut.indexOf(" ") + 1);
}

/** What the AI still wants to know, what it asked, and what it learned. Skip = "doesn't matter, don't ask". */
function Doubts({ sid, doubts }: { sid: string; doubts: Doubt[] }) {
  if (!doubts.length) return <div className="gm-empty">No questions yet. They appear as the AI watches.</div>;
  const order = { asked: 0, open: 1, answered: 2, skipped: 3 } as const;
  const rows = [...doubts].sort((a, b) => order[a.status] - order[b.status] || a.ts - b.ts);
  const mark = { open: "?", asked: "?", answered: "✓", skipped: "–" } as const;
  return (
    <ul className="tc-qs">
      {rows.map((d) => (
        <li key={d.id} className={`tc-q ${d.status}`}>
          <span className="tc-q-mark" aria-hidden>{mark[d.status]}</span>
          <div className="tc-q-body">
            {d.status === "asked" && <span className="tc-q-tag">Asking now</span>}
            <span className="tc-q-text">{d.q}</span>
            {d.status === "answered" && d.answer && <span className="tc-q-answer">{d.answer}</span>}
            {(d.status === "open" || d.status === "asked") && (
              <button className="tc-q-skip" onClick={() => api(`/api/teach/${sid}/doubts/${d.id}/skip`, { method: "POST" })}>Skip</button>
            )}
          </div>
        </li>
      ))}
    </ul>
  );
}

/** Who is talking (the expert's mic, the AI's voice), for the server: the AI asks only in the expert's pauses,
 *  never over them (POST /talk, like the meeting page; without it the server can only guess from the transcript).
 *  The expert can always cut the AI off (Rujal, call 81181927: "when I talk, he should shut up"). Agora doesn't stop
 *  the AI on sound (agent.interruption), so when their voice keeps going over the AI for BARGE_MS this page turns the
 *  AI down at once and asks the server to stop it (voice.barge_in -> Agora's interrupt). Their voice must be clearly
 *  louder than the AI's own sound leaking from the speakers into the mic. Also drives the meeting's speaking rings and
 *  the AI's mouth (ui). */
function useTalkReporter(sid: string, call: { current: Call | null }, aiTrack: { current: IRemoteAudioTrack | null }, on: boolean,
                         ui?: { aiLevel?: { current: number }; onAi?: (talking: boolean) => void; onMe?: (talking: boolean) => void }) {
  useEffect(() => {
    if (!on) return;
    type Sp = { talking: boolean; loudSince: number; lastLoud: number; start: number };
    const me: Sp = { talking: false, loudSince: 0, lastLoud: 0, start: 0 };
    const ai: Sp = { talking: false, loudSince: 0, lastLoud: 0, start: 0 };
    const BARGE_MS = 400;
    const STUCK_MS = 30000;   // "talking" this long without one pause is the room (a fan, mic gain), not the expert
    let ducked = false, bargeAsked = false;
    let echo = 0;          // how loud the AI sounds in the expert's mic while they're quiet (learned)
    // The room's own level (fan, hum, the mic's auto-gain), learned all the time: down fast, up slowly. Only a voice
    // well above it is the expert (seen live, 8e80fbeb: the mic never dropped below a fixed 0.05, so the expert was
    // "talking" non-stop, the greeting was cut off and no reply was ever said).
    let floor = -1;
    const send = (who: string, talking: boolean, ms = 0, extra: Record<string, unknown> = {}) =>
      fetch(`/api/sessions/${sid}/talk`, { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ who, talking, ms: Math.round(ms), ...extra }) }).catch(() => {});
    const volume = (v: number) => { try { aiTrack.current?.setVolume(v); } catch {} };
    const shown = (who: string, talking: boolean) => (who === "ai" ? ui?.onAi : ui?.onMe)?.(talking);
    const step = (who: string, sp: Sp, loud: boolean, minMs: number, now: number) => {
      if (loud && sp.talking && sp.loudSince && now - sp.loudSince > STUCK_MS) {
        // Never a pause in 30 s: not a person. Stop "talking", and count this level as the room from now on.
        sp.talking = false; sp.loudSince = 0; void send(who, false, now - sp.start); shown(who, false);
        if (who === "customer") { floor = Math.max(floor, lastMine); bargeAsked = false; }
        return;
      }
      if (loud) {
        if (!sp.loudSince) sp.loudSince = now;
        sp.lastLoud = now;
        if (!sp.talking && now - sp.loudSince >= minMs) {
          sp.talking = true; sp.start = sp.loudSince; shown(who, true);
          void send(who, true, 0, who === "customer" && ai.talking ? { barge: true } : {});
        }
      } else {
        sp.loudSince = 0;
        if (sp.talking && now - sp.lastLoud > 700) {
          sp.talking = false; shown(who, false); void send(who, false, sp.lastLoud - sp.start);
          if (who === "customer") bargeAsked = false;
        }
      }
    };
    let lastMine = 0;
    const t = window.setInterval(() => {
      const now = Date.now();
      let mine = 0, its = 0;
      try { mine = call.current?.mic?.getVolumeLevel() ?? 0; } catch {}
      try { its = aiTrack.current?.getVolumeLevel() ?? 0; } catch {}
      if (ui?.aiLevel) ui.aiLevel.current = its;
      lastMine = mine;
      floor = floor < 0 ? mine : mine < floor ? floor * 0.8 + mine * 0.2
        : me.talking || ai.talking ? floor : floor * 0.995 + mine * 0.005;     // (up only while nobody talks)
      step("ai", ai, its > 0.03, 150, now);
      if (ai.talking && !me.talking && !ducked) echo = echo ? echo * 0.95 + mine * 0.05 : mine;
      // While the AI talks, its voice can leak into the mic: only a voice well above that leak is the expert. And
      // always well above the room's own level.
      const need = Math.max(ai.talking ? Math.max(0.08, echo * 2.5) : 0.05, floor * 2.5 + 0.02);
      step("customer", me, mine > need, 200, now);
      // Over the AI = they started talking after it began (a sound already there isn't someone talking over it).
      const over = me.talking && ai.talking && me.start >= ai.start;
      if (over && !ducked) { ducked = true; volume(10); }
      if (over && !bargeAsked && me.lastLoud - me.start >= BARGE_MS) {
        bargeAsked = true;
        void send("customer", true, me.lastLoud - me.start, { barge: true, interrupt: true });
      }
      if (ducked && (!ai.talking || (!me.talking && now - me.lastLoud > 800))) { ducked = false; volume(100); }
    }, 50);
    return () => { window.clearInterval(t); volume(100); if (me.talking) void send("customer", false); shown("ai", false); shown("customer", false); };
  }, [sid, on]);   // eslint-disable-line react-hooks/exhaustive-deps
}

function Timeline({ actions }: { actions: TeachAction[] }) {
  if (!actions.length) return <div className="gm-empty">Your clicks appear here as you work.</div>;
  return (
    <ol className="timeline">
      {actions.map((a) => (
        <li key={a.id}>
          {a.image ? <img src={a.image} alt={`Screen at action ${a.n}`} loading="lazy" /> : <div className="noimg">no screen</div>}
          <div>
            <b>{a.n}.</b> {a.kind === "click" ? <>Clicked <q>{a.label}</q></> : a.kind === "input"
              ? <>Typed <q>{a.value}</q> in <q>{a.field || a.label}</q></> : <>Marked a step</>}
            {a.explore && <span className="small muted" title={a.explore}> · shown because the AI asked</span>}
          </div>
        </li>
      ))}
    </ol>
  );
}

type DraftStep = Step & { image?: string | null; source_action?: number; action_id?: string | null };
type Draft = { guide: Omit<Guide, "_id" | "pack_id" | "steps"> & { steps: DraftStep[]; knowledge?: Fact[] }; warnings: string[] };

function DraftEditor({ sid, run }: { sid: string; run?: import("../lib/api").AgentRun }) {
  const [draft, setDraft] = useState<Draft | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => { api<Draft>(`/api/teach/${sid}/draft`).then(setDraft).catch((e) => setError(e.message)); }, [sid]);
  if (!draft) return <div className="muted">{error || "Loading the draft…"}</div>;
  const g = draft.guide;
  const set = (k: string, v: string) => setDraft({ ...draft, guide: { ...g, [k]: v } });
  const setStep = (i: number, k: keyof Step, v: string) =>
    setDraft({ ...draft, guide: { ...g, steps: g.steps.map((s, j) => (j === i ? { ...s, [k]: v } : s)) } });
  const remove = (i: number) => setDraft({ ...draft, guide: { ...g, steps: g.steps.filter((_, j) => j !== i) } });
  const facts = g.knowledge || [];
  const setFact = (i: number, k: keyof Fact, v: string) =>
    setDraft({ ...draft, guide: { ...g, knowledge: facts.map((f, j) => (j === i ? { ...f, [k]: v } : f)) } });
  const removeFact = (i: number) => setDraft({ ...draft, guide: { ...g, knowledge: facts.filter((_, j) => j !== i) } });

  async function publish() {
    setSaving(true); setError("");
    try {
      const steps = g.steps.map(({ image, source_action, action_id, ...s }) => s);
      await api(`/api/teach/${sid}/publish`, { method: "POST", json: { guide: { ...g, steps } } });
    } catch (e: any) { setError(e.message); } finally { setSaving(false); }
  }

  return (
    <div className="draft stack wide">
      {run && <AgentGraph run={run} compact />}
      <div className="card stack">
        <div className="row between"><h2>The guide</h2><span className="badge">{g.steps.length} steps</span></div>
        {draft.warnings.length > 0 && (
          <ul className="warnings">{draft.warnings.map((w, i) => <li key={i}>⚠️ {w}</li>)}</ul>
        )}
        <div className="row">
          <label className="grow">Title<input value={g.title} onChange={(e) => set("title", e.target.value)} /></label>
          <label>Type<select value={g.type} onChange={(e) => set("type", e.target.value)}>
            <option value="setup">First-time setup</option><option value="fix">Fix a problem</option><option value="tour">Feature tour</option>
          </select></label>
        </div>
        <label>Words a customer might say<input value={g.keywords || ""} onChange={(e) => set("keywords", e.target.value)} /></label>
        {g.steps.map((s, i) => (
          <fieldset key={i} className="stepbox draftstep">
            <legend>Step {i + 1}</legend>
            {s.image && <img src={s.image} alt={`Expert's screen for step ${i + 1}`} />}
            <div className="stack">
              <input aria-label="Step title" value={s.title} onChange={(e) => setStep(i, "title", e.target.value)} />
              <textarea aria-label="What the AI says" value={s.instruction} onChange={(e) => setStep(i, "instruction", e.target.value)} />
              <textarea aria-label="Simpler hint" rows={2} placeholder="Simpler hint (for a confused customer)" value={s.simpler_hint || ""} onChange={(e) => setStep(i, "simpler_hint", e.target.value)} />
              <div className="row">
                <label className="grow">Button to click<input value={s.target_text || ""} onChange={(e) => setStep(i, "target_text", e.target.value)} /></label>
                <label className="grow">Proof it worked (screen text)<input value={s.success_text || ""} onChange={(e) => setStep(i, "success_text", e.target.value)} /></label>
              </div>
              <input aria-label="Why it matters" placeholder="Why it matters (the AI explains it)" value={s.why || ""} onChange={(e) => setStep(i, "why", e.target.value)} />
              {s.page_text && <div className="small muted">On the page: {s.page_text}</div>}
              {(s.mistakes || []).length > 0 && <div className="small muted">Watches for: {(s.mistakes || []).map((m) => m.say).join(" · ")}</div>}
              <button className="danger small-btn" onClick={() => remove(i)}>Remove step</button>
            </div>
          </fieldset>
        ))}
        <label>What the AI says at the end<input value={g.done_message || ""} onChange={(e) => set("done_message", e.target.value)} /></label>
        {facts.length > 0 && (
          <fieldset className="stepbox">
            <legend>What the AI learned from your answers ({facts.length})</legend>
            <p className="small muted">Goes into the product's help docs, so the AI can answer customers' "what is…?" questions.</p>
            {facts.map((f, i) => (
              <div key={i} className="stack">
                <div className="row">
                  <input aria-label="Topic" className="grow" value={f.topic} onChange={(e) => setFact(i, "topic", e.target.value)} />
                  <button className="danger small-btn" onClick={() => removeFact(i)}>Remove</button>
                </div>
                <textarea aria-label="What it is and what it's for" rows={2} value={f.text} onChange={(e) => setFact(i, "text", e.target.value)} />
              </div>
            ))}
          </fieldset>
        )}
        <div className="row">
          <button className="primary" onClick={publish} disabled={saving || !g.steps.length}>{saving ? "Publishing…" : "Approve and publish"}</button>
          <button onClick={() => api(`/api/teach/${sid}/resume`, { method: "POST" })}>Record more</button>
        </div>
        {error && <div className="error">{error}</div>}
      </div>
    </div>
  );
}
