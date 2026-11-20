"""Understanding the common short things a first-time customer says, instantly and without the model.

A new user says the same few things again and again: "ruko" (wait), "kahan hai?" (where is it?), "samajh nahi aaya"
(I don't get it), "ho gaya" (done), "haan" / "nahi". Recognising them locally (English, Hinglish and Hindi script)
means the AI answers in a fraction of a second and stays in charge of the conversation; anything longer or different
still goes to Claude.
"""
import re

MAX_WORDS = 8           # only short utterances are taken as one of these (a longer sentence is a real question)

_WHERE = re.compile(
    r"\b(kahan|kahaan|kaha|kidhar|kidar)\b|\bdikh\s*(nahi|nahin|na)\b|\b(nahi|nahin)\s*dikh|\bmil\s*(nahi|nahin)\b|"
    r"\b(nahi|nahin)\s*mil|\bdikh\s*(raha|rahi)\s*(nahi|nahin)\b|\bpoint\s*(kar|karo|kariye|kijiye|kar\s*do)\b|"
    r"कहाँ|कहां|किधर|दिख\s*नहीं|नहीं\s*दिख|दिख\s*(रहा|रही)\s*नहीं|मिल\s*नहीं|नहीं\s*मिल|पॉइंट|पोइंट", re.I)
_WAIT = re.compile(
    r"\b(ruko|rukiye|rukie|ruk\s*jao|ruk\s*jaiye|ek\s*(minute|min|mint|second|sec|sekand)|wait|hold\s*on|"
    r"one\s*(sec|second|minute|moment)|just\s*a\s*(sec|second|minute|moment)|give\s*me\s*a\s*(sec|second|minute))\b|"
    r"रुको|रुकिए|रुक\s*जाओ|एक\s*(मिनट|सेकंड)", re.I)
_CONFUSED = re.compile(
    r"\b(samajh|samjh|samjha|samjhi|samaj)\s*(nahi|nahin|na)\b|\b(nahi|nahin)\s*(samajh|samjh|samjha|samjhi)|"
    r"\bkuch\s*samajh|didn'?t\s*(get|understand|catch)|don'?t\s*(get|understand)|not\s*clear|confus|"
    r"\bkya\s*matlab|\bmatlab\s*kya|what\s*do\s*you\s*mean|"
    # "show me / guide me properly / do it by showing": they want to SEE it (the pointer is drawn)
    r"\bdikha(o|iye|ke|kar|na|\s*do)?\b|\bshow\s*me\b|\bguide\s*(me|kar)\b|\b(properly|achhe\s*se)\s*(samjha|bata|guide)|"
    r"\bsamjha(o|iye|\s*do|\s*ke)\b|"
    r"समझ\s*नहीं|समझा\s*नहीं|समझी\s*नहीं|क्या\s*मतलब|दिखा(ओ|इए|\s*के|\s*दो)?|समझाओ|समझाइए", re.I)
_DONE = re.compile(
    r"\b(ho\s*gaya|ho\s*gya|hogaya|kar\s*diya|kar\s*liya|kardiya|done|did\s*it|finished|i\s*clicked|closed\s*it|"
    r"band\s*kar\s*diya|band\s*ho\s*gaya)\b|हो\s*गया|कर\s*दिया|कर\s*लिया|बंद\s*कर\s*दिया", re.I)

# Devanagari words end in vowel signs, which aren't "word" characters to `\b`: their end is "no more Devanagari".
_DEVA_END = r"(?![\u0900-\u097F])"
_YES = re.compile(
    r"^\W*(?:(?:yes|yeah|yep|yup|ya|yah|right|correct|exactly|true|sure|ok(?:ay)?|haan?|ha+|haa+n|ji|jee|ji\s*haan?|"
    r"bilkul|sahi|sahi\s*hai|haan\s*ji|wahi|yahi|same|that'?s\s*(?:it|right|correct)|yes\s*(?:it\s*is|exactly))\b|"
    r"(?:जी\s*हाँ|जी\s*हां|हाँ|हां|जी|बिल्कुल|सही|वही|यही)" + _DEVA_END + ")", re.I)
_NO = re.compile(
    r"^\W*(?:(?:no|nope|nah|not\s*(?:really|exactly|quite)|nahi|nahin|na|galat|alag|different)\b|"
    r"(?:नहीं|नही|ना|गलत|अलग)" + _DEVA_END + ")", re.I)


# "Guide me through the arrows" / "visually, like with arrows" / "can you show me" / "dikha ke batao" / "तीर से
# बताओ": they want to SEE each step. Any length of sentence (b1ec54af: ten words, so the short-phrase check missed it).
_VISUAL = re.compile(
    r"\barrows?\b|\bvisual(ly)?\b|\bshow\s+me\b|\bshow\s+(it|that|where)\b|\bpoint\s+(me|it|out|at|to)\b|"
    r"\bpin\s*point|\bhighlight|\bmark\s+it\b|\bcircle\s+it\b|"
    r"\bdikha(o|iye|ke|kar|na|\s*do)?\b|\bdikhao\b|\bpoint\s*(kar|karo|kariye|kijiye|kar\s*do)\b|"
    r"तीर|एरो|दिखा(ओ|इए|\s*के|\s*दो|कर)?|हाइलाइट|निशान|पॉइंट|पोइंट", re.I)


def wants_visual(text: str) -> bool:
    """They asked to be shown on their screen (arrows, pointing, highlighting), in any words."""
    return bool(_VISUAL.search(text or ""))


# "I want real-person support" / "you are not able to assist me" / "insaan se baat karao": call the specialist at
# once, without waiting for the model (Rujal: "as soon as the person says it, immediately call that person"). Not
# the bare word "agent": on Agora's console that means an AI agent ("create an agent").
_HUMAN = re.compile(
    r"\b(real|actual|live|proper)[\s-]+(person|persons|people|human|humans|support|agent|executive)\b|"
    r"\bhuman\s+(being|support|agent|help|assistance)\b|"
    r"\b(talk|speak|connect|transfer|put)\w*\s+(me\s+)?(to|with|through\s+to)\s+(a\s+|an\s+|some\s+|your\s+)?"
    r"(human|person|someone|somebody|specialist|representative|executive|engineer|expert|manager|team)\b|"
    r"\b(want|need|get|call|bring)\s+(me\s+)?(a\s+|an\s+|some\s+|in\s+a\s+)?(human|person|specialist|representative)\b|"
    r"\bsomeone\s+from\s+(your|the)\s+team\b|"
    r"\b(you|you're|you\s+are|ai|it)\s*(are\s+|is\s+)?(not\s+able|unable|can'?t|cannot|couldn'?t|aren'?t\s+able|"
    r"isn'?t\s+able|not\s+capable)\s+(of\s+)?(to\s+)?(help|assist|support|solv|fix|figur)\w*|"
    r"\b(i'?m|i\s+am)\s+(not\s+able|unable)\s+to\s+(assist|help)\s+you\b|"   # said the other way round
    r"\b(you're|you\s+are)\s+not\s+(helping|helpful|useful)\b|"
    r"\b(insaan|insan|aadmi|banda|bande)\s+(se|ko)\b|\b(kisi|asli|real)\s+(insaan|insan|aadmi|bande|person)\b|"
    r"\b(madad|help)\s+(nahi|nahin)\s+(kar\s*)?(pa|sak)|"
    r"इंसान|किसी\s*व्यक्ति|असली\s*(व्यक्ति|आदमी)|मदद\s*नहीं\s*कर\s*(पा|सक)", re.I)
_ASKS_IF_HUMAN = re.compile(r"\b(are|r)\s+(you|u)\s+(a\s+)?(real|human|person|bot|ai|robot)\b", re.I)


def wants_human(text: str) -> bool:
    """They asked for a real person, or said the AI can't help them: bring the specialist in now."""
    t = text or ""
    return bool(_HUMAN.search(t)) and not (_ASKS_IF_HUMAN.search(t) and not re.search(
        r"\b(talk|speak|connect|transfer|want|need)\b", t, re.I))


def words(text: str) -> int:
    return len((text or "").split())


def classify(text: str) -> str | None:
    """'where' | 'wait' | 'confused' | 'done' | None. Only for short utterances."""
    t = (text or "").strip()
    if not t or words(t) > MAX_WORDS:
        return None
    if _WHERE.search(t):
        return "where"
    if _CONFUSED.search(t):
        return "confused"
    if _WAIT.search(t):
        return "wait"
    if _DONE.search(t) and not re.search(r"\bkya\b|\bkyu\b|क्या|क्यों|\?", t, re.I):
        return "done"                     # ("kya ho gaya?" is "what happened?", not "done")
    return None


def yes_no(text: str) -> str | None:
    """'yes' | 'no' | None, for a reply to a yes/no question (in English, Hinglish or Hindi)."""
    t = (text or "").strip()
    if not t:
        return None
    if _NO.search(t):
        return "no"
    if _YES.search(t):
        return "yes"
    return None


# What the AI says back. Hindi in Devanagari, no gendered verbs.
LINES: dict[str, dict[str, str]] = {
    "wait": {"en": "Sure, take your time. I'm right here.", "hi": "जी, आराम से। मैं यहीं हूँ।"},
    "confused": {"en": "No problem, let me show you.", "hi": "कोई बात नहीं, ये देखिए।"},
    "look": {"en": "Look at the red circle on your screen.", "hi": "अपनी स्क्रीन पर लाल गोला देखिए।"},
    "not_yet": {"en": "Not quite yet.", "hi": "अभी नहीं हुआ।"},
    "pointing": {"en": "Okay, pointing at it now.", "hi": "ठीक है, ये देखिए, लाल गोले में।"},
    "confirm_again": {"en": "Is that the problem? Just say yes or no.", "hi": "क्या यही दिक्कत है? बस हाँ या ना बोलिए।"},
    "continue": {"en": "Let's continue.", "hi": "चलिए, आगे बढ़ते हैं।"},
    "human": {"en": "Of course. I'm calling a specialist from our team right now. I'll stay with you and keep "
                    "listening until they join.",
              "hi": "जी, हमारी टीम के एक्सपर्ट को अभी कॉल किया जा रहा है। जब तक वो जुड़ते नहीं, मैं यहीं हूँ।"},
    "human_coming": {"en": "The specialist is already on the way. I'm right here with you until they join.",
                     "hi": "एक्सपर्ट आ रहे हैं। जब तक वो जुड़ते नहीं, मैं यहीं हूँ।"},
}


async def line(key: str, lang: str | None) -> str:
    from .. import i18n
    table = LINES.get(key, {})
    if i18n.is_english(lang):
        return table.get("en", "")
    base = (lang or "en").split("-")[0]
    return table.get(base) or await i18n.translate(table.get("en", ""), lang)
