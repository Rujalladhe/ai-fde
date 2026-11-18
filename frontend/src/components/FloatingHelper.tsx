import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { Guide, Session } from "../lib/api";

/** Always-on-top mini window (Document Picture-in-Picture): current step + circled screenshot. No install needed. */
export function useFloatingWindow() {
  const [win, setWin] = useState<Window | null>(null);
  const supported = typeof window !== "undefined" && "documentPictureInPicture" in window;

  async function open() {
    if (!supported || win) return;
    const pip: Window = await (window as any).documentPictureInPicture.requestWindow({ width: 380, height: 460 });
    // copy our styles into the floating window
    for (const sheet of Array.from(document.styleSheets)) {
      try {
        const style = pip.document.createElement("style");
        style.textContent = Array.from(sheet.cssRules).map((r) => r.cssText).join("\n");
        pip.document.head.appendChild(style);
      } catch { /* cross-origin sheet: skip */ }
    }
    pip.document.body.className = "pip-body";
    pip.addEventListener("pagehide", () => setWin(null));
    setWin(pip);
  }

  useEffect(() => () => { win?.close(); }, [win]);
  return { win, open, supported, close: () => win?.close() };
}

export function FloatingHelper({ win, session, guide }: { win: Window; session: Session; guide: Guide | null }) {
  const step = guide?.steps[session.step_index];
  const lastAi = [...session.transcript].reverse().find((l) => l.role === "ai");
  return createPortal(
    <div className="pip">
      <div className="pip-head">ImplementAI · {guide ? `Step ${Math.min(session.step_index + 1, guide.steps.length)} of ${guide.steps.length}` : "Assistant"}</div>
      {step ? <div className="pip-step"><b>{step.title}</b><div>{step.instruction}</div></div>
            : <div className="pip-step">{session.mode === "done" ? "All done ✅" : "Tell the assistant what you need."}</div>}
      {session.highlight && (
        <img className="pip-img" src={`${location.origin}${session.highlight.url}?t=${session.highlight.ts}`} alt={`Circled: ${session.highlight.target}`} />
      )}
      {lastAi && <div className="pip-say">🔊 {lastAi.text}</div>}
    </div>,
    win.document.body
  );
}
