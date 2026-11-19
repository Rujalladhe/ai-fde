# Handoff: AI Implementation Engineer (hackathon prototype)

Read this before doing anything in this project. It carries the plan and the decisions from an earlier
planning conversation with Rujal (2026-11-18), so you don't have to ask them again.

---

## 1. How to work with Rujal

- **Explain in plain, simple English.** Start every reply with a short non-technical summary.
  Rujal is the builder, but every explanation must still be easy to follow.
- **Recommend, don't list options.** For every question, give your own recommended answer and one line on why.
- **Truth over confidence.** Say only what you checked in this session. Mark anything unchecked as
  "not checked". "Let me check" beats a guess.
- **Never paste API keys into chat.** Rujal will provide a GPT key; it goes in a local `.env`
  file that is ignored by git, never in code or chat.
- **Never push to any remote without Rujal's explicit permission.**
- **One builder, 2 days, prototype.** Scope is the main risk. Protect the main demo above everything else.

---

## 2. The idea in one paragraph

An **AI implementation engineer for any B2B SaaS company**. The company's admin signs up and
uploads its help documents, step-by-step guides, and screenshots, then connects Jira and (optionally)
its API, database, and GitHub. When one of that company's **non-technical** customers needs help
(first-time setup or fixing a problem), the customer opens a meeting link. The AI joins, asks
them to share their screen, **watches the screen, and guides them by voice, step by step**
("go to the Dashboard", "open Settings", "I think you typed the wrong address there"). The customer
does the clicking. When the steps are done, the AI says "wait, I'll test it" and runs a real test
through the product's API or database. If the issue persists, the AI **creates a Jira ticket assigned
to the right person** and **brings a human from the company into the same meeting**. At the end the
customer gets a short report.

The "works for every SaaS" part comes from the **product pack**: the AI engine is general, and
everything product-specific (docs, guides, test checks, people) is data the admin uploads.

---

## 3. Hackathon rules (must be visible in the demo)

- **Agora Conversational AI** handles the real-time voice conversation (Agora RTC is the call).
- **Murf AI Falcon TTS** is the AI's voice.
- **Agentic AI that calls tools and APIs to take real actions.**

Rujal's words: "use Agora and Murf only, no other tools". Our reading, **not yet confirmed by Rujal**:
no other meeting or voice tools. A GPT model is still needed as the brain, and Jira is still used for tickets.

---

## 4. Decisions made (RESOLVED)

| # | Decision | Why |
|---|---|---|
| 1 | **Own meeting room built on Agora, not Google Meet** | Google's Meet Media API only receives audio (early-access, allowlisted); making an AI speak in Meet needs a paid bot service plus a Meet → bot → Agora → bot → Meet chain. The hackathon wants Agora to be the core. Google Meet is a "coming next" slide only. |
| 2 | **The customer shares their screen; the AI watches and guides by voice; it never clicks for them** | The customer is non-technical, and this is safer and simpler to build. |
| 3 | **Stack: Python backend, React frontend** | Rujal's choice. |
| 4 | **Brain: a GPT model that can read images** (Rujal provides the key) | Agora's own vision example uses a GPT model with text and image input. |
| 5 | **Both stories are in scope: first-time setup AND fixing a problem** | Built as **one engine with two step lists**, so the second story costs little. |
| 6 | **Both products are in scope:** (a) a small fake SaaS product we build (e.g. invoice tool or mini CRM, 4–5 screens) and (b) a real product (Agora's dashboard) | (a) gets full power: watch, guide, database/API test, Jira. (b) is **screen-only guidance** (no database, no test); Rujal said screen-only help is fine when access isn't there. |
| 7 | **The AI repeats when the customer doesn't follow an instruction** (for example, doesn't share the screen) | Rujal's requirement. The exact limit is still open, see section 6. |
| 8 | **Timebox: 1 builder, 2 days** | — |

## 5. Taken as accepted (Rujal didn't object; confirm once)

- **Build order and cut line**, cut from the bottom if time runs out:
  1. Fake product, fix-a-problem story, end to end (**must never be at risk**)
  2. First-time-setup story on the same fake product
  3. Human joins the meeting + Jira ticket
  4. Real product (Agora dashboard), screen-only mode
- **When the AI calls a human:** (a) the customer asks for a person, (b) the AI's test fails after the
  fix was tried once, or (c) the AI can't understand the screen or find the answer twice in a row.
  The AI tells the customer "I'm bringing in a specialist, please stay on the call", creates the Jira
  ticket with everything it learned, and alerts the human. **In the prototype the human is Rujal,
  joining from a second browser window.** If nobody joins within about 2 minutes, the AI gives the
  customer the ticket number and says someone will contact them.

## 6. Former open questions: ALL RESOLVED in session 2 (see section 11)

Rujal answered "all yes" to the recommendations below on 2026-11-18.

1. **Repeat limit.** Recommended: 3 tries, each one easier:
   (1) normal instruction, (2) simpler words plus where it is on screen ("the grey gear at the top right"),
   (3) the side panel shows their screenshot with a circle on the button. Then the AI offers a human.
   For screen sharing: up to 3 asks with the reason ("I can only guide you if I can see your screen"),
   then a ticket plus a human. Never guide blind.
2. **What the AI may do on its own.** Recommended: **looking is free** (read settings and records);
   **testing is announced first** ("wait, I'll test it") and test data is marked as test;
   **changing is never done by the AI**, because the customer makes every change.
3. **Admin onboarding form.** Recommended: 4 steps:
   (1) product basics: name, one-line description, logo;
   (2) knowledge: upload help documents (PDF/text);
   (3) guides: for each task or problem, a title, ordered steps, an optional screenshot per step, and
       "how to test it worked";
   (4) people and tools: connect Jira, who gets tickets, who is called into the meeting.
   Sub-question: should the admin type the steps by hand, or should the AI draft them from the documents
   for approval? Recommended: **by hand** for the prototype.
4. **Not yet discussed:** what goes in the Jira ticket and who gets it; what the end report contains and
   who receives it; what the human sees when they join (transcript so far, current step, screenshots);
   GitHub access (optional; likely cut for 2 days).
5. **Assumed, never confirmed:** the customer speaks English; one customer per call; Rujal has Agora,
   Murf, and Jira accounts ready.

---

## 7. Technical facts checked on 2026-11-18 (re-check the docs before building)

- **Murf is a built-in TTS vendor in Agora Conversational AI.** Set the TTS vendor to `murf` with
  Murf's key and voice id; no custom connection needed. (docs.agora.io/en/ai/models/tts/murf)
- **Agora accepts your own LLM** through an OpenAI Chat Completions–style endpoint. It must be
  **publicly reachable** (not localhost), because Agora's cloud calls it.
  (docs.agora.io/en/conversational-ai/develop/custom-llm)
- **Agora has a "speak" REST API** that makes the agent say given text by itself, bypassing the LLM.
  It can interrupt the agent; the human can still interrupt it. It is **not supported in the MLLM
  (realtime model) setup**, so use the normal STT → LLM → TTS pipeline. This is how the AI speaks up on
  its own ("I think you made a mistake"). (docs.agora.io/en/conversational-ai/rest-api/speak)
- **Agora can send images to the agent (beta)**; the connected LLM must accept images. Agora's vision
  recipe forwards **camera** frames. **No Agora doc was found that sends screen-share frames to the LLM.**
  Plan: the React app captures a frame of the shared screen every 1–2 s (or when it changes) and our
  Python backend attaches the latest frame when the LLM is called.
  (docs.agora.io/en/ai/build/send-multimodal-messages, recipes.agora.io/recipes/vision)
- **Agora Web SDK screen sharing in the browser:** standard feature, **not checked this session**.
  Confirm in the Agora Web docs.

## 8. Rough shape (a suggestion for you to plan from, not a final design)

- **React app:** (a) admin onboarding form and pack list, (b) customer meeting page: Agora call, a
  "share screen" button, and a side panel showing the current step, the circled screenshot, and the
  step list, (c) human/agent view: join the same room and see the transcript, current step, and frames.
- **Python backend:** stores product packs; starts and stops the Agora agent; is the custom LLM
  endpoint (GPT with the latest screen frame plus the current step and the pack docs); uses the "speak"
  API for the AI speaking on its own; runs tools.
- **AI tools (the "real actions" for judges):** read the screen, search the pack docs, read the
  customer's real settings (fake product's API/database), run a test, circle a spot on the screenshot,
  create and assign a Jira ticket, call a human into the meeting, write and send the report.
- **Step tracking lives in the backend's state, not in the model's memory.** Which step we're on, how
  many tries, and whether the test passed are stored, so the AI can't lose its place.
- **Demo safety:** a test account with the mistake planted on purpose, so the stage demo is repeatable.
- **Stage line:** "The AI guides with its eyes, double-checks with real data, and proves the fix with a
  real test." Show two different products with the same AI and no code change.

## 9. Tooling note

Rujal wants to use **ECC** (github.com/affaan-m/ECC, MIT) in this project. Install it at **project
scope only** (`npx ecc-universal@2.2.3 setup` → choose "project", lightest hooks), so its hooks don't
touch Rujal's other work repos. Install only from the official sources named in its README.

## 10. Your first move in the new session

1. Restate the plan to Rujal in plain words (5 lines max).
2. Close the open questions in section 6 (with your recommendations), then confirm section 5.
3. Then write the build plan for day 1 and day 2, with a clear cut line. Don't start coding before
   Rujal says go.

## 11. Session 2 decisions (2026-11-18, confirmed by Rujal)

- All section 6 recommendations accepted: 3 tries each easier, then offer a human. Looking is free, testing is
  announced first, the AI never changes anything. 4-step admin form with steps typed by hand. English only,
  one customer per call.
- Tools rule: GPT and Jira are allowed. "Agora and Murf only" means no other voice or meeting tools.
- Jira ticket: problem summary, steps tried, test result, last screenshot, customer name. Assigned to Rujal.
- End report: shown on screen and downloadable (no email sending).
- The human who joins sees the live transcript, the current step and the latest screenshot.
- **Ask-an-expert:** when the AI is unsure, it says "Let me check with my team, one moment", asks the expert
  the admin picked for that topic (one expert per topic, set in the onboarding form; Rujal in the demo),
  and waits up to about 60 seconds. With no answer, it calls a human or creates a ticket.
  Slack first (Rujal creates a free workspace and app). Gmail and Teams only if time is left.
- **GitHub (read-only):** the AI reads the product's code and issues to learn where things are in the
  UI (pages, buttons, settings) and where the real fix lives, so its screen guidance is more exact.
  It never writes code.
- **Feature demo mode ("tour"):** a third guide type next to "setup" and "fix". When a feature ships,
  real users get a live guided walkthrough on their own screen, and the AI answers their questions.
- **Real products in screen-only mode:** the Agora console and the Murf dashboard (helping users set them up).
- Keys: Rujal will provide them. They go in `.env` only, never in chat or code.
- Public URL for Agora to reach the backend: Cloudflare Tunnel (`cloudflared` is already installed).
- Git: commit and push each finished piece to Rujalladhe/implementai only (this replaces the
  "never push" line in section 1).
- Python: use `/opt/homebrew/bin/python3.11` (system python3 is 3.9).

Final build order (cut from the bottom): see PLAN.md.

## 12. Build status (2026-11-18, session 3)

Built and pushed: the full stack (see README.md). MongoDB runs in Docker. OCR (RapidOCR) feeds every frame to the AI.

Verified this session:
- Agora: join (token auth with App ID + certificate, no Customer ID needed), speak, and leave all return 200.
- Murf: the key is valid, and `en-US-matthew` exists for model falcon-2.1.
- OCR reads the planted typo from a real InvoiceFlow screenshot. Circling works.
- 14 backend tests pass: retry levels, screen evidence, test failure → human + ticket, expert answer and timeout, and the full scripted fix story.
- UI pages render in Chrome: home, meet, agent, expert, admin, InvoiceFlow.

NOT checked yet (needs Rujal in a real browser with a mic):
- Hearing the Murf voice.
- Agora calling our /llm endpoint from a live call.
- Screen-share frame capture.

Missing keys: OpenAI (scripted brain until then), Jira, Slack, GitHub token, Gmail app password, Teams webhook.
The Agora Console and Murf pack steps are deliberately general; check them against the live consoles.

## 13. Brain switched to Claude (2026-11-18)

Rujal gave an Anthropic key (in `.env` as ANTHROPIC_API_KEY) and asked for a lightweight, low-token model:
Claude Haiku 5.5 (`CLAUDE_MODEL=claude-haiku-5-5`) at low effort. OpenAI is no longer used.
Live check: on the real InvoiceFlow screenshot, Claude chose the right guide and quoted the typo.
Two turns cost about 11k tokens in total, most of them cached (about $0.001).

## 14. Agentic learning + languages (2026-11-18, session 4)

Rujal asked for learn-by-watching, learning from past calls, and "all languages, switching on the go", built with an
agent framework, keeping the Agora and Murf judges in mind. Built:
- LangGraph 1.2 (two teams; nodes call Claude through the Anthropic SDK with structured outputs). See README.
- Teach mode `/teach`, learning page `/learning`, language picker in the meeting, extension 0.6.0 records clicks.
- Docs checked: Agora's `/update` API changes only `llm.params`, `llm.system_messages`, the token and `mllm.params`,
  so a language switch re-joins the agent. Agora's join accepted every ASR code tried (even `xx-XX`), so it does not
  validate them: **Hindi/Arabic speech recognition is NOT yet checked on a live call.** Murf voices checked via the
  voices API with our key.
- Live checks with real Claude Haiku 5.5: the learning team turned a 4-action demo into a correct guide in 4-8 s
  (~6.5k tokens); the reflection team saved a hint and auto-added an expert's answer to the docs (~2.5k tokens);
  typed chat switched to Hindi and kept button names in English. 24 backend tests pass.
- NOT checked: voice in a real call in Hindi/Arabic; the extension recording clicks in a real Chrome (reload the
  unpacked extension to get 0.6.0).

## 14. Status at end of session 3 (2026-11-18): phone escalation via Agora, waiting on accounts

Built and pushed (see README): border-only highlight on request, click thanks, the Agora knowledge pack (console
map, SIP, error codes), and phone escalation where **the Agora agent itself places the call**
(Agora Platform API Preview, `sessions/ephemeral` with `transport.type = "telephony"`, Murf FALCON voice, Claude
phone brain at `/llm/{sid}/phone/chat/completions`). Twilio is only the SIP carrier.

Next step (Rujal wants Claude to do it all):
1. Rujal installs **Claude in Chrome** (Chrome Web Store, v1.0.36+, same claude.ai account), then runs `/chrome` in
   VS Code and turns on "Enabled by default" (or starts a new session). The automated chrome-devtools browser
   gets blocked at Twilio/Agora login, so use the real Chrome.
2. In Rujal's Chrome: Twilio Console home -> Account SID + Auth Token; Agora Console -> username -> RESTful API Keys
   -> Create API Key (Customer ID + Secret, downloadable once). Write them into `.env`, never into chat. Also
   `ESCALATION_PHONE` = Rujal's mobile (+91...).
3. Run `backend/.venv/bin/python scripts/setup_phone.py`. It stops if the Twilio number is +91: India blocks
   +91 -> +91, so a non-Indian number is needed. It also stops if the account is a trial, since SIP trunking needs an
   upgraded account.
4. Restart the backend (the tunnel URL changes on restart: `scripts/tunnel.sh`), then the specialist view ->
   **📞 Test phone call**.
Not yet verified live: the Agora Preview telephony session with our custom LLM URL (`vendor "openai"` + `url` +
`byok`). If Agora rejects it, the error shows on the test call.

## 15. Vision, conversation, investigation (2026-11-19, session 4)

Built from Rujal's list (plan: ~/.claude/plans/ethereal-hatching-robin.md):
- Privacy masking, 400 ms change capture, latency measurement, proactive observer, tours that follow the screen,
  curious apprentice, root-cause investigator (cases, Jira, Sentry, Grafana Loki), Case writer. 49 tests pass.
- Agora server-side frames checked in the docs: Cloud Recording screenshots ≥1 s interval, only to cloud storage;
  the Server SDK is Linux-only with no latency figures. So the browser capture stays (Rujal agreed).
- Measured: 50 real InvoiceFlow frames through the running server: median 356 ms, p90 467 ms, max 905 ms.
- Live with real Claude: error phrasing from glued OCR text, page narration and the investigation (3.8 s, nothing
  connected → short Slack question) all worked.
- NOT checked: Jira/Sentry/Grafana with real keys (Rujal is creating the accounts); the observer on a live voice call.
- The unfinished impact dashboard + Account Manager agent are in `git stash` ("WIP: impact dashboard ...").

## 16. Faster, exact screen reading (2026-11-19)

Measured on the same InvoiceFlow screenshots: RapidOCR ~370-420 ms with glued words; Apple Vision "accurate" ~142 ms,
exact words ("fast" mode 24 ms but unusable text). Built:
- `backend/tools/macocr.swift` → `backend/bin/macocr` (scripts/build_macocr.sh; no pip installs). Long-running helper;
  `OCR_ENGINE=auto` uses it on macOS, RapidOCR otherwise. Through the server: 159 ms median / 192 ms p90 (was 356 / 467).
- Extension 0.7.0 sends page snapshots (text, boxes, disabled/checked, field values, headings, red text, off-screen),
  used only after the shared screen's OCR confirms it's the same page (vision/dom.py). Click → AI knows: ~196 ms.
- Exact scroll hints ("further down / up the page") and "X is greyed out because Y is still empty".
- Tested end to end by injecting pointer.js into a headless InvoiceFlow tab (Chrome 156 ignores --load-extension, so
  the real extension couldn't be loaded headless). NOT checked: the packaged extension in Rujal's Chrome (reload it to
  get 0.7.0).

## 17. Interruptions: instant for the customer, deaf to the room (2026-11-19)

Rujal: "as soon as someone speaks it should stop; a little background noise causes issues". Measured on real Agora
calls (headless Chrome, fake mic WAV: customer speaks, then TV + typing + fan + 2 coughs while the AI talks, then the
customer cuts in; harness in the session scratchpad, not in the repo):
- Before: the TV cut the AI off within 1.2 s and was transcribed and answered as the customer ("Good evening, Dana").
- Agora SAL `locking` (`advanced_features.enable_sal` + `sal`, agora/agent.py `speaker_lock()`): TV/typing/fan ignored
  in 4 of 6 runs; in 2 a TV phrase still got through (SAL claims ~95%). Interrupt delay with SAL 0.5-2.6 s (varies),
  without ~0.8 s. `INTERRUPT_WHILE_SPEAKING_MS` 500 → 250.
- Meeting page (pages/Meet.tsx): mic measured in 20 ms slices; customer = most of the last 8 slices > 2.5x room noise
  (30th percentile of 1.5 s) and ≥ 0.5x their own learned voice level. Barge-in → AI volume 10% within ~100-130 ms,
  kept down while they talk, max 3 s. Talk reports now carry `quiet_ms` and `barge`.
- session/resume.py: AI cut off + nobody spoke → "Sorry, as I was saying: <cut sentence>…"; customer spoke but nothing
  recognised → "Sorry, I didn't catch that"; recognised line with no voice on the mic → brain adds a note → "Sorry, was
  that for me?" → silence → "Anyway, as I was saying…". Murf Falcon speaks ~20 characters/s (measured).
- Final runs: AI talked through 11 s of noise; barge-in turned down in 100-130 ms; "Wait, stop." (never recognised by
  ARES, with or without SAL) → "Sorry, I didn't catch that."
- NOT checked: laptop speakers without headphones (echo). The page learns the echo in the first 300 ms of each AI line
  and Agora's AEC is on, but a loud echo could dip the AI at the start of lines. Test once on a real call.

## 18. The AI says more (2026-11-19)

Rujal: "the bot should say more". The prompt said "1-2 short sentences" and the automatic lines were one-liners
("Nice, that worked. Next: …"). Now:
- llm/prompt.py: 2-4 short sentences (about 25-60 words): what it sees, ONE instruction, why / what's next. Questions
  answered properly, causes explained, tests narrated, recap at the end. Only yes/no and language checks stay one line.
  The current step's `why` is in the prompt for every guide type (was tours only).
- Watcher lines carry the next step's `why`; the test is announced with what it does; a failed test says what it said.
- Observer error lines, close looks (inspect), click follow-ups and expert answers: 2 sentences instead of 1.
- Expert wait: "Still waiting on Rujal…" at 20 s, "Thanks for your patience…" at 40 s (observer etiquette, once each).
- Brain: after a tool call, the model is told what it already said this turn (it used to repeat "Click Settings…").
- InvoiceFlow guides have a `why` per step and recap done messages. The admin form has a "Why it matters" box.
- Live with real Claude (scratch DB, synthetic screens): 46-68 words per reply, 1.2-3.0 s per full reply, no repeats.
  At Murf's ~20 characters/s that's about 12-19 s of speech per reply. To make it shorter, change "25-60 words".
- NOT checked: how it sounds in a real Agora call.

## 19. Stops the moment the customer does it (2026-11-19)

Rujal: "if the bot is saying something and the customer does it, the bot should stop immediately, like a real human;
the bot should know when to stop". Before, step-done lines waited (APPEND) until the AI finished its now-out-of-date
explanation, and the observer's "you've already done that part" needed silence, so it often never came.
- voice.cut_in(): if the AI is talking (page audio, or a line sent <1.5 s ago), the page gets `hush` (WebSocket) and
  mutes the AI at once, Agora `/agents/{id}/interrupt` stops it, the next line goes out with INTERRUPT, then `hush
  stopped`. talk.cut_at stops resume.py from saying "Sorry, as I was saying" about a line we cut on purpose.
- Used by: watcher step-done/test lines ("Oh, you're already there. Great. Now, …"), click acknowledgements, observer
  skip-ahead and tours that follow the screen (observer.react()).
- Meet.tsx un-mutes after the server sent the next line AND the AI's own audio (WebAudio, 20 ms slices) has been
  silent 120 ms. Agora's getVolumeLevel lags ~300 ms: with it, one run cut 0.4-1.0 s off the next line.
- Agora REST calls reuse one kept-alive connection (new connection 252-348 ms, reused 59-221 ms, measured).
- Real calls (harness: session scratchpad cutin/, not in the repo): interrupt-then-speak stopped the old line
  0.2-1.0 s after the action, next line at 1.0-1.3 s. Speak-INTERRUPT alone was slower (1.3-1.5 s / 1.8-2.1 s).
- Typos (guide mistakes and the account value check) are said only after the screen stays the same for 1.2 s.
- Prompt: give the instruction by the second sentence, nothing important after it; don't re-ask what the screen shows.
- NOT checked: the extension's page snapshots path in a real Chrome (expected ~150-250 ms to silence); laptop speakers.

## 20. The Agora + Murf stage demo: the Hindi voice bot (2026-11-19)

Rujal: judges are from Agora (Growth; Solutions/Customer Success, India & Middle East) and Murf (Product), plus
MakeMyTrip (Engineering); wanted a complex, real setup problem across Agora and Murf. Script and reset: DEMO.md.
- Explored the live Agora Console and Murf dashboard (read-only on the existing "ImplementAI Escalation" agent, never
  edited). Created a NEW Agent Studio agent "PizzaCo Hindi Bot" (pipeline_id 4c63ad59..., in .env as
  CUSTOMER_BOT_PIPELINE_ID), Hindi prompt + greeting, published broken: ASR English (US), Murf en-US-matthew/en-US.
- Murf facts checked with Murf's API: FALCON and Gen2 catalogs differ (~50 Gen2-only voices; 400 on FALCON); Matthew +
  hi-IN returns 200 (no error, American accent); Samar/Pooja speak hi-IN + hi-LATN. app/integrations/murf.py.
- Agora: join with pipeline_id + properties (channel/token/uids) brings the published agent into our meeting (200
  RUNNING in ~1.3 s); /agents/{id}/history gives what it heard/said. app/agora/customer_bot.py. While it (or a Murf
  voice sample) plays, session.listening is set: brain returns an empty reply, voice.say/observer/nags stay quiet,
  "theek hai / bas / ok" after 8 s ends the visit, and unheard-speech counts are cleared afterwards.
- app/agora/connector.py (pack agora-console, account pizzaco): reads ASR language, voice and locale off the shared
  screen (params JSON or fields, OCR-tolerant), Murf check as a screen check, step checks (asr_hindi,
  murf_hindi_falcon, tts_hindi_voice, published), and test bot_speaks_hindi (says what's left = no escalation;
  otherwise brings the published bot in). Guide agora-murf-hindi-fix (6 steps, listen_first). Steps can now use
  "check" (connector decides) instead of success_text.
- Fixed on the way: "my customers say it in Hindi" no longer switches the AI to Hindi (i18n: someone else as the
  subject = a report, not a request; "speak in Hindi" now works); junk OCR page titles aren't narrated.
- Verified: 89 tests. Semi-live run with real Claude/Agora/Murf (screenshots of the real console as frames): all 6
  steps auto-advanced, Gen2 mistake and wrong locale caught, real test passed. Two real meeting calls in Chrome: the
  bot joined and spoke its Hindi greeting (Agora history), its English ears misheard the room as "Do you know for
  session training?", our AI stayed silent for the whole visit and then diagnosed honestly.
- NOT checked: hearing the before/after voices ourselves (no ears; Rujal to listen in a rehearsal); the full flow with
  a real screen share + the extension's page snapshots; play_voice_sample in a live call.
- Meet.tsx: the bot banner and voice-sample playback were merged into the parallel Google-Meet-style redesign
  (another session's work in progress, not committed here).

### 20b. Rujal's feedback after testing (2026-11-19)
- "Know the issue from the start": guides can carry an `intro` (cause + fix). Topic chosen when the meeting is made ->
  in the greeting; otherwise select_guide returns it as `say_first`. The prompt always has it.
- "The pizza bot shouldn't join the meeting, this is generic": listen_to_bot removed. The final test starts the
  published agent in a private channel (bottest-<sid>-…), waits for RUNNING, stops it (customer_bot.check_published).
- "Slow / wrong tab names": session/apps.py. Packs list `apps` (id, name, url, markers); steps say `app`. The
  extension's snapshot of the tab that came to the front (~0.2 s) gives the URL -> "You're on Murf right now ... switch"
  / "Now you're on Agora Console. <instruction>" (cut_in + INTERRUPT). No extension: that app's own words held 0.6 s.
  Observer page-title narration is off for steps with an app. Exact page text goes to Claude without the screenshot.
  Screen checked every 250 ms (was 400).
- "The border doesn't come": Agora Console rebuilds the page while loading and dropped the extension's border layer
  (every highlight was drawn invisibly). Extension 0.7.1 re-attaches it. Targets use real labels: "Open ASR settings",
  "Open TTS settings".
- NOT verified live: the backend running at the time (started by another session without --reload) still had the old
  code, and restarting it was blocked; the extension must be reloaded to 0.7.1. 91 tests pass.

## 21. Meaning-based search (2026-11-19)

Rujal asked whether we use RAG. We did, but only keyword matching. They then asked for meaning-based search ("build it").
- **What it does:** help docs (`packs/docs.py`) and past cases (`agents/cases.py`) are now found by meaning plus exact
  words. `app/vectors.py` turns text into vectors with a local model. Each search mixes meaning with a small boost for
  matching words (`blend`: similarity + 0.1 × keyword score scaled to 0..1), so error codes and IDs still win.
- **Model: Google EmbeddingGemma 300M** (ONNX via fastembed 0.9.1). No API key, no network after the first download
  (~1.2 GB into `backend/.models`, gitignored). Chosen after testing 3 local models on the real seed docs:

  | | Right page 1st (20 English) | In top 3 | Right page 1st (8 Tamil/Bengali/Telugu/Kannada) | Per question |
  |---|---|---|---|---|
  | Keyword only (before) | 12 | 16 | 0 | 2-4 ms |
  | MiniLM multilingual (0.2 GB) | 17 | 19 | 5 | ~7 ms |
  | potion multilingual (static) | 6 of 14 | – | – | 0.1 ms |
  | **EmbeddingGemma + keyword boost** | **20** | **20** | **8** | **~15 ms** |

  MiniLM was faster but missed Indian languages, and our calls switch languages, so EmbeddingGemma won. 15 ms is
  nothing next to Claude's reply (~1 s). Measured end to end in the running backend: 20-26 ms per docs search.
- **Cut-offs (measured):** a doc found only by meaning needs similarity ≥ 0.25 (`DOC_MIN_SIM`): off-topic questions
  peaked at 0.27, and the right page was never below 0.30. A past case needs ≥ 0.40 (`CASE_MIN_SIM`): real matches were
  0.49-0.55, unrelated problems 0.10-0.18. Without Claude, the investigator trusts a case at similarity ≥ 0.5 (or
  keyword score ≥ 3, as before).
- **Never slows a call:** the model loads in the background at startup (~2.4 s from disk). Until then, or if it can't
  load, search is keyword-only, exactly as before. Questions and document embedding run in separate threads, so a big
  upload never delays a live question. Each text is embedded once and saved in MongoDB (`embeddings`, keyed by a hash
  of model + text), so re-seeding costs nothing. Documents are embedded one at a time (batches were 3× slower: padding).
- **/health** shows `search: {engine: "meaning + keyword", ready, model}`. `SEARCH_EMBEDDINGS=false` turns it off.
- **Tests:** `tests/test_vectors.py`. A fake encoder covers paraphrases, the cache, off-topic questions, cases and the
  verdict; one test with the real model checks English and Tamil (skipped if the model isn't downloaded). Other tests
  run keyword-only (conftest).
- **NOT checked:** a live call where Claude itself calls search_docs with a non-English query; very large packs (vectors
  are compared in Python, which is fine up to tens of thousands of chunks).

## 22. A face for the AI: Protoface realtime avatar (2026-11-19)

Rujal wanted the AI to look like a real person talking in the meeting, using Protoface (app.protoface.com).

**How it works:**
- Agora Conversational AI supports avatars itself. The join request gets
  `properties.avatar = {enable, vendor: "generic", params: {api_key, api_base_url: https://api.protoface.com/v1/agora,
  avatar_id, agora_uid: "1004", agora_appid, agora_channel, agora_token}}`. This is exactly what Agora's own agents
  SDK sends for Protoface (`GenericAvatar` / `Protoface` class in npm `agora-agents` 2.15; Protoface's official starter
  `protoface-quickstart-agora`).
- Agora sends the AI's Murf speech to Protoface, and Protoface publishes the face (video) and voice in our channel as
  uid 1004 (`AVATAR_UID`). Nothing else changes: same brain, same Murf voice, same interruptions.

**On the meeting page:**
- The AI tile shows the face video when uid 1004 publishes video, and the animated AI picture otherwise.
- The AI's audio is the face's audio when the face is there, and the plain agent voice when it isn't. Both are never
  played at once (`lib/agora.ts` `routeAi`). Turning the AI down when the customer talks, its speaking ring and its
  mouth all follow whichever one is audible.

**Credits and limits** (docs.protoface.com/reference/quotas, read 2026-11-19):
- 6 credits a minute ($0.06).
- Free plan: 1 session at a time, at most **2 minutes** each. Starter: 2 at a time, 10 minutes.
- Before each join, `GET /v1/billing/quota` decides. If `can_start_session` is false or Protoface doesn't answer, the AI
  joins voice-only, with a note in the session events.
- When the face leaves while the AI is still in the call (its 2 minutes are up) and no plain voice comes through, the
  page calls `POST /api/sessions/{sid}/face/ended`. The AI re-joins voice-only ("Sorry, my video dropped, but I'm still
  here. Let's continue: ...") and stays voice-only for that call. This does not happen if the call ended, a human took
  over, or Agora already stopped the agent.

**Settings:** `PROTOFACE_API_KEY` (empty = off), `PROTOFACE_AVATAR_ID` (default `av_stock_001`, "Proton"),
`AVATAR_ENABLED`. The key is created by Rujal in Protoface > Developer and goes only into `.env`.

**Lobby switch:** "Show <assistant>'s face", with the minutes of face time left (`GET /api/face`). It is remembered per
browser (localStorage `ia.face`) and sent as `agent/start?face=true|false`, so rehearsals can save credits. Teach-mode
sessions never get the face.

**Live test (2026-11-19, real Agora call, headless Chrome, free plan):**
- The face's video (512x384) appeared in the AI tile ~6 s after the AI joined and played until the 2-minute limit.
- The AI's speaking indicator followed the face's audio.
- When the face left, the AI re-joined voice-only and said "Sorry, my video dropped, but I'm still here. Let's
  continue: Click Settings in the left menu."
- That first run re-joined 4 times: audio, video and "user-left" each reported the face leaving. Now the page asks once
  and the server re-joins once (test with 4 notices at the same moment).
- Credits went from 44 to 41 for that ~2-minute run.

**Tests:** `tests/test_avatar.py` (10).


## 23. Guide like a person watching the screen: say it, show it, watch for it (2026-11-19)

Rujal (Hinglish): "I closed the tab you asked me to and the AI just waited for me to speak." Asked for: react to what
the customer DOES without waiting for words; draw every instruction (arrows, red circles) for a user who knows nothing
about computers; remember their actions (like Claude in Chrome); the AI leads, the customer talks little, interruptions
handled; open with the ticket ("is this the problem?"); lowest latency. Researched first: Claude in Chrome (ref'd
accessibility tree, tab group + tab context, memory = conversation), Copilot Vision Highlights, Gemini Live, browser-use,
Nanobrowser, Stagehand, Playwright MCP, rrweb, PostHog/OpenReplay autocapture, driver.js/Shepherd/Whatfix, Agora ConvoAI
2.14 docs, Murf Falcon, LiveKit/Pipecat. None of the "watch and guide" products publishes how it detects a finished step.

**Why it stayed silent:** the extension sent no tabs.onRemoved, and an instruction Claude improvised had no completion
check (auto-advance only existed for guide steps).

**Built:**
- `session/actions.py`: the customer's actions as a short timeline + open tabs, in every prompt (RECENT ACTIONS, OPEN
  TABS). MongoDB `actions`, TTL 1 day. Typing merged per field, values masked (vision/redact.py), secrets never sent.
- `session/expect.py`: one expectation at a time (click / tab_closed / tab_open / url / text / typed). Claude's new
  `instruct` tool sets it with every instruction (`then_say` = next line, said the moment it's done); guide steps set it
  in `state.point_at_step`; if Claude forgets, `brain.plan_expect` (structured output, ~3 s, background) works it out.
  Match -> green tick, clip/ack, next line (cut_in + INTERRUPT). Wrong nav click -> red cross + "Oops, not that one" +
  point again. Help ladder 8/16/28/45 s (bigger arrow, "see the red circle?", simpler words, inspect). observer.tick's
  old "Let me point at it" is skipped while an expectation exists. An instruct-only round ends the turn (no 2nd call).
- `session/intents.py`: wait / confused / where / done / yes / no in English, Hinglish and Devanagari, without the model
  ("kya ho gaya?" is not "done"). Note: `\b` doesn't work after Devanagari vowel signs; use `_DEVA_END`.
- `session/ticket.py` + Home's ticket box: summary + guide picked at meeting creation; greeting reads it back and asks
  "Is that the problem?" (phase "confirm"); "haan" -> start at once; share nags, tab talk and the Present arrow wait
  for the answer. After sharing: "Thanks, I can see your screen. <step>" (expect.after_share).
- `session/clips.py`: Murf clips in the AI's voice/language/rate, made at join, played by the meeting page (mic muted
  meanwhile, not stopped); the transcript records them. No Murf key -> spoken through Agora.
- Extension 0.8.0 (`tabGroups` permission): tab events + tab list; `act` events (click, pointed click, typed, choose,
  toggle, dialog, hover_target); overlay with dim spotlight (SVG cutout), ring, rotating bouncing arrow, label + step,
  top-layer popover, re-find on re-render, nudge levels, ✓/✗, top-edge arrow, title flash, red blinking tab group.
- Meeting page: clip playback, red arrow on Present once the AI wants the screen; share picker opens on "Window",
  excludes the meeting tab. Specialist view: "🧠 What the AI knows the customer did" (waiting for, tabs, timeline).
- Settings: POINTER_ALWAYS (true), INSTANT_CLIPS (true), MURF_RATE (-5), END_OF_SPEECH_SILENCE_MS 700 -> 500.

**Verified:** 151 tests (42 new, tests/test_expect.py). pointer.js injected into a headless Chrome page with a stubbed
chrome.runtime: arrow/circle/label (English and Hindi), nudge, ✓/✗, top arrow, title flash; real (trusted) clicks,
typing (password value not sent), hover after 0.9 s and a popup all produced the right `act` events. Live with real
Claude (scratch DB, no Agora): ticket read in 3.5 s with the right guide; asked "which tab do I close?", Claude said
"Close "Agent Analytics", the tab in front..." and called instruct(tab_closed, "Agent Analytics", then_say "Thanks. Now
open the Agents tab.") in ONE call (2.4 s); plan_expect turned "Please close the Agent Analytics tab" into tab_closed.

**NOT verified (needs Rujal's Chrome + a real call):** the packaged extension 0.8.0 (tab events, the red tab group,
clicks on Agora Console); clip playback latency and whether the mic mute avoids echo; Murf rate -5 and the 500 ms Hindi
end-of-turn on a live call; the Present arrow. Reload the extension and restart the backend before testing.

## 24. The AI leads, and reacts in under a second (2026-11-19, later)

Rujal: "when it stops it doesn't start by itself, we always have to speak first; everything under 1 second".

**What the real test showed** (session 58d0b00b, 23:02-23:05): it was an OLD link whose session had finished at 19:41
("Waiting for a human timed out"). A "done" session turns off everything the AI does by itself (share reminders,
reactions to actions, help for a stuck customer), so the tab opening was seen (✓ at 23:04:45) but nothing was said
until Rujal spoke. Also measured: Claude's first words took ~2.1 s (thinking), and fixed Hindi lines waited ~1.7 s for a
translation call.

**Changed:**
- Re-joining a finished call re-opens it (routes._reopen: guiding, step 0 if all done, phase confirm if a ticket).
- `expect.drive`: quiet 5 s after the AI's last line (nobody talking, no action) -> the AI carries on: the step again
  (drawn + watched), or Claude's next move; at most twice without a response. "Is that the problem?" unanswered ->
  "Just say yes or no." The ladder now counts from when the AI stopped talking: 4 / 10 / 20 / 35 s.
- Claude without thinking (`CLAUDE_THINKING=false`): first words 0.66 s vs 2.1 s (median of 5). With thinking off it
  once narrated its plan ("Hindi-speaking guide. Current step 1: ...") and once wrote Hindi in English letters: replies
  now pass sentence by sentence through `brain._Sentences` (plan sentences dropped) and the prompt says "everything you
  write is spoken" + "write Hindi in its own script". 10 live replies afterwards: no plan talk, Devanagari kept.
- Instant filler (`INSTANT_FILLER`): "Okay." / "जी।" yielded the moment a real question reaches us (not for 1-2 word
  answers, language checks or maybe-the-TV turns); Claude is told not to acknowledge again. Answer at ~1.1 s median.
- Prepared lines: `expect.warm_next` (on every new expectation) translates + makes with Murf the likely next lines;
  `voice.say_fast` plays a prepared line on the meeting page (clip event), else Agora. Used by the guide's step changes,
  wrong clicks, tab talk, after-share and then_say. `talk.clip_until` makes the AI count as talking during a clip;
  `voice.say_only` waits for a clip to end. One Murf request at a time (`clips._lock`). Meet.tsx: a newer clip replaces
  an older one; the customer starting to talk stops a clip (the voice detector listens on a clone of the mic track,
  because the clip mutes the Agora mic).
- Fixed lines from tables (pointing, confirm again, continue). Screen sharing clears a "click Share screen" expectation
  (the prompt says never to instruct for it). Share reminders: first after 8 s, then every 12 s.

**Measured (real Murf + real Claude, Agora mocked):** reaction clips ready 2.2 s (en) / 7.3 s (hi) after joining; the
next step's 7 lines ready 5.7 s / 9.3 s after it starts; step done -> next line handed to the meeting page in 47 / 56 ms
(was ~1.0-1.3 s through Agora). 159 tests.

**NOT verified:** a real Agora call with all of this (page playback latency and echo, barge-in on a clip, the 5 s lead
feeling natural, filler + Agora's sentence timing). Restart the backend, reload the meeting page, and use a NEW meeting
link to test (old finished links now re-open too).

## 25. Where the time really goes (Agora's own per-turn metrics) + "is it Cloudflare?" (2026-11-19, night)

Agora keeps per-turn latency for 7 days (GET .../agents/{id}/turns, no join flag needed). New: every agent id is saved
on the session (`agent_ids`), `GET /api/sessions/{sid}/turns` returns the turns + medians + a live tunnel check, and
the specialist view has "⏱ Where the time goes" (Load after a call).

**Rujal's 23:02 call (before thinking was turned off), 7 answered turns, medians:** end of speech 200 ms, speech ->
text (ARES) 603 ms, **LLM first token 2634 ms** (tunnel + our brain + Claude thinking), first sentence 186 ms, Murf
first audio 198 ms, **transport 428 ms**; first words 2.6-5.2 s after they stopped. All 114 turns of that session:
answered e2e median 4.36 s, LLM 2.34 s, ASR 786 ms, transport 446 ms. Our own `/speak` lines: e2e 544 ms (Murf 94 +
transport 448). Transport also appears on `/speak` lines, so it is the agent -> customer leg, not our tunnel; it was
248 ms in an earlier call (19:xx), so it depends on where Agora placed the agent.

**Cloudflare quick tunnel** (only on the Agora -> our brain request, never on the voice): laptop -> tunnel -> laptop
median 0.14 s but p90 0.6-0.8 s, max 1.0-1.9 s (QUIC and HTTP2 alike; 1.1.1.1 ping steady at 21-35 ms, so it's the
free tunnel service, not the Wi-Fi). Fix for the stage: a named Cloudflare tunnel or hosting the backend in the cloud.

**Geofence test** (`properties.geofence.area`, two agents, 3 `/speak` lines each, nobody listening): default join
1.6 s, Murf first audio 179-190 ms; INDIA join 4.3 s and Agora reported NO TTS metrics for its lines (maybe no audio).
`AGORA_GEOFENCE` setting added, off by default; try INDIA on a real call and read transport in the panel.

**Also changed:** a click on the highlighted button waited a fixed 1.8 s, then the whole Claude reply, then spoke:
now it waits for the page to change (max 1.2 s) and speaks sentence by sentence (`voice.say_stream`, also used for
the AI's reactions and taking the lead).

**Expected now (not yet measured on a call):** speech -> first words ≈ 200 + ~600 (ASR) + ~150 (tunnel + filler) +
~200 (Murf) + ~250-450 (transport) ≈ 1.4-1.6 s; the answer itself ~1 s later. Below ~1.2 s is not reachable while
Agora's end of speech + ARES take ~0.8 s and transport ~0.25-0.45 s. Screen actions skip all of that: prepared line
-> meeting page in ~0.05 s.

## 26. Watch, check, guide: pauses, popups, one voice, memory, plans (2026-11-20)

Rujal (after a real call, session 2608b83d): the AI should notice when the customer stops (hand off the mouse) and
check whether the step is done; the bot sometimes spoke twice; arrows/circles landed in the wrong place and stayed
behind popups; popups should move the pointer to the next step inside them; think the fix through first; and NO
icons in the normal flow, only when the customer is confused or asks. Then: research open-source repos, use RAG and
screen memory.

**Evidence from 2608b83d:** two different next steps 4 s apart (guide auto-advance vs Claude's follow-up after a
click); "Yes, that's it!" x2 + "didn't open yet" (Claude saw the old screen) + "Good. Now pick FALCON" in 3 s;
"Not that page" on every page while Claude walked them there; "Sure. Yes."; "Oops, not that one" on 'Streaming
Voices' (the right way to FALCON); old pointer left on screen for instructions with nothing to draw; meeting-page
clicks (mic on/off) counted as their actions (pointer.js stayed on after the app's in-page navigation to /meet).

**Research used** (two agents, repos read at current heads): Playwright actionability (strict hit test, stable =
two equal rAF boxes, retarget), driver.js / Shepherd (top layer, re-find, generation counters), LiveKit speech
priorities, Pipecat idle, Whatfix typing pause, screenpipe (event-driven capture, dedup on text not pixels, FTS),
OpenAdapt (before/after frames), OmniParser/UFO2 (not needed with a DOM), Mem0/Zep/Letta (too heavy for one call).

**Built:**
- Extension 0.9.0: strict Playwright-style hit test (`hittable`: the hit must be the target or inside it; `[inert]`
  and aria-hidden-behind-a-modal rejected); prefers the topmost open dialog; draws only after the box is stable
  (two equal frames, max 600 ms); re-finds a covered/detached target every 300 ms and moves into the popup, or hides;
  no OCR-coordinate fallback (wrong pixels with a window share); popups detected also by class/style changes, sent
  with their button labels; busy/idle activity (idle after 1 s, 2 s after typing, not while a button is held, page
  quiet 300 ms); never reads or reports ImplementAI's own pages.
- `voice.claim` / `spoken_since` / `say_stream(who, priority, started)`: one voice per moment (P_STEP > P_REACT >
  P_FOLLOW, 3 s window, same priority from another source dropped within 1.5 s; a reaction's own follow-up shares
  its `who`). Used by watcher, apps, pinpoint, expect (done/wrong/popup/share/ladder/drive/pause) and customer turns.
- `expect.on_pause`: did something since the instruction -> deterministic verify, then Claude with "since then they:
  ..." + the keyframe diff ("now shows / no longer shows"), at most every 5 s, 3 per instruction; only mouse movement
  for 2.5 s -> "Looking for it?" + shown. `expect.on_dialog`: awaited button in the popup -> "In the box that opened,
  click X" + re-point. A guide step's click no longer pops its expectation (the step finishes on its own check).
  "text" expectations already on screen can't complete. `from_ai` refuses screen-sharing instructions.
- Conversational default (`POINTER_ALWAYS=false`): `show_now` on confusion ("dikha ke batao", "show me", "samjha"),
  where, wrong click, searching, ladder level 1; the next instruction is drawn too (`_visual_left`).
- `keyframes.py`: screen memory (in memory + Mongo TTL 1 day), text-deduped, before/after diffs, `search()` = keyword
  + EmbeddingGemma meaning, reciprocal rank fusion (k=60), 10-min recency half-life; `recall_screen` tool; auto-injected
  for "pehle / before / where was" questions; specialist filmstrip. `docs.relevant()` (similarity >= 0.45) injected
  into every question (RAG). frames.ts: a small change that settles for 0.5 s is uploaded at once (was up to 5 s).
- `agents/plan.py`: no guide -> Claude (thinking on, effort medium, matching docs) writes a per-call guide
  (`plan-<sid>`, `generated: true`, hidden from pack listings; `GET /api/sessions/{sid}/guide`), selected and followed.
  `AUTO_PLAN` (tests turn it off: its background work changed the timing of a racy resume test).
- Filter: Claude's bookkeeping sentences ("Marking that done.") and a bare "Yes." after a filler are never spoken.

**Verified:** 176 tests. Headless Chrome with pointer.js: ring exactly around the button (6 px pad); a modal opening
over the target moves the ring to the modal's button by itself (1035,6 -> 501,352), also with Radix-style
pointer-events:none on the page; popup act with labels ["Cancel","Re-Publish Agent"]; busy/idle; secrets not sent.
Live real Claude: pause check "Hindi is set. Close that panel." (~3 s) then waits for Close; planner 8 s, 4 steps.
**NOT verified:** all of it on a real Agora call with the packaged extension 0.9.0 (reload it).
