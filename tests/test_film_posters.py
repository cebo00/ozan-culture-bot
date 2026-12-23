import hashlib
import json
from io import BytesIO

import mongomock
from PIL import Image

from culture.film_posters import apply, filename
from scripts.film_posters import discover


def question(i, enabled=False):
    return {"_id": f"film_{i:03}", "category": "film", "enabled": enabled,
            "film_lookup": {"title": f"Film {i}", "year": 1980},
            "film_tags": {"country": ["US"]}, "answers": {"title": [f"Film {i}"]}}


def test_discover_requires_unique_exact_title_and_year_and_null_language():
    q = question(1)
    matches = [{"id": 10, "title": "Film 1", "release_date": "1981-01-01"},
               {"id": 11, "title": "Film 10", "release_date": "1980-01-01"},
               {"id": 12, "title": "Film 1", "release_date": "1980-01-01"}]
    images = [
        {"file_path": "/abcde.jpg", "iso_639_1": "en", "width": 300, "height": 450},
        {"file_path": "/uvwxyz.jpg", "iso_639_1": None, "width": 300, "height": 450},
        {"file_path": "/untagged.jpg", "width": 300, "height": 450},
    ]
    def fetch(path, params):
        if path == "/search/movie":
            return {"results": matches}
        assert path == "/movie/12/images" and params["include_image_language"] == "null"
        return {"posters": images}

    entries = discover(q, fetch)
    assert len(entries) == 1 and entries[0]["poster_path"] == "/uvwxyz.jpg"
    assert "title_free_reviewed" not in entries[0]
    matches.append({"id": 13, "title": "Film 1", "release_date": "1980-01-01"})
    assert discover(q, fetch) == []


def test_apply_all_or_nothing_with_review_exact_bytes_and_old_questions(tmp_path):
    db = mongomock.MongoClient().film_posters
    q = db.cultural_questions
    logo = tmp_path / "logo.png"
    logo.write_bytes(b"test logo fixture")
    manifest = tmp_path / "manifest.json"
    rows = {}
    for i in range(200):
        item = question(i, i < 60)
        q.insert_one(item)
        out = BytesIO()
        Image.new("RGB", (4, 6), color=(i, 0, 0)).save(out, format="JPEG", quality=100)
        data = out.getvalue() + str(i).encode()
        digest = hashlib.sha256(data).hexdigest()
        (tmp_path / filename(digest)).write_bytes(data)
        rows[item["_id"]] = {"year": "1980", "title": f"Film {i}", "movie_id": i + 100,
                              "language": None, "poster_path": "/correct.jpg",
                              "sha256": digest, "title_free_reviewed": True}
    def install():
        manifest.write_text(json.dumps(rows))
        return apply(db, manifest=manifest, media_dir=tmp_path, logo=logo)

    rows["film_002"]["title_free_reviewed"] = False
    assert install() == 0
    assert q.count_documents({"enabled": True}) == 60
    assert not q.find_one({"film_poster": {"$exists": True}})
    rows["film_002"]["title_free_reviewed"] = True
    assert install() == 200
    assert q.count_documents({"enabled": True, "film_poster": {"$exists": True}}) == 200
    assert q.count_documents({"film_poster_unlocked": True}) == 140
    (tmp_path / filename(rows["film_002"]["sha256"])).write_bytes(b"tampered")
    assert install() == 0
    assert q.count_documents({"enabled": True}) == 60


def test_cdn_manifest_global_gate_and_pinned_bytes(tmp_path, monkeypatch):
    from culture import film_posters
    import pytest

    db = mongomock.MongoClient().film_posters
    q = db.cultural_questions
    logo = tmp_path / "logo.png"
    logo.write_bytes(b"test logo fixture")
    manifest = tmp_path / "manifest.json"
    rows = {}
    for i in range(201):
        item = question(i, i < 60)
        if i == 0:
            item["film_tags"]["country"] = ["SU", "AZ"]
        q.insert_one(item)
        digest = hashlib.sha256(str(i).encode()).hexdigest()
        rows[item["_id"]] = {"year": "1980", "title": f"Film {i}", "movie_id": i + 100,
                              "language": None, "poster_path": f"/path{i}.jpg",
                              "sha256": digest, "title_free_reviewed": True, "store": "cdn"}
    def install():
        manifest.write_text(json.dumps(rows))
        return apply(db, manifest=manifest, media_dir=tmp_path, logo=logo)

    last = rows.pop("film_200")
    assert install() == 0  # 199 global + 1 local is insufficient
    rows["film_200"] = last
    assert install() == 201
    remote = q.find_one({"_id": "film_000"})["film_poster"]
    monkeypatch.setattr(film_posters, "CACHE_DIR", tmp_path / "offline-cache")
    monkeypatch.setattr(film_posters, "fetch_image", lambda path: b"0")
    film_posters.read_remote.cache_clear()
    assert film_posters.read_remote(remote["poster_path"], remote["sha256"]) == b"0"
    film_posters.read_remote.cache_clear()
    monkeypatch.setattr(film_posters, "fetch_image", lambda path: b"changed")
    # A verified on-disk copy survives an altered/unavailable CDN.
    assert film_posters.read_remote(remote["poster_path"], remote["sha256"]) == b"0"
    film_posters.read_remote.cache_clear()
    film_posters.cache_path(remote["sha256"]).write_bytes(b"tampered")
    with pytest.raises(ValueError):
        film_posters.read_remote(remote["poster_path"], remote["sha256"])
    film_posters.read_remote.cache_clear()


def test_mini_app_poster_response_keeps_answer_and_source_private(monkeypatch):
    from culture import mini_game

    monkeypatch.setattr(mini_game, "read_media", lambda _: b"fake JPEG")
    result = mini_game.visible({
        "round": 0, "session": "session", "deadline": 100, "results": [],
        "rounds": [{"text": "Bu film hansıdır?", "options": ["A", "B", "C", "D"],
                    "category": "film", "film_poster": {"source": "contains answer"},
                    "answer": "A", "correct": 0, "explanation": "spoiler"}],
    })
    q = result["question"]
    assert q["poster_data"] == "data:image/jpeg;base64,ZmFrZSBKUEVH"
    assert q["text"] == "Bu film hansıdır?"
    assert "answer" not in q and "correct" not in q and "film_poster" not in q


def test_reviewed_release_catalog_and_unreviewed_films_not_selected(monkeypatch):
    from culture import mini_game
    from culture.film_posters import MANIFEST, LOGO, global_film
    from games.cultural_game.questions import load, choose
    from config import ROOT

    db = mongomock.MongoClient().film_release
    bank = load(ROOT / 'data')['cultural_questions']
    db.cultural_questions.insert_many(bank)
    reviewed = json.loads(MANIFEST.read_text())
    assert LOGO.is_file()
    assert len(reviewed) == 540
    assert apply(db) == 540
    active = list(db.cultural_questions.find({'category': 'film', 'film_poster': {'$exists': True}}))
    assert sum(global_film(q) for q in active) == 268
    assert db.cultural_questions.find_one({'_id': 'film_001'})['enabled']  # preserve original
    assert db.cultural_questions.count_documents({'category': 'film'}) == 589
    assert all(q.get('film_poster') for q in choose(db, 1, ['film'], 10, mode='easy'))
    # Excluding all reviewed films must not revive a text-only film.
    assert not choose(db, 1, ['film'], 1, exclude=list(reviewed))
    picks = mini_game.rounds(db, 'film', 1)
    assert len(picks) == 10
    assert all(q['text'] in {'Bu film hansıdır?', 'Bu serial hansıdır?'} and q.get('film_poster') for q in picks)


def test_background_cache_preloads_only_reviewed_images(monkeypatch, tmp_path):
    from threading import Event
    from culture import film_posters as fp
    bank = [question(i) for i in range(3)]
    rows = {}
    data = {}
    for i, q in enumerate(bank):
        path = f"/poster{i}.jpg"
        data[path] = str(i).encode()
        rows[q["_id"]] = {
            "movie_id": i + 1, "title": f"Film {i}", "year": "1980",
            "language": None, "poster_path": path,
            "sha256": hashlib.sha256(data[path]).hexdigest(),
            "title_free_reviewed": i != 2, "store": "cdn",
        }
    (tmp_path / "data").mkdir()
    (tmp_path / "data/cultural_questions.json").write_text(json.dumps(bank))
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(rows))
    monkeypatch.setattr(fp, "ROOT", tmp_path)
    monkeypatch.setattr(fp, "MANIFEST", manifest)
    monkeypatch.setattr(fp, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(fp, "fetch_image", lambda path: data[path])
    fp.read_remote.cache_clear()
    progress = []
    fp.warm_cache(Event(), lambda ready, total: progress.append((ready, total)), workers=2)
    assert progress[-1] == (2, 2)
    assert len(list(fp.CACHE_DIR.glob("*.jpg"))) == 2
    fp.read_remote.cache_clear()
    def offline(*_):
        raise OSError("CDN disconnected")
    monkeypatch.setattr(fp, "fetch_image", offline)
    for i in range(2):
        item = rows[bank[i]["_id"]]
        assert fp.read_remote(item["poster_path"], item["sha256"]) == str(i).encode()
    fp.read_remote.cache_clear()
