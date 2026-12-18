import os
import subprocess
import sys
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from bot import poll
from config import ROOT, Settings, StartupError


@pytest.mark.parametrize(
    "key,value",
    [
        ("BOT_TOKEN", ""),
        ("MONGO_URI", ""),
        ("BOT_TOKEN", "broken-private-key"),
        ("MONGO_URI", "invalid-private-uri"),
        ("PORT", "not-a-port"),
        ("TIMEZONE", "No/SuchZone"),
        ("FUZZY_THRESHOLD", "00"),
        ("HINT_SECONDS", "a,b"),
    ],
)
def test_startup_reports_only_bad_key(monkeypatch, key, value):
    for name in ("TELEGRAM_BOT_TOKEN", "MONGODB_URI"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BOT_TOKEN", "1:private_token")
    monkeypatch.setenv("MONGO_URI", "mongodb://test:private_password@localhost")
    monkeypatch.setenv(key, value)
    with pytest.raises(StartupError) as result:
        Settings.read()
    assert key in str(result.value)
    assert "private" not in str(result.value)


def test_render_paste_formats(monkeypatch):
    monkeypatch.delenv("MONGO_URI", raising=False)
    monkeypatch.setenv("MONGODB_URI", ' "mongodb://localhost/test" ')
    monkeypatch.setenv("BOT_TOKEN", " BOT_TOKEN='1:private_token'\n")
    cfg = Settings.read()
    assert cfg.token == "1:private_token"
    assert cfg.uri == "mongodb://localhost/test"
    assert "private" not in repr(cfg)


def test_wrong_bot_does_not_change_profile(db):
    client = Mock()
    client.get_me.return_value = SimpleNamespace(username="different_bot")
    with pytest.raises(StartupError, match="ozanculture_bot"):
        poll(client, db, Settings(), Event())
    client.remove_webhook.assert_not_called()
    client.set_my_name.assert_not_called()


def test_render_log_redacts_secrets():
    env = {
        **os.environ,
        "MONGO_URI": "mongodb://u:private_password@localhost",
        "BOT_TOKEN": "bad-private-key",
    }
    run = subprocess.run(
        [sys.executable, "bot.py"],
        cwd=ROOT,
        check=False,
        env=env,
        text=True,
        capture_output=True,
        timeout=10,
    )
    assert run.returncode == 1
    assert "BOT_TOKEN" in run.stderr and "MONGO_URI" not in run.stderr
    assert "private" not in run.stdout + run.stderr


@pytest.mark.parametrize(
    "duration,schedule",
    [(None, None), ("60", None), ("60", "20,35,50"), ("30", "20,35,50")],
)
def test_short_defaults(monkeypatch, duration, schedule):
    monkeypatch.setenv("BOT_TOKEN", "1:test")
    monkeypatch.setenv("MONGO_URI", "mongodb://localhost")
    for k, v in (("ROUND_SECONDS", duration), ("HINT_SECONDS", schedule)):
        if v is None:
            monkeypatch.delenv(k, raising=False)
        else:
            monkeypatch.setenv(k, v)
    cfg = Settings.read()
    assert cfg.duration == 30
    assert cfg.hints == (10, 18, 25)
