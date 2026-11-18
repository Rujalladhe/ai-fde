import { useEffect, useRef } from "react";
import { Ev, Guide, Line, Session, withKey } from "../lib/api";

export function Steps({ session, guide }: { session: Session; guide: Guide | null }) {
  if (!guide) return <div className="muted">Tell the assistant what you need help with.</div>;
  return (
    <ol className="steps">
      {guide.steps.map((st, i) => {
        const state = i < session.step_index ? "done" : i === session.step_index ? "current" : "todo";
        return (
          <li key={i} className={state}>
            <span className="dot">{state === "done" ? "✓" : i + 1}</span>
            <div>
              <div className="step-title">{st.title}</div>
              {state === "current" && <div className="step-instr">{st.instruction}</div>}
            </div>
          </li>
        );
      })}
    </ol>
  );
}

export function Highlight({ session }: { session: Session }) {
  if (!session.highlight) return null;
  return (
    <div className="highlight">
      <div className="label">Look here: <b>{session.highlight.target}</b></div>
      <img src={withKey(`${session.highlight.url}?t=${session.highlight.ts}`)} alt={`Circled: ${session.highlight.target}`} />
    </div>
  );
}

export function Transcript({ lines }: { lines: Line[] }) {
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [lines.length]);
  return (
    <div className="transcript">
      {lines.length === 0 && <div className="muted">The conversation will appear here.</div>}
      {lines.map((l, i) => (
        <div key={i} className={`bubble ${l.role}`}>
          <span className="who">{l.role === "ai" ? "AI" : l.role === "customer" ? "Customer" : l.role}</span>
          {l.text}
        </div>
      ))}
      <div ref={end} />
    </div>
  );
}

const ICON: Record<string, string> = {
  tool: "🛠", test: "🧪", ticket: "🎫", human: "🙋", expert: "💬", mistake: "👀", step_done: "✅",
  retry: "↻", highlight: "⭕", privacy: "🔒", remark: "💬", inspect: "🔍", investigate: "🕵️", tour: "🧭",
  phone: "📞", language: "🌐", click: "👆", recorded: "⏺", screen: "🖥", agent: "🤖", error: "⚠️", report: "📄", read: "🔎", guide: "🧭", unclear: "❓", session: "•",
};

export function Events({ events }: { events: Ev[] }) {
  return (
    <ul className="events">
      {[...events].reverse().slice(0, 60).map((e, i) => (
        <li key={i} className={`ev ev-${e.kind}`}>
          <span>{ICON[e.kind] || "•"}</span>
          <span>{e.text}</span>
          <time>{new Date(e.ts * 1000).toLocaleTimeString()}</time>
        </li>
      ))}
    </ul>
  );
}

export function ModeBadge({ mode }: { mode: string }) {
  const label: Record<string, string> = { guiding: "Guiding", investigating: "Looking into it…", waiting_expert: "Checking with the team…", handoff: "Bringing in a specialist…", done: "Finished" };
  return <span className={`badge mode-${mode}`}>{label[mode] || mode}</span>;
}
