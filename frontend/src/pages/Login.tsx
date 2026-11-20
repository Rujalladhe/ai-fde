import { FormEvent, useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api, authToken, AuthUser, setAuth } from "../lib/api";
import { Icon } from "../components/meet/Icon";
import "../onboard.css";

/** The test account, shown on the page so anyone with the link can try it (backend: accounts.TEST_USER). */
export const TEST_LOGIN = { username: "demo", password: "demo1234" };

/** Sign in (or make an account: the same two fields), then the onboarding. */
export default function Login() {
  const nav = useNavigate();
  const [params] = useSearchParams();
  const next = params.get("next")?.startsWith("/") ? params.get("next")! : "/onboarding";

  useEffect(() => { document.title = "Sign in · ImplementAI"; }, []);
  useEffect(() => {
    if (!authToken()) return;
    api("/api/auth/me").then(() => nav(next, { replace: true })).catch(() => {});     // already signed in
  }, []);

  return (
    <div className="ob ob-auth">
      <aside className="ob-auth-brand">
        <ObLogo light />
        <div className="ob-auth-pitch">
          <h2>Your AI implementation engineer</h2>
          <p>It joins a meeting with you, watches the screen you share, and guides you by voice, one click at a time.</p>
          <ol className="ob-auth-how">
            <li><span>1</span><div><b>Set up</b>Your product, its docs and GitHub.</div></li>
            <li><span>2</span><div><b>Tell us the problem</b>Paste your ticket. The AI reads it before the call.</div></li>
            <li><span>3</span><div><b>Join the meeting</b>Watch a product demo, or fix your ticket together.</div></li>
          </ol>
        </div>
        <p className="ob-auth-foot">Voice by Agora and Murf · Reasoning by Claude</p>
      </aside>

      <main className="ob-auth-main">
        <div className="ob-auth-card">
          <div className="ob-auth-mobile-logo"><ObLogo /></div>
          <SignInCard next={next} initialMode={params.get("mode") === "signup" ? "up" : "in"} />
        </div>
      </main>
    </div>
  );
}

/** The sign-in / create-account form with the test account (used by /login and the landing page). */
export function SignInCard({ next = "/onboarding", initialMode = "in", autoFocus = true, initialUsername = "" }:
                           { next?: string; initialMode?: "in" | "up"; autoFocus?: boolean; initialUsername?: string }) {
  const nav = useNavigate();
  const [mode, setMode] = useState<"in" | "up">(initialMode);
  const [username, setUsername] = useState(initialUsername);
  const [password, setPassword] = useState("");
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function go(u: string, p: string, m = mode) {
    setError("");
    if (!u.trim() || !p) { setError("Enter your username and password."); return; }
    setBusy(true);
    try {
      const r = await api<{ token: string; user: AuthUser }>(m === "up" ? "/api/auth/signup" : "/api/auth/login",
                                                             { method: "POST", json: { username: u.trim(), password: p } });
      setAuth(r.token, r.user);
      nav(next, { replace: true });
    } catch (e: any) {
      setError(e.message === "404" ? "Sign-in isn't reachable on this link. Ask for a fresh link." : e.message);
    } finally { setBusy(false); }
  }

  function submit(e: FormEvent) { e.preventDefault(); go(username, password); }
  function useTest() {
    setMode("in");
    setUsername(TEST_LOGIN.username);
    setPassword(TEST_LOGIN.password);
    go(TEST_LOGIN.username, TEST_LOGIN.password, "in");
  }

  return (
    <>
      <h1>{mode === "in" ? "Sign in" : "Create your account"}</h1>
      <p className="ob-sub">{mode === "in" ? "Continue to your onboarding." : "Just a username and a password."}</p>

      <form onSubmit={submit} className="ob-form" noValidate>
        <label className="ob-field">
          <span>Username</span>
          <input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username"
                 autoCapitalize="none" spellCheck={false} autoFocus={autoFocus} placeholder="your-name" />
        </label>
        <label className="ob-field">
          <span>Password</span>
          <div className="ob-pass">
            <input type={show ? "text" : "password"} value={password} onChange={(e) => setPassword(e.target.value)}
                   autoComplete={mode === "in" ? "current-password" : "new-password"}
                   placeholder={mode === "up" ? "At least 6 characters" : ""} />
            <button type="button" className="ob-pass-toggle" onClick={() => setShow(!show)}
                    aria-label={show ? "Hide password" : "Show password"}>{show ? "Hide" : "Show"}</button>
          </div>
        </label>
        {error && <p className="ob-error" role="alert"><Icon name="error" size={18} />{error}</p>}
        <button className="ob-btn ob-primary ob-wide" disabled={busy}>
          {busy ? <><span className="ob-spinner" /> {mode === "in" ? "Signing in…" : "Creating…"}</> : mode === "in" ? "Sign in" : "Create account"}
        </button>
      </form>

      <p className="ob-switch">
        {mode === "in" ? <>New here? <button type="button" onClick={() => { setMode("up"); setError(""); }}>Create an account</button></>
          : <>Have an account? <button type="button" onClick={() => { setMode("in"); setError(""); }}>Sign in</button></>}
      </p>

      <div className="ob-test">
        <div>
          <b>Just trying it out?</b>
          <span className="ob-test-creds">
            <span>Username <code>{TEST_LOGIN.username}</code></span>
            <span>Password <code>{TEST_LOGIN.password}</code></span>
          </span>
        </div>
        <button type="button" className="ob-btn ob-tonal" onClick={useTest} disabled={busy}>Use test account</button>
      </div>
    </>
  );
}

export function ObLogo({ light = false }: { light?: boolean }) {
  return (
    <div className={`ob-logo ${light ? "is-light" : ""}`}>
      <span className="ob-logo-mark"><Icon name="sparkle" size={18} /></span>
      <span>ImplementAI</span>
    </div>
  );
}
