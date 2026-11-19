"""The Agora + Murf Hindi bot fix: Murf voice checks, reading the bot's setup off the screen, step checks, the AI
staying quiet while the customer's bot talks, and the real test (with Agora and Murf faked)."""
import pytest

from app.agora import connector, customer_bot
from app.integrations import murf
from app.llm import brain, tools
from app.session import state, voice, watcher
from app.vision import ocr
from tests.helpers import screen

# A slice of Murf's real catalogs (GET /v1/speech/voices, 2026-11-19).
FALCON = {
    "en-us-matthew": {"voiceId": "en-US-matthew", "name": "Matthew", "locale": "en-US", "locales": ["en-US"]},
    "en-in-samar": {"voiceId": "en-IN-samar", "name": "Samar", "locale": "en-IN",
                    "locales": ["te-IN", "ar-XA", "hi-IN", "mr-IN", "ta-IN", "kn-IN", "en-IN", "hi-LATN"]},
    "en-in-pooja": {"voiceId": "en-IN-pooja", "name": "Pooja", "locale": "en-IN",
                    "locales": ["id-ID", "te-IN", "hi-IN", "ta-IN", "en-IN", "hi-LATN"]},
    "en-in-aarav": {"voiceId": "en-IN-aarav", "name": "Aarav", "locale": "en-IN", "locales": ["hi-IN", "en-IN"]},
}
GEN2 = {
    "bn-in-anwesha": {"voiceId": "bn-IN-anwesha", "name": "Anwesha", "locale": "bn-IN", "locales": ["bn-IN"]},
    "en-in-aarav": {"voiceId": "en-IN-aarav", "name": "Aarav", "locale": "en-IN", "locales": ["en-IN"]},
}


@pytest.fixture(autouse=True)
def fake_murf(monkeypatch):
    async def voices(model="FALCON"):
        return FALCON if model == "FALCON" else GEN2
    monkeypatch.setattr(murf, "voices", voices)
    connector.reset()


async def test_murf_check_catches_each_voice_mistake():
    r = await murf.check("en-US-matthew", "en-US")
    assert not r["ok"] and r["problem"] == "no_hindi" and "American English" in r["say"] and "en-IN-samar" in r["say"]
    r = await murf.check("Matthew", "hi-IN")                       # Agora's default actor name + a Hindi locale
    assert not r["ok"] and r["problem"] == "locale_unsupported" and "won't show an error" in r["say"]
    r = await murf.check("bn-IN-anwesha", "bn-IN")                 # copied from the Gen2 tab
    assert not r["ok"] and r["problem"] == "gen2_only" and "FALCON" in r["say"]
    r = await murf.check("en-IN-samar", "en-US")                   # right voice, locale left at en-US
    assert not r["ok"] and r["problem"] in ("locale_unsupported", "locale_not_hindi")
    r = await murf.check("en-IN-samar", "en-IN")
    assert not r["ok"] and r["problem"] == "locale_not_hindi" and "hi-IN" in r["say"]
    assert (await murf.check("en-IN-samar", "hi-IN"))["ok"]
    assert (await murf.check("en-IN-pooja", "hi-LATN"))["ok"]
    assert [v["voiceId"] for v in await murf.hindi_voices()][:2] == ["en-IN-samar", "en-IN-pooja"]


def test_reads_the_bot_setup_off_agent_studio_screens():
    asr_panel = ('ASR\nVendor *\ndeepgram\nLanguage\nEnglish (US)\nModel\nnova-3\nASR params JSON\n{\n'
                 '"language": "en",\n"model": "nova-3",\n"resource_id": "[hidden]"\n}')
    assert connector.parse(asr_panel)["asr_language"] == "en"
    assert connector.parse(asr_panel.replace('"language": "en"', '"language": "hi"'))["asr_language"] == "hi"
    assert connector.parse("Language\nHindi (India)\nModel\nnova-3")["asr_language"] == "hi"
    tts_panel = ('TTS\nVendor *\nmurf\nCredential *\nMurf Falcon - murf\nModel\nFALCON\nVoice\nen-US-matthew\nBase URL\n'
                 'wss://global.api.murf.ai/v1/speech/stream-input\nLocale\nen-US\nUnpublished changes  Re-Publish Agent')
    cfg = connector.parse(tts_panel)
    assert cfg["voice"] == "en-US-matthew" and cfg["locale"] == "en-US" and cfg["unpublished"] is True
    cfg = connector.parse('{ "locale" : "hi-IN" , "model": "FALCON", "voiceId" : "en-IN-samar" }')
    assert cfg == {"voice": "en-IN-samar", "locale": "hi-IN"}
    # Murf's voice library also says "Language", but never as "Language <Name> (<Region>)": not the bot's ears.
    assert "asr_language" not in connector.parse("Language (9 supported)\nHindi - India")


async def test_step_checks():
    items = lambda text: [{"text": t, "box": [0, i * 30, 100, 20]} for i, t in enumerate(text.split("\n"))]
    assert await connector.step_check("asr_hindi", items('Language\nHindi (India)\n"language": "hi",'))
    assert not await connector.step_check("asr_hindi", items('Language\nEnglish (US)\n"language": "en",'))
    falcon_hindi = "Streaming Voices FALCON 2\nStudio-quality Voices Gen2\nCustomer Support  Healthcare\nHindi - India\nPooja"
    assert await connector.step_check("murf_hindi_falcon", items(falcon_hindi))
    gen2 = falcon_hindi.replace("Customer Support  Healthcare", "E-learning & Presentations  Audiobooks")
    assert not await connector.step_check("murf_hindi_falcon", items(gen2))
    assert not await connector.step_check("tts_hindi_voice", items("Voice\nen-IN-samar\nLocale\nen-US"))
    assert await connector.step_check("tts_hindi_voice", items("Voice\nen-IN-samar\nLocale\nhi-IN"))
    # Published = the toast, or the badge gone after they had changes.
    assert not await connector.step_check("published", items("LIVE  Re-Publish Agent"))
    connector.remember(connector.ACCOUNT, "Unpublished changes  Re-Publish Agent")
    assert await connector.step_check("published", items("LIVE  Re-Publish Agent"))
    assert await connector.step_check("published", items("Agent published successfully! Version: v1.0.1"))


async def test_screen_check_says_why_the_voice_wont_work():
    items = [{"text": t, "box": [0, i * 30, 100, 20]} for i, t in
             enumerate(["Voice", "en-US-matthew", "Locale", "hi-IN"])]
    found = await connector.screen_checks("pizzaco", items)
    assert len(found) == 1 and "won't show an error" in found[0]["say"]
    items[1]["text"] = "en-IN-samar"
    assert await connector.screen_checks("pizzaco", items) == []


async def _session():
    s = await state.create_session("agora-console", "Dana", "agora-murf-hindi-fix", "pizzaco")
    await state.update(s["_id"], {"screen_shared": True})
    return s["_id"]


async def test_ai_is_silent_while_the_customers_bot_talks(monkeypatch):
    sid = await _session()
    spoken = []
    monkeypatch.setattr(voice, "say_only", lambda *a, **k: spoken.append(a))
    import time
    await state.update(sid, {"listening": {"active": True, "what": "bot", "name": "PizzaCo Hindi Bot",
                                           "since": time.time() - 10, "until": time.time() + 20}})
    out = [c async for c in brain.respond(sid, [{"role": "user", "content": "मुझे एक मार्गरीटा चाहिए"}])]
    assert out == []                                                  # empty reply: Agora says nothing
    await voice.say(sid, "Nice, that worked.")
    assert spoken == []
    tr = (await state.get_session(sid))["transcript"]
    assert tr[-1]["role"] == "customer" and tr[-1]["text"].startswith("(to PizzaCo Hindi Bot)")
    ended = []
    monkeypatch.setattr(customer_bot, "end_now", lambda s: ended.append(s))
    _ = [c async for c in brain.respond(sid, [{"role": "user", "content": "ठीक है, बस"}])]
    assert ended == [sid]                                             # "theek hai, bas" sends the bot away
    await state.update(sid, {"listening": None})
    assert state.listening(await state.get_session(sid)) is None


async def test_the_real_test_says_whats_left_then_brings_the_bot_in(monkeypatch):
    sid = await _session()
    visits = []

    async def fake_visit(s, reason="listen", seconds=None):
        visits.append(reason)
        return {"joined": True, "status": "RUNNING", "seconds": 12.0, "said": ["नमस्ते!"],
                "heard": ["मुझे एक मार्गरीटा चाहिए"]}
    monkeypatch.setattr(customer_bot, "visit", fake_visit)
    # Still broken on screen: English ears, American voice, not published -> says what's left, no escalation.
    connector.remember("pizzaco", '"language": "en"\nVoice\nen-US-matthew\nLocale\nen-US\nUnpublished changes')
    r = await tools.run_tool(sid, "run_test", {"test_id": "bot_speaks_hindi"})
    assert r["passed"] is False and r["fixable"] and "escalated" not in r
    assert "English" in r["detail"] and "Matthew" in r["detail"] and "Re-Publish" in r["detail"] and visits == []
    # Fixed and published -> the published bot joins the call.
    connector.remember("pizzaco", '"language": "hi"\nVoice\nen-IN-samar\nLocale\nhi-IN\nAgent published successfully!')
    r = await tools.run_tool(sid, "run_test", {"test_id": "bot_speaks_hindi"})
    assert r["passed"] is True and visits == ["test"] and "en-IN-samar" in r["detail"] and "मार्गरीटा" in r["detail"]


async def test_steps_advance_on_the_screen_and_end_with_the_real_test(monkeypatch):
    sid = await _session()
    said = []

    async def fake_say(s, text, interrupt=False):
        said.append(text)
    monkeypatch.setattr(voice, "say", fake_say)
    monkeypatch.setattr(watcher.voice, "say", fake_say)

    async def fake_visit(s, reason="listen", seconds=None):
        return {"joined": True, "status": "RUNNING", "seconds": 10.0, "said": [], "heard": []}
    monkeypatch.setattr(customer_bot, "visit", fake_visit)

    async def frame(lines):
        f = await ocr.store_frame(sid, screen(lines))
        f["changed"] = True
        await watcher._step_checks(sid, f)
        import asyncio
        for _ in range(50):
            if sid not in watcher._busy:
                break
            await asyncio.sleep(0.05)
        return (await state.get_session(sid))["step_index"]

    assert await frame(["ASR-LLM-TTS", "Configure your ASR, LLM and TTS models."]) == 1
    assert await frame(["ASR params JSON", '"language": "en",']) == 1
    assert await frame(["ASR params JSON", '"language": "hi",']) == 2
    assert await frame(["Streaming Voices FALCON 2   Studio-quality Voices Gen2", "Hindi - India", "Pooja"]) == 3
    assert await frame(["Voice", "en-IN-samar", "Locale", "hi-IN", "Unpublished changes"]) == 4
    assert await frame(["Agent published successfully! Version: v1.0.1"]) == 6     # publish -> test -> done
    s = await state.get_session(sid)
    assert s["test_results"][-1]["passed"] and s["mode"] == "done"
    assert any("Wait, I'll test it" in t for t in said) and any("The test passed" in t for t in said)


def test_talking_about_a_language_is_not_asking_the_ai_to_switch():
    from app.i18n import requested_language as asked
    about = ["Hi, my PizzaCo Hindi bot is useless. It doesn't understand what they say in Hindi.",
             "my customers speak Hindi", "the bot can't speak Hindi", "it only speaks English",
             "Our callers talk in Tamil", "My bot replies in English only"]
    assert [asked(t, "en") for t in about] == [None] * len(about)
    ask = {"Can you speak Hindi?": "hi", "can you explain this in Hindi": "hi", "please speak in Hindi": "hi",
           "I can't understand, please speak in Hindi": "hi", "Can you say it in Hindi?": "hi",
           "talk in Marathi please": "mr", "switch to Arabic": "ar", "हिंदी में बोलो": "hi"}
    assert {t: asked(t, "en") for t in ask} == ask
