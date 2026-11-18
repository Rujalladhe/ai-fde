import { useEffect, useState } from "react";
import { api, Lang } from "../lib/api";

let cache: Lang[] | null = null;

export function useLanguages() {
  const [langs, setLangs] = useState<Lang[]>(cache || []);
  useEffect(() => { if (!cache) api<Lang[]>("/api/languages").then((l) => { cache = l; setLangs(l); }); }, []);
  return langs;
}

/** Change the AI's language any time, even mid-call (the AI re-joins with the new voice in ~2 s). */
export function LangPicker({ sid, value, onError }: { sid: string; value?: string; onError?: (m: string) => void }) {
  const langs = useLanguages();
  const [busy, setBusy] = useState(false);
  async function pick(code: string) {
    setBusy(true);
    try { await api(`/api/sessions/${sid}/language`, { method: "POST", json: { language: code } }); }
    catch (e: any) { onError?.(e.message); }
    finally { setTimeout(() => setBusy(false), 3000); }
  }
  return (
    <label className="langpick" title="The AI switches language right away, even in the middle of the call">
      <span aria-hidden>🌐</span>
      <select aria-label="AI language" value={value || "en"} disabled={busy} onChange={(e) => pick(e.target.value)}>
        {langs.map((l) => <option key={l.code} value={l.code}>{l.native}{l.native !== l.name ? ` · ${l.name}` : ""}</option>)}
      </select>
    </label>
  );
}
