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

Other stories:
- **Setup:** "First-time setup" on account `newco`.
- **Feature tour:** "New feature tour: Recurring invoices".
- **Screen-only real products:** the Agora Console and Murf AI packs.

## Pointing at the screen (no changes to the SaaS product)

- **Arrow on the real page:** our Chrome extension in `extension/`. Load it unpacked from `chrome://extensions`.
  It pairs itself when the customer opens the meeting link, finds the button by its visible text on any website,
  and draws an animated trailing arrow with a pulsing ring.
- **No-install fallback:** the **📌 Keep steps on top** button opens a floating always-on-top window
  (Chrome Document Picture-in-Picture) with the current step and the circled screenshot.
- The AI points automatically at the start of each step, and again when the customer is stuck. Both run
  locally, with no Claude tokens.

## What works without which key

| Missing | What happens |
|---|---|
| `ANTHROPIC_API_KEY` | Scripted brain: it follows the guide steps using OCR and the state machine. No free-form answers. |
| `PUBLIC_BASE_URL` | No voice agent (Agora can't reach the LLM). The typed chat box still works. |
| Jira / Slack / Teams / Gmail / GitHub | The integration shows "not connected". Tickets are saved locally (`LOCAL-…`). Expert questions are answered at `/expert/<id>`. |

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
- `frontend/src/pages/`: Home, Meet (customer), Agent (specialist), Expert, Admin (4-step onboarding), InvoiceFlow

**Token saving:** Claude Haiku 5.5 at low effort, short replies, the last 6 messages, the screenshot only when the screen changed (OCR text otherwise, about 1000px wide), and a cached system prompt and tools. Per-session token counts show in the specialist view.

Security: the public tunnel only serves `/llm/*`, and each session's LLM URL needs its own secret.
