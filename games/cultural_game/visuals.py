"""Pillow templates for the Ozanlar Culture family of Telegram cards."""

import logging
from functools import lru_cache
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from config import ROOT

from .models import CATEGORIES, context, primary

ASSETS = ROOT / "assets"
INK = "#720f16"
CREAM = "#ffe1b0"


@lru_cache(96)
def font(size, face="Serif-Bold"):
    return ImageFont.truetype(str(ASSETS / "fonts" / f"Noto{face}.ttf"), size)


def fit(draw, text, size, face, width, minimum=32):
    text = " ".join(text.split())
    while size > minimum and draw.textlength(text, font=font(size, face)) > width:
        size -= 2
    f = font(size, face)
    if draw.textlength(text, font=f) > width:
        while text and draw.textlength(text + "…", font=f) > width:
            text = text[:-1]
        text += "…"
    return text, f


def center(draw, y, text, size, face="Serif-Bold", color=INK, width=895):
    text, f = fit(draw, text, size, face, width)
    draw.text((540, y), text, font=f, anchor="mm", fill=color)


def divider(draw, y):
    for x1, x2 in [(110, 494), (586, 970)]:
        draw.line((x1, y, x2, y), fill=INK, width=2)
    draw.polygon(
        [
            (540, y - 23),
            (545, y - 5),
            (561, y),
            (545, y + 5),
            (540, y + 23),
            (535, y + 5),
            (519, y),
            (535, y - 5),
        ],
        fill=INK,
    )


@lru_cache(maxsize=1)
def stationery():
    paper = Image.new("RGB", (1080, 1350), CREAM)
    # The wordmark and laurels come from the same master as the bot avatar.
    with Image.open(ASSETS / "avatar.jpg") as logo:
        header = (
            logo.convert("RGB")
            .resize((1080, 1080), Image.Resampling.LANCZOS)
            .crop((0, 0, 1080, 510))
        )
    mask = Image.new("L", header.size, 0)
    ImageDraw.Draw(mask).polygon(
        [
            (0, 0),
            (1080, 0),
            (1080, 510),
            (824, 510),
            (881, 392),
            (199, 392),
            (255, 510),
            (0, 510),
        ],
        fill=255,
    )
    # Continue the same paper tone under the header and around the text.
    strip = header.crop((0, 54, 1080, 68)).resize(
        (1080, 1318), Image.Resampling.BILINEAR
    )
    paper.paste(strip)
    paper.paste(header, (0, 0), mask)
    draw = ImageDraw.Draw(paper)
    draw.line([(28, 505), (28, 1318), (1055, 1318), (1055, 505)], fill=INK, width=5)
    divider(draw, 1200)
    center(draw, 1253, "@ozanculture_bot", 33, "Sans-Regular")
    return paper


def frame(label):
    im = stationery().copy()
    draw = ImageDraw.Draw(im)
    center(draw, 456, label, 40, "Sans-Regular", width=555)
    divider(draw, 518)
    return im, draw


def encoded(im):
    out = BytesIO()
    im.save(out, format="JPEG", quality=91)
    out.name = "ozan.jpg"
    out.seek(0)
    return out


def media_path(media):
    return ASSETS / "media" / Path(media["file"]).name


def result_card(q, winners):
    category = CATEGORIES[q["category"]].split(" ", 1)[1]
    im, draw = frame(category + "   /   Turun nəticəsi")
    image = None
    if artwork := q.get("media"):
        try:
            with Image.open(media_path(artwork)) as original:
                image = ImageOps.contain(original.convert("RGB"), (820, 305))
        except OSError:
            logging.getLogger(__name__).warning("Missing artwork")
    if image:
        x = (1080 - image.width) // 2
        im.paste(image, (x, 563))
    center(draw, 938 if image else 702, primary(q), 60 if image else 82, width=925)
    if detail := context(q):
        center(
            draw, 1017 if image else 845, detail, 44 if image else 51, "Serif-Regular"
        )
    if len(winners) == 1:
        winner = winners[0]
        caption = f"{winner['name']}   ·   +{winner['points']} xal"
    else:
        caption = f"{len(winners)} nəfər düzgün tapdı"
    center(draw, 1113 if image else 1040, caption, 49)
    return encoded(im)


def podium_card(rows, rounds):
    top = rows[0]["score"]
    n = sum(row["score"] == top for row in rows)
    title = "Yarışın qalibi" if n == 1 else "Ortaq qaliblər"
    im, draw = frame(f"{title}   /   {rounds} tur")
    center(draw, 652, f"{top} xal", 97)
    for i, row in enumerate(rows[: min(3, n)]):
        y = 934 + (i - (min(3, n) - 1) / 2) * 114
        center(draw, int(y), row["name"], 82 if n == 1 else 66)
    if n > 3:
        center(draw, 1136, f"və daha {n - 3} qalib", 37, "Sans-Regular")
    return encoded(im)


def daily_card(item):
    im, draw = frame("Günün faktı")
    for size in range(56, 28, -2):
        f = font(size, "Serif-Regular")
        lines = [""]
        for token in item["text"].split():
            new = (lines[-1] + " " + token).strip()
            if draw.textlength(new, font=f) > 855:
                lines.append(token)
            else:
                lines[-1] = new
        if len(lines) * (size + 16) <= 596:
            break
    for i, line in enumerate(lines[:13]):
        center(
            draw,
            int(860 + (i - (len(lines) - 1) / 2) * (size + 16)),
            line,
            size,
            "Serif-Regular",
        )
    return encoded(im)
