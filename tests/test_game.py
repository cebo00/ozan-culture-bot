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
    answer_key,
    PROMPTS,
    QUESTION_CATEGORIES,
    Match,
    Player,
    aliases,
    primary,
    public_category,
)
from games.cultural_game.visuals import daily_card, media_path, result_card

P = Player(1, "Aysel <&>")


def first(app, cat="book", *, extra=False):
    assert not app.game.start(-1, 1, [cat])
    app.game.lobby(-1, None, P, "join")
    if extra:
        app.game.lobby(-1, None, Player(2, "B"), "join")
    app.game.lobby(-1, None, P, "play")
    del app.bot.messages[0]
    return app.state()["questions"][0]


def finish_round(app):
    if app.state()["phase"] == "question":
        app.clock.advance(app.state()["deadline"] - app.clock())
        app.game.tick(-1)


def test_data(data):
    questions, daily = data
    from culture.visual_media import ready as visual_ready
    assert len(questions) == 2333 and len(daily) == 48
    assert sum(q["enabled"] and visual_ready(q) for q in questions) == 1765
    assert sum(i["kind"] == "fakt" for i in daily) == 30
    assert len({q["text"] for q in questions if q["category"] not in {"flags", "animals"}}) == sum(q["category"] not in {"flags", "animals"} for q in questions)
    assert len({q["media"]["file"] for q in questions if q["media"]}) == 795
    assert Counter(q["category"] for q in questions if visual_ready(q)) == {
        "film": 609, "history": 150, "art": 130, "architecture": 130,
        "music": 130, "philosophy": 130, "book": 117, "poetry": 117, "theatre": 116, "world_culture": 90, "flags": 195, "aphorisms": 150, "animals": 250
    }
    films = [q for q in questions if q["category"] == "film"]
    assert sum("AZ" not in q["film_tags"]["country"] for q in films if q["film_lookup"].get("media_type", "movie") == "movie") == 299
    assert sum(not q["enabled"] for q in films) == 549
    assert all(q["film_lookup"]["title"] and q["film_lookup"]["year"] for q in films)
    for q in questions:
        key = answer_key(q["category"])
        assert primary(q) == q["answers"][key][0]
        for accepted in q["answers"][key]:
            assert match(accepted, aliases(q)) == Match.CORRECT
        for k, values in q["answers"].items():
            if k != key:
                assert match(values[0], aliases(q)) != Match.CORRECT
        if q["media"]:
            assert q["media"]["source"].startswith(("https://commons.wikimedia.org/", "https://github.com/hampusborgos/country-flags/blob/")) or (
                q["category"] == "animals" and q["media"]["source"].startswith("https://www.inaturalist.org/photos/")
            )
            with Image.open(media_path(q["media"])) as image:
                assert image.format == "JPEG"
                image.verify()
    assert Image.open(daily_card(daily[7])).size == (1080, 1350)
    assert Image.open(
        result_card(questions[20], [{"name": "ƏÜİıö Şövkət" * 20, "points": 10}])
    ).size == (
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
    q = first(app, cat, extra=True)
    g = app.state()
    assert g["phase"] == "question"
    assert len({x["_id"] for x in g["questions"]}) == 10
    assert g["deadline"] - g["started"] == 30
    assert all(public_category(x["category"]) == cat for x in g["questions"])
    prompt = app.bot.pictures[-1][2] if q["media"] else app.bot.messages[-1][1]
    assert "30 san." in prompt and prompt.endswith("✍️ " + (q.get("ask") or PROMPTS[q["category"]]))
    assert " + " not in prompt
    app.game.answer(-1, P, "uyğun deyil")
    assert not app.state()["awards"]
    app.game.answer(-1, P, primary(q))
    finish_round(app)
    assert app.state()["awards"]["main:1"]["points"] == 15
    assert app.state()["phase"] == "pause"
    caption = app.bot.pictures[-1][2]
    assert "&lt;&amp;&gt;" in caption and primary(q) in caption
    assert "bonus" not in caption.lower()
    assert len(app.bot.pictures) + len(app.bot.messages) == 2


@pytest.mark.parametrize("elapsed,points", [(0, 15), (10, 12), (18, 9), (25, 6)])
def test_hint_scoring(app, elapsed, points):
    q = first(app, "film")
    app.clock.advance(elapsed)
    app.game.tick(-1)
    app.game.answer(-1, P, primary(q))
    finish_round(app)
    assert app.state()["awards"]["main:1"]["points"] == points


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
    assert app.state()["phase"] == "lobby"
    app.game.stop(-1, 1, False)
    assert app.state()["phase"] == "stopped" and app.state(-2)["phase"] == "lobby"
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
    assert app.state()["phase"] == "pause"
    assert app.db.cultural_scores.count_documents({"award": "main"}) == 1
    assert app.state()["phase"] == "pause"
    new = Engine(app.db, app.io, app.cfg, app.clock)
    new.recover()
    new.answer(-1, Player(22, "Samir"), "rejissor")
    new.answer(-1, Player(23, "A"), "1991")
    new.recover()
    assert sum(x["score"] for x in scoring.totals(app.db)) == 15
    assert app.state()["phase"] == "pause"
    assert len(app.bot.pictures) == 1
    assert Image.open(BytesIO(app.bot.pictures[0][1])).size == (1080, 1350)
    app.clock.advance(3)
    new.tick(-1)
    assert app.state()["index"] == 1
    assert app.db.cultural_history.count_documents({}) == 1


def test_scores_replay_and_global(app):
    q = first(app)
    app.game.answer(-1, P, primary(q))
    finish_round(app)
    g = app.state()
    app.db.cultural_scores.delete_one({"award": "main"})
    app.game.recover()
    scoring.sync(app.db, g)
    assert scoring.totals(app.db)[0]["score"] == 15
    app.game.start(-2, 1, ["book"])
    app.game.lobby(-2, None, P, "join")
    app.game.lobby(-2, None, P, "play")
    app.game.answer(-2, P, primary(app.state(-2)["questions"][0]))
    app.clock.advance(30)
    app.game.tick(-2)
    assert scoring.totals(app.db)[0]["score"] == 30
    assert scoring.totals(app.db, chat=-2)[0]["score"] == 15
    assert "Oyun sayı · 2" in scoring.stats(app.db, 1)
    assert "2 oyun · 2 cavab · 30 xal" in scoring.stats(app.db, 1)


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
    assert app.io.prompt(-2, q, "fallback") is None
    assert not app.bot.messages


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
        finish_round(app)
        app.clock.advance(5)
        app.game.tick(-1)
    assert app.state()["phase"] == "done"
    assert app.db.cultural_history.count_documents({}) == 10
    assert scoring.totals(app.db)[0]["score"] == 150
    assert "Oyun sayı · 1" in scoring.stats(app.db, P.uid)


def test_stale_messages_and_ambiguous_answers(app):
    app.db.cultural_variants.delete_many({"parent": "book_009"})
    app.db.cultural_questions.update_many(
        {"_id": {"$ne": "book_009"}}, {"$set": {"enabled": False}}
    )
    q = first(app)
    app.game.answer(-1, P, primary(q), message_id=1)
    assert app.state()["phase"] == "question"
    app.game.answer(-1, P, "Yüz ilin", message_id=102)
    assert not app.state().get("pending")
    assert app.state()["awards"] == {}
    app.game.answer(-1, P, primary(q), message_id=103)
    app.game.answer(-1, P, next(iter(q["bonus"].values()))[0], message_id=103)
    finish_round(app)
    assert list(app.state()["awards"]) == ["main:1"]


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
    from culture.visual_media import ready as visual_ready
    target = next(q for q in rows if q["enabled"] and q["bonus"] and visual_ready(q))
    target["enabled"] = False
    file.write_text(json.dumps(rows))
    sys.argv[1] = "import"
    manage_content.main()
    assert db.cultural_questions.find_one({"_id": target["_id"]})["enabled"] is False
    from games.cultural_game.questions import seed, validate

    seed(db)
    assert sum(visual_ready(q) for q in db.cultural_questions.find({"enabled": True})) == 1764
    target["hints"][0] = next(iter(target["bonus"].values()))[0]
    with pytest.raises(ValueError):
        validate(rows)


def test_only_philosopher_is_needed(app):
    app.db.cultural_variants.delete_many({"parent": "philosophy_004"})
    app.db.cultural_questions.update_many(
        {"_id": {"$ne": "philosophy_004"}}, {"$set": {"enabled": False}}
    )
    q = first(app, "philosophy", extra=True)
    app.game.answer(-1, P, q["answers"]["title"][0])
    assert app.state()["awards"] == {}
    app.game.answer(-1, P, "Kant")
    finish_round(app)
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
    finish_round(app)
    assert app.state()["phase"] == "pause"
    assert primary(q) in app.bot.messages[-1][1]
    assert "+15 xal" in app.bot.messages[-1][1]


def test_round_settles_all_players_once_and_announces_tie(app):
    app.db.group_settings.insert_one({"_id": -1, "rounds": 1})
    app.game.start(-1, 1, ["film"], "A")
    sid = app.state()["sid"]
    for uid in (1, 2, 3, 4, 5):
        app.game.lobby(-1, sid, Player(uid, str(uid)), "join")
    app.game.lobby(-1, None, P, "play")
    q = primary(app.state()["questions"][0])
    app.clock.advance(9)
    app.game.answer(-1, Player(66, "Not registered"), q)
    app.game.answer(-1, P, "Yanlış")
    assert app.state()["deadline"] == app.clock() + 21
    app.game.answer(-1, P, q)
    cutoff = app.clock() + 21
    assert app.state()["due"] == app.state()["deadline"] == cutoff
    app.game.answer(-1, Player(2, "B"), q)
    app.clock.advance(1)
    app.game.tick(-1)
    app.game.answer(-1, P, q)
    other = Engine(app.db, app.io, app.cfg, app.clock)
    other.recover()
    other.answer(-1, Player(3, "C"), q)
    assert not scoring.totals(app.db)
    assert app.state()["phase"] == "question" and app.state()["hint"] == 0
    assert app.state()["due"] == cutoff and "66" not in app.state()["players"]
    app.clock.advance(cutoff - app.clock())
    other.answer(-1, Player(4, "D"), q)
    other.answer(-1, Player(5, "Late"), q)
    other.tick(-1)
    assert not any("İpucu" in m[1] for m in app.bot.messages)
    assert [v["score"] for v in scoring.totals(app.db)] == [15, 15, 15]
    assert "Düzgün cavab verənlər · 3" in app.bot.pictures[-1][2]
    assert q in app.bot.pictures[-1][2]
    other.recover()
    assert app.db.cultural_scores.count_documents({"award": "main"}) == 3
    assert "Oyun sayı · 1" in scoring.stats(app.db, 5)
    assert "Oyun sayı · 0" in scoring.stats(app.db, 66)
    assert "Düzgün cavablar · 1" in scoring.stats(app.db, 3)
    app.clock.advance(3)
    other.tick(-1)
    caption = app.bot.pictures[-1][2]
    assert caption.count("🥇") == 3 and "C · 15 xal" in caption
    assert "3 iştirakçı birinciliyi bölüşür" in caption
    assert app.state()["phase"] == "done"


def test_concurrent_joined_players_and_replay(app):
    app.game.start(-1, 1, ["book"])
    sid = app.state()["sid"]
    with ThreadPoolExecutor(6) as pool:
        list(
            pool.map(
                lambda i: app.game.lobby(-1, sid, Player(i, str(i)), "join"),
                range(1, 17),
            )
        )
    app.game.lobby(-1, None, P, "play")
    title = primary(app.state()["questions"][0])
    with ThreadPoolExecutor(6) as pool:
        list(
            pool.map(
                lambda i: app.game.answer(-1, Player(i, str(i)), title),
                list(range(1, 18)) * 2,
            )
        )
    assert app.state()["phase"] == "pause" and not app.state()["pending"]
    assert app.db.cultural_scores.count_documents({"award": "main"}) == 16
    app.io.final(-1, scoring.totals(app.db, limit=None), 1)
    assert app.bot.pictures[-1][2].count("🥇") == 16


def test_lobby_restart_and_stop(app):
    # Exercise the bundled image prompt path independent of retained historical clues.
    app.db.cultural_questions.update_many({"category": "art", "media": None}, {"$set": {"enabled": False}})
    app.game.start(-1, 1, ["art"])
    app.clock.advance(20)
    new = Engine(app.db, app.io, app.cfg, app.clock)
    new.recover()
    assert app.state()["phase"] == "lobby"
    app.clock.advance(86400)
    new.tick(-1)
    new.recover()
    assert app.state()["phase"] == "lobby" and not app.bot.pictures
    new.lobby(-1, None, Player(2, "B"), "join")
    assert "2" in app.state()["members"]
    new.lobby(-1, None, P, "play")
    assert len(app.bot.pictures) == 1 and app.state()["phase"] == "question"
    assert app.bot.photo_keys[-1].to_dict()["inline_keyboard"][0][0]["url"]
    new.start(-2, 2, ["film"])
    new.stop(-2, 2, False)
    app.clock.advance(50)
    new.tick(-2)
    assert app.db.cultural_history.count_documents({"chat": -2}) == 0


def test_full_rotation_past_90_history_rows(db):
    from collections import defaultdict
    from culture.visual_media import ready as visual_ready
    from games.cultural_game.models import public_category
    from games.cultural_game.questions import choose, RETIRED_IDS

    available = defaultdict(set)
    parents = set()
    for q in db.cultural_questions.find({"enabled": True}):
        if visual_ready(q) and q["_id"] not in RETIRED_IDS:
            available[public_category(q["category"])].add(q["_id"])
            parents.add(q["_id"])
    for q in db.cultural_variants.find({"enabled": True}):
        if q["parent"] in parents:
            available[public_category(q["category"])].add(q["_id"])

    played = defaultdict(set)
    for i in range(100):
        batch = choose(db, -1, CATEGORIES, len(CATEGORIES))
        assert len(batch) == len({q["_id"] for q in batch}) == len(CATEGORIES)
        assert {public_category(q["category"]) for q in batch[:len(CATEGORIES)]} == set(CATEGORIES)
        for q in batch:
            key = public_category(q["category"])
            if q["_id"] in played[key]:
                # Mixed mode may repeat within a smaller category only after
                # using all its questions; larger pools cannot monopolize it.
                assert played[key] == available[key]
            played[key].add(q["_id"])
        db.cultural_history.insert_many(
            [
                {"chat": -1, "ended": i * 10 + n, "question": q["_id"]}
                for n, q in enumerate(batch)
            ]
        )
    assert len(choose(db, -2, ["book"], 30)) == 30


def test_full_category_rotation(app):
    from games.cultural_game.questions import choose

    for category in CATEGORIES:
        seen = set()
        size = 350 if category == "literature" else 150 if category == "history" else 60 if category == "film" else 90 if category == "world_culture" else 195 if category == "flags" else 250 if category == "animals" else 150 if category == "aphorisms" else 130
        for i in range((size + 9) // 10):
            batch = choose(app.db, -1, [category], min(10, size - i * 10))
            assert not seen.intersection(q["_id"] for q in batch)
            seen.update(q["_id"] for q in batch)
            app.db.cultural_history.insert_many(
                [
                    {"chat": -1, "ended": i * 10 + n, "question": q["_id"]}
                    for n, q in enumerate(batch)
                ]
            )
        assert len(seen) == size


def test_retired_content_is_not_played_after_upgrade(app):
    from games.cultural_game.questions import RETIRED_IDS, RETIRED_RIDDLES, choose, seed

    db = app.db
    assert CATEGORIES["history"] == "📜 Tarix"
    old = dict(
        db.cultural_questions.find_one({"_id": "history_001"}), _id="history_007"
    )
    assert old["_id"] in RETIRED_IDS
    db.cultural_questions.insert_one(old)
    db.cultural_content.insert_one(
        {"_id": "daily_030", "enabled": True, "kind": "tapmaca"}
    )
    assert not RETIRED_IDS.intersection(
        q["_id"] for q in choose(db, -1, CATEGORIES, 500)
    )
    seed(db)
    assert not db.cultural_questions.find_one({"_id": old["_id"]})["enabled"]
    assert not db.cultural_content.count_documents(
        {"_id": {"$in": list(RETIRED_RIDDLES)}, "enabled": True}
    )
    from culture.visual_media import ready as visual_ready
    assert sum(visual_ready(q) for q in db.cultural_questions.find({"enabled": True})) == 1765
    assert db.cultural_content.count_documents({"enabled": True}) == 48
    app.game.start(-1, 1, ["history"])
    app.game.lobby(-1, None, P, "join")
    db.cultural_games.update_one({"_id": -1}, {"$set": {"questions.0": old}})
    app.game.recover()
    app.game.lobby(-1, None, P, "play")
    questions = app.state()["questions"]
    assert app.state()["phase"] == "question"
    assert all(
        q["category"] == "history" and q["_id"] not in RETIRED_IDS for q in questions
    )
    assert len({q["_id"] for q in questions}) == 10
    assert questions[0]["text"] in app.bot.messages[-1][1]


@pytest.mark.parametrize("action", ["stop", "restart", "deadline"])
def test_closing_window_cannot_lose_extend_or_duplicate_scores(app, action):
    app.game.start(-1, 1, ["film"])
    app.game.lobby(-1, None, P, "join")
    app.game.lobby(-1, app.state()["sid"], Player(2, "B"), "join")
    app.game.lobby(-1, None, P, "play")
    question = primary(app.state()["questions"][0])
    if action == "deadline":
        app.clock.advance(29)
        app.game.tick(-1)
    app.game.answer(-1, P, question)
    if action == "deadline":
        assert app.state()["due"] == app.clock() + 1
        app.clock.advance(1)
        app.game.answer(-1, Player(2, "B"), question)
    elif action == "stop":
        app.game.stop(-1, 1, False)
    else:
        # Session saved by the previous release with the next hint still scheduled.
        app.db.cultural_games.update_one(
            {"_id": -1},
            {"$set": {"deadline": app.clock() + 30, "due": app.clock() + 10}},
        )
        app.clock.advance(30)
    app.game.recover()
    app.game.recover()
    assert app.state()["phase"] == ("stopped" if action == "stop" else "pause")
    assert app.state()["hint"] == (3 if action == "deadline" else 0)
    assert list(app.state()["awards"]) == ["main:1"]
    assert app.db.cultural_scores.count_documents({"award": "main"}) == 1
    assert app.db.cultural_history.count_documents({}) == 1
    assert len(app.bot.pictures) == 1
