"""Server-authoritative solo quiz; one ranked session per Baku day."""
from base64 import b64encode
from datetime import datetime
import logging
from random import SystemRandom
from secrets import token_urlsafe
from time import time
from zoneinfo import ZoneInfo

from pymongo.errors import DuplicateKeyError

from culture.film_posters import poster_caption, read_media
from culture.visual_media import requires_image, read_visual, ready as visual_ready
from games.cultural_game.models import CATEGORIES, expand_categories, media_kind, primary, public_category
from games.cultural_game import questions, variants

TOTAL = 10
SECONDS = 30
BAKU = ZoneInfo("Asia/Baku")
RNG = SystemRandom()
POSTER_REPLACEMENTS = 2
log = logging.getLogger(__name__)


def rounds(db, category, uid):
    query = {"enabled": True, "audio_post": {"$exists": False},
             "_id": {"$nin": list(questions.RETIRED_IDS)}}
    if category != "mixed":
        query["category"] = {"$in": expand_categories([public_category(category)])}
    pool = [
        q for q in db.cultural_questions.find(query)
        if q.get("film_poster") or (requires_image(q) and visual_ready(q)) or (
            not requires_image(q) and
            q.get("question_type") == "clue" and q.get("text", "").strip()
            and (not q.get("media") or not q["media"].get("clue", True))
        )
    ]
    pool = [q for q in pool if q.get("category") != "film" or media_kind(q) != "tv" or q.get("film_poster")]
    if db.cultural_questions.find_one({"category": "film", "enabled": True, "film_poster": {"$exists": True}}, {"_id": 1}):
        pool = [q for q in pool if q["category"] != "film" or q.get("film_poster")]
    pool = variants.expand_pool(db, pool)
    recent = set()
    category_recent = {}
    for recency, previous in enumerate(db.mini_quizzes.find({"user": uid}, {"rounds.id": 1, "rounds.category": 1}).sort("day", -1).limit(7)):
        recent.update(r["id"] for r in previous["rounds"])
        for r in previous["rounds"]:
            if r.get("category"):
                category_recent.setdefault(public_category(r["category"]), 100 - recency)
    RNG.shuffle(pool)
    sources = {variants.source_id(key) for key in recent}
    pool.sort(key=lambda q: (q["_id"] in recent, q.get("parent", q["_id"]) in sources))
    by_category = {}
    for q in pool:
        if "alternatives" not in q:
            by_category.setdefault(q["category"], []).append(q)
    @variants.distinct_sources
    def prepare(q):
        usable = questions.choice_options(q, by_category[q["category"]])
        if not usable:
            return None
        opts, correct = usable
        if len(opts) != 4:
            return None
        return quiz_round(q, opts, correct)

    out = questions.balanced_rounds(pool, TOTAL, prepare, rng=RNG, category_recent=category_recent)
    return out if len(out) == TOTAL else None


def quiz_round(q, opts, correct):
    result = {"id": q["_id"], "text": poster_caption(q) if q.get("film_poster") and not q.get("ask") else q["text"],
              "category": q["category"], "options": opts, "correct": correct,
              "answer": primary(q), "explanation": q["explanation"]}
    if q.get("film_poster"):
        result["film_poster"] = q["film_poster"]
    elif requires_image(q) and visual_ready(q):
        result["media"] = q["media"]
    if q.get("film_poster") or requires_image(q):
        # Opaque round-specific token; publishing the catalog ID could let
        # a player look up the answer in the public question bank.
        result["question_token"] = token_urlsafe(12)
    return result


def has_image(q):
    return bool(q.get("film_poster") or requires_image(q))


def image_bytes(q):
    if q.get("film_poster"):
        return read_media(q["film_poster"])
    if requires_image(q) and q.get("media"):
        return read_visual(q["media"])
    raise ValueError("A visual round has no image")


def image_credit(q):
    media = q.get("media")
    if not media:
        return None
    from culture.image_credits import credit_path
    return {"path": credit_path(variants.source_id(q["id"])), "label": media["attribution"] + " · " + media["license"],
            "source": media["source"], "license_url": media.get("license_url", "")}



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


def visible(doc, feedback=None, *, poster_data=None):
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
        state["question"]["category"] = public_category(q["category"])
        state["question"]["deadline"] = doc["deadline"]
        if has_image(q):
            data = poster_data if poster_data is not None else image_bytes(q)
            state["question"]["poster_data"] = "data:image/jpeg;base64," + b64encode(data).decode("ascii")
            if q.get("question_token"):
                state["question"]["question_token"] = q["question_token"]
        state["server_time"] = time()
    if feedback is not None:
        state["feedback"] = feedback
    return state


def render(db, doc, clock, feedback=None):
    """Replace a missing visual with the same category; preserve answers/scores."""
    index = doc["round"]
    if index >= TOTAL or not has_image(doc["rounds"][index]):
        return 200, visible(doc, feedback)
    q = doc["rounds"][index]
    query = {"_id": doc["_id"], "session": doc["session"], "round": index,
             f"rounds.{index}.id": q["id"]}
    # Upgrade an unshown text-only visual round saved before this release.
    # Keep its existing options and correct index when the exact image is ready.
    if requires_image(q) and not q.get("media"):
        current = db.cultural_questions.find_one({"_id": variants.source_id(q["id"]), "category": q["category"], "enabled": True})
        if current and visual_ready(current):
            replacement = dict(q, media=current["media"], question_token=token_urlsafe(12))
            replacement["replaced"] = True
            if db.mini_quizzes.update_one(query | {f"rounds.{index}.media": {"$exists": False}},
                    {"$set": {f"rounds.{index}": replacement}, "$unset": {"poster_ready": ""}}).matched_count:
                doc = db.mini_quizzes.find_one({"_id": doc["_id"]})
                if doc["round"] != index or doc["session"] != query["session"]:
                    return 503, {"error": "poster_retry"}
                q = doc["rounds"][index]
            else:
                return 503, {"error": "poster_retry"}
    try:
        data = image_bytes(q)
    except (OSError, ValueError) as exc:
        log.warning("Mini App visual unavailable (%s)", type(exc).__name__)
    else:
        blocked = doc.get("poster_blocked") == index
        not_shown = q.get("question_token") and doc.get("poster_ready") != index
        if blocked or not_shown:
            # Start the full countdown only once a newly selected poster has
            # arrived, or after a failed load has recovered.
            guard = {"poster_blocked": index} if blocked else {"poster_ready": {"$ne": index}}
            db.mini_quizzes.update_one(query | guard,
                                      {"$set": {"deadline": clock() + SECONDS, "poster_ready": index},
                                       "$unset": {"poster_blocked": ""}})
            doc = db.mini_quizzes.find_one({"_id": doc["_id"]})
            if doc["session"] != query["session"] or doc["round"] != index or doc["rounds"][index]["id"] != q["id"]:
                return 503, {"error": "poster_retry"}
        return 200, visible(doc, feedback, poster_data=data)

    used = {row["id"] for row in doc["rounds"]}
    excluded = used | set(doc.get("failed_posters", []))
    failed = {q["id"]}
    category = q["category"]
    candidates = questions.choose(db, 0, [category], POSTER_REPLACEMENTS,
                                  exclude=excluded, mode="easy")
    if not candidates and excluded != used:
        candidates = questions.choose(db, 0, [category], POSTER_REPLACEMENTS,
                                      exclude=used, mode="easy")
    for candidate in candidates:
        if not has_image(candidate):
            continue
        try:
            data = image_bytes(candidate)
        except (OSError, ValueError):
            failed.add(candidate["_id"])
            continue
        replacement = quiz_round(candidate, candidate["choices"], candidate["correct_choice"])
        replacement["replaced"] = True
        won = db.mini_quizzes.update_one(
            query,
            {"$set": {f"rounds.{index}": replacement, "deadline": clock() + SECONDS, "poster_ready": index},
             "$unset": {"poster_blocked": ""},
             "$addToSet": {"failed_posters": {"$each": list(failed)}}},
        ).matched_count
        latest = db.mini_quizzes.find_one({"_id": doc["_id"]})
        if won and latest["session"] == doc["session"] and latest["round"] == index and latest["rounds"][index]["id"] == candidate["_id"]:
            state = visible(latest, feedback, poster_data=data)
            state["poster_replaced"] = True
            return 200, state
        # Another request advanced or replaced this round. A bounded response
        # avoids attempting to replace an arbitrary chain of concurrent rounds.
        return 503, {"error": "poster_retry"}
    # Give the player an explicit retry instead of repeatedly expiring a film
    # they never saw. Failed IDs are session-local, not a permanent catalog ban.
    db.mini_quizzes.update_one(query, {"$set": {"poster_blocked": index},
                                      "$addToSet": {"failed_posters": {"$each": list(failed)}}})
    return 503, {"error": "poster_unavailable"}


def play(db, user, request, *, now=None):
    clock = time if now is None else lambda: now
    now = clock()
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
        if not isinstance(category, str) or (category != "mixed" and public_category(category) not in CATEGORIES):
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
            if not isinstance(category, str) or (category != "mixed" and public_category(category) not in CATEGORIES):
                return 400, {"error": "invalid_category"}
            quiz = rounds(db, category, uid)
            if not quiz:
                return 503, {"error": "no_questions"}
            db.mini_quizzes.update_one(
                {"_id": key, "session": doc["session"], "round": TOTAL},
                {"$set": {"session": token_urlsafe(18), "round": 0, "rounds": quiz,
                          "deadline": now + SECONDS, "results": [], "ranked": False, "dirty": False,
                          "failed_posters": []}, "$unset": {"poster_blocked": "", "poster_ready": ""}},
            )
            doc = db.mini_quizzes.find_one({"_id": key})
        return render(db, doc, clock)
    q = doc["rounds"][index]
    if (doc.get("poster_blocked") == index
            or (requires_image(q) and not q.get("media"))
            or (has_image(q) and q.get("question_token") and doc.get("poster_ready") != index)):
        return render(db, doc, clock)
    expired = now >= doc["deadline"]
    matching = (action == "answer" and request["session"] == doc["session"]
                and request["round"] == index
                and (not has_image(q)
                     or (q.get("question_token") and request.get("question_token") == q["question_token"])
                     or (not q.get("replaced") and "question_token" not in request)))
    if not expired and not matching:
        return render(db, doc, clock)
    is_correct = not expired and matching and request["choice"] == q["correct"]
    result = {"correct": is_correct, "points": 10 if is_correct else 0, "at": now}
    won = db.mini_quizzes.update_one(
        {"_id": key, "session": doc["session"], "round": index,
         f"rounds.{index}.id": q["id"], "poster_blocked": {"$ne": index}},
        {"$inc": {"round": 1}, "$set": {"deadline": now + SECONDS, "dirty": doc.get("ranked", True)},
         "$push": {"results": result}},
    ).modified_count
    doc = db.mini_quizzes.find_one({"_id": key})
    sync(db, doc)
    feedback = ({"correct": is_correct, "answer": q["answer"],
                 "points": result["points"],
                 "timeout": expired} if won else None)
    if feedback and (credit := image_credit(q)):
        feedback["image_credit"] = credit
    return render(db, doc, clock, feedback)
