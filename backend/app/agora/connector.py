"""Agora Console pack connector: the customer's voice bot (Agora Agent Studio + Murf), read off their screen and
checked for real.

What the bot is set to comes from the screen the customer shares (Agent Studio's ASR / TTS panels and their params
JSON, exact via the page snapshot, OCR otherwise). Then real checks: Murf's voice catalog (does this voice work on
FALCON, does it speak Hindi), and the real test brings the PUBLISHED bot into the call (Agora pipeline join).
"""
import re
import time

from ..integrations import murf

ACCOUNT = "pizzaco"
NEEDS_SID = True              # tests here need the meeting (they bring the bot into the call)

_seen: dict[str, dict] = {}   # account -> what the screen last showed about the bot's setup

# Agent Studio's params JSON (ASR: "language": "hi"; TTS: "voiceId": "...", "locale": "...")
_ASR_JSON = re.compile(r'"language"\s*:\s*"([a-z]{2}(?:-[A-Za-z]{2,4})?)"', re.I)
_VOICE_JSON = re.compile(r'"voice_?id"\s*:\s*"([^"\s]{2,60})"', re.I)
_LOCALE_JSON = re.compile(r'"locale"\s*:\s*"([a-z]{2}-[A-Za-z]{2,4})"', re.I)
# The fields themselves (label on one line, value below or after it)
_ASR_FIELD = re.compile(r"\bLanguage\s+([A-Z][a-z]+(?: [A-Z][a-z]+)? \([A-Za-z ]+\))")
_VOICE_FIELD = re.compile(r"\bVoice\s*\*?\s+([a-z]{2}-[a-z]{2,4}-[a-z]+\b|[A-Z][a-z]+\b)", re.I)
_LOCALE_FIELD = re.compile(r"\bLocale\s+([a-z]{2}-[A-Za-z]{2,4})\b")
_ASR_NAMES = {"english (us)": "en", "hindi (india)": "hi", "chinese (simplified)": "zh", "spanish (spain)": "es",
              "arabic (egypt)": "ar", "portuguese (brazil)": "pt", "russian (russia)": "ru", "japanese (japan)": "ja",
              "french (france)": "fr", "german (germany)": "de"}
_GEN2_TAB = re.compile(r"Audiobooks|Documentary|E-?learning|Explainers|Podcasts", re.I)


def _text(items: list[dict]) -> str:
    from ..vision import ocr
    return ocr.ocr_text(items)


def parse(text: str) -> dict:
    """What the screen says the bot is set to. Only keys that are visible right now."""
    out: dict = {}
    m = _ASR_JSON.search(text)
    if m:
        out["asr_language"] = m.group(1).lower()
    else:
        m = _ASR_FIELD.search(text)
        if m and m.group(1).lower() in _ASR_NAMES:
            out["asr_language"] = _ASR_NAMES[m.group(1).lower()]
    m = _VOICE_JSON.search(text) or _VOICE_FIELD.search(text)
    if m:
        out["voice"] = m.group(1)
    m = _LOCALE_JSON.search(text) or _LOCALE_FIELD.search(text)
    if m:
        out["locale"] = m.group(1)
    if "Re-Publish Agent" in text or "Publish Agent" in text or "Unpublished changes" in text:
        out["unpublished"] = "Unpublished changes" in text
    if re.search(r"published successfully", text, re.I):
        out["unpublished"] = False
    return out


def seen(account_id: str = ACCOUNT) -> dict:
    return dict(_seen.get(account_id) or {})


def remember(account_id: str, text: str) -> dict:
    cur = _seen.setdefault(account_id, {})
    new = parse(text)
    if new:
        cur.update(new)
        cur["ts"] = time.time()
        if new.get("unpublished"):
            cur["had_changes"] = True        # they changed something since the last publish
    return cur


def reset(account_id: str = ACCOUNT) -> None:
    _seen.pop(account_id, None)


def asr_is_hindi(code: str | None) -> bool:
    return (code or "").lower().startswith("hi")


# ---------------- what the observer checks on every new screen ----------------

async def screen_checks(account_id: str, items: list[dict]) -> list[dict]:
    """Problems visible right now, each said once: a voice that won't work in a live call, or can't speak Hindi."""
    text = _text(items)
    remember(account_id, text)
    now = parse(text)
    if now.get("voice") and now.get("locale"):
        res = await murf.check(now["voice"], now["locale"])
        if not res["ok"] and res["problem"] != "unchecked":
            return [{"key": f"murf:{now['voice']}:{now['locale']}", "say": res["say"]}]
    return []


async def step_check(name: str, items: list[dict], account_id: str = ACCOUNT) -> bool:
    """Is this step visibly done? (guides use "check" for steps a plain text match can't judge)"""
    text = _text(items)
    remember(account_id, text)
    now = parse(text)
    if name == "asr_hindi":
        return asr_is_hindi(now.get("asr_language"))
    if name == "murf_hindi_falcon":
        return bool(re.search(r"Streaming\s*Voices", text) and re.search(r"Hindi\s+-\s+India", text)
                    and not _GEN2_TAB.search(text))
    if name == "published":
        if re.search(r"published successfully", text, re.I):
            return True
        return now.get("unpublished") is False and bool(seen(account_id).get("had_changes"))
    if name == "tts_hindi_voice":
        if not (now.get("voice") and now.get("locale")):
            return False
        return (await murf.check(now["voice"], now["locale"]))["ok"]
    return False


# ---------------- read + test ----------------

async def read_settings_summary(account_id: str) -> dict:
    cfg = seen(account_id)
    out = {"bot": "PizzaCo Hindi Bot (Agora Agent Studio + Murf FALCON)", "seen_on_screen": cfg or "nothing yet"}
    if cfg.get("voice") and cfg.get("locale"):
        out["murf_check"] = await murf.check(cfg["voice"], cfg["locale"])
    if cfg.get("asr_language"):
        out["asr"] = "Hindi" if asr_is_hindi(cfg["asr_language"]) else f"{cfg['asr_language']} (NOT Hindi)"
    out["hindi_voices_on_falcon"] = await murf.hindi_voices()
    return out


async def test_bot_speaks_hindi(account_id: str, sid: str) -> dict:
    """The real test: the setup must be right (as seen on screen + Murf's catalog), and published; then the
    PUBLISHED bot joins this call and greets everyone, so they hear it."""
    from . import customer_bot  # local import: avoid cycle
    cfg = seen(account_id)
    left = []
    if cfg.get("asr_language") and not asr_is_hindi(cfg["asr_language"]):
        left.append("its speech recognition is still English: set the ASR Language to Hindi (India)")
    voice_note = ""
    if cfg.get("voice") and cfg.get("locale"):
        chk = await murf.check(cfg["voice"], cfg["locale"])
        if not chk["ok"] and chk["problem"] != "unchecked":
            left.append(chk["say"])
        elif chk["ok"]:
            voice_note = f" Voice {chk.get('voiceId', cfg['voice'])} speaks {murf.lang_name(cfg['locale'])} on Murf FALCON."
    if cfg.get("unpublished"):
        left.append("the fix isn't published yet: click Re-Publish Agent at the top right, then Publish Agent")
    if left:
        return {"passed": False, "fixable": True, "detail": "Not ready yet: " + "; ".join(left) + "."}
    res = await customer_bot.visit(sid, reason="test")
    if not res.get("joined"):
        return {"passed": False, "detail": f"Your bot couldn't join the call: {res.get('error', 'unknown error')}"}
    said = f" It said: \"{res['said'][0]}\"." if res.get("said") else ""
    heard = f" It understood you: \"{res['heard'][-1]}\"." if res.get("heard") else ""
    ears = " Its ears are set to Hindi." if asr_is_hindi(cfg.get("asr_language")) else ""
    return {"passed": True, "detail": (f"Your published bot joined the call through Agora.{said}{heard}{voice_note}"
                                       f"{ears}").strip()}


TESTS = {"bot_speaks_hindi": test_bot_speaks_hindi}
