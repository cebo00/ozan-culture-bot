"""One shared MongoClient. Epoch seconds are UTC throughout the engine."""

from pymongo import MongoClient
from pymongo.errors import BulkWriteError, DuplicateKeyError


def connect(cfg):
    client = MongoClient(
        cfg.uri,
        serverSelectionTimeoutMS=5000,
        connectTimeoutMS=5000,
        socketTimeoutMS=10000,
        waitQueueTimeoutMS=5000,
        appname="ozan-culture",
    )
    return client[cfg.database]


def prepare(db):
    db.command("ping")
    db.cultural_games.create_index([("phase", 1), ("due", 1)])
    db.cultural_questions.create_index([("enabled", 1), ("category", 1)])
    db.cultural_scores.create_index([("chat", 1), ("user", 1), ("session", 1)])
    db.cultural_scores.create_index([("user", 1), ("category", 1)])
    db.cultural_history.create_index([("chat", 1), ("ended", -1)])
    db.cultural_games.create_index("sid")
    db.cultural_scores.create_index("session")
    db.cultural_game_wins.create_index("user")
    db.cultural_game_wins.create_index("session")
    db.cultural_history.create_index("session")
    db.cultural_scores.create_index([("at", -1), ("mode", 1), ("chat", 1)])
    db.mini_quizzes.create_index([("user", 1), ("day", -1)])
    db.mini_quizzes.create_index([("user", 1), ("dirty", 1), ("day", 1)])
    db.group_settings.create_index("daily")
    db.media_cache.create_index("song_id", sparse=True)
    db.music_imports.create_index("due", sparse=True)
    db.cultural_questions.create_index("audio_post", sparse=True)


def acquire(db, owner, now, ttl=45):
    # Competing upserts hit the unique _id index while the lease is valid.
    try:
        return bool(
            db.bot_runtime.find_one_and_update(
                {"_id": "poll", "$or": [{"owner": owner}, {"until": {"$lte": now}}]},
                {"$set": {"owner": owner, "until": now + ttl}},
                upsert=True,
                return_document=True,
            )
        )
    except DuplicateKeyError:
        return False


def insert_missing(collection, rows):
    """Send a single unordered batch. Replaying immutable IDs is safe."""
    if not rows:
        return
    try:
        collection.insert_many(rows, ordered=False)
    except BulkWriteError as exc:
        details = exc.details or {}
        errors = details.get("writeErrors", [])
        if (
            details.get("writeConcernErrors")
            or not errors
            or any(error["code"] != 11000 for error in errors)
        ):
            raise
