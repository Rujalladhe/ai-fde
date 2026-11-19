import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { IAgoraRTCRemoteUser } from "agora-rtc-sdk-ng";
import { api, Guide, Pack, Step, TeachAction } from "../lib/api";
import { Call, joinCall, leaveCall, startScreen, stopScreen } from "../lib/agora";
import { startFrameCapture } from "../lib/frames";
import { useSession } from "../lib/useSession";
import { Transcript } from "../components/Panels";
import { AgentGraph } from "../components/AgentGraph";
import { LangPicker } from "../components/LangPicker";

/** /teach: pick the product and name the task. */
export function TeachStart() {
  const [packs, setPacks] = useState<Pack[]>([]);
  const [packId, setPackId] = useState("invoiceflow");
  const [title, setTitle] = useState("");
  const [name, setName] = useState("Rujal");
  const [error, setError] = useState("");
  const nav = useNavigate();
  useEffect(() => { api<Pack[]>("/api/packs").then(setPacks); }, []);
  async function start() {
    try {
      const s = await api("/api/teach", { method: "POST", json: { pack_id: packId, title, expert_name: name } });
      nav(`/teach/${s._id}`);
    } catch (e: any) { setError(e.message); }
  }
  return (
    <div className="page narrow">
      <header className="row between"><h1>Teach the AI a task</h1><Link to="/">← Home</Link></header>
      <section className="card stack">
        <p>Do the task once while sharing your screen and talking through it. The AI watches every click, reads the
          screen, and listens. Then a team of agents writes a step-by-step guide, checks every step against the real
          screen, and gives it to you to approve. From then on, the AI can teach that task to every customer, in any language.</p>
        <label>Product<select value={packId} onChange={(e) => setPackId(e.target.value)}>
          {packs.map((p) => <option key={p._id} value={p._id}>{p.name}</option>)}</select></label>
        <label>What are you going to show? <input value={title} placeholder="e.g. Set up recurring invoices" onChange={(e) => setTitle(e.target.value)} /></label>
        <label>Your name<input value={name} onChange={(e) => setName(e.target.value)} /></label>
        <button className="primary" disabled={!title.trim()} onClick={start}>Start teaching</button>
        {error && <div className="error">{error}</div>}
      </section>
    </div>
  );
}

/** /teach/:sid: record → agents draft → human approves → live guide. */
export default function Teach() {
  const { sid = "" } = useParams();
  const { session, runs, actions, pointerConnected } = useSession(sid);
  const call = useRef<Call | null>(null);
  const stopFrames = useRef<(() => void) | null>(null);
  const [joined, setJoined] = useState(false);
  const [sharing, setSharing] = useState(false);
  const [aiSpeaking, setAiSpeaking] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {   // pair the extension with this session, so it records clicks on the product tab
    const announce = () => window.postMessage({ source: "implementai-page", type: "pair", sid }, location.origin);
    announce();
    const t = window.setInterval(announce, 3000);
    return () => window.clearInterval(t);
  }, [sid]);
  useEffect(() => () => { stopFrames.current?.(); leaveCall(call.current); }, []);

  const onUser = (u: IAgoraRTCRemoteUser, kind: string, on: boolean) => {
    if (call.current && u.uid === call.current.info.agent_uid && kind === "audio") setAiSpeaking(on);
  };

  async function join() {
    setError(""); setBusy(true);
    try {
      call.current = await joinCall(sid, "customer", onUser);
      setJoined(true);
      await api(`/api/sessions/${sid}/agent/start`, { method: "POST" }).catch((e) => setError(`The AI could not join (you can still record): ${e.message}`));
    } catch (e: any) { setError(e.message || String(e)); } finally { setBusy(false); }
  }
  async function share() {
    if (!call.current) return;
    try {
      const track = await startScreen(call.current, () => unshare());
      stopFrames.current = startFrameCapture(track.getMediaStreamTrack(), sid, 1000);
      setSharing(true);
      await api(`/api/sessions/${sid}/screen`, { method: "POST", json: { shared: true } });
    } catch (e: any) { if (!String(e?.message).includes("Permission denied")) setError(`Screen share failed: ${e.message}`); }
  }
  async function unshare() {
    stopFrames.current?.(); stopFrames.current = null;
    if (call.current) await stopScreen(call.current);
    setSharing(false);
    await api(`/api/sessions/${sid}/screen`, { method: "POST", json: { shared: false } }).catch(() => {});
  }
  async function mark() {
    await api(`/api/teach/${sid}/mark`, { method: "POST", json: {} }).catch((e) => setError(e.message));
  }
  async function finish() {
    setError(""); setBusy(true);
    try {
      await api(`/api/teach/${sid}/finish`, { method: "POST" });
      if (sharing) await unshare();
      await api(`/api/sessions/${sid}/agent/stop`, { method: "POST" }).catch(() => {});
      await leaveCall(call.current); call.current = null; setJoined(false);
    } catch (e: any) { setError(e.message); } finally { setBusy(false); }
  }

  if (!session) return <div className="page center muted">Loading…</div>;
  const status = session.teach?.status || "recording";
  const learnRun = runs.find((r) => r.graph === "learn");

  return (
    <div className="meet">
      <header className="topbar">
        <div className="brand">ImplementAI <span className="muted">· teach mode: {session.teach?.title || "new guide"}</span></div>
        <div className="row">
          <span className={`badge ${pointerConnected ? "pointer-on" : "pointer-off"}`}
                title="The browser extension records your clicks on the product tab">
            🖱 Click recorder {pointerConnected ? "on" : "off"}
          </span>
          {status === "recording" && <span className="badge live">● Recording</span>}
          <LangPicker sid={sid} value={session.language} onError={setError} />
        </div>
      </header>

      <main className="stage">
        {status === "recording" && (!joined ? (
          <div className="lobby card">
            <h1>Show the AI how it's done</h1>
            <ol className="howto">
              <li>Join the call: the AI joins as your apprentice.</li>
              <li>Share the product tab, and do the task once.</li>
              <li>Say out loud what you're doing and <b>why</b> ("the sender must use the verified domain…").</li>
              <li>Press <b>Finish teaching</b>. A team of agents writes the guide for you to approve.</li>
            </ol>
            <button className="primary big" onClick={join} disabled={busy}>{busy ? "Joining…" : "Join and start teaching"}</button>
            {!pointerConnected && <p className="muted small">Clicks are recorded by the ImplementAI extension. Without it,
              press <b>📸 Mark step</b> after each step.</p>}
          </div>
        ) : (
          <div className="call-area">
            <div className={`avatar ${aiSpeaking ? "speaking" : ""}`}>
              <div className="orb learning" />
              <div>{session.agent_id ? (aiSpeaking ? "AI is asking…" : "AI is watching and listening") : "AI not in the call (recording still works)"}</div>
            </div>
            <div className="controls">
              {!sharing ? <button className="primary" onClick={share}>🖥 Share screen</button>
                : <button onClick={unshare}>Stop sharing</button>}
              <button onClick={mark} title="Use this if the extension isn't recording clicks">📸 Mark step</button>
              <button className="primary" onClick={finish} disabled={busy || actions.length === 0}>✅ Finish teaching ({actions.length} actions)</button>
            </div>
            {!sharing && <div className="hint">Share the product tab so the AI can see the screen before and after each click.</div>}
          </div>
        ))}

        {status === "recording" && joined === false && actions.length > 0 && (
          <button className="primary" onClick={finish} disabled={busy}>✅ Finish teaching ({actions.length} actions)</button>
        )}

        {(status === "drafting" || status === "failed") && (
          <div className="stack wide">
            {learnRun ? <AgentGraph run={learnRun} /> : <div className="muted">Starting the learning team…</div>}
            {status === "failed" && (
              <div className="row">
                <button className="primary" onClick={finish}>Try again</button>
                <button onClick={() => api(`/api/teach/${sid}/resume`, { method: "POST" })}>Record more</button>
              </div>
            )}
          </div>
        )}

        {status === "draft" && <DraftEditor sid={sid} run={learnRun} />}

        {status === "published" && (
          <div className="lobby card">
            <h1>🎓 The AI learned it</h1>
            <p>The guide is live. Every customer who needs it gets guided step by step, in their own language, with the
              circled screenshots from your demo.</p>
            <div className="row center-row">
              <Link className="btn primary-link" to="/">Start a help session</Link>
              <Link className="btn" to="/learning">What the AI learned</Link>
            </div>
          </div>
        )}
        {error && <div className="error" role="alert">{error}</div>}
      </main>

      <aside className="side">
        <section>
          <h3>What the AI saw you do</h3>
          <Timeline actions={actions} />
        </section>
        <section className="grow">
          <h3>What you said</h3>
          <Transcript lines={session.transcript} />
        </section>
      </aside>
    </div>
  );
}

function Timeline({ actions }: { actions: TeachAction[] }) {
  if (!actions.length) return <div className="muted small">Your clicks will appear here as you work.</div>;
  return (
    <ol className="timeline">
      {actions.map((a) => (
        <li key={a.id}>
          {a.image ? <img src={a.image} alt={`Screen at action ${a.n}`} loading="lazy" /> : <div className="noimg">no screen</div>}
          <div>
            <b>{a.n}.</b> {a.kind === "click" ? <>Clicked <q>{a.label}</q></> : a.kind === "input"
              ? <>Typed <q>{a.value}</q> in <q>{a.field || a.label}</q></> : <>Marked a step</>}
          </div>
        </li>
      ))}
    </ol>
  );
}

type DraftStep = Step & { image?: string | null; source_action?: number; action_id?: string | null };
type Draft = { guide: Omit<Guide, "_id" | "pack_id" | "steps"> & { steps: DraftStep[] }; warnings: string[] };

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
        <div className="row between"><h2>Review the guide the agents wrote</h2><span className="badge">{g.steps.length} steps</span></div>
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
        <div className="row">
          <button className="primary" onClick={publish} disabled={saving || !g.steps.length}>{saving ? "Publishing…" : "Approve and publish"}</button>
          <button onClick={() => api(`/api/teach/${sid}/resume`, { method: "POST" })}>Record more</button>
        </div>
        {error && <div className="error">{error}</div>}
      </div>
    </div>
  );
}
