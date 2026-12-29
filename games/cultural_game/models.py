from dataclasses import dataclass
from enum import Enum

ANSWER_WINDOW = 2
MODES = {"easy": "🟢 Asan", "classic": "🟡 Klassik", "expert": "🔴 Ekspert"}
NEW_MODES = {key: MODES[key] for key in ("easy", "classic")}

CATEGORIES = {
    "film": "🎬 Film/Serial",
    "literature": "📚 Ədəbiyyat",
    "art": "🎨 Rəsm",
    "music": "🎼 Musiqi",
    "architecture": "🏛 Memarlıq",
    "philosophy": "🧠 Fəlsəfə",
    "history": "📜 Tarix",
    "world_culture": "🌎 Dünya Mədəniyyəti",
    "flags": "🏳️ Bayraqlar",
    "aphorisms": "💬 Aforizmlər",
    "animals": "🐾 Heyvanlar",
}
PROMPTS = {
    "film": "Film/Serialın adı",
    "book": "Kitabın adı",
    "art": "Rəsmin adı",
    "poetry": "Əsərin adı",
    "theatre": "Pyesin adı",
    "music": "Əsərin adı",
    "architecture": "Tikilinin adı",
    "philosophy": "Filosofun adı",
    "history": "Şəxs, hadisə və ya anlayış",
    "world_culture": "Şəkildəki mədəniyyət nümunəsini tap",
    "flags": "Ölkənin adı",
    "aphorisms": "Aforizmin müəllifi",
    "animals": "Heyvanın adı",
}

# Keep the original categories in the question bank and immutable score ledger.
# They are question kinds used for accurate prompts, matching and distractors.
LITERATURE_KINDS = frozenset(("book", "poetry", "theatre"))
QUESTION_CATEGORIES = frozenset(PROMPTS)


def public_category(category):
    return "literature" if category in LITERATURE_KINDS else category


def category_label(category):
    return CATEGORIES.get(public_category(category), "Digər")


def expand_categories(categories):
    raw = set()
    for category in categories:
        if category == "literature":
            raw.update(LITERATURE_KINDS)
        else:
            raw.add(category)
    return sorted(raw)


def media_kind(q: dict) -> str:
    """Old movie rows remain movies; a TV row explicitly declares its type."""
    return (q.get("film_lookup") or {}).get("media_type", "movie")


def answer_key(category: str) -> str:
    return "creator" if category in {"philosophy", "aphorisms"} else "title"


def aliases(q: dict) -> list[str]:
    return q["answers"][answer_key(q["category"])]


def primary(q: dict) -> str:
    return aliases(q)[0]


def context(q: dict) -> str:
    """Optional detail, displayed only after the guess."""
    key = "title" if answer_key(q["category"]) == "creator" else "creator"
    details = q["answers"].get(key) or q.get("bonus", {}).get(key)
    return details[0] if details else ""


class Match(Enum):
    WRONG = 0
    PARTIAL = 1
    CORRECT = 2


@dataclass(frozen=True)
class Player:
    uid: int
    name: str
