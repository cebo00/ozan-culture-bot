"""Production catalog, source reuse, gameplay and Classic scoring migration."""
from collections import Counter
from html import escape

from culture import film_posters, mini_game, profile, transport
from culture.visual_media import ready
from games.cultural_game import questions, scoring, variants
from games.cultural_game.answer_validator import match, normalize
from games.cultural_game.models import CATEGORIES, Match, Player, aliases, primary, public_category


def test_new_catalog_is_playable_with_reviewed_assets(db):
    assert film_posters.apply(db) == 560
    base = [q for q in db.cultural_questions.find({"enabled": True}) if ready(q)]
    base = [q for q in base if q["category"] != "film" or q.get("film_poster")]
    sources = {q["_id"]: q for q in base}
    extra = [q for q in variants.expand_pool(db, base) if "parent" in q]
    assert len(extra) == len({q["_id"] for q in extra}) == 3000
    assert Counter(public_category(q["category"]) for q in extra) == {
        key: 300 for key in CATEGORIES if key != "music"
    }
    assert len({(q["parent"], normalize(q["text"])) for q in extra}) == 3000
    for q in extra:
        source = sources[q["parent"]]
        assert variants.source_id(q["_id"]) == source["_id"]
        assert q.get("media") == source.get("media") and ready(q)
        assert q.get("film_poster") == source.get("film_poster")
        assert q["ask"] and len(q["hints"]) == 3 and not q["bonus"]
        options, correct = questions.choice_options(q, ())
        assert len({normalize(s) for s in options}) == 4
        assert options[correct] == primary(q)
        assert all((match(label, aliases(q)) is Match.CORRECT) == (idx == correct)
                   for idx, label in enumerate(options))
        mini = mini_game.quiz_round(q, options, correct)
        assert mini["text"] == q["text"] and mini["answer"] == primary(q)


def test_variant_rotation_and_local_disablement(db):
    row = db.cultural_variants.find_one({"category": "book"})
    parent = row["parent"]
    db.cultural_questions.update_many({"category": "book", "_id": {"$ne": parent}},
                                      {"$set": {"enabled": False}})
    db.cultural_history.insert_one({"chat": -1, "question": parent, "ended": 1})
    for mode in ("classic", "easy"):
        chosen = questions.choose(db, -1, ["book"], 10, mode=mode)
        assert [q["_id"] for q in chosen] == [row["_id"]]
        assert not questions.choose(db, -1, ["book"], 1, exclude=[row["_id"]], mode=mode)
    db.cultural_variants.update_one({"_id": row["_id"]}, {"$set": {"enabled": False}})
    questions.seed(db)
    assert db.cultural_variants.count_documents({}) == 3000
    assert questions.choose(db, -1, ["book"], 1)[0]["_id"] == parent
    db.cultural_questions.update_one({"_id": parent}, {"$set": {"enabled": False}})
    assert not questions.choose(db, -1, ["book"], 1)


def test_tv_followup_visible_in_group_and_app(app, monkeypatch):
    db = app.db
    assert film_posters.apply(db) == 560
    row = db.cultural_variants.find_one({"category": "film", "parent": {"$regex": "^serial_"}})
    db.cultural_questions.update_many({"category": "film", "_id": {"$ne": row["parent"]}},
                                      {"$set": {"enabled": False}})
    db.cultural_history.insert_one({"chat": -1, "question": row["parent"], "ended": 10})
    monkeypatch.setattr(transport, "read_remote", lambda *_: b"reviewed poster")
    player = Player(101, "Sınaq")
    assert not app.game.start(-1, 101, ["film"], mode="easy")
    app.game.lobby(-1, None, player, "join")
    app.game.lobby(-1, None, player, "play")
    q = app.state()["questions"][0]
    assert q["_id"] == row["_id"]
    assert escape(row["text"]) in app.bot.pictures[-1][2]
    assert mini_game.quiz_round(q, q["choices"], q["correct_choice"])["text"] == row["text"]


def test_classic_upgrade_keeps_existing_sessions(app):
    assert [scoring.main_points(h) for h in range(4)] == [15, 12, 9, 6]
    assert [scoring.easy_points(i) for i in range(4)] == [10, 8, 6, 6]
    assert [scoring.main_points(h, legacy=True) for h in range(4)] == [10, 7, 5, 3]
    assert "15 xal" in profile.rules(app.cfg)
    player = Player(1, "Sınaq")
    for chat, expected in ((-1, 10), (-2, 15)):
        assert not app.game.start(chat, 1, ["book"], mode="classic")
        if chat == -1:
            app.db.cultural_games.update_one({"_id": chat}, {"$unset": {"scoring_version": ""}})
        app.game.lobby(chat, None, player, "join")
        app.game.lobby(chat, None, player, "play")
        app.game.answer(chat, player, primary(app.state(chat)["questions"][0]))
        assert app.state(chat)["awards"]["main:1"]["points"] == expected
    assert scoring.totals(app.db)[0]["score"] == 25
