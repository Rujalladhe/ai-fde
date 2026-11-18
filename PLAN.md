# Build plan: AI Implementation Engineer (2 days, 1 builder)

> Status 2026-11-18: all pieces 1-8 are built (see README.md and HANDOFF.md section 12). Storage is MongoDB in Docker, and OCR feeds every frame.

Decisions behind this plan are in HANDOFF.md (sections 4, 5, 11).

## Build order and cut line (cut from the bottom)

| # | Piece | Protect? |
|---|---|---|
| 1 | Fake product "InvoiceFlow" + fix-a-problem story, end to end | **Never cut** |
| 2 | First-time setup story (same engine, new step list) | Keep |
| 3a | Human joins the call + Jira ticket | Keep |
| 3b | Ask-an-expert over Slack (60 s wait) | Keep |
| 4a | Feature demo mode ("tour") | Cheap, strong pitch |
| 3c | GitHub read-only (code + issues for screen context) | Cut if late |
| 4b | Agora console + Murf dashboard packs (screen-only) | Cut if late |
| 3d | Gmail, then Teams | Cut first |

## Shape

```
frontend/  React + Vite
  /admin           onboarding form (4 steps) + pack list
  /meet/:id        customer call: Agora RTC, share-screen button, side panel (step, circled screenshot, list)
  /agent/:id       human view: same room, live transcript, current step, latest frame
  /app/*           InvoiceFlow, the fake SaaS (4-5 screens) the customer fixes on screen

backend/   Python 3.11 + FastAPI
  packs/           product packs (docs, guides: setup | fix | tour, tests, experts)
  session.py       state machine: current step, tries, test result (NOT in model memory)
  llm.py           OpenAI-compatible /chat/completions that Agora calls; adds latest frame + step + docs
  agora.py         start/stop agent (TTS vendor = murf), speak API for talking up unprompted
  tools/           read_screen, search_docs, read_settings, run_test, circle_on_screenshot,
                   create_jira, ask_expert_slack, call_human, write_report, (github_search, gmail, teams)
  invoiceflow/     fake product API + MongoDB (Docker), with a demo-reset script that plants the mistake
```

Planted demo mistake (proposal): the customer's invoice email sender is set to a wrong address,
so invoices never arrive. The AI spots it on screen, guides the fix, then sends a real test invoice to check.

## Day 1: make the main story work

1. **Setup (about 1 h):** keys in `.env`, Python 3.11 venv, FastAPI and Vite skeletons, Cloudflare Tunnel.
2. **Risk spike (about 2 h, go/no-go):** the Agora agent joins a room, speaks with a Murf voice, and calls our
   LLM endpoint through the tunnel. If this fails, everything else waits until it's fixed.
3. **Eyes:** screen share in the call; the browser posts a frame every 1-2 s; GPT describes the frame correctly.
4. **InvoiceFlow** with the planted mistake + the reset script.
5. **Engine:** session state machine, fix guide, tools search_docs, read_settings, run_test.
6. **End of Day 1 goal:** the fix story works end to end, once, by voice. Commit and push.

## Day 2: actions, breadth, polish

1. **Morning:** setup story; speak API ("I think you typed the wrong address"); 3-tries rule with a circled
   screenshot in the side panel.
2. **Midday:** Jira ticket + human joins (/agent view) + Slack ask-expert + end report. Simple admin form.
3. **Afternoon:** feature tour mode; then GitHub, then Agora/Murf packs, then Gmail/Teams, only as time allows.
4. **Last 2 hours: feature freeze.** Only bug fixes, a demo reset, 3 full rehearsals, and a backup screen recording.

## What I need from Rujal before coding

- Keys in `.env` (I'll provide `.env.example`): Agora App ID + certificate + Customer ID/secret (ConvoAI enabled),
  Murf API key + voice id, OpenAI key, Jira site + email + API token, Slack bot token + channel.
- Say **go**.
