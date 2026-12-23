"""Server-authoritative solo quiz; one ranked session per Baku day."""
from base64 import b64encode
from datetime import datetime
from random import SystemRandom
from secrets import token_urlsafe
from time import time
from zoneinfo import ZoneInfo

from pymongo.errors import DuplicateKeyError

from culture.film_posters import CAPTION, read_media
from games.cultural_game.models import CATEGORIES, primary
from games.cultural_game import questions

TOTAL = 10
SECONDS = 30
BAKU = ZoneInfo("Asia/Baku")
RNG = SystemRandom()


def rounds(db, category, uid):
    query = {"enabled": True, "audio_post": {"$exists": False},
             "_id": {"$nin": list(questions.RETIRED_IDS)}}
    if category != "mixed":
        query["category"] = category
    pool = [
        q for q in db.cultural_questions.find(query)
        if q.get("film_poster") or (
            q.get("question_type") == "clue" and q.get("text", "").strip()
            and (not q.get("media") or not q["media"].get("clue", True))
        )
    ]
    if db.cultural_questions.find_one({"category": "film", "enabled": True, "film_poster": {"$exists": True}}, {"_id": 1}):
        pool = [q for q in pool if q["category"] != "film" or q.get("film_poster")]
    recent = set()
    for previous in db.mini_quizzes.find({"user": uid}, {"rounds.id": 1}).sort("day", -1).limit(7):
        recent.update(r["id"] for r in previous["rounds"])
    RNG.shuffle(pool)
    pool.sort(key=lambda q: q["_id"] in recent)
    by_category = {}
    for q in pool:
        by_category.setdefault(q["category"], []).append(q)
    out = []
    for q in pool:
        usable = questions.choice_options(q, by_category[q["category"]])
        if not usable:
            continue
        opts, correct = usable
        if len(opts) != 4:
            continue
        out.append({"id": q["_id"], "text": CAPTION if q.get("film_poster") else q["text"], "category": q["category"],
                    "options": opts, "correct": correct, "answer": primary(q),
                    "explanation": q["explanation"]})
        if q.get("film_poster"):
            out[-1]["film_poster"] = q["film_poster"]
        if len(out) == TOTAL:
            return out
    return None


def sync(db, doc):
    # Persist quiz progress before writing the ledger. Replays after a crash use
    # the same unique ledger ID; duplicate requests never grant duplicate credit.
    if not doc.get("ranked", True) or not doc.get("dirty"):
        return
    for idx, result in enumerate(doc["results"]):
        q = doc["rounds"][idx]
        key = f"app:{doc['session']}:{idx}"
        try:
            db.cultural_scores.update_one({"_id": key}, {"$setOnInsert": {
                "session": "app:" + doc["session"], "chat": doc["user"],
                "category": q["category"], "round": idx, "question": q["id"],
                "name": doc["name"], "at": result["at"], "user": doc["user"],
                "points": result["points"], "mode": "app",
                "award": "main" if result["correct"] else "player",
            }}, upsert=True)
        except DuplicateKeyError:
            continue
    db.mini_quizzes.update_one(
        {"_id": doc["_id"], "session": doc["session"], "round": doc["round"]},
        {"$set": {"dirty": False}},
    )


def visible(doc, feedback=None):
    index = doc["round"]
    state = {
        "status": "finished" if index >= TOTAL else "question",
        "session": doc["session"], "round": index, "total": TOTAL,
        "ranked": doc.get("ranked", True), "server_time": time(),
        "score": sum(r["points"] for r in doc["results"]),
    }
    if index < TOTAL:
        q = doc["rounds"][index]
        state["question"] = {k: q[k] for k in ("text", "options", "category")}
        state["question"]["deadline"] = doc["deadline"]
        if q.get("film_poster"):
            data = read_media(q["film_poster"])
            state["question"]["poster_data"] = "data:image/jpeg;base64," + b64encode(data).decode("ascii")
        state["server_time"] = time()
    if feedback is not None:
        state["feedback"] = feedback
    return state


def play(db, user, request, *, now=None):
    now = time() if now is None else now
    uid = user["id"]
    today = datetime.fromtimestamp(now, BAKU).date().isoformat()
    key = f"{uid}:{today}"
    action = request.get("action")
    if action not in ("start", "state", "answer"):
        return 400, {"error": "invalid_action"}
    if action == "answer" and (
        not isinstance(request.get("session"), str)
        or type(request.get("round")) is not int
        or type(request.get("choice")) is not int
        or not 0 <= request["choice"] < 4
    ):
        return 400, {"error": "invalid_answer"}
    if action in ("state", "start"):
        for previous in db.mini_quizzes.find({"user": uid, "dirty": True, "day": {"$lt": today}}).limit(20):
            sync(db, previous)
    doc = db.mini_quizzes.find_one({"_id": key})
    if not doc:
        if action != "start":
            return 200, {"status": "idle"}
        category = request.get("category", "mixed")
        if not isinstance(category, str) or (category != "mixed" and category not in CATEGORIES):
            return 400, {"error": "invalid_category"}
        quiz = rounds(db, category, uid)
        if not quiz:
            return 503, {"error": "no_questions"}
        name = " ".join(" ".join(str(user.get(k) or "") for k in ("first_name", "last_name")).split())[:80]
        doc = {"_id": key, "user": uid, "day": today, "name": name or "Oyunçu",
               "session": token_urlsafe(18), "round": 0, "rounds": quiz,
               "deadline": now + SECONDS, "results": [], "ranked": True}
        try:
            db.mini_quizzes.insert_one(doc)
        except DuplicateKeyError:
            doc = db.mini_quizzes.find_one({"_id": key})
    sync(db, doc)
    index = doc["round"]
    if index >= TOTAL:
        if action == "start":
            category = request.get("category", "mixed")
            if not isinstance(category, str) or (category != "mixed" and category not in CATEGORIES):
                return 400, {"error": "invalid_category"}
            quiz = rounds(db, category, uid)
            if not quiz:
                return 503, {"error": "no_questions"}
            db.mini_quizzes.update_one(
                {"_id": key, "session": doc["session"], "round": TOTAL},
                {"$set": {"session": token_urlsafe(18), "round": 0, "rounds": quiz,
                          "deadline": now + SECONDS, "results": [], "ranked": False, "dirty": False}},
            )
            doc = db.mini_quizzes.find_one({"_id": key})
        return 200, visible(doc)
    expired = now >= doc["deadline"]
    matching = (action == "answer" and request["session"] == doc["session"]
                and request["round"] == index)
    if not expired and not matching:
        return 200, visible(doc)
    q = doc["rounds"][index]
    is_correct = not expired and matching and request["choice"] == q["correct"]
    result = {"correct": is_correct, "points": 10 if is_correct else 0, "at": now}
    won = db.mini_quizzes.update_one(
        {"_id": key, "session": doc["session"], "round": index},
        {"$inc": {"round": 1}, "$set": {"deadline": now + SECONDS, "dirty": doc.get("ranked", True)},
         "$push": {"results": result}},
    ).modified_count
    doc = db.mini_quizzes.find_one({"_id": key})
    sync(db, doc)
    feedback = ({"correct": is_correct, "answer": q["answer"],
                 "explanation": q["explanation"], "points": result["points"],
                 "timeout": expired} if won else None)
    return 200, visible(doc, feedback)
