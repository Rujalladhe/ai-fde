import { useEffect } from "react";
import { Link } from "react-router-dom";
import { authToken } from "../lib/api";
import { Icon } from "../components/meet/Icon";
import { ObLogo, SignInCard } from "./Login";
import "../onboard.css";
import "../landing.css";

const STEPS = [
  { icon: "report", title: "Reads your ticket", text: "Before the call starts it knows the problem, your product's docs and your GitHub code." },
  { icon: "present", title: "Sees your screen", text: "Your customer shares a tab. The AI reads it and knows which page they're on within a second." },
  { icon: "target", title: "Points and talks", text: "One step at a time, by voice, with a red circle and arrow on the exact button to click." },
  { icon: "people", title: "Brings in a person", text: "Ask for a human and a specialist is called into the same call, and can tap your screen to point." },
] as const;

const OFFER = [
  "A live voice call: it listens, answers and guides (Agora + Murf voices)",
  "Screen understanding: reads the shared screen and follows every click",
  "On-page pointer: a red circle and arrow on the button to press",
  "Answers from your docs, knowledge base and GitHub code",
  "English, Hindi and Hinglish",
  "A specialist joins the same call the moment the customer asks for one",
  "Proves the fix with a real test, then writes a short report",
  "Guided product demos for new customers and new joiners",
];

const NOT_OFFER = [
  ["Remote control", "It never moves your mouse or types for you. The customer makes every click."],
  ["Replacing your team", "Hard cases go to your people on Slack, Teams, email or Jira, or straight into the call."],
  ["Changes to your product", "No SDK or code change. Add your docs and a repo, that's the setup."],
  ["A chatbot or a video", "Not a help widget or a recorded tutorial: a live call on the customer's real screen."],
] as const;

/** The public front page: what ImplementAI does (and doesn't), then sign in. */
export default function Landing() {
  const signedIn = !!authToken();
  useEffect(() => { document.title = "ImplementAI · The AI implementation engineer"; }, []);

  return (
    <div className="ob lp">
      <header className="lp-nav">
        <div className="lp-wrap lp-nav-in">
          <a href="#top" className="lp-brand"><ObLogo /></a>
          <nav className="lp-links">
            <a href="#how">How it works</a>
            <a href="#scope">What you get</a>
          </nav>
          <div className="lp-nav-cta">
            {signedIn ? <Link className="lp-btn lp-solid" to="/onboarding">Open app</Link>
              : <><a className="lp-signin" href="#login">Sign in</a><a className="lp-btn lp-solid" href="#login">Try it free</a></>}
          </div>
        </div>
      </header>

      <main id="top">
        <section className="lp-hero lp-wrap">
          <div className="lp-hero-copy">
            <span className="lp-eyebrow"><span className="lp-dot" /> Live AI onboarding calls</span>
            <h1>Show every customer <em>where to click</em>, live.</h1>
            <p>ImplementAI joins a call, watches the screen your customer shares, and talks them through setup or a fix,
              one click at a time. When a person is needed, one joins the same call.</p>
            <div className="lp-hero-cta">
              <a className="lp-btn lp-solid lp-big" href="#login">Start a call <Icon name="send" size={16} /></a>
              <a className="lp-btn lp-ghost lp-big" href="#how">See how it works</a>
            </div>
            <p className="lp-built">Voice by <b>Agora</b> and <b>Murf</b> · Reasoning by <b>Claude</b></p>
          </div>

          <div className="lp-mock" aria-hidden="true">
            <div className="lp-mock-bar"><i /><i /><i /><span>console.yourapp.com/agents</span></div>
            <div className="lp-mock-body">
              <div className="lp-mock-side"><b /><b /><b className="on" /><b /></div>
              <div className="lp-mock-main">
                <div className="lp-mock-head">
                  <span className="lp-mock-title" />
                  <span className="lp-mock-btn">Create Agent
                    <span className="lp-ring" /><span className="lp-arrow">Click here</span>
                  </span>
                </div>
                <span className="lp-mock-row" /><span className="lp-mock-row" /><span className="lp-mock-row short" />
              </div>
            </div>
            <div className="lp-mock-call">
              <span className="lp-mock-ai"><Icon name="sparkle" size={16} /></span>
              <div><b>ImplementAI</b><span>"Great, you're on Agents. Now click Create Agent, top right."</span></div>
              <span className="lp-wave"><i /><i /><i /><i /></span>
            </div>
          </div>
        </section>

        <section className="lp-stats lp-wrap">
          <div><b>~0.3 s</b><span>to see the page after a click</span></div>
          <div><b>3</b><span>languages: English, Hindi, Hinglish</span></div>
          <div><b>0</b><span>code changes to your product</span></div>
        </section>

        <section id="how" className="lp-section lp-wrap">
          <span className="lp-kicker">How it works</span>
          <h2>Reads. Sees. Points. Hands off.</h2>
          <div className="lp-steps">
            {STEPS.map((s, i) => (
              <article key={s.title} className="lp-step">
                <span className="lp-step-n">0{i + 1}</span>
                <span className="lp-step-ic"><Icon name={s.icon} size={20} /></span>
                <h3>{s.title}</h3>
                <p>{s.text}</p>
              </article>
            ))}
          </div>
        </section>

        <section id="scope" className="lp-section lp-wrap">
          <span className="lp-kicker">What you get</span>
          <h2>Clear about what it does, and what it doesn't.</h2>
          <div className="lp-scope">
            <div className="lp-card lp-yes">
              <h3><span className="lp-badge ok"><Icon name="check" size={16} /></span>What we offer</h3>
              <ul>{OFFER.map((o) => <li key={o}><Icon name="check" size={16} />{o}</li>)}</ul>
            </div>
            <div className="lp-card lp-no">
              <h3><span className="lp-badge no"><Icon name="close" size={16} /></span>What we don't do</h3>
              <ul>{NOT_OFFER.map(([t, d]) => <li key={t}><Icon name="close" size={16} /><div><b>{t}</b>{d}</div></li>)}</ul>
            </div>
          </div>
        </section>

        <section id="login" className="lp-section lp-wrap lp-login">
          <div className="lp-login-copy">
            <span className="lp-kicker">Get started</span>
            <h2>Your first call in a few minutes.</h2>
            <ol>
              <li><span><b>Set up</b> your product, its docs and GitHub.</span></li>
              <li><span><b>Paste a ticket</b> or pick a product demo.</span></li>
              <li><span><b>Join the meeting</b> and share your screen.</span></li>
            </ol>
          </div>
          <div className="lp-login-card ob-auth-card">
            {signedIn
              ? <><h1>You're signed in</h1><p className="ob-sub">Pick up where you left off.</p>
                  <Link className="ob-btn ob-primary ob-wide" to="/onboarding">Continue to onboarding</Link></>
              : <SignInCard autoFocus={false} />}
          </div>
        </section>
      </main>

      <footer className="lp-foot">
        <div className="lp-wrap lp-foot-in">
          <ObLogo />
          <span>The AI implementation engineer · © {new Date().getFullYear()} ImplementAI</span>
        </div>
      </footer>
    </div>
  );
}
