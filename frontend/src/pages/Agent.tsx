import { useEffect, useRef, useState } from "react";
import { useParams } from "react-router-dom";
import { IAgoraRTCRemoteUser } from "agora-rtc-sdk-ng";
import { api, Pack, withKey } from "../lib/api";
import { Call, joinCall, leaveCall } from "../lib/agora";
import { useSession } from "../lib/useSession";
import { AgentGraph } from "../components/AgentGraph";
import { Events, Steps, Transcript } from "../components/Panels";
import { Markdown } from "../components/Markdown";
import { Icon } from "../components/meet/Icon";
import { Mark, ScreenStage } from "../components/ScreenStage";
import "../specialist.css";

type Turn = { at: number; type: string; end: string; e2e?: number; algorithm_processing?: number; asr_ttlw?: number;
  llm_ttft?: number; llm_ftfs?: number; tts_ttfb?: number; transport?: number };
type TurnsReport = { turns: Turn[]; answered_medians: Record<string, number>; agents: number;
  tunnel: { ms: number[]; median: number | null } | null };
const SEGMENTS: [keyof Turn, string][] = [["e2e", "total"], ["algorithm_processing", "end of speech"], ["asr_ttlw", "speech → text"],
  ["llm_ttft", "brain (tunnel + Claude)"], ["llm_ftfs", "first sentence"], ["tts_ttfb", "Murf"], ["transport", "network"]];
type Tab = "chat" | "steps" | "details";

const MODE: Record<string, string> = { guiding: "AI is helping", investigating: "AI is looking into it", waiting_expert: "Checking with the team",
  handoff: "Waiting for you", done: "Finished" };
const squash = (s: string) => (s || "").toLowerCase().replace(/[^a-z0-9]/g, "");
const sameLabel = (a: string, b: string) => { const x = squash(a), y = squash(b); return !!x && !!y && (x === y || x.startsWith(y) || y.startsWith(x)); };

/** The specialist's view (on their phone or laptop): the customer's live screen, big. Tap a button on it and the red
 *  circle and arrow appear on that button on the customer's real screen. Then the call, the conversation, the steps. */
export default function Agent() {
  const { sid = "" } = useParams();
  const { session, guide, frameTick, runs, latency, acts, tabs, expecting, keyframes, pointerConnected, spot } = useSession(sid);
  const call = useRef<Call | null>(null);
  const videoEl = useRef<HTMLDivElement>(null);
  const [pack, setPack] = useState<Pack | null>(null);
  const [joined, setJoined] = useState(false);
  const [joining, setJoining] = useState(false);
  const [muted, setMuted] = useState(false);
  const [liveVideo, setLiveVideo] = useState(false);
  const [error, setError] = useState("");
  const [tab, setTab] = useState<Tab>("chat");
  const [mark, setMark] = useState<Mark | null>(null);
  const [note, setNote] = useState("");               // what the last tap did, when it didn't work
  const actsAtTap = useRef(0);
  const [say, setSay] = useState("");
  const [saying, setSaying] = useState(false);
  const [turns, setTurns] = useState<TurnsReport | null>(null);
  const [turnsBusy, setTurnsBusy] = useState(false);

  useEffect(() => () => { leaveCall(call.current); }, []);
  useEffect(() => {
    // Came from "Accept" on the On-call page: join the live call straight away.
    if (new URLSearchParams(location.search).get("autojoin") === "1") join();
  }, []);
  useEffect(() => {
    if (session?.pack_id && !pack) api<Pack>(`/api/packs/${session.pack_id}`).then(setPack).catch(() => {});
  }, [session?.pack_id]);

  // Their browser drew the tap: the ring on this copy goes onto the very thing circled on theirs.
  useEffect(() => {
    if (!spot) return;
    setMark((m) => (m && m.id === spot.id ? { ...m, state: m.state === "done" ? "done" : "shown", box: spot.box || m.box,
                                                 label: spot.label || m.label } : m));
  }, [spot]);
  // They clicked what was circled: done (their browser takes the circle away too).
  useEffect(() => {
    const last = acts[acts.length - 1];
    if (!mark || !last || last.ts <= actsAtTap.current || last.kind !== "click") return;
    if (mark.state !== "sent" && mark.state !== "shown") return;
    // (The extension says when the click was on the circled thing itself: an icon has no words to compare.)
    if (last.data?.pointed || (mark.label && sameLabel(String(last.data?.label || ""), mark.label))) setMark({ ...mark, state: "done" });
  }, [acts]);

  const onUser = (u: IAgoraRTCRemoteUser, kind: string, on: boolean) => {
    if (kind === "video" && u.uid === call.current?.info.customer_uid) {
      setLiveVideo(on);
      if (on && videoEl.current) u.videoTrack?.play(videoEl.current, { fit: "contain" });
    }
  };

  async function join() {
    setError("");
    setJoining(true);
    try {
      call.current = await joinCall(sid, "human", onUser);
      setJoined(true);
      setMuted(false);
      await api(`/api/sessions/${sid}/human-joined`, { method: "POST" });
    } catch (e: any) { setError(e.message); }
    finally { setJoining(false); }
  }

  async function leave() {
    await leaveCall(call.current);
    call.current = null;
    setJoined(false);
    setLiveVideo(false);
  }

  async function toggleMic() {
    const mic = call.current?.mic;
    if (!mic) return;
    await mic.setMuted(!muted).catch(() => {});
    setMuted(!muted);
  }

  async function pointAt(u: number, v: number) {
    const id = Math.random().toString(36).slice(2, 10);
    actsAtTap.current = acts.length ? acts[acts.length - 1].ts : 0;
    setNote("");
    setMark({ id, u, v, box: null, state: "sending" });
    try { navigator.vibrate?.(12); } catch {}
    try {
      const r = await api<{ ok: boolean; why?: string; target?: string; box?: number[] | null; tab?: boolean }>(
        `/api/sessions/${sid}/point`, { method: "POST", json: { x: u, y: v, id } });
      if (!r.ok) {
        setMark((m) => (m && m.id === id ? { ...m, state: "missed" } : m));
        setNote(r.why === "outside" ? "That's outside their page. Tap something on the page itself."
          : r.why === "no_screen" ? "Their screen isn't shared yet." : "Nothing to point at there. Tap right on a button.");
        return;
      }
      setMark((m) => (m && m.id === id ? { ...m, state: r.tab ? "shown" : m.state === "sending" ? "sent" : m.state,
                                           box: m.box || r.box, label: m.label || r.target, tab: !!r.tab } : m));
    } catch (e: any) {
      setMark((m) => (m && m.id === id ? { ...m, state: "missed" } : m));
      setNote(e.message);
    }
  }

  async function clearPoint() {
    setMark(null);
    setNote("");
    await api(`/api/sessions/${sid}/unpoint`, { method: "POST" }).catch(() => {});
  }

  if (!session) return <div className="sp-loading">Loading…</div>;
  const name = (session.customer_name || "the customer").split(" ")[0];
  const product = pack?.name || session.pack_id;
  const last = session.test_results[session.test_results.length - 1];
  const snapshot = frameTick || session.screen_shared ? withKey(`/api/sessions/${sid}/frame.jpg?t=${frameTick}`) : null;
  const what = mark?.label ? `“${mark.label}”` : "that spot";
  const status = !mark ? `Tap any button on ${name}'s screen to show it to them.`
    : mark.state === "sending" ? "Pointing…"
    : mark.state === "missed" ? note
    : !pointerConnected ? `${name}'s browser can't show it: the ImplementAI extension isn't connected.`
    : mark.tab ? `The ${what} tab is now red at the top of ${name}'s browser.`
    : mark.state === "done" ? `${name} clicked ${mark.label ? what : "it"}.`
    : mark.state === "shown" ? `${name} sees the red circle on ${what}.`
    : `Pointing at ${what} on ${name}'s screen…`;
  const modeLabel = joined ? (liveVideo ? "Live" : "In the call") : MODE[session.mode] || session.mode;

  return (
    <div className="sp">
      <header className="sp-top">
        <div className="sp-avatar" aria-hidden="true">{(session.customer_name || "?").slice(0, 1).toUpperCase()}</div>
        <div className="sp-who">
          <div className="sp-name">{session.customer_name}</div>
          <div className="sp-sub">{[product, guide?.title].filter(Boolean).join(" · ")}</div>
        </div>
        <span className={`sp-pill${joined && liveVideo ? " is-live" : ""}${session.mode === "handoff" && !joined ? " is-wait" : ""}`}>
          {joined && liveVideo && <i className="sp-dot" />}{modeLabel}</span>
      </header>

      <div className="sp-body">
        <main className="sp-main">
          <ScreenStage live={liveVideo} videoBox={videoEl} snapshot={snapshot} mark={mark} onTap={pointAt}
                       waiting={session.screen_shared ? "Loading their screen…" : `Waiting for ${name} to share their screen.`}>
            <div className="sp-chips">
              {(liveVideo || snapshot) && <span className="sp-chip">{liveVideo ? "Live screen" : "Last picture · join for live"}</span>}
              {session.listening && <span className="sp-chip is-warn">{session.listening.name} is talking</span>}
              {!pointerConnected && (liveVideo || snapshot) && <span className="sp-chip is-warn">Pointer off: no extension</span>}
            </div>
          </ScreenStage>
          <div className={`sp-point is-${mark?.state || "idle"}`} role="status" aria-live="polite">
            <span className="sp-point-ic">{mark?.state === "shown" || mark?.state === "done" ? <Icon name="check" size={18} /> : <Icon name="target" size={18} />}</span>
            <span className="sp-point-txt">{status}</span>
            {mark && mark.state !== "missed" && mark.state !== "done" &&
              <button className="sp-text-btn" onClick={clearPoint}>Clear</button>}
          </div>
        </main>

        <aside className="sp-panel">
          <nav className="sp-tabs" role="tablist">
            {([["chat", "Chat", "chat"], ["steps", "Steps", "steps"], ["details", "Details", "info"]] as const).map(([k, label, ic]) => (
              <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? "is-on" : ""} onClick={() => setTab(k)}>
                <Icon name={ic} size={18} />{label}</button>))}
          </nav>
          <div className="sp-tabbody">
            {tab === "chat" && <>
              <Transcript lines={session.transcript} />
              {/* Typed here = said by the AI in the call, in their language (it comes back into the call if it left). */}
              <form className="sp-say" onSubmit={async (e) => { e.preventDefault(); const text = say.trim(); if (!text || saying) return;
                setSaying(true); setSay("");
                try { await api(`/api/sessions/${sid}/say`, { method: "POST", json: { text } }); }
                catch (er) { setSay(text); setError((er as Error).message); }
                finally { setSaying(false); } }}>
                <input value={say} onChange={(e) => setSay(e.target.value)} placeholder={`Type, and the AI says it to ${name}`}
                       aria-label="Make the AI say" enterKeyHint="send" />
                <button type="submit" disabled={!say.trim() || saying}>{saying ? "…" : "Say"}</button>
              </form>
            </>}
            {tab === "steps" && (<>
              {expecting && <p className="sp-waitfor"><b>Waiting for {name} to</b> {expecting.text}</p>}
              <Steps session={session} guide={guide} />
            </>)}
            {tab === "details" && (<>
              <dl className="sp-facts">
                {session.ticket_summary && <><dt>Issue</dt><dd>{session.ticket_summary}</dd></>}
                <dt>Topic</dt><dd>{guide?.title || "—"}</dd>
                <dt>Ticket</dt><dd>{session.ticket ? (session.ticket.url
                  ? <a href={session.ticket.url} target="_blank" rel="noreferrer">{session.ticket.key}</a> : session.ticket.local_id) : "—"}</dd>
                <dt>Last test</dt><dd>{last ? `${last.passed ? "Passed" : "Failed"}: ${last.detail}` : "—"}</dd>
                {session.expert && <><dt>Expert</dt><dd>{session.expert.name}: {session.expert.answer || session.expert.status}</dd></>}
              </dl>
              <h4 className="sp-h">What {name} did</h4>
              <ol className="sp-timeline">
                {acts.slice(-12).reverse().map((a, i) => (
                  <li key={`${a.ts}-${i}`}><time>{new Date(a.ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })}</time>{a.text}</li>))}
                {acts.length === 0 && <li className="sp-muted">Clicks, typing and tab changes show up here.</li>}
              </ol>
              <h4 className="sp-h">What happened</h4>
              <Events events={session.events.slice(-30)} />
              <details className="sp-more">
                <summary>More for the team</summary>
                <p className="sp-small">Open tabs: {tabs || "—"}</p>
                {latency.n > 0 && <p className="sp-small">Sees screen changes in {latency.median_ms} ms (p90 {latency.p90_ms} ms)
                  {latency.engine ? `, ${({ page: "reading the page directly", apple: "Apple Vision OCR", rapid: "RapidOCR" } as Record<string, string>)[latency.engine] || latency.engine}` : ""}.</p>}
                {session.usage && <p className="sp-small">AI tokens: {session.usage.calls} calls · {session.usage.input_tokens + session.usage.cache_read_tokens
                  + session.usage.cache_write_tokens} in ({session.usage.cache_read_tokens} cached) · {session.usage.output_tokens} out</p>}
                {keyframes.length > 0 && <div className="filmstrip">
                  {keyframes.slice(-8).map((k) => (
                    <a key={k.id} href={withKey(`/api/sessions/${sid}/keyframes/${k.id}.jpg`)} target="_blank" rel="noreferrer" title={`${k.why}: ${k.note}`}>
                      <img src={withKey(`/api/sessions/${sid}/keyframes/${k.id}.jpg`)} alt={`${k.why} at ${new Date(k.ts * 1000).toLocaleTimeString()}`} loading="lazy" />
                      <span>{k.why}</span>
                    </a>))}
                </div>}
                <p className="sp-small"><button className="sp-small-btn" disabled={turnsBusy} onClick={() => { setTurnsBusy(true);
                  api<TurnsReport>(`/api/sessions/${sid}/turns`).then(setTurns).catch((e) => setError(e.message)).finally(() => setTurnsBusy(false)); }}>
                  {turnsBusy ? "Loading…" : "Where the time goes"}</button>{" "}
                  <button className="sp-small-btn" onClick={() => api(`/api/sessions/${sid}/test-call`, { method: "POST" })
                    .then((r) => setError(r.ok ? `Calling ${r.to}…` : r.not_connected ? `Phone not connected (would call ${r.would_call || "no number"})` : `Call failed: ${r.error}`))
                    .catch((e) => setError(e.message))}>Test phone call</button></p>
                {turns && <div className="sp-scroll-x"><p className="sp-small">Median of answered turns: {SEGMENTS.filter(([k]) => turns.answered_medians[k] !== undefined)
                  .map(([k, label]) => `${label} ${turns.answered_medians[k]} ms`).join(" · ") || "no answered turns yet"}
                  {turns.tunnel?.median != null && <> · public tunnel now {turns.tunnel.median} ms</>}</p>
                  <table className="turns sp-small"><thead><tr><th>time</th><th>turn</th>{SEGMENTS.map(([, l]) => <th key={l}>{l}</th>)}</tr></thead>
                    <tbody>{turns.turns.slice(-15).reverse().map((t, i) => (
                      <tr key={i}><td>{new Date(t.at * 1000).toLocaleTimeString()}</td><td>{t.type}{t.end !== "ok" ? ` (${t.end})` : ""}</td>
                        {SEGMENTS.map(([k]) => <td key={k}>{t[k] ?? ""}</td>)}</tr>))}</tbody></table></div>}
                {runs.filter((r) => r.graph === "investigate").slice(0, 1).map((r) => <AgentGraph key={r._id} run={r} />)}
                {session.report && <div className="sp-report"><Markdown text={session.report} /></div>}
              </details>
            </>)}
          </div>
        </aside>
      </div>

      {error && <div className="sp-error" role="alert">{error}<button aria-label="Dismiss" onClick={() => setError("")}><Icon name="close" size={16} /></button></div>}
      <footer className="sp-bar">
        {!joined ? (
          <button className="sp-join" onClick={join} disabled={joining}>{joining ? "Joining…" : "Join the call"}</button>
        ) : (<>
          <button className={`sp-round${muted ? " is-off" : ""}`} onClick={toggleMic} aria-label={muted ? "Unmute" : "Mute"} title={muted ? "Unmute" : "Mute"}>
            <Icon name={muted ? "micOff" : "mic"} /></button>
          <button className="sp-pillbtn" onClick={() => api(`/api/sessions/${sid}/agent/resume`, { method: "POST" }).catch((e) => setError(e.message))}
                  title="The AI takes over the call again"><Icon name="sparkle" size={18} />Hand back to AI</button>
          <button className="sp-round is-end" onClick={leave} aria-label="Leave the call" title="Leave the call"><Icon name="callEnd" /></button>
        </>)}
      </footer>
    </div>
  );
}
