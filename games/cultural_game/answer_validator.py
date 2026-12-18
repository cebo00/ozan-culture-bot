import re
import unicodedata
from functools import lru_cache

from rapidfuzz.distance import DamerauLevenshtein

from .models import Match


@lru_cache(4096)
def normalize(text: str) -> str:
    s = (
        unicodedata.normalize("NFKC", text)
        .casefold()
        .translate(str.maketrans("əıøł", "eiol"))
    )
    s = "".join(
        c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c)
    )
    # The possessive forms in Azerbaijani and Turkish differ in one consonant.
    s = re.sub(r"\bdernegi\b", "derneyi", s)
    return " ".join(re.sub(r"[\W_]+", " ", s).split())


def one(value, aliases, threshold):
    expected = [normalize(s) for s in aliases]
    if value in expected:
        return True
    if len(value) < 6 or value.isnumeric():
        return False
    for target in expected:
        if min(len(target), len(value)) < 6 or target.isnumeric():
            continue
        if len(value.split()) != len(target.split()) or re.findall(
            r"\d+", value
        ) != re.findall(r"\d+", target):
            continue
        if len(target.split()) > 1 and any(
            x != y and min(len(x), len(y)) < 3
            for x, y in zip(value.split(), target.split())
        ):
            continue
        d = DamerauLevenshtein.distance(value, target, score_cutoff=2)
        if d <= 2 and 100 * (1 - d / max(len(value), len(target))) >= threshold:
            return True
    return False


def match(text: str, aliases: list[str], threshold: int = 90) -> Match:
    """Only the requested field is scored. Never accept extra words or substrings."""
    if not text or len(text) > 300:
        return Match.WRONG
    value = normalize(text)
    if not value:
        return Match.WRONG
    if one(value, aliases, threshold):
        return Match.CORRECT
    if len(value) >= 4 and any(
        normalize(a).startswith(value + " ") or normalize(a).endswith(" " + value)
        for a in aliases
    ):
        return Match.PARTIAL
    return Match.WRONG
