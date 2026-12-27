"""Rebuild the three Ozan card templates from the repository's approved club seal.

The artwork, dimensions, dynamic-layer positions, and original logo are preserved.
Tier styling is generated once, not per Telegram request.
"""
from math import exp
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
W, H = 1440, 900
THEMES = {
    "silver": {
        "base": (18, 21, 26), "edge": (32, 38, 46), "glow": (46, 50, 55),
        "metal": "#DFE6F0", "muted": "#ABB9C9", "shadow": "#5C6A78",
        "plate": "#1A222D", "line": "#8D9BAF", "ornament": "#34404C",
        "range": "LVL 01 – 35", "degree": 1,
    },
    "platinum": {
        "base": (23, 31, 43), "edge": (88, 108, 132), "glow": (118, 149, 175),
        "metal": "#F0F7FF", "muted": "#CEDDEC", "shadow": "#6B849F",
        "plate": "#26394E", "line": "#A8C8E2", "ornament": "#526D89",
        "sheen": .43, "glow_opacity": .40,
        "range": "LVL 36 – 75", "degree": 2,
    },
    "gold": {
        "base": (25, 20, 10), "edge": (81, 60, 23), "glow": (128, 96, 34),
        "metal": "#FFE4A1", "muted": "#E7C57B", "shadow": "#876426",
        "plate": "#30240D", "line": "#B99142", "ornament": "#6D5324",
        "range": "LVL 76 – 100", "degree": 3,
    },
}


def font(size, bold=False, serif=False):
    face = "Serif-Bold" if bold else "Serif-Regular" if serif else "Sans-Regular"
    return ImageFont.truetype(str(ASSETS / "fonts" / f"Noto{face}.ttf"), size)


def build(name, t):
    # A low-frequency diagonal sheen reads like brushed metal without reducing
    # text contrast. Keep the card dark enough to make all dynamic fields clear.
    im = Image.new("RGB", (W, H))
    px = im.load()
    b, e, g = t["base"], t["edge"], t["glow"]
    for y in range(H):
        for x in range(W):
            linear = (0.65 * x / W + 0.35 * (1 - y / H))
            glow = .65 * exp(-(((x - 1070) / 660) ** 2 + ((y - 100) / 440) ** 2))
            sheen = t.get("sheen", .20) * exp(-((x - (1180 - y * .72)) / 180) ** 2)
            a = min(.75, linear * .55 + sheen)
            c = tuple(round(b[i] * (1 - a) + e[i] * a + g[i] * glow * t.get("glow_opacity", .33)) for i in range(3))
            px[x, y] = tuple(min(255, k) for k in c)

    d = ImageDraw.Draw(im)
    metal, muted, shadow, plate, line = (t[k] for k in ("metal", "muted", "shadow", "plate", "line"))
    # Fine ornamental curves form a quiet banknote-guilloche texture only.
    for i in range(15):
        d.arc((-520 + i * 22, 345 + i * 15, 760 + i * 30, 1520 + i * 9), 206, 322, fill=t["ornament"], width=1)
        d.arc((750 + i * 20, 235 + i * 14, 1850 + i * 13, 1350 + i * 8), 46, 190, fill=t["ornament"], width=1)
    # Multiple slim, high-polish rims rather than a chunky border.
    d.rounded_rectangle((20, 20, W-21, H-21), radius=44, outline=shadow, width=2)
    d.rounded_rectangle((30, 30, W-31, H-31), radius=36, outline=line, width=2)
    d.rounded_rectangle((39, 39, W-40, H-40), radius=28, outline=metal, width=1)
    for x, sign in ((75, 1), (1364, -1)):
        d.line((x, 31, x + sign*62, 31), fill=metal, width=3)
        d.line((x, H-31, x + sign*62, H-31), fill=metal, width=3)

    # The Ozanlar Dərnəyi seal is taken directly from the previously approved
    # template; preserve its original artwork and warm brand colours.
    with Image.open(ASSETS / "passport_bg.png") as original:
        seal = original.convert("RGB").crop((1237, 57, 1378, 198))
    mask = Image.new("L", seal.size)
    ImageDraw.Draw(mask).ellipse((0, 0, 140, 140), fill=255)
    d.ellipse((1230, 50, 1385, 205), outline=shadow, width=2)
    im.paste(seal, (1237, 57), mask)

    d.rounded_rectangle((68, 70, 78, 149), radius=5, fill=metal)
    d.text((97, 104), "OZAN KARTI", font=font(62, bold=True), fill=metal, anchor="lm")
    d.text((99, 167), "O Z A N L A R   D Ə R N Ə Y İ", font=font(18), fill=muted, anchor="lm")

    # Tier badge is a static part of the matching template (not user-entered).
    # Different number of polished lozenges makes the levels distinct even
    # independent of colour perception.
    d.rounded_rectangle((895, 69, 1204, 184), radius=20, fill=plate, outline=line, width=1)
    d.rounded_rectangle((902, 76, 1197, 177), radius=15, outline=shadow, width=1)
    for index in range(t["degree"]):
        x = 928 + index * 18
        d.polygon(((x, 96), (x + 8, 104), (x, 112), (x - 8, 104)), fill=metal, outline=muted)
    d.text((1190, 106), name.upper(), font=font(35, bold=True), fill=metal, anchor="rm")
    d.text((1190, 149), t["range"], font=font(19), fill=muted, anchor="rm")
    d.line((79, 212, 1362, 212), fill=line, width=1)
    d.line((79, 212, 520, 212), fill=metal, width=2)

    # Portrait remains 300 × 326 with existing mask and coordinates.
    d.rounded_rectangle((81, 253, 405, 604), radius=25, fill=plate, outline=line, width=2)
    d.rounded_rectangle((89, 261, 397, 596), radius=19, outline=metal, width=1)
    d.text((243, 642), "#OD-2026", font=font(28, bold=True), fill=metal, anchor="mm")
    d.line((132, 676, 355, 676), fill=line, width=1)
    d.text((243, 703), "CULTURE", font=font(20), fill=muted, anchor="mm")

    d.text((450, 258), "TELEGRAM · NİCK", font=font(18), fill=muted, anchor="lm")
    d.line((450, 367, 1355, 367), fill=shadow, width=1)
    d.rounded_rectangle((431, 447, 1358, 620), radius=22, fill=plate, outline=line, width=1)
    for x in (740, 1054):
        d.line((x, 473, x, 598), fill=shadow, width=1)
    for x, label in ((465, "OZAN SKORU / XP"), (765, "CULTURE QƏLƏBƏSİ"), (1080, "KÜLTÜR IQ %")):
        d.text((x, 484), label, font=font(20), fill=muted, anchor="lm")
    d.text((450, 653), "NAİLİYYƏTLƏR", font=font(25, bold=True), fill=metal, anchor="lm")
    d.line((79, 810, 1361, 810), fill=line, width=1)
    d.text((1360, 839), "@ozanlaraz", font=font(26, bold=True), fill=metal, anchor="rm")
    return im


def main():
    for name, theme in THEMES.items():
        path = ASSETS / f"passport_bg_{name}.png"
        build(name, theme).save(path, "PNG", optimize=True)
        print(path.name, path.stat().st_size)


if __name__ == "__main__":
    main()
