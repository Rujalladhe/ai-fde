import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, Expert, Pack, Step, withKey } from "../lib/api";

const emptyStep = (): Step => ({ title: "", instruction: "", simpler_hint: "", where: "", target_text: "", success_text: "", test_id: "", why: "" });

/** 4-step onboarding: basics → knowledge → guides → people & tools. */
export default function Admin() {
  const [packs, setPacks] = useState<Pack[]>([]);
  const [step, setStep] = useState(1);
  const [packId, setPackId] = useState<string | null>(null);
  const [msg, setMsg] = useState("");
  const [basics, setBasics] = useState({ name: "", description: "", logo_url: "", product_url: "", screen_only: true });
  const [files, setFiles] = useState<FileList | null>(null);
  const [guide, setGuide] = useState({ type: "fix", title: "", keywords: "", done_message: "", steps: [emptyStep()] });
  const [experts, setExperts] = useState<Expert[]>([{ topic: "", name: "", channel: "slack", handle: "" }]);
  const [human, setHuman] = useState({ name: "", email: "", slack_id: "", phone: "" });
  const [jiraEmail, setJiraEmail] = useState("");
  const [repo, setRepo] = useState("");

  const load = () => api<Pack[]>("/api/packs").then(setPacks);
  useEffect(() => { load(); }, []);

  const packBody = () => ({ ...basics, experts: experts.filter((e) => e.topic && e.name), human, jira_assignee_email: jiraEmail, github_repo: repo });

  async function saveBasics() {
    const p = packId ? await api(`/api/packs/${packId}`, { method: "PUT", json: packBody() }) : await api("/api/packs", { method: "POST", json: packBody() });
    setPackId(p._id); setStep(2); load();
  }
  async function uploadDocs() {
    if (files) for (const f of Array.from(files)) {
      const fd = new FormData(); fd.append("file", f); fd.append("title", f.name);
      const r = await api(`/api/packs/${packId}/docs`, { method: "POST", body: fd });
      setMsg(`${f.name}: ${r.chunks} sections indexed`);
    }
    setStep(3);
  }
  async function uploadShot(i: number, f: File) {
    const fd = new FormData(); fd.append("file", f);
    const r = await api(`/api/packs/${packId}/screenshots`, { method: "POST", body: fd });
    setStepField(i, "screenshot_id", r.id);
  }
  async function saveGuide(addAnother: boolean) {
    await api(`/api/packs/${packId}/guides`, { method: "POST", json: { ...guide, steps: guide.steps.filter((s) => s.title && s.instruction) } });
    setMsg(`Guide "${guide.title}" saved`);
    setGuide({ type: "fix", title: "", keywords: "", done_message: "", steps: [emptyStep()] });
    if (!addAnother) setStep(4);
    load();
  }
  async function savePeople() {
    await api(`/api/packs/${packId}`, { method: "PUT", json: packBody() });
    setMsg("Pack ready! Start a session from the home page.");
    load();
  }
  const setStepField = (i: number, k: keyof Step, v: string) =>
    setGuide((g) => ({ ...g, steps: g.steps.map((s, j) => (j === i ? { ...s, [k]: v } : s)) }));

  function edit(p: Pack) {
    setPackId(p._id);
    setBasics({ name: p.name, description: p.description, logo_url: p.logo_url || "", product_url: p.product_url, screen_only: p.screen_only });
    setExperts(p.experts.length ? p.experts : [{ topic: "", name: "", channel: "slack", handle: "" }]);
    setHuman({ phone: "", ...(p.human || { name: "", email: "", slack_id: "" }) });
    setJiraEmail(p.jira_assignee_email || ""); setRepo(p.github_repo || "");
    setStep(1); setMsg(`Editing ${p.name}`);
  }

  return (
    <div className="page">
      <header className="row between"><h1>Product packs</h1><Link to="/">← Home</Link></header>
      <div className="grid2">
        <section className="card">
          <ol className="wizard">
            {["Product basics", "Knowledge", "Guides", "People & tools"].map((t, i) => (
              <li key={t} className={step === i + 1 ? "current" : step > i + 1 ? "done" : ""}
                  onClick={() => packId && setStep(i + 1)}>{i + 1}. {t}</li>
            ))}
          </ol>

          {step === 1 && (
            <div className="stack">
              <label>Product name<input value={basics.name} onChange={(e) => setBasics({ ...basics, name: e.target.value })} required /></label>
              <label>One-line description<input value={basics.description} onChange={(e) => setBasics({ ...basics, description: e.target.value })} /></label>
              <label>Logo URL<input value={basics.logo_url} onChange={(e) => setBasics({ ...basics, logo_url: e.target.value })} /></label>
              <label>Product URL<input value={basics.product_url} onChange={(e) => setBasics({ ...basics, product_url: e.target.value })} /></label>
              <label className="check"><input type="checkbox" checked={basics.screen_only} onChange={(e) => setBasics({ ...basics, screen_only: e.target.checked })} />
                Screen-only (no API or database access, so no tests)</label>
              <button className="primary" disabled={!basics.name} onClick={saveBasics}>Save and continue</button>
            </div>
          )}

          {step === 2 && (
            <div className="stack">
              <p>Upload help documents (PDF or text). The AI searches them during calls.</p>
              <input type="file" multiple accept=".pdf,.txt,.md" onChange={(e) => setFiles(e.target.files)} />
              <button className="primary" onClick={uploadDocs}>{files?.length ? "Upload and continue" : "Skip"}</button>
            </div>
          )}

          {step === 3 && (
            <div className="stack">
              <p>A guide is one task or problem, with steps in order. Type them by hand.</p>
              <div className="row">
                <label>Type<select value={guide.type} onChange={(e) => setGuide({ ...guide, type: e.target.value })}>
                  <option value="fix">Fix a problem</option><option value="setup">First-time setup</option><option value="tour">New feature tour</option><option value="demo">Product demo</option>
                </select></label>
                <label className="grow">Title<input value={guide.title} onChange={(e) => setGuide({ ...guide, title: e.target.value })} /></label>
              </div>
              <label>Keywords the customer might say<input value={guide.keywords} onChange={(e) => setGuide({ ...guide, keywords: e.target.value })} /></label>
              {guide.steps.map((s, i) => (
                <fieldset key={i} className="stepbox">
                  <legend>Step {i + 1}</legend>
                  <input placeholder="Title" value={s.title} onChange={(e) => setStepField(i, "title", e.target.value)} />
                  <textarea placeholder="Instruction (what the AI says)" value={s.instruction} onChange={(e) => setStepField(i, "instruction", e.target.value)} />
                  <input placeholder="Why it matters (the AI explains it to the customer)" value={s.why || ""} onChange={(e) => setStepField(i, "why", e.target.value)} />
                  <input placeholder="Simpler version (for the 2nd try)" value={s.simpler_hint} onChange={(e) => setStepField(i, "simpler_hint", e.target.value)} />
                  <div className="row">
                    <input placeholder="Where on screen" value={s.where} onChange={(e) => setStepField(i, "where", e.target.value)} />
                    <input placeholder="Button text to circle" value={s.target_text} onChange={(e) => setStepField(i, "target_text", e.target.value)} />
                  </div>
                  <div className="row">
                    <input placeholder="Text on screen when done" value={s.success_text} onChange={(e) => setStepField(i, "success_text", e.target.value)} />
                    <input placeholder="Test id (optional)" value={s.test_id} onChange={(e) => setStepField(i, "test_id", e.target.value)} />
                  </div>
                  <label className="small">Screenshot (optional) <input type="file" accept="image/*" onChange={(e) => e.target.files?.[0] && uploadShot(i, e.target.files[0])} />
                    {s.screenshot_id && " ✓ uploaded"}</label>
                </fieldset>
              ))}
              <button onClick={() => setGuide({ ...guide, steps: [...guide.steps, emptyStep()] })}>+ Add step</button>
              <label>Closing message<input value={guide.done_message} onChange={(e) => setGuide({ ...guide, done_message: e.target.value })} /></label>
              <div className="row">
                <button className="primary" disabled={!guide.title} onClick={() => saveGuide(false)}>Save guide and continue</button>
                <button disabled={!guide.title} onClick={() => saveGuide(true)}>Save and add another</button>
                <button onClick={() => setStep(4)}>Skip</button>
              </div>
            </div>
          )}

          {step === 4 && (
            <div className="stack">
              <h3>Experts the AI can ask</h3>
              {experts.map((ex, i) => (
                <div className="row" key={i}>
                  <input placeholder="Topic (e.g. billing)" value={ex.topic} onChange={(e) => setExperts(experts.map((x, j) => j === i ? { ...x, topic: e.target.value } : x))} />
                  <input placeholder="Name" value={ex.name} onChange={(e) => setExperts(experts.map((x, j) => j === i ? { ...x, name: e.target.value } : x))} />
                  <select value={ex.channel} onChange={(e) => setExperts(experts.map((x, j) => j === i ? { ...x, channel: e.target.value } : x))}>
                    <option value="slack">Slack</option><option value="teams">Teams</option><option value="gmail">Email</option>
                  </select>
                  <input placeholder="Slack user id / email" value={ex.handle} onChange={(e) => setExperts(experts.map((x, j) => j === i ? { ...x, handle: e.target.value } : x))} />
                </div>
              ))}
              <button onClick={() => setExperts([...experts, { topic: "", name: "", channel: "slack", handle: "" }])}>+ Add expert</button>
              <h3>Who joins the meeting when needed</h3>
              <div className="row">
                <input placeholder="Name" value={human.name} onChange={(e) => setHuman({ ...human, name: e.target.value })} />
                <input placeholder="Email" value={human.email} onChange={(e) => setHuman({ ...human, email: e.target.value })} />
                <input placeholder="Slack user id" value={human.slack_id} onChange={(e) => setHuman({ ...human, slack_id: e.target.value })} />
                <input placeholder="Phone, e.g. +919812345678" value={human.phone} onChange={(e) => setHuman({ ...human, phone: e.target.value })} />
              </div>
              <p className="small muted">If the AI can't solve an issue, Agora's agent phones this number in the Murf voice ("please join within 5 minutes"). The person can simply answer by voice.</p>
              <label>Jira tickets go to (email)<input value={jiraEmail} onChange={(e) => setJiraEmail(e.target.value)} /></label>
              <label>GitHub repo (read-only, optional)<input placeholder="owner/repo" value={repo} onChange={(e) => setRepo(e.target.value)} /></label>
              <button className="primary" onClick={savePeople}>Finish</button>
            </div>
          )}
          {msg && <p className="ok">{msg}</p>}
        </section>

        <PhoneQr packId={packId || packs[0]?._id || "invoiceflow"} />

        <section className="card">
          <div className="row between"><h2>Packs</h2><button onClick={() => { setPackId(null); setStep(1); setBasics({ name: "", description: "", logo_url: "", product_url: "", screen_only: true }); setMsg(""); }}>+ New pack</button></div>
          {packs.map((p) => (
            <div key={p._id} className="packrow">
              <div><b>{p.name}</b> {p.screen_only && <span className="badge">screen-only</span>}<div className="muted small">{p.description}</div></div>
              <div className="small">{p.guides.length} guides · {p.docs.length} docs · {p.experts.length} experts</div>
              <button onClick={() => edit(p)}>Edit</button>
            </div>
          ))}
        </section>
      </div>
    </div>
  );
}

/** The specialist's phone: scan this to open the On-call page, where calls ring and they can take over. */
function PhoneQr({ packId }: { packId: string }) {
  const [link, setLink] = useState<{ url: string; public: boolean; devices: number } | null>(null);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    const load = () => api(`/api/oncall/link?pack_id=${encodeURIComponent(packId)}`).then(setLink).catch(() => setLink(null));
    load();
    const id = window.setInterval(load, 5000);
    return () => window.clearInterval(id);
  }, [packId, tick]);
  return (
    <section className="card">
      <div className="row between"><h2>Take over on your phone</h2><button onClick={() => setTick((t) => t + 1)}>Refresh</button></div>
      <p className="small muted">Scan with your phone's camera. Calls ring there, and you can join and take over from the AI.</p>
      {link && (
        <div className="row" style={{ alignItems: "center", gap: 16, flexWrap: "wrap" }}>
          <img src={withKey(`/api/oncall/qr.png?pack_id=${encodeURIComponent(packId)}&t=${encodeURIComponent(link.url)}`)}
               alt="QR code for the On-call page" width={200} height={200} style={{ background: "#fff", borderRadius: 8 }} />
          <div className="small">
            <div><b>{link.devices > 0 ? `${link.devices} phone${link.devices > 1 ? "s" : ""} connected` : "No phone connected yet"}</b></div>
            {!link.public && <div className="muted">No public link: the phone must be on this Wi-Fi network (run scripts/tunnel_frontend.sh).</div>}
            <button onClick={() => navigator.clipboard?.writeText(link.url)}>Copy link</button>
          </div>
        </div>
      )}
    </section>
  );
}
