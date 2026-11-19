# Stage demo: the Hindi voice bot (Agora + Murf)

**The story in one line:** PizzaCo built a Hindi pizza-ordering voice bot on Agora with a Murf voice. Indian
customers say it's useless. Our AI already knows this problem and its fix, guides the customer through the hidden
settings across Agora and Murf (saying at once when they're on the wrong tab), and checks the published bot for real.

Why it lands with these judges: Agora's Agent Studio and Murf's voice library are on screen, both products get fixed
live, and the problems are real ones their support teams see (checked on the live console and Murf's API).

## Before you go on stage (10 minutes)

1. `./scripts/dev.sh` is running (MongoDB, tunnel, backend, frontend). `curl <PUBLIC_BASE_URL>/llm/ping` says ok.
2. **PizzaCo Hindi Bot is broken** (the start state). In Agora Console: Agents, PizzaCo Hindi Bot, Code, Full REST.
   You must see `"language": "en"` (ASR), `"voiceId": "en-US-matthew"` and `"locale": "en-US"`, and **LIVE** with no
   "Unpublished changes". If not, do the reset below.
3. One Chrome window with three tabs, all logged in:
   (1) the meeting, (2) Agora Console on the **Agents** list, (3) murf.ai/api/dashboard.
4. The ImplementAI Pointer extension is **0.9.0** (chrome://extensions, reload it, allow "tab groups"): it reports
   every tab, click and pause to the AI and draws the pointer when it's needed. Older versions can't.
5. Home page: **Reset demo**. Product **Agora Console**, **Use a sample ticket** (PizzaCo's email; the topic is then
   picked from it), a customer name that hasn't been used before. Creating the link takes ~4 s (it reads the ticket).
6. Have the backup screen recording ready.

## The script (about 3 minutes)

| Time | You do / say | The AI does | For |
|---|---|---|---|
| 0:00 | Join the call. | *"Hi Priya! I'm the Agora Console AI support engineer... We got your ticket: your Hindi pizza-ordering bot has an American accent... Is that the problem?"* | |
| 0:08 | *"Haan."* | *"Great, let's fix it together. First, please share your screen: click Present now, at the bottom."* A red arrow points at Present. | |
| 0:12 | **Present now: the whole Chrome window** (the picker opens on Window), on the **Murf** tab on purpose. | *"Thanks, I can see your screen. That's Murf. Go to the Agora Console tab."* The Agora tab turns red and blinks in the tab strip. | |
| 0:15 | Switch to Agora. | *"Good. Open PizzaCo Hindi Bot, then the Models tab."* (conversation only: nothing drawn) | Agora |
| 0:18 | (Optional) close an extra tab when the AI asks. Say nothing. | *"Yes, that's it!"* and the next instruction, the moment the tab closes. | |
| 0:20 | Click **Agent Analytics** on purpose. | *"Not that one. Open PizzaCo Hindi Bot, then the Models tab."* | Agora |
| 0:25 | Open PizzaCo Hindi Bot, **Models**. | *"Correct! Click the sliders on the ASR row, set Language to Hindi."* | Agora |
| 0:35 | Ask *"Kahan hai? Dikha ke batao."* | *"Okay, pointing at it now."* Arrow + red circle on the sliders icon (and on the next step too). | Agora |
| 0:40 | Language: **Hindi (India)**. | *"Correct! Now in Murf: Open Voice Library, FALCON tab, filter Hindi."* | Agora |
| 0:50 | Murf: **click the Gen2 tab on purpose.** | *"Careful, that's the Studio-quality Gen2 tab... your bot would go silent."* | Murf |
| 1:00 | FALCON tab, language filter **Hindi**. | *"Correct! Now in Agora Console: On the Murf row, set Voice en-IN-samar and Locale hi-IN."* | Murf |
| 1:15 | TTS sliders: Voice **en-IN-samar**, leave Locale at en-US for a second. | *"Samar can speak Hindi, but the locale is still en-US..."* (Murf's catalog) | Murf |
| 1:20 | Locale **hi-IN**. | *"Correct! Click Re-Publish Agent, top right, then confirm."* | |
| 1:30 | **Re-Publish Agent**, then **Re-Publish Agent** in the dialog. | *"Correct! Checking it now."* then *"It works! Your bot hears and speaks Hindi. Try it: Test panel, Start Call."* | both |
| 1:45 | Optional, mute the meeting mic first: **Test** panel, **Start Call**, speak Hindi. | The bot answers in natural Hindi with Samar's voice. | both |
| 2:15 | Close: *"An Agora agent with a Murf voice just fixed another Agora agent with a Murf voice."* | | |

If a step is already done (say the ears are already Hindi), the AI skips it: *"Correct! Ears are already Hindi. Now in Murf: ..."*.

Say the product names out loud at each moment: "that's Agora's Agent Studio", "that's Murf FALCON".

## If something goes wrong

- **The final check fails to start the bot:** the AI says what Agora returned; check `CUSTOMER_BOT_PIPELINE_ID`.
- **Voice trouble:** type in the meeting's message box. Same brain, same steps.
- **Anything else:** plan B is the InvoiceFlow story (README, "Demo script").

## Reset after every rehearsal (about 40 seconds)

Agora Console, PizzaCo Hindi Bot, Models:
1. ASR sliders: Language **English (US)**. Close.
2. TTS sliders: Voice **en-US-matthew**, Locale **en-US**. Close.
3. **Re-Publish Agent**, note "DEMO START STATE (broken)", **Re-Publish Agent**.
4. Home page: **Reset demo** (also forgets what the AI saw of the bot's setup).

Agent Studio's History only shows versions; it can't restore one, so this reset is by hand.

## For Q&A: what's real

- Murf checks use **Murf's live voice catalog** (GET /v1/speech/voices). Facts checked on 2026-11-19: about 50 Gen2
  voices are not on FALCON (a stream with one fails with 400 "not supported for the selected model"); en-US-matthew
  only speaks en-US; Murf gives **no error** for Matthew with hi-IN, it just sounds American; Samar and Pooja speak
  Hindi, Hinglish (hi-LATN) and Indian English on FALCON.
- PizzaCo's bot is a real **Agent Studio agent**. The final check starts its published version with Agora's join API
  and its `pipeline_id` in a private test channel, waits for RUNNING, and stops it: it never joins the meeting.
- Agora's semantic end-of-speech supports English and Chinese only (Advanced tab): the AI gives that tip at the end.
- *"Agora Console already has Concierge."* Concierge is a text chat inside the console. Ours joins a voice call,
  watches the customer's screen across Agora, Murf and their own app, tests the fix, and brings in a human when needed.
