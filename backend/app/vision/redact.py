"""Privacy masking: secrets on the customer's screen never leave the frame pipeline.

Runs on every frame right after OCR, before the frame is stored, shown, sent to Claude, attached to a ticket or
put in a report. Matching text is replaced by [hidden] and its box is blurred in the image.

Keys pages (keys_page): a page that is there to show keys (Agora's project App ID / Certificate, its RESTful API keys,
Murf's or anyone's API keys page) is known from the tab's address (the extension reports it before the frame
arrives), the address bar on the shared screen, or the labels on it. There every key-looking value is hidden
(strict=True), also a key the OCR read in two pieces, which the normal rules would miss.
"""
import io
import re

from PIL import Image, ImageFilter

HIDDEN = "[hidden]"

_SECRET_PATTERNS = [
    re.compile(r"\bsk-[A-Za-z0-9_\-]{12,}"),                    # OpenAI / Anthropic style keys
    re.compile(r"\bxox[abprs]-[A-Za-z0-9\-]{10,}"),             # Slack tokens
    re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),               # AWS access keys
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"),                # GitHub tokens
    re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}"),                   # Google API keys
    re.compile(r"\b(?:sk|pk|rk)_(?:live|test)_[A-Za-z0-9]{10,}"),  # Stripe keys
    re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"),  # JWTs
    re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b"),                   # Indian PAN
    re.compile(r"(?<![\d ])\d{4} ?\d{4} ?\d{4}(?! ?\d)"),          # Aadhaar (exactly 12 digits)
    re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b"),            # IBAN
]
_LONG_TOKEN = re.compile(r"\b(?=[A-Za-z0-9_\-+/=]*\d)(?=[A-Za-z0-9_\-+/=]*[A-Za-z])[A-Za-z0-9_\-+/=]{28,}\b")
_CARD = re.compile(r"\b(?:\d[ \-]?){13,19}\b")
# "certificate": Agora's App Certificate. OCR can read a 32-character certificate in two 16-character pieces, too short
# for _LONG_TOKEN, and nothing else hid them.
_SECRET_LABEL = re.compile(r"\b(password|passcode|secret|token|api[\s_-]?key|private key|certificate|cvv|cvc|pin)\b",
                           re.I)
# On a keys page only: the ids printed next to the keys, and any 12+ letters-and-digits run (a piece of a key).
_STRICT_LABEL = re.compile(r"\b(app\s?id|customer\s?id|client\s?id|key\s?id|access\s?key|secret\s?key|signing\s?key)\b",
                           re.I)
_STRICT_TOKEN = re.compile(r"(?<![A-Za-z0-9_\-])(?=[A-Za-z0-9_\-]*\d)(?=[A-Za-z0-9_\-]*[A-Za-z])[A-Za-z0-9_\-]{12,}"
                           r"(?![A-Za-z0-9_\-])")

# Keys pages. By address: a path naming keys, credentials, tokens or secrets.
_KEY_URL = re.compile(r"(?<![a-z])(api[-_]?keys?|keys|credentials?|tokens?|secrets?|restful)(?![a-z])", re.I)
_URL_IN_TEXT = re.compile(r"\b(?:[a-z0-9-]+\.)+[a-z]{2,}/\S*", re.I)       # the address bar, read off the screen
# By what the page shows.
_KEY_SCREENS = [
    (re.compile(r"\bAPP_?CERTIFICATE\b|\bApp\s?ID\b[\s\S]{0,400}\bCertificate\b|\bCertificate\b[\s\S]{0,400}\bApp\s?ID\b",
                re.I), "Agora project keys"),
    (re.compile(r"\bCustomer\s?(?:ID|Secret)\b", re.I), "Agora RESTful API keys"),
    (re.compile(r"\bAPI\s?keys?\b[\s\S]{0,600}\b(?:revoke|last used|secret key|key name|copy key|never expires)\b", re.I),
     "API keys page"),
]


def keys_page(url: str = "", text: str = "") -> str:
    """'' or a short name of the keys page this is (shown on the meeting page, and in the call's events)."""
    for u in [url or ""] + _URL_IN_TEXT.findall(text or ""):
        rest = u.split("://", 1)[-1]
        host, _, path = rest.partition("/")
        if path and _KEY_URL.search(path):
            host = host.lower().removeprefix("www.")
            return ("Murf API keys" if host.endswith("murf.ai") else
                    "Agora credentials" if host.endswith("agora.io") else f"Keys page ({host})")
    for rx, name in _KEY_SCREENS:
        if rx.search(text or ""):
            return name
    return ""


def _label(text: str, strict: bool):
    return _SECRET_LABEL.search(text) or (_STRICT_LABEL.search(text) if strict else None)


def _luhn(digits: str) -> bool:
    d = [int(c) for c in digits][::-1]
    total = sum(d[0::2]) + sum(sum(divmod(2 * x, 10)) for x in d[1::2])
    return total % 10 == 0


def mask_text(text: str, strict: bool = False) -> tuple[str, int]:
    """Replace secrets in a string. Returns (masked text, number of secrets). strict: on a keys page."""
    n = 0

    def sub(m):
        nonlocal n
        n += 1
        return HIDDEN

    out = text or ""
    for p in _SECRET_PATTERNS:
        out = p.sub(sub, out)

    def card(m):
        nonlocal n
        digits = re.sub(r"\D", "", m.group(0))
        if 13 <= len(digits) <= 19 and _luhn(digits):
            n += 1
            return HIDDEN
        return m.group(0)
    out = _CARD.sub(card, out)
    out = _LONG_TOKEN.sub(sub, out)
    if strict:
        out = _STRICT_TOKEN.sub(sub, out)
    return out, n


def _right_of(label: dict, items: list[dict]) -> list[int]:
    """Indexes of OCR items on the same line to the right of a label (the value of 'Password: ...')."""
    lx, ly, lw, lh = label["box"]
    out = []
    for i, it in enumerate(items):
        x, y, w, h = it["box"]
        same_line = abs((y + h / 2) - (ly + lh / 2)) < max(lh, h) * 0.7
        below = 0 < y - (ly + lh) < lh * 2.2 and abs(x - lx) < lw * 2       # value under the label
        if it is not label and ((same_line and lx + lw <= x < lx + lw + 900) or below):
            out.append(i)
    return out


def redact(items: list[dict], strict: bool = False) -> tuple[list[dict], list[list[int]]]:
    """Mask secrets in OCR items. Returns (new items, boxes to blur). strict: on a keys page (keys_page)."""
    items = [dict(it) for it in items]
    boxes: list[list[int]] = []
    hide: set[int] = set()
    for i, it in enumerate(items):
        masked, n = mask_text(it["text"], strict)
        if n:
            hide.add(i)
        label = _label(it["text"], strict)
        if label:
            rest = it["text"][label.end():].strip(" :=-")
            if len(rest) >= 4:            # "Password: hunter2" in one OCR item
                hide.add(i)
            else:
                hide.update(j for j in _right_of(it, items) if not _label(items[j]["text"], strict))
    for i in hide:
        it = items[i]
        label = _label(it["text"], strict)
        if label and len(it["text"][label.end():].strip(" :=-")) >= 4:
            it["text"] = it["text"][:label.end()] + ": " + HIDDEN
        else:
            masked, n = mask_text(it["text"], strict)
            it["text"] = masked if n else HIDDEN
        boxes.append(it["box"])
    return items, boxes


def blur(jpeg: bytes, boxes: list[list[int]]) -> bytes:
    if not boxes:
        return jpeg
    img = Image.open(io.BytesIO(jpeg)).convert("RGB")
    for x, y, w, h in boxes:
        pad = 4
        area = (max(0, x - pad), max(0, y - pad), min(img.width, x + w + pad), min(img.height, y + h + pad))
        if area[2] <= area[0] or area[3] <= area[1]:
            continue
        region = img.crop(area).filter(ImageFilter.GaussianBlur(12)).filter(ImageFilter.BoxBlur(8))
        img.paste(region, area[:2])
    out = io.BytesIO()
    img.save(out, "JPEG", quality=82)
    return out.getvalue()
