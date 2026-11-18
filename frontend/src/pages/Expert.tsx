import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { api, Line } from "../lib/api";

type Q = { question: string; topic: string; status: string; answer: string | null; customer: string; transcript: Line[] };

export default function Expert() {
  const { qid = "" } = useParams();
  const [q, setQ] = useState<Q | null>(null);
  const [answer, setAnswer] = useState("");
  const [msg, setMsg] = useState("");

  const load = () => api<Q>(`/api/expert/${qid}`).then(setQ).catch((e) => setMsg(e.message));
  useEffect(() => { load(); }, [qid]);

  async function send(e: React.FormEvent) {
    e.preventDefault();
    try {
      await api(`/api/expert/${qid}/answer`, { method: "POST", json: { answer } });
      setMsg("Sent! The AI is telling the customer now.");
      load();
    } catch (err: any) { setMsg(err.message); }
  }

  if (!q) return <div className="page center muted">{msg || "Loading…"}</div>;
  return (
    <div className="page narrow">
      <div className="card">
        <div className="muted small">Live call · {q.customer} · topic: {q.topic}</div>
        <h1>The AI needs your help</h1>
        <blockquote>{q.question}</blockquote>
        {q.status === "open" ? (
          <form onSubmit={send} className="stack">
            <label htmlFor="ans">Your answer (the AI will say it to the customer)</label>
            <textarea id="ans" rows={4} value={answer} onChange={(e) => setAnswer(e.target.value)} required autoFocus />
            <button className="primary">Send answer</button>
          </form>
        ) : (
          <p><b>Status:</b> {q.status}{q.answer && <> · <b>Answer:</b> {q.answer}</>}</p>
        )}
        {msg && <p className="ok">{msg}</p>}
        <h3>Recent conversation</h3>
        {q.transcript.map((l, i) => <div key={i} className="small"><b>{l.role}:</b> {l.text}</div>)}
      </div>
    </div>
  );
}
