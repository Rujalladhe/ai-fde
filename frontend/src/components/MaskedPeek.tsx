import { withKey } from "../lib/api";
import { Masked } from "../lib/useSession";
import { Icon } from "./meet/Icon";

/**
 * "What the AI sees": the shared screen as the AI got it, small, while it has secrets on it (API keys, App
 * Certificate, passwords...). They were blurred on our server right after OCR, before the frame went to the AI.
 * compact: inside the floating call window (shown there in place of the faces).
 */
export function MaskedPeek({ sid, masked, compact = false }: { sid: string; masked: Masked; compact?: boolean }) {
  const n = masked.hidden;
  // Absolute: the floating window is its own document, where a relative address wouldn't reach our server.
  const src = new URL(withKey(`/api/sessions/${sid}/masked.jpg?t=${masked.ts}`), window.location.href).href;
  return (
    <figure className={`mk-peek ${compact ? "is-compact" : ""}`} role="status" aria-live="polite">
      <div className="mk-head"><Icon name="lock" size={14} /><span>What the AI sees</span></div>
      <img src={src} alt={`Your screen as the AI sees it, with ${n} ${n === 1 ? "secret" : "secrets"} blurred`} />
      <figcaption>
        <b>{n} {n === 1 ? "secret" : "secrets"} blurred</b> before the AI got it{masked.page ? <> · {masked.page}</> : null}
      </figcaption>
    </figure>
  );
}
