import { useEffect, useRef, useState } from "react";
import { api, Ev, Guide, Line, Session } from "./api";

/** Live session state over WebSocket (state, transcript, events, frame ticks). */
export function useSession(sid: string) {
  const [session, setSession] = useState<Session | null>(null);
  const [guide, setGuide] = useState<Guide | null>(null);
  const [frameTick, setFrameTick] = useState(0);
  const [connected, setConnected] = useState(false);
  const [pointerConnected, setPointerConnected] = useState(false);   // the extension is listening to THIS session
  const wsRef = useRef<WebSocket | null>(null);

  useEffect(() => {
    let stop = false;
    api<Session>(`/api/sessions/${sid}`).then(setSession).catch(() => {});
    const connect = () => {
      const proto = location.protocol === "https:" ? "wss" : "ws";
      const ws = new WebSocket(`${proto}://${location.host}/ws/sessions/${sid}`);
      wsRef.current = ws;
      ws.onopen = () => setConnected(true);
      ws.onclose = () => { setConnected(false); if (!stop) setTimeout(connect, 1500); };
      ws.onmessage = (m) => {
        const { event, data } = JSON.parse(m.data);
        if (event === "state") setSession(data);
        else if (event === "transcript")
          setSession((s) => (s ? { ...s, transcript: [...s.transcript, data as Line] } : s));
        else if (event === "event") setSession((s) => (s ? { ...s, events: [...s.events, data as Ev] } : s));
        else if (event === "frame") setFrameTick(data.ts);
        else if (event === "pointer") setPointerConnected(!!data.connected);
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

  return { session, guide, frameTick, connected, pointerConnected };
}
