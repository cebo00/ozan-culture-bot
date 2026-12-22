import json
import random
import re
from functools import lru_cache
from pathlib import Path

from config import ROOT
from database import insert_missing

from .answer_validator import normalize
from .models import CATEGORIES, PROMPTS, aliases, answer_key, primary

# Original mythology and epic-character IDs stay reserved so old imports and
# snapshots cannot restore them or reassign an existing player's score history.
RETIRED_IDS = frozenset(
    f"history_{i:03d}" for i in (5, 7, 8, 9, 16, 17, 18, 25, 26, 27, 28)
)

RETIRED_RIDDLES = ("daily_027", "daily_030")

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
        if "audio_post" in q and (
            q["category"] != "music"
            or type(q["audio_post"]) is not int
            or not 0 < q["audio_post"] <= 2147483647
        ):
            raise ValueError(key)
        media = q.get("media")
        if q["category"] in ("art", "architecture") and not media and q.get("question_type") != "clue":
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

    db.cultural_content.update_many(
        {"_id": {"$in": list(RETIRED_RIDDLES)}, "enabled": True},
        {"$set": {"enabled": False}},
    )
    db.cultural_questions.update_many(
        {"_id": {"$in": list(RETIRED_IDS)}, "enabled": True},
        {"$set": {"enabled": False}},
    )


_ENTITY_RULES = {
    "history": (
        ("person", r"\b(kim|hansi (hokmdar|sah|xan|sair|alim|siyasetci|seliqdar|serkerde|yazici|sexs))\b"),
        ("state", r"\b(respublika|imperiya|dovlet|xanliq|sulale)\w*\b"),
        ("battle", r"\b(doyus|muharibe|muhasire|qiyam|usyan)\w*\b"),
        ("treaty", r"\b(muqavile|sazis|sulh|pakt)\w*\b"),
    ),
    "architecture": (
        ("bridge", r"\b(korpu|viaduk)\w*\b"),
        ("religious", r"\b(mescid|kilse|kafedral|katedral|bazilika|mebed|sinaqoq)\w*\b"),
        ("palace", r"\b(saray|qasr)\w*\b"),
        ("tomb", r"\b(turbe|movzoley|meqbere)\w*\b"),
        ("museum", r"\b(muzey|qalereya)\w*\b"),
        ("tower", r"\b(qulle|minare|qala)\w*\b"),
    ),
}
_NEUTRAL = {
    "hansi", "tapin", "edilen", "eser", "adi", "kimi", "olan", "gosterilir",
    "tesvir", "ferqli", "taninan", "sonra", "evvel", "biri", "haqqinda",
}


def _related_features(q):
    fields = q.get("answers", {}) | q.get("bonus", {})
    context = normalize(" ".join([q.get("text", ""), *q.get("hints", ())]))
    title = normalize(primary(q))
    entity = "track" if q.get("audio_post") else ""
    if q["category"] == "philosophy":
        entity = answer_key(q["category"])
    for label, pattern in _ENTITY_RULES.get(q["category"], ()):
        if re.search(pattern, title) or re.search(pattern, context):
            entity = label
            break
    tags = {
        key: {normalize(value) for value in fields.get(key, ()) if value}
        for key in ("creator", "actor", "genre", "style", "place", "period", "language")
        if key != answer_key(q["category"])
    }
    years = [int(value) for value in fields.get("year", ()) if value.isdecimal() and len(value) <= 4]
    tokens = set(re.findall(r"[a-z]{4,}", title + " " + context)) - _NEUTRAL
    return entity, tags, years, tokens


def _related_score(q, q_features, other, features):
    entity, tags, years, tokens = q_features
    kind, other_tags, other_years, other_tokens = features
    score = 16 if entity and entity == kind else (-9 if entity and kind else 0)
    for key, weight in (("creator", 15), ("genre", 14), ("style", 13), ("place", 9),
                        ("period", 8), ("actor", 6), ("language", 2)):
        if tags.get(key, set()) & other_tags.get(key, set()):
            score += weight
    if years and other_years:
        delta = min(abs(a - b) for a in years for b in other_years)
        score += max(0, 8 - delta // 10)
    if tokens and other_tokens:
        score += 25 * len(tokens & other_tokens) / len(tokens | other_tokens)
    if q.get("question_type") == other.get("question_type"):
        score += 1
    return score


def choice_options(q, candidates):
    """Return one unambiguous correct answer and three related options, or None."""
    correct = primary(q)
    if not correct or len(correct) > 60 or "\n" in correct:
        return None
    wanted = _related_features(q)
    ranked = []
    for other in candidates:
        if other.get("category") != q.get("category") or other.get("_id") in RETIRED_IDS:
            continue
        if other.get("_id") is not None and other["_id"] == q.get("_id"):
            continue
        label = primary(other)
        if not label or len(label) > 60 or "\n" in label:
            continue
        names = {normalize(a) for a in aliases(other)}
        ranked.append((_related_score(q, wanted, other, _related_features(other)), random.random(), label, names))
    ranked.sort(key=lambda row: row[:2], reverse=True)
    used = {normalize(a) for a in aliases(q)}
    options = [correct]
    for _, _, label, names in ranked:
        if not names or names & used:
            continue
        options.append(label)
        used.update(names)
        if len(options) == 4:
            random.shuffle(options)
            return options, options.index(correct)
    return None


def choose(db, chat, categories, count, *, exclude=(), listen=False, mode="classic"):
    pool = list(
        db.cultural_questions.find(
            {
                "category": {"$in": list(categories)},
                **({"audio_post": {"$exists": True}} if listen else {}),
                "enabled": True,
                "_id": {"$nin": list(RETIRED_IDS.union(exclude))},
            }
        )
    )
    # Last appearance per question, including older sessions in other modes.
    # A fixed history window would forget questions in a larger collection.
    recent = {
        row["_id"]: row["last"]
        for row in db.cultural_history.aggregate(
            [
                {
                    "$match": {
                        "chat": chat,
                        "question": {"$in": [q["_id"] for q in pool]},
                    }
                },
                {"$group": {"_id": "$question", "last": {"$max": "$ended"}}},
            ]
        )
    }
    random.shuffle(pool)
    # Let new channel tracks appear first when the user picks Music.
    if set(categories) == {"music"}:
        pool.sort(key=lambda q: "audio_post" not in q)
    if mode == "easy":
        pool.sort(key=lambda q: q.get("difficulty") not in ("easy", "medium"))
    elif mode == "expert":
        pool.sort(key=lambda q: q.get("difficulty") != "hard")
    pool.sort(key=lambda q: recent.get(q["_id"], -1))
    if mode == "easy":
        distractors = {}
        for q in db.cultural_questions.find({
            "enabled": True, "category": {"$in": list(categories)},
            "_id": {"$nin": list(RETIRED_IDS)},
        }):
            distractors.setdefault(q["category"], []).append(q)
        chosen = []
        for q in pool:
            result = choice_options(q, distractors.get(q["category"], ()))
            if result is not None:
                options, correct_choice = result
                chosen.append(q | {"choices": options, "correct_choice": correct_choice})
                if len(chosen) == count:
                    break
    else:
        chosen = pool[:count]
    # Keep unseen questions first even when only a few are left. Shuffle
    # repeated questions within the batch so full games get a new order.
    unseen = [q for q in chosen if q["_id"] not in recent]
    repeats = [q for q in chosen if q["_id"] in recent]
    random.shuffle(repeats)
    if (
        not unseen
        and len(repeats) > 1
        and repeats[0]["_id"] == max(recent, key=recent.get)
    ):
        repeats[0], repeats[1] = repeats[1], repeats[0]
    return unseen + repeats
