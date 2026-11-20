import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { IAgoraRTCRemoteUser, IRemoteAudioTrack } from "agora-rtc-sdk-ng";
import { api, Doubt, Fact, Guide, Pack, Step, TeachAction } from "../lib/api";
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
          screen, and listens, and like a new colleague it asks about whatever it doesn't understand yet (what is this
          for? can you show me Settings?) until it has no doubts left. Then a team of agents writes a step-by-step
          guide from your screens and your answers, checks every step against the real screen, and gives it to you to
          approve. From then on, the AI can teach that task to every customer, in any language.</p>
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
  const aiTrack = useRef<IRemoteAudioTrack | null>(null);
  useTalkReporter(sid, call, aiTrack, joined);

  useEffect(() => {   // pair the extension with this session, so it records clicks on the product tab
    const announce = () => window.postMessage({ source: "implementai-page", type: "pair", sid }, location.origin);
    announce();
    const t = window.setInterval(announce, 3000);
    return () => window.clearInterval(t);
  }, [sid]);
  useEffect(() => () => { stopFrames.current?.(); leaveCall(call.current); }, []);

  const onUser = (u: IAgoraRTCRemoteUser, kind: string, on: boolean) => {
    if (call.current && u.uid === call.current.info.agent_uid && kind === "audio") {
      setAiSpeaking(on);
      aiTrack.current = on ? u.audioTrack || null : null;
    }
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
  async function leave() {
    if (sharing) await unshare();
    await api(`/api/sessions/${sid}/agent/stop`, { method: "POST" }).catch(() => {});
    await leaveCall(call.current); call.current = null; setJoined(false);
  }
  /** Finish: if the AI still has questions it asks them first (status "questions", the call stays on); otherwise,
   *  or with skip (the "Write the guide now" button), the guide gets written. */
  async function finish(skip = false) {
    setError(""); setBusy(true);
    try {
      const r = await api<{ status: string }>(`/api/teach/${sid}/finish`, { method: "POST", json: { skip_questions: skip } });
      if (r.status === "drafting" && !skip) await leave();
    } catch (e: any) { setError(e.message); } finally { setBusy(false); }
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

  if (!session) return <div className="page center muted">Loading…</div>;
  const learnRun = runs.find((r) => r.graph === "learn");
  const doubts = session.teach?.doubts || [];
  const left = doubts.filter((d) => d.status === "open" || (d.status === "asked" && d.asks < 2)).length;
  const live = status === "recording" || status === "questions";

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
          {status === "questions" && <span className="badge live">❓ AI asking its questions</span>}
          <LangPicker sid={sid} value={session.language} onError={setError} />
        </div>
      </header>

      <main className="stage">
        {live && (!joined ? (
          <div className="lobby card">
            <h1>Show the AI how it's done</h1>
            <ol className="howto">
              <li>Join the call: the AI joins as your apprentice and first asks what this is for.</li>
              <li>Share the product tab, and do the task once.</li>
              <li>Say out loud what you're doing and <b>why</b> ("the sender must use the verified domain…").
                When you pause, the AI asks what it doesn't get yet ("what is Compact for?", "can you open Settings?").</li>
              <li>Press <b>Finish teaching</b>. The AI asks what's still unclear, then a team of agents writes the
                guide for you to approve.</li>
            </ol>
            <button className="primary big" onClick={join} disabled={busy}>{busy ? "Joining…" : "Join and start teaching"}</button>
            {!pointerConnected && <p className="muted small">Clicks are recorded by the ImplementAI extension. Without it,
              press <b>📸 Mark step</b> after each step.</p>}
          </div>
        ) : (
          <div className="call-area">
            <div className={`avatar ${aiSpeaking ? "speaking" : ""}`}>
              <div className="orb learning" />
              <div>{session.agent_id ? (aiSpeaking ? "AI is asking…" : status === "questions"
                ? `AI is listening: ${left} question${left === 1 ? "" : "s"} left` : "AI is watching and listening")
                : "AI not in the call (recording still works)"}</div>
            </div>
            <div className="controls">
              {!sharing ? <button className="primary" onClick={share}>🖥 Share screen</button>
                : <button onClick={unshare}>Stop sharing</button>}
              <button onClick={mark} title="Use this if the extension isn't recording clicks">📸 Mark step</button>
              {status === "recording"
                ? <button className="primary" onClick={() => finish()} disabled={busy || actions.length === 0}>✅ Finish teaching ({actions.length} actions)</button>
                : <button className="primary" onClick={() => finish(true)} disabled={busy}>✍️ Write the guide now</button>}
            </div>
            {!sharing && <div className="hint">Share the product tab so the AI can see the screen before and after each click.</div>}
          </div>
        ))}

        {live && joined === false && actions.length > 0 && (
          <button className="primary" onClick={() => finish(true)} disabled={busy}>✅ Finish teaching ({actions.length} actions)</button>
        )}

        {(status === "drafting" || status === "failed") && (
          <div className="stack wide">
            {learnRun ? <AgentGraph run={learnRun} /> : <div className="muted">Starting the learning team…</div>}
            {status === "failed" && (
              <div className="row">
                <button className="primary" onClick={() => finish(true)}>Try again</button>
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
        {doubts.length > 0 && (
          <section>
            <h3>The AI's questions {left > 0 && <span className="badge">{left} open</span>}</h3>
            <Doubts sid={sid} doubts={doubts} />
          </section>
        )}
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

/** What the AI still wants to know, what it asked, and what it learned. Skip = "doesn't matter, don't ask". */
function Doubts({ sid, doubts }: { sid: string; doubts: Doubt[] }) {
  const order = { asked: 0, open: 1, answered: 2, skipped: 3 } as const;
  const rows = [...doubts].sort((a, b) => order[a.status] - order[b.status] || a.ts - b.ts);
  return (
    <ul className="doubts small">
      {rows.map((d) => (
        <li key={d.id} className={`doubt ${d.status}`}>
          <span aria-hidden>{{ open: "•", asked: "❓", answered: "✓", skipped: "–" }[d.status]}</span>{" "}
          <span style={d.status === "skipped" ? { textDecoration: "line-through" } : undefined}>{d.q}</span>
          {d.status === "answered" && d.answer && <div className="muted">→ {d.answer}</div>}
          {(d.status === "open" || d.status === "asked") && (
            <button className="small-btn" onClick={() => api(`/api/teach/${sid}/doubts/${d.id}/skip`, { method: "POST" })}>Skip</button>
          )}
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
 *  louder than the AI's own sound leaking from the speakers into the mic. */
function useTalkReporter(sid: string, call: { current: Call | null }, aiTrack: { current: IRemoteAudioTrack | null }, on: boolean) {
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
    const step = (who: string, sp: Sp, loud: boolean, minMs: number, now: number) => {
      if (loud && sp.talking && sp.loudSince && now - sp.loudSince > STUCK_MS) {
        // Never a pause in 30 s: not a person. Stop "talking", and count this level as the room from now on.
        sp.talking = false; sp.loudSince = 0; void send(who, false, now - sp.start);
        if (who === "customer") { floor = Math.max(floor, lastMine); bargeAsked = false; }
        return;
      }
      if (loud) {
        if (!sp.loudSince) sp.loudSince = now;
        sp.lastLoud = now;
        if (!sp.talking && now - sp.loudSince >= minMs) {
          sp.talking = true; sp.start = sp.loudSince;
          void send(who, true, 0, who === "customer" && ai.talking ? { barge: true } : {});
        }
      } else {
        sp.loudSince = 0;
        if (sp.talking && now - sp.lastLoud > 700) {
          sp.talking = false; void send(who, false, sp.lastLoud - sp.start);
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
    return () => { window.clearInterval(t); volume(100); if (me.talking) void send("customer", false); };
  }, [sid, on]);   // eslint-disable-line react-hooks/exhaustive-deps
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
