# Stage demo: the Hindi voice bot (Agora + Murf)

**The story in one line:** PizzaCo built a Hindi pizza-ordering voice bot on Agora with a Murf voice. Indian
customers say it's useless. Our AI joins the call, brings PizzaCo's own bot in so everyone hears the problem, then
fixes three hidden settings across Agora and Murf, and proves the fix by bringing the published bot back into the call.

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
5. Home page: **Reset demo**. Product **Agora Console**, topic **Let the AI find out**, a customer name that hasn't
   been used before (the AI greets returning names with "Welcome back").
6. Speakers on and loud enough for the room: the judges must hear PizzaCo's bot.
7. Have the backup screen recording ready.

## The script (about 3 minutes)

| Time | You do / say | The AI does | For |
|---|---|---|---|
| 0:00 | Join the call. **Share screen: the whole Chrome window**, on the Agora Agents list. | Greets you. | |
| 0:15 | Say: *"My PizzaCo Hindi bot on Agora with a Murf voice is useless for my Indian customers. It sounds American and doesn't understand Hindi."* | Picks the fix, then: *"I'm bringing your bot into this call so we can both hear it."* | |
| 0:30 | PizzaCo's bot joins and greets in Hindi in an **American voice**. Reply to it in Hindi: *"मुझे एक मार्गरीटा चाहिए"*. It answers something wrong. Then say *"ठीक है, बस"*. | Stays silent while the bot talks. When it leaves: what you both heard, from Agora's log (*"it understood your Hindi as ..."*), and the likely causes. | Agora + Murf |
| 1:00 | Open PizzaCo Hindi Bot, then the **Models** tab. | *"Nice, that worked."* Next: fix the ears. | |
| 1:10 | ASR sliders icon, Language: **Hindi (India)**. | Sees `"language": "hi"` and moves on to the voice. | Agora |
| 1:25 | Murf tab, Voice Library. **Click the Gen2 tab on purpose.** | *"Careful, that's the Studio-quality Gen2 tab... your bot would go silent."* | Murf |
| 1:40 | Streaming Voices FALCON tab, language filter **Hindi**. Optional: *"Can you play Samar for me?"* | Moves on; can play a Murf sample of Samar in Hindi. | Murf |
| 1:55 | Agent Studio, TTS sliders: Voice **en-IN-samar**, leave Locale at en-US for a second. | *"Samar can speak Hindi, but the locale is still en-US..."* (checked against Murf's catalog) | Murf |
| 2:05 | Locale **hi-IN**. | Moves on: publish. | |
| 2:15 | **Re-Publish Agent**, then **Re-Publish Agent** in the dialog. | *"Wait, I'll test it."* Brings the **published** bot into the call. | Agora |
| 2:25 | The bot greets in **natural Hindi with Samar's voice**. Order a pizza in Hindi, it understands. *"ठीक है"*. | *"The test passed..."*, the tip about turn detection, and the report. | both |
| 2:50 | Close: *"An Agora agent with a Murf voice just fixed another Agora agent with a Murf voice, in Hindi."* | | |

Say the product names out loud at each moment: "that's Agora's Agent Studio", "that's Murf FALCON".

## If something goes wrong

- **The bot doesn't join:** say *"tell me what's wrong from the setup"*. The AI reads the screen and Murf's catalog
  and carries on without the visit. The step checks don't depend on the visit.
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
- PizzaCo's bot is a real **Agent Studio agent**, brought into our call with Agora's join API and its `pipeline_id`
  (the published version is the base; we only override channel, token and uids). Agora's history API tells us what
  it heard and said.
- Agora's semantic end-of-speech supports English and Chinese only (Advanced tab): the AI gives that tip at the end.
- *"Agora Console already has Concierge."* Concierge is a text chat inside the console. Ours joins a voice call,
  watches the customer's screen across Agora, Murf and their own app, tests the fix, and brings in a human when needed.
