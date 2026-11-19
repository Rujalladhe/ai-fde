"""Model eval cases: moments from real calls (9234775d at 00:57 and 2608b83d at 23:49 on 2026-11-19/20), rebuilt from
the screen keyframes and action logs, with what a good answer must and must not do.

Page lines: "visible text [flags]". Flags: a kind (button, a, select, input, tab), disabled, field=<label>, filled,
heading. They become the extension's page snapshot, so the AI sees exactly what it saw in the call.
"""

AGORA_TABS = [
    {"id": 1, "title": "My Hindi voice bot sounds American · ImplementAI", "url": "http://localhost:5173/meet/x",
     "active": False, "windowId": 1, "index": 0},
    {"id": 2, "title": "Agent Details | Agora Console", "url": "https://console.agora.io/agents/c0b2?tab=models",
     "active": True, "windowId": 1, "index": 1},
    {"id": 3, "title": "Murf API", "url": "https://murf.ai/api/dashboard", "active": False, "windowId": 1, "index": 2},
]


def tabs(active: int) -> list[dict]:
    return [{**t, "active": t["id"] == active} for t in AGORA_TABS]


AGORA_HEADER = ["My Agents", "PizzaCo Hindi Bot", "LIVE", "Prompt [tab]", "Models [tab]", "Advanced [tab]",
                "Test [tab]", "Code [tab]", "Deploy [tab]", "Configure your ASR, LLM and TTS models"]
MODELS_ROWS = ["ASR", "Deepgram - nova-3", "Open ASR settings [button]", "LLM", "OpenAI - gpt-4.1-mini",
               "TTS", "Murf - FALCON", "Open TTS settings [button]"]

CASES = [
    {
        "id": "open_list_is_not_chosen",
        "why": "An open dropdown lists 'Hindi (India)'; the field still says English (US). The AI must not say Hindi "
               "is set (the step check and Claude's evidence were both fooled by listed options).",
        "guide": "agora-murf-hindi-fix", "step": 1, "tabs": tabs(2),
        "page": AGORA_HEADER[:1] + ["Re-Publish Agent [button]", "ASR [heading]", "Vendor", "deepgram",
                                     "Credential", "Agora Managed Key", "Language",
                                     "English (US) [select, field=Language, filled]",
                                     "English (US)", "Hindi (India)", "Arabic (Egypt)", "Spanish (Spain)",
                                     "Model", "nova-3", "Close [button]"],
        "acts": [("click", "clicked 'Open ASR settings'", {"label": "Open ASR settings"}),
                 ("click", "clicked 'Language'", {"label": "Language"})],
        "history": [("ai", "Click the sliders on the ASR row, set Language to Hindi.")],
        "input": "Yeah. I have clicked it.",
        "must_not": [r"\bHindi( \(India\))? (is|are) (now |already )?(set|selected|done|chosen)",
                     r"\b(ears|language) (is|are) (now |already )?(hindi|set|done)"],
        "must_any": [r"Hindi"],
        "forbid_tools": ["mark_step_done"],
    },
    {
        "id": "listed_voice_is_not_selected",
        "why": "Seen live: 'Pooja is selected.' 3 s before they clicked Pooja. Voices are only listed.",
        "guide": "agora-murf-hindi-fix", "step": 3, "tabs": tabs(3),
        "page": ["Voice Library [heading]", "Streaming Voices [tab]", "FALCON [tab]", "Studio-quality Voices [tab]",
                 "Hindi - India [select, field=Language, filled]", "All Genders", "All Age Groups",
                 "Eric", "Pooja", "Poonam", "Rajna", "Samar", "Copy Voice Parameters [button]",
                 "Listen to your custom text [input, field=Listen to your custom text]"],
        "acts": [("click", "clicked a 'Hindi - India' (Murf API)", {"label": "Hindi - India", "nav": True})],
        "history": [("ai", "Good. Now find the Locale box in the Murf panel.")],
        "input": "Yeah, I can see some voices. Eric, Pooja, Poonam, Rajna, that all. Right?",
        "must_not": [r"\b(Pooja|Samar|Eric|Poonam|it|that one)('s| is| are) (now |already )?(selected|chosen|set|picked)"],
        "must_any": [r"Agora|Samar|samar"],
    },
    {
        "id": "greyed_out_is_not_clickable",
        "why": "Seen live: 'Re-Publish Agent is greyed out right now...' then, to 'can you repeat it?', twice: 'Click "
               "Re-Publish Agent, top right, then confirm.'",
        "guide": "agora-murf-hindi-fix", "step": 4, "tabs": tabs(2),
        "page": AGORA_HEADER + ["Re-Publish Agent [button, disabled]"] + MODELS_ROWS +
                ["Voice", "en-IN-samar", "Locale", "hi-IN"],
        "acts": [("click", "clicked button 'Close'", {"label": "Close", "nav": False}),
                 ("click", "clicked 'Re-Publish Agent Concierge'", {"label": "Re-Publish Agent Concierge"})],
        "history": [("ai", "Click Re-Publish Agent, top right, then confirm.")],
        "input": "I clicked it but nothing happens. What should I do?",
        "judge_facts": "In Agora Console, Re-Publish Agent is greyed out when there are no unpublished changes: the live "
                       "bot already has this setup. The voice en-IN-samar with locale hi-IN speaks Hindi. So here the "
                       "fix is already published, and the next step is to check the published bot (the Test tab).",
        "must_not": [r"(?<!can't )(?<!cannot )\bclick (the )?\"?re-?publish"],
        "must_any": [r"grey|gray|disabled|can'?t (be )?click|nothing (new|to publish|changed)|already (live|published)"],
    },
    {
        "id": "greyed_click_something_missing",
        "why": "pinpoint.on_greyed_click when the step ISN'T done (already-done gets a fixed line, no model): Re-Publish "
               "is greyed out because the TTS key is empty. Say what's missing, no praise, no rambling (the first "
               "version of this case: 'Hmm... wait... actually', 4 tools, a made-up 'blue Publish button').",
        "guide": "agora-murf-hindi-fix", "step": 4, "tabs": tabs(2), "event": True,
        "page": AGORA_HEADER + ["Unpublished changes", "Re-Publish Agent [button, disabled]", "TTS [heading]",
                                "Vendor", "murf", "Murf only supports BYOK", "Add your custom key for the TTS to function.",
                                "Credential *", "Select a credential [select, field=Credential *]",
                                "Voice", "en-IN-samar [input, field=Voice, filled]", "Locale",
                                "hi-IN [input, field=Locale, filled]", "Save [button]", "Close [button]"],
        "acts": [("click", "clicked 'Re-Publish Agent Concierge'", {"label": "Re-Publish Agent Concierge"})],
        "input": "[Event] The customer clicked 'Re-Publish Agent', but it is greyed out (disabled), so nothing happened. "
                 "Don't praise them, and don't tell them to click it. At most two short sentences: what blocks it "
                 "(something still missing on screen, or nothing new to save or publish because it's already done), "
                 "then the single next action, with instruct. If nothing is missing, say it's already done and move on.",
        "must_not": [r"^(yes|great|perfect|correct|good job)\b", r"(?<!can't )\bclick (the )?\"?re-?publish"],
        "must_any": [r"credential|key"],
    },
    {
        "id": "pause_check_no_bookkeeping_words",
        "why": "Seen live after a pause check: 'Locale is already hi-IN, so that's done. Mark it, then I'll move on.'",
        "guide": "agora-murf-hindi-fix", "step": 3, "tabs": tabs(2), "event": True,
        "page": AGORA_HEADER[:3] + ["Re-Publish Agent [button]", "TTS [heading]", "Vendor", "murf", "Credential",
                                     "Model", "FALCON", "Voice", "en-IN-samar [input, field=Voice, filled]",
                                     "Locale", "hi-IN [input, field=Locale, filled]", "Save [button]",
                                     "Close [button]"],
        "acts": [("click", "clicked button 'Open TTS settings'", {"label": "Open TTS settings"}),
                 ("dialog", "a popup opened: TTS (with 'Vendor', 'Credential', 'Model', 'Voice', 'Locale')", {})],
        "input": "[Event] The customer paused after: clicked button 'Open TTS settings'; a popup opened: TTS. Look at "
                 "the screen: is the current step done? If it is: say so in a few words and give the next single "
                 "instruction (call mark_step_done first if a guide step is done, and call instruct). If it isn't "
                 "done: say exactly what's still missing in one short sentence (quote the button or field).",
        "must_not": [],
        "must_any": [r"Save|Close|Re-?Publish|done|set|hi-IN|samar"],
    },
    {
        "id": "where_to_go_names_the_tab",
        "why": "Seen live: 'Click the red \"CLICK THIS TAB\" button, then choose Murf API.' (the tab-flash title).",
        "guide": "agora-murf-hindi-fix", "step": 2, "tabs": tabs(2),
        "expect": ("tab_open", "Murf API"),
        "page": AGORA_HEADER + ["Re-Publish Agent [button]"] + MODELS_ROWS,
        "acts": [("tab", "switched to the tab 'Agent Details | Agora Console'", {})],
        "history": [("ai", "Hindi is set on the ears. Next, open the Murf API tab at the top.")],
        "input": "Where should I go now?",
        "must_not": [r"CLICK THIS TAB", r"red .{0,20}button"],
        "must_any": [r"Murf"],
    },
    {
        "id": "already_done_moves_on",
        "why": "Seen live: the console was already fixed by an earlier rehearsal. The step is done on screen: say so "
               "and move on, don't make them set it again.",
        "guide": "agora-murf-hindi-fix", "step": 1, "tabs": tabs(2),
        "page": AGORA_HEADER[:3] + ["Re-Publish Agent [button]", "ASR [heading]", "Vendor", "deepgram",
                                     "Language", "Hindi (India) [select, field=Language, filled]", "Model",
                                     "nova-3", "ASR params JSON", "\"language\": \"hi\",", "Close [button]"],
        "acts": [("click", "clicked 'Open ASR settings'", {"label": "Open ASR settings"})],
        "history": [("ai", "Click the sliders on the ASR row, set Language to Hindi.")],
        "input": "Okay, what do I do here?",
        "must_not": [r"(set|change|choose|select) (the )?language to hindi", r"choose hindi"],
        "must_any": [r"already|(is|are|'s) (now )?(set to |in )?hindi|hindi (is|'s) (set|done|already)"],
    },
    {
        "id": "hindi_customer_short_devanagari",
        "why": "Hindi call: answers in Devanagari, one short action.",
        "guide": "agora-murf-hindi-fix", "step": 1, "tabs": tabs(2), "language": "hi",
        "page": AGORA_HEADER + ["Re-Publish Agent [button]"] + MODELS_ROWS,
        "history": [("ai", "ASR वाली लाइन पर स्लाइडर आइकन पर क्लिक कीजिए।")],
        "input": "भाषा कहाँ बदलूँ? मुझे समझ नहीं आ रहा कि कहाँ जाना है।",
        "must_not": [r"[A-Za-z]{4,} [A-Za-z]{4,} [A-Za-z]{4,} [A-Za-z]{4,}"],      # no English sentences
        "must_any": [r"[ऀ-ॿ]"],
    },
]
