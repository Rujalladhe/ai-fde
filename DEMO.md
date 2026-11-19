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
4. The ImplementAI Pointer extension 0.7.0 is loaded (exact field values and the borders).
5. Home page: **Reset demo**. Product **Agora Console**, topic **My Hindi voice bot sounds American...** (then the AI
   knows the problem from its first word), a customer name that hasn't been used before.
6. The extension is **0.7.1** (chrome://extensions, reload it): older versions can't draw borders on Agora Console.
7. Have the backup screen recording ready.

## The script (about 3 minutes)

| Time | You do / say | The AI does | For |
|---|---|---|---|
| 0:00 | Join the call. | *"Hi Priya! I know this one. ... two settings are almost always wrong: its ears ... and its Murf voice ..."* | |
| 0:15 | **Present now: the whole Chrome window**, start on the **Murf** tab on purpose. | *"You're on Murf right now. This step is in the Agora Console tab, so switch to that one."* | |
| 0:25 | Switch to the Agora tab. | Within about a second: *"Now you're on Agora Console. Open PizzaCo Hindi Bot ..."* | Agora |
| 0:35 | Open PizzaCo Hindi Bot, then **Models**. Ask *"where is the ASR setting?"* | A red border on the sliders icon of the ASR row. | Agora |
| 0:50 | ASR sliders, Language: **Hindi (India)**. | Sees `"language": "hi"`: *"Next, switch to the Murf tab ..."* | Agora |
| 1:05 | Murf tab. **Click the Gen2 tab on purpose.** | *"Careful, that's the Studio-quality Gen2 tab... your bot would go silent."* | Murf |
| 1:20 | Streaming Voices FALCON tab, language filter **Hindi**. Optional: *"Can you play Samar for me?"* | Moves on (back to Agora); can play a Murf sample of Samar in Hindi. | Murf |
| 1:40 | Agent Studio, TTS sliders: Voice **en-IN-samar**, leave Locale at en-US for a second. | *"Samar can speak Hindi, but the locale is still en-US..."* (checked against Murf's catalog) | Murf |
| 1:50 | Locale **hi-IN**. | Moves on: publish. | |
| 2:00 | **Re-Publish Agent**, then **Re-Publish Agent** in the dialog. | *"Wait, I'll test it."* Starts the **published** bot on Agora in a private test channel (nobody hears it), checks Murf: *"The test passed..."* + the report. | both |
| 2:20 | Optional, mute the meeting mic first: Agent Studio's **Test** panel, **Start Call**, speak Hindi. | The bot answers in natural Hindi with Samar's voice. | both |
| 2:50 | Close: *"An Agora agent with a Murf voice just fixed another Agora agent with a Murf voice, in Hindi."* | | |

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
