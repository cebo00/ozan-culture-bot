import logging
from functools import lru_cache
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from config import BRAND, ROOT

from .models import CATEGORIES

ASSETS = ROOT / "assets"
INK = "#702638"
GOLD = "#B39A6A"
CREAM = "#F5EFE3"


@lru_cache(96)
def font(size, face="Serif-Bold"):
    return ImageFont.truetype(str(ASSETS / "fonts" / f"Noto{face}.ttf"), size)


def center(draw, y, text, size, face="Serif-Bold", color=INK, width=890):
    text = " ".join(text.split())
    while size > 29 and draw.textlength(text, font=font(size, face)) > width:
        size -= 2
    f = font(size, face)
    if draw.textlength(text, font=f) > width:
        while text and draw.textlength(text + "…", font=f) > width:
            text = text[:-1]
        text += "…"
    draw.text((540, y), text, font=f, anchor="mm", fill=color)


def frame():
    im = Image.new("RGB", (1080, 1350), CREAM)
    draw = ImageDraw.Draw(im)
    draw.rectangle((38, 38, 1042, 1312), outline=GOLD, width=3)
    draw.rectangle((50, 50, 1030, 1300), outline=INK, width=2)
    center(draw, 118, BRAND, 48)
    draw.line((100, 177, 980, 177), fill=GOLD, width=2)
    return im, draw


def encoded(im):
    out = BytesIO()
    im.save(out, format="JPEG", quality=93)
    out.name = "ozan.jpg"
    out.seek(0)
    return out


def media_path(media):
    return ASSETS / "media" / Path(media["file"]).name


def winner_card(q, winner, points):
    im, draw = frame()
    center(
        draw,
        236,
        CATEGORIES[q["category"]].split(" ", 1)[1] + "   /   Turun qalibi",
        37,
        "Sans-Regular",
    )
    center(draw, 353, winner, 82)
    artwork = q.get("media")
    try:
        src = media_path(artwork) if artwork else ASSETS / "avatar.jpg"
        with Image.open(src) as original:
            picture = ImageOps.contain(original.convert("RGB"), (866, 475))
            im.paste(picture, ((1080 - picture.width) // 2, 660 - picture.height // 2))
    except OSError:
        logging.getLogger(__name__).warning("Missing card image")
        center(draw, 660, "Mədəniyyət Ovçusu", 64)
    center(draw, 984, q["answers"]["title"][0], 58)
    creator = (q["answers"] | q["bonus"]).get("creator")
    if creator:
        center(draw, 1066, creator[0], 42, "Serif-Regular")
    draw.line((266, 1130, 814, 1130), fill=GOLD, width=2)
    center(draw, 1210, f"+{points} xal", 66)
    return encoded(im)


def daily_card(item):
    im, draw = frame()
    center(draw, 280, "Günün mədəniyyəti", 62)
    text = item["text"]
    for size in range(52, 28, -2):
        f = font(size, "Serif-Regular")
        lines = [""]
        for token in text.split():
            new = (lines[-1] + " " + token).strip()
            if draw.textlength(new, font=f) > 835:
                lines.append(token)
            else:
                lines[-1] = new
        if len(lines) * (size + 16) <= 600:
            break
    for i, line in enumerate(lines[:13]):
        center(
            draw,
            int(705 + (i - (len(lines) - 1) / 2) * (size + 16)),
            line,
            size,
            "Serif-Regular",
        )
    draw.line((320, 1100, 760, 1100), fill=GOLD, width=2)
    center(draw, 1190, "@ozanculture_bot", 35, "Sans-Regular")
    return encoded(im)
