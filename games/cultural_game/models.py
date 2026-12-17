from dataclasses import dataclass
from enum import Enum

CATEGORIES = {
    "film": "🎬 Film",
    "book": "📚 Kitab",
    "art": "🎨 Rəsm",
    "poetry": "✒️ Poeziya",
    "theatre": "🎭 Teatr",
    "music": "🎼 Musiqi",
    "architecture": "🏛 Memarlıq",
    "philosophy": "🧠 Fəlsəfə",
    "history": "🌍 Tarix və mifologiya",
}
LABELS = {
    "title": "Əsər",
    "creator": "Müəllif",
    "style": "Üslub",
    "year": "İl",
    "character": "Personaj",
    "actor": "Aktyor",
    "museum": "Muzey",
    "movement": "Cərəyan",
    "place": "Yer",
    "period": "Dövr",
    "genre": "Janr",
    "line": "Növbəti misra",
    "tradition": "Ənənə",
}
TITLES = {
    "film": "Film",
    "book": "Kitab",
    "architecture": "Tikili",
    "poetry": "Şeir",
    "philosophy": "Anlayış",
    "history": "Cavab",
    "art": "Rəsm",
}
CREATORS = {
    "film": "Rejissor",
    "art": "Rəssam",
    "architecture": "Memar",
    "poetry": "Şair",
    "philosophy": "Filosof",
    "music": "Bəstəkar",
    "theatre": "Dramaturq",
}


def label(q, key):
    if key in q.get("bonus_labels", {}):
        return q["bonus_labels"][key]
    return {
        "title": TITLES.get(q["category"], "Əsər"),
        "creator": CREATORS.get(q["category"], "Müəllif"),
    }.get(key, LABELS[key])


def fields(q):
    return list(q["answers"])


def primary(q):
    return " — ".join(v[0] for v in q["answers"].values())


class Match(Enum):
    WRONG = 0
    PARTIAL = 1
    CORRECT = 2


@dataclass(frozen=True)
class Player:
    uid: int
    name: str
