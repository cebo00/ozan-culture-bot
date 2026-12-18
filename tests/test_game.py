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
from games.cultural_game.models import (
    CATEGORIES,
    PROMPTS,
    Match,
    Player,
    aliases,
    primary,
)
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
        key = "creator" if q["category"] == "philosophy" else "title"
        assert primary(q) == q["answers"][key][0]
        for accepted in q["answers"][key]:
            assert match(accepted, aliases(q)) == Match.CORRECT
        for k, values in q["answers"].items():
            if k != key:
                assert match(values[0], aliases(q)) != Match.CORRECT
        if q["media"]:
            assert q["media"]["source"].startswith("https://commons.wikimedia.org/")
    assert Image.open(daily_card(daily[1])).size == (1080, 1350)
    assert Image.open(winner_card(questions[20], "ƏÜİıö Şövkət" * 20, 12)).size == (
        1080,
        1350,
    )


def test_matching():
    assert normalize("«ÖLÜ   OZANLAR DƏRNƏYİ!»") == normalize("olu ozanlar dernegi")
    titles = ["Səfillər", "Les Misérables"]
    assert match("LES MISÉRABLES!", titles) == Match.CORRECT
    assert match("Səfillər", titles) == Match.CORRECT
    assert match("Les Misérables başqa söz", titles) == Match.WRONG
    assert match("Üzeyir Hacıbəyil", ["Üzeyir Hacıbəyli"]) == Match.CORRECT
    assert match("Üzeyir Hacıbəyil", ["Üzeyir Hacıbəyli"], 100) == Match.WRONG
    assert match("1888", ["1889"]) == Match.WRONG
    assert match("Kant", ["Kənd"]) == Match.WRONG
    assert match("Mona", ["Mona Liza"]) == Match.PARTIAL


@pytest.mark.parametrize("cat", CATEGORIES)
def test_categories(app, cat):
    q = first(app, cat)
    g = app.state()
    assert g["phase"] == "question"
    assert len({x["_id"] for x in g["questions"]}) == 10
    assert g["deadline"] - g["started"] == 30
    assert all(x["category"] == cat for x in g["questions"])
    prompt = app.bot.pictures[-1][2] if q["media"] else app.bot.messages[-1][1]
    assert "30 san." in prompt and prompt.endswith("✍️ " + PROMPTS[cat])
    assert " + " not in prompt
    app.game.answer(-1, P, "uyğun deyil")
    assert not app.state()["awards"]
    app.game.answer(-1, P, primary(q))
    assert app.state()["awards"]["main"]["points"] == 10
    assert app.state()["phase"] == "pause"
    caption = app.bot.pictures[-1][2]
    assert "&lt;&amp;&gt;" in caption and primary(q) in caption
    assert "bonus" not in caption.lower()
    assert len(app.bot.pictures) + len(app.bot.messages) == 2


@pytest.mark.parametrize("elapsed,points", [(0, 10), (10, 7), (18, 5), (25, 3)])
def test_hint_scoring(app, elapsed, points):
    q = first(app, "film")
    app.clock.advance(elapsed)
    app.game.tick(-1)
    app.game.answer(-1, P, primary(q))
    assert app.state()["awards"]["main"]["points"] == points


def test_timeout_and_finish(app):
    app.db.group_settings.insert_one({"_id": -1, "rounds": 1})
    first(app)
    for delta, n in [(10, 1), (8, 2), (7, 3)]:
        app.clock.advance(delta)
        app.game.tick(-1)
        assert app.state()["hint"] == n
    app.clock.advance(5)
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


def test_race_and_recovery(app):
    q = first(app, "film")
    with ThreadPoolExecutor(6) as pool:
        list(
            pool.map(
                lambda uid: app.game.answer(-1, Player(uid, str(uid)), primary(q)),
                range(1, 12),
            )
        )
    assert app.db.cultural_scores.count_documents({"award": "main"}) == 1
    assert app.state()["phase"] == "pause"
    new = Engine(app.db, app.io, app.cfg, app.clock)
    new.recover()
    new.answer(-1, Player(22, "Samir"), q["bonus"]["creator"][0])
    new.answer(-1, Player(23, "A"), q["bonus"]["year"][0])
    new.recover()
    assert sum(x["score"] for x in scoring.totals(app.db)) == 10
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
    assert scoring.totals(app.db)[0]["score"] == 10
    app.game.start(-2, 1, ["book"])
    app.game.answer(-2, P, primary(app.state(-2)["questions"][0]))
    assert scoring.totals(app.db)[0]["score"] == 20
    assert scoring.totals(app.db, chat=-2)[0]["score"] == 10
    assert "Oyun sayı · 2" in scoring.stats(app.db, 1)
    assert "2 oyun · 2 cavab · 20 xal" in scoring.stats(app.db, 1)


def test_recovery_deadlines_and_corruption(app):
    first(app)
    app.clock.advance(19)
    app.db.cultural_games.insert_one({"_id": -2, "phase": "question"})
    other = Engine(app.db, app.io, app.cfg, app.clock)
    other.recover()
    assert app.state()["hint"] == 2 and app.state(-2)["phase"] == "invalid"
    app.clock.advance(11)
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
        app.clock.advance(5)
        app.game.tick(-1)
    assert app.state()["phase"] == "done"
    assert app.db.cultural_history.count_documents({}) == 10
    assert scoring.totals(app.db)[0]["score"] == 100
    assert "Oyun sayı · 1" in scoring.stats(app.db, P.uid)


def test_stale_messages_and_ambiguous_answers(app):
    app.db.cultural_questions.update_many(
        {"_id": {"$ne": "book_009"}}, {"$set": {"enabled": False}}
    )
    q = first(app)
    app.game.answer(-1, P, primary(q), message_id=1)
    assert app.state()["phase"] == "question"
    app.game.answer(-1, P, "Yüz ilin", message_id=102)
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


def test_only_philosopher_is_needed(app):
    app.db.cultural_questions.update_many(
        {"_id": {"$ne": "philosophy_004"}}, {"$set": {"enabled": False}}
    )
    q = first(app, "philosophy")
    app.game.answer(-1, P, q["answers"]["title"][0])
    assert app.state()["awards"] == {}
    app.game.answer(-1, P, "Kant")
    assert app.state()["phase"] == "pause"
    assert "İmmanuel Kant" in app.bot.pictures[-1][2]


def test_previous_bonus_closes_on_restart(app):
    first(app, "film")
    g = app.state()
    event = {"user": P.uid, "name": P.name, "at": app.clock(), "points": 10}
    awards = {"main": event, "creator": dict(event, points=2)}
    app.db.cultural_games.update_one(
        {"_id": -1},
        {
            "$set": {
                "phase": "bonus",
                "awards": awards,
                "duration": 60,
                "schedule": [20, 35, 50],
            }
        },
    )
    app.game.recover()
    app.game.recover()
    assert app.state()["phase"] == "pause"
    assert scoring.totals(app.db, session=g["sid"])[0]["score"] == 12
    assert len(app.bot.pictures) == 1
    app.clock.advance(5)
    app.game.tick(-1)
    assert app.state()["duration"] == 30
    assert app.state()["schedule"] == [10, 18, 25]


def test_refresh_only_original_clues(db):
    from games.cultural_game.questions import clue_changes, seed

    changes = clue_changes()
    assert len(changes) == 6
    for key, (old, _) in changes.items():
        db.cultural_questions.update_one({"_id": key}, {"$set": {"text": old}})
    db.cultural_questions.update_one(
        {"_id": "book_002"}, {"$set": {"text": "Yerli sual", "enabled": False}}
    )
    seed(db)
    for key, (_, new) in changes.items():
        q = db.cultural_questions.find_one({"_id": key})
        if key == "book_002":
            assert q["text"] == "Yerli sual" and not q["enabled"]
        else:
            assert q["text"] == new


def test_winner_card_fallback(app):
    q = first(app, "film")
    app.bot.fail = True
    app.game.answer(-1, P, primary(q))
    assert app.state()["phase"] == "pause"
    assert primary(q) in app.bot.messages[-1][1]
    assert "+10 xal" in app.bot.messages[-1][1]
