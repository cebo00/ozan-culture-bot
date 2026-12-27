"""Discover, inspect, and approve real TMDB poster artwork without auto-promotion."""
import argparse
import hashlib
import json
import os
from pathlib import Path

import requests

from culture.film_posters import FILE_PATH, LOGO, MANIFEST, MEDIA, QUESTION_ID, ROOT, filename, identity, same_movie, same_tv, valid, fetch_image
from games.cultural_game.models import media_kind

API = "https://api.themoviedb.org/3"


def api(token, path, params):
    response = requests.get(API + path, params=params, headers={"Authorization": "Bearer " + token},
                            allow_redirects=False, timeout=12)
    if response.status_code != 200:
        raise RuntimeError(f"TMDB HTTP {response.status_code}")
    return response.json()


def discover(q, fetch):
    titles, year = identity(q)
    if not year:
        return []
    kind = media_kind(q)
    if kind == "tv":
        # TV discovery starts from a catalog-selected ID, but still verifies the
        # API's exact identity before obtaining its own poster collection.
        media_id = (q.get("film_lookup") or {}).get("tmdb_id")
        if type(media_id) is not int or media_id <= 0:
            return []
        row = fetch(f"/tv/{media_id}", {"language": "en-US"})
        if row.get("id") != media_id or not same_tv(row, titles, year):
            return []
        entry_id = {"media_type": "tv", "tv_id": media_id}
    elif kind == "movie":
        matches = {}
        for title in titles:
            r = fetch("/search/movie", {"query": title, "year": year, "include_adult": "false"})
            for row in r.get("results", []):
                if same_movie(row, titles, year):
                    matches[row["id"]] = row
        if len(matches) != 1:
            return []
        media_id = next(iter(matches))
        entry_id = {"movie_id": media_id}
    else:
        return []
    posters = fetch(f"/{kind}/{media_id}/images", {"include_image_language": "null"}).get("posters", [])
    return [{**entry_id, "poster_path": p["file_path"], "language": None,
             "title": titles[0], "year": year}
            for p in posters if "iso_639_1" in p and p["iso_639_1"] is None
            and isinstance(p.get("file_path"), str) and FILE_PATH.fullmatch(p["file_path"])
            and 0 < p.get("width", 0) <= 8192 and 0 < p.get("height", 0) <= 8192][:8]


def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_bytes(data)
    temp.replace(path)


def object_file(path):
    return json.loads(path.read_text()) if path.exists() else {}


def image(entry):
    return fetch_image(entry.get("poster_path"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--review-dir", type=Path, default=Path(".poster-review"))
    sub = parser.add_subparsers(dest="action", required=True)
    scan = sub.add_parser("discover")
    scan.add_argument("--limit", type=int, default=0)
    scan.add_argument("--retry-missing", action="store_true")
    for action in ("preview", "approve"):
        cmd = sub.add_parser(action)
        cmd.add_argument("question")
        cmd.add_argument("number", type=int)
        if action == "approve":
            cmd.add_argument("--title-free-reviewed", action="store_true", required=True)
            cmd.add_argument("--local-assets", action="store_true", help="Store reviewed bytes in an authorized private deployment pack")
    args = parser.parse_args()
    from games.cultural_game.questions import question_bank
    bank = {q["_id"]: q for q in question_bank(ROOT / "data")
            if q.get("category") == "film"}
    base = args.review_dir
    staging = base / "candidates.json"
    candidates = object_file(staging)
    if args.action == "discover":
        token = os.environ.get("TMDB_READ_TOKEN")
        if not token:
            parser.error("Set TMDB_READ_TOKEN in your private shell environment")
        ids = [qid for qid in bank if qid not in candidates or (args.retry_missing and not candidates[qid])]
        for qid in (ids[:args.limit] if args.limit > 0 else ids):
            try:
                candidates[qid] = discover(bank[qid], lambda p, v: api(token, p, v))
            except (requests.RequestException, ValueError, RuntimeError) as exc:
                print(f"{qid}: TMDB lookup stopped ({type(exc).__name__}); retry to resume.")
                return 1
            atomic(staging, json.dumps(candidates, indent=2, ensure_ascii=False).encode())
            print(f"{qid}: {len(candidates[qid])} potential posters")
        return 0
    qid, idx = args.question, args.number - 1
    if not QUESTION_ID.fullmatch(qid) or qid not in bank or not 0 <= idx < len(candidates.get(qid, [])):
        parser.error("Unknown question or candidate number")
    entry = candidates[qid][idx]
    dst = base / f"{qid}-{idx + 1}.jpg"
    meta = dst.with_suffix(".json")
    if args.action == "preview":
        data = image(entry)
        atomic(dst, data)
        atomic(meta, json.dumps({"candidate": entry, "sha256": hashlib.sha256(data).hexdigest()}).encode())
        print(f"Inspect {dst}; confirm correct movie and no title/text before approving.")
        return 0
    if not LOGO.is_file():
        parser.error("Install an official TMDB credit logo at assets/tmdb-credit.png before approval")
    if not dst.exists() or not meta.exists():
        parser.error("First run preview and visually review the file")
    data = dst.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if object_file(meta) != {"candidate": entry, "sha256": digest}:
        parser.error("Candidate or preview bytes changed; preview and review again")
    row = dict(entry, title_free_reviewed=True, sha256=digest, store="local" if args.local_assets else "cdn")
    if not valid(row, bank[qid]):
        parser.error("Invalid candidate metadata")
    applied = object_file(MANIFEST)
    applied[qid] = row
    if args.local_assets:
        atomic(MEDIA / filename(digest), data)
    atomic(MANIFEST, json.dumps(applied, indent=2, ensure_ascii=False).encode())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
