import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { AgentRun, api, Lesson, Pack } from "../lib/api";
import { AgentGraph } from "../components/AgentGraph";
import { useLanguages } from "../components/LangPicker";

type Stats = { calls_reviewed: number; lessons_applied: number; lessons_pending: number; customers_remembered: number; guides_learned: number };
type Customer = { _id: string; name: string; language: string; last_seen: number; history: { topic: string; outcome: string; note: string; ts: number }[] };

const KIND: Record<string, string> = { hint: "Better hint", mistake: "New mistake check", faq: "FAQ answer", product_note: "Product fact" };

/** Everything the AI taught itself: lessons from past calls, remembered customers, guides learned by watching. */
export default function Learning() {
  const [stats, setStats] = useState<Stats | null>(null);
  const [lessons, setLessons] = useState<Lesson[]>([]);
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [runs, setRuns] = useState<AgentRun[]>([]);
  const [packs, setPacks] = useState<Pack[]>([]);
  const [error, setError] = useState("");
  const langs = useLanguages();
  const langName = (c: string) => langs.find((l) => l.code === c)?.name || c;

  const load = () => {
    api<Stats>("/api/learning/stats").then(setStats);
    api<Lesson[]>("/api/learning/lessons").then(setLessons);
    api<Customer[]>("/api/learning/customers").then(setCustomers);
    api<AgentRun[]>("/api/learning/runs").then(setRuns);
    api<Pack[]>("/api/packs").then(setPacks);
  };
  useEffect(() => { load(); const t = setInterval(load, 8000); return () => clearInterval(t); }, []);

  const stepName = (l: Lesson) => {
    if (l.step_index == null) return "";
    for (const p of packs) for (const g of p.guides) if (g._id === l.guide_id) return `${g.title}, step ${l.step_index + 1}`;
    return `step ${l.step_index + 1}`;
  };
  async function act(l: Lesson, what: "apply" | "dismiss") {
    try { await api(`/api/learning/lessons/${l._id}/${what}`, { method: "POST" }); load(); }
    catch (e: any) { setError(e.message); }
  }
  const pending = lessons.filter((l) => l.status === "pending");
  const applied = lessons.filter((l) => l.status === "applied");

  return (
    <div className="page">
      <header className="row between"><h1>What the AI learned</h1><Link to="/">← Home</Link></header>
      <p className="muted">After every call, a reflection team reviews where the customer got stuck and proposes
        improvements. Answers a human expert gave are added to the knowledge base right away; everything else waits for your OK.</p>

      {stats && (
        <div className="tiles">
          <div className="tile"><b>{stats.calls_reviewed}</b><span>calls reviewed</span></div>
          <div className="tile"><b>{stats.lessons_applied}</b><span>lessons applied</span></div>
          <div className="tile"><b>{stats.lessons_pending}</b><span>waiting for you</span></div>
          <div className="tile"><b>{stats.guides_learned}</b><span>guides learned by watching</span></div>
          <div className="tile"><b>{stats.customers_remembered}</b><span>customers remembered</span></div>
        </div>
      )}
      {error && <div className="error">{error}</div>}

      <div className="grid2">
        <section className="card stack">
          <h2>Waiting for your approval</h2>
          {pending.length === 0 && <div className="muted">Nothing to review. Finish a help call and the AI reviews it.</div>}
          {pending.map((l) => (
            <article key={l._id} className="lesson">
              <div className="row between"><span className="badge">{KIND[l.kind]}</span><span className="muted small">{stepName(l)}</span></div>
              <h4>{l.title}</h4>
              {l.kind === "hint" && <p>New hint: <q>{l.proposal}</q></p>}
              {l.kind === "mistake" && <p>When the screen shows <code>{l.pattern}</code>, say: <q>{l.say}</q></p>}
              {l.kind === "faq" && <p><b>Q:</b> {l.question}<br /><b>A:</b> {l.proposal}</p>}
              {l.kind === "product_note" && <p>{l.proposal}</p>}
              <p className="muted small">Why: {l.evidence}</p>
              <div className="row">
                <button className="primary" onClick={() => act(l, "apply")}>Apply</button>
                <button onClick={() => act(l, "dismiss")}>Dismiss</button>
              </div>
            </article>
          ))}

          <h2>Already learned</h2>
          {applied.length === 0 && <div className="muted">No lessons applied yet.</div>}
          <ul className="applied">
            {applied.map((l) => (
              <li key={l._id}><span className="badge">{KIND[l.kind]}</span> {l.title}
                <span className="muted small"> · {l.applied_by?.startsWith("auto") ? "learned automatically" : "approved"}</span></li>
            ))}
          </ul>
        </section>

        <section className="stack">
          <div className="card">
            <h2>Customers the AI remembers</h2>
            {customers.length === 0 && <div className="muted">None yet.</div>}
            <ul className="customers">
              {customers.map((c) => {
                const last = c.history?.[c.history.length - 1];
                return (
                  <li key={c._id}>
                    <b>{c.name}</b> <span className="muted small">· {c.history?.length || 0} call(s) · speaks {langName(c.language)}</span>
                    {last && <div className="small">{last.topic}: {last.outcome || "—"}{last.note && <> · <i>{last.note}</i></>}</div>}
                  </li>
                );
              })}
            </ul>
          </div>
          <div className="card stack">
            <h2>Recent agent runs</h2>
            {runs.length === 0 && <div className="muted">No runs yet.</div>}
            {runs.slice(0, 4).map((r) => <AgentGraph key={r._id} run={r} compact />)}
          </div>
        </section>
      </div>
    </div>
  );
}
