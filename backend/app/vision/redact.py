"""Privacy masking: secrets on the customer's screen never leave the frame pipeline.

Runs on every frame right after OCR, before the frame is stored, shown, sent to Claude, attached to a ticket or
put in a report. Matching text is replaced by [hidden] and its box is blurred in the image.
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
_SECRET_LABEL = re.compile(r"\b(password|passcode|secret|token|api[\s_-]?key|private key|cvv|cvc|pin)\b", re.I)


def _luhn(digits: str) -> bool:
    d = [int(c) for c in digits][::-1]
    total = sum(d[0::2]) + sum(sum(divmod(2 * x, 10)) for x in d[1::2])
    return total % 10 == 0


def mask_text(text: str) -> tuple[str, int]:
    """Replace secrets in a string. Returns (masked text, number of secrets)."""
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


def redact(items: list[dict]) -> tuple[list[dict], list[list[int]]]:
    """Mask secrets in OCR items. Returns (new items, boxes to blur)."""
    items = [dict(it) for it in items]
    boxes: list[list[int]] = []
    hide: set[int] = set()
    for i, it in enumerate(items):
        masked, n = mask_text(it["text"])
        if n:
            hide.add(i)
        label = _SECRET_LABEL.search(it["text"])
        if label:
            rest = it["text"][label.end():].strip(" :=-")
            if len(rest) >= 4:            # "Password: hunter2" in one OCR item
                hide.add(i)
            else:
                hide.update(j for j in _right_of(it, items) if not _SECRET_LABEL.search(items[j]["text"]))
    for i in hide:
        it = items[i]
        label = _SECRET_LABEL.search(it["text"])
        if label and len(it["text"][label.end():].strip(" :=-")) >= 4:
            it["text"] = it["text"][:label.end()] + ": " + HIDDEN
        else:
            masked, n = mask_text(it["text"])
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
