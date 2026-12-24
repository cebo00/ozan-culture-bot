"""Culture-only level celebrations; no additional Telegram message per round."""
from pymongo.errors import DuplicateKeyError

from culture.passport import level_for


def crossings(db, game):
    awards = [v for k, v in game.get("awards", {}).items()
              if k == "main" or k.startswith("main:")]
    if not awards:
        return []
    gained = {}
    names = {}
    for event in awards:
        uid = event["user"]
        gained[uid] = gained.get(uid, 0) + event["points"]
        names[uid] = event["name"]
    totals = list(db.cultural_scores.aggregate([
        {"$match": {"user": {"$in": list(gained)}}},
        {"$group": {"_id": "$user", "xp": {"$sum": "$points"}}},
    ]))
    result = []
    for row in totals:
        uid, xp = row["_id"], row["xp"]
        level = level_for(xp)
        if level <= level_for(xp - gained[uid]):
            continue
        # Same user's level is celebrated only once, even across multiple groups.
        key = f"{uid}:{level}"
        identity = {"session": game["sid"], "round": game["index"]}
        try:
            db.passport_announcements.update_one({"_id": key},
                                                {"$setOnInsert": identity}, upsert=True)
        except DuplicateKeyError:
            pass
        claim = db.passport_announcements.find_one({"_id": key}, {"session": 1, "round": 1}) or {}
        if all(claim.get(k) == v for k, v in identity.items()):
            result.append({"name": names[uid], "level": level})
    return sorted(result, key=lambda x: (-x["level"], x["name"]))
