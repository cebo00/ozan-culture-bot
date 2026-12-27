"""Pure, durable Culture XP progression. No award changes and no leaderboard bonus."""
from math import isqrt

MAX_LEVEL = 100

# Level 1 starts at 0 XP. The next level costs 150, 180, 210...
# Total threshold at level L = 150*(L-1) + 15*(L-1)*(L-2).
def threshold(level):
    n = max(0, int(level) - 1)
    return 15 * n * n + 135 * n


def level_for(xp):
    xp = max(0, int(xp))
    return min(MAX_LEVEL, 1 + (isqrt(135 * 135 + 60 * xp) - 135) // 30)


RANKS = (
    (100, "Ozanlar zirvəsi"),
    (75, "İrfan sahibi"),
    (50, "Ustad ozan"),
    (30, "Ozan ustası"),
    (20, "Mədəniyyət səfiri"),
    (10, "Bilici"),
    (5, "Mədəniyyət yolçusu"),
    (1, "Yeni ozan"),
)


def rank_for(level):
    level = min(MAX_LEVEL, max(1, level))
    return next(title for minimum, title in RANKS if level >= minimum)


def tier_for(level):
    """Official card tier; each account's own level determines its design."""
    if level >= 76:
        return "Gold"
    if level >= 36:
        return "Platinum"
    return "Silver"


LEVEL_BADGES = (
    (5, "Yolçunun nişanı", 25),
    (10, "Bilicinin nişanı", 50),
    (20, "Səfirin nişanı", 100),
    (30, "Ustalığın nişanı", 150),
    (50, "Ustadın nişanı", 250),
    (75, "İrfan nişanı", 350),
    (100, "Zirvə nişanı", 500),
)
CORRECT_BADGES = (
    (25, "25 düzgün cavab", 15),
    (100, "100 düzgün cavab", 40),
    (250, "250 düzgün cavab", 90),
    (500, "500 düzgün cavab", 160),
    (1000, "1000 düzgün cavab", 300),
)
GAMES_BADGES = (
    (40, "40 oyun", 25), (100, "100 oyun", 60), (250, "250 oyun", 125),
)
WINS_BADGES = (
    (5, "5 Culture qələbəsi", 20), (15, "15 Culture qələbəsi", 50),
    (40, "40 Culture qələbəsi", 110), (100, "100 Culture qələbəsi", 250),
)
LEGACY_POINTS = {
    "İlk düzgün cavab": 2, "Daimi iştirakçı": 8, "100 xal": 5,
    "Kino bilicisi": 10, "Ədəbiyyat bilicisi": 10, "Sənətşünas": 10,
    "Musiqi bilicisi": 10, "Memarlıq bilicisi": 10, "Filosof": 10,
    "Tarixçi": 10, "Dünya mədəniyyətləri bilicisi": 10, "Bayraq bilicisi": 10, "Kitab qurdu": 10, "Poeziya bilicisi": 10, "Teatr bilicisi": 10,
}


def details(profile):
    xp = profile["score"]
    level = level_for(xp)
    earned = {name: LEGACY_POINTS.get(name, 0) for name in profile.get("achievements", [])}
    for metric, milestones in ((profile.get("games", 0), GAMES_BADGES),
                               (profile.get("correct", 0), CORRECT_BADGES),
                               (profile.get("wins", 0), WINS_BADGES),
                               (level, LEVEL_BADGES)):
        for minimum, label, value in milestones:
            if metric >= minimum:
                earned[label] = value
    return {
        "level": level,
        "rank": rank_for(level),
        "tier": tier_for(level),
        "max_level": MAX_LEVEL,
        "level_floor": threshold(level),
        "next_level_xp": threshold(level + 1) if level < MAX_LEVEL else None,
        "xp_to_next": threshold(level + 1) - max(0, xp) if level < MAX_LEVEL else 0,
        "achievements": list(earned),
        # Prestige is separate: it is never added to XP or Ozan Liqası.
        "achievement_points": sum(earned.values()),
        "badges": [label for label, _ in sorted(earned.items(), key=lambda item: -item[1])[:4]],
    }
