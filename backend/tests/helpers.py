import io

from PIL import Image, ImageDraw, ImageFont

FONT = "/System/Library/Fonts/Supplemental/Arial.ttf"


def screen(lines: list[str], title: bool = False) -> bytes:
    """A fake screen. title=True draws the first line as a big page heading (like a real page's h1)."""
    img = Image.new("RGB", (1280, 720), "white")
    d = ImageDraw.Draw(img)
    f = ImageFont.truetype(FONT, 28)
    big = ImageFont.truetype(FONT, 44)
    for i, t in enumerate(lines):
        d.text((60, 60 + i * 70), t, fill="black", font=big if title and i == 0 else f)
    out = io.BytesIO()
    img.save(out, "JPEG", quality=90)
    return out.getvalue()
