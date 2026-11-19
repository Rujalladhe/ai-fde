import { useEffect, useRef, useState } from "react";
import { useParams } from "react-router-dom";
import { IAgoraRTCRemoteUser } from "agora-rtc-sdk-ng";
import { api, withKey } from "../lib/api";
import { Call, joinCall, leaveCall } from "../lib/agora";
import { useSession } from "../lib/useSession";
import { AgentGraph } from "../components/AgentGraph";
import { Events, ModeBadge, Steps, Transcript } from "../components/Panels";
import { Markdown } from "../components/Markdown";

type Turn = { at: number; type: string; end: string; e2e?: number; algorithm_processing?: number; asr_ttlw?: number;
  llm_ttft?: number; llm_ftfs?: number; tts_ttfb?: number; transport?: number };
type TurnsReport = { turns: Turn[]; answered_medians: Record<string, number>; agents: number;
  tunnel: { ms: number[]; median: number | null } | null };
const SEGMENTS: [keyof Turn, string][] = [["e2e", "total"], ["algorithm_processing", "end of speech"], ["asr_ttlw", "speech → text"],
  ["llm_ttft", "brain (tunnel + Claude)"], ["llm_ftfs", "first sentence"], ["tts_ttfb", "Murf"], ["transport", "network"]];

/** The human specialist's view: live screen, transcript, current step, everything the AI learned. */
export default function Agent() {
  const { sid = "" } = useParams();
  const { session, guide, frameTick, runs, latency, acts, tabs, expecting, keyframes } = useSession(sid);
  const call = useRef<Call | null>(null);
  const videoEl = useRef<HTMLDivElement>(null);
  const [joined, setJoined] = useState(false);
  const [liveVideo, setLiveVideo] = useState(false);
  const [error, setError] = useState("");
  const [say, setSay] = useState("");
  const [pointAt, setPointAt] = useState("");
  const [turns, setTurns] = useState<TurnsReport | null>(null);
  const [turnsBusy, setTurnsBusy] = useState(false);

  useEffect(() => () => { leaveCall(call.current); }, []);
  useEffect(() => {
    // Came from "Accept" on the On-call page: join the live call straight away.
    if (new URLSearchParams(location.search).get("autojoin") === "1") join();
  }, []);

  const onUser = (u: IAgoraRTCRemoteUser, kind: string, on: boolean) => {
    if (kind === "video" && u.uid === call.current?.info.customer_uid) {
      setLiveVideo(on);
      if (on && videoEl.current) u.videoTrack?.play(videoEl.current, { fit: "contain" });
    }
  };

  async function join() {
    setError("");
    try {
      call.current = await joinCall(sid, "human", onUser);
      setJoined(true);
      await api(`/api/sessions/${sid}/human-joined`, { method: "POST" });
    } catch (e: any) { setError(e.message); }
  }

  if (!session) return <div className="page center muted">Loading…</div>;
  const last = session.test_results[session.test_results.length - 1];

  return (
    <div className="agent">
      <header className="topbar">
        <div className="brand">ImplementAI <span className="muted">· specialist view</span></div>
        <div className="row">
          <ModeBadge mode={session.mode} />
          <button onClick={() => api(`/api/sessions/${sid}/test-call`, { method: "POST" })
              .then((r) => setError(r.ok ? `Calling ${r.to}…` : r.not_connected ? `Phone not connected (would call ${r.would_call || "no number"})` : `Call failed: ${r.error}`))
              .catch((e) => setError(e.message))}>📞 Test phone call</button>
          {!joined
            ? <button className="primary" onClick={join}>Join the call</button>
            : <>
                <button onClick={() => api(`/api/sessions/${sid}/agent/resume`, { method: "POST" }).catch((e) => setError(e.message))}>🤖 Hand back to AI</button>
                <button className="danger" onClick={async () => { await leaveCall(call.current); call.current = null; setJoined(false); }}>Leave</button>
              </>}
        </div>
      </header>
      {error && <div className="error" role="alert">{error}</div>}
      {session.listening && <div className="guest-voice">{session.listening.what === "bot" ? "🍕" : "🔊"} {session.listening.name}
        {session.listening.what === "bot" ? " is in the call (the AI is quiet)" : " is playing"}</div>}
      <div className="agent-grid">
        <section className="card screen-view">
          <h3>Customer's screen {liveVideo ? <span className="badge live">LIVE</span> : <span className="muted small">(latest snapshot)</span>}
            {latency.n > 0 && <span className="badge" title="From the screen changing to the AI knowing (capture, upload, OCR, privacy masking, checks)">
              👁 sees changes in {latency.median_ms} ms (p90 {latency.p90_ms} ms)</span>}
            {latency.engine && <span className="badge" title="How the AI reads the screen">
              {{ page: "📄 reading the page directly (exact)", apple: "🍎 Apple Vision OCR", rapid: "RapidOCR" }[latency.engine] || latency.engine}</span>}</h3>
          <div ref={videoEl} className="video" style={{ display: liveVideo ? "block" : "none" }} />
          {!liveVideo && (frameTick || session.screen_shared
            ? <img className="snapshot" src={withKey(`/api/sessions/${sid}/frame.jpg?t=${frameTick}`)} alt="Latest customer screen" />
            : <div className="muted">Screen not shared yet.</div>)}
        </section>
        <section className="card">
          <h3>Who & what</h3>
          <dl className="facts">
            <dt>Customer</dt><dd>{session.customer_name}</dd>
            <dt>Product</dt><dd>{session.pack_id}</dd>
            <dt>Guide</dt><dd>{guide?.title || "—"}</dd>
            <dt>Last test</dt><dd>{last ? `${last.passed ? "✅" : "❌"} ${last.detail}` : "—"}</dd>
            <dt>Ticket</dt><dd>{session.ticket ? (session.ticket.url ? <a href={session.ticket.url} target="_blank">{session.ticket.key}</a> : session.ticket.local_id) : "—"}</dd>
            <dt>Expert</dt><dd>{session.expert ? `${session.expert.name}: ${session.expert.answer || session.expert.status}` : "—"}</dd>
            <dt>AI tokens</dt><dd>{session.usage ? `${session.usage.calls} calls · ${session.usage.input_tokens + session.usage.cache_read_tokens + session.usage.cache_write_tokens} in (${session.usage.cache_read_tokens} cached) · ${session.usage.output_tokens} out` : "—"}</dd>
          </dl>
          <form className="typed" onSubmit={async (e) => { e.preventDefault(); await api(`/api/sessions/${sid}/point`, { method: "POST", json: { target: pointAt } }).catch((er) => setError(er.message)); setPointAt(""); }}>
            <input value={pointAt} onChange={(e) => setPointAt(e.target.value)} placeholder="Highlight a button (its text)…" aria-label="Highlight on the customer's screen" />
            <button type="submit">🎯 Highlight</button>
          </form>
          <h3>Steps</h3>
          <Steps session={session} guide={guide} />
        </section>
        <section className="card">
          <h3>Conversation</h3>
          <Transcript lines={session.transcript} />
          <form className="typed" onSubmit={async (e) => { e.preventDefault(); if (!say.trim()) return; await api(`/api/sessions/${sid}/say`, { method: "POST", json: { text: say } }).catch((er) => setError(er.message)); setSay(""); }}>
            <input value={say} onChange={(e) => setSay(e.target.value)} placeholder="Make the AI say something…" aria-label="Make the AI say" />
            <button type="submit">Say</button>
          </form>
        </section>
        <section className="card memory">
          <h3>🧠 What the AI knows the customer did</h3>
          {session.ticket_summary && <p className="small"><b>Ticket:</b> {session.ticket_summary}
            {session.phase === "confirm" && <span className="muted"> (asked: is that the problem?)</span>}</p>}
          <p className="small"><b>👀 Waiting for:</b> {expecting ? <>them to {expecting.text}
            <span className="muted"> ({expecting.source === "step" ? "guide step" : "the AI's instruction"})</span></> : <span className="muted">nothing</span>}</p>
          {tabs && <p className="small"><b>Open tabs:</b> {tabs}</p>}
          <ol className="timeline small">
            {acts.slice(-14).map((a, i) => (
              <li key={`${a.ts}-${i}`}><span className="muted">{new Date(a.ts * 1000).toLocaleTimeString()}</span> {a.text}</li>))}
            {acts.length === 0 && <li className="muted">No actions yet. They appear here as the customer clicks, types and switches tabs (needs the extension).</li>}
          </ol>
          {keyframes.length > 0 && (<>
            <p className="small"><b>🎞 Screen memory</b> <span className="muted">(what the screen looked like at each moment; compared before/after when they pause)</span></p>
            <div className="filmstrip">
              {keyframes.slice(-8).map((k) => (
                <a key={k.id} href={withKey(`/api/sessions/${sid}/keyframes/${k.id}.jpg`)} target="_blank" title={`${k.why}: ${k.note}`}>
                  <img src={withKey(`/api/sessions/${sid}/keyframes/${k.id}.jpg`)} alt={`${k.why} at ${new Date(k.ts * 1000).toLocaleTimeString()}`} loading="lazy" />
                  <span>{k.why}</span>
                </a>))}
            </div>
          </>)}
        </section>
        <section className="card latency">
          <h3>⏱ Where the time goes <span className="muted small">(Agora's own numbers, per spoken turn)</span>{" "}
            <button disabled={turnsBusy} onClick={() => { setTurnsBusy(true); api<TurnsReport>(`/api/sessions/${sid}/turns`)
              .then(setTurns).catch((e) => setError(e.message)).finally(() => setTurnsBusy(false)); }}>
              {turnsBusy ? "Loading…" : turns ? "Refresh" : "Load"}</button></h3>
          {turns && (<>
            <p className="small">Median of answered turns: {SEGMENTS.filter(([k]) => turns.answered_medians[k] !== undefined)
              .map(([k, label]) => `${label} ${turns.answered_medians[k]} ms`).join(" · ") || "no answered turns yet"}
              {turns.tunnel?.median != null && <> · public tunnel now {turns.tunnel.median} ms (samples {turns.tunnel.ms.join(", ")})</>}</p>
            <table className="small turns"><thead><tr><th>time</th><th>turn</th>{SEGMENTS.map(([, l]) => <th key={l}>{l}</th>)}</tr></thead>
              <tbody>{turns.turns.slice(-15).reverse().map((t, i) => (
                <tr key={i}><td>{new Date(t.at * 1000).toLocaleTimeString()}</td><td>{t.type}{t.end !== "ok" ? ` (${t.end})` : ""}</td>
                  {SEGMENTS.map(([k]) => <td key={k}>{t[k] ?? ""}</td>)}</tr>))}</tbody></table>
          </>)}
        </section>
        {runs.filter((r) => r.graph === "investigate").slice(0, 1).map((r) => <AgentGraph key={r._id} run={r} />)}
        <section className="card">
          <h3>What the AI did</h3>
          <Events events={session.events} />
        </section>
        {session.report && <section className="card"><Markdown text={session.report} /></section>}
      </div>
    </div>
  );
}
