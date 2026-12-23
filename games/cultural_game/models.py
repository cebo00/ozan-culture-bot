from dataclasses import dataclass
from enum import Enum

ANSWER_WINDOW = 2
MODES = {"easy": "🟢 Asan", "classic": "🟡 Klassik", "expert": "🔴 Ekspert"}
NEW_MODES = {key: MODES[key] for key in ("easy", "classic")}

CATEGORIES = {
    "film": "🎬 Film",
    "book": "📚 Kitab",
    "art": "🎨 Rəsm",
    "poetry": "✒️ Poeziya",
    "theatre": "🎭 Teatr",
    "music": "🎼 Musiqi",
    "architecture": "🏛 Memarlıq",
    "philosophy": "🧠 Fəlsəfə",
    "history": "🌍 Tarix",
}
PROMPTS = {
    "film": "Filmin adı",
    "book": "Kitabın adı",
    "art": "Rəsmin adı",
    "poetry": "Əsərin adı",
    "theatre": "Pyesin adı",
    "music": "Əsərin adı",
    "architecture": "Tikilinin adı",
    "philosophy": "Filosofun adı",
    "history": "Şəxs, hadisə və ya anlayış",
}


def answer_key(category: str) -> str:
    return "creator" if category == "philosophy" else "title"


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
