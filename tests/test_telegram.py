import os
from datetime import datetime
from threading import Event
from time import time
from types import SimpleNamespace as NS
from unittest.mock import Mock
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

import pytest
from telebot import types

from bot import poll
from config import USERNAME
from culture.profile import COMMANDS, sync_profile
from games.cultural_game.handlers import menu
from games.cultural_game.models import CATEGORIES, primary
from health import serve
from scheduler import Dispatcher, Scheduler


def update(text="", cb=None, uid=1, chat=-1, mid=1):
    user = {"id": uid, "first_name": "Şəbnəm", "is_bot": False}
    m = {
        "from": user,
        "chat": {"id": chat, "type": "supergroup" if chat < 0 else "private"},
        "date": int(time()),
        "message_id": mid,
        "text": text or "Menyu",
    }
    obj = (
        {
            "callback_query": {
                "data": cb,
                "id": "test",
                "from": user,
                "chat_instance": "q",
                "message": m,
            }
        }
        if cb
        else {"message": m}
    )
    return types.Update.de_json(dict(obj, update_id=mid))


def test_commands_and_mixed(app):
    h = app.handlers.handle
    h(update("/start"))
    assert "Ozanlar Derneyi" in app.bot.messages[-1][1]
    assert "OzanCulture" in app.bot.messages[-1][1]
    h(update("/culture@another_bot"))
    assert len(app.bot.messages) == 1
    h(update("/culture@ozanculture_bot"))
    opts = app.bot.messages[-1][2].to_dict()["inline_keyboard"]
    assert {b["callback_data"].split(":")[-1] for row in opts for b in row} == set(
        CATEGORIES
    ) | {"all", "custom", "easy", "classic"}
    h(update(cb="go:1:all"))
    assert len(app.state()["categories"]) == len(CATEGORIES) == 11
    assert app.state()["phase"] == "lobby"
    assert app.state()["mode"] == "easy"
    h(update(cb=f"lobby:{app.state()['sid']}:join"))
    h(update(cb=f"lobby:{app.state()['sid']}:play"))
    g = app.state()
    index = g["questions"][0]["correct_choice"]
    h(update(cb=f"vote:{g['sid']}:0:{index}", mid=g["last_id"]))
    assert app.state()["phase"] == "pause"
    assert app.state()["awards"]["main:1"]["name"] == "Şəbnəm"
    h(update("/culturestop", uid=2))
    assert app.state()["phase"] == "pause"
    h(update("/culturestop", uid=10))
    assert app.state()["phase"] == "stopped"
    h(update(cb="go:1:all"))
    assert app.state()["phase"] == "stopped"


def test_custom_and_settings(app):
    h = app.handlers.handle
    h(update("/ayarlar", uid=2))
    h(update(cb="set:5", uid=2))
    assert not app.db.group_settings.find_one({})
    h(update(cb="set:5", uid=10))
    h(update(cb="set:hints", uid=10))
    h(update(cb="go:1:custom", uid=2))
    h(update(cb="go:1:selected", uid=3))
    assert not app.state()
    h(update(cb="pick:1:film", uid=3))
    h(update(cb="pick:1:book", uid=4))
    h(update(cb="go:1:selected", uid=5))
    g = app.state()
    assert g["host"] == 5
    assert g["categories"] == ["film", "literature"] and len(g["questions"]) == 5
    assert not g["schedule"]


def test_any_group_member_can_choose_category_and_mode(app):
    h = app.handlers.handle
    h(update("/culture", uid=1))
    mid = app.bot.seq
    h(update(cb="mode:1:classic", uid=2, mid=mid))
    keys = app.bot.keys[-1].to_dict()["inline_keyboard"]
    assert any(b["callback_data"] == "mode:1:classic" and b["text"].startswith("✓")
               for row in keys for b in row)
    h(update(cb="go:1:history", uid=3, mid=mid))
    game = app.state()
    assert game["host"] == 3
    assert game["categories"] == ["history"]
    assert game["mode"] == "classic"
    h(update("/culturestop", uid=1))
    assert app.state()["phase"] == "lobby"
    h(update("/culturestop", uid=3))
    assert app.state()["phase"] == "stopped"
    # A consumed menu still cannot create a new game.
    h(update(cb="go:1:flags", uid=4, mid=mid))
    assert app.state()["phase"] == "stopped"
    h(update(cb="go:1:history", uid=3, chat=3))
    assert not app.state(3)


def test_private_and_help(app):
    h = app.handlers.handle
    for cmd in COMMANDS:
        h(update("/" + cmd, chat=43))
    assert not app.state(43)
    assert app.bot.pictures
    assert app.bot.messages[-1][1].startswith("Bu əmr qrup")
    assert len(menu(app.db, 1).keyboard) >= 5


def test_daily_scheduler(app):
    app.handlers.handle(update(cb="set:daily", uid=10))
    d = Dispatcher()
    try:
        app.clock.now = datetime(
            2026, 1, 1, 8, 59, tzinfo=ZoneInfo("Asia/Baku")
        ).timestamp()
        sched = Scheduler(app.game, app.culture, d, "test")
        sched.once()
        assert not sched.pending
        app.clock.advance(60)
        sched.daily_at = 0
        sched.once()
        for future in sched.pending.values():
            assert future.result()
        app.culture.send(-1, automatic=True)
        assert len(app.bot.pictures) == 1
        app.culture.send(-1)
        assert app.bot.pictures[-1][2] != app.bot.pictures[0][2]
        ids = []
        for i in range(30):
            item = app.culture.choose(-1, None)
            ids.append(item["_id"])
            app.clock.advance(86400)
        assert len(set(ids)) == 30
        assert app.culture.choose(-1, None)["_id"] != ids[-1]
    finally:
        d.close()


def test_bot_lifecycle(app):
    bot = Mock()
    bot.get_me.return_value = NS(username=USERNAME)
    stop = Event()

    def updates(**kwargs):
        stop.set()
        return [update("/start", mid=41)]

    bot.get_updates.side_effect = updates
    poll(bot, app.db, app.cfg, stop)
    bot.remove_webhook.assert_called_once()
    bot.send_message.assert_called_once()
    assert app.db.bot_runtime.find_one({"_id": "offset"})["next"] == 42
    sync_profile(bot, app.db)
    bot.set_my_profile_photo.assert_called_once()
    bot.set_my_commands.assert_called_once()
    bot.set_my_name.assert_called_once_with("OzanCulture")
    commands = [c.command for c in bot.set_my_commands.call_args.args[0]]
    assert "culturemusic" in commands and "dinle" not in commands
    assert not app.db.bot_runtime.find_one({"_id": "poll"})


def test_actual_telegram_serialization(app, monkeypatch):
    import telebot

    calls = []

    def request(token, method_name, **kw):
        calls.append((method_name, kw))
        if method_name == "setMyProfilePhoto":
            assert "attach://" in kw["params"]["photo"]
            assert next(iter(kw["files"].values())).read(2) == b"\xff\xd8"
        return True

    monkeypatch.setattr(telebot.apihelper, "_make_request", request)
    sync_profile(telebot.TeleBot("1:dummy", threaded=False), app.db)
    assert [k for k, _ in calls] == [
        "setMyName",
        "setMyCommands",
        "setMyProfilePhoto",
    ]


@pytest.mark.skipif(
    not os.getenv("TEST_MONGO_URI"), reason="integration tests need local sockets"
)
def test_health(monkeypatch, app):
    import health

    monkeypatch.setattr(health, "_last_poll", None)
    server = serve(0)
    try:
        for method in ("GET", "HEAD"):
            value = "on" if method == "GET" else "off"
            app.handlers.music.click(10, f"music:{value}", 10)
            assert app.handlers.music.automatic() == (value == "on")
            with urlopen(
                Request(f"http://127.0.0.1:{server.server_port}/health", method=method),
                timeout=2,
            ) as resp:
                assert resp.status == 200
                expected = "waiting" if method == "GET" else "recent"
                assert resp.headers["X-Culture-Poll"] == expected
                assert resp.headers["X-Culture-Auto"] == value
                health.record_poll()
                assert resp.read() == (b"OK" if method == "GET" else b"")
    finally:
        server.shutdown()
        server.server_close()


def test_new_commands_and_old_buttons(app):
    assert {
        "culture",
        "cultureme",
        "culturetop",
        "culturestop",
        "culturehelp",
        "cultureglobal",
    } <= set(COMMANDS)
    assert "cultureday" not in COMMANDS
    assert all("medeniyyet" not in c for c in COMMANDS)
    h = app.handlers.handle
    h(update("/culturehelp"))
    assert "30 saniyə" in app.bot.messages[-1][1]
    assert "/culture" in app.bot.messages[-1][1]
    assert "bonus" not in app.bot.messages[-1][1].lower()
    h(update("/medeniyyet"))
    assert app.bot.messages[-1][2]
    h(update(cb="cmd:medeniyyetxal"))
    assert "Qrupun liderləri" in app.bot.messages[-1][1]
    h(update("/cultureme"))
    assert "Statistikam" in app.bot.pictures[-1][2]
    h(update("/cultureglobal"))
    assert "Ümumi liderlər" in app.bot.messages[-1][1]


def test_join_leave_count_and_authority(app):
    send = app.handlers.handle
    send(update("/culture", uid=5))
    send(update(cb="go:5:book", uid=5))
    g = app.state()
    assert g["phase"] == "lobby" and g["members"] == {}
    assert not app.bot.pictures
    keyboard = app.bot.messages[-1][2].to_dict()["inline_keyboard"]
    join = f"lobby:{g['sid']}:join"
    play = f"lobby:{g['sid']}:play"
    assert keyboard == [
        [
            {"text": "Qoşul", "callback_data": join},
            {"text": "Başlat", "callback_data": play},
        ]
    ]
    assert "san." not in app.bot.messages[-1][1]
    assert len(join.encode()) <= 64 and "İştirakçılar · 0" in app.bot.messages[-1][1]
    assert "Şəbnəm" not in app.bot.messages[-1][1]
    new = update(cb=join, uid=7)
    new.callback_query.from_user.first_name = "Günel <&>"
    send(new)
    assert not app.bot.pictures and len(app.bot.edits) == 1
    kind, chat, mid, caption, buttons = app.bot.edits[-1]
    assert (kind, chat, mid) == ("text", -1, g["invite_id"])
    assert "01  Günel &lt;&amp;&gt;" in caption
    assert buttons.to_dict()["inline_keyboard"] == keyboard
    send(update(cb=join, uid=7))
    assert "Artıq" in app.bot.answers[-1]
    assert len(app.bot.edits) == 1
    assert "culturelist" not in COMMANDS
    send(update("/culture", uid=8))
    moved = app.state()
    assert moved["invite_id"] != g["invite_id"] and moved["sid"] == g["sid"]
    assert moved["host"] == g["host"] and moved["members"] == {"7": "Günel <&>"}
    assert (-1, g["invite_id"]) in app.bot.deleted
    assert "İştirakçılar · 1" in app.bot.messages[-1][1]
    assert "Günel &lt;&amp;&gt;" in app.bot.messages[-1][1]
    assert app.bot.messages[-1][2].to_dict()["inline_keyboard"] == keyboard
    send(update("/cultureleave", uid=7))
    assert not app.state()["members"]
    app.clock.advance(2)
    app.game.tick(-1)
    assert "Günel" not in app.bot.edits[-1][3]
    assert "due" not in app.state()
    send(update(cb=join, uid=7))
    send(update(cb=play, uid=6))
    assert app.state()["phase"] == "question"
    assert set(app.state()["members"]) == {"7"}
    assert app.bot.edits[-1][-1] is None
    send(update(cb=join, uid=6))
    assert "6" not in app.state()["members"]
    send(update("/culturestop", uid=6))
    assert app.state()["phase"] == "question"
    send(update("/culturestop", uid=5))
    send(update(cb="go:7:book", mid=77, uid=7))
    send(update(cb=join, uid=5))
    assert not app.state()["members"]
    send(update(cb=f"lobby:{app.state()['sid']}:join", uid=7))
    assert set(app.state()["members"]) == {"7"}
    send(update("/culturestart@ozanculture_bot", uid=8))
    assert app.state()["phase"] == "question"


def test_text_invite_and_coalesced_edits(app, monkeypatch):
    app.bot.fail = True
    app.game.start(-1, 1, ["book"], "X")
    g = app.state()
    assert not g["invite_photo"]
    keyboard = app.bot.messages[-1][2].to_dict()["inline_keyboard"]
    assert [button["text"] for button in keyboard[0]] == ["Qoşul", "Başlat"]
    for uid in (1, 2, 3, 4, 5):
        app.handlers.handle(update(cb=keyboard[0][0]["callback_data"], uid=uid))
    assert len(app.bot.edits) == 1
    app.clock.advance(2)
    monkeypatch.setattr("scheduler.time", app.clock)
    queue = Dispatcher()
    try:
        sched = Scheduler(app.game, app.culture, queue, "test")
        sched.once()
        assert sched.pending[-1].result()
    finally:
        queue.close()
    assert len(app.bot.edits) == 2
    kind, chat, mid, body, buttons = app.bot.edits[-1]
    assert (kind, chat, mid) == ("text", -1, g["invite_id"])
    assert "İştirakçılar · 5" in body and "05  Şəbnəm" in body
    assert buttons.to_dict()["inline_keyboard"] == keyboard
    assert "due" not in app.state()
    assert "invite_refresh" not in app.state()


def test_long_roster_and_privacy(app):
    app.game.start(-1, 1, ["film"])
    g = app.state()
    g["members"] = {str(i): "👩" * 40 for i in range(1, 80)}
    g["members"]["80"] = "Son & <ad>"
    caption, _ = app.io.invitation(g)
    assert len(caption.encode("utf-16-le")) // 2 <= 1024
    assert "/culturelist" not in caption and "Son &amp; &lt;ad&gt;" in caption
    text, _ = app.io.invitation(g, max_units=4096)
    assert len(text.encode("utf-16-le")) // 2 <= 4096 and len(text) > len(caption)
    assert "İştirakçılar · 80" in text
    app.handlers.handle(update("/privacy", chat=42))
    assert "IP ünvanını bota göndərmir" in app.bot.messages[-1][1]


def test_transient_lobby_edit_failure_keeps_registration(app, monkeypatch):
    app.game.start(-1, 1, ["film"])
    g = app.state()
    with monkeypatch.context() as m:
        m.setattr(app.bot, "edit_message_text", Mock(side_effect=OSError()))
        app.handlers.handle(update(cb=f"lobby:{g['sid']}:join", uid=2))
    assert "2" in app.state()["members"] and "Qoşuldunuz" in app.bot.answers[-1]
    app.clock.advance(3)
    app.game.tick(-1)
    assert "01  Şəbnəm" in app.bot.edits[-1][3]
    assert "due" not in app.state()


def test_private_route_and_stale_reply(app):
    h = app.handlers.handle
    for c in (-1, -2):
        h(update(cb="mode:1:classic", chat=c))
        h(update(cb="go:1:book", chat=c))
        h(update(cb=f"lobby:{app.state(c)['sid']}:join", chat=c))
    for c in (-1, -2):
        h(update("/culturestart", chat=c))
    keyboard = app.bot.messages[-2][2].to_dict()["inline_keyboard"]
    url = keyboard[0][0]["url"]
    payload = url.split("?start=")[-1]
    assert payload == f"q_{app.state()['sid']}_0"
    h(update("/start " + payload, uid=3, chat=3))
    assert "qoşulmamısınız" in app.bot.messages[-1][1]
    h(update("/start " + payload, chat=1))
    prompt_id = app.bot.seq
    assert app.bot.messages[-1][2].to_dict()["force_reply"]
    msg = update(primary(app.state()["questions"][0]), chat=1)
    msg.message.reply_to_message = update(chat=1, mid=prompt_id).message
    h(msg)
    assert list(app.state()["awards"]) == ["main:1"]
    assert not app.state(-2).get("pending")
    assert app.db.cultural_scores.count_documents({"award": "main"}) == 1
    app.clock.advance(30)
    app.game.tick(-1)
    app.clock.advance(5)
    app.game.tick(-1)
    msg.message.text = primary(app.state()["questions"][1])
    h(msg)
    assert app.state()["pending"] == {}
    assert "vaxtı bitib" in app.bot.messages[-1][1]


def test_only_fact_command_and_button(app):
    h = app.handlers.handle
    h(update("/cultureday"))
    assert not app.bot.pictures and not app.bot.messages
    h(update("/start"))
    buttons = app.bot.messages[-1][2].to_json()
    assert "cmd:fakt" in buttons and "cultureday" not in buttons
    h(update(cb="cmd:cultureday"))
    assert "Günün faktı" in app.bot.pictures[-1][2]
    for _ in range(2):
        h(update("/fakt"))
        assert "Günün faktı" in app.bot.pictures[-1][2]
    assert app.bot.pictures[0][2] != app.bot.pictures[1][2]


def test_old_signup_recovers_with_manual_start(app):
    app.game.start(-1, 1, ["film"])
    app.db.cultural_games.update_one(
        {"_id": -1}, {"$set": {"due": app.clock() + 30, "members": {"1": "Şəbnəm"}}}
    )
    app.clock.advance(3600)
    app.game.recover()
    assert app.state()["phase"] == "lobby" and "due" not in app.state()
    _, _, _, text, keyboard = app.bot.edits[-1]
    assert "Qeydiyyat açıqdır" in text
    play = keyboard.to_dict()["inline_keyboard"][0][1]["callback_data"]
    app.handlers.handle(update(cb=play, uid=10))
    assert app.state()["phase"] == "question"
    app.handlers.handle(update(cb=play, uid=10))
    assert app.state()["index"] == 0 and len(app.bot.messages) == 2


def test_organizer_can_host_without_playing(app):
    send = app.handlers.handle
    send(update(cb="mode:1:classic"))
    send(update(cb="go:1:book"))
    sid = app.state()["sid"]
    send(update(cb=f"lobby:{sid}:play"))
    assert "ən azı bir nəfər" in app.bot.answers[-1]
    send(update("/culturestart", uid=10))
    assert "ən azı bir nəfər" in app.bot.messages[-1][1]
    app.game.recover()
    assert app.state()["phase"] == "lobby" and app.state()["members"] == {}
    send(update(cb=f"lobby:{sid}:join", uid=2))
    app.game.recover()
    send(update("/culturestart"))
    assert app.state()["phase"] == "question"
    assert set(app.state()["members"]) == {"2"}
    answer = primary(app.state()["questions"][0])
    send(update(answer, uid=1, mid=204))
    assert not app.state()["players"] and not app.state().get("pending")
    send(update(answer, uid=2, mid=205))
    assert app.state()["phase"] == "pause"
    assert set(app.state()["awards"]) == {"main:2"}
    assert not app.db.cultural_scores.find_one({"user": 1})
    send(update("/culturestop"))
    assert app.state()["phase"] == "stopped"


def test_organizer_can_leave_roster_without_losing_control(app):
    send = app.handlers.handle
    send(update(cb="go:1:film"))
    sid = app.state()["sid"]
    send(update(cb=f"lobby:{sid}:join"))
    assert app.state()["members"] == {"1": "Şəbnəm"}
    send(update("/cultureleave"))
    assert app.state()["members"] == {} and app.state()["host"] == 1
    send(update(cb=f"lobby:{sid}:join", uid=2))
    send(update(cb=f"lobby:{sid}:play"))
    assert app.state()["phase"] == "question"
    assert set(app.state()["members"]) == {"2"}


def test_classic_progresses_when_all_registered_players_attempt(app):
    send = app.handlers.handle
    send(update(cb="mode:1:classic"))
    send(update(cb="go:1:book"))
    sid = app.state()["sid"]
    for uid in (1, 2):
        send(update(cb=f"lobby:{sid}:join", uid=uid))
    send(update(cb=f"lobby:{sid}:play"))
    g = app.state()
    wrong = "Bu, düzgün cavab deyil"
    send(update(wrong, uid=3, mid=g["last_id"] + 1))
    send(update("...", uid=2, mid=g["last_id"] + 2))
    assert app.state()["players"] == {}
    send(update(wrong, uid=1, mid=g["last_id"] + 3))
    send(update(wrong, uid=1, mid=g["last_id"] + 4))
    assert app.state()["phase"] == "question"
    send(update(wrong, uid=2, mid=g["last_id"] + 5))
    assert app.state()["phase"] == "pause"
    assert app.state()["awards"] == {}
    assert primary(g["questions"][0]) in app.bot.messages[-1][1]


def test_classic_first_correct_does_not_cut_other_players_time(app):
    send = app.handlers.handle
    send(update(cb="mode:1:classic"))
    send(update(cb="go:1:book"))
    sid = app.state()["sid"]
    for uid in (1, 2):
        send(update(cb=f"lobby:{sid}:join", uid=uid))
    send(update(cb=f"lobby:{sid}:play"))
    g = app.state()
    answer = primary(g["questions"][0])
    send(update(answer, uid=1, mid=g["last_id"] + 1))
    app.clock.advance(5)
    app.game.recover()
    assert app.state()["deadline"] == g["deadline"]
    send(update(answer, uid=2, mid=g["last_id"] + 2))
    assert app.state()["phase"] == "pause"
    assert set(app.state()["awards"]) == {"main:1", "main:2"}


def test_group_settings_panel_admin_close(app, monkeypatch):
    h = app.handlers.handle
    h(update("/ayarlar", uid=2))
    assert not app.bot.messages[-1][2]
    h(update("/ayarlar", uid=10))
    mid = app.bot.seq
    rows = app.bot.messages[-1][2].to_dict()["inline_keyboard"]
    assert rows[-1][0]["callback_data"] == "set:close"
    h(update(cb="set:5", uid=2, mid=mid))
    assert not app.db.group_settings.find_one({"_id":-1})
    h(update(cb="set:close", uid=2, mid=mid))
    assert not app.bot.deleted
    h(update(cb="set:close", uid=10, mid=mid+1))
    assert not app.bot.deleted
    h(update(cb="set:close", uid=10, mid=mid))
    assert app.bot.deleted == [(-1,mid)]
    assert not app.db.bot_runtime.find_one({"_id":f"settings_panel:-1:{mid}"})
    h(update("/ayarlar", uid=10))
    mid = app.bot.seq
    def fail(*args, **kw):
        raise OSError("cannot delete")
    monkeypatch.setattr(app.bot,"delete_message",fail)
    h(update(cb="set:close", uid=10, mid=mid))
    assert app.bot.edits[-1] == ("text",-1,mid,"Panel bağlandı.",None)

def test_lobby_repost_failure_and_old_panel_fallback(app, monkeypatch):
    h = app.handlers.handle
    h(update("/culture",uid=1))
    h(update(cb="go:1:history",uid=2))
    old = app.state()
    h(update(cb=f"lobby:{old['sid']}:join",uid=4))
    previous = app.state()
    with monkeypatch.context() as m:
        m.setattr(app.io, "invite", lambda *_: None)
        h(update("/culture",uid=5))
    assert app.state() == previous
    assert not app.bot.deleted
    assert "əvvəlki paneldə" in app.bot.messages[-1][1]
    with monkeypatch.context() as m:
        m.setattr(app.bot, "delete_message", Mock(side_effect=OSError("old message")))
        h(update("/culture",uid=5))
    new = app.state()
    assert new["sid"] == previous["sid"] and new["members"] == previous["members"]
    assert new["invite_id"] != previous["invite_id"]
    assert app.bot.edits[-1] == ("text",-1,old["invite_id"],
                               "Qoşulma paneli yeniləndi. Yeni panel aşağıdadır.",None)
    h(update(cb=f"lobby:{new['sid']}:play",uid=5,mid=new["invite_id"]))
    assert app.state()["phase"] == "question"
    before = app.state()
    h(update("/culture",uid=6))
    assert app.state() == before
    assert "artıq oyun gedir" in app.bot.messages[-1][1]
