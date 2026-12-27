"""Pillow templates for the OzanCulture family of Telegram cards."""

import logging
from functools import lru_cache
from io import BytesIO

from PIL import Image, ImageDraw, ImageFont, ImageOps

from config import ROOT
from culture.visual_media import materialized

from .models import category_label, context, primary

ASSETS = ROOT / "assets"
INK = "#720f16"
CREAM = "#fff0d4"
GOLD = "#bd802e"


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
    draw = ImageDraw.Draw(paper)
    draw.rectangle((27, 27, 1052, 1322), outline=INK, width=5)
    draw.rectangle((39, 39, 1040, 1310), outline=GOLD, width=2)
    # Keep the entire circular seal legible across all three card formats.
    size = 354
    with Image.open(ASSETS / "avatar.jpg") as logo:
        seal = logo.convert("RGB").resize((size, size), Image.Resampling.LANCZOS)
    mask = Image.new("L", seal.size)
    ImageDraw.Draw(mask).ellipse((2, 2, size - 4, size - 4), fill=255)
    paper.paste(seal, (540 - size // 2, 62), mask)
    for x, end in [(115, 320), (965, 760)]:
        draw.line((x, 239, end, 239), fill=GOLD, width=3)
        draw.polygon([(end, 225), (end + 9, 239), (end, 253), (end - 9, 239)], fill=INK)
    divider(draw, 1200)
    center(draw, 1253, "@ozanculture_bot", 33, "Sans-Regular")
    return paper


def frame(label):
    im = stationery().copy()
    draw = ImageDraw.Draw(im)
    center(draw, 458, label, 40, "Sans-Regular", width=890)
    divider(draw, 518)
    return im, draw


def encoded(im):
    out = BytesIO()
    im.save(out, format="JPEG", quality=91)
    out.name = "ozan.jpg"
    out.seek(0)
    return out


def media_path(media):
    return materialized(media)


def result_card(q, winners):
    category = category_label(q["category"]).split(" ", 1)[-1]
    im, draw = frame(category + "   /   Turun nəticəsi")
    image = None
    if artwork := q.get("media"):
        try:
            with Image.open(media_path(artwork)) as original:
                image = ImageOps.contain(original.convert("RGB"), (820, 305))
        except (OSError, ValueError):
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
