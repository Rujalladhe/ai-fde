import { useEffect, useState } from "react";
import { NavLink, Route, Routes, useSearchParams } from "react-router-dom";
import { api } from "../lib/api";

type Data = {
  account: { _id: string; company: string; email_sender: string; sender_name: string; currency: string; payment_terms_days: number };
  customers: { _id: string; name: string; email: string }[];
  invoices: { _id: string; customer_id: string; amount: number; status: string; error: string | null; test: boolean }[];
  recurring: { _id: string; customer_id: string; amount: number; every: string }[];
};

function useAccount() {
  const [params] = useSearchParams();
  let acct = params.get("acct");
  try {
    if (acct) localStorage.setItem("if_acct", acct);
    else acct = localStorage.getItem("if_acct");
  } catch {}
  return acct || "acme";
}

function useToast() {
  const [toast, setToast] = useState<{ text: string; bad?: boolean } | null>(null);
  const show = (text: string, bad = false) => { setToast({ text, bad }); window.setTimeout(() => setToast(null), 8000); };
  const el = toast ? <div className={`if-toast ${toast.bad ? "bad" : ""}`} role="status">{toast.text}</div> : null;
  return { show, el };
}

export default function InvoiceFlow() {
  const acct = useAccount();
  const [data, setData] = useState<Data | null>(null);
  const reload = () => api<Data>(`/invoiceflow/api/${acct}`).then(setData);
  useEffect(() => { reload(); }, [acct]);
  if (!data) return <div className="if-app">Loading…</div>;
  const q = `?acct=${acct}`;
  return (
    <div className="if-app">
      <nav className="if-nav" aria-label="InvoiceFlow">
        <div className="if-logo">InvoiceFlow</div>
        <div className="if-company">{data.account.company}</div>
        <NavLink end to={`/app${q}`}>Dashboard</NavLink>
        <NavLink to={`/app/customers${q}`}>Customers</NavLink>
        <NavLink to={`/app/invoices${q}`}>Invoices</NavLink>
        <NavLink to={`/app/recurring${q}`}>Recurring <span className="if-new">New</span></NavLink>
        <NavLink to={`/app/settings${q}`}>Settings</NavLink>
      </nav>
      <main className="if-main">
        <Routes>
          <Route index element={<Dashboard d={data} />} />
          <Route path="customers" element={<Customers d={data} acct={acct} reload={reload} />} />
          <Route path="invoices" element={<Invoices d={data} acct={acct} reload={reload} />} />
          <Route path="recurring" element={<Recurring d={data} acct={acct} reload={reload} />} />
          <Route path="settings" element={<Settings d={data} acct={acct} reload={reload} />} />
        </Routes>
      </main>
    </div>
  );
}

const name = (d: Data, id: string) => d.customers.find((c) => c._id === id)?.name || id;

function Dashboard({ d }: { d: Data }) {
  const real = d.invoices.filter((i) => !i.test);
  const failed = real.filter((i) => i.status === "failed").length;
  return (
    <>
      <h1>Dashboard</h1>
      <div className="if-cards">
        <div className="if-card"><div className="if-k">Customers</div><div className="if-v">{d.customers.length}</div></div>
        <div className="if-card"><div className="if-k">Invoices</div><div className="if-v">{real.length}</div></div>
        <div className="if-card"><div className="if-k">Failed</div><div className={`if-v ${failed ? "bad" : ""}`}>{failed}</div></div>
      </div>
      {failed > 0 && <div className="if-alert">{failed} invoice(s) could not be delivered. Check Invoices for details.</div>}
    </>
  );
}

function Customers({ d, acct, reload }: { d: Data; acct: string; reload: () => void }) {
  const [open, setOpen] = useState(false);
  const [f, setF] = useState({ name: "", email: "" });
  const t = useToast();
  return (
    <>
      <div className="if-head"><h1>Customers</h1><button className="if-btn" onClick={() => setOpen(true)}>Add customer</button></div>
      {open && (
        <form className="if-form" onSubmit={async (e) => { e.preventDefault(); await api(`/invoiceflow/api/${acct}/customers`, { method: "POST", json: f }); setOpen(false); setF({ name: "", email: "" }); t.show("Customer saved"); reload(); }}>
          <label>Name<input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} required /></label>
          <label>Email<input type="email" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} required /></label>
          <button className="if-btn">Save customer</button>
        </form>
      )}
      {t.el}
      <table className="if-table"><thead><tr><th>Name</th><th>Email</th></tr></thead>
        <tbody>{d.customers.map((c) => <tr key={c._id}><td>{c.name}</td><td>{c.email}</td></tr>)}</tbody></table>
      {!d.customers.length && <p className="if-empty">No customers yet.</p>}
    </>
  );
}

function Invoices({ d, acct, reload }: { d: Data; acct: string; reload: () => void }) {
  const [open, setOpen] = useState(false);
  const [f, setF] = useState({ customer_id: "", amount: "" });
  const t = useToast();
  return (
    <>
      <div className="if-head"><h1>Invoices</h1><button className="if-btn" onClick={() => setOpen(true)}>New invoice</button></div>
      {open && (
        <form className="if-form" onSubmit={async (e) => {
          e.preventDefault();
          const inv = await api(`/invoiceflow/api/${acct}/invoices`, { method: "POST", json: { customer_id: f.customer_id, amount: Number(f.amount), send: true } });
          setOpen(false); t.show(inv.status === "sent" ? "Invoice sent" : `Invoice failed: ${inv.error}`, inv.status !== "sent"); reload();
        }}>
          <label>Customer<select value={f.customer_id} onChange={(e) => setF({ ...f, customer_id: e.target.value })} required>
            <option value="">Choose…</option>{d.customers.map((c) => <option key={c._id} value={c._id}>{c.name}</option>)}</select></label>
          <label>Amount<input type="number" min="1" step="0.01" value={f.amount} onChange={(e) => setF({ ...f, amount: e.target.value })} required /></label>
          <button className="if-btn">Create and send</button>
        </form>
      )}
      {t.el}
      <table className="if-table"><thead><tr><th>Invoice</th><th>Customer</th><th>Amount</th><th>Status</th></tr></thead>
        <tbody>{d.invoices.filter((i) => !i.test).map((i) => (
          <tr key={i._id}><td>{i._id}</td><td>{name(d, i.customer_id)}</td><td>${i.amount.toFixed(2)}</td>
            <td><span className={`if-status ${i.status}`}>{i.status === "sent" ? "Sent" : i.status === "failed" ? "Failed" : "Draft"}</span>
              {i.error && <div className="if-err">{i.error}</div>}</td></tr>))}</tbody></table>
      {!d.invoices.length && <p className="if-empty">No invoices yet.</p>}
    </>
  );
}

function Recurring({ d, acct, reload }: { d: Data; acct: string; reload: () => void }) {
  const [open, setOpen] = useState(false);
  const [f, setF] = useState({ customer_id: "", amount: "", every: "month" });
  const t = useToast();
  return (
    <>
      <div className="if-head"><h1>Recurring invoices</h1><button className="if-btn" onClick={() => setOpen(true)}>New schedule</button></div>
      <p className="if-sub">Send the same invoice automatically, every week or month.</p>
      {open && (
        <form className="if-form" onSubmit={async (e) => { e.preventDefault(); await api(`/invoiceflow/api/${acct}/recurring`, { method: "POST", json: { ...f, amount: Number(f.amount) } }); setOpen(false); t.show("Schedule created"); reload(); }}>
          <label>Customer<select value={f.customer_id} onChange={(e) => setF({ ...f, customer_id: e.target.value })} required>
            <option value="">Choose…</option>{d.customers.map((c) => <option key={c._id} value={c._id}>{c.name}</option>)}</select></label>
          <label>Amount<input type="number" min="1" step="0.01" value={f.amount} onChange={(e) => setF({ ...f, amount: e.target.value })} required /></label>
          <label>Repeat every<select value={f.every} onChange={(e) => setF({ ...f, every: e.target.value })}><option value="week">week</option><option value="month">month</option></select></label>
          <button className="if-btn">Create schedule</button>
        </form>
      )}
      {t.el}
      <table className="if-table"><thead><tr><th>Customer</th><th>Amount</th><th>Every</th></tr></thead>
        <tbody>{d.recurring.map((r) => <tr key={r._id}><td>{name(d, r.customer_id)}</td><td>${r.amount.toFixed(2)}</td><td>{r.every}</td></tr>)}</tbody></table>
      {!d.recurring.length && <p className="if-empty">No schedules yet.</p>}
    </>
  );
}

function Settings({ d, acct, reload }: { d: Data; acct: string; reload: () => void }) {
  const [tab, setTab] = useState<"general" | "email">("general");
  const [f, setF] = useState({ email_sender: d.account.email_sender, sender_name: d.account.sender_name });
  const t = useToast();
  useEffect(() => { setF({ email_sender: d.account.email_sender, sender_name: d.account.sender_name }); }, [d.account.email_sender]);
  return (
    <>
      <h1>Workspace settings</h1>
      <div className="if-tabs" role="tablist">
        <button role="tab" aria-selected={tab === "general"} className={tab === "general" ? "on" : ""} onClick={() => setTab("general")}>General</button>
        <button role="tab" aria-selected={tab === "email"} className={tab === "email" ? "on" : ""} onClick={() => setTab("email")}>Email</button>
      </div>
      {tab === "general" ? (
        <div className="if-form">
          <label>Company<input value={d.account.company} readOnly /></label>
          <label>Currency<input value={d.account.currency} readOnly /></label>
          <label>Payment terms (days)<input value={d.account.payment_terms_days} readOnly /></label>
        </div>
      ) : (
        <form className="if-form" onSubmit={async (e) => { e.preventDefault(); await api(`/invoiceflow/api/${acct}/settings`, { method: "PUT", json: f }); t.show("Settings saved"); reload(); }}>
          <label>Sender email<input value={f.email_sender} onChange={(e) => setF({ ...f, email_sender: e.target.value })} /></label>
          <label>Sender name<input value={f.sender_name} onChange={(e) => setF({ ...f, sender_name: e.target.value })} /></label>
          <p className="if-sub">Invoices are emailed from this address. It must use a verified domain.</p>
          <button className="if-btn">Save changes</button>
        </form>
      )}
      {t.el}
    </>
  );
}
