"""Group Culture level-ups share the normal reveal; wins survive a new game."""
from games.cultural_game.models import Player, primary
from games.cultural_game import scoring
from culture.levelup import crossings


def test_culture_levelup_on_existing_reveal(app):
    p = Player(1, "Aysel <&>")
    app.db.cultural_scores.insert_one({"_id": "historic", "user": 1, "name": p.name,
                                      "session": "old", "round": 0, "points": 140,
                                      "category": "book", "award": "main", "at": 1})
    assert not app.game.start(-1, 1, ["literature"])
    app.game.lobby(-1, None, p, "join")
    app.game.lobby(-1, None, p, "play")
    q = app.state()["questions"][0]
    before = len(app.bot.pictures) + len(app.bot.messages)
    app.game.answer(-1, p, primary(q))
    g = app.state()
    assert g["phase"] == "pause"
    assert g["levelups"] == [{"name": p.name, "level": 2}]
    assert "Yeni səviyyə!" in app.bot.pictures[-1][2]
    assert "Aysel &lt;&amp;&gt; · LVL 2" in app.bot.pictures[-1][2]
    assert len(app.bot.pictures) + len(app.bot.messages) == before + 1
    # Replaying the round retains its one claim, a competing group cannot
    # announce the same user's level a second time.
    assert crossings(app.db, g) == g["levelups"]
    assert crossings(app.db, {**g, "sid": "other"}) == []
    assert app.db.passport_announcements.count_documents({}) == 1


def test_game_winners_recorded_only_on_normal_finish(app):
    app.db.group_settings.insert_one({"_id": -1, "rounds": 1})
    p = Player(1, "Aysel")
    assert not app.game.start(-1, 1, ["literature"])
    app.game.lobby(-1, None, p, "join")
    app.game.lobby(-1, None, p, "play")
    g = app.state()
    app.game.answer(-1, p, primary(g["questions"][0]))
    paused = app.state()
    assert paused["phase"] == "pause"
    app.clock.advance(paused["due"] - app.clock())
    app.game.tick(-1)
    done = app.state()
    assert done["phase"] == "done"
    assert app.db.cultural_game_wins.count_documents({"user": 1}) == 1
    scoring.record_game_winners(app.db, g["sid"], scoring.totals(app.db, session=g["sid"]))
    assert app.db.cultural_game_wins.count_documents({"user": 1}) == 1


def test_backfill_only_retained_completed_sessions(db):
    for sid, phase, n in (("old-full", "done", 2), ("old-partial", "done", 1), ("old-stop", "stopped", 2)):
        db.cultural_games.insert_one({"_id": sid, "sid":sid,"phase":phase,"index":1,
                                       "questions":[{"_id":"a"},{"_id":"b"}]})
        for i in range(n):
            db.cultural_history.insert_one({"_id":f"{sid}:{i}","session":sid})
        db.cultural_scores.insert_one({"_id":f"{sid}:award","session":sid,"user":2,
                                       "points":10,"name":"A","award":"main","at":1})
    scoring.backfill_completed_wins(db)
    scoring.backfill_completed_wins(db)
    assert list(db.cultural_game_wins.distinct("session")) == ["old-full"]



def test_levelup_does_not_announce_above_cap(db):
    from culture.progression import threshold
    xp = threshold(100)
    awards = {"main:1":{"user":1,"points":10,"name":"Ozan"}}
    game = {"sid":"cap","index":0,"awards":awards}
    db.cultural_scores.insert_one({"user":1,"points":xp+10})
    assert crossings(db,game) == []
    assert db.passport_announcements.count_documents({}) == 0
    db.cultural_scores.update_one({"user":1},{"$set":{"points":xp}})
    assert crossings(db,game) == [{"name":"Ozan","level":100}]
    assert db.passport_announcements.count_documents({}) == 1
