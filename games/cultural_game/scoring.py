"""Immutable award ledger. A round can safely replay its writes after a crash."""

from html import escape

from database import insert_missing

from .models import CATEGORIES


def main_points(q, hint):
    return (10, 7, 5, 3)[hint] + 2 * ("creator" in q["answers"])


def bonus_points(key):
    return 2 if key == "creator" else 1


def sync(db, g):
    q = g["questions"][g["index"]]
    base = {
        "session": g["sid"],
        "chat": g["_id"],
        "category": q["category"],
        "round": g["index"],
        "question": q["_id"],
    }
    prefix = f"{g['sid']}:{g['index']}:"
    rows = [
        base | event | {"_id": prefix + key, "award": key}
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
    insert_missing(db.cultural_scores, rows)


def totals(db, **filters):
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
        {"$limit": 10},
    ]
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


def stats(db, uid):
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
    played = len({g for r in rows for g in r["games"]})
    text = [
        f"👤 <b>Statistikam</b>\nOyun sayı · {played}\nDüzgün cavablar · {sum(r['correct'] for r in rows)}\nXal · {sum(r['score'] for r in rows)}"
    ]
    for r in rows:
        text.append(
            f"{CATEGORIES.get(r['_id'], 'Digər')} · {len(r['games'])} oyun · {r['correct']} cavab · {r['score']} xal"
        )
    return "\n".join(text)
