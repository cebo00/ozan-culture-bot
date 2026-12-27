from culture import passport, passport_panel
from test_telegram import update


def actions(keyboard):
    return [[b["callback_data"] for b in row] for row in keyboard.to_dict()["inline_keyboard"]]


def test_card_panel_navigation_two_columns_owner_and_close(app):
    app.handlers.handle(update("/cultureme"))
    mid = app.bot.seq
    assert len(app.bot.pictures) == 1 and not app.bot.messages
    assert len(app.bot.pictures[-1][2]) < 100
    assert actions(app.bot.photo_keys[-1]) == [
        ["card:1:games", "card:1:categories"], ["card:1:awards", "card:1:level"], ["card:1:close"]
    ]
    app.handlers.handle(update(cb="card:1:games", uid=2, mid=mid))
    assert not app.bot.edits and "sahibinə" in app.bot.answers[-1]
    # Even a forged owner prefix must match the original registered message.
    app.handlers.handle(update(cb="card:2:close", uid=2, mid=mid))
    assert not app.bot.deleted
    for page, heading in (("games","Oyun məlumatları"), ("categories","Kateqoriyalar"),
                          ("awards","Kateqoriya ustalığı"), ("level","Səviyyə")):
        app.handlers.handle(update(cb=f"card:1:{page}", mid=mid))
        kind, chat, message_id, caption, keys = app.bot.edits[-1]
        assert (kind, chat, message_id) == ("photo", -1, mid)
        assert heading in caption and len(caption.encode("utf-16-le"))//2 <= 1024
        assert actions(keys) == [["card:1:home", "card:1:close"]]
        app.handlers.handle(update(cb="card:1:home", mid=mid))
        assert "bölməni seç" in app.bot.edits[-1][3]
        assert actions(app.bot.edits[-1][4])[0] == ["card:1:games", "card:1:categories"]
    assert len(app.bot.pictures) == 1 and not app.bot.messages
    app.handlers.handle(update(cb="card:1:close", mid=mid))
    assert app.bot.deleted == [(-1, mid)]
    assert not app.db.bot_runtime.find_one({"_id": passport_panel.key(-1, mid)})
    app.handlers.handle(update(cb="card:1:close", mid=mid))
    assert len(app.bot.deleted) == 1


def test_private_panel_and_photo_failure_text_fallback(app):
    app.handlers.handle(update("/passport", chat=1))
    mid = app.bot.seq
    app.handlers.handle(update(cb="card:1:level", chat=1, mid=mid))
    assert app.bot.edits[-1][0] == "photo" and "LVL 1" in app.bot.edits[-1][3]
    app.handlers.handle(update(cb="card:1:close", chat=1, mid=mid))
    assert app.bot.deleted == [(1, mid)]
    app.bot.fail = True
    # New name avoids the previously cached portrait.
    passport.send(app.bot, app.db, -1, 1, "Yeni nick")
    mid = app.bot.seq
    assert app.bot.messages[-1][2] is not None
    app.handlers.handle(update(cb="card:1:games", mid=mid))
    assert app.bot.edits[-1][0] == "text"
    app.handlers.handle(update(cb="card:1:close", mid=mid))
    assert app.bot.deleted[-1] == (-1, mid)


def test_close_older_message_removes_controls_without_new_message(app, monkeypatch):
    app.handlers.handle(update("/cultureme"))
    mid=app.bot.seq
    def refused(*args):
        raise OSError("cannot delete")
    monkeypatch.setattr(app.bot,"delete_message",refused)
    app.handlers.handle(update(cb="card:1:close", mid=mid))
    assert app.bot.edits[-1][3:5] == ("Panel bağlandı.", None)
    assert not app.bot.messages
    assert not app.db.bot_runtime.find_one({"_id": passport_panel.key(-1,mid)})
