import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, authToken, Guide, Pack, teamKey } from "../lib/api";
import { useLanguages } from "../components/LangPicker";

type Status = { integrations: Record<string, boolean>; public_base_url: string; model: string };

/** Realistic tickets for the demo products (the AI reads them back at the start of the call). */
export const SAMPLE_TICKETS: Record<string, string> = {
  "agora-console": "Subject: Our Hindi voice bot sounds American\n\nHi team, we built a Hindi pizza-ordering voice bot on Agora " +
    "with a Murf voice. Our customers in India say it doesn't understand them when they speak Hindi, and it talks with an " +
    "American accent. Please help, we launch next week!\n\nPriya, PizzaCo",
  invoiceflow: "Subject: Invoices not reaching customers\n\nHello, since Monday none of our customers are getting the " +
    "invoices we send from InvoiceFlow. Nothing shows an error on our side. Can someone help?\n\nThanks, Dana (Acme)",
};

export default function Home() {
  const [packs, setPacks] = useState<Pack[]>([]);
  const [status, setStatus] = useState<Status | null>(null);
  const [packId, setPackId] = useState("invoiceflow");
  const [guideId, setGuideId] = useState("");
  const [name, setName] = useState("Dana");
  const [language, setLanguage] = useState("");   // "" = auto: a returning customer's language, else English
  const [ticket, setTicket] = useState("");        // what the customer wrote to support: the AI opens with it
  const [busy, setBusy] = useState(false);
  const langs = useLanguages();
  const [learned, setLearned] = useState<{ lessons_applied: number; calls_reviewed: number; guides_learned: number } | null>(null);
  const [created, setCreated] = useState<{ _id: string; account_id: string | null } | null>(null);
  const [error, setError] = useState("");
  const nav = useNavigate();
  // The public link (anyone but the team on this machine): the front door is the sign-in and the onboarding.
  const visitor = !["localhost", "127.0.0.1"].includes(location.hostname) && !teamKey();

  useEffect(() => {
    if (visitor) { nav(authToken() ? "/onboarding" : "/login", { replace: true }); return; }
    api<Pack[]>("/api/packs").then(setPacks);
    api<Status>("/api/status").then(setStatus);
    api("/api/learning/stats").then(setLearned).catch(() => {});
  }, []);
  const pack = packs.find((p) => p._id === packId);

  async function start() {
    setError("");
    setBusy(true);
    try {
      const s = await api("/api/sessions", { method: "POST", json: { pack_id: packId, guide_id: guideId || null, customer_name: name,
                                                                      language: language || null, ticket: ticket.trim() || null } });
      setCreated(s);
    } catch (e: any) { setError(e.message); }
    finally { setBusy(false); }
  }

  async function reset() {
    await api("/api/demo/reset", { method: "POST" });
    setError("Demo reset: InvoiceFlow's bug is planted again.");
  }

  if (visitor) return null;
  const productLink = (acct: string | null) => pack?.product_url?.startsWith("/") ? `${pack.product_url}?acct=${acct || "acme"}` : pack?.product_url;

  return (
    <div className="page">
      <header className="hero">
        <h1>AI Implementation Engineer</h1>
        <p>Watches your customer's screen, guides them by voice, proves the fix with a real test, and brings in a human when needed.
          One engine, any SaaS: everything product-specific is a pack.</p>
        <nav className="row">
          <Link to="/admin" className="btn">Admin: product packs</Link>
          <Link to="/login" className="btn" target="_blank">👋 Customer onboarding (sign-in)</Link>
          <Link to="/teach" className="btn">🎓 Teach the AI a task</Link>
          <Link to="/learning" className="btn">🧠 What the AI learned{learned ? ` (${learned.lessons_applied + learned.guides_learned})` : ""}</Link>
          <Link to="/app?acct=acme" className="btn" target="_blank">Open InvoiceFlow (demo product)</Link>
          <button onClick={reset}>Reset demo</button>
        </nav>
      </header>

      <DemoCard packs={packs} />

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
                {pack?.guides.filter((g) => g.type !== "demo").map((g) => <option key={g._id} value={g._id}>[{g.type}] {g.title}</option>)}
              </select>
            </label>
            <label>Customer's ticket or email (optional: the AI opens the call by reading it back and asking "is that the problem?")
              <textarea rows={4} value={ticket} onChange={(e) => { setTicket(e.target.value); setCreated(null); }}
                        placeholder="Paste what the customer wrote to support…" />
            </label>
            {SAMPLE_TICKETS[packId] && !ticket && (
              <button type="button" className="link" onClick={() => setTicket(SAMPLE_TICKETS[packId])}>Use a sample ticket</button>)}
            <label>Language the AI starts in (the customer can switch any time)
              <select value={language} onChange={(e) => setLanguage(e.target.value)}>
                <option value="">Auto: remembered language, otherwise English</option>
                {langs.map((l) => <option key={l.code} value={l.code}>{l.native}{l.native !== l.name ? ` · ${l.name}` : ""}</option>)}
              </select>
            </label>
            <button className="primary" onClick={start} disabled={busy}>{busy ? (ticket.trim() ? "Reading the ticket…" : "Creating…") : "Create meeting link"}</button>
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

/** Product demos, a category of their own: the AI walks a client or a new joiner through a feature on the real product,
 * explaining each part with an example and answering questions in between (guides of type "demo"). */
function DemoCard({ packs }: { packs: Pack[] }) {
  const demos: { pack: Pack; guide: Guide }[] = packs.flatMap((p) => p.guides.filter((g) => g.type === "demo").map((g) => ({ pack: p, guide: g })));
  const [pick, setPick] = useState("");
  const [name, setName] = useState("");
  const [language, setLanguage] = useState("");
  const [busy, setBusy] = useState(false);
  const [made, setMade] = useState<{ _id: string } | null>(null);
  const [error, setError] = useState("");
  const langs = useLanguages();
  const nav = useNavigate();
  if (!demos.length) return null;
  const chosen = demos.find((d) => d.guide._id === pick) || demos[0];

  async function start() {
    setError("");
    setBusy(true);
    try {
      setMade(await api("/api/sessions", { method: "POST", json: { pack_id: chosen.pack._id, guide_id: chosen.guide._id,
                                                                   customer_name: name.trim() || "there", language: language || null } }));
    } catch (e: any) { setError(e.message); }
    finally { setBusy(false); }
  }

  return (
    <section className="card demo-card" aria-labelledby="demo-h">
      <div className="demo-head">
        <span className="badge">Product demo</span>
        <h2 id="demo-h">Show a client or a new joiner how a feature works</h2>
        <p className="muted small">The AI walks them through it on the real product: what each part is, a real example, one click at a time.
          They can stop it with a question any time.</p>
      </div>
      <div className="demo-grid">
        <div className="stack">
          <label>Demo
            <select value={chosen.guide._id} onChange={(e) => { setPick(e.target.value); setMade(null); }}>
              {demos.map((d) => <option key={d.guide._id} value={d.guide._id}>{d.pack.name}: {d.guide.title.replace(/^Demo: /, "")}</option>)}
            </select>
          </label>
          <label>Who's watching (first name)
            <input value={name} onChange={(e) => { setName(e.target.value); setMade(null); }} placeholder="Priya" />
          </label>
          <label>Language
            <select value={language} onChange={(e) => setLanguage(e.target.value)}>
              <option value="">English (they can switch any time)</option>
              {langs.filter((l) => l.code !== "en").map((l) => <option key={l.code} value={l.code}>{l.native}{l.native !== l.name ? ` · ${l.name}` : ""}</option>)}
            </select>
          </label>
          <button className="primary" onClick={start} disabled={busy}>{busy ? "Creating…" : "Create demo link"}</button>
          {error && <p className="error">{error}</p>}
        </div>
        <div>
          <h3>What it covers{chosen.guide.minutes ? ` · about ${chosen.guide.minutes} min` : ""}</h3>
          <ol className="demo-steps">
            {(chosen.guide.steps || []).map((st, i) => <li key={i}>{st.title}</li>)}
          </ol>
        </div>
      </div>
      {made && (
        <div className="links">
          <p><b>Demo meeting:</b> <a href={`/meet/${made._id}`} target="_blank">/meet/{made._id}</a></p>
          <p><b>Watch it live:</b> <a href={`/agent/${made._id}`} target="_blank">/agent/{made._id}</a></p>
          {chosen.pack.product_url && <p><b>Product to share:</b> <a href={chosen.pack.product_url} target="_blank">{chosen.pack.product_url}</a></p>}
          <button onClick={() => nav(`/meet/${made._id}`)}>Open demo here</button>
        </div>
      )}
    </section>
  );
}
