export async function api<T = any>(path: string, opts: RequestInit & { json?: unknown } = {}): Promise<T> {
  const { json, ...rest } = opts;
  const res = await fetch(path, {
    ...rest,
    headers: json !== undefined ? { "Content-Type": "application/json", ...(rest.headers || {}) } : rest.headers,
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
  screenshot_id?: string;
};
export type Guide = { _id: string; pack_id: string; type: "setup" | "fix" | "tour"; title: string; steps: Step[]; done_message?: string; keywords?: string; account_id?: string };
export type Expert = { topic: string; name: string; channel: string; handle: string };
export type Pack = {
  _id: string; name: string; description: string; product_url: string; screen_only: boolean;
  experts: Expert[]; human: { name: string; email: string; slack_id: string };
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
};
