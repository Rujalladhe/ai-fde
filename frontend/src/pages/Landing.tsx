import { FormEvent, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { authToken } from "../lib/api";
import { Icon } from "../components/meet/Icon";
import { ObLogo, SignInCard } from "./Login";
import "../onboard.css";
import "../landing.css";

const BUILT_WITH = ["Agora", "Murf", "Claude", "MongoDB", "GitHub", "Slack", "Microsoft Teams", "Jira", "Chrome", "Gmail"];

const TIMELINE = [
  { word: "Reads", rest: "the ticket", text: "Before the call starts it knows the problem, your product's docs and the code in your GitHub repo.", art: "ticket" },
  { word: "Sees", rest: "the screen", text: "The customer shares a tab. The AI reads it and knows which page they're on about 0.3 s after a click.", art: "screen" },
  { word: "Points", rest: "and talks", text: "One step at a time, by voice, with a red circle and an arrow on the exact button to press.", art: "point" },
  { word: "Hands", rest: "off to a person", text: "Ask for a human and a specialist is called into the same call, and can tap the screen to point too.", art: "person" },
] as const;

const CHANNELS = [
  { key: "Voice", text: "A real conversation, not a script. It listens, answers questions, and waits while the customer clicks. English, Hindi and Hinglish." },
  { key: "Screen", text: "It watches the screen the customer shares and follows every click, so each next step fits what's actually in front of them." },
  { key: "Specialist", text: "When a person is needed, your specialist joins the same call from a laptop or a phone, and taps the customer's screen to point." },
] as const;

const STATS = [
  { n: "~0.3 s", l: "to see the new page after a click", c: "indigo" },
  { n: "3", l: "languages: English, Hindi, Hinglish", c: "green" },
  { n: "0", l: "code changes to your product", c: "orange" },
  { n: "1", l: "call: the AI and your specialist together", c: "slate" },
  { n: "6x", l: "zoom on the customer's screen for your specialist", c: "pink" },
] as const;

const OFFER = [
  "A live voice call that listens, answers and guides (Agora + Murf voices)",
  "Screen understanding: it reads the shared screen and follows every click",
  "An on-page pointer: a red circle and arrow on the button to press",
  "Answers from your docs, your knowledge base and your GitHub code",
  "English, Hindi and Hinglish",
  "A specialist joins the same call the moment the customer asks for one",
  "Proves the fix with a real test, then writes a short report",
  "Guided product demos for new customers and new joiners",
];

const NOT_OFFER = [
  ["Remote control", "It never moves the mouse or types for the customer. They make every click."],
  ["Replacing your team", "Hard cases go to your people on Slack, Teams, email or Jira, or straight into the call."],
  ["Changes to your product", "No SDK and no code change. Add your docs and a repo; that's the setup."],
  ["A chatbot or a video", "Not a help widget or a recorded tutorial: a live call on the customer's real screen."],
] as const;

/** Fades sections in as they scroll into view. */
function useReveal() {
  useEffect(() => {
    const els = document.querySelectorAll(".lp [data-reveal]");
    if (!("IntersectionObserver" in window)) { els.forEach((e) => e.classList.add("in")); return; }
    const io = new IntersectionObserver((entries) => entries.forEach((en) => {
      if (en.isIntersecting) { en.target.classList.add("in"); io.unobserve(en.target); }
    }), { threshold: 0.12 });
    els.forEach((e) => io.observe(e));
    return () => io.disconnect();
  }, []);
}

/** The public front page: what ImplementAI does (and doesn't), then sign in. Light only. */
export default function Landing() {
  const signedIn = !!authToken();
  const [banner, setBanner] = useState(true);
  const [scrolled, setScrolled] = useState(false);
  const [heroName, setHeroName] = useState("");
  const [signup, setSignup] = useState<{ name: string; n: number } | null>(null);
  const [tab, setTab] = useState(0);
  const [tabPaused, setTabPaused] = useState(false);
  const rail = useRef<HTMLDivElement>(null);
  useReveal();

  useEffect(() => { document.title = "ImplementAI · The AI implementation engineer for every customer"; }, []);
  useEffect(() => {
    const on = () => setScrolled(scrollY > 12);
    on(); addEventListener("scroll", on, { passive: true });
    return () => removeEventListener("scroll", on);
  }, []);
  useEffect(() => {
    if (tabPaused) return;
    const t = setInterval(() => setTab((i) => (i + 1) % CHANNELS.length), 4500);
    return () => clearInterval(t);
  }, [tabPaused]);

  function heroStart(e: FormEvent) {
    e.preventDefault();
    setSignup((s) => ({ name: heroName.trim(), n: (s?.n || 0) + 1 }));
    document.getElementById("login")?.scrollIntoView({ behavior: "smooth" });
  }
  const slide = (d: number) => rail.current?.scrollBy({ left: d * 300, behavior: "smooth" });

  return (
    <div className="ob lp">
      {banner && (
        <div className="lp-banner">
          <span>New: your specialist can tap the customer's screen to point at a button. <a href="#channels">See how it works.</a></span>
          <button aria-label="Close" onClick={() => setBanner(false)}><Icon name="close" size={18} /></button>
        </div>
      )}

      <header className={`lp-nav ${scrolled ? "is-scrolled" : ""}`}>
        <div className="lp-wrap lp-nav-in">
          <a href="#top" className="lp-brand"><ObLogo /></a>
          <nav className="lp-links">
            <a href="#how">How it works</a>
            <a href="#channels">Product</a>
            <a href="#scope">What you get</a>
            <a href="#results">Numbers</a>
          </nav>
          <div className="lp-nav-cta">
            {signedIn ? <Link className="lp-pill lp-dark" to="/onboarding">Open app</Link>
              : <><a className="lp-pill lp-outline" href="#login">Sign in</a><a className="lp-pill lp-dark" href="#login">Try it free</a></>}
          </div>
        </div>
      </header>

      <main id="top">
        {/* hero: a rounded inset card with our own scene */}
        <section className="lp-hero">
          <div className="lp-hero-bg" aria-hidden="true"><span className="b1" /><span className="b2" /><span className="b3" /></div>
          <div className="lp-wrap lp-hero-in">
            <div className="lp-hero-copy">
              <h1>The AI implementation engineer for every customer</h1>
              <p>Guide, fix and onboard every customer on a live call that sees their screen and treats them like the only one.</p>
              {signedIn
                ? <Link className="lp-pill lp-dark lp-pill-lg" to="/onboarding">Continue to onboarding</Link>
                : <form className="lp-capture" onSubmit={heroStart}>
                    <input value={heroName} onChange={(e) => setHeroName(e.target.value)} placeholder="Pick a username"
                           autoCapitalize="none" spellCheck={false} aria-label="Pick a username" />
                    <button className="lp-pill lp-dark">Get started</button>
                  </form>}
            </div>
            <HeroScene />
          </div>
          <a href="#built" className="lp-down" aria-label="Scroll down"><Icon name="up" size={22} /></a>
        </section>

        <section id="built" className="lp-wrap lp-logos" data-reveal>
          <p>Built on the tools your team already trusts</p>
          <div className="lp-logo-grid">{BUILT_WITH.map((b) => <span key={b}>{b}</span>)}</div>
        </section>

        {/* the difference */}
        <section className="lp-wrap lp-sec" data-reveal>
          <span className="lp-chip">The ImplementAI difference</span>
          <div className="lp-split">
            <div className="lp-split-copy">
              <p className="lp-lead">Help articles tell customers what to do. Tickets go back and forth for days. Calls wait for someone to be free.</p>
              <p className="lp-lead"><span className="lp-hl">Guides that run on a live call</span> walk each customer through the fix on their own screen,
                step by step, and check it worked before they hang up.</p>
              <a className="lp-pill lp-soft" href="#how">Learn more</a>
            </div>
            <div className="lp-iso" aria-hidden="true">
              <div className="lp-iso-glow" />
              <div className="lp-iso-card l3" /><div className="lp-iso-card l2" />
              <div className="lp-iso-card l1">
                <b>Guide: invoices not reaching customers</b>
                <ol>
                  <li>Open Settings, then the Email tab.</li>
                  <li>Check the sender address for a typo.</li>
                  <li>Fix it and press Save.</li>
                  <li>Send a test invoice to prove it.</li>
                  <li>If it still fails, call a specialist.</li>
                </ol>
              </div>
            </div>
          </div>
        </section>

        {/* timeline */}
        <section id="how" className="lp-wrap lp-sec">
          <span className="lp-chip" data-reveal>How it works</span>
          <div className="lp-time">
            <div className="lp-time-line" aria-hidden="true" />
            {TIMELINE.map((t) => (
              <div className="lp-time-row" key={t.word} data-reveal>
                <div className="lp-time-copy">
                  <h3><span className="lp-hl">{t.word}</span> {t.rest}</h3>
                  <p>{t.text}</p>
                </div>
                <span className="lp-time-dot" aria-hidden="true" />
                <div className="lp-time-art" aria-hidden="true"><TimeArt kind={t.art} /></div>
              </div>
            ))}
            <span className="lp-time-end" aria-hidden="true"><Icon name="sparkle" size={18} /></span>
          </div>
        </section>

        {/* channels */}
        <section id="channels" className="lp-wrap lp-sec" data-reveal>
          <span className="lp-chip">One call, everything in it</span>
          <div className="lp-split lp-chan" onMouseEnter={() => setTabPaused(true)} onMouseLeave={() => setTabPaused(false)}>
            <div className="lp-split-copy">
              <h2 className="lp-h2">One engine.<br />Any SaaS product.</h2>
              <p className="lp-sub">Everything product-specific lives in a pack: docs, guides, tests and people. The call works the same for every product.</p>
              <div className="lp-chan-tabs" role="tablist">
                {CHANNELS.map((c, i) => (
                  <button key={c.key} role="tab" aria-selected={tab === i} className={tab === i ? "on" : ""}
                          onClick={() => { setTab(i); setTabPaused(true); }}>{c.key}</button>
                ))}
              </div>
              <p className="lp-chan-text">{CHANNELS[tab].text}</p>
            </div>
            <div className="lp-chan-art" aria-hidden="true"><ChannelArt i={tab} /></div>
          </div>
        </section>

        {/* numbers */}
        <section id="results" className="lp-sec" data-reveal>
          <div className="lp-wrap">
            <span className="lp-chip">See what's possible</span>
            <div className="lp-head-row">
              <div>
                <h2 className="lp-h2">Fast where it matters.</h2>
                <p className="lp-sub">Measured on our own calls, on real products like the Agora Console.</p>
              </div>
              <a className="lp-pill lp-soft" href="#login">Try it yourself</a>
            </div>
          </div>
          <div className="lp-rail" ref={rail}>
            {STATS.map((s) => (
              <div key={s.n + s.l} className={`lp-stat c-${s.c}`}>
                <span className="lp-stat-tag"><Icon name="sparkle" size={14} /> ImplementAI</span>
                <div><b>{s.n}</b><span>{s.l}</span></div>
              </div>
            ))}
          </div>
          <div className="lp-wrap lp-rail-nav">
            <button aria-label="Previous" onClick={() => slide(-1)}><span className="lp-rot">→</span></button>
            <button aria-label="Next" onClick={() => slide(1)}>→</button>
          </div>
        </section>

        {/* offer / don't */}
        <section id="scope" className="lp-wrap lp-sec" data-reveal>
          <span className="lp-chip">What you get</span>
          <h2 className="lp-h2">Clear about what it does,<br />and what it doesn't.</h2>
          <div className="lp-scope">
            <div className="lp-card">
              <h3><span className="lp-badge ok"><Icon name="check" size={16} /></span>What we offer</h3>
              <ul>{OFFER.map((o) => <li key={o}><Icon name="check" size={16} />{o}</li>)}</ul>
            </div>
            <div className="lp-card lp-card-muted">
              <h3><span className="lp-badge no"><Icon name="close" size={16} /></span>What we don't do</h3>
              <ul className="lp-no">{NOT_OFFER.map(([t, d]) => <li key={t}><Icon name="close" size={16} /><div><b>{t}</b>{d}</div></li>)}</ul>
            </div>
          </div>
        </section>

        {/* sign in */}
        <section id="login" className="lp-wrap lp-sec lp-login" data-reveal>
          <div className="lp-login-copy">
            <span className="lp-chip">Get started</span>
            <h2 className="lp-h2">Your first call<br />in a few minutes.</h2>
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
              : <SignInCard key={signup?.n || 0} autoFocus={!!signup} initialMode={signup ? "up" : "in"}
                            initialUsername={signup?.name || ""} />}
          </div>
        </section>

        <section className="lp-cta" data-reveal>
          <div className="lp-cta-glow" aria-hidden="true" />
          <h2>The AI implementation engineer<br />for every customer.</h2>
          <a className="lp-pill lp-dark lp-pill-lg" href="#login">Start a call</a>
        </section>
      </main>

      <footer className="lp-foot">
        <div className="lp-wrap lp-foot-in">
          <div className="lp-foot-brand"><ObLogo /><p>Live calls that see the screen and guide every customer, one click at a time.</p></div>
          <div className="lp-foot-col"><b>Product</b><a href="#how">How it works</a><a href="#channels">Voice, screen, specialist</a><a href="#scope">What you get</a><a href="#login">Sign in</a></div>
          <div className="lp-foot-col"><b>Built with</b><span>Agora Conversational AI</span><span>Murf voices</span><span>Claude</span></div>
        </div>
        <div className="lp-wrap lp-foot-copy">© {new Date().getFullYear()} ImplementAI. All rights reserved.</div>
      </footer>
    </div>
  );
}

/** Hero picture: the customer's shared screen with the red pointer, the call tiles and the AI's line. */
function HeroScene() {
  return (
    <div className="lp-scene" aria-hidden="true">
      <div className="lp-win">
        <div className="lp-win-bar"><i /><i /><i /><span>console.yourapp.com/agents</span></div>
        <div className="lp-win-body">
          <div className="lp-win-side"><b /><b /><b className="on" /><b /><b /></div>
          <div className="lp-win-main">
            <div className="lp-win-head"><span className="lp-sk w90 dark" />
              <span className="lp-target">Create Agent<span className="lp-ring" /><span className="lp-tag">Click here</span></span>
            </div>
            <span className="lp-sk row" /><span className="lp-sk row" /><span className="lp-sk row w60" />
          </div>
        </div>
      </div>
      <div className="lp-float lp-caption">
        <span className="lp-ai"><Icon name="sparkle" size={14} /></span>
        <div><b>ImplementAI</b><span>Great, you're on Agents. Now click Create Agent, top right.</span></div>
        <span className="lp-wave"><i /><i /><i /><i /></span>
      </div>
      <div className="lp-float lp-joined"><span className="lp-av">P</span><div><b>Priya joined</b><span>Specialist · on the call</span></div></div>
      <div className="lp-float lp-lang"><Icon name="language" size={14} /> Hindi · हिन्दी</div>
    </div>
  );
}

function TimeArt({ kind }: { kind: string }) {
  if (kind === "ticket") return (
    <div className="lp-ta lp-ta-ticket">
      <div className="lp-bubble">Hi, our invoices aren't reaching customers</div>
      <div className="lp-ta-card"><b>Ticket read</b><span>Problem: invoice emails</span><span>Docs and repo: searched</span></div>
    </div>
  );
  if (kind === "screen") return (
    <div className="lp-ta lp-ta-screen">
      <div className="lp-mini"><span className="lp-sk w60 dark" /><span className="lp-sk row" /><span className="lp-sk row" /></div>
      <div className="lp-ta-card small"><b>On page</b><span>Settings › Email</span></div>
    </div>
  );
  if (kind === "point") return (
    <div className="lp-ta lp-ta-point">
      <div className="lp-mini"><span className="lp-sk w60 dark" /><span className="lp-mini-btn">Save<span className="lp-ring" /></span></div>
      <div className="lp-bubble alt">Press Save, bottom right.</div>
    </div>
  );
  return (
    <div className="lp-ta lp-ta-person">
      <div className="lp-phone"><div className="lp-phone-screen"><span className="lp-sk row" /><span className="lp-tap" /><span className="lp-sk row w60" /></div></div>
      <div className="lp-ta-card small"><b>Specialist called</b><span>Joined the same call</span></div>
    </div>
  );
}

function ChannelArt({ i }: { i: number }) {
  return (
    <div className={`lp-chan-card k${i}`} key={i}>
      {i === 0 && <div className="lp-chat">
        <span className="me">Where do I change the voice?</span>
        <span className="ai">Open the TTS panel, then pick a Hindi voice.</span>
        <span className="me">Ok, done</span>
        <span className="ai">Perfect. Now press Publish.</span>
      </div>}
      {i === 1 && <div className="lp-mini big">
        <span className="lp-sk w60 dark" /><span className="lp-sk row" />
        <span className="lp-mini-btn">Publish<span className="lp-ring" /><span className="lp-tag">Click here</span></span>
        <span className="lp-sk row w60" />
      </div>}
      {i === 2 && <div className="lp-phone big"><div className="lp-phone-screen">
        <span className="lp-sk w60 dark" /><span className="lp-sk row" /><span className="lp-tap" /><span className="lp-sk row" />
        <span className="lp-phone-bar">Join · Mute · Hand back to AI</span>
      </div></div>}
    </div>
  );
}
