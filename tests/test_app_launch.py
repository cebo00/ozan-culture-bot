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


def test_league_inline_filters(app):
    app.handlers.handle(update("/cultureleague"))
    buttons = app.bot.messages[-1][2].to_dict()["inline_keyboard"]
    assert any(b["callback_data"] == "league:month:classic:group" for row in buttons for b in row)
    app.handlers.handle(update(cb="league:month:expert:global"))
    assert "Aylıq" in app.bot.edits[-1][3] and "Ekspert" in app.bot.edits[-1][3]
