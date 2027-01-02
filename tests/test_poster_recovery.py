"""Regression tests for transient poster delivery failures in both game surfaces."""
from hashlib import sha256
from types import SimpleNamespace

import pytest
from telebot.apihelper import ApiTelegramException

from culture import mini_game, transport
from culture.film_posters import filename
from games.cultural_game.models import Player, primary


def install_posters(db):
    for q in list(db.cultural_questions.find({"category": "film"}))[:60]:
        digest = sha256(q["_id"].encode()).hexdigest()
        db.cultural_questions.update_one({"_id": q["_id"]}, {"$set": {
            "enabled": True,
            "film_poster": {
                "file": filename(digest), "poster_path": f"/{q['_id']}.jpg",
                "sha256": digest, "clue": True, "source": "https://www.themoviedb.org/movie/1",
                "attribution": "TMDB", "license": "TMDB API",
            },
        }})


def advance(app):
    g = app.state()
    app.clock.advance(max(0, g["due"] - app.clock()))
    app.game.tick(-1)


@pytest.mark.parametrize("mode", ["classic", "easy"])
def test_group_replaces_failing_poster_and_keeps_scores(app, monkeypatch, mode):
    install_posters(app.db)
    assert not app.game.start(-1, 1, ["film"], mode=mode)
    planned = app.state()["questions"]
    failed = planned[1]["film_poster"]["sha256"]

    def download(path, digest):
        if digest == failed:
            raise OSError("CDN unavailable")
        return b"reviewed poster bytes"

    monkeypatch.setattr(transport, "read_remote", download)
    p = Player(1, "Aysel")
    app.game.lobby(-1, None, p, "join")
    app.game.lobby(-1, None, p, "play")
    g = app.state()
    if mode == "easy":
        app.game.vote(-1, p, g["sid"], 0, g["questions"][0]["correct_choice"], g["last_id"])
    else:
        app.game.answer(-1, p, primary(g["questions"][0]))
    assert app.state()["phase"] == "pause"
    advance(app)
    replacement = app.state()
    assert replacement["phase"] == "sending" and replacement["index"] == 1
    assert replacement["questions"][1]["_id"] not in {q["_id"] for q in planned}
    assert replacement["failed_posters"] == [planned[1]["_id"]]
    advance(app)
    g = app.state()
    assert g["phase"] == "question"
    assert g["deadline"] - g["started"] == app.cfg.duration
    assert g["sid"] == replacement["sid"] and g["members"] == {"1": "Aysel"}
    assert app.db.cultural_scores.count_documents({"points": 15 if mode == "classic" else 10}) == 1
    caption = app.bot.pictures[-1][2]
    assert caption.startswith("<b>🎬 Film/Serial</b>\n<i>2/")
    if g["questions"][1].get("ask"):
        from html import escape
        assert escape(g["questions"][1]["text"]) in caption
    else:
        assert caption.endswith("\n\nBu film hansıdır?")
    if mode == "easy":
        assert len(g["questions"][1]["choices"]) == 4


def test_total_cdn_outage_pauses_then_resumes_preserving_score(app, monkeypatch):
    install_posters(app.db)
    monkeypatch.setattr(transport, "read_remote", lambda *_: b"poster")
    p = Player(1, "Aysel")
    assert not app.game.start(-1, 1, ["film"])
    app.game.lobby(-1, None, p, "join")
    app.game.lobby(-1, None, p, "play")
    app.game.answer(-1, p, primary(app.state()["questions"][0]))
    assert app.state()["phase"] == "pause"

    def offline(*_):
        raise OSError("CDN unavailable")

    monkeypatch.setattr(transport, "read_remote", offline)
    for _ in range(3):
        advance(app)
    paused = app.state()
    assert paused["phase"] == "sending"
    assert paused["index"] == 1
    assert paused["due"] - app.clock() == 30
    assert app.db.cultural_scores.count_documents({"points": 15}) == 1
    assert sum("avtomatik davam edəcək" in text for _, text, _ in app.bot.messages) == 1
    app.game.recover()
    assert app.state()["due"] == paused["due"]
    # More failed cycles still cannot end a session or send repeated notices.
    for _ in range(3):
        advance(app)
    assert app.state()["phase"] == "sending"
    assert sum("avtomatik davam edəcək" in text for _, text, _ in app.bot.messages) == 1
    monkeypatch.setattr(transport, "read_remote", lambda *_: b"poster recovered")
    advance(app)
    g = app.state()
    assert g["phase"] == "question" and g["index"] == 1
    assert g["deadline"] - g["started"] == app.cfg.duration
    assert g["sid"] == paused["sid"]
    assert app.db.cultural_scores.count_documents({"points": 15}) == 1


def test_cached_telegram_poster_survives_cdn_outage(app, monkeypatch):
    digest = sha256(b"poster").hexdigest()
    media = {"file": filename(digest), "poster_path": "/poster.jpg", "sha256": digest}
    app.db.media_cache.insert_one({"_id": digest, "file_id": "cached"})
    def offline(*_):
        raise AssertionError("CDN should not be contacted for a valid Telegram cache hit")
    monkeypatch.setattr(transport, "read_remote", offline)
    app.io.photo(-1, media, "clue")
    assert app.bot.pictures[-1][1] == "cached"


def test_expired_telegram_file_reference_falls_back_to_verified_download(app, monkeypatch):
    digest = sha256(b"poster").hexdigest()
    media = {"file": filename(digest), "poster_path": "/poster.jpg", "sha256": digest}
    app.db.media_cache.insert_one({"_id": digest, "file_id": "expired"})
    send = app.bot.send_photo
    def expired(chat, photo, **kw):
        if photo == "expired":
            raise ApiTelegramException("sendPhoto", SimpleNamespace(),
                                       {"error_code": 400, "description": "wrong file identifier"})
        return send(chat, photo, **kw)
    monkeypatch.setattr(app.bot, "send_photo", expired)
    monkeypatch.setattr(transport, "read_remote", lambda path, key: b"poster")
    app.io.photo(-1, media, "clue")
    assert app.bot.pictures[-1][1] == b"poster"
    assert app.db.media_cache.find_one({"_id": digest})["file_id"] == "valid-file-id"


def test_mini_app_replaces_bad_image_without_losing_answer_or_timer(app, monkeypatch):
    install_posters(app.db)
    initial = mini_game.rounds(app.db, "film", 99)
    monkeypatch.setattr(mini_game, "rounds", lambda *_: initial)
    failed = initial[1]["film_poster"]["sha256"]
    def download(media):
        if media["sha256"] == failed:
            raise OSError("CDN offline")
        return b"reviewed"
    monkeypatch.setattr(mini_game, "read_media", download)
    user = {"id": 99, "first_name": "Aysel"}
    def play(action, now, **kwargs):
        status, result = mini_game.play(app.db, user, {"action": action, **kwargs}, now=now)
        assert status == 200
        return result
    first = play("start", 1000, category="film")
    reply = play("answer", 1001, session=first["session"], round=0,
                 choice=initial[0]["correct"], question_token=initial[0]["question_token"])
    assert reply["round"] == 1 and reply["poster_replaced"]
    assert reply["score"] == 10 and reply["feedback"]["correct"]
    assert reply["question"]["deadline"] == 1031
    replacement_token = reply["question"]["question_token"]
    assert replacement_token not in {q["question_token"] for q in initial}
    assert replacement_token not in {q["id"] for q in initial}
    stale = play("answer", 1002, session=first["session"], round=1,
                 choice=initial[1]["correct"], question_token=initial[1]["question_token"])
    assert stale["round"] == 1 and stale["score"] == 10
    replacement = app.db.mini_quizzes.find_one({"user": 99})["rounds"][1]
    reply = play("answer", 1003, session=first["session"], round=1,
                 choice=replacement["correct"], question_token=replacement_token)
    assert reply["round"] == 2 and reply["score"] == 20
    assert app.db.cultural_scores.count_documents({"mode": "app", "points": 10}) == 2


def test_mini_app_total_outage_pauses_unseen_round_then_recovers(app, monkeypatch):
    install_posters(app.db)
    monkeypatch.setattr(mini_game, "read_media", lambda _: b"poster")
    user = {"id": 99}
    _, first = mini_game.play(app.db, user, {"action": "start", "category": "film"}, now=1000)
    current = app.db.mini_quizzes.find_one({"user": 99})
    def offline(_):
        raise ValueError("hash mismatch")
    monkeypatch.setattr(mini_game, "read_media", offline)
    status, result = mini_game.play(app.db, user, {"action": "answer",
        "session": first["session"], "round": 0, "choice": current["rounds"][0]["correct"],
        "question_token": current["rounds"][0]["question_token"]}, now=1001)
    assert status == 503 and result["error"] == "poster_unavailable"
    current = app.db.mini_quizzes.find_one({"user": 99})
    assert current["round"] == 1 and current["poster_blocked"] == 1
    assert app.db.cultural_scores.count_documents({"mode": "app", "points": 10}) == 1
    monkeypatch.setattr(mini_game, "read_media", lambda _: b"poster recovered")
    code, result = mini_game.play(app.db, user, {"action": "state"}, now=1100)
    assert code == 200
    assert result["round"] == 1 and result["score"] == 10
    assert result["question"]["deadline"] == 1130
    assert "poster_blocked" not in app.db.mini_quizzes.find_one({"user": 99})


@pytest.mark.parametrize("mode", ["easy", "classic"])
def test_telegram_exact_retry_after_is_not_bad_poster(app, monkeypatch, mode):
    install_posters(app.db)
    monkeypatch.setattr(transport, "read_remote", lambda *_: b"poster")
    p = Player(1, "Aysel")
    assert not app.game.start(-1, 1, ["film"], mode=mode)
    app.game.lobby(-1, None, p, "join")
    app.game.lobby(-1, None, p, "play")
    g = app.state()
    if mode == "easy":
        app.game.vote(-1, p, g["sid"], 0, g["questions"][0]["correct_choice"], g["last_id"])
    else:
        app.game.answer(-1, p, primary(g["questions"][0]))
    assert app.state()["phase"] == "pause"
    old = app.bot.send_photo
    calls = []
    def limited(chat, photo, **kw):
        calls.append(1)
        raise ApiTelegramException("sendPhoto", SimpleNamespace(),
                                   {"error_code": 429, "description": "Too Many Requests",
                                    "parameters": {"retry_after": 24}})
    monkeypatch.setattr(app.bot, "send_photo", limited)
    advance(app)
    deferred = app.state()
    assert deferred["index"] == 1 and deferred["phase"] == "sending"
    assert deferred["due"] - app.clock() == 25
    assert deferred["questions"][1]["_id"] == g["questions"][1]["_id"]
    assert not deferred.get("failed_posters")
    assert deferred.get("retry", 0) == 0
    app.game.recover()
    app.clock.advance(24)
    app.game.tick(-1)
    assert len(calls) == 1
    monkeypatch.setattr(app.bot, "send_photo", old)
    advance(app)
    resumed = app.state()
    assert resumed["phase"] == "question"
    assert resumed["index"] == 1 and resumed["sid"] == deferred["sid"]
    assert resumed["deadline"] - resumed["started"] == app.cfg.duration
    assert app.db.cultural_scores.count_documents({"points": 15 if mode == "classic" else 10}) == 1


def test_telegram_reveal_flood_wait_preserves_ledger_and_retries_result(app, monkeypatch):
    install_posters(app.db)
    monkeypatch.setattr(transport, "read_remote", lambda *_: b"poster")
    p = Player(1, "Aysel")
    assert not app.game.start(-1, 1, ["film"], mode="easy")
    app.game.lobby(-1, None, p, "join")
    app.game.lobby(-1, None, p, "play")
    g = app.state()
    old = app.bot.send_photo
    def limited(*args, **kw):
        raise ApiTelegramException("sendPhoto", SimpleNamespace(),
                                   {"error_code": 429, "description": "Too Many Requests",
                                    "parameters": {"retry_after": 12}})
    monkeypatch.setattr(app.bot, "send_photo", limited)
    app.game.vote(-1, p, g["sid"], 0, g["questions"][0]["correct_choice"], g["last_id"])
    deferred = app.state()
    assert deferred["phase"] == "reveal" and deferred["index"] == 0
    assert deferred["due"] - app.clock() == 13
    assert app.db.cultural_scores.count_documents({"points": 10}) == 1
    monkeypatch.setattr(app.bot, "send_photo", old)
    advance(app)
    assert app.state()["phase"] == "pause"
    assert app.db.cultural_scores.count_documents({"points": 10}) == 1
    advance(app)
    assert app.state()["phase"] == "question" and app.state()["index"] == 1
