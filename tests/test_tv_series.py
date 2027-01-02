"""TV series are poster-only, same-type choices and a distinct TMDB namespace."""
import json
from collections import Counter
from hashlib import sha256

import mongomock

from config import ROOT
from culture import mini_game, transport
from culture.film_posters import (MANIFEST, apply, global_film, poster_caption,
                                  poster_identity, valid)
from games.cultural_game.models import CATEGORIES, media_kind, Player, primary
from games.cultural_game.questions import choice_options, load
from scripts.film_posters import discover


def question(i, kind):
    lookup = {"title": f"{kind} {i}", "year": 1980}
    if kind == "tv":
        lookup.update(media_type="tv", tmdb_id=i)
    return {"_id": f"{kind}_{i}", "category": "film", "enabled": False,
            "film_lookup": lookup, "film_tags": {"country": ["US"]},
            "answers": {"title": [lookup["title"]]}, "difficulty": "medium",
            "question_type": "clue", "text": "Clue", "hints": ["1", "2", "3"],
            "explanation": "Answer"}


def entry(q, i):
    kind = media_kind(q)
    typed = {"media_type": "tv", "tv_id": i} if kind == "tv" else {"movie_id": i}
    return dict(typed, title=primary(q), year="1980", language=None,
                title_free_reviewed=True, poster_path=f"/poster{i:05}.jpg",
                sha256=sha256(q["_id"].encode()).hexdigest(), store="cdn")


def test_tv_identity_and_discovery_is_bound_to_exact_series():
    q = question(100, "tv")
    tv = entry(q, 100)
    assert valid(tv, q)
    assert not valid({**tv, "tv_id": 101}, q)
    assert not valid({**tv, "media_type": "movie", "movie_id": 100}, q)
    assert not valid({**tv, "language": "en"}, q)
    calls = []
    def fetch(path, params):
        calls.append(path)
        if path == "/tv/100":
            return {"id": 100, "name": primary(q), "first_air_date": "1980-01-01"}
        assert path == "/tv/100/images"
        assert params["include_image_language"] == "null"
        return {"posters": [
            {"file_path": "/cleanposter.jpg", "width": 300, "height": 450, "iso_639_1": None},
            {"file_path": "/taggedposter.jpg", "width": 300, "height": 450, "iso_639_1": "en"},
        ]}
    found = discover(q, fetch)
    assert calls == ["/tv/100", "/tv/100/images"]
    assert found == [{"media_type": "tv", "tv_id": 100, "poster_path": "/cleanposter.jpg",
                      "language": None, "title": primary(q), "year": "1980"}]
    assert discover(q, lambda *_: {"id": 100, "name": "Wrong", "first_air_date": "1980-01-01"}) == []


def test_tv_does_not_count_toward_movie_gate_and_shared_numeric_id_is_ok(tmp_path):
    db = mongomock.MongoClient().media
    logo = tmp_path / "logo.png"
    logo.touch()
    manifest = tmp_path / "posters.json"
    movies = [question(i, "movie") for i in range(1, 201)]
    tv = question(1, "tv")
    db.cultural_questions.insert_many(movies + [tv])
    rows = {q["_id"]: entry(q, i) for i, q in enumerate(movies, 1)}
    rows[tv["_id"]] = entry(tv, 1)
    last = rows.pop(movies[-1]["_id"])
    manifest.write_text(json.dumps(rows))
    assert apply(db, manifest=manifest, logo=logo) == 0
    rows[movies[-1]["_id"]] = last
    manifest.write_text(json.dumps(rows))
    assert apply(db, manifest=manifest, logo=logo) == 201
    assert db.cultural_questions.find_one({"_id": tv["_id"]})["film_poster"]["source"] == "https://www.themoviedb.org/tv/1"
    assert db.cultural_questions.find_one({"_id": movies[0]["_id"]})["film_poster"]["source"] == "https://www.themoviedb.org/movie/1"


def test_release_has_280_movies_and_280_series():
    bank = load(ROOT / "data")["cultural_questions"]
    manifest = json.loads(MANIFEST.read_text())
    reviewed = [q for q in bank if q["_id"] in manifest]
    kinds = Counter(media_kind(q) for q in reviewed)
    assert kinds == {"movie": 280, "tv": 280}
    tv = [q for q in reviewed if media_kind(q) == "tv"]
    movies = [q for q in reviewed if media_kind(q) == "movie"]
    assert all(valid(manifest[q["_id"]], q) for q in reviewed)
    assert len({poster_identity(x) for x in manifest.values()}) == len({x["sha256"] for x in manifest.values()}) == 560
    assert all(not q["enabled"] and not global_film(q) for q in tv)
    assert len({q["film_lookup"]["tmdb_id"] for q in tv}) == 280
    assert len([q for q in tv if "TR" in q["film_tags"]["country"]]) >= 30
    tv_labels = {primary(q) for q in tv}
    movie_labels = {primary(q) for q in movies}
    for q in tv[::10] + movies[::10]:
        opts, correct = choice_options(q, reviewed)
        assert opts[correct] == primary(q)
        assert all(x in (tv_labels if media_kind(q) == "tv" else movie_labels) for x in opts)
    assert CATEGORIES["film"] == "🎬 Film/Serial"


def install_tv(app):
    # Use actual release metadata and manifest; the delivery transport is mocked
    # outside the scope of this unit test so CI needs no external dependency.
    assert apply(app.db) == 560
    app.db.cultural_questions.update_many({"category": "film", "film_lookup.media_type": {"$ne": "tv"}},
                                         {"$set": {"enabled": False}})


def test_group_tv_caption_and_mini_app_tv_caption(app, monkeypatch):
    install_tv(app)
    # This case asks for the title itself. Poster follow-ups have their own caption test.
    app.db.cultural_variants.delete_many({"category": "film"})
    monkeypatch.setattr(transport, "read_remote", lambda *_: b"reviewed bytes")
    p = Player(1, "Aysel")
    assert not app.game.start(-1, 1, ["film"], mode="easy")
    app.game.lobby(-1, None, p, "join")
    app.game.lobby(-1, None, p, "play")
    current = app.state()
    q = current["questions"][0]
    assert media_kind(q) == "tv"
    assert poster_caption(q) == "Bu serial hansıdır?"
    caption = app.bot.pictures[-1][2]
    assert caption.startswith("<b>🎬 Film/Serial</b>\n<i>1/")
    assert caption.endswith("\n\nBu serial hansıdır?")
    assert len(q["choices"]) == 4
    app.game.vote(-1, p, current["sid"], 0, q["correct_choice"], current["last_id"])
    assert app.state()["phase"] == "pause"
    monkeypatch.setattr(mini_game, "read_media", lambda *_: b"reviewed bytes")
    status, state = mini_game.play(app.db, {"id": 99, "first_name": "Aysel"},
                                  {"action": "start", "category": "film"}, now=1000)
    assert status == 200
    assert state["question"]["text"] == "Bu serial hansıdır?"
    assert state["question"]["poster_data"].startswith("data:image/jpeg;base64,")
    assert "answer" not in state["question"] and "film_poster" not in state["question"]
