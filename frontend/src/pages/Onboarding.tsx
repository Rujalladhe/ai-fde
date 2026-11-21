import { DragEvent, ReactNode, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, authUser, clearAuth } from "../lib/api";
import { Icon, IconName } from "../components/meet/Icon";
import { useLanguages } from "../components/LangPicker";
import { ObLogo } from "./Login";
import { SAMPLE_TICKETS } from "./Home";
import "../onboard.css";

type GuideLite = { _id: string; title: string; type: string; minutes?: number; steps: string[] };
type Product = { _id: string; name: string; description: string; product_url: string; logo_url?: string; screen_only: boolean;
  docs: { id: string; title: string; chunks: number }[]; mine: boolean; guides: GuideLite[] };
type Repo = { repo: string; url: string; description: string; private: boolean; default_branch: string; language: string;
  stars: number; open_issues: number };
type Sess = { sid: string; kind: "demo" | "ticket"; guide_id: string | null; pack_id: string; title: string; product: string;
  product_url: string; created_at: number; status: "ready" | "live" | "ended" | "done" };
type State = { workspace: string; user: string; step: number; pack_id: string; name: string; ticket: string; language: string;
  github: Repo | null; docs: { id: string; title: string; chunks: number; pack_id: string }[]; sessions: Sess[];
  products: Product[]; connections: Record<string, boolean>; tools?: Record<string, ToolStatus> };
type ToolStatus = { connected: boolean; source?: "workspace" | "server"; label?: string; checked_at?: number; last_used?: number };

const STEPS: { title: string; hint: string; icon: IconName }[] = [
  { title: "Product", hint: "What we're onboarding", icon: "popout" },
  { title: "Docs", hint: "What the AI should know", icon: "report" },
  { title: "Connect", hint: "GitHub and your tools", icon: "target" },
  { title: "Ticket", hint: "What you need help with", icon: "chat" },
  { title: "Sessions", hint: "Demo, fix, then join", icon: "cam" },
];

/** Self-serve onboarding for people who get the public link: product, docs, GitHub, ticket, then a session
 * (a product demo, or solving their ticket) that opens the meeting's "Ready to join?" screen. */
export default function Onboarding() {
  const nav = useNavigate();
  const [st, setSt] = useState<State | null>(null);
  const [step, setStep] = useState(0);
  const [ready, setReady] = useState<Sess | null>(null);
  const [error, setError] = useState("");
  const user = authUser();

  useEffect(() => { document.title = "Onboarding · ImplementAI"; }, []);
  useEffect(() => {
    api<State>("/api/onboarding").then((s) => { setSt(s); setStep(s.step || 0); })
      .catch(() => { clearAuth(); nav("/login?next=/onboarding", { replace: true }); });
  }, []);
  // Coming back from a call: refresh the sessions' status when the tab is shown again.
  useEffect(() => {
    const onShow = () => { if (!document.hidden) api<State>("/api/onboarding").then(setSt).catch(() => {}); };
    document.addEventListener("visibilitychange", onShow);
    return () => document.removeEventListener("visibilitychange", onShow);
  }, []);

  async function save(fields: Partial<Pick<State, "step" | "pack_id" | "name" | "ticket" | "language">>) {
    setError("");
    try { setSt(await api<State>("/api/onboarding", { method: "PUT", json: fields })); }
    catch (e: any) { setError(e.message); throw e; }
  }
  function go(n: number) {
    setReady(null);
    setStep(n);
    window.scrollTo({ top: 0, behavior: "smooth" });
    if (st && n > st.step) save({ step: n }).catch(() => {});
  }
  function signOut() { clearAuth(); nav("/login", { replace: true }); }

  if (!st) return <div className="ob ob-loading"><span className="ob-spinner" /> Loading your onboarding…</div>;
  const product = st.products.find((p) => p._id === st.pack_id) || st.products[0];
  const done = [st.step > 0, st.docs.length > 0 || st.step > 1, !!st.github || st.step > 2, !!st.ticket.trim(),
                st.sessions.some((s) => s.status === "done" || s.status === "ended")];
  const pct = Math.round((done.filter(Boolean).length / STEPS.length) * 100);

  return (
    <div className="ob ob-app">
      <header className="ob-top">
        <div className="ob-top-left"><ObLogo /><span className="ob-top-tag">Onboarding</span></div>
        <div className="ob-top-right">
          <span className="ob-user"><span className="ob-avatar" aria-hidden="true">{(user?.username || "?")[0].toUpperCase()}</span>
            <span className="ob-user-name">{user?.username}{user?.test && <small>Test account</small>}</span></span>
          <button className="ob-btn ob-text" onClick={signOut}>Sign out</button>
        </div>
      </header>

      <div className="ob-shell">
        <nav className="ob-rail" aria-label="Onboarding steps">
          <div className="ob-rail-head">
            <b>Get set up</b>
            <span>{pct}% done</span>
          </div>
          <div className="ob-progress" aria-hidden="true"><i style={{ width: `${pct}%` }} /></div>
          <ol>
            {STEPS.map((s, i) => (
              <li key={s.title}>
                <button className={`ob-rail-item ${i === step && !ready ? "is-on" : ""} ${done[i] ? "is-done" : ""}`}
                        onClick={() => go(i)} aria-current={i === step ? "step" : undefined}>
                  <span className="ob-rail-dot">{done[i] ? <Icon name="check" size={16} /> : i + 1}</span>
                  <span className="ob-rail-text"><b>{s.title}</b><small>{s.hint}</small></span>
                </button>
              </li>
            ))}
          </ol>
          {user?.test && <p className="ob-rail-note">You're on the shared test account: this sign-in has its own fresh workspace.</p>}
        </nav>

        <main className="ob-main">
          {ready ? <ReadyPanel s={ready} onBack={() => setReady(null)} onJoin={() => nav(`/meet/${ready.sid}`)} />
            : <>
              {step === 0 && <StepProduct st={st} setSt={setSt} save={save} next={() => go(1)} />}
              {step === 1 && <StepDocs st={st} setSt={setSt} product={product} back={() => go(0)} next={() => go(2)} />}
              {step === 2 && <StepConnect st={st} setSt={setSt} product={product} back={() => go(1)} next={() => go(3)} />}
              {step === 3 && <StepTicket st={st} save={save} product={product} back={() => go(2)} next={() => go(4)} />}
              {step === 4 && <StepSessions st={st} setSt={setSt} product={product} back={() => go(3)} toTicket={() => go(3)}
                                           onReady={setReady} onJoin={(sid) => nav(`/meet/${sid}`)} />}
            </>}
          {error && <p className="ob-error" role="alert"><Icon name="error" size={18} />{error}</p>}
        </main>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ layout pieces

function StepCard({ n, title, sub, children, footer }: { n: number; title: string; sub: ReactNode; children: ReactNode; footer?: ReactNode }) {
  return (
    <section className="ob-card" aria-labelledby={`ob-h-${n}`}>
      <p className="ob-eyebrow">Step {n + 1} of {STEPS.length}</p>
      <h1 id={`ob-h-${n}`}>{title}</h1>
      <p className="ob-sub">{sub}</p>
      <div className="ob-body">{children}</div>
      {footer && <div className="ob-foot">{footer}</div>}
    </section>
  );
}

function Foot({ back, next, nextLabel = "Continue", skip = false, busy = false }:
              { back?: () => void; next: () => void; nextLabel?: string; skip?: boolean; busy?: boolean }) {
  return (
    <>
      {back ? <button className="ob-btn ob-text" onClick={back}>Back</button> : <span />}
      <button className={`ob-btn ${skip ? "ob-tonal" : "ob-primary"}`} onClick={next} disabled={busy}>
        {busy ? <span className="ob-spinner" /> : null}{skip ? "Skip for now" : nextLabel}
        {!skip && !busy && <span className="ob-arrow" aria-hidden="true">→</span>}
      </button>
    </>
  );
}

function ProductMark({ p, size = 40 }: { p: { name: string; logo_url?: string }; size?: number }) {
  const hue = [...p.name].reduce((h, c) => (h * 31 + c.charCodeAt(0)) % 360, 7);
  return p.logo_url
    ? <img className="ob-mark" src={p.logo_url} alt="" width={size} height={size} />
    : <span className="ob-mark" style={{ width: size, height: size, background: `hsl(${hue} 65% 45%)` }} aria-hidden="true">{p.name[0]}</span>;
}

function GitHubMark({ size = 20 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" aria-hidden="true" focusable="false">
      <path fill="currentColor" d="M8 0c4.42 0 8 3.58 8 8a8.013 8.013 0 0 1-5.45 7.59c-.4.08-.55-.17-.55-.38 0-.27.01-1.13.01-2.2 0-.75-.25-1.23-.54-1.48 1.78-.2 3.65-.88 3.65-3.95 0-.88-.31-1.59-.82-2.15.08-.2.36-1.02-.08-2.12 0 0-.67-.22-2.2.82-.64-.18-1.32-.27-2-.27-.68 0-1.36.09-2 .27-1.53-1.03-2.2-.82-2.2-.82-.44 1.1-.16 1.92-.08 2.12-.51.56-.82 1.28-.82 2.15 0 3.06 1.86 3.75 3.64 3.95-.23.2-.44.55-.51 1.07-.46.21-1.61.55-2.33-.66-.15-.24-.6-.83-1.23-.82-.67.01-.27.38.01.53.34.19.73.9.82 1.13.16.45.68 1.31 2.69.94 0 .67.01 1.3.01 1.49 0 .21-.15.45-.55.38A7.995 7.995 0 0 1 0 8c0-4.42 3.58-8 8-8Z" />
    </svg>
  );
}

// ------------------------------------------------------------------ 1. Product

function StepProduct({ st, setSt, save, next }: { st: State; setSt: (s: State) => void; save: (f: any) => Promise<void>; next: () => void }) {
  const [adding, setAdding] = useState(false);
  const [form, setForm] = useState({ name: "", url: "", description: "" });
  const [name, setName] = useState(st.name);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function addProduct() {
    setError("");
    setBusy(true);
    try {
      setSt(await api<State>("/api/onboarding/product", { method: "POST", json: form }));
      setAdding(false);
      setForm({ name: "", url: "", description: "" });
    } catch (e: any) { setError(e.message); } finally { setBusy(false); }
  }
  async function cont() {
    setBusy(true);
    try { if (name.trim() && name.trim() !== st.name) await save({ name: name.trim() }); next(); }
    catch { /* shown by save */ } finally { setBusy(false); }
  }

  return (
    <StepCard n={0} title="Which product are we onboarding?"
              sub="Pick one of ours to try, or add your own SaaS. The AI guides you on its real screens."
              footer={<Foot next={cont} busy={busy} />}>
      <div className="ob-products" role="radiogroup" aria-label="Product">
        {st.products.map((p) => {
          const demos = p.guides.filter((g) => g.type === "demo" || g.type === "tour").length;
          const fixes = p.guides.length - demos;
          return (
            <button key={p._id} role="radio" aria-checked={p._id === st.pack_id}
                    className={`ob-product ${p._id === st.pack_id ? "is-on" : ""}`}
                    onClick={() => save({ pack_id: p._id }).catch(() => {})}>
              <ProductMark p={p} />
              <span className="ob-product-text">
                <b>{p.name}{p.mine && <em>Yours</em>}</b>
                <small>{p.description || p.product_url || "Your product"}</small>
                <span className="ob-chips">
                  {demos > 0 && <span className="ob-chip">{demos} demo{demos > 1 ? "s" : ""}</span>}
                  {fixes > 0 && <span className="ob-chip">{fixes} guided fix{fixes > 1 ? "es" : ""}</span>}
                  {p.docs.length > 0 && <span className="ob-chip">{p.docs.length} doc{p.docs.length > 1 ? "s" : ""}</span>}
                </span>
              </span>
              <span className="ob-radio" aria-hidden="true" />
            </button>
          );
        })}
        {!adding && (
          <button className="ob-product ob-product-add" onClick={() => setAdding(true)}>
            <span className="ob-mark ob-mark-add" aria-hidden="true">+</span>
            <span className="ob-product-text"><b>Add your own SaaS</b><small>Name and link: the AI learns it from your screen and docs.</small></span>
          </button>
        )}
      </div>

      {adding && (
        <div className="ob-inset">
          <h3>Your product</h3>
          <div className="ob-grid2">
            <label className="ob-field"><span>Product name</span>
              <input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="Acme CRM" autoFocus /></label>
            <label className="ob-field"><span>Website or app link</span>
              <input value={form.url} onChange={(e) => setForm({ ...form, url: e.target.value })} placeholder="app.acme.com" inputMode="url" /></label>
          </div>
          <label className="ob-field"><span>What it does <i>(optional)</i></span>
            <input value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })}
                   placeholder="A CRM for small sales teams" /></label>
          {error && <p className="ob-error" role="alert"><Icon name="error" size={18} />{error}</p>}
          <div className="ob-row-end">
            <button className="ob-btn ob-text" onClick={() => { setAdding(false); setError(""); }}>Cancel</button>
            <button className="ob-btn ob-primary" onClick={addProduct} disabled={busy || form.name.trim().length < 2}>Add product</button>
          </div>
        </div>
      )}

      <label className="ob-field ob-narrow"><span>Your name <i>(the AI greets you by it)</i></span>
        <input value={name} onChange={(e) => setName(e.target.value)} onBlur={() => name.trim() && name.trim() !== st.name && save({ name: name.trim() }).catch(() => {})}
               placeholder="Priya" autoComplete="given-name" /></label>
    </StepCard>
  );
}

// ------------------------------------------------------------------ 2. Docs

function StepDocs({ st, setSt, product, back, next }: { st: State; setSt: (s: State) => void; product: Product; back: () => void; next: () => void }) {
  const [uploads, setUploads] = useState<{ name: string; error?: string }[]>([]);
  const [drag, setDrag] = useState(false);
  const [paste, setPaste] = useState(false);
  const [pasted, setPasted] = useState({ title: "", text: "" });
  const [busy, setBusy] = useState(false);
  const [showAll, setShowAll] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const mine = new Set(st.docs.map((d) => d.id));
  const docs = [...product.docs].sort((a, b) => Number(mine.has(b.id)) - Number(mine.has(a.id)));

  async function upload(files: FileList | File[]) {
    for (const f of Array.from(files)) {
      setUploads((u) => [...u.filter((x) => x.name !== f.name), { name: f.name }]);
      const fd = new FormData();
      fd.append("file", f);
      try {
        setSt(await api<State>("/api/onboarding/docs", { method: "POST", body: fd }));
        setUploads((u) => u.filter((x) => x.name !== f.name));
      } catch (e: any) {
        setUploads((u) => u.map((x) => (x.name === f.name ? { ...x, error: e.message } : x)));
      }
    }
  }
  function onDrop(e: DragEvent) { e.preventDefault(); setDrag(false); if (e.dataTransfer.files.length) upload(e.dataTransfer.files); }
  async function addPasted() {
    setBusy(true);
    const fd = new FormData();
    fd.append("title", pasted.title);
    fd.append("text", pasted.text);
    try { setSt(await api<State>("/api/onboarding/docs/text", { method: "POST", body: fd })); setPasted({ title: "", text: "" }); setPaste(false); }
    catch (e: any) { setUploads((u) => [...u, { name: pasted.title || "Pasted text", error: e.message }]); }
    finally { setBusy(false); }
  }
  async function remove(id: string) {
    try { setSt(await api<State>(`/api/onboarding/docs/${id}`, { method: "DELETE" })); } catch {}
  }

  return (
    <StepCard n={1} title="Add your docs"
              sub={<>Help pages, setup guides, FAQs. During the call the AI searches them to answer your questions about {product.name}.</>}
              footer={<Foot back={back} next={next} skip={st.docs.length === 0} />}>
      <div className={`ob-drop ${drag ? "is-drag" : ""}`} onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
           onDragLeave={() => setDrag(false)} onDrop={onDrop}>
        <span className="ob-drop-icon" aria-hidden="true"><Icon name="up" size={28} /></span>
        <b>Drop files here</b>
        <span>PDF, Markdown or text · up to 10 MB each</span>
        <div className="ob-row">
          <button className="ob-btn ob-tonal" onClick={() => input.current?.click()}>Choose files</button>
          <button className="ob-btn ob-text" onClick={() => setPaste(!paste)}>{paste ? "Close" : "Paste text instead"}</button>
        </div>
        <input ref={input} type="file" multiple hidden accept=".pdf,.txt,.md,.markdown,.csv,.json,.html,.htm"
               onChange={(e) => { if (e.target.files) upload(e.target.files); e.target.value = ""; }} />
      </div>

      {paste && (
        <div className="ob-inset">
          <label className="ob-field"><span>Title</span>
            <input value={pasted.title} onChange={(e) => setPasted({ ...pasted, title: e.target.value })} placeholder="Refund policy" /></label>
          <label className="ob-field"><span>Text</span>
            <textarea rows={6} value={pasted.text} onChange={(e) => setPasted({ ...pasted, text: e.target.value })}
                      placeholder="Paste a help article, a runbook, release notes…" /></label>
          <div className="ob-row-end"><button className="ob-btn ob-primary" onClick={addPasted} disabled={busy || !pasted.text.trim()}>Add to docs</button></div>
        </div>
      )}

      {uploads.length > 0 && (
        <ul className="ob-list">
          {uploads.map((u) => (
            <li key={u.name} className={u.error ? "is-error" : ""}>
              {u.error ? <Icon name="error" size={20} /> : <span className="ob-spinner" />}
              <span className="ob-list-main"><b>{u.name}</b><small>{u.error || "Reading and indexing…"}</small></span>
              {u.error && <button className="ob-icon-btn" aria-label={`Dismiss ${u.name}`} onClick={() => setUploads((x) => x.filter((y) => y.name !== u.name))}><Icon name="close" size={18} /></button>}
            </li>
          ))}
        </ul>
      )}

      <div className="ob-section-head">
        <h3>{product.name} knowledge base</h3>
        <span>{docs.length} document{docs.length === 1 ? "" : "s"}</span>
      </div>
      {docs.length === 0 ? <p className="ob-empty">No documents yet. The AI can still guide from what it sees on your screen.</p> : (
        <ul className="ob-list">
          {(showAll ? docs : docs.slice(0, 5)).map((d) => (
            <li key={d.id}>
              <Icon name="report" size={20} />
              <span className="ob-list-main"><b>{d.title}</b><small>{mine.has(d.id) ? "Added by you" : "Built in"} · {d.chunks} section{d.chunks === 1 ? "" : "s"}</small></span>
              {mine.has(d.id) && <button className="ob-btn ob-text ob-danger" onClick={() => remove(d.id)}>Remove</button>}
            </li>
          ))}
          {docs.length > 5 && <li className="ob-list-more"><button className="ob-btn ob-text" onClick={() => setShowAll(!showAll)}>
            {showAll ? "Show fewer" : `Show all ${docs.length}`}</button></li>}
        </ul>
      )}
    </StepCard>
  );
}

// ------------------------------------------------------------------ 3. Connect

const TOOLS: { key: string; name: string; what: string; icon: IconName }[] = [
  { key: "voice", name: "Voice", what: "Agora + Murf: the AI talks and listens in the meeting", icon: "mic" },
  { key: "ai", name: "AI reasoning", what: "Claude: reads your screen and works out the fix", icon: "sparkle" },
  { key: "slack", name: "Slack", what: "Asks an expert when it's unsure", icon: "chat" },
  { key: "email", name: "Email", what: "Sends you the call's report", icon: "send" },
];

/** The workspace's own tools. Connect checks the values against the tool's real API first (a wrong token or project
 *  comes back with the tool's own answer) and shows what it answered; the token is encrypted on the server and never
 *  comes back here. A call uses them; without them it goes on as before (backend: integrations/connections.py). */
type Field = { key: string; label: string; placeholder: string; secret?: boolean; optional?: boolean };
const MY_TOOLS: { key: string; name: string; what: string; color: string; mark: string; help: string; helpUrl: string;
                  fields: Field[] }[] = [
  { key: "jira", name: "Jira", what: "Finds past tickets about the problem; opens one when it can't fix it",
    color: "#0C66E4", mark: "J", help: "Create an API token", helpUrl: "https://id.atlassian.com/manage-profile/security/api-tokens",
    fields: [
      { key: "base_url", label: "Jira site", placeholder: "your-team.atlassian.net" },
      { key: "email", label: "Your Atlassian email", placeholder: "you@company.com" },
      { key: "api_token", label: "API token", placeholder: "ATATT…", secret: true },
      { key: "project_key", label: "Project key", placeholder: "KAN" },
    ] },
  { key: "sentry", name: "Sentry", what: "Reads this customer's recent errors before asking a person",
    color: "#362D59", mark: "S", help: "Create an auth token (project:read, event:read)",
    helpUrl: "https://sentry.io/settings/account/api/auth-tokens/",
    fields: [
      { key: "org", label: "Organization slug", placeholder: "acme" },
      { key: "project", label: "Project slug", placeholder: "web" },
      { key: "auth_token", label: "Auth token", placeholder: "sntryu_…", secret: true },
      { key: "api_url", label: "Region", placeholder: "https://sentry.io (or de.sentry.io)", optional: true },
    ] },
  { key: "grafana", name: "Grafana", what: "Searches this customer's recent log lines (Loki)",
    color: "#F46800", mark: "G", help: "Create a service account token (Viewer role)",
    helpUrl: "https://grafana.com/docs/grafana/latest/administration/service-accounts/",
    fields: [
      { key: "url", label: "Grafana Cloud address", placeholder: "your-stack.grafana.net" },
      { key: "token", label: "Service account token", placeholder: "glsa_…", secret: true },
      { key: "loki_uid", label: "Loki data source UID", placeholder: "grafanacloud-logs" },
      { key: "selector", label: "Log stream", placeholder: '{app="my-app"}', optional: true },
    ] },
  { key: "teams", name: "Microsoft Teams", what: "Posts questions and hand-offs to your channel",
    color: "#5059C9", mark: "T", help: "In Teams: Workflows, “When a Teams webhook request is received”",
    helpUrl: "https://learn.microsoft.com/en-us/microsoftteams/platform/webhooks-and-connectors/how-to/add-incoming-webhook",
    fields: [{ key: "webhook_url", label: "Workflow URL", placeholder: "https://….logic.azure.com/workflows/…", secret: true }] },
];

function MyTools({ st, setSt }: { st: State; setSt: (s: State) => void }) {
  const [open, setOpen] = useState("");
  const [values, setValues] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  function start(key: string) { setOpen(key); setValues({}); setError(""); }
  async function connect(key: string) {
    setBusy(key); setError("");
    try { setSt(await api<State>(`/api/onboarding/tools/${key}`, { method: "POST", json: { values } })); setOpen(""); setValues({}); }
    catch (e: any) { setError(e.message); } finally { setBusy(""); }
  }
  async function disconnect(key: string) {
    try { setSt(await api<State>(`/api/onboarding/tools/${key}`, { method: "DELETE" })); } catch {}
  }

  return (
    <>
      <div className="ob-section-head"><h3>Connect your tools</h3></div>
      <p className="ob-meta ob-tools-note">Optional. Before asking a person, the AI checks these for this customer. Each one is
        checked live when you connect it; tokens are encrypted and never shown again. Without them the AI works as usual.</p>
      <ul className="ob-tools">
        {MY_TOOLS.map((t) => {
          const s = st.tools?.[t.key] || { connected: false };
          const isOpen = open === t.key;
          return (
            <li key={t.key} className={isOpen ? "is-open" : ""}>
              <span className="ob-tool-icon" style={{ background: t.color, color: "#fff", fontWeight: 700 }}>{t.mark}</span>
              <span className="ob-list-main">
                <b>{t.name}</b>
                <small>{s.connected
                  ? (s.source === "server" ? "Set up by your team" : <>{s.label}{s.last_used ? ` · used in a call ${ago(s.last_used)}` : s.checked_at ? ` · checked ${ago(s.checked_at)}` : ""}</>)
                  : t.what}</small>
              </span>
              {s.connected ? (
                <>
                  <span className="ob-status is-on"><Icon name="check" size={14} />Connected</span>
                  {s.source === "workspace" && <button className="ob-btn ob-text ob-danger" onClick={() => disconnect(t.key)}>Disconnect</button>}
                </>
              ) : !isOpen && <button className="ob-btn ob-dark" onClick={() => start(t.key)}>Connect</button>}
              {isOpen && (
                <form className="ob-tool-form" autoComplete="off" onSubmit={(e) => { e.preventDefault(); connect(t.key); }}>
                  {t.fields.map((f) => (
                    <label key={f.key} className="ob-field">
                      <span>{f.label}{f.optional && <i> (optional)</i>}</span>
                      {/* new-password + the managers' ignore flags: Chrome otherwise fills a saved login into these
                          (seen: the email and API token boxes got someone's saved site password) */}
                      <input type={f.secret ? "password" : "text"} value={values[f.key] || ""} placeholder={f.placeholder}
                             name={`${t.key}-${f.key}`} required={!f.optional} spellCheck={false} autoCapitalize="none"
                             autoComplete={f.secret ? "new-password" : "off"} data-1p-ignore="" data-lpignore="true"
                             data-form-type="other"
                             onChange={(e) => setValues({ ...values, [f.key]: e.target.value })} />
                    </label>
                  ))}
                  <p className="ob-meta ob-tool-help"><a href={t.helpUrl} target="_blank" rel="noreferrer">{t.help}</a></p>
                  {error && <p className="ob-error ob-tool-help" role="alert"><Icon name="error" size={18} />{error}</p>}
                  <div className="ob-tool-actions">
                    <button type="button" className="ob-btn ob-text" onClick={() => setOpen("")}>Cancel</button>
                    <button className="ob-btn ob-dark" disabled={busy === t.key}>
                      {busy === t.key ? <span className="ob-spinner" /> : null}{busy === t.key ? `Checking with ${t.name}…` : "Check and connect"}
                    </button>
                  </div>
                </form>
              )}
            </li>
          );
        })}
      </ul>
    </>
  );
}

function StepConnect({ st, setSt, product, back, next }: { st: State; setSt: (s: State) => void; product: Product; back: () => void; next: () => void }) {
  const [repo, setRepo] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const g = st.github;

  async function connect() {
    setError("");
    setBusy(true);
    try { setSt(await api<State>("/api/onboarding/github", { method: "POST", json: { repo } })); setRepo(""); }
    catch (e: any) { setError(e.message); } finally { setBusy(false); }
  }
  async function disconnect() {
    try { setSt(await api<State>("/api/onboarding/github", { method: "DELETE" })); } catch {}
  }

  return (
    <StepCard n={2} title="Connect GitHub"
              sub={<>So the AI can look up where things live in {product.mine ? "your" : `${product.name}'s`} code and check known issues while it helps you.</>}
              footer={<Foot back={back} next={next} skip={!g} />}>
      <div className={`ob-connect ${g ? "is-on" : ""}`}>
        <span className="ob-connect-logo"><GitHubMark size={28} /></span>
        {g ? (
          <div className="ob-connect-main">
            <div className="ob-connect-title">
              <a href={g.url} target="_blank" rel="noreferrer"><b>{g.repo}</b></a>
              <span className="ob-status is-on"><Icon name="check" size={14} />Connected</span>
            </div>
            {g.description && <p>{g.description}</p>}
            <p className="ob-meta">{[g.language, `★ ${g.stars.toLocaleString()}`, `${g.open_issues} open issue${g.open_issues === 1 ? "" : "s"}`,
                                     `branch ${g.default_branch}`, g.private ? "private" : "public"].filter(Boolean).join(" · ")}</p>
            <button className="ob-btn ob-text ob-danger" onClick={disconnect}>Disconnect</button>
          </div>
        ) : (
          <div className="ob-connect-main">
            <b>GitHub repository</b>
            <form className="ob-inline" onSubmit={(e) => { e.preventDefault(); connect(); }}>
              <input value={repo} onChange={(e) => setRepo(e.target.value)} placeholder="owner/repo or https://github.com/owner/repo"
                     aria-label="GitHub repository" spellCheck={false} autoCapitalize="none" />
              <button className="ob-btn ob-dark" disabled={busy || !repo.trim()}>{busy ? <span className="ob-spinner" /> : <GitHubMark size={16} />}Connect</button>
            </form>
            <p className="ob-meta">Read-only. Public repos connect right away.</p>
            {error && <p className="ob-error" role="alert"><Icon name="error" size={18} />{error}</p>}
          </div>
        )}
      </div>

      <MyTools st={st} setSt={setSt} />

      <div className="ob-section-head"><h3>Already set up in your workspace</h3></div>
      <ul className="ob-tools">
        {TOOLS.map((t) => {
          const on = !!st.connections[t.key];
          return (
            <li key={t.key}>
              <span className="ob-tool-icon"><Icon name={t.icon} size={20} /></span>
              <span className="ob-list-main"><b>{t.name}</b><small>{t.what}</small></span>
              <span className={`ob-status ${on ? "is-on" : ""}`}>{on ? <><Icon name="check" size={14} />Ready</> : "Not set up"}</span>
            </li>
          );
        })}
      </ul>
    </StepCard>
  );
}

// ------------------------------------------------------------------ 4. Ticket

function StepTicket({ st, save, product, back, next }: { st: State; save: (f: any) => Promise<void>; product: Product; back: () => void; next: () => void }) {
  const [ticket, setTicket] = useState(st.ticket);
  const [language, setLanguage] = useState(st.language);
  const [busy, setBusy] = useState(false);
  const langs = useLanguages();
  const sample = SAMPLE_TICKETS[product._id];

  async function cont() {
    setBusy(true);
    try { await save({ ticket, language }); next(); } catch {} finally { setBusy(false); }
  }

  return (
    <StepCard n={3} title="What do you need help with?"
              sub="Paste the ticket or email you'd send to support. The AI reads it before the call, says it back to you, and starts on the fix."
              footer={<Foot back={back} next={cont} busy={busy} skip={!ticket.trim()} />}>
      <label className="ob-field"><span>Your ticket</span>
        <textarea rows={8} value={ticket} onChange={(e) => setTicket(e.target.value)} maxLength={4000}
                  placeholder={`Subject: …\n\nWhat's happening in ${product.name}, what you expected, and anything you've tried.`} /></label>
      <div className="ob-row between">
        {sample && ticket.trim() !== sample
          ? <button className="ob-btn ob-text" onClick={() => setTicket(sample)}>Use a sample ticket</button> : <span />}
        <span className="ob-count">{ticket.length} / 4000</span>
      </div>
      <label className="ob-field ob-narrow"><span>Language for the call <i>(you can switch any time)</i></span>
        <select value={language} onChange={(e) => setLanguage(e.target.value)}>
          <option value="">English</option>
          {langs.filter((l) => l.code !== "en").map((l) => <option key={l.code} value={l.code}>{l.native}{l.native !== l.name ? ` · ${l.name}` : ""}</option>)}
        </select>
      </label>
    </StepCard>
  );
}

// ------------------------------------------------------------------ 5. Sessions

const STATUS: Record<Sess["status"], { label: string; action: string }> = {
  ready: { label: "Ready to join", action: "Join" },
  live: { label: "In progress", action: "Rejoin" },
  ended: { label: "Ended", action: "Rejoin" },
  done: { label: "Completed", action: "View report" },
};

function ago(ts: number) {
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return new Date(ts * 1000).toLocaleDateString();
}

function StepSessions({ st, setSt, product, back, toTicket, onReady, onJoin }:
                      { st: State; setSt: (s: State) => void; product: Product; back: () => void; toTicket: () => void;
                        onReady: (s: Sess) => void; onJoin: (sid: string) => void }) {
  const demos = st.products.flatMap((p) => p.guides.filter((g) => g.type === "demo" || g.type === "tour").map((g) => ({ p, g })))
    .sort((a, b) => Number(b.g.type === "demo") - Number(a.g.type === "demo") || Number(b.p._id === st.pack_id) - Number(a.p._id === st.pack_id));
  const topics = product.guides.filter((g) => g.type !== "demo" && g.type !== "tour");
  const [demoId, setDemoId] = useState(demos[0]?.g._id || "");
  const [topic, setTopic] = useState("");
  const [busy, setBusy] = useState<"" | "demo" | "ticket">("");
  const [error, setError] = useState("");
  const demo = demos.find((d) => d.g._id === demoId) || demos[0];

  async function start(kind: "demo" | "ticket") {
    setError("");
    setBusy(kind);
    try {
      const r = await api<{ session: Sess; onboarding: State }>("/api/onboarding/sessions", {
        method: "POST", json: { kind, guide_id: kind === "demo" ? demo?.g._id : topic || null } });
      setSt(r.onboarding);
      onReady(r.session);
    } catch (e: any) { setError(e.message); } finally { setBusy(""); }
  }

  return (
    <StepCard n={4} title="Pick a session"
              sub="Each one is a meeting with the AI. It sees the tab you share and tells you exactly where to click. Do the demo first, then fix your ticket, or go straight to the fix."
              footer={<><button className="ob-btn ob-text" onClick={back}>Back</button><span /></>}>
      <div className="ob-sections">
        <article className="ob-section">
          <div className="ob-section-top">
            <span className="ob-badge is-demo"><Icon name="school" size={16} />Product demo</span>
            {demo?.g.minutes ? <span className="ob-meta">about {demo.g.minutes} min</span> : null}
          </div>
          {demo ? (
            <>
              <h2>{demo.p.name}: {demo.g.title.replace(/^Demo: /, "").replace(new RegExp(`^${demo.p.name.split(" ")[0]}\\s+`), "")}</h2>
              <p>The AI shows you how it works on the real product: what each part is, a real example, one click at a time. Ask anything in between.</p>
              {demos.length > 1 && (
                <label className="ob-field"><span>Demo</span>
                  <select value={demo.g._id} onChange={(e) => setDemoId(e.target.value)}>
                    {demos.map((d) => <option key={d.g._id} value={d.g._id}>{d.p.name}: {d.g.title.replace(/^Demo: /, "")}</option>)}
                  </select>
                </label>
              )}
              {demo.g.steps.length > 0 && (
                <ol className="ob-demo-steps">
                  {demo.g.steps.slice(0, 5).map((s, i) => <li key={i}>{s}</li>)}
                  {demo.g.steps.length > 5 && <li className="ob-more">and {demo.g.steps.length - 5} more</li>}
                </ol>
              )}
              <button className="ob-btn ob-primary" onClick={() => start("demo")} disabled={!!busy}>
                {busy === "demo" ? <><span className="ob-spinner" />Setting up…</> : <>Start demo<span className="ob-arrow" aria-hidden="true">→</span></>}
              </button>
            </>
          ) : <p className="ob-empty">No demos yet.</p>}
        </article>

        <article className="ob-section">
          <div className="ob-section-top">
            <span className="ob-badge is-fix"><Icon name="target" size={16} />Solve my ticket</span>
            <span className="ob-meta">{product.name}</span>
          </div>
          <h2>Fix it together, live</h2>
          {st.ticket.trim() ? (
            <blockquote className="ob-quote">{st.ticket.trim().slice(0, 220)}{st.ticket.trim().length > 220 ? "…" : ""}
              <button className="ob-btn ob-text" onClick={toTicket}>Edit</button></blockquote>
          ) : (
            <p>No ticket yet. <button className="ob-link" onClick={toTicket}>Add one</button>, or just start and tell the AI what's wrong.</p>
          )}
          {topics.length > 0 && (
            <label className="ob-field"><span>Topic</span>
              <select value={topic} onChange={(e) => setTopic(e.target.value)}>
                <option value="">Let the AI work it out from my ticket</option>
                {topics.map((g) => <option key={g._id} value={g._id}>{g.title}</option>)}
              </select>
            </label>
          )}
          <button className="ob-btn ob-primary" onClick={() => start("ticket")} disabled={!!busy}>
            {busy === "ticket" ? <><span className="ob-spinner" />{st.ticket.trim() ? "Reading your ticket…" : "Setting up…"}</>
              : <>Start fix session<span className="ob-arrow" aria-hidden="true">→</span></>}
          </button>
        </article>
      </div>
      {error && <p className="ob-error" role="alert"><Icon name="error" size={18} />{error}</p>}

      {st.sessions.length > 0 && (
        <>
          <div className="ob-section-head"><h3>Your sessions</h3><span>{st.sessions.length}</span></div>
          <ul className="ob-list ob-sessions">
            {st.sessions.map((s) => (
              <li key={s.sid}>
                <span className={`ob-tool-icon ${s.kind === "demo" ? "is-demo" : "is-fix"}`}><Icon name={s.kind === "demo" ? "school" : "target"} size={20} /></span>
                <span className="ob-list-main"><b>{s.title || (s.kind === "demo" ? "Product demo" : "Fix session")}</b>
                  <small>{s.product} · {ago(s.created_at)}</small></span>
                <span className={`ob-status is-${s.status}`}>{s.status === "live" && <i className="ob-live" />}{STATUS[s.status].label}</span>
                <button className={`ob-btn ${s.status === "ready" ? "ob-primary" : "ob-tonal"}`} onClick={() => onJoin(s.sid)}>{STATUS[s.status].action}</button>
              </li>
            ))}
          </ul>
        </>
      )}
    </StepCard>
  );
}

// ------------------------------------------------------------------ meeting ready

function ReadyPanel({ s, onBack, onJoin }: { s: Sess; onBack: () => void; onJoin: () => void }) {
  const [copied, setCopied] = useState(false);
  const link = `${location.origin}/meet/${s.sid}`;
  const productHref = s.product_url;
  const host = productHref ? (productHref.startsWith("/") ? s.product : new URL(productHref).host) : "";

  async function copy() {
    try { await navigator.clipboard.writeText(link); setCopied(true); setTimeout(() => setCopied(false), 1800); } catch {}
  }

  return (
    <section className="ob-card ob-ready" aria-labelledby="ob-ready-h">
      <span className="ob-ready-icon" aria-hidden="true"><Icon name="check" size={32} /></span>
      <h1 id="ob-ready-h">Your meeting is ready</h1>
      <p className="ob-sub">{s.kind === "demo" ? "Product demo" : "Fix session"} · {s.title}</p>

      <ol className="ob-checklist">
        {productHref && (
          <li>
            <span>1</span>
            <div><b>Open {s.product} in a new tab</b><small>Sign in there if it asks. This is the tab you'll share.</small></div>
            <a className="ob-btn ob-tonal" href={productHref} target="_blank" rel="noreferrer">Open {host}<Icon name="popout" size={16} /></a>
          </li>
        )}
        <li>
          <span>{productHref ? 2 : 1}</span>
          <div><b>Join the meeting</b><small>Allow your microphone. The AI says hello, then asks you to share your screen: pick the {s.product} tab.</small></div>
        </li>
        <li>
          <span>{productHref ? 3 : 2}</span>
          <div><b>Follow the voice</b><small>It tells you where to click and moves on the moment you do it. Interrupt any time with a question.</small></div>
        </li>
      </ol>

      <div className="ob-link-box">
        <span className="ob-link-label">Meeting link</span>
        <code>{link}</code>
        <button className="ob-btn ob-text" onClick={copy}><Icon name={copied ? "check" : "copy"} size={16} />{copied ? "Copied" : "Copy"}</button>
      </div>

      <div className="ob-ready-actions">
        <button className="ob-btn ob-text" onClick={onBack}>Back to sessions</button>
        <button className="ob-btn ob-primary ob-big" onClick={onJoin}><Icon name="cam" size={20} />Join meeting</button>
      </div>
    </section>
  );
}
