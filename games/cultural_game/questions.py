import json
import random
import re
from functools import lru_cache
from pathlib import Path

from config import ROOT
from culture.visual_media import VISUAL_CATEGORIES, ready as visual_ready
from database import insert_missing

from . import variants
from .answer_validator import normalize, one
from .models import QUESTION_CATEGORIES, PROMPTS, aliases, answer_key, expand_categories, media_kind, primary, public_category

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
            q["category"] not in QUESTION_CATEGORIES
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
        if q["category"] in VISUAL_CATEGORIES and not media and (
                q["category"] in {"world_culture", "flags", "animals"} or q.get("question_type") != "clue"):
            raise ValueError(key)
        if q["category"] in {"world_culture", "flags", "animals"} and not _tag_values(q.get("quiz_tags"), "entity"):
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


def question_bank(directory=ROOT / "data"):
    directory = Path(directory)
    rows = json.loads((directory / FILES["cultural_questions"]).read_text(encoding="utf8"))
    # Preserve the original bank and all historical IDs. Append release records
    # independently so routine updates never rewrite the older content.
    for name in ("visual_questions.json", "questions_v27.json", "questions_flags.json", "questions_aphorisms.json", "questions_animals.json"):
        additions = directory / name
        if additions.exists():
            rows.extend(json.loads(additions.read_text(encoding="utf8")))
    media_file = directory / "visual_media.json"
    if media_file.exists():
        visuals = json.loads(media_file.read_text(encoding="utf8"))
        by_id = {q["_id"]: q for q in rows}
        for key, media in visuals.items():
            q = by_id[key]
            if q["category"] not in VISUAL_CATEGORIES:
                raise ValueError("Visual media category")
            q.update(media=media, question_type="image")
    return rows


def load(directory=ROOT / "data"):
    directory = Path(directory)
    rows = {
        "cultural_questions": question_bank(directory),
        "cultural_content": json.loads((directory / FILES["cultural_content"]).read_text(encoding="utf8")),
    }
    return {name: validate(items, name == "cultural_questions") for name, items in rows.items()}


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


@lru_cache(maxsize=1)
def packaged_variants():
    return variants.load_variants(question_bank())


def seed(db, directory=ROOT / "data", replace=False, *, include_variants=True):
    content = load(directory)
    if include_variants:
        extra = (packaged_variants() if directory == ROOT / "data" and not replace
                 else variants.load_variants(content["cultural_questions"], directory))
        variants.seed_variants(db, extra, replace=replace)
    for name, rows in content.items():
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
    # Reclassify the exact existing national-flag IDs, without touching their
    # history, scores, enabled status, aliases or media. On subsequent starts
    # update only the curated flag similarity metadata.
    if not replace:
        for q in content["cultural_questions"]:
            if q["category"] == "flags":
                db.cultural_questions.update_one(
                    {"_id": q["_id"], "category": {"$in": ["world_culture", "flags"]}},
                    {"$set": {"category": "flags", "flag_code": q["flag_code"],
                              "flag_peers": q["flag_peers"]}},
                )

    # Existing DB rows are insert-only by design. Supply newly verified image
    # fields to old visual questions without changing their aliases, scores,
    # activation state or any already-customized valid visual assets.
    if not replace:
        verified = {q["_id"]: q for q in content["cultural_questions"]
                    if q["category"] in VISUAL_CATEGORIES and visual_ready(q)}
        for row in db.cultural_questions.find(
                {"_id": {"$in": list(verified)}, "category": {"$in": list(VISUAL_CATEGORIES)}},
                {"category": 1, "media": 1}):
            q = verified[row["_id"]]
            if not visual_ready(row):
                db.cultural_questions.update_one(
                    {"_id": q["_id"], "category": q["category"], "media": row.get("media")},
                    {"$set": {"media": q["media"], "question_type": "image"}},
                )

    # Give pre-existing DB documents the editorial lookup/genre metadata
    # without overriding local edits, activation state, or existing tags.
    # Normal startup never revives a disabled film.
    if not replace:
        film_metadata = {q["_id"]: q for q in content["cultural_questions"]
                         if q["category"] == "film" and (q.get("film_lookup") or q.get("film_tags"))}
        if film_metadata:
            for row in db.cultural_questions.find(
                {"_id": {"$in": list(film_metadata)}, "category": "film"},
                {"film_lookup": 1, "film_tags": 1},
            ):
                q = film_metadata[row["_id"]]
                for key in ("film_lookup", "film_tags"):
                    if key not in row and q.get(key):
                        db.cultural_questions.update_one(
                            {"_id": q["_id"], "category": "film", key: {"$exists": False}},
                            {"$set": {key: q[key]}},
                        )

    db.cultural_questions.update_many(
        {"_id": {"$in": list(RETIRED_IDS)}, "enabled": True},
        {"$set": {"enabled": False}},
    )


# Editorial cohorts for the shipped bank. Membership can overlap: a title
# from the same regional cinema AND genre beats a match on just one axis.
_COHORTS = {
    "film": """
        az-classic: 001 002 003 004 005 011 012 013 014 015 016 017 018 019 020 031 033 034 035 041 042 043 044 045 047 048 049
        wedding-social-comedy: 001 002 003 012 017 033 041 042 047
        az-family-social-drama: 004 011 014 015 018 020 032 034 044 046 048 049 050
        az-war: 004 005 011 019 020 035
        az-period-epic: 005 016 019 031 035 043 045
        family-fantasy: 013 027 031 050 051 056 060
        world-war-drama: 021 038 039 005 011 035
        speculative: 007 022 025 040 054 056 057
        deception-perception: 007 022 026 053 055 058
        world-social-drama: 006 008 009 024 026 028 030 052
        crime-justice: 023 036 037 055 058 059
        historical-action: 010 029 043 045 053 315 316 317 318 321 322
        spy-action: 074 304 310 311
        space-opera: 025 077 081 083 168 205 273 282 283
        family-animation: 051 056 060 129 138 144 147 153 169 174 184 188 195 197 204 230 238 239 240 255 257 258 330 331 333 334 335 336 337 339 349 350 351 352
    """,
    "architecture": """
        bridge: 022 031 035 053
        cathedral: 003 007 018 020 025 032 045
        mosque: 036 040 054 059 mosque_s1 mosque_s2
        temple: 012 021 029 049 050 051
        tomb: 016 019 030 048 052 060
        palace: 008 009 011 015 024 046 047 055
        fortress: 014 023 034 037
        tower: 014 041 042 056 058
        museum: 004 005 026 027 044
        cultural-venue: 002 028 038 044
        modern-landmark: 001 002 004 005 006 012 028 038 044 056 057 058
        azerbaijan: 008 009 014 015 024 026 027 028 029 030 038 058 059 060
        islamic-architecture: 015 016 030 036 039 040 047 052 054 055 059 060
        europe-monument: 010 013 017 033 041 042 043
    """,
    "history": """
        person: 002 003 004 006 011 012 013 014 015 019 020 023 024 029 034 035 036 037 038 039 043 044 045 050 051 052 053 054 055 058 059 060 061 062 069 070 075 076 077 078 079 080 081 082 083
        battle: 010 022 033 056 065 084 085 086
        document: 031 032 046 048 057 063 068 088 090
        polity: 001 072 073 074
        reform-revolution: 047 064 066 071 087
        undertaking: 021 040 049 067 089 090 091
        publication: 041 042 pub_s1 pub_s2 pub_s3
        inscription: 030 inscription_s1 inscription_s2 inscription_s3
        classical-ruler: 012 015 023 051 052 053 054 082 083
        general: 011 014 024 034 045 050 052 053 058 060
        regional-ruler: 004 014 015 034 035 036 037 038 039 075
        azerbaijan-republic: 001 006 040 043 044 045 046 078 079
        azerbaijan-literary-culture: 002 003 019 020 041 042 076 077 080
        nineteenth-regional-treaty: 031 032 048
        ancient-battle: 022 084 085 086
        modern-europe: 056 057 063 064 065 068 071 088 089 090
    """,
    "music": """
        az-opera: 001 002 011 012 013 057 058
        az-ballet: 003 004 005 014 015 031 032
        western-opera: 008 010 023 024 025 026 038 039 041 042 043 044 045 046 047 048 049 050 051 052
        western-ballet: 006 021 022 028 053 054 055
        symphonic: 007 009 016 027 029 030 036 037 040
        mugham: 017 033 034 059 060
        az-song: 018 019 020 035 056
    """,
    "art": """
        portrait: 002 003 008 013 017 019 034 035 051 059
        landscape: 001 009 012 015 016 018 021 032 037 049 054 056
        daily-life: 010 011 020 024 028 029 030 031 036 039 040 055
        war-political: 026 027 033 038 043 047
        renaissance-sacred: 004 014 041 044 045 046
        avant-garde: 005 025 042 043 050 053 057 058 059 060
        post-impressionism: 001 020 021 022 029 031 039 052
    """,
    "book": """
        az-social: 001 003 004 013 014 015 016 017 018 019 032 033 034
        love-and-society: 002 005 011 025 029 043 044 045
        dystopian: 008 023 039 055 056 060
        crime-mystery: 007 012 027 041 051 052
        adventure: 020 021 024 026 040 042 046
        literary-fantasy: 009 010 022 028 031 035 036 047 053 054
        social-realist: 006 007 029 037 038 043 048 049 050 057 058 059
    """,
    "poetry": """
        az-homeland: 001 002 005 006 016 017 018 020 030 035 060
        classical-eastern: 003 004 011 012 013 014 015 023 041 042 043
        narrative-epic: 010 011 012 021 022 023 024 025 028 041 042 047 048 049 051 052
        nature-and-reflection: 008 009 016 026 031 033 037 040 054 055 056 058
        loss-and-memory: 007 034 036 046 057
        social-satire: 019 032 044 045 050
        english-romantic: 008 024 026 027 053 054 055 056
    """,
    "theatre": """
        az-social-satire: 001 004 017 018 019 031 042 043
        az-social-drama: 003 007 011 012 013 016 020 032 033 034
        az-historical-tragedy: 002 005 014 015 035 041 044 045
        shakespeare-tragedy: 006 021 022 023 024
        shakespeare-comedy: 036 037 049 050
        european-satire: 010 028 029 038 039 046 047 048
        psychological-drama: 007 008 009 026 027 053 054 055 056 057 058 059
        classical-tragedy: 025 051 052
    """,
    "philosophy": """
        ancient-greek: 002 003 011 012 013 014 015 041 042 043 044 045 046
        stoic-ethics: 012 013 031 032
        medieval: 010 018 019 020 021 022 040 047 048 049 050
        early-modern-knowledge: 001 008 023 024 033 051 052 053
        political-ethics: 005 007 025 026 034 035 039 054
        german-idealism: 004 006 027 028 057
        existential: 006 009 029 030 055 056
        analytic-pragmatic: 036 037 058 059 060
    """,
}

_CURATED = {
    f"{cat}_{num}": frozenset(label for label, nums in groups
                              if num in nums.split())
    for cat, raw in _COHORTS.items()
    for groups in [[line.strip().split(":", 1) for line in raw.splitlines() if line.strip()]]
    for num in {n for _, nums in groups for n in nums.split()}
}

# Extra verified name choices where the bank is sparse or two landmarks
# share a common alias (e.g. both mosques called “Blue Mosque”).
_SUPPLEMENTAL = (
    {"_id": "architecture_mosque_s1", "category": "architecture",
     "answers": {"title": ["Səlimiyyə məscidi", "Selimiye Camii"]},
     "bonus": {"place": ["Ədirnə", "Türkiyə"]}},
    {"_id": "architecture_mosque_s2", "category": "architecture",
     "answers": {"title": ["Ortaköy məscidi", "Böyük Məcidiyyə məscidi", "Ortaköy Camii"]},
     "bonus": {"place": ["İstanbul", "Türkiyə"]}},
    *(
        {"_id": f"history_{suffix}", "category": "history",
         "answers": {"title": titles}}
        for suffix, titles in (
            ("pub_s1", ["Ziya", "Ziya qəzeti"]),
            ("pub_s2", ["Kəşkül", "Kəşkül qəzeti"]),
            ("pub_s3", ["Füyuzat", "Füyuzat jurnalı"]),
            ("inscription_s1", ["Behistun kitabəsi", "Behistun yazısı"]),
            ("inscription_s2", ["Moav daşı", "Meşa steli", "Mesha Stele"]),
            ("inscription_s3", ["Kanopus fərmanı", "Canopus Decree"]),
        )
    ),
)

_HISTORY_KINDS = {"person", "battle", "document", "polity", "reform-revolution",
                  "undertaking", "publication", "inscription"}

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



# Film catalog metadata uses Azerbaijani and English genre names. Normalize
# these to the same semantic vocabulary rather than confusing fantasy with sci-fi.
_SCI_FI_AMBIGUOUS = {f"film_{n:03d}" for n in (
    223, 226, 232, 233, 240, 251, 270, 271, 273, 282, 283, 284,
    289, 290, 294, 296, 342,
)}
_FILM_GENRES = {
    "drama": ("dram", "drama", "drami"), "comedy": ("comedy", "komediya", "absurd"),
    "adventure": ("adventure", "macera"), "action": ("action", "aksiyon", "doyus"),
    "crime": ("crime", "cinayet", "kriminal", "detektiv"), "thriller": ("thriller", "triller", "trilleri"),
    "romance": ("romance", "romantika", "romantik"), "animation": ("animation", "animasiya"),
    "family": ("family", "aile"), "horror": ("horror", "qorxu"),
    "history": ("history", "tarix", "tarixi"), "war": ("war", "muharibe"),
    "biography": ("biography", "bioqrafiya", "bioqrafik"), "music": ("music", "musiqi", "musiqili", "muzikl"),
    "western": ("western", "vestern"), "mystery": ("mystery", "muemma", "sirli"),
    "superhero": ("superhero", "superqehreman"), "spy": ("spy", "casus"),
    "sport": ("sport", "idman"), "martial-arts": ("senetleri",),
}


def _film_genres(q, values):
    traits = set()
    for value in values:
        v = normalize(value)
        words = set(v.split())
        sci_fi = ("science fiction" in v or "elmi fantast" in v or "kosmik" in words
                  or ("fantastika" in words and q.get("_id") in _SCI_FI_AMBIGUOUS))
        if sci_fi:
            traits.add("sci-fi")
        elif words & {"fantastika", "fantastik", "fantasy", "fentezi", "fantastikasi"}:
            traits.add("fantasy")
        categories = {genre for genre, variants in _FILM_GENRES.items() if words & set(variants)}
        traits.update(categories)
        if not categories and not sci_fi and not words & {"fantastika", "fantastik", "fantasy", "fentezi", "fantastikasi"}:
            traits.add(v)
    return traits


def _tag_values(metadata, key):
    values = metadata.get(key, ()) if isinstance(metadata, dict) else ()
    return tuple(x for x in values if isinstance(x, str) and x.strip()) if isinstance(values, (list, tuple)) else ()

@lru_cache(maxsize=1)
def editorial_tags():
    """Versioned semantic annotations; no database rewrite or score change."""
    path = ROOT / "data" / "related_tags_v27.json"
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf8"))
    if not isinstance(raw, dict):
        raise ValueError("Editorial question metadata")
    return raw


def question_tags(q):
    existing = q.get("quiz_tags") or {}
    extra = editorial_tags().get(q.get("_id"), {})
    if not extra:
        return existing
    # Curated answer type is authoritative for the known catalog ID; preserve
    # both shipped and local tags on other axes, with no duplicates.
    result = dict(existing)
    for key, values in extra.items():
        if key == "entity":
            result[key] = list(dict.fromkeys(values))
        else:
            result[key] = list(dict.fromkeys((*_tag_values(existing, key), *values)))
    return result


def _related_features(q):
    fields = q.get("answers", {}) | q.get("bonus", {})
    context = normalize(" ".join([q.get("text", ""), *q.get("hints", ())]))
    title = normalize(primary(q))
    entity = "track" if q.get("audio_post") else ""
    if q["category"] == "philosophy":
        entity = answer_key(q["category"])
    editorial = question_tags(q)
    curated = _CURATED.get(q.get("_id"), frozenset()) | frozenset(_tag_values(editorial, "cohort"))
    if not entity:
        entity = next(iter(_tag_values(editorial, "entity")), "")
    if q["category"] == "history" and not entity:
        entity = next(iter(sorted(curated & _HISTORY_KINDS)), entity)
    # The answer's own name is more reliable than a clue mentioning a
    # neighboring landmark or a battle won by the person being asked for.
    if not entity:
        for value in (title, context):
            entity = next(
                (label for label, pattern in _ENTITY_RULES.get(q["category"], ())
                 if re.search(pattern, value)), ""
            )
            if entity:
                break
    tags = {
        key: {normalize(value) for value in fields.get(key, ()) if value}
        for key in ("creator", "actor", "genre", "style", "place", "period", "language")
        if key != answer_key(q["category"])
    }
    for canonical, alternate in (("genre", "type"), ("style", "movement"),
                                  ("place", "country"), ("place", "city")):
        tags[canonical].update(normalize(x) for x in fields.get(alternate, ()))
    if entity == "track":
        label, _, artist = q.get("explanation", "").partition("·")
        artist = artist.strip()
        if label.strip() == "İfaçı" and artist:
            tags["creator"].add(normalize(artist))
            # A collaboration can still share a real credited performer.
            tags["creator"].update(normalize(x) for x in re.split(r"\s+(?:feat\.?|ft\.?|və|&|x)\s+", artist, flags=re.I) if x.strip())
    for key in tags:
        tags[key].update(normalize(x) for x in _tag_values(editorial, key))
    film_tags = q.get("film_tags") or {}
    if q["category"] == "film":
        tags["genre"].update(_film_genres(q, _tag_values(film_tags, "genre")))
        # Both legacy metadata and editorial tags use mixed hyphen/space spellings.
        canonical = {"sci fi": "sci-fi", "martial arts": "martial-arts",
                     "psychological thriller": "psychological-thriller",
                     "film noir": "film-noir", "family drama": "family-drama"}
        tags["genre"] = {canonical.get(normalize(x), x) for x in tags["genre"]}
        tags["creator"].update(normalize(x) for x in _tag_values(film_tags, "director"))
        country_alias = {"abs": "us", "amerika birlesmis statlari": "us", "boyuk britaniya": "gb", "birlesmis kralliq": "gb", "yaponiya": "jp", "fransa": "fr", "almaniya": "de", "italiya": "it"}
        tags["place"].update(country_alias.get(normalize(x), normalize(x)) for x in _tag_values(film_tags, "country"))
    years = [int(value) for value in fields.get("year", ()) if value.isdecimal() and len(value) <= 4]
    film_year = (q.get("film_lookup") or {}).get("year")
    if isinstance(film_year, int):
        years.append(film_year)
    tokens = set(re.findall(r"[a-z]{4,}", title + " " + context)) - _NEUTRAL
    return entity, tags, years, tokens, curated


def _related_score(q, q_features, other, features):
    entity, tags, years, tokens, curated = q_features
    kind, other_tags, other_years, other_tokens, other_curated = features
    if q["category"] == "flags":
        # Never present virtually indistinguishable flags as rival options;
        # then favor the closest color/layout matches from the bundled images.
        pair = frozenset((q.get("flag_code"), other.get("flag_code")))
        if pair in {frozenset(("ro", "td")), frozenset(("id", "mc")), frozenset(("nl", "lu"))}:
            return None
        peers = q.get("flag_peers", [])
        code = other.get("flag_code")
        if code in peers:
            return 200 - 10 * peers.index(code)
        return 10
    if q["category"] == "animals":
        peers = q.get("animal_peers", ())
        if other.get("_id") in peers:
            return 300 - peers.index(other["_id"]) if isinstance(peers, list) else 300
    if (entity == "track") != (kind == "track"):
        return None  # A recording title should never be mixed with an opera or ballet.
    if q["category"] in {"history", "world_culture"} and entity and kind and entity != kind:
        return None  # Match the answer type, never offer a dish for a flag or a person for a battle.
    shared = curated & other_curated
    same_architecture_kind = shared & {
        "bridge", "cathedral", "mosque", "temple", "tomb",
        "palace", "fortress", "tower", "museum", "cultural-venue",
    } if q["category"] == "architecture" else ()
    score = (33 * len(shared) + (80 if same_architecture_kind else 0)) + (12 if entity and entity == kind else (-12 if entity and kind else 0))
    for key, weight in (("creator", 21), ("genre", 26), ("style", 19), ("place", 14),
                        ("period", 8), ("actor", 6), ("language", 2)):
        if tags.get(key, set()) & other_tags.get(key, set()):
            if key == "genre":
                matched = tags[key] & other_tags[key]
                score += weight + 8 * (len(matched) - 1)
                if q["category"] == "film" and matched & {"sci-fi", "fantasy", "animation", "superhero", "spy", "western", "martial-arts"}:
                    score += 22
            else:
                score += weight
    if years and other_years:
        delta = min(abs(a - b) for a in years for b in other_years)
        score += max(0, 8 - delta // 10)
    if tokens and other_tokens:
        score += 25 * len(tokens & other_tokens) / len(tokens | other_tokens)
    if q.get("question_type") == other.get("question_type"):
        score += 1
    return score


# Semantic match beats all generic token/year/random tie-breakers. In particular,
# an animated poster must not be surrounded by unrelated live-action dramas
# merely because the films share a country or release decade.
_SPECIFIC_FILM_GENRES = frozenset({
    "sci-fi", "fantasy", "animation", "superhero", "spy", "western",
    "martial-arts", "horror", "crime", "war", "history", "biography",
    "music", "sport", "mystery",
})


def _title_script(q):
    import unicodedata
    title = primary(q)
    counts = {}
    for char in title:
        if char.isalpha():
            script = unicodedata.name(char, "").split(" ", 1)[0]
            if script:
                counts[script] = counts.get(script, 0) + 1
    script = max(counts, key=counts.get) if counts else "OTHER"
    # Discriminate obvious Azerbaijani/Turkish orthography without claiming
    # a song's language from its spelling. This is only a last-resort grouping.
    orthography = "az-tr" if any(c in title.casefold() for c in "əıöüçşğ") else "plain"
    return script, orthography, len(normalize(title).split())


def relation_tier(q, wanted, other, features):
    entity, tags, years, tokens, cohorts = wanted
    kind, other_tags, other_years, other_tokens, other_cohorts = features
    shared = cohorts & other_cohorts
    overlaps = {key: tags.get(key, set()) & other_tags.get(key, set())
                for key in ("creator", "genre", "style", "place", "period", "actor", "language")}
    same_entity = bool(entity and kind and entity == kind)
    years_close = bool(years and other_years and min(abs(a-b) for a in years for b in other_years) <= 12)
    if q["category"] == "flags":
        if not same_entity:
            return 0
        return 6 if other.get("flag_code") in q.get("flag_peers", ()) else 3
    if q["category"] == "animals":
        if not same_entity:
            return 0
        if other.get("_id") in q.get("animal_peers", ()):
            return 7
        return 6 if shared else 5 if overlaps["genre"] else 0
    if q["category"] == "aphorisms":
        if not same_entity:
            return 0
        return 6 if shared else 5 if overlaps["genre"] or overlaps["period"] else 3
    if q["category"] == "world_culture":
        if not same_entity:
            return 0
        return 6 if shared else 5 if overlaps["genre"] or overlaps["style"] else 3
    if q["category"] in {"art", "architecture"} and entity and kind and not same_entity:
        return 0
    if q["category"] == "film":
        animated_a = bool("animation" in tags["genre"] or tags["style"] & {"anime", "western animation"})
        animated_b = bool("animation" in other_tags["genre"] or other_tags["style"] & {"anime", "western animation"})
        if animated_a != animated_b:
            return 0  # A cartoon among live-action variants is an immediate giveaway.
        if animated_a and overlaps["style"]:
            return 7
        # Existing hand-curated film cohorts capture franchises and narrowly
        # comparable subjects; genre is more useful than a generic country tag.
        if shared:
            return 6
        genres = overlaps["genre"]
        if genres & _SPECIFIC_FILM_GENRES:
            return 5
        if genres and (overlaps["creator"] or overlaps["place"] or years_close):
            return 4
        if genres or overlaps["creator"] or overlaps["actor"]:
            return 3
        if overlaps["place"] and years_close:
            return 1
        return 0
    if entity == "track" and kind == "track":
        if overlaps["creator"]:
            return 6
        a, b = _title_script(q), _title_script(other)
        if a[:2] == b[:2]:
            return 3 if abs(a[2] - b[2]) <= 1 else 2
        return 1 if a[0] == b[0] else 0
    # Exact musical form and building type outrank an equally broad nationality.
    if q["category"] in {"music", "architecture"} and same_entity:
        if shared or overlaps["genre"] or overlaps["style"]:
            return 7
        return 6
    # Explicit cohorts and precise type have priority over generic era/place.
    if shared:
        return 6
    if overlaps["creator"] or overlaps["genre"] or overlaps["style"]:
        return 5 if same_entity or not (entity and kind) else 3
    if same_entity and entity not in {"creator", "painting", "work", "person"}:
        return 4
    if overlaps["period"] or (overlaps["place"] and (same_entity or years_close)):
        return 3
    if same_entity and (tokens & other_tokens or years_close or overlaps["place"]):
        return 2
    if tokens and other_tokens and len(tokens & other_tokens) >= 2:
        return 1
    return 0


@lru_cache(maxsize=1)
def supplemental_bank():
    """Verified title-only plausible options, never selected as questions."""
    path = ROOT / "data" / "related_choices_v27.json"
    return _SUPPLEMENTAL + tuple(json.loads(path.read_text(encoding="utf8")) if path.exists() else ())


def choice_options(q, candidates):
    """Return one unambiguous correct answer and three related options, or None."""
    if "alternatives" in q:
        return variants.choices(q)
    correct = primary(q)
    if not correct or len(correct) > 60 or "\n" in correct:
        return None
    wanted = _related_features(q)
    ranked = []
    curated_choices = (
        item for item in supplemental_bank()
        if item.get("category") == q.get("category")
        and (wanted[-1] & _related_features(item)[-1]
             or (wanted[0] and wanted[0] == _related_features(item)[0]))
    )
    for other in (*candidates, *curated_choices):
        if "alternatives" in other or other.get("category") != q.get("category") or other.get("_id") in RETIRED_IDS:
            continue
        if other.get("_id") is not None and other["_id"] == q.get("_id"):
            continue
        if q["category"] == "film" and media_kind(q) != media_kind(other):
            continue
        label = primary(other)
        if not label or len(label) > 60 or "\n" in label:
            continue
        names = {normalize(a) for a in aliases(other)}
        features = _related_features(other)
        score = _related_score(q, wanted, other, features)
        if score is not None:
            tier = relation_tier(q, wanted, other, features)
            ranked.append((tier, score, random.random(), label, names))
    ranked.sort(key=lambda row: row[:3], reverse=True)
    used = {normalize(a) for a in aliases(q)}
    options = [correct]
    for tier, _, _, label, names in ranked:
        if tier == 0:
            continue
        if not names or any(
            one(name, list(used), 90) or any(one(previous, [name], 90) for previous in used)
            for name in names
        ):
            continue
        options.append(label)
        used.update(names)
        if len(options) == 4:
            random.shuffle(options)
            return options, options.index(correct)
    return None


def balanced_rounds(pool, count, prepare=lambda q: q, *, rng=random, category_recent=None):
    """Draw one playable question per public category, then start another cycle.

    The pool is already ordered by that category's freshness/difficulty rules.
    Invalid choices are skipped within their own category, so a large music
    archive (or literature's three storage categories) cannot dominate.
    """
    buckets = {}
    for q in pool:
        buckets.setdefault(public_category(q["category"]), []).append(q)
    streams = {key: iter(rows) for key, rows in buckets.items()}
    chosen = []
    last = None
    while streams and len(chosen) < count:
        keys = list(streams)
        rng.shuffle(keys)
        # For a partial cycle, prioritize categories this chat has seen least
        # recently. Full cycles always include every available category.
        if category_recent is not None and count - len(chosen) < len(keys):
            keys.sort(key=lambda key: category_recent.get(key, -1))
        if len(keys) > 1 and keys[0] == last:
            keys[0], keys[1] = keys[1], keys[0]
        for key in keys:
            for q in streams[key]:
                candidate = prepare(q)
                if candidate is not None:
                    chosen.append(candidate)
                    last = key
                    break
            else:
                del streams[key]
            if len(chosen) == count:
                return chosen
    return chosen


def choose(db, chat, categories, count, *, exclude=(), listen=False, mode="classic"):
    categories = expand_categories(categories)
    exclude = {variants.source_id(key) for key in exclude}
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
    pool = [q for q in pool if visual_ready(q)]
    pool = [q for q in pool if q.get("category") != "film" or media_kind(q) != "tv" or q.get("film_poster")]
    # Once the verified film catalog is active, never fall back to an
    # unreviewed text film, even when an exclusion reduces the pool.
    if db.cultural_questions.find_one({"category": "film", "enabled": True, "film_poster": {"$exists": True}}, {"_id": 1}):
        pool = [q for q in pool if q["category"] != "film" or q.get("film_poster")]
    pool = variants.expand_pool(db, pool)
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
    # Among unseen prompts rotate away from a recently shown image or text.
    source_recent = {}
    for key, last in recent.items():
        source = variants.source_id(key)
        source_recent[source] = max(last, source_recent.get(source, -1))
    pool.sort(key=lambda q: (recent.get(q["_id"], -1),
                             source_recent.get(q.get("parent", q["_id"]), -1)))
    if mode == "easy":
        distractors = {}
        for q in db.cultural_questions.find({
            "enabled": True, "category": {"$in": list(categories)},
            "_id": {"$nin": list(RETIRED_IDS)},
        }):
            if visual_ready(q):
                distractors.setdefault(q["category"], []).append(q)
        def prepare(q):
            result = choice_options(q, distractors.get(q["category"], ()))
            if result is None:
                return None
            options, correct_choice = result
            return q | {"choices": options, "correct_choice": correct_choice}
    else:
        def prepare(q):
            return q
    prepare = variants.distinct_sources(prepare)
    if len({public_category(q["category"]) for q in pool}) > 1:
        last_seen = {}
        for q in pool:
            key = public_category(q["category"])
            last_seen[key] = max(last_seen.get(key, -1), recent.get(q["_id"], -1))
        return balanced_rounds(pool, count, prepare, category_recent=last_seen)
    chosen = []
    for q in pool:
        candidate = prepare(q)
        if candidate is not None:
            chosen.append(candidate)
            if len(chosen) == count:
                break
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
