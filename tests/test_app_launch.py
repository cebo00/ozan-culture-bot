from dataclasses import replace

import pytest
from config import StartupError, mini_app_url
from test_telegram import update


def test_mini_app_launch_private_and_group(app):
    app.game.cfg = replace(app.cfg, mini_app_url="https://example.com/app/")
    app.handlers.handle(update("/cultureapp", chat=1))
    markup = app.bot.messages[-1][2].to_dict()["inline_keyboard"][0][0]
    assert markup["web_app"]["url"] == "https://example.com/app/"
    app.handlers.handle(update("/cultureapp", chat=-1))
    button = app.bot.messages[-1][2].to_dict()["inline_keyboard"][0][0]
    assert button["url"] == "https://t.me/ozanculture_bot?start=app"
    app.handlers.handle(update("/start app", chat=1))
    assert app.bot.messages[-1][2].to_dict()["inline_keyboard"][0][0]["web_app"]


def test_mini_app_url_config(monkeypatch):
    monkeypatch.delenv("MINI_APP_URL", raising=False)
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://test.onrender.com")
    assert mini_app_url() == "https://test.onrender.com/app/"
    monkeypatch.setenv("MINI_APP_URL", "http://example.com/app/")
    with pytest.raises(StartupError):
        mini_app_url()


def test_app_channel_config(monkeypatch):
    from config import app_channel_settings
    monkeypatch.delenv("APP_CHANNEL", raising=False)
    monkeypatch.delenv("APP_CHANNEL_URL", raising=False)
    assert app_channel_settings() == ("@ozanlaraz", "https://t.me/ozanlaraz")
    monkeypatch.setenv("APP_CHANNEL", "-1001234567890")
    monkeypatch.setenv("APP_CHANNEL_URL", "https://t.me/+testInvite")
    assert app_channel_settings() == ("-1001234567890", "https://t.me/+testInvite")
    monkeypatch.setenv("APP_CHANNEL_URL", "https://example.com/login")
    with pytest.raises(StartupError):
        app_channel_settings()


def test_app_chat_menu_sync(db):
    from unittest.mock import Mock
    from culture.profile import sync_profile

    bot = Mock()
    url = "https://example.com/app/"
    sync_profile(bot, db, url)
    params = bot.set_chat_menu_button.call_args.kwargs["menu_button"].to_dict()
    assert params["text"] == "App-də oyna" and params["web_app"]["url"] == url
    sync_profile(bot, db, url)
    bot.set_chat_menu_button.assert_called_once()


def test_league_inline_filters(app):
    app.handlers.handle(update("/cultureleague"))
    buttons = app.bot.messages[-1][2].to_dict()["inline_keyboard"]
    assert any(b["callback_data"] == "league:month:group" for row in buttons for b in row)
    app.handlers.handle(update(cb="league:month:expert:global"))
    assert "Aylıq" in app.bot.edits[-1][3] and "Ümumi" in app.bot.edits[-1][3]
    assert "Ekspert" not in app.bot.edits[-1][3]
    app.handlers.handle(update(cb="league:week:group"))
    assert "Həftəlik" in app.bot.edits[-1][3] and "Qrup" in app.bot.edits[-1][3]


def test_app_command_hidden_and_manual_profile_texts_preserved(db):
    from unittest.mock import Mock
    from culture.profile import COMMANDS, HELP, START, sync_profile

    assert "cultureapp" not in COMMANDS
    assert all("/cultureapp" not in text for text in (HELP, START))
    bot = Mock()
    sync_profile(bot, db)
    bot.set_my_short_description.assert_not_called()
    bot.set_my_description.assert_not_called()
    bot.set_my_commands.assert_called_once()
    assert "cultureapp" not in [c.command for c in bot.set_my_commands.call_args.args[0]]


def test_existing_profile_texts_never_overwritten(db):
    from unittest.mock import Mock
    from culture.profile import sync_profile

    db.bot_runtime.insert_one({"_id": "profile", "meta": "old"})
    bot = Mock()
    sync_profile(bot, db)
    bot.set_my_description.assert_not_called()
    bot.set_my_short_description.assert_not_called()
    bot.set_my_commands.assert_called_once()
