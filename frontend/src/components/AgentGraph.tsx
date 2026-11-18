import { AgentRun } from "../lib/api";

const TITLE: Record<string, string> = {
  learn: "Learning team: turning the demo into a guide",
  reflect: "Reflection team: learning from this call",
  investigate: "Investigation: looking for the cause before asking anyone",
};
const LOOP: Record<string, string> = {
  learn: "Checker ⇄ Fixer loop until every step matches the real screen (max 2 rounds)",
  reflect: "A smooth call skips the Coach; the Case writer stores every solved problem for next time",
  investigate: "Past cases, Jira, Sentry and Grafana are searched at the same time; no answer → Slack → phone → a human",
};
const ICON: Record<string, string> = { waiting: "○", working: "◐", done: "✓", failed: "✕", skipped: "–" };

/** A LangGraph run drawn live: each agent lights up while it works, with what it found. */
export function AgentGraph({ run, compact = false }: { run: AgentRun; compact?: boolean }) {
  const tokens = (run.usage?.input_tokens || 0) + (run.usage?.output_tokens || 0);
  return (
    <section className={`agentgraph ${compact ? "compact" : ""}`} aria-label={TITLE[run.graph]}>
      <div className="row between">
        <h3>{TITLE[run.graph] || run.graph}</h3>
        <span className={`badge run-${run.status}`}>
          {run.status === "running" ? "working…" : run.status}
          {tokens > 0 && ` · ${tokens.toLocaleString()} tokens`}
        </span>
      </div>
      <ol className="ag-nodes">
        {run.layout.map((n) => {
          const st = run.nodes[n.id] || { status: "waiting", detail: "" };
          return (
            <li key={n.id} className={`ag-node ag-${st.status}`}>
              <div className="ag-head">
                <span className="ag-icon" aria-hidden>{ICON[st.status]}</span>
                <b>{n.label}</b>
                <span className={`ag-kind ${n.ai ? "ai" : "rule"}`}>{n.ai ? "Claude" : "rules"}</span>
              </div>
              <div className="ag-role">{n.role}</div>
              {!compact && st.detail && <div className="ag-detail">{st.detail}</div>}
            </li>
          );
        })}
      </ol>
      {!compact && <div className="muted small">↻ {LOOP[run.graph]}</div>}
      {run.status === "failed" && run.result?.error && <div className="error">{run.result.error}</div>}
    </section>
  );
}
