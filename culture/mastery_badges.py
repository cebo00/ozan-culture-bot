"""Native Pillow engravings for the Ozan card's best three specialties."""
from games.cultural_game.visuals import fit, font

FINISHES = {
    1: ("#D2A778", "#422D1F", "#FFE1C5"),
    2: ("#D6E5EE", "#283A46", "#F1F8FF"),
    3: ("#E8C779", "#473410", "#FFF1BD"),
}


def medallion(d, cx, cy, category, rank):
    edge, face, gleam = FINISHES[rank]

    def box(x0, y0, x1, y1):
        return (cx + x0, cy + y0, cx + x1, cy + y1)

    def line(points, width=2):
        d.line([(cx + x, cy + y) for x, y in points], fill=gleam, width=width, joint="curve")

    d.ellipse(box(-33, -31, 37, 39), fill="#211A0B")
    d.ellipse(box(-35, -35, 35, 35), fill=face, outline=edge, width=2)
    d.ellipse(box(-30, -30, 30, 30), outline=edge, width=1)
    d.arc(box(-33, -33, 33, 33), 208, 320, fill=gleam, width=3)
    if category == "film":
        d.rounded_rectangle(box(-18, -13, 18, 13), radius=3, outline=gleam, width=2)
        line([(-11, -13), (-11, 13)])
        line([(11, -13), (11, 13)])
        for dy in (-7, 1, 9):
            d.rectangle(box(-15, dy-2, -13, dy), fill=gleam)
            d.rectangle(box(13, dy-2, 15, dy), fill=gleam)
        d.polygon([(cx-4, cy-6), (cx+7, cy), (cx-4, cy+6)], fill=gleam)
    elif category == "history":
        d.rounded_rectangle(box(-12, -15, 12, 15), radius=3, outline=gleam, width=2)
        for y in (-16, 9):
            d.rounded_rectangle(box(-16, y, 16, y+7), radius=3, fill=face, outline=gleam, width=2)
        for dy in (-4, 1, 6):
            line([(-7, dy), (7, dy)])
    elif category == "aphorisms":
        for x in (-12, 5):
            d.rounded_rectangle(box(x, -13, x+9, -2), radius=2, fill=gleam)
            line([(x+7, -2), (x+4, 7), (x, 11)], 3)
        line([(-14, 16), (14, 16)], 2)
    elif category == "animals":
        d.ellipse(box(-12, 0, 12, 18), fill=gleam)
        for x, y in ((-14, -5), (-5, -13), (5, -13), (14, -5)):
            d.ellipse(box(x-4, y-6, x+4, y+5), fill=gleam)
    elif category == "flags":
        line([(-12, 18), (-12, -17)], 3)
        line([(-10, -15), (16, -11), (10, -3), (16, 4), (-10, 1), (-10, -15)])
    elif category == "literature":
        line([(0, 13), (-16, 8), (-16, -13), (0, -8), (16, -13), (16, 8), (0, 13)])
        line([(0, -8), (0, 13)])
        for y in (-7, -1, 5):
            line([(-12, y-1), (-4, y+1)], 1)
            line([(4, y+1), (12, y-1)], 1)
    elif category == "art":
        d.ellipse(box(-17, -14, 17, 15), outline=gleam, width=2)
        d.ellipse(box(5, 4, 14, 12), fill=face, outline=gleam)
        for x, y in ((-8, -7), (2, -8), (-11, 2), (-5, 8)):
            d.ellipse(box(x-2, y-2, x+2, y+2), fill=gleam)
    elif category == "music":
        line([(-7, 10), (-7, -13), (12, -16), (12, 5)], 3)
        line([(-7, -7), (12, -10)], 2)
        d.ellipse(box(-15, 5, -6, 13), fill=gleam)
        d.ellipse(box(4, 0, 13, 8), fill=gleam)
    elif category == "architecture":
        line([(-18, -8), (0, -17), (18, -8), (-18, -8)])
        for x in (-11, 0, 11):
            line([(x, -6), (x, 9)], 3)
        line([(-17, 11), (17, 11)])
        line([(-19, 15), (19, 15)])
    elif category == "philosophy":
        # The lamp of inquiry.
        d.arc(box(-17, -16, 17, 7), 0, 180, fill=gleam, width=2)
        line([(-17, -5), (17, -5), (12, 4), (-12, 4), (-17, -5)])
        line([(0, 5), (0, 13), (-11, 13), (11, 13)])
        line([(0, -7), (-3, -12), (0, -19), (5, -13), (0, -7)])
    else:
        d.ellipse(box(-17, -17, 17, 17), outline=gleam, width=2)
        d.ellipse(box(-8, -17, 8, 17), outline=gleam, width=1)
        line([(-17, 0), (17, 0)])
        d.arc(box(-15, -11, 15, 11), 0, 180, fill=gleam)
        d.arc(box(-15, -11, 15, 11), 180, 360, fill=gleam)
    for i in range(3):
        x = cx - 11 + i * 11
        d.polygon([(x, cy+25), (x+3, cy+28), (x, cy+31), (x-3, cy+28)],
                  fill=gleam if i < rank else face, outline=edge)


def draw(d, badges, cream, muted):
    # Show only earned specialty tiers, never generic achievement/XP badges.
    d.text((1355, 653), "KATEQORİYA USTALIĞI", font=font(18,"Sans-Regular"), fill=muted, anchor="rm")
    for i in range(3):
        x = 450 + i * 305
        if i >= len(badges):
            # A locked slot is not an achievement and never grants mastery XP.
            # Keep all three positions legible without inventing a reward.
            cx, cy = x+35, 732
            d.ellipse((cx-35, cy-35, cx+35, cy+35), outline=muted, width=2)
            d.arc((cx-9, cy-16, cx+9, cy+4), 180, 360, fill=muted, width=2)
            d.rounded_rectangle((cx-12, cy-4, cx+12, cy+15), radius=3, outline=muted, width=2)
            d.ellipse((cx-2, cy+3, cx+2, cy+7), fill=muted)
            d.text((x+85, 716), "Növbəti rozet", font=font(24,"Serif-Bold"), fill=muted, anchor="lm")
            d.text((x+85, 750), "QAZANILMAYIB", font=font(18,"Sans-Regular"), fill=muted, anchor="lm")
            continue
        badge = badges[i]
        medallion(d, x+35, 732, badge["category"], badge["rank"])
        title, letter = fit(d, badge["name"], 27, "Serif-Bold", 210, 16)
        d.text((x+85, 716), title, font=letter, fill=cream, anchor="lm")
        d.text((x+85, 750), badge["title"].upper(), font=font(18,"Sans-Regular"), fill=muted, anchor="lm")
