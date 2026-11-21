import { ReactNode, RefObject, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { IRemoteVideoTrack } from "agora-rtc-sdk-ng";
import { Guide, Session } from "../lib/api";
import { Copyable, copyText } from "../lib/copyable";
import { AiPerson } from "./meet/AiPerson";
import { Icon } from "./meet/Icon";

/**
 * The call in a small always-on-top window (Document Picture-in-Picture), so it stays beside the customer while they
 * work in the product's tab. Opens by itself when they switch away from the meeting tab (Chrome's automatic
 * picture-in-picture for calls), or from the meeting's "Pop out" button. They can drag it anywhere.
 */
export function useFloatingWindow() {
  const [win, setWin] = useState<Window | null>(null);
  const live = useRef<Window | null>(null);
  const supported = typeof window !== "undefined" && "documentPictureInPicture" in window;

  async function open(title = "ImplementAI call") {
    if (!supported || live.current) return;
    // Small (Rujal, 8e9b1b94: "the box should be a little small, compact"): both faces, a few lines, the buttons.
    const pip: Window = await (window as any).documentPictureInPicture.requestWindow({ width: 300, height: 330 });
    live.current = pip;
    // copy our styles into the floating window
    for (const sheet of Array.from(document.styleSheets)) {
      try {
        const style = pip.document.createElement("style");
        style.textContent = Array.from(sheet.cssRules).map((r) => r.cssText).join("\n");
        pip.document.head.appendChild(style);
      } catch { /* cross-origin sheet: skip */ }
    }
    pip.document.title = title;
    pip.document.body.className = "cb-body";
    pip.addEventListener("pagehide", () => { if (live.current === pip) live.current = null; setWin(null); });
    setWin(pip);
  }

  const close = () => { live.current?.close(); live.current = null; setWin(null); };
  useEffect(() => () => { live.current?.close(); }, []);
  return { win, open, supported, close };
}

type Props = {
  win: Window; session: Session; guide: Guide | null;
  assistant: string; me: string;
  aiLevel: RefObject<number>; aiSpeaking: boolean; face: IRemoteVideoTrack | null;
  camStream: MediaStream | null; meSpeaking: boolean; muted: boolean; sharing: boolean;
  copy: Copyable | null;
  /** "What the AI sees" (MaskedPeek) while the screen has secrets on it: shown in place of the faces. */
  peek?: ReactNode;
  onMute: () => void; onStopShare: () => void; onLeave: () => void;
  /** Teach calls: the light look, and a status line ("Recording · 3 clicks") instead of the guide's step. */
  theme?: "light"; status?: ReactNode; youLabel?: string; leaveLabel?: string;
};

export function FloatingHelper(p: Props) {
  const { win, session, guide } = p;
  const step = guide?.steps[session.step_index];
  const lines = session.transcript;
  const lastAi = [...lines].reverse().find((l) => l.role === "ai");
  const last = lines[lines.length - 1];
  const youLast = last && (last.role === "customer" || last.role === "expert") && (!lastAi || last.ts > lastAi.ts) ? last : null;
  const total = guide?.steps.length || 0;
  useEffect(() => {
    win.document.body.classList.toggle("cb-light", p.theme === "light");
  }, [win, p.theme]);

  return createPortal(
    <div className={`cb ${p.theme === "light" ? "cb-light" : ""}`}>
      {p.peek || <div className="cb-faces">
        <div className={`cb-tile ${p.aiSpeaking ? "is-speaking" : ""}`}>
          {p.face ? <TrackVideo track={p.face} /> : <AiPerson level={p.aiLevel} speaking={p.aiSpeaking} />}
          <span className="cb-name">{p.assistant}</span>
        </div>
        <div className={`cb-tile is-self ${p.meSpeaking && !p.muted ? "is-speaking" : ""}`}>
          {p.camStream ? <StreamVideo stream={p.camStream} mirror />
            : <span className="cb-initial">{(p.me.trim()[0] || "?").toUpperCase()}</span>}
          <span className="cb-name">You{p.muted && <Icon name="micOff" size={12} />}</span>
        </div>
      </div>}

      <div className="cb-say" aria-live="polite">
        {lastAi ? <p className={p.aiSpeaking ? "is-live" : ""}>{tail(lastAi.text)}</p>
          : <p className="cb-dim">{p.assistant} will talk to you here.</p>}
        {youLast && <p className="cb-you"><b>{p.youLabel || "You"}:</b> {tail(youLast.text, 120)}</p>}
      </div>

      {p.copy && <CopyCard key={p.copy.text} copy={p.copy} win={win} />}

      {!p.copy && p.status && <div className="cb-step cb-status">{p.status}</div>}

      {!p.copy && (step || session.mode === "done") && (
        <div className="cb-step">
          {session.mode === "done" ? <><Icon name="check" size={16} /> All done</>
            : <><span className="cb-stepno">Step {Math.min(session.step_index + 1, total)}/{total}</span>
                <span className="cb-steptitle">{step!.title}</span></>}
        </div>
      )}

      <div className="cb-bar">
        <button className={`cb-btn ${p.muted ? "is-off" : ""}`} onClick={p.onMute}
                aria-label={p.muted ? "Turn on microphone" : "Turn off microphone"} title={p.muted ? "Turn on microphone" : "Turn off microphone"}>
          <Icon name={p.muted ? "micOff" : "mic"} size={20} />
        </button>
        {p.sharing && (
          <button className="cb-btn" onClick={p.onStopShare} aria-label="Stop presenting" title="Stop presenting">
            <Icon name="presentOff" size={20} />
          </button>
        )}
        <button className="cb-btn cb-leave" onClick={p.onLeave} aria-label={p.leaveLabel || "Leave call"} title={p.leaveLabel || "Leave call"}>
          <Icon name="callEnd" size={20} />
        </button>
      </div>
    </div>,
    win.document.body
  );
}

/** "Type this" with a Copy button: they paste it instead of typing it by ear. */
export function CopyCard({ copy, win = window, compact = false }: { copy: Copyable; win?: Window; compact?: boolean }) {
  const [done, setDone] = useState<"" | "ok" | "fail">("");
  useEffect(() => {
    if (!done) return;
    const t = window.setTimeout(() => setDone(""), 4000);
    return () => window.clearTimeout(t);
  }, [done]);
  const paste = /Mac|iPhone|iPad/.test(navigator.userAgent) ? "⌘ V" : "Ctrl V";
  return (
    <div className={`cb-copy ${compact ? "is-compact" : ""}`}>
      <div className="cb-copy-head">Type this{copy.field ? <> in <b>{copy.field}</b></> : null}</div>
      <div className="cb-copy-row">
        <code>{copy.text}</code>
        <button className={done === "ok" ? "is-done" : ""}
                onClick={async () => setDone((await copyText(copy.text, win)) ? "ok" : "fail")}>
          <Icon name={done === "ok" ? "check" : "copy"} size={16} />{done === "ok" ? "Copied" : "Copy"}
        </button>
      </div>
      {done === "ok" && <div className="cb-copy-hint">Now click in the box and press {paste}</div>}
      {done === "fail" && <div className="cb-copy-hint">Couldn't copy: select the text and copy it</div>}
    </div>
  );
}

function tail(text: string, n = 200) {
  if (text.length <= n) return text;
  const cut = text.slice(-n);
  return "…" + cut.slice(cut.indexOf(" ") + 1);
}

/** The AI's face (an Agora video track) in its own <video>, so the meeting tile keeps playing it too. */
function TrackVideo({ track }: { track: IRemoteVideoTrack }) {
  const [stream, setStream] = useState<MediaStream | null>(null);
  useEffect(() => {
    try { setStream(new MediaStream([track.getMediaStreamTrack()])); } catch { setStream(null); }
  }, [track]);
  return stream ? <StreamVideo stream={stream} /> : null;
}

function StreamVideo({ stream, mirror = false }: { stream: MediaStream; mirror?: boolean }) {
  const el = useRef<HTMLVideoElement>(null);
  useEffect(() => {
    if (el.current && el.current.srcObject !== stream) el.current.srcObject = stream;
  }, [stream]);
  return <video ref={el} className={`cb-video ${mirror ? "is-mirror" : ""}`} autoPlay playsInline muted />;
}
