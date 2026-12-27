from datetime import datetime

from games.cultural_game import league, scoring
from test_telegram import update


def test_computed_profile_and_telegram_name(app):
    app.db.cultural_scores.insert_many([
        {"user": 1, "name": "Köhnə ad", "session": "s", "category": "music",
         "at": app.clock(), "points": 10, "award": "main"},
        {"user": 1, "name": "Köhnə ad", "session": "s", "category": "music",
         "at": app.clock(), "points": 0, "award": "player"},
    ])
    app.handlers.handle(update("/cultureme"))
    reply = app.bot.pictures[-1][2]
    assert "Şəbnəm" in reply and "Köhnə ad" not in reply
    assert "İlk düzgün cavab" not in reply and "Oyun sayı" not in reply
    app.handlers.handle(update(cb="card:1:games", mid=app.bot.seq))
    detail=app.bot.edits[-1][3]
    assert "Oyun sayı · 1" in detail and "Düzgün cavablar · 1" in detail
    assert "&lt;ad&gt;" in scoring.stats(app.db, 1, "<ad>")
    app.handlers.handle(update(cb="cmd:cultureme", uid=2))
    assert "Şəbnəm" in app.bot.pictures[-1][2]


def test_league_combined_scope_and_dates(app):
    app.clock.now = datetime(2026, 1, 1, 0, 0, tzinfo=league.BAKU).timestamp()
    week, _ = league.window("week", app.clock())
    month, next_month = league.window("month", app.clock())
    assert week.isoformat() == "2025-12-29T00:00:00+04:00"
    assert next_month.isoformat() == "2026-02-01T00:00:00+04:00"
    base = {"category": "music", "points": 10, "award": "main"}
    app.db.cultural_scores.insert_many([
        base | {"user": 1, "name": "Klassik", "chat": -1, "at": week.timestamp()},
        base | {"user": 2, "name": "Asan", "chat": -1, "at": month.timestamp(), "mode": "easy"},
        base | {"user": 3, "name": "Başqa qrup", "chat": -2, "at": month.timestamp(), "mode": "easy"},
        base | {"user": 1, "name": "Klassik", "chat": 1, "at": month.timestamp(), "mode": "app"},
        base | {"user": 1, "name": "Klassik", "chat": -1, "at": month.timestamp(), "mode": "expert"},
        base | {"user": 4, "name": "Dövr xarici", "chat": -1, "at": next_month.timestamp(), "mode": "easy"},
    ])
    app.handlers.handle(update("/cultureleague"))
    assert "Klassik •" in app.bot.messages[-1][1]
    assert "Asan •" in app.bot.messages[-1][1]
    assert "Klassik • 20 xal" in app.bot.messages[-1][1]
    app.handlers.handle(update("/cultureleague month"))
    msg = app.bot.messages[-1][1]
    assert "Asan •" in msg and "Başqa qrup" not in msg and "Dövr xarici" not in msg
    app.handlers.handle(update("/cultureleague month global"))
    assert "Başqa qrup" in app.bot.messages[-1][1]
    assert "Klassik • 20 xal" in app.bot.messages[-1][1]
    app.handlers.handle(update("/cultureglobal"))
    assert "Klassik • 30 xal" in app.bot.messages[-1][1]
    app.handlers.handle(update("/culturetop"))
    assert "Klassik • 20 xal" in app.bot.messages[-1][1]
    assert "Asan •" in app.bot.messages[-1][1]
    app.handlers.handle(update("/cultureleague year"))
    assert "İstifadə:" in app.bot.messages[-1][1]
