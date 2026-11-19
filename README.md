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
./scripts/tunnel.sh                                    # public URL for Agora -> writes PUBLIC_BASE_URL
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

## Stage demo: the Hindi voice bot (Agora + Murf)

The main stage story, written up in [DEMO.md](DEMO.md) (script, checklist, reset, Q&A). PizzaCo's Hindi voice bot is
a real Agora Agent Studio agent with hidden setup problems across Agora and Murf: English ears (ASR), an American-only
Murf voice (`en-US-matthew`), and a locale Murf won't complain about. The AI knows the problem and its fix from its
first word, says at once which tab the customer is on (packs list their apps; steps say which app), fixes each layer on
the real Agora Console and Murf voice library (catching the Gen2-vs-FALCON trap and a wrong locale with Murf's live
voice catalog), then checks it: Agora starts the published bot in a private test channel (it never joins the meeting).
Set `CUSTOMER_BOT_PIPELINE_ID` in `.env` (Agent Studio, Code tab). Code: `app/session/apps.py`,
`app/agora/connector.py`, `app/agora/customer_bot.py`, `app/integrations/murf.py`.

Other stories:
- **Setup:** "First-time setup" on account `newco`.
- **Feature tour:** "New feature tour: Recurring invoices".
- **Screen-only real products:** the Agora Console and Murf AI packs.

## Guides like a person watching your screen: say it, show it, watch for it

The customer is treated as a first-time user who has never used a computer: the AI leads, they barely talk.

- **They never have to say "done".** Every instruction comes with what to watch for (`session/expect.py`): a click on a
  button, a tab closed or switched to, a new page address, words that appear, typing in a field. The extension reports
  every action (`session/actions.py`); the match is checked locally in under a millisecond, with no model. When it
  matches, the page shows a green tick, an instant Murf clip says "Yes, that's it!" and the next instruction follows
  (prepared by the AI, the guide's next step, or Claude). Claude sets this with the `instruct` tool on every instruction;
  if it forgets, a small structured call works it out from its words. Guide steps set it automatically.
- **Every instruction is drawn on the real page,** not only on request: the page dims around the target, a red circle
  pulses on it, a big arrow bounces towards it, and a label says "Click here" / "यहाँ क्लिक कीजिए" with "Step 2 of 6".
  A tab to go to (or close) turns into a **red, blinking tab group** in Chrome's tab strip ("👉 CLICK THIS TAB" /
  "✕ CLOSE THIS TAB"), its title flashes, and an arrow at the top of the page points up at it.
- **Wrong click:** a red cross where they clicked, "Oops, not that one", and the pointer jumps back to the right one.
  **Mouse resting on the right button:** "Yes, that one. Click it."
- **Stuck:** more help, step by step: a bigger arrow (8 s), "Do you see the red circle? Just click right there." (16 s),
  simpler words (28 s), then Claude looks at what's blocking them (45 s). "Ruko / wait" pauses it.
- **Memory:** what the customer did (tabs, clicks, typing with secrets masked, dropdowns, popups) is a short timeline in
  every prompt, with the open tabs (like Claude in Chrome's tab context): "12 s ago: closed the tab 'Agent Analytics'".
  Kept for a day in MongoDB (`actions`), shown in the specialist view ("🧠 What the AI knows the customer did").
- **Ticket first:** paste the customer's ticket or email when making the meeting. It's read before the call (summary +
  the guide that fixes it, ~3.5 s), and the AI opens with: "Hi Priya! I'm the Agora Console AI support engineer, here to
  fix this with you. We got your ticket: your Hindi pizza-ordering bot has an American accent... Is that the problem?"
  "Haan" starts the fix at once (no model); anything else, Claude works out the real problem.
- **The short things new users say,** understood instantly without the model (English, Hinglish, Hindi script):
  "ruko / ek minute" → "Sure, take your time.", "samajh nahi aaya" → simpler words + bigger pointer, "kahan hai /
  dikh nahi raha" → points at it, "ho gaya" → checked against the tabs/screen ("Not quite yet..." if it isn't).
- **Under a second** (measured 2026-11-19):
  - **Action → next line: ~0.05 s to the meeting page** (was ~1.0-1.3 s through Agora). While the customer works on a
    step, the lines the AI will most likely say next ("Correct! <next step>", "Oops, not that one. <step>", "That's
    Murf. Go to the Agora Console tab.", the AI's own prepared `then_say`) are translated and made with Murf in its voice
    (`expect.warm_next`, `clips.warm`: ready in ~6 s English / ~9 s Hindi, one Murf request at a time). When the moment
    comes, the meeting page plays them itself; anything not prepared goes through Agora as before. The customer
    talking over one stops it at once (the page keeps listening on a copy of the mic while a clip plays).
  - **Customer speaks → first words: ~0.003 s after their turn reaches us** ("Okay." / "जी।", spoken by Agora at once),
    the answer at **~1.1 s** (was ~2.1 s+): Claude answers without thinking first (first words 0.66 s vs 2.1 s, 5
    questions each), every sentence is checked before it's spoken so no plan talk ("Current step 1: ...") is ever heard,
    Hindi stays in Devanagari, and an instruction plus `instruct` ends the turn (no second model round).
  - Fixed lines ("kahan hai" → "ठीक है, ये देखिए, लाल गोले में।") come from a table, never a translation call.
  - Agora still needs its own time to hear the end of a sentence (500 ms of silence in Hindi, Agora's semantic
    end-of-speech in English) and to recognise it; that part isn't ours to cut.
- **The AI leads:** quiet for 5 s after its last line → it carries on (the step again, or Claude's next move; at most
  twice without a response). Waiting for an instruction: bigger arrow at 4 s, "see the red circle?" at 10 s, simpler
  words at 20 s, a close look at 35 s (counted from when it stopped talking). No answer to "Is that the problem?" →
  "Just say yes or no." Re-opening an old meeting link restarts a finished call (it used to stay silent).
- Hindi end-of-turn silence 700 → 500 ms; Murf a little slower (`MURF_RATE=-5`) for first-time users. The share
  picker opens on "Window" (all tabs stay visible). `CLAUDE_THINKING=true` / `INSTANT_FILLER=false` undo those two.

Settings: `POINTER_ALWAYS=false` brings back "border only when asked"; `INSTANT_CLIPS=false` speaks every reaction
through Agora. Extension **0.8.0** is required (reload it in `chrome://extensions`; it asks for the tab-groups permission).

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
