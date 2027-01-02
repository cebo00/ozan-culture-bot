"""Immutable award ledger. A round can safely replay its writes after a crash."""

from html import escape

from database import insert_missing

from .models import LITERATURE_KINDS, category_label, public_category


CLASSIC_POINTS = (15, 12, 9, 6)
LEGACY_POINTS = (10, 7, 5, 3)


def main_points(hint: int, *, legacy: bool = False) -> int:
    return (LEGACY_POINTS if legacy else CLASSIC_POINTS)[hint]


def easy_points(previous_correct: int) -> int:
    """Award speed among accepted correct votes, not all attempts."""
    return (10, 8, 6)[min(previous_correct, 2)]


def sync(db, g):
    q = g["questions"][g["index"]]
    base = {
        "session": g["sid"],
        "mode": g.get("mode", "classic"),
        "chat": g["_id"],
        "category": q["category"],
        "round": g["index"],
        "question": q["_id"],
    }
    prefix = f"{g['sid']}:{g['index']}:"
    rows = [
        base | event | {"_id": prefix + key, "award": key.split(":")[0]}
        for key, event in g["awards"].items()
    ]
    rows.extend(
        base
        | player
        | {
            "_id": prefix + "player:" + uid,
            "user": int(uid),
            "points": 0,
            "award": "player",
        }
        for uid, player in g["players"].items()
    )
    if g["index"] == 0:
        # Include registered players even if they never submit a guess. Category
        # statistics still measure actual participation in that category.
        rows.extend(
            base
            | {
                "_id": prefix + "member:" + uid,
                "name": name,
                "at": g["started"],
                "user": int(uid),
                "category": None,
                "points": 0,
                "award": "member",
            }
            for uid, name in g.get("members", {}).items()
            if uid not in g["players"]
        )
    insert_missing(db.cultural_scores, rows)


def totals(db, *, limit=10, **filters):
    if filters.get("category") == "literature":
        filters["category"] = {"$in": ["literature", *sorted(LITERATURE_KINDS)]}
    pipeline = [
        {"$match": filters},
        {"$sort": {"at": 1}},
        {
            "$group": {
                "_id": "$user",
                "name": {"$last": "$name"},
                "score": {"$sum": "$points"},
                "wins": {"$sum": {"$cond": [{"$eq": ["$award", "main"]}, 1, 0]}},
            }
        },
        {"$match": {"score": {"$gt": 0}}},
        {"$sort": {"score": -1, "wins": -1, "_id": 1}},
    ]
    if limit:
        pipeline.append({"$limit": limit})
    return list(db.cultural_scores.aggregate(pipeline))


def board(db, **filters):
    title = (
        "Oyunun nəticələri"
        if "session" in filters
        else "Qrupun liderləri"
        if "chat" in filters
        else "Ümumi liderlər"
    )
    rows = totals(db, **filters)
    lines = [
        f"{i}. {escape(r['name'])} • {r['score']} xal" for i, r in enumerate(rows, 1)
    ]
    return f"🏆 <b>{title}</b>\n" + ("\n".join(lines) or "Hələ xal qazanan yoxdur.")


def profile_data(db, uid, display_name=None):
    rows = list(
        db.cultural_scores.aggregate(
            [
                {"$match": {"user": uid}},
                {
                    "$group": {
                        "_id": "$category",
                        "games": {"$addToSet": "$session"},
                        "score": {"$sum": "$points"},
                        "correct": {
                            "$sum": {"$cond": [{"$eq": ["$award", "main"]}, 1, 0]}
                        },
                    }
                },
                {"$sort": {"_id": 1}},
            ]
        )
    )
    recent_name = display_name or (
        db.cultural_scores.find_one({"user": uid}, sort=[("at", -1)]) or {}
    ).get("name")
    name = " ".join((recent_name or "").split())[:80] or "Oyunçu"
    played = len({g for r in rows for g in r["games"]})
    correct = sum(r["correct"] for r in rows)
    points = sum(r["score"] for r in rows)
    achievements = []
    if correct >= 1:
        achievements.append("İlk düzgün cavab")
    if played >= 10:
        achievements.append("Daimi iştirakçı")
    if points >= 100:
        achievements.append("100 xal")
    # Merge only at presentation time. The underlying score events and
    # original specialist achievements remain intact. A mixed literary game
    # counts once even if it contains books, poems and plays.
    grouped = {}
    for row in rows:
        if row["_id"] is None:
            continue
        category = public_category(row["_id"])
        item = grouped.setdefault(category, {"games": set(), "score": 0, "correct": 0})
        item["games"].update(row["games"])
        item["score"] += row["score"]
        item["correct"] += row["correct"]
    categories = [
        {"id": category, "name": category_label(category), "games": len(item["games"]),
         "correct": item["correct"], "score": item["score"]}
        for category, item in sorted(grouped.items())
    ]
    titles = {
        "film": "Kino bilicisi", "literature": "Ədəbiyyat bilicisi", "art": "Sənətşünas",
        "music": "Musiqi bilicisi", "architecture": "Memarlıq bilicisi",
        "philosophy": "Filosof", "history": "Tarixçi", "world_culture": "Dünya mədəniyyətləri bilicisi", "flags": "Bayraq bilicisi",
        "aphorisms": "Aforizm bilicisi", "animals": "Heyvanlar aləmi bilicisi",
    }
    achievements.extend(
        titles[row["id"]] for row in categories
        if row["correct"] >= 20 and row["id"] in titles
    )
    legacy_titles = {
        "book": "Kitab qurdu", "poetry": "Poeziya bilicisi", "theatre": "Teatr bilicisi",
    }
    achievements.extend(
        legacy_titles[row["_id"]] for row in rows
        if row["correct"] >= 20 and row["_id"] in legacy_titles
    )
    from culture.progression import details
    profile = {
        "name": name, "games": played, "correct": correct, "score": points,
        "categories": categories, "achievements": achievements,
        "wins": db.cultural_game_wins.count_documents({"user": uid}),
    }
    from culture.mastery import data as mastery_data
    return profile | details(profile) | mastery_data(db, uid)


def stats(db, uid, display_name=None, *, profile=None):
    profile = profile if profile is not None else profile_data(db, uid, display_name)
    text = [
        f"👤 <b>Statistikam</b> · {escape(profile['name'])}\n"
        f"Oyun sayı · {profile['games']}\nDüzgün cavablar · {profile['correct']}\n"
        f"Xal · {profile['score']}"
    ]
    for row in profile["categories"]:
        text.append(
            f"{row['name']} · {row['games']} oyun · {row['correct']} cavab · {row['score']} xal"
        )
    mastered = [item for item in profile.get("mastery", ()) if item["rank"]]
    text.append(
        "\n🎖 <b>Kateqoriya ustalığı</b>\n"
        + ("\n".join(f"{escape(item['name'])} · {escape(item['title'])}"
                      for item in mastered) or "Hələ kateqoriya nişanı yoxdur.")
    )
    if mastered:
        text.append(f"Ustalıq xalı · {profile['mastery_points']}")
    return "\n".join(text)


def record_game_winners(db, session, rows):
    """Record all tied first-place winners in a completed Culture group game."""
    best = max((row["score"] for row in rows), default=0)
    if best <= 0:
        return
    for row in rows:
        if row["score"] == best:
            uid = row["_id"]
            db.cultural_game_wins.update_one(
                {"_id": f"{session}:{uid}"},
                {"$setOnInsert": {"session": session, "user": uid}},
                upsert=True,
            )


def backfill_completed_wins(db):
    """Recover only games whose retained session and history prove completion.

    Older overwritten session documents lack reliable finish status; never
    invent historical group wins from a partially played or stopped session.
    """
    for game in db.cultural_games.find({"phase": "done"}, {"sid": 1, "index": 1, "questions._id": 1}):
        sid = game.get("sid")
        questions = game.get("questions") or []
        if not sid or not questions or game.get("index") != len(questions) - 1:
            continue
        if db.cultural_history.count_documents({"session": sid}) != len(questions):
            continue
        record_game_winners(db, sid, totals(db, session=sid, limit=None))
