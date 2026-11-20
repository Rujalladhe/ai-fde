/** Team key for use through the public link (phones). Read once from ?key= and remembered on this device. */
export function teamKey(): string {
  try {
    const k = new URLSearchParams(location.search).get("key");
    if (k) localStorage.setItem("teamKey", k);
    return k || localStorage.getItem("teamKey") || "";
  } catch {
    return "";
  }
}

/** Signed in on the public link (pages/Login.tsx): the token opens the onboarding and the visitor's own calls. */
export type AuthUser = { username: string; workspace: string; test: boolean };
export function authToken(): string {
  try { return localStorage.getItem("ia.auth") || ""; } catch { return ""; }
}
export function authUser(): AuthUser | null {
  try { return JSON.parse(localStorage.getItem("ia.user") || "null"); } catch { return null; }
}
export function setAuth(token: string, user: AuthUser) {
  try { localStorage.setItem("ia.auth", token); localStorage.setItem("ia.user", JSON.stringify(user)); } catch {}
}
export function clearAuth() {
  try { localStorage.removeItem("ia.auth"); localStorage.removeItem("ia.user"); } catch {}
}

/** Add the team key (and the sign-in) to URLs the browser fetches by itself (images, websockets). */
export function withKey(url: string): string {
  const params = [["key", teamKey()], ["auth", authToken()]].filter(([, v]) => v);
  return params.reduce((u, [k, v]) => `${u}${u.includes("?") ? "&" : "?"}${k}=${encodeURIComponent(v)}`, url);
}

export function wsUrl(path: string): string {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  return withKey(`${proto}://${location.host}${path}`);
}

export async function api<T = any>(path: string, opts: RequestInit & { json?: unknown } = {}): Promise<T> {
  const { json, ...rest } = opts;
  const key = teamKey();
  const auth = authToken();
  const res = await fetch(path, {
    ...rest,
    headers: {
      ...(json !== undefined ? { "Content-Type": "application/json" } : {}),
      ...(key ? { "X-Team-Key": key } : {}),
      ...(auth ? { "X-Auth-Token": auth } : {}),
      ...((rest.headers as Record<string, string>) || {}),
    },
    body: json !== undefined ? JSON.stringify(json) : rest.body,
  });
  if (!res.ok) {
    let msg = `${res.status}`;
    try {
      const j = await res.json();
      msg = j.detail || JSON.stringify(j);
    } catch {}
    throw new Error(msg);
  }
  return res.json();
}

export type Step = {
  title: string; instruction: string; simpler_hint?: string; where?: string;
  target_text?: string; success_text?: string; test_id?: string; mistakes?: { pattern: string; say: string }[];
  screenshot_id?: string; page_text?: string; why?: string;
};
export type Guide = { _id: string; pack_id: string; type: "setup" | "fix" | "tour" | "demo"; title: string; steps: Step[]; done_message?: string; keywords?: string; account_id?: string;
  /** Teach mode: facts as a list. A product demo ("demo"): its knowledge is one text. */
  knowledge?: Fact[] | string; intro?: string; minutes?: number };
export type Expert = { topic: string; name: string; channel: string; handle: string };
export type Pack = {
  _id: string; name: string; description: string; product_url: string; screen_only: boolean;
  experts: Expert[]; human: { name: string; email: string; slack_id: string; phone?: string };
  jira_assignee_email: string; github_repo: string; docs: { id: string; title: string; chunks: number }[];
  guides: Guide[]; logo_url?: string;
};
export type Line = { ts: number; role: string; text: string };
export type Ev = { ts: number; kind: string; text: string; data?: any };
export type Session = {
  _id: string; pack_id: string; guide_id: string | null; guide_type: string | null; customer_name: string;
  account_id: string | null; channel: string; agent_id: string | null; step_index: number;
  tries: Record<string, number>; mode: string; screen_shared: boolean; share_asks: number;
  test_results: { test_id: string; passed: boolean; detail: string }[]; events: Ev[]; transcript: Line[];
  highlight: { target: string; ts: number; url: string } | null; ticket: any; report: string | null;
  human_joined: boolean; expert: any;
  usage?: { calls: number; input_tokens: number; output_tokens: number; cache_read_tokens: number; cache_write_tokens: number };
  kind?: "help" | "teach"; language?: string;
  teach?: { title: string; status: "recording" | "questions" | "drafting" | "draft" | "published" | "failed"; run_id: string | null; guide_id?: string; error?: string; doubts?: Doubt[] } | null;
  returning?: { calls: number; last_topic: string; last_outcome: string; note: string; language: string } | null;
  /** Someone else's voice is playing in the call (the customer's own bot, or a Murf voice sample): the AI is quiet. */
  listening?: { active: boolean; what: "bot" | "sample"; name: string; reason?: string; since: number; until: number } | null;
  /** The customer's ticket, summarised when the meeting was made; phase "confirm" = the AI asked "is that the problem?" */
  ticket_summary?: string | null; phase?: "confirm" | "guide" | null;
};
/** Something the customer did (tab, click, typing...): the AI's short-term memory. */
export type Action = { ts: number; kind: string; text: string; data?: any };
/** A moment the AI kept from the customer's screen (an instruction, a popup, a pause, a step done...). */
export type Keyframe = { id: string; ts: number; why: string; note: string };
/** The customer's browser drew the specialist's tap: what it circled, and where (0..1 of the shared screen). */
export type Spot = { id: string; shown: boolean; box: number[] | null; label: string; ts: number };
/** What the AI is waiting for the customer to do right now. */
export type Expectation = { kind: string; value: string; text: string; source: "ai" | "step"; ts: number };
export type PlayAudio = { url: string; seconds: number; label: string; ts: number };
export type Lang = { code: string; name: string; native: string };
export type RunNode = { id: string; label: string; role: string; ai: boolean };
export type AgentRun = {
  _id: string; graph: "learn" | "reflect" | "investigate"; session_id: string; subject: string; status: "running" | "done" | "failed";
  layout: RunNode[]; nodes: Record<string, { status: "waiting" | "working" | "done" | "failed" | "skipped"; detail: string }>;
  log: { ts: number; node: string; status: string; detail: string }[]; usage?: { calls?: number; input_tokens?: number; output_tokens?: number };
  started_at: number; finished_at: number | null; result?: any;
};
export type TeachAction = { id: string; n: number; ts: number; kind: "click" | "input" | "mark"; label: string; value: string; field: string; has_screen: boolean; image: string | null; explore?: string };
/** Teach mode: something the AI doesn't understand yet, and asks the expert (learn/curious.py). */
export type Doubt = {
  id: string; q: string; kind: "explain" | "show"; about_n: number | null; status: "open" | "asked" | "answered" | "skipped";
  asks: number; asked_ts: number; answer: string; follow_of: string | null; ts: number;
};
/** Teach mode: what the expert explained, kept as a fact the AI can answer customers with. */
export type Fact = { topic: string; text: string };
export type Lesson = {
  _id: string; pack_id: string; guide_id: string | null; session_id: string; status: "pending" | "applied" | "dismissed";
  kind: "hint" | "mistake" | "faq" | "product_note"; step_index: number | null; title: string; proposal: string;
  question: string; pattern: string; say: string; evidence: string; created_at: number; applied_by?: string;
};
