import io

from PIL import Image, ImageDraw, ImageFont

FONT = "/System/Library/Fonts/Supplemental/Arial.ttf"


def screen(lines: list[str]) -> bytes:
    img = Image.new("RGB", (1280, 720), "white")
    d = ImageDraw.Draw(img)
    f = ImageFont.truetype(FONT, 28)
    for i, t in enumerate(lines):
        d.text((60, 60 + i * 70), t, fill="black", font=f)
    out = io.BytesIO()
    img.save(out, "JPEG", quality=90)
    return out.getvalue()
