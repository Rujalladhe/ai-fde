import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, Pack } from "../lib/api";
import { useLanguages } from "../components/LangPicker";

type Status = { integrations: Record<string, boolean>; public_base_url: string; model: string };

export default function Home() {
  const [packs, setPacks] = useState<Pack[]>([]);
  const [status, setStatus] = useState<Status | null>(null);
  const [packId, setPackId] = useState("invoiceflow");
  const [guideId, setGuideId] = useState("");
  const [name, setName] = useState("Dana");
  const [language, setLanguage] = useState("");   // "" = auto: a returning customer's language, else English
  const langs = useLanguages();
  const [learned, setLearned] = useState<{ lessons_applied: number; calls_reviewed: number; guides_learned: number } | null>(null);
  const [created, setCreated] = useState<{ _id: string; account_id: string | null } | null>(null);
  const [error, setError] = useState("");
  const nav = useNavigate();

  useEffect(() => {
    api<Pack[]>("/api/packs").then(setPacks);
    api<Status>("/api/status").then(setStatus);
    api("/api/learning/stats").then(setLearned).catch(() => {});
  }, []);
  const pack = packs.find((p) => p._id === packId);

  async function start() {
    setError("");
    try {
      const s = await api("/api/sessions", { method: "POST", json: { pack_id: packId, guide_id: guideId || null, customer_name: name, language: language || null } });
      setCreated(s);
    } catch (e: any) { setError(e.message); }
  }

  async function reset() {
    await api("/api/demo/reset", { method: "POST" });
    setError("Demo reset: InvoiceFlow's bug is planted again.");
  }

  const productLink = (acct: string | null) => pack?.product_url?.startsWith("/") ? `${pack.product_url}?acct=${acct || "acme"}` : pack?.product_url;

  return (
    <div className="page">
      <header className="hero">
        <h1>AI Implementation Engineer</h1>
        <p>Watches your customer's screen, guides them by voice, proves the fix with a real test, and brings in a human when needed.
          One engine, any SaaS: everything product-specific is a pack.</p>
        <nav className="row">
          <Link to="/admin" className="btn">Admin: product packs</Link>
          <Link to="/teach" className="btn">🎓 Teach the AI a task</Link>
          <Link to="/learning" className="btn">🧠 What the AI learned{learned ? ` (${learned.lessons_applied + learned.guides_learned})` : ""}</Link>
          <Link to="/app?acct=acme" className="btn" target="_blank">Open InvoiceFlow (demo product)</Link>
          <button onClick={reset}>Reset demo</button>
        </nav>
      </header>

      <div className="grid2">
        <section className="card">
          <h2>Start a help session</h2>
          <div className="stack">
            <label>Customer name<input value={name} onChange={(e) => setName(e.target.value)} /></label>
            <label>Product
              <select value={packId} onChange={(e) => { setPackId(e.target.value); setGuideId(""); setCreated(null); }}>
                {packs.map((p) => <option key={p._id} value={p._id}>{p.name}{p.screen_only ? " (screen-only)" : ""}</option>)}
              </select>
            </label>
            <label>Topic
              <select value={guideId} onChange={(e) => { setGuideId(e.target.value); setCreated(null); }}>
                <option value="">Let the AI find out</option>
                {pack?.guides.map((g) => <option key={g._id} value={g._id}>[{g.type}] {g.title}</option>)}
              </select>
            </label>
            <label>Language the AI starts in (the customer can switch any time)
              <select value={language} onChange={(e) => setLanguage(e.target.value)}>
                <option value="">Auto: remembered language, otherwise English</option>
                {langs.map((l) => <option key={l.code} value={l.code}>{l.native}{l.native !== l.name ? ` · ${l.name}` : ""}</option>)}
              </select>
            </label>
            <button className="primary" onClick={start}>Create meeting link</button>
          </div>
          {created && (
            <div className="links">
              <p><b>Customer meeting:</b> <a href={`/meet/${created._id}`} target="_blank">/meet/{created._id}</a></p>
              <p><b>Specialist view:</b> <a href={`/agent/${created._id}`} target="_blank">/agent/{created._id}</a></p>
              {productLink(created.account_id) && <p><b>Product to share:</b> <a href={productLink(created.account_id)} target="_blank">{productLink(created.account_id)}</a></p>}
              <button onClick={() => nav(`/meet/${created._id}`)}>Open meeting here</button>
            </div>
          )}
          {error && <p className="muted">{error}</p>}
        </section>

        <section className="card">
          <h2>Connections</h2>
          <ul className="status">
            {status && Object.entries(status.integrations).map(([k, v]) => (
              <li key={k}><span className={v ? "on" : "off"}>{v ? "●" : "○"}</span> {k}{!v && <span className="muted small"> not connected</span>}</li>
            ))}
          </ul>
          {status && !status.integrations.public_url && <p className="small muted">Voice needs a public URL: run <code>scripts/tunnel.sh</code>.</p>}
          {status && !status.integrations.claude && <p className="small muted">No Claude key: the AI runs in scripted mode (OCR + steps).</p>}
        </section>
      </div>
    </div>
  );
}
