# ImplementAI: the AI implementation engineer

A customer opens a meeting link and shares their screen. The AI watches the screen (OCR + vision) and guides
them by voice (Agora Conversational AI + Murf Falcon). It proves the fix with a real test on the product. If
it gets stuck, it asks an expert on Slack, Teams, or email, or it brings a human into the same call with a
Jira ticket. One engine works for any SaaS: everything product-specific is a **pack** (docs, guides, tests, people).

## Run it

```bash
cp .env.example .env              # fill in keys (never commit .env)
./scripts/dev.sh                  # MongoDB (Docker) + tunnel + backend :8000 + frontend :5173
```

Or start each part yourself:

```bash
docker compose up -d                                   # MongoDB
./scripts/tunnel.sh                                    # public URL for Agora -> writes PUBLIC_BASE_URL; keep it running
cd backend && .venv/bin/uvicorn app.main:app --port 8000 --reload --reload-dir app
cd frontend && npx vite
```

First-time setup:

```bash
cd backend && python3.11 -m venv .venv && .venv/bin/pip install -r requirements.txt
cd frontend && npm install
```

## Demo script (fix story)

1. Open http://localhost:5173 and click **Reset demo**.
2. Choose product InvoiceFlow, topic "Invoices are not being delivered", then **Create meeting link**.
3. Open the **Product to share** link (InvoiceFlow, account `acme`) in its own tab.
4. Open the **Customer meeting** link, **Join the call**, then **Share screen** and pick the InvoiceFlow tab.
5. Follow the voice. The sender email has a planted typo (`acme-invoces.com`). The AI reads it with OCR, guides
   the fix, says "wait, I'll test it", and sends a real test invoice. If the test passes, the report appears.
6. Specialist view: open `/agent/<id>` in another browser and join. It shows the live screen, the transcript,
   and the steps.

## Onboarding: the link you send people

`/login`, then `/onboarding`. Anyone who opens the public link (not localhost and no team key) lands on the sign-in page.

- **Sign in:** just a username and a password, or create an account with the same two fields. Test account:
  **`demo` / `demo1234`** (shown on the page, with a "Use test account" button). Every sign-in to the test account gets
  a fresh workspace, so two people trying the link never see each other's ticket.
- **Five steps:** Product (Agora Console, InvoiceFlow, Murf, or "Add your own SaaS"), Docs (PDF/Markdown/text upload or
  pasted text, into the product's knowledge base the AI searches), Connect (a GitHub repo, checked live; the AI's code
  search in their calls uses it. Their own Jira, Sentry, Grafana and Microsoft Teams: each is checked against the tool's
  real API before it's saved, tokens are encrypted and never sent back, addresses must be the tool's own cloud; their
  calls use them, and without them a call goes on as before; code: `backend/app/integrations/connections.py`), Ticket (read
  before the call), Sessions.
- **Sessions:** each section is its own meeting. **Product demo** (Agora Outbound Campaigns) or **Solve my ticket**.
  "Your meeting is ready" says what to open and share, then **Join meeting** opens the meeting's "Ready to join?" lobby
  and the call goes on as usual. The list shows each session's state (Ready, In progress, Ended, Completed) to rejoin
  or read the report; "Back to onboarding" is on the meeting's "You left" screen.
- **Public link safety:** a signed-in visitor reaches only the onboarding, their own calls and what the meeting page
  reads; the admin, other customers' calls, demo reset, on-call and teach mode still need the team key.
  Code: `backend/app/accounts.py`, `frontend/src/pages/Login.tsx`, `frontend/src/pages/Onboarding.tsx`.

Share it: `scripts/tunnel_frontend.sh` prints the public link (FRONTEND_PUBLIC_URL); send that link.
Both tunnel scripts keep their tunnel up: when the Mac's network drops long enough for Cloudflare to delete the address,
they start a new tunnel and write the new URL to .env, and the backend uses it without a restart (`scripts/tunnel_keep.sh`).
A new app link means phones need the new On-call link (Admin, or `/api/oncall/link`).

## Stage demo: the Hindi voice bot (Agora + Murf)

The main stage story, written up in [DEMO.md](DEMO.md) (script, checklist, reset, Q&A). PizzaCo's Hindi voice bot is
a real Agora Agent Studio agent with hidden setup problems across Agora and Murf: English ears (ASR), an American-only
Murf voice (`en-US-matthew`), and a locale Murf won't complain about. The AI knows the problem and its fix from its
first word, says at once which tab the customer is on (packs list their apps; steps say which app), fixes each layer on
the real Agora Console and Murf voice library (catching the Gen2-vs-FALCON trap and a wrong locale with Murf's live
voice catalog), then checks it: Agora starts the published bot in a private test channel (it never joins the meeting).
Set `CUSTOMER_BOT_PIPELINE_ID` in `.env` (Agent Studio, Code tab). Code: `app/session/apps.py`,
`app/agora/connector.py`, `app/agora/customer_bot.py`, `app/integrations/murf.py`.

## Product demos: the AI shows a client or a new joiner how a feature works

A category of its own (guide type `demo`), with its own card on the home page: **Product demo**. Pick the demo, type
the viewer's first name, **Create demo link**, open it, join and share the product tab. The first demo is **Agora
Outbound Campaigns** (about 4 minutes, 10 steps on the real Agora Console, labels read from the live console):
open Outbound Campaigns, the campaign list, Create Outbound Campaign, the name, the AI agent, the caller ID, Launch
Timing, Transfer to Human and its criteria, Call Analysis, and the contact list CSV.

- **Teaches, then one action.** Each step starts with what it is and a real example, said once ("Phone number is the
  caller ID people see. It comes from Phone Numbers, through your SIP trunk."), then one action ("Choose one in the
  Phone number box."). Only the action is repeated (after a question, a wrong click).
- **Moves on the moment it's done**, without "done": a click, typing, the address, words that appear ("Create
  Campaign" once Launch immediately is on) or a placeholder that goes ("Select deployed agent" once an agent is chosen;
  the extension doesn't report choices in dropdowns).
- **Questions any time:** answered in one or two sentences with an example, from the demo's knowledge (every field
  and default of the form, the results page, what's needed first), then back to the current action.
- **Safe on a real account:** it never asks them to Schedule, Create or Save; it ends at Download template.

Write a new demo in `backend/app/packs/seed/content.py` (`DEMO_OUTBOUND` is the model: `intro`, `knowledge`, `avoid`,
steps with `explain`). Demos are refreshed from that file at every backend start, without touching learned guides.

Other stories:
- **Setup:** "First-time setup" on account `newco`.
- **Feature tour:** "New feature tour: Recurring invoices".
- **Screen-only real products:** the Agora Console and Murf AI packs.

## Guides like a person watching your screen: watch, check, guide

The customer is treated as a first-time user: the AI leads, they barely talk, and they never have to say "done".

- **It notices what they do.** The extension (0.9.0) reports every tab opened, closed or switched to, every click,
  typing (once they pause; secrets never sent), choices, popups, and whether their hand is on the mouse or keyboard
  (`session/actions.py`). Every instruction has something to watch for (`session/expect.py`: a click, a tab, an
  address, words on screen, typing); a match is checked locally in under a millisecond and answered at once ("Yes,
  that's it!" from an instant Murf clip, then the next step).
- **It checks when they pause.** Hand off the mouse and keyboard for 1 s (2 s after typing; never while a button is
  held or the page is still changing) after doing something: the AI compares the screen now with the screen when it
  gave the instruction (screen memory, below) and says what's next or exactly what's missing: "Hindi is set. Close
  that panel." (live, real Claude, ~3 s). Mouse moving around for 2.5 s without clicking: "Looking for it?" + shown.
  While their hand is busy it watches quietly (no nudges).
- **Conversation first, pictures when needed.** In the normal flow nothing is drawn. The pointer (arrow, red circle,
  label; a red tab in the tab strip) appears when they say they don't understand or "dikha ke batao / show me",
  ask where, click the wrong thing, look around, or get stuck (help ladder: 10 s "Let me show you", 20 s simpler
  words, 35 s a close look). `POINTER_ALWAYS=true` draws every instruction.
- **Popups.** A popup that opens with the awaited button in it: "In the box that opened, click 'Re-Publish Agent'.",
  and the pointer moves into the popup. The pointer never stays on something a popup covers: it uses Playwright's
  hit test (the element under the point must be the target or inside it), prefers the open dialog, waits until the
  target stops moving (two equal animation frames), and finds it again if the page re-renders.
- **One voice at a time.** Several parts react to the same moment (the guide moving on, the tab checker, the "done"
  matcher, Claude's follow-up, the help ladder). Seen live: two different next steps 4 s apart, four lines in 3 s.
  Now each moment is claimed once (`voice.claim`: guide step > reaction > remark, like LiveKit's speech priorities),
  and a slow Claude follow-up is dropped if anything else spoke meanwhile. Pages on the way to a step no longer get
  "Not that page" (said only if they stay 4 s and nobody is guiding them there).
- **Memory and retrieval (RAG).** The last 2 minutes of actions and the open tabs are in every prompt. Screen memory
  (`session/keyframes.py`) keeps the screen (masked screenshot + exact text) at each moment that matters: an
  instruction, a page or tab change, a popup, a pause, a step done; deduplicated on text (like screenpipe), kept a day.
  Looking back ("where was it before?", the `recall_screen` tool) is keyword + meaning search (EmbeddingGemma, ~15 ms)
  fused by rank and weighted to recent moments, no model call. Every question also gets the help-doc passages that
  clearly match it (meaning search, ~20 ms), so the answer is grounded without a search round trip. The specialist
  view shows the screen memory as a filmstrip.
- **Thinks first.** A problem with no guide: Claude works out the whole fix once in the background (thinking on, with
  the matching docs; ~8 s, live) and the call follows that plan like a guide (`agents/plan.py`): steps panel, waiting
  for each step, pause checks, prepared lines.
- **Ticket first:** paste the customer's ticket or email when making the meeting; the AI opens with it and asks "Is
  that the problem?" ("haan" starts the fix at once).
- **Under a second where it's ours:** action -> next line ~0.05 s (prepared lines played by the meeting page);
  speech -> first words at once ("जी।"), the answer ~1.1 s (Claude without thinking, each sentence checked so no plan
  talk is spoken). Agora's own listening (~0.8 s) and network (~0.25-0.45 s) come on top; see "Where the time goes" in
  the specialist view (Agora's per-turn metrics).

Settings: `POINTER_ALWAYS` (false), `INSTANT_CLIPS`, `INSTANT_FILLER`, `CLAUDE_THINKING` (false), `AUTO_PLAN` (true),
`MURF_RATE` (-5), `AGORA_GEOFENCE` (off). Reload the extension (0.9.0) in `chrome://extensions`.

## Help before the ticket: the AI notices you're stuck

The extension (`extension/assist.js`) watches pages of products that have a pack, only while no call is open, and
offers help the way a person looking over your shoulder would. A small card says "Stuck? I can help." (in Hindi on a
Hindi browser) when it sees one of these:
- **The same button clicked 3 times in 20 s and nothing on the page changes** (or it's greyed out).
- **An error message right after you do something, twice in 3 minutes.** It quotes the page's own error.
- **Going in circles:** back on pages you've already seen 3 times in 2 minutes.

Nothing leaves the browser until the customer clicks **Yes, help me**. That opens a meeting
(`GET /api/assist/start`, `session/assist.py`) made the same way as "Create meeting link". What was seen becomes the
ticket, so the fix guide is picked before the call. The AI opens with facts, not a guess: "Hi! I'm the InvoiceFlow AI
support engineer. I noticed the error "Invoice failed: Sender domain acme-invoces.com is not verified" came up 2 times
when you clicked "Create and send", so I came to help. Is that the problem?" "Haan" starts the fix. **No thanks**
keeps it quiet on that site for 10 minutes; the card never shows while a meeting tab is open. The extension learns
which sites have a pack when any ImplementAI page is opened (`/api/assist/sites`). To try it: open the home page once,
then on InvoiceFlow (`/app/invoices`) send an invoice twice. Checked in Chrome for Testing with the unpacked extension.

## Pointing at the screen (no changes to the SaaS product)

- **Pointer on the real page:** our Chrome extension in `extension/` (load it unpacked from `chrome://extensions`). It
  draws every instruction (see above) on any website. When the customer asks "where is it?", it points again about
  0.3 s after they stop speaking.
- **No-install fallback:** the **📌 Keep steps on top** button opens a floating always-on-top window
  (Chrome Document Picture-in-Picture) with the current step and the circled screenshot.
- The "where is X?" request is understood locally before Claude runs, so the border appears instantly and costs no
  tokens. The AI also remembers what "it" refers to.
- **Agora knowledge pack:** a console map, SIP trunk setup and troubleshooting, and error codes, all taken from Agora's
  docs. There are guided fixes for: inbound calls not arriving, no audio, outbound calls rejected (403), and an agent
  that won't connect.

## The AI learns (agentic, LangGraph)

- **Teach the AI a task (learn-by-watching):** open `/teach`, join the call, share the product tab and do the task
  once while talking. The AI joins as an apprentice: it listens, watches, and asks short questions. The extension
  records every click and typed field, with the screen before and after it. **Finish teaching** starts a LangGraph team:
  Observer (lines up clicks, screens, narration) → Writer (Claude, sees the circled screenshots) → Checker (no AI:
  checks every step against the real screen text) ⇄ Fixer (Claude, at most 2 rounds) → Librarian (saves a draft).
  You review it, then **Approve and publish**: it's a live guide, with your screenshots.
- **Learning from past calls:** when a help call ends, a second LangGraph team runs: Analyst (where did they get
  stuck?) → Coach (Claude: lessons) → Reviewer (drops invalid or known lessons) → Librarian → Memory. An expert's
  answer goes into the knowledge base at once (the AI never asks that again); better hints, new mistake checks and
  product facts wait for approval on `/learning`. A perfect call skips the Coach and spends no tokens.
- **Memory:** returning customers are greeted back in their language, and the AI knows how their last call ended.
- **Any language, switched mid-call:** 17 languages (Hindi, Arabic, Tamil, Telugu, Marathi, Kannada, Bengali,
  Spanish, French, German, Italian, Portuguese, Japanese, Korean, Chinese, English). Pick one in the meeting, or
  just say "can you speak Hindi?". Agora can't change the recognizer or voice of a running agent, so the agent
  re-joins with the new Agora ASR language and Murf Falcon voice in about 2 s; state is in MongoDB, so it carries
  on from the same step. Murf's Samar voice speaks English, Hindi, Arabic, Tamil, Telugu, Marathi and Kannada, so
  the voice stays the same person across those.
- Both teams are drawn live in the UI (`agent_run` WebSocket events): you watch each agent light up.

## Phone escalation: Agora's agent phones the specialist

When the AI can't solve an issue and calls a human in, **Agora's Conversational AI agent places a phone call** to the
specialist, using the Agora Platform API with a telephony transport. It speaks in the Murf Falcon voice: "I'm on a live
call with Dana and couldn't solve their issue… I've sent you the details… could you join within 5 minutes?" The
specialist answers by voice ("yes, 2 minutes"). Our phone brain (Claude) understands the answer and tells the customer
in the meeting. Twilio is only the carrier (an Elastic SIP Trunk). It does not place the call.

Setup: put `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `AGORA_CUSTOMER_ID`, `AGORA_CUSTOMER_SECRET` (Agora Console >
username > RESTful API Keys) and `ESCALATION_PHONE` in `.env`, then run `backend/.venv/bin/python scripts/setup_phone.py`.
It builds the trunk, imports the number into Agora, and writes the rest into `.env`. Restart the backend and click
**📞 Test phone call** in the specialist view. Calls to India must come from a non-Indian number (Twilio's India rules).

## Eyes, voice and root-cause search

- **Fast, exact eyes, three layers:**
  1. **Reading the page itself:** the Chrome extension sends the product page's real text, with positions and
     states (greyed-out buttons, switches, field values, headings, red text, what's above or below the fold),
     ~120 ms after any change. It's used only after the shared screen confirms it's the same page. Click → AI knows:
     **~200 ms**, exact.
  2. **Apple Vision OCR on macOS** (`backend/bin/macocr`, built by `scripts/build_macocr.sh`; `dev.sh` builds it):
     **159 ms median / 192 ms p90** per screen, exact words ("Workspace settings").
  3. **RapidOCR** fallback anywhere else: ~360 ms, words sometimes glued. `OCR_ENGINE=auto|apple|rapid`.
  The browser checks the shared screen every 400 ms and uploads only real changes. The Agent view shows the live
  figure and which layer is in use. (Agora's server-side frame options were checked and are slower or Linux-only.)
- **Privacy:** API keys, tokens, card numbers (Luhn), PAN/Aadhaar/IBAN and the value next to Password / Secret /
  Token / API key are blurred in the image and replaced by `[hidden]` before the frame is stored or seen by
  Claude, the specialist, reports or Jira (`vision/redact.py`).
- **Proactive observer** (`session/observer.py`), at "natural" chattiness (≤1 remark per 6 s, never over anyone):
  - spots errors ("I can see an error saying the sender domain isn't verified. Let's fix that first.")
  - narrates page changes, catches the wrong page, asks to scroll when the button is below the fold
  - skips steps already done, compares screen values with the real account
  - offers a tour when a "New" badge appears, nudges a lost customer, and asks Claude to look closely when stuck
- **Root-cause search before asking anyone** (`agents/investigate.py`): past solved cases, Jira tickets with comments,
  Sentry errors and Grafana Loki logs for the account, all searched in parallel. A Claude analyst decides. If it's
  found, the AI tells the customer and guides them; if not, Slack → phone after a minute → a human. After every
  resolved call, a Case writer stores how it was solved.
- **Meaning-based search, any language** (`app/vectors.py`): help docs and past cases are found by what the question
  means, not only its words ("my customers never get the bills I send" → the Email delivery page), in Hindi, Marathi,
  Tamil, Bengali and more. A local model (EmbeddingGemma, no API key) runs on the machine in **~15 ms per question**.
  On the seed docs it put the right page first for **28 of 28** test questions; keyword search alone managed 12 of 20
  English and 0 of 8 Indian-language ones. Exact words (error codes, IDs) still count. `SEARCH_EMBEDDINGS=false` →
  keyword only.
- **A face for the AI** (`agora/avatar.py`): with a Protoface key, a realistic avatar joins the Agora call and speaks the
  AI's words, lip-synced, as its own video tile. It uses Agora's built-in avatar support (`avatar: {vendor: "generic"}`
  in the join request): Agora sends the AI's Murf voice to Protoface, and Protoface publishes video and voice in our
  channel. No extra media server. Before each call it checks Protoface's credits; no credits or Protoface down means
  voice-only. If the face's session ends mid-call (Free plan: 2 minutes), the AI re-joins voice-only and carries on.
- **Interruptions that feel human** (measured on real Agora calls, fake mic with a TV, typing, a fan and coughs):
  - The customer starts talking → the meeting page turns the AI down in **~100-130 ms**; Agora stops it ~0.8-1.2 s later.
  - **Agora's speaker lock (SAL)** locks onto the customer's voice: the TV, typing and fan no longer stop the AI or get
    transcribed as the customer (before: the TV cut the AI off in 1.2 s and the AI answered it).
  - The page counts sound as the customer only if most 20 ms slices are well above the room's noise and about as loud
    as their own voice, so a TV doesn't turn the AI down.
  - If a noise still cuts the AI off and nobody speaks: "Sorry, as I was saying: …". If the customer spoke but nothing
    was recognised: "Sorry, I didn't catch that." If a background voice gets through with no voice on the customer's
    mic: "Sorry, was that for me?", then silence → "Anyway, as I was saying: …" (`session/resume.py`).
- **Stops the moment you do it, like a person watching your screen:** if the customer does the step while the AI is
  still explaining it (the screen shows it done, or they click), the meeting page mutes the AI at once, Agora's
  interrupt API stops the line, and the AI reacts: "Oh, you're already there. Great. Now, click the Email tab."
  Measured on real Agora calls (headless Chrome as the customer): silent **9-39 ms after a click** (extension) or
  **~340 ms after a screen change** (OCR), next line **1.0-1.3 s** after the action; nothing of the old line was heard
  and nothing of the new one was cut, in 6 of 6 actions with the final code. A deliberate stop is never "resumed".
  Typos are pointed out only once the customer stops typing (no "it ends in dot co" while they type the m).
- **Talks like an engineer, not a command line:** replies are 2-4 short sentences: what it sees, ONE step, and why it
  matters or what comes next. Questions get a real answer, a found cause is explained in plain words, the test is
  narrated ("I'm sending a real test invoice…"), and the call ends with a recap. Each guide step can carry a **why**
  (admin form and teach mode). While waiting for an expert it keeps the customer company (at 20 s and 40 s). After a
  tool call it never repeats what it already said.
- **Feature tours follow the screen:** the tour step matches the page the customer is on, and each step says why it
  matters. Teach mode's apprentice asks what each screen is for.

## What works without which key

| Missing | What happens |
|---|---|
| `ANTHROPIC_API_KEY` | Scripted brain: it follows the guide steps using OCR and the state machine. No free-form answers. |
| `PUBLIC_BASE_URL` | No voice agent (Agora can't reach the LLM). The typed chat box still works. |
| Jira / Sentry / Grafana / Slack / Teams / Gmail / GitHub | The integration shows "not connected". Tickets are saved locally (`LOCAL-…`). Expert questions are answered at `/expert/<id>`. |

## Tests

```bash
cd backend && .venv/bin/pytest -q
backend/.venv/bin/python scripts/fake_agora.py <session_id> "my invoices are not delivered"   # brain without a call
```

## Layout

- `backend/app/llm/`: Agora-facing endpoint (OpenAI-style SSE, the format Agora sends), brain (Claude Haiku 5.5 tool loop + scripted fallback), prompt, tools
- `backend/app/session/`: state machine (MongoDB), watcher (screen-share nags, typo catching, auto-advance), escalation, voice
- `backend/app/vision/ocr.py`: RapidOCR (offline), frame store, circle-on-screenshot
- `backend/app/agora/`: token (official AccessToken2 code, vendored), join / leave / speak
- `backend/app/integrations/`: Jira, Slack, Gmail, Teams, GitHub (read-only)
- `backend/app/packs/`: pack CRUD, doc upload and search, seed packs (InvoiceFlow, Agora Console, Murf)
- `backend/app/invoiceflow/`: the fake SaaS (planted bug + real tests)
- `backend/app/agents/`: LangGraph teams: `learn.py` (demo → guide), `reflect.py` (call → lessons + memory), `progress.py` (live node status)
- `backend/app/learn/`: teach-mode recorder (clicks + before/after screens) and the teach / learning API
- `backend/app/i18n.py`, `backend/app/session/language.py`: languages, Murf voices, mid-call switching
- `frontend/src/pages/`: Home, Meet (customer), Agent (specialist), Expert, Admin (4-step onboarding), InvoiceFlow

**Token saving:** Claude Haiku 5.5 at low effort, 2-4 sentence replies, the last 6 messages, the screenshot only when the screen changed (OCR text otherwise, about 1000px wide), and a cached system prompt and tools. Per-session token counts show in the specialist view.

Security: the public tunnel only serves `/llm/*`, and each session's LLM URL needs its own secret.
