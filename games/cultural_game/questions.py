import json
import random
import re
from functools import lru_cache
from pathlib import Path

from config import ROOT
from database import insert_missing

from .answer_validator import normalize
from .models import CATEGORIES, PROMPTS, answer_key

FILES = {
    "cultural_questions": "cultural_questions.json",
    "cultural_content": "culture_data.json",
}


def validate(rows, questions=True):
    if not isinstance(rows, list):
        raise TypeError("JSON massivi gözlənilir")
    ids = set()
    for q in rows:
        key = q.get("_id", "")
        if key in ids or not re.fullmatch(r"[a-z0-9_-]{1,48}", key):
            raise ValueError(f"ID: {key}")
        ids.add(key)
        if (
            not isinstance(q.get("enabled"), bool)
            or not 0 < len(q.get("text", "").strip()) <= 700
        ):
            raise ValueError(key)
        if q.get("source_url") and not q["source_url"].startswith("https://"):
            raise ValueError(key)
        if not questions:
            if q["kind"] not in ("sitat", "fakt", "tovsiye", "tapmaca"):
                raise ValueError(key)
            continue
        if (
            q["category"] not in CATEGORIES
            or not q["explanation"]
            or len(q["hints"]) != 3
            or not all(q["hints"])
        ):
            raise ValueError(key)
        a, b = q["answers"], q.get("bonus", {})
        if (
            q["category"] not in PROMPTS
            or answer_key(q["category"]) not in a
            or set(a) & set(b)
        ):
            raise ValueError(key)
        for v in (a | b).values():
            if (
                not isinstance(v, list)
                or not v
                or not all(isinstance(x, str) and normalize(x) for x in v)
            ):
                raise ValueError(key)
        for hint in [q["text"], *q["hints"]]:
            if any(
                " " + normalize(x) + " " in " " + normalize(hint) + " "
                for values in (a | b).values()
                for x in values
            ):
                raise ValueError(f"{key}: ipucunda cavab var")
        media = q.get("media")
        if q["category"] in ("art", "architecture") and not media:
            raise ValueError(key)
        if media and (
            not all(
                media.get(k)
                for k in (
                    "file",
                    "source",
                    "license",
                    "creator",
                    "title",
                    "attribution",
                )
            )
            or not media["source"].startswith("https://")
            or (
                media.get("license_url")
                and not media["license_url"].startswith("https://")
            )
            or not re.fullmatch(r"[a-zA-Z0-9_-]+\.jpg", media["file"])
        ):
            raise ValueError(key)
    return rows


def load(directory=ROOT / "data"):
    return {
        name: validate(
            json.loads((Path(directory) / filename).read_text(encoding="utf8")),
            name == "cultural_questions",
        )
        for name, filename in FILES.items()
    }


@lru_cache(maxsize=1)
def clue_changes():
    # Only replace exact copies of the original prompts, never local edits.
    data = ROOT / "data"
    old = json.loads((data / "legacy_clues.json").read_text(encoding="utf8"))
    current = json.loads(
        (data / FILES["cultural_questions"]).read_text(encoding="utf8")
    )
    return {q["_id"]: (old[q["_id"]], q["text"]) for q in current if q["_id"] in old}


def refresh_clue(q):
    change = clue_changes().get(q["_id"])
    if change and q["text"] == change[0]:
        q["text"] = change[1]


def seed(db, directory=ROOT / "data", replace=False):
    for name, rows in load(directory).items():
        if replace:
            for row in rows:
                db[name].replace_one({"_id": row["_id"]}, row, upsert=True)
        else:
            existing = set(
                db[name].distinct("_id", {"_id": {"$in": [row["_id"] for row in rows]}})
            )
            insert_missing(
                db[name], [row for row in rows if row["_id"] not in existing]
            )
            if name == "cultural_questions":
                for key, (previous, current) in clue_changes().items():
                    if key in existing:
                        db[name].update_one(
                            {"_id": key, "text": previous}, {"$set": {"text": current}}
                        )


def choose(db, chat, categories, count):
    pool = list(
        db.cultural_questions.find(
            {"category": {"$in": list(categories)}, "enabled": True}
        )
    )
    # Rotate across sessions as well as within them.
    recent = [
        r["question"]
        for r in db.cultural_history.find({"chat": chat, "question": {"$exists": True}})
        .sort("ended", -1)
        .limit(90)
    ]
    random.shuffle(pool)
    pool.sort(key=lambda q: -(recent.index(q["_id"]) if q["_id"] in recent else 91))
    return pool[:count]
