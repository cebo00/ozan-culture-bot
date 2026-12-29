"""Category mastery derived from the immutable Culture answer ledger.

Each question can contribute at most one distinct correct answer per user.
Accuracy uses the latest adjudicated result for up to 30 DISTINCT questions.
A tier once reached remains earned when later answers lower accuracy: replay
the historical round results in order, rather than revoking an earned badge.
No award/league/XP changes or new score rows. A small independent maximum
rank record protects earned levels against a late ledger replay.
"""
from collections import OrderedDict
from fractions import Fraction
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from games.cultural_game.models import CATEGORIES, public_category

WINDOW = 30
ACCURACY = (65, 75, 85)
POINTS = (25, 75, 200)
RANKS = ("Bilici", "Mütəxəssis", "Ustad")
TARGETS = {
    "film": (50, 120, 220),
    "literature": (50, 120, 220),
    "art": (30, 60, 100),
    "music": (50, 120, 220),
    "architecture": (30, 60, 100),
    "philosophy": (30, 60, 100),
    "history": (30, 70, 115),
    "world_culture": (20, 45, 70),
    "flags": (40, 90, 150),
    "aphorisms": (30, 70, 115),
    "animals": (40, 100, 190),
}
NAMES = {
    "film": "Film/Serial", "literature": "Ədəbiyyat", "art": "Rəsm",
    "music": "Musiqi", "architecture": "Memarlıq", "philosophy": "Fəlsəfə",
    "history": "Tarix", "world_culture": "Dünya Mədəniyyəti", "flags": "Bayraqlar",
    "aphorisms": "Aforizmlər", "animals": "Heyvanlar",
}


def mastery_category(category, question):
    # The 40 flag questions previously belonged to Dünya Mədəniyyəti.
    # Reclassify only for mastery, never alter the original history or XP.
    if category == "world_culture" and question.startswith("world_flag_"):
        return "flags"
    return public_category(category)


def round_results(db, uid):
    """Deduplicate the correct award plus zero-point participation row.

    Historic rows without a recorded question ID cannot prove distinct
    knowledge and therefore do not count towards category mastery.
    """
    rows = db.cultural_scores.find(
        {"user": uid, "award": {"$in": ["main", "player"]}},
        {"session": 1, "round": 1, "question": 1, "category": 1, "award": 1, "at": 1},
    )
    rounds = {}
    for row in rows:
        question, session, index = row.get("question"), row.get("session"), row.get("round")
        at = row.get("at")
        if (not isinstance(question, str) or not question or not isinstance(session, str)
                or type(index) is not int or type(at) not in (int, float)):
            continue
        category = mastery_category(row.get("category"), question)
        if category not in TARGETS:
            continue
        key = (session, index)
        prior = rounds.get(key)
        correct = row["award"] == "main"
        if prior:
            # Main and participation share the same immutable question.
            # Never count either duplicate as an additional round.
            if prior[1:3] != (category, question):
                continue
            at, correct = max(at, prior[0]), correct or prior[3]
        rounds[key] = (at, category, question, correct)
    for key in sorted(rounds, key=lambda k: (rounds[k][0], k)):
        yield rounds[key][1:]


def evaluate(results):
    """Compute highest ever earned tier and live progress for each category."""
    states = {category: {"correct": set(), "recent": OrderedDict(), "rank": 0}
              for category in TARGETS}
    for category, question, correct in results:
        if category not in states:
            continue
        state = states[category]
        if correct:
            state["correct"].add(question)
        recent = state["recent"]
        recent.pop(question, None)
        recent[question] = bool(correct)
        if len(recent) > WINDOW:
            recent.popitem(last=False)
        if len(recent) == WINDOW:
            good = sum(recent.values())
            for i in range(state["rank"], 3):
                if len(state["correct"]) >= TARGETS[category][i] and good * 100 >= ACCURACY[i] * WINDOW:
                    state["rank"] = i + 1

    out = []
    for category in TARGETS:
        state = states[category]
        rank = state["rank"]
        recent = state["recent"]
        total = len(recent)
        good = sum(recent.values())
        out.append({
            "category": category, "name": NAMES[category],
            "rank": rank, "title": RANKS[rank - 1] if rank else None,
            "distinct_correct": len(state["correct"]),
            "recent_correct": good, "recent_total": total,
            "accuracy": round(100 * good / total) if total else None,
            "points": sum(POINTS[:rank]),
            "next_correct": TARGETS[category][rank] if rank < 3 else None,
            "next_accuracy": ACCURACY[rank] if rank < 3 else None,
        })
    return out


def strongest(rows, limit=3):
    """Mastery first, then recent accuracy, normalized knowledge, stable order."""
    eligible = [r for r in rows if r["rank"]]
    order = {category: i for i, category in enumerate(CATEGORIES)}
    eligible.sort(key=lambda r: (
        -r["rank"],
        -Fraction(r["recent_correct"], max(1, r["recent_total"])),
        -Fraction(r["distinct_correct"], TARGETS[r["category"]][-1]),
        order[r["category"]],
    ))
    return eligible[:limit]


def data(db, uid):
    rows = evaluate(round_results(db, uid))
    # Max rank is durable even if older score events arrive late. Keep this
    # separate from the score ledger and avoid rewriting unchanged ranks.
    collection = db.cultural_mastery
    saved = collection.find_one({"_id": uid}, {"ranks": 1}) or {}
    previous = saved.get("ranks", {})
    advances = {f"ranks.{r['category']}": r["rank"] for r in rows
                if r["rank"] > previous.get(r["category"], 0)}
    if advances:
        try:
            saved = collection.find_one_and_update({"_id": uid}, {"$max": advances},
                                                    upsert=True, return_document=ReturnDocument.AFTER)
        except DuplicateKeyError:
            saved = collection.find_one_and_update({"_id": uid}, {"$max": advances},
                                                    return_document=ReturnDocument.AFTER)
        previous = (saved or {}).get("ranks", {})
    for row in rows:
        category = row["category"]
        rank = max(row["rank"], min(3, previous.get(category, 0)))
        row.update(rank=rank, title=RANKS[rank - 1] if rank else None,
                   points=sum(POINTS[:rank]),
                   next_correct=TARGETS[category][rank] if rank < 3 else None,
                   next_accuracy=ACCURACY[rank] if rank < 3 else None)
    return {
        "mastery": rows,
        "mastery_badges": strongest(rows),
        "mastery_points": sum(r["points"] for r in rows),
    }
