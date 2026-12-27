"""Optional verified textless TMDB film posters; absent assets never disable text rounds."""
import hashlib
import json
import logging
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from tempfile import NamedTemporaryFile
from threading import Lock
from functools import lru_cache
from io import BytesIO

import requests
from games.cultural_game.models import media_kind
from PIL import Image
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "data" / "film_posters.json"
MEDIA = ROOT / "assets" / "media"
LOGO = ROOT / "assets" / "tmdb-credit.png"
CACHE_DIR = ROOT / ".poster-cache"
_cache_locks = [Lock() for _ in range(31)]
NOTICE = "This product uses the TMDB API but is not endorsed or certified by TMDB."
FILE_PATH = re.compile(r"/[A-Za-z0-9_-]{5,100}\.jpg")
QUESTION_ID = re.compile(r"[a-z0-9_-]{1,48}")
DIGEST = re.compile(r"[a-f0-9]{64}")
CAPTION = "Bu film hansıdır?"
TV_CAPTION = "Bu serial hansıdır?"
IMAGE_HOST = "https://image.tmdb.org/t/p/w500"
LIMIT = 4 * 1024 * 1024
log = logging.getLogger(__name__)


def title_key(text):
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


def identity(q):
    lookup = q.get("film_lookup") or {}
    title = lookup.get("title")
    aliases = q.get("answers", {}).get("title", ())
    val = lookup.get("year") or next(iter(q.get("bonus", {}).get("year", ())), "")
    if not re.fullmatch(r"\d{4}", str(val)):
        return (), ""
    return tuple(dict.fromkeys(x.strip() for x in (title, *aliases) if isinstance(x, str) and x.strip())), str(val)


def same_movie(row, titles, year):
    keys = {title_key(x) for x in titles}
    return (
        type(row.get("id")) is int and row["id"] > 0
        and str(row.get("release_date") or "")[:4] == year
        and any(isinstance(row.get(k), str) and title_key(row[k]) in keys
                for k in ("title", "original_title"))
    )


def poster_caption(q):
    return TV_CAPTION if media_kind(q) == "tv" else CAPTION


def poster_identity(entry):
    kind = entry.get("media_type", "movie")
    return kind, entry.get("tv_id" if kind == "tv" else "movie_id")


def same_tv(row, titles, year):
    keys = {title_key(x) for x in titles}
    return (
        type(row.get("id")) is int and row["id"] > 0
        and str(row.get("first_air_date") or "")[:4] == year
        and any(isinstance(row.get(k), str) and title_key(row[k]) in keys
                for k in ("name", "original_name"))
    )


def valid(entry, q):
    if not isinstance(entry, dict):
        return False
    titles, year = identity(q)
    kind, tmdb_id = poster_identity(entry)
    lookup = q.get("film_lookup") or {}
    return (
        q.get("category") == "film"
        and kind in {"movie", "tv"} and kind == media_kind(q)
        and type(tmdb_id) is int and tmdb_id > 0
        and (kind != "tv" or lookup.get("tmdb_id") == tmdb_id)
        and entry.get("language") is None and "language" in entry
        and entry.get("title_free_reviewed") is True
        and isinstance(entry.get("title"), str) and title_key(entry["title"]) in {title_key(x) for x in titles}
        and entry.get("year") == year
        and isinstance(entry.get("poster_path"), str) and FILE_PATH.fullmatch(entry["poster_path"])
        and isinstance(entry.get("sha256"), str) and DIGEST.fullmatch(entry["sha256"])
    )


def filename(digest):
    return f"tmdb-{digest}.jpg"


def fetch_image(path):
    if not isinstance(path, str) or not FILE_PATH.fullmatch(path):
        raise ValueError("Invalid poster path")
    with requests.get(IMAGE_HOST + path, stream=True, allow_redirects=False, timeout=12) as response:
        if response.status_code != 200:
            raise OSError(f"Poster HTTP {response.status_code}")
        chunks = bytearray()
        for chunk in response.iter_content(65536):
            chunks.extend(chunk)
            if len(chunks) > LIMIT:
                raise ValueError("Poster too large")
    try:
        with Image.open(BytesIO(chunks)) as img:
            if img.format != "JPEG" or max(img.size) > 3000:
                raise ValueError("Expected a bounded JPEG asset")
            img.verify()
    except Image.DecompressionBombError as exc:
        raise ValueError("Poster dimensions exceed safety limit") from exc
    return bytes(chunks)


def cache_path(digest):
    if not isinstance(digest, str) or not DIGEST.fullmatch(digest):
        raise ValueError("Invalid reviewed digest")
    return CACHE_DIR / filename(digest)


def cached_digests():
    # Candidate preference only; read_remote still verifies the exact hash.
    try:
        return {p.name[5:-4] for p in CACHE_DIR.glob("tmdb-*.jpg")
                if DIGEST.fullmatch(p.name[5:-4])}
    except OSError:
        return set()


def cached_bytes(digest):
    try:
        path = cache_path(digest)
        if path.stat().st_size > LIMIT:
            return None
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() == digest:
            return data
    except OSError:
        pass
    return None


@lru_cache(maxsize=8)
def read_remote(path, digest):
    if not isinstance(path, str) or not FILE_PATH.fullmatch(path):
        raise ValueError("Invalid poster path")
    target = cache_path(digest)
    with _cache_locks[int(digest[:6], 16) % len(_cache_locks)]:
        data = cached_bytes(digest)
        if data is not None:
            return data
        data = fetch_image(path)
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("Remote poster no longer matches the reviewed bytes")
        # The cache is an app-private, temporary copy, not committed artwork.
        # A failed write never prevents the verified image from being displayed.
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=target.parent, delete=False) as f:
                temp = Path(f.name)
                try:
                    f.write(data)
                    f.flush()
                    temp.replace(target)
                finally:
                    temp.unlink(missing_ok=True)
        except OSError:
            log.warning("Poster cache write failed")
        return data


def warm_cache(stop, progress, *, workers=6):
    """Preload approved image bytes away from Telegram polling and game timers."""
    try:
        rows = json.loads(MANIFEST.read_text())
        from games.cultural_game.questions import question_bank
        bank = question_bank(ROOT / "data")
        entries = [rows[q["_id"]] for q in bank
                   if q["_id"] in rows and valid(rows[q["_id"]], q)
                   and rows[q["_id"]].get("store") == "cdn"]
    except (OSError, ValueError, TypeError, KeyError):
        log.warning("Poster cache manifest could not be loaded")
        return
    known = {e["sha256"] for e in entries}
    try:
        for file in CACHE_DIR.glob("tmdb-*.jpg"):
            if file.name[5:-4] not in known:
                file.unlink(missing_ok=True)
    except OSError:
        pass

    def preload(entry):
        if stop.is_set():
            return False
        try:
            read_remote(entry["poster_path"], entry["sha256"])
            return cached_bytes(entry["sha256"]) is not None
        except (OSError, ValueError):
            return False

    ready = set()
    # Retries only missing images, at a bounded cadence. No external API key.
    while not stop.is_set():
        pending = [e for e in entries if e["sha256"] not in ready]
        if not pending:
            return
        progress(len(ready), len(entries))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for entry, ok in zip(pending, pool.map(preload, pending)):
                if ok:
                    ready.add(entry["sha256"])
                progress(len(ready), len(entries))
        if len(ready) == len(entries):
            return
        if stop.wait(120):
            return


def read_media(media):
    file = media.get("file", "")
    if not re.fullmatch(r"tmdb-[a-f0-9]{64}\.jpg", file):
        raise ValueError("Invalid reviewed poster filename")
    digest = file[5:-4]
    if media.get("poster_path"):
        if media.get("sha256") != digest:
            raise ValueError("Reviewed poster digest mismatch")
        return read_remote(media["poster_path"], digest)
    path = MEDIA / file
    if path.stat().st_size > LIMIT:
        raise ValueError("Poster too large")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("Local poster no longer matches the reviewed bytes")
    return data


def global_film(q):
    countries = (q.get("film_tags") or {}).get("country", [])
    return media_kind(q) == "movie" and bool(countries) and "AZ" not in countries


def apply(db, *, manifest=MANIFEST, media_dir=MEDIA, logo=LOGO):
    """Reconcile Mongo with trusted reviewed manifest and immutable local bytes."""
    try:
        rows = json.loads(manifest.read_text()) if manifest.is_file() and logo.is_file() else {}
    except (OSError, ValueError):
        rows = {}
        log.warning("Film poster manifest unreadable")
    if not isinstance(rows, dict):
        rows = {}
    bank = list(db.cultural_questions.find({"category": "film"}))
    current_by_id = {q["_id"]: q for q in bank}
    existing = {q["_id"] for q in bank if q.get("enabled") and not q.get("film_poster_unlocked")}
    accepted = {}
    used_films, used_images = set(), set()
    global_count = 0
    for q in sorted(bank, key=lambda x: (media_kind(x) != "movie", x["_id"] not in existing)):
        entry = rows.get(q["_id"])
        if not valid(entry, q) or poster_identity(entry) in used_films or entry["sha256"] in used_images:
            continue
        file = filename(entry["sha256"])
        if entry.get("store") != "cdn":
            try:
                if hashlib.sha256((media_dir / file).read_bytes()).hexdigest() != entry["sha256"]:
                    continue
            except OSError:
                continue
        kind, tmdb_id = poster_identity(entry)
        accepted[q["_id"]] = {
            "file": file, "clue": True, "source": f"https://www.themoviedb.org/{kind}/{tmdb_id}",
            "attribution": "TMDB", "license": "TMDB API",
        }
        if entry.get("store") == "cdn":
            accepted[q["_id"]]["poster_path"] = entry["poster_path"]
            accepted[q["_id"]]["sha256"] = entry["sha256"]
        global_count += int(global_film(q))
        used_films.add(poster_identity(entry))
        used_images.add(entry["sha256"])
    if global_count < 200:
        accepted.clear()
    db.cultural_questions.update_many(
        {"category": "film", "_id": {"$nin": list(accepted)}, "film_poster_unlocked": True},
        {"$set": {"enabled": False}, "$unset": {"film_poster": "", "film_poster_unlocked": ""}},
    )
    db.cultural_questions.update_many(
        {"category": "film", "_id": {"$nin": list(accepted)}, "film_poster": {"$exists": True}},
        {"$unset": {"film_poster": ""}},
    )
    for qid, media in accepted.items():
        updates = {"film_poster": media}
        if qid not in existing:
            updates.update(enabled=True, film_poster_unlocked=True)
        # Unchanged posters need no individual round-trip on each Render restart.
        if any(current_by_id[qid].get(key) != value for key, value in updates.items()):
            db.cultural_questions.update_one({"_id": qid}, {"$set": updates})
    return len(accepted)


def credits(bot, db, chat):
    """Keep film data and poster acknowledgments in the distinct credits section."""
    imdb_credit = "Information courtesy of IMDb (https://www.imdb.com). Used with permission."
    if not db.cultural_questions.find_one({"film_poster": {"$exists": True}}, {"_id": 1}):
        return bot.send_message(chat, f"Hazırda TMDB posterləri aktiv deyil.\n\n{imdb_credit}")
    with LOGO.open("rb") as logo:
        return bot.send_photo(chat, logo, caption=(
            f"Poster mənbəyi: https://www.themoviedb.org\n\n{NOTICE}\n\n{imdb_credit}"
        ))
