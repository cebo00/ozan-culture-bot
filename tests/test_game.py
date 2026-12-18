from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO

import pytest
from PIL import Image

from config import Settings
from database import acquire
from games.cultural_game import scoring
from games.cultural_game.answer_validator import match, normalize
from games.cultural_game.engine import Engine
from games.cultural_game.models import CATEGORIES, Match, Player, primary
from games.cultural_game.visuals import daily_card, winner_card

P = Player(1, "Aysel <&>")


def first(app, cat="book"):
    assert not app.game.start(-1, 1, [cat])
    return app.state()["questions"][0]


def test_data(data):
    questions, daily = data
    assert len(questions) == 90 and len(daily) == 30
    assert Counter(q["category"] for q in questions) == {k: 10 for k in CATEGORIES}
    for q in questions:
        assert match(primary(q), q["answers"]) == Match.CORRECT
        assert (
            match(
                " / ".join(v[-1] for v in reversed(q["answers"].values())), q["answers"]
            )
            == Match.CORRECT
        )
        if len(q["answers"]) > 1:
            assert match(q["answers"]["title"][0], q["answers"]) != Match.CORRECT
        if q["media"]:
            assert q["media"]["source"].startswith("https://commons.wikimedia.org/")
    assert Image.open(daily_card(daily[1])).size == (1080, 1350)
    assert Image.open(winner_card(questions[20], "ƏÜİıö Şövkət" * 20, 12)).size == (
        1080,
        1350,
    )


def test_matching():
    assert normalize("«ÖLÜ   OZANLAR DƏRNƏYİ!»") == normalize("olu ozanlar dernegi")
    a = {
        "title": ["Səfillər", "Les Misérables"],
        "creator": ["Viktor Hüqo", "Victor Hugo"],
    }
    assert match("vicTor Hugo – les miserables!", a) == Match.CORRECT
    assert match("Səfillər", a) == Match.PARTIAL
    assert match("Les Misérables başqa söz Victor Hugo", a) == Match.WRONG
    assert match("Üzeyir Hacıbəyil", {"creator": ["Üzeyir Hacıbəyli"]}) == Match.CORRECT
    assert (
        match("Üzeyir Hacıbəyil", {"creator": ["Üzeyir Hacıbəyli"]}, 100) == Match.WRONG
    )
    assert match("1888", {"year": ["1889"]}) == Match.WRONG
    assert match("Kant", {"title": ["Kənd"]}) == Match.WRONG
    assert match("Mona", {"title": ["Mona Liza"]}) == Match.PARTIAL


@pytest.mark.parametrize("cat", CATEGORIES)
def test_categories(app, cat):
    q = first(app, cat)
    g = app.state()
    assert g["phase"] == "question"
    assert len({x["_id"] for x in g["questions"]}) == 10
    assert g["deadline"] - g["started"] == 60
    assert all(x["category"] == cat for x in g["questions"])
    app.game.answer(-1, P, "uyğun deyil")
    assert not app.state()["awards"]
    app.game.answer(-1, P, primary(q))
    expected = 10 + (2 if "creator" in q["answers"] else 0)
    assert app.state()["awards"]["main"]["points"] == expected
    assert "&lt;&amp;&gt;" in app.bot.messages[-1][1]


@pytest.mark.parametrize("elapsed,points", [(0, 10), (20, 7), (35, 5), (50, 3)])
def test_hint_scoring(app, elapsed, points):
    q = first(app, "film")
    app.clock.advance(elapsed)
    app.game.tick(-1)
    app.game.answer(-1, P, primary(q))
    assert app.state()["awards"]["main"]["points"] == points


def test_timeout_and_finish(app):
    app.db.group_settings.insert_one({"_id": -1, "rounds": 1})
    first(app)
    for delta, n in [(20, 1), (15, 2), (15, 3)]:
        app.clock.advance(delta)
        app.game.tick(-1)
        assert app.state()["hint"] == n
    app.clock.advance(10)
    app.game.answer(-1, P, primary(app.state()["questions"][0]))
    assert app.state()["phase"] == "pause"
    assert not scoring.totals(app.db)
    app.clock.advance(5)
    app.game.tick(-1)
    assert app.state()["phase"] == "done"
    assert len(app.bot.pictures) == 0


def test_sessions_and_stop(app):
    with ThreadPoolExecutor(4) as pool:
        results = list(
            pool.map(
                lambda c: app.game.start(c, 1, ["book", "history"]), [-1, -1, -2, -1]
            )
        )
    assert results.count("") == 2
    assert app.state()["sid"] != app.state(-2)["sid"]
    assert {x["category"] for x in app.state()["questions"]} <= {"book", "history"}
    app.game.stop(-1, 2, False)
    assert app.state()["phase"] == "question"
    app.game.stop(-1, 1, False)
    assert app.state()["phase"] == "stopped" and app.state(-2)["phase"] == "question"
    app.game.stop(-2, 2, True)
    assert app.state(-2)["phase"] == "stopped"


@pytest.mark.parametrize("has_remaining_bonus", [False, True])
def test_race_and_recovery(app, has_remaining_bonus):
    # Always exercise both early completion and waiting for the bonus deadline.
    app.db.cultural_questions.update_many(
        {
            "category": "film",
            "$or": [
                {"bonus.actor": {"$exists": True}},
                {"bonus.character": {"$exists": True}},
            ],
        }
        if not has_remaining_bonus
        else {
            "category": "film",
            "bonus.actor": {"$exists": False},
        },
        {"$set": {"enabled": False}},
    )
    q = first(app, "film")
    with ThreadPoolExecutor(6) as pool:
        list(
            pool.map(
                lambda uid: app.game.answer(-1, Player(uid, str(uid)), primary(q)),
                range(1, 12),
            )
        )
    assert app.db.cultural_scores.count_documents({"award": "main"}) == 1
    assert app.state()["phase"] == "bonus"
    assert not any(q["bonus"]["creator"][0] in msg[1] for msg in app.bot.messages)
    new = Engine(app.db, app.io, app.cfg, app.clock)
    new.recover()
    for _ in range(2):
        new.answer(-1, Player(22, "Samir"), q["bonus"]["creator"][0])
    assert app.db.cultural_scores.count_documents({"award": "creator"}) == 1
    new.answer(-1, Player(23, "A"), q["bonus"]["year"][0])
    if has_remaining_bonus:
        assert app.state()["phase"] == "bonus"
        app.clock.advance(15)
    else:
        assert app.state()["phase"] == "pause"
    new.recover()
    new.recover()
    assert sum(x["score"] for x in scoring.totals(app.db)) == 13
    assert app.state()["phase"] == "pause"
    assert len(app.bot.pictures) == 1
    assert Image.open(BytesIO(app.bot.pictures[0][1])).size == (1080, 1350)
    app.clock.advance(5)
    new.tick(-1)
    assert app.state()["index"] == 1
    assert app.db.cultural_history.count_documents({}) == 1


def test_scores_replay_and_global(app):
    q = first(app)
    app.game.answer(-1, P, primary(q))
    g = app.state()
    app.db.cultural_scores.delete_one({"award": "main"})
    app.game.recover()
    scoring.sync(app.db, g)
    assert scoring.totals(app.db)[0]["score"] == 12
    app.game.start(-2, 1, ["book"])
    app.game.answer(-2, P, primary(app.state(-2)["questions"][0]))
    assert scoring.totals(app.db)[0]["score"] == 24
    assert scoring.totals(app.db, chat=-2)[0]["score"] == 12
    assert "Oyun sayı · 2" in scoring.stats(app.db, 1)
    assert "2 oyun · 2 cavab · 24 xal" in scoring.stats(app.db, 1)


def test_recovery_deadlines_and_corruption(app):
    first(app)
    app.clock.advance(38)
    app.db.cultural_games.insert_one({"_id": -2, "phase": "question"})
    other = Engine(app.db, app.io, app.cfg, app.clock)
    other.recover()
    assert app.state()["hint"] == 2 and app.state(-2)["phase"] == "invalid"
    app.clock.advance(23)
    other.recover()
    assert app.state()["phase"] == "pause"
    assert not scoring.totals(app.db)


def test_media_reuse_and_fallback(app, data):
    q = data[0][20]
    app.io.prompt(-1, q, "abc")
    app.io.prompt(-2, q, "abc")
    assert isinstance(app.bot.pictures[0][1], bytes)
    assert app.bot.pictures[-1][1] == "valid-file-id"
    app.bot.fail = True
    app.io.prompt(-2, q, "fallback")
    assert app.bot.messages[-1][1] == "fallback"


def test_settings(monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", "  1:example\n")
    monkeypatch.setenv("MONGO_URI", " mongodb://localhost/test\n")
    assert Settings.read().token == "1:example"
    assert Settings.read().uri == "mongodb://localhost/test"
    monkeypatch.setenv("HINT_SECONDS", "45,35,50")
    with pytest.raises(ValueError):
        Settings.read()


def test_lease(db):
    assert acquire(db, "first", 10)
    assert not acquire(db, "second", 11)
    assert acquire(db, "first", 15)
    assert acquire(db, "second", 61)


def test_empty_and_small(app):
    app.db.cultural_questions.delete_many({"_id": {"$ne": "book_001"}})
    assert app.game.start(-1, 1, ["film"])
    first(app)
    assert len(app.state()["questions"]) == 1
    app.db.cultural_content.delete_many({})
    app.culture.send(-1)
    assert "hələ" in app.bot.messages[-1][1]


def test_all_ten_rounds_no_repeat(app):
    first(app, "history")
    seen = set()
    for i in range(10):
        g = app.state()
        q = g["questions"][i]
        assert g["phase"] == "question" and q["_id"] not in seen
        seen.add(q["_id"])
        app.game.answer(-1, P, primary(q), message_id=1000 + i)
        app.clock.advance(16)
        app.game.tick(-1)
        app.clock.advance(6)
        app.game.tick(-1)
    assert app.state()["phase"] == "done"
    assert app.db.cultural_history.count_documents({}) == 10
    assert scoring.totals(app.db)[0]["score"] == 100
    assert "Oyun sayı · 1" in scoring.stats(app.db, P.uid)


def test_stale_messages_and_ambiguous_answers(app):
    q = first(app)
    app.game.answer(-1, P, primary(q), message_id=1)
    assert app.state()["phase"] == "question"
    app.game.answer(-1, P, q["answers"]["title"][0], message_id=102)
    assert "dəqiq" in app.bot.messages[-1][1]
    assert app.state()["awards"] == {}
    app.game.answer(-1, P, primary(q), message_id=103)
    app.game.answer(-1, P, next(iter(q["bonus"].values()))[0], message_id=103)
    assert list(app.state()["awards"]) == ["main"]


def test_db_import_export(db, tmp_path, monkeypatch):
    import json
    import sys

    from scripts import manage_content

    monkeypatch.setenv("MONGO_URI", "mongodb://127.0.0.1/")
    monkeypatch.setattr(manage_content, "connect", lambda cfg: db)
    monkeypatch.setattr(type(db.client), "close", lambda self: None)
    monkeypatch.setattr(sys, "argv", ["manage_content", "export", str(tmp_path)])
    manage_content.main()
    file = tmp_path / "cultural_questions.json"
    rows = json.loads(file.read_text())
    rows[0]["enabled"] = False
    file.write_text(json.dumps(rows))
    sys.argv[1] = "import"
    manage_content.main()
    assert db.cultural_questions.find_one({"_id": rows[0]["_id"]})["enabled"] is False
    from games.cultural_game.questions import seed, validate

    seed(db)
    assert db.cultural_questions.count_documents({"enabled": True}) == 89
    rows[0]["hints"][0] = next(iter(rows[0]["bonus"].values()))[0]
    with pytest.raises(ValueError):
        validate(rows)


def test_bonus_for_different_player_once(app):
    q = first(app, "film")
    app.game.answer(-1, P, primary(q))
    app.game.answer(-1, Player(9, "Arif"), q["bonus"]["year"][0])
    app.game.answer(-1, Player(10, "Sabir"), q["bonus"]["year"][0])
    assert scoring.totals(app.db, user=9)[0]["score"] == 1
    assert scoring.totals(app.db, user=10) == []
