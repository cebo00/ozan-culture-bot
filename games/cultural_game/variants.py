"""Independent questions that share a verified source, image or quotation."""
import json
import random
from pathlib import Path

from config import ROOT
from database import insert_missing
from .answer_validator import normalize, one
from .models import answer_key, primary


def materialize(base, row):
    """Inherit current poster approval and credits, never the old answer or bonuses."""
    return base | {
        "_id": row["_id"], "parent": base["_id"], "ask": row["ask"],
        "text": row["text"], "answers": {answer_key(base["category"]): row["answer"]},
        "bonus": {}, "hints": row["hints"], "explanation": row["explanation"],
        "alternatives": row["options"], "difficulty": row["difficulty"],
    }


def load_variants(bank, directory=ROOT / "data"):
    from .questions import validate

    parents = {q["_id"]: q for q in bank}
    rows = []
    folder = Path(directory) / "variants"
    for path in sorted(folder.glob("*.json")):
        rows.extend(json.loads(path.read_text(encoding="utf-8")))
    # Older exports may still contain capital and currency questions.
    rows = [row for row in rows if row.get("category") != "flags"]
    seen = set()
    for row in rows:
        base = parents[row["parent"]]
        key = row["_id"]
        if (key in parents or not key.startswith("x_" + base["_id"] + "_")
                or base["category"] != row["category"] or base["category"] == "music"
                or not isinstance(row["enabled"], bool) or not row["ask"].strip()
                or row["difficulty"] not in ("easy", "medium", "hard")):
            raise ValueError(key)
        signature = (base["_id"], normalize(row["text"]))
        if signature in seen or signature[1] == normalize(base["text"]):
            raise ValueError(key)
        seen.add(signature)
        used = list(row["answer"])
        if len(row["options"]) != 3:
            raise ValueError(key)
        for label in row["options"]:
            if not normalize(label) or len(label) > 60 or one(normalize(label), used, 90):
                raise ValueError(key)
            used.append(label)
    validate([materialize(parents[row["parent"]], row) for row in rows])
    return rows


def seed_variants(db, rows, *, replace=False):
    table = db.cultural_variants
    # Retire previously installed flag follow-ups without changing the original
    # country questions, past scores or in-progress game snapshots.
    table.update_many(
        {"category": "flags", "enabled": True,
         "_id": {"$regex": r"^x_(world_flag_[0-9]{3}|country_flag_[a-z]{2})_(capital|currency)$"}},
        {"$set": {"enabled": False}},
    )
    if not rows:
        return
    table.create_index([("category", 1), ("enabled", 1)])
    if replace:
        for row in rows:
            table.replace_one({"_id": row["_id"]}, row, upsert=True)
    else:
        existing = set(table.distinct("_id"))
        insert_missing(table, [row for row in rows if row["_id"] not in existing])


def source_id(key):
    # Also works on previously saved history and failed-poster IDs.
    return key[2:].rsplit("_", 1)[0] if key.startswith("x_") else key


def expand_pool(db, pool):
    parents = {q["_id"]: q for q in pool if q["category"] not in {"music", "flags"}}
    if not parents:
        return pool
    cats = sorted({q["category"] for q in parents.values()})
    additions = db.cultural_variants.find({"category": {"$in": cats}, "enabled": True})
    return pool + [
        materialize(parents[row["parent"]], row)
        for row in additions
        if row["parent"] in parents and parents[row["parent"]]["category"] == row["category"]
    ]


def choices(q):
    answer = primary(q)
    labels = [answer, *q["alternatives"]]
    random.shuffle(labels)
    return labels, labels.index(answer)


def distinct_sources(prepare):
    """Skip siblings only after a playable question has actually been accepted."""
    selected = set()

    def pick(q):
        key = q.get("parent", q["_id"])
        if key in selected:
            return None
        result = prepare(q)
        if result is not None:
            selected.add(key)
        return result

    return pick
