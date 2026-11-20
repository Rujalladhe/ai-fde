"""Agora Console pack connector: the customer's voice bot (Agora Agent Studio + Murf), read off their screen and
checked for real.

What the bot is set to comes from the screen the customer shares (Agent Studio's ASR / TTS panels and their params
JSON, exact via the page snapshot, OCR otherwise). Then real checks: Murf's voice catalog (does this voice work on
FALCON, does it speak Hindi), and the real test starts the PUBLISHED bot on Agora in a private channel.
"""
import re
import time

from ..integrations import murf

ACCOUNT = "pizzaco"
NEEDS_SID = True              # tests here log to the session

_seen: dict[str, dict] = {}   # account -> what the screen last showed about the bot's setup

# Agent Studio's params JSON (ASR: "language": "hi"; TTS: "voiceId": "...", "locale": "...")
_ASR_JSON = re.compile(r'"language"\s*:\s*"([a-z]{2}(?:-[A-Za-z]{2,4})?)"', re.I)
_VOICE_JSON = re.compile(r'"voice_?id"\s*:\s*"([^"\s]{2,60})"', re.I)
_LOCALE_JSON = re.compile(r'"locale"\s*:\s*"([a-z]{2}-[A-Za-z]{2,4})"', re.I)
# The fields themselves (label on one line, value below or after it)
_ASR_FIELD = re.compile(r"\bLanguage\s+([A-Z][a-z]+(?: [A-Z][a-z]+)? \([A-Za-z ]+\))")
# A voice ID only (en-IN-samar): any capitalised word after "Voice" read "Custom" or "Ba" as the voice (8cdfcfff).
_VOICE_FIELD = re.compile(r"\bVoice\s*\*?\s+([a-z]{2}-[a-z]{2,4}-[a-z]+)\b", re.I)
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


def from_fields(items: list[dict]) -> dict:
    """The bot's setup straight from the page's fields (the extension sends each box with its label and value).
    Exact, unlike reading the page's text: seen live (8cdfcfff) the text gave the voice 'Ba' and the final check
    said "That voice can't speak Hindi" while the Voice box said en-IN-samar."""
    out: dict = {}
    for it in items or []:
        f = (it.get("field") or "").strip().lower().rstrip("*").strip()
        if not f or not it.get("has_value"):
            continue
        v = (it.get("text") or "").strip()
        if f in ("voice", "voice id", "voiceid") and re.fullmatch(r"[A-Za-z]{2}-[A-Za-z]{2,4}-[a-z]+|[A-Za-z][\w-]{1,40}", v):
            out["voice"] = v
        elif f == "locale" and re.fullmatch(r"[a-z]{2}-[A-Za-z]{2,4}", v):
            out["locale"] = v
        elif f == "language" and (v.lower() in _ASR_NAMES or re.fullmatch(r"[a-z]{2}(-[A-Za-z]{2,4})?", v)):
            out["asr_language"] = _ASR_NAMES.get(v.lower(), v.lower())
    return out


def _parse(items: list[dict]) -> dict:
    """parse() of the page text, with the page's own field values winning."""
    return {**parse(_text(items)), **from_fields(items)}


def seen(account_id: str = ACCOUNT) -> dict:
    return dict(_seen.get(account_id) or {})


def remember(account_id: str, text: str, items: list[dict] | None = None) -> dict:
    cur = _seen.setdefault(account_id, {})
    new = {**parse(text), **from_fields(items or [])}
    if new:
        cur.update(new)
        cur["ts"] = time.time()
        if new.get("unpublished"):
            cur["had_changes"] = True        # they changed something since the last publish
    return cur


def reset(account_id: str = ACCOUNT) -> None:
    _seen.pop(account_id, None)


def new_call(account_id: str = ACCOUNT) -> None:
    """A new help call: forget what earlier calls' screens showed, so 'already done' means seen in THIS call. And have
    Murf's voice catalog ready before it's needed: the first check of a voice in a call fetched it, and the guide took
    1.6 s instead of ~0.4 s to react to the click that opened the TTS panel (125f6af2, 275 s)."""
    reset(account_id)
    from ..ws import fire  # local import: avoid cycle
    fire(murf.voices("FALCON"))
    fire(murf.voices("GEN2"))


def asr_is_hindi(code: str | None) -> bool:
    return (code or "").lower().startswith("hi")


# ---------------- what the observer checks on every new screen ----------------

async def screen_checks(account_id: str, items: list[dict]) -> list[dict]:
    """Problems visible right now, each said once: a voice that won't work in a live call, or can't speak Hindi."""
    text = _text(items)
    remember(account_id, text, items)
    now = _parse(items)
    if now.get("voice") and now.get("locale"):
        res = await murf.check(now["voice"], now["locale"])
        if not res["ok"] and res["problem"] != "unchecked":
            return [{"key": f"murf:{now['voice']}:{now['locale']}", "say": res["say"]}]
    return []


async def step_check(name: str, items: list[dict], account_id: str = ACCOUNT) -> bool:
    """Is this step visibly done? (guides use "check" for steps a plain text match can't judge)"""
    text = _text(items)
    remember(account_id, text, items)
    now = _parse(items)
    if name == "asr_hindi":
        # What's on screen now wins; otherwise what we saw earlier in this call (they may have closed the panel).
        return asr_is_hindi(now.get("asr_language") or seen(account_id).get("asr_language"))
    if name == "murf_hindi_falcon":
        return bool(re.search(r"Streaming\s*Voices", text) and re.search(r"Hindi\s+-\s+India", text)
                    and not _GEN2_TAB.search(text))
    if name == "published":
        if re.search(r"published successfully", text, re.I):
            return True
        return now.get("unpublished") is False and bool(seen(account_id).get("had_changes"))
    if name == "tts_hindi_voice":
        voice = now.get("voice") or seen(account_id).get("voice")
        locale = now.get("locale") or seen(account_id).get("locale")
        if not (voice and locale):
            return False
        return (await murf.check(voice, locale))["ok"]
    return False


async def remembered(name: str, account_id: str = ACCOUNT) -> bool:
    """Already done, going by what we've seen on their screen earlier in this call (no new screen needed)."""
    cfg = seen(account_id)
    if name == "asr_hindi":
        return asr_is_hindi(cfg.get("asr_language"))
    if name == "tts_hindi_voice":
        return bool(cfg.get("voice") and cfg.get("locale")) and (await murf.check(cfg["voice"], cfg["locale"]))["ok"]
    return False


async def facts(account_id: str = ACCOUNT) -> str:
    """For the AI's prompt: what's verified so far (done / not done), so it never asks to redo finished work."""
    cfg = seen(account_id)
    out = []
    if cfg.get("asr_language"):
        out.append("ears (ASR language) Hindi: DONE" if asr_is_hindi(cfg["asr_language"])
                   else f"ears (ASR language) still '{cfg['asr_language']}': NOT done")
    if cfg.get("voice") and cfg.get("locale"):
        ok = (await murf.check(cfg["voice"], cfg["locale"]))["ok"]
        out.append(f"voice {cfg['voice']} / locale {cfg['locale']}: " + ("DONE (speaks Hindi)" if ok else "NOT done"))
    if cfg.get("unpublished") is not None:
        out.append("published: " + ("NO, unpublished changes" if cfg["unpublished"] else "yes"))
    return "; ".join(out)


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
    """The real test: the setup must be right (as seen on screen + Murf's catalog) and published; then Agora must
    start the PUBLISHED bot (in a private test channel: nobody hears it)."""
    from . import customer_bot  # local import: avoid cycle
    cfg = seen(account_id)
    left: list[tuple[str, str]] = []          # (short line to say, full detail for the report)
    if cfg.get("asr_language") and not asr_is_hindi(cfg["asr_language"]):
        left.append(("The ears are still English: set ASR Language to Hindi.",
                     "its speech recognition is still English: set the ASR Language to Hindi (India)"))
    voice_note = ""
    if cfg.get("voice") and cfg.get("locale"):
        chk = await murf.check(cfg["voice"], cfg["locale"])
        if not chk["ok"] and chk["problem"] != "unchecked":
            short = ("Set Locale to hi-IN." if chk["problem"] == "locale_not_hindi"
                     else "That voice can't speak Hindi: use en-IN-samar with hi-IN.")
            left.append((short, chk["say"]))
        elif chk["ok"]:
            voice_note = f" Voice {chk.get('voiceId', cfg['voice'])} speaks {murf.lang_name(cfg['locale'])} on Murf FALCON."
    if cfg.get("unpublished"):
        left.append(("Not published yet: click Re-Publish Agent.",
                     "the fix isn't published yet: click Re-Publish Agent at the top right, then Re-Publish Agent again"))
    if left:
        return {"passed": False, "fixable": True, "say": f"Almost. {left[0][0]}",
                "detail": "Not ready yet: " + "; ".join(d for _, d in left) + "."}
    res = await customer_bot.check_published(sid)
    if not res.get("started"):
        return {"passed": False, "detail": f"Agora couldn't start your published bot: "
                                           f"{res.get('error') or res.get('status') or 'unknown error'}"}
    ears = " Its ears are set to Hindi." if asr_is_hindi(cfg.get("asr_language")) else ""
    return {"passed": True, "say": "It works! Your bot hears and speaks Hindi.",
            "detail": (f"Agora started your published bot in {res['ms']} milliseconds.{voice_note}{ears}").strip()}


TESTS = {"bot_speaks_hindi": test_bot_speaks_hindi}
