import { useEffect, useRef, useState } from "react";
import { AgentRun, api, Ev, Guide, Line, PlayAudio, Session, TeachAction, wsUrl } from "./api";

/** Live session state over WebSocket (state, transcript, events, frame ticks). */
export function useSession(sid: string) {
  const [session, setSession] = useState<Session | null>(null);
  const [guide, setGuide] = useState<Guide | null>(null);
  const [frameTick, setFrameTick] = useState(0);
  const [connected, setConnected] = useState(false);
  const [pointerConnected, setPointerConnected] = useState(false);   // the extension is listening to THIS session
  const [runs, setRuns] = useState<Record<string, AgentRun>>({});     // agent teams working on this session
  const [actions, setActions] = useState<TeachAction[]>([]);           // teach mode: what the expert did
  const [audio, setAudio] = useState<PlayAudio | null>(null);          // a voice sample the AI asked the page to play
  const [latency, setLatency] = useState<{ n: number; median_ms?: number; p90_ms?: number; last_ms?: number; engine?: string }>({ n: 0 });
  const wsRef = useRef<WebSocket | null>(null);

  useEffect(() => {
    let stop = false;
    api<Session>(`/api/sessions/${sid}`).then(setSession).catch(() => {});
    api<AgentRun[]>(`/api/learning/runs?session_id=${sid}`).then((rs) => setRuns(Object.fromEntries(rs.map((r) => [r._id, r])))).catch(() => {});
    api<TeachAction[]>(`/api/teach/${sid}/actions`).then(setActions).catch(() => {});
    api(`/api/sessions/${sid}/latency`).then(setLatency).catch(() => {});
    const connect = () => {
      const ws = new WebSocket(wsUrl(`/ws/sessions/${sid}`));
      wsRef.current = ws;
      ws.onopen = () => setConnected(true);
      ws.onclose = () => { setConnected(false); if (!stop) setTimeout(connect, 1500); };
      ws.onmessage = (m) => {
        const { event, data } = JSON.parse(m.data);
        if (event === "state") setSession(data);
        else if (event === "transcript")
          setSession((s) => (s ? { ...s, transcript: [...s.transcript, data as Line] } : s));
        else if (event === "event") setSession((s) => (s ? { ...s, events: [...s.events, data as Ev] } : s));
        else if (event === "frame") { setFrameTick(data.ts); if (data.latency) setLatency(data.latency); }
        else if (event === "pointer") setPointerConnected(!!data.connected);
        else if (event === "agent_run") setRuns((r) => ({ ...r, [data._id]: data as AgentRun }));
        else if (event === "play_audio") setAudio(data as PlayAudio);
        else if (event === "teach_action") setActions((a) => (a.some((x) => x.id === data.id) ? a : [...a, data as TeachAction]));
        else if (event === "hush") window.dispatchEvent(new CustomEvent("ai-hush", { detail: data }));   // see Meet.tsx
      };
    };
    connect();
    return () => { stop = true; wsRef.current?.close(); };
  }, [sid]);

  useEffect(() => {
    if (session?.guide_id && session.guide_id !== guide?._id) {
      api(`/api/packs/${session.pack_id}`).then((p) => setGuide(p.guides.find((g: Guide) => g._id === session.guide_id) || null));
    }
  }, [session?.guide_id]);

  const runList = Object.values(runs).sort((a, b) => b.started_at - a.started_at);
  return { session, guide, frameTick, connected, pointerConnected, runs: runList, actions, latency, audio };
}
