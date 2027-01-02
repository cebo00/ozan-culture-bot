import subprocess
from threading import Event
from time import time
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
from imageio_ffmpeg import get_ffmpeg_exe
from telebot import types

from bot import poll
from culture.clips import CHANNEL_ID, MAX_BYTES, InvalidSong, excerpt, metadata
from culture.music import DENIED, Music
from games.cultural_game.handlers import menu
from games.cultural_game.models import Player

URL = "https://t.me/mahnlar_77/1592"


def post(mid=1592, channel=CHANNEL_ID, title="Sarı gəlin", file="unique", size=350_000):
    return types.Update.de_json(
        {
            "update_id": mid,
            "channel_post": {
                "chat": {"id": channel, "type": "channel", "title": "Mahnılar"},
                "date": int(time()),
                "message_id": mid,
                "audio": {
                    "file_id": "original",
                    "file_unique_id": file,
                    "duration": 29,
                    "file_size": size,
                    "mime_type": "audio/mpeg",
                    "title": title,
                    "performer": "İfaçı <A>",
                    "file_name": "source.mp3",
                },
            },
        }
    )


def private(text="", uid=10, button=None, chat=None):
    user = {"id": uid, "first_name": "A", "is_bot": False}
    msg = {
        "chat": {"id": chat or uid, "type": "private" if not chat else "supergroup"},
        "date": int(time()),
        "message_id": 18,
        "text": text or "panel",
        "from": user,
    }
    update = (
        {
            "callback_query": {
                "message": msg,
                "from": user,
                "id": "abc",
                "data": button,
                "chat_instance": "1",
            }
        }
        if button
        else {"message": msg}
    )
    return types.Update.de_json({"update_id": 25, **update})


@pytest.fixture(scope="module")
def sample():
    # A generated test tone, with an intentionally revealing title.
    return subprocess.check_output(
        [
            get_ffmpeg_exe(),
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=29",
            "-metadata",
            "title=SECRET_TITLE",
            "-metadata",
            "artist=ARTIST",
            "-c:a",
            "libmp3lame",
            "-f",
            "mp3",
            "pipe:1",
        ]
    )


@pytest.fixture
def audio(app, sample):
    app.bot.forward_message = Mock(return_value=post().channel_post)
    app.bot.get_file = Mock(
        return_value=NS(file_path="music/a.mp3", file_size=len(sample))
    )
    app.bot.download_file = Mock(return_value=sample)
    calls = []

    def send(chat, file, **kw):
        calls.append((chat, file if isinstance(file, str) else file.read(), kw))
        return NS(message_id=200, audio=NS(file_id="clip_id"))

    app.bot.send_audio = send
    return calls


def test_real_clip_sanitized_and_bounded(sample):
    assert b"SECRET_TITLE" in sample
    data = excerpt(sample, 29)
    assert not any(tag in data for tag in [b"SECRET_TITLE", b"ARTIST", b"ID3"])
    pcm = subprocess.check_output(
        [
            get_ffmpeg_exe(),
            "-v",
            "error",
            "-f",
            "mp3",
            "-i",
            "pipe:0",
            "-ar",
            "8000",
            "-ac",
            "1",
            "-f",
            "s16le",
            "pipe:1",
        ],
        input=data,
    )
    assert 19.95 < len(pcm) / 16000 < 20.1
    with pytest.raises(InvalidSong):
        excerpt(b"not an mp3", 42)


def test_admin_link_and_audio_round(app, audio):
    m = app.handlers.music
    handle = app.handlers.handle
    assert "go:1:listen" not in menu(app.db, 1).to_json()
    handle(private("/start music_1592"))
    kb = app.bot.messages[-1][2].to_dict()["inline_keyboard"]
    assert kb[0][0]["callback_data"] == "music:add:1592"
    assert not app.bot.forward_message.called
    handle(private(button=kb[0][0]["callback_data"]))
    assert not m.automatic()
    # A restart between accepting a job and fetching the message is safe.
    assert Music(app.db, app.io).once()
    app.bot.forward_message.assert_called_once_with(
        10, CHANNEL_ID, 1592, disable_notification=True
    )
    assert audio[0][0] == 10 and isinstance(audio[0][1], bytes)
    keys = [b for row in menu(app.db, 1).to_dict()["inline_keyboard"] for b in row]
    assert [b["text"] for b in keys if b["callback_data"] == "go:1:music"] == [
        "🎼 Musiqi · 1 mahnı"
    ]
    assert all(b["callback_data"] != "go:1:listen" for b in keys)
    handle(private(button="music:add:1592"))
    assert not m.once()
    assert app.bot.download_file.call_count == 1
    handle(private(button="go:10:listen", chat=-1))
    assert app.state()["listen"] and len(app.state()["questions"]) == 1
    app.game.lobby(-1, None, Player(10, "A"), "join")
    app.game.lobby(-1, None, Player(10, "A"), "play")
    chat, file, opts = audio[-1]
    assert (chat, file) == (-1, "clip_id")
    assert opts["title"] == "Dinlə və tap" and opts["performer"] == "OzanCulture"
    assert "Sarı gəlin" not in str(opts) and URL not in opts["reply_markup"].to_json()
    assert app.state()["deadline"] - app.state()["started"] == 30
    app.game.answer(-1, Player(10, "A"), "sari gelin")
    assert app.state()["awards"]["main:10"]["points"] == 15
    assert "Sarı gəlin" in app.bot.pictures[-1][2]
    assert "&lt;A&gt;" not in app.bot.pictures[-1][2]
    assert app.bot.photo_keys[-1].to_dict()["inline_keyboard"][0][0]["url"] == URL
    assert app.bot.download_file.call_count == 1


def test_auto_channel_and_timeout(app, audio):
    handle = app.handlers.handle
    music = app.handlers.music
    handle(post())
    assert not music.once()
    handle(private(button="music:on"))
    handle(post(channel=-1000000000001))
    handle(post(size=MAX_BYTES + 1))
    assert not music.once()
    handle(post())
    handle(post())
    assert music.once() and not music.once()
    handle(post(mid=1593))
    assert music.once()
    assert not app.bot.forward_message.called and not audio
    assert app.bot.download_file.call_count == 1
    assert (
        app.db.cultural_questions.count_documents({"audio_post": {"$exists": True}})
        == 1
    )
    app.game.start(-1, 1, ["music"])
    app.game.lobby(-1, None, Player(1, "A"), "join")
    app.game.lobby(-1, None, Player(1, "A"), "play")
    assert audio[0][0] == -1 and isinstance(audio[0][1], bytes)
    app.clock.advance(30)
    app.game.tick(-1)
    assert app.bot.messages[-1][2].to_dict()["inline_keyboard"][0][0]["url"] == URL
    handle(private(button="music:off"))
    handle(post(mid=1594, title="Yaz", file="other"))
    assert not music.once()
    handle(private("/mahnisil 1592", uid=9))
    keys = [b for row in menu(app.db, 1).to_dict()["inline_keyboard"] for b in row]
    assert [b["text"] for b in keys if b["callback_data"] == "go:1:music"] == [
        "🎼 Musiqi · 1 mahnı"
    ]
    assert all(b["callback_data"] != "go:1:listen" for b in keys)
    handle(private("/mahnisil 1592"))
    assert "go:1:listen" not in menu(app.db, 1).to_json()
    assert not app.db.media_cache.find_one({"_id": "audio:1592"})


def test_access_control_and_replay(app, audio):
    h = app.handlers.handle
    h(private(URL, uid=12))
    assert app.bot.messages[-1][1] == DENIED
    h(private(button="music:auto:1592", uid=12))
    assert app.bot.answers[-1] == DENIED
    h(private(button="music:auto:1592", chat=-1))
    h(private("https://t.me/mahnlar_77_bad/1592"))
    assert not app.handlers.music.automatic() and not app.handlers.music.once()
    h(private(URL))
    h(private(button="music:auto:1592"))
    assert app.handlers.music.automatic()
    app.bot.get_chat_member = Mock(return_value=NS(status="left"))
    app.handlers.music.once()
    assert not audio and not app.bot.forward_message.called
    assert app.db.music_imports.find_one()["state"] == "failed"


def test_missing_metadata_and_manual_correction(app, audio):
    app.bot.forward_message.return_value = post(title=None).channel_post
    h = app.handlers.handle
    h(private(button="music:add:1592"))
    app.handlers.music.once()
    assert "/mahni 1592" in app.bot.messages[-1][1]
    assert not app.bot.download_file.called
    h(private("/mahni 1592 İfaçı — Bahar"))
    app.handlers.music.once()
    assert "Bahar" in audio[-1][2]["caption"]
    assert app.db.music_imports.find_one()["state"] == "done"


def test_protected_document_and_title():
    m = post().channel_post
    m.has_protected_content = True
    with pytest.raises(InvalidSong):
        metadata(m)
    m.has_protected_content = False
    m.document, m.audio = m.audio, None
    m.document.title = None
    m.document.performer = None
    m.document.file_name = "Müğənni - Mahnı @channel.mp3"
    assert metadata(m)["title"] == "Mahnı" and metadata(m)["artist"] == "Müğənni"


def test_polling_accepts_channel_posts(app):
    stop = Event()
    bot = Mock()
    bot.get_me.return_value = NS(username="ozanculture_bot")
    app.handlers.music.click(10, "music:on", 12)

    def updates(**kw):
        assert "channel_post" in kw["allowed_updates"]
        stop.set()
        return [post()]

    bot.get_updates.side_effect = updates
    poll(bot, app.db, app.cfg, stop)
    assert app.db.music_imports.find_one({"_id": 1592})["state"] == "queued"
    bot.send_message.assert_not_called()


def test_bot_api_audio_payload(app, sample, monkeypatch):
    import telebot

    from culture.transport import Telegram

    store = app.db.media_cache
    store.insert_one({"_id": "audio:1592", "clip": excerpt(sample, 29)})
    calls = []

    def request(token, method_name, **params):
        assert method_name == "sendAudio"
        args = params["params"]
        assert args["title"] == "Dinlə və tap" and args["performer"] == "OzanCulture"
        if not calls:
            uploaded = params["files"]["audio"]
            assert uploaded.name == "OzanCulture.mp3"
            assert b"SECRET_TITLE" not in uploaded.read()
        else:
            assert args["audio"] == "cache-id" and not params.get("files")
        calls.append(args["chat_id"])
        return {
            "date": int(time()),
            "message_id": 19,
            "chat": {"id": args["chat_id"], "type": "supergroup"},
            "audio": {"duration": 20, "file_id": "cache-id", "file_unique_id": "a1"},
        }

    monkeypatch.setattr(telebot.apihelper, "_make_request", request)
    io = Telegram(telebot.TeleBot("1:dummy", threaded=False), app.db)
    for chat in [-1, -2]:
        assert io.audio(chat, 1592, "Dinlə").audio.file_id == "cache-id"
    assert calls == [-1, -2]


def test_malformed_download_does_not_create_question(app, audio):
    m = app.handlers.music
    app.bot.download_file.return_value = b"invalid"
    m.enqueue(1592, uid=10)
    assert m.once()
    assert not audio and app.db.music_imports.find_one()["state"] == "failed"
    assert not app.db.cultural_questions.find_one({"audio_post": 1592})
    assert not app.db.media_cache.find_one({"_id": "audio:1592"})
    m.private(10, "/musiqi")
    assert "1592" in app.bot.messages[-1][1]


def test_expired_worker_claim_recovers_once(app, audio):
    m = app.handlers.music
    m.enqueue(1592, song=metadata(post().channel_post))
    app.db.music_imports.update_one(
        {"_id": 1592}, {"$set": {"state": "running", "due": time() + 45}}
    )
    assert not m.once()
    app.db.music_imports.update_one({"_id": 1592}, {"$set": {"due": time() - 1}})
    assert m.once() and not m.once()
    assert app.db.cultural_questions.count_documents({"audio_post": 1592}) == 1
    assert not audio


def forwarded(uid, mid, title, unique):
    m = post(mid=mid, title=title, file=unique).channel_post
    m.chat.id, m.chat.type = uid, "private"
    m.message_id = 9000 + mid
    return m


def test_archive_100_real_jobs_resume_and_dedup(app, audio, monkeypatch):
    from culture.archive import ARCHIVE, counts

    monkeypatch.setattr("culture.archive.TARGET", 100)
    # Mock Telegram I/O, but use real database queries and the MP3 pipeline.
    m = app.handlers.music
    app.bot.delete_message = Mock(return_value=True)
    m.enqueue(1592, song=metadata(post().channel_post))
    assert m.once()
    m.archive.initial(10)
    assert m.archive.step(10) == 0  # 1592 is already done. It doesn't count.
    app.db.music_imports.insert_one({"_id": 1588, "state": "removed"})

    def get(target, source, mid, disable_notification):
        assert target == 10 and source == CHANNEL_ID and disable_notification
        f = "unique" if mid == 1591 else str(mid)
        title = "Mahnı 1590" if mid == 1589 else f"Mahnı {mid}"
        ret = forwarded(target, mid, title, f)
        if mid == 1587:
            ret.audio = None
        return ret

    app.bot.forward_message.side_effect = get
    # Avoid encoding an identical test tone a hundred times.
    clip = app.db.media_cache.find_one({"_id": "audio:1592"})["clip"]
    monkeypatch.setattr("culture.music.excerpt", lambda *_: clip)
    for n in range(110):
        if n == 40:
            m = Music(app.db, app.io)
            m.archive.initial(10)
        app.db.bot_runtime.update_one({"_id": ARCHIVE}, {"$set": {"due": 0}})
        m.archive.step(10)
        m.once()
        if app.db.bot_runtime.find_one({"_id": ARCHIVE})["state"] == "done":
            break
    assert counts(app.db) == (101, 100)
    assert app.db.bot_runtime.find_one({"_id": ARCHIVE})["state"] == "done"
    assert any("101 mahnı" in b.text for row in menu(app.db, 10).keyboard for b in row)
    assert app.bot.forward_message.call_count == 103
    assert app.bot.delete_message.call_count == 103
    assert all(
        c.args[0] == 10 and c.args[1] > 9000
        for c in app.bot.delete_message.call_args_list
    )
    assert not audio and not app.bot.messages
    assert not app.db.cultural_questions.find_one({"audio_post": 1588})


def test_admin_archive_consent_pause_and_cleanup(app, audio):
    from culture.archive import ARCHIVE

    m = app.handlers.music
    h = app.handlers.handle
    h(private("/start music100"))
    assert "səssiz" in app.bot.messages[-1][1]
    h(private(button="music:archive:1000", uid=12))
    h(private(button="music:archive:1000", chat=-1))
    assert not app.db.bot_runtime.find_one({"_id": ARCHIVE})
    h(private(button="music:archive:1000"))
    app.bot.forward_message.return_value = forwarded(10, 1592, "Sarı gəlin", "file")
    app.bot.delete_message = Mock(return_value=True)
    m.archive.step(500)
    assert m.once()
    app.bot.delete_message.assert_called_once_with(10, 10592)
    h(private(button="music:pause"))
    assert "uid" not in app.db.bot_runtime.find_one({"_id": ARCHIVE})
    m.archive.step(500)
    assert app.bot.forward_message.call_count == 1
    h(private(button="music:archive:1000"))
    app.bot.delete_message.return_value = False
    m.archive.step(500)
    assert app.db.bot_runtime.find_one({"_id": ARCHIVE})["state"] == "paused"


def test_self_forward_refusal_does_not_contact_admin(app, audio):
    from telebot.apihelper import ApiTelegramException

    from culture.archive import ARCHIVE

    m = app.handlers.music
    app.bot.get_chat_member = Mock(return_value=NS(status="administrator"))
    app.db.music_imports.insert_one({"_id": 1592, "state": "failed"})
    m.archive.initial(777)
    app.bot.forward_message.side_effect = ApiTelegramException(
        "forwardMessage", None, {"error_code": 403, "description": "Forbidden"}
    )
    m.archive.step(777)
    m.archive.initial(777)
    m.archive.step(777)
    app.bot.forward_message.assert_called_once_with(
        777, CHANNEL_ID, 1592, disable_notification=True
    )
    assert app.db.bot_runtime.find_one({"_id": ARCHIVE})["state"] == "admin_required"
    assert not app.bot.messages and not audio


def test_no_title_can_use_meaningful_filename():
    m = post(title=None).channel_post
    m.audio.file_name = "Sarı_gəlin.mp3"
    assert metadata(m)["title"] == "Sarı gəlin"
    m.audio.file_name = "audio_2026_12_19.mp3"
    assert not metadata(m)["title"]


def test_audio_shortcut_admin_preview_and_empty_state(app, audio):
    from culture.archive import intake_state

    h = app.handlers.handle
    h(private("/dinle", chat=-101))
    assert "Hələ" in app.bot.messages[-1][1]
    m = app.handlers.music
    assert intake_state(m.jobs) == "empty"
    m.enqueue(1592, song=metadata(post(title=None).channel_post))
    assert intake_state(m.jobs) == "pending"
    m.once()
    assert intake_state(m.jobs) == "metadata"
    m.jobs.update_one({"_id": 1592}, {"$set": {"error": "private information"}})
    assert intake_state(m.jobs) == "processing_error"
    m.enqueue(1592, song=metadata(post().channel_post), retry_failed=True)
    m.once()
    h(private(button="music:preview", uid=90))
    assert app.bot.answers[-1] == DENIED and not audio
    h(private(button="music:preview"))
    assert len(audio) == 1 and audio[0][0] == 10
    h(private("/dinle"))
    assert "1 mahnı" in app.bot.messages[-1][1]
    h(private("/dinle", chat=-1))
    kb = app.bot.messages[-1][2].to_dict()["inline_keyboard"]
    h(private(button=kb[0][0]["callback_data"], chat=-1))
    assert app.state()["listen"] and app.state()["phase"] == "lobby"


@pytest.mark.parametrize(
    ("suffix", "codec", "mime"),
    [
        ("m4a", "aac", "audio/mp4"),
        ("ogg", "libopus", "audio/ogg"),
        ("flac", "flac", "audio/flac"),
        ("aac", "aac", "audio/aac"),
        ("wav", "pcm_s16le", "audio/wav"),
        ("webm", "libopus", "audio/webm"),
    ],
)
def test_channel_converts_other_formats_to_anonymous_mp3(tmp_path, suffix, codec, mime):
    path = tmp_path / f"recording.{suffix}"
    subprocess.run(
        [
            get_ffmpeg_exe(),
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=24",
            "-metadata",
            "title=SECRET_TITLE",
            "-c:a",
            codec,
            str(path),
        ],
        check=True,
    )
    m = post(title=None).channel_post
    m.audio.file_name = f"Aşıq — Bahar.{suffix}"
    m.audio.mime_type = mime
    assert metadata(m)["title"] == "Bahar"
    data = excerpt(path.read_bytes(), 24)
    assert len(data) >= 239500 and b"SECRET_TITLE" not in data
    assert data[:2] in (b"\xff\xfb", b"\xff\xfa")


def test_non_audio_and_playlist_rejected():
    m = post(title=None).channel_post
    m.document, m.audio = m.audio, None
    m.document.mime_type = "text/html"
    m.document.file_name = "song.html"
    with pytest.raises(InvalidSong):
        metadata(m)
    with pytest.raises(InvalidSong):
        excerpt(b"#EXTM3U\n#EXTINF:30,Test\nfile:///not-a-song.mp3\n", 30)


def seed_tracks(app, posts):
    for mid in posts:
        app.db.cultural_questions.insert_one(
            {
                "_id": f"song_{mid}",
                "category": "music",
                "audio_post": mid,
                "enabled": True,
            }
        )
        app.db.music_imports.insert_one({"_id": mid, "state": "done"})


def test_culturemusic_forwards_original_once_per_command(app, audio):
    seed_tracks(app, [1592, 1591, 1590])
    handle = app.handlers.handle
    handle(private("/culturemusic@another_bot"))
    app.bot.forward_message.assert_not_called()
    for _ in range(3):
        handle(private("/culturemusic@ozanculture_bot", chat=-23, uid=35))
    handle(private("/culturemusic", uid=35))
    calls = [c.args for c in app.bot.forward_message.call_args_list]
    assert len(calls) == 4
    assert set(calls[:3]) == {(-23, CHANNEL_ID, i) for i in [1592, 1591, 1590]}
    assert calls[-1][:2] == (35, CHANNEL_ID)
    assert not app.bot.messages and not audio
    app.bot.download_file.assert_not_called()
    assert not app.db.cultural_games.find_one({})
    assert not app.db.cultural_scores.find_one({})


def test_culturemusic_filters_removed_pending_and_current_answer(app, audio):
    h = app.handlers.handle
    h(private("/culturemusic"))
    assert "Arxivdə" in app.bot.messages[-1][1]
    seed_tracks(app, [1592, 1591, 1590, 1589])
    app.db.cultural_questions.update_one(
        {"audio_post": 1591}, {"$set": {"enabled": False}}
    )
    app.db.music_imports.update_one({"_id": 1590}, {"$set": {"state": "removed"}})
    app.db.music_imports.update_one({"_id": 1589}, {"$set": {"state": "queued"}})
    game = {
        "_id": -11,
        "phase": "question",
        "index": 1,
        "questions": [{"category": "film"}, {"audio_post": 1592}],
    }
    app.db.cultural_games.insert_one(game)
    h(private("/culturemusic", chat=-11))
    app.bot.forward_message.assert_not_called()
    seed_tracks(app, [1588])
    h(private("/culturemusic", chat=-11))
    app.bot.forward_message.assert_called_once_with(-11, CHANNEL_ID, 1588)
    assert app.state(-11) == game


def test_culturemusic_deleted_post_and_uncertain_network_delivery(app, audio):
    from telebot.apihelper import ApiTelegramException

    seed_tracks(app, [1590, 1591, 1592])
    app.bot.forward_message.side_effect = [
        ApiTelegramException(
            "forwardMessage",
            None,
            {
                "error_code": 400,
                "description": "Bad Request: message to forward not found",
            },
        ),
        post().channel_post,
        OSError("offline"),
    ]
    app.handlers.handle(private("/culturemusic"))
    first, second = app.bot.forward_message.call_args_list
    assert first.args[2] != second.args[2]
    assert not app.bot.messages
    app.handlers.handle(private("/culturemusic"))
    assert app.bot.forward_message.call_count == 3
    assert "mümkün olmadı" in app.bot.messages[-1][1]


def test_culturemusic_random_track_telegram_payload(app, monkeypatch):
    import telebot

    seed_tracks(app, [1592])
    calls = []

    def request(token, method_name, **kw):
        calls.append(method_name)
        assert method_name == "forwardMessage"
        args = kw["params"]
        assert int(args["chat_id"]) == 45
        assert int(args["from_chat_id"]) == CHANNEL_ID
        assert int(args["message_id"]) == 1592
        return {
            "message_id": 20,
            "date": int(time()),
            "chat": {"id": 45, "type": "private"},
            "audio": {"file_id": "song", "file_unique_id": "original", "duration": 219},
        }

    monkeypatch.setattr(telebot.apihelper, "_make_request", request)
    music = app.handlers.music
    music.bot = telebot.TeleBot("1:dummy", threaded=False)
    assert music.random_track(45).audio.duration == 219
    assert calls == ["forwardMessage"]


def seed_archive_ready(app, posts):
    items = list(posts)
    app.db.cultural_questions.insert_many(
        [
            {
                "_id": f"song_{i}",
                "audio_post": i,
                "enabled": True,
                "category": "music",
                "answers": {"title": [f"Başlıq {i}"]},
            }
            for i in items
        ]
    )
    app.db.media_cache.insert_many(
        [{"_id": f"audio:{i}", "clip": b"clip", "song_id": str(i)} for i in items]
    )
    app.db.music_imports.insert_many([{"_id": i, "state": "done"} for i in items])


def test_archive_extends_100_only_after_new_private_opt_in(app, audio):
    from culture.archive import ARCHIVE

    m = app.handlers.music
    seed_archive_ready(app, range(1492, 1597))  # 100 older, 5 at or after the reference
    state = app.db.bot_runtime
    state.insert_one({"_id": ARCHIVE, "post": 1326, "state": "done"})
    m.archive.initial(500)
    m.archive.step(500)
    assert state.find_one({"_id": ARCHIVE})["state"] == "admin_required"
    h = app.handlers.handle
    h(private("/start music1000"))
    assert "100/1000" in app.bot.messages[-1][1]
    assert "900 mahnı" in app.bot.messages[-1][1]
    assert "music:archive:1000" in app.bot.messages[-1][2].to_json()
    h(private(button="music:archive"))
    h(private(button="music:archive:1000", uid=12))
    h(private(button="music:archive:1000", chat=-11))
    m.archive.step(500)
    app.bot.forward_message.assert_not_called()
    h(private(button="music:archive:1000"))
    app.bot.forward_message.return_value = forwarded(10, 1326, "Sarı gəlin", "a")
    app.bot.delete_message = Mock(return_value=True)
    m.archive.step(500)
    app.bot.forward_message.assert_called_once_with(
        10, CHANNEL_ID, 1326, disable_notification=True
    )
    assert m.once()
    resumed = Music(app.db, app.io)
    resumed.archive.initial(500)
    row = state.find_one({"_id": ARCHIVE})
    assert (row["state"], row["target"], row["post"], row["gap_start"]) == (
        "running",
        1000,
        1325,
        1327,
    )
    assert not resumed.archive.start(20)
    assert state.find_one({"_id": ARCHIVE})["uid"] == 10


def test_archive_stops_at_1000_despite_late_retry_and_new_posts(app, audio):
    from culture.archive import ARCHIVE, counts

    seed_archive_ready(app, range(593, 1597))
    assert counts(app.db) == (1004, 999)
    m = app.handlers.music
    app.db.bot_runtime.insert_one(
        {"_id": ARCHIVE, "post": 591, "state": "paused", "target": 1000}
    )
    assert m.archive.start(10)
    m.enqueue(592, song=metadata(post(mid=592, file="last").channel_post))
    assert m.archive.step(500) == 3
    assert m.once()
    m.archive.step(500)
    assert counts(app.db) == (1005, 1000)
    row = app.db.bot_runtime.find_one({"_id": ARCHIVE})
    assert row["state"] == "done" and "uid" not in row
    assert "1000 mahnı" in app.bot.messages[-1][1]
    assert not m.archive.start(10)
    app.bot.forward_message.assert_not_called()


def test_archive_recovers_old_format_gaps_then_reports_true_shortfall(app, audio):
    from culture.archive import ARCHIVE

    m = app.handlers.music
    state = app.db.bot_runtime
    state.insert_one(
        {
            "_id": ARCHIVE,
            "post": 0,
            "gap_start": 1589,
            "state": "paused",
            "target": 1000,
        }
    )
    seed_archive_ready(app, [1591])
    app.db.music_imports.insert_one({"_id": 1590, "state": "removed"})
    assert m.archive.start(10)
    m.archive.step(500)
    app.bot.forward_message.return_value = forwarded(10, 1589, "Mahnı", "a")
    app.bot.delete_message = Mock(return_value=True)
    m.archive.step(500)
    app.bot.forward_message.assert_called_once_with(
        10, CHANNEL_ID, 1589, disable_notification=True
    )
    assert m.once()
    state.update_one({"_id": ARCHIVE}, {"$set": {"due": 0}})
    m.archive.step(500)
    assert state.find_one({"_id": ARCHIVE})["state"] == "exhausted"
    assert "2/1000" in app.bot.messages[-1][1]


def test_archive_respects_telegram_backoff_on_admin_lookup(app, audio):
    from telebot.apihelper import ApiTelegramException

    from culture.archive import ARCHIVE

    m = app.handlers.music
    assert m.archive.start(10)
    app.bot.get_chat_member = Mock(
        side_effect=ApiTelegramException(
            "getChatMember",
            None,
            {
                "error_code": 429,
                "description": "Too Many Requests",
                "parameters": {"retry_after": 65},
            },
        )
    )
    m.archive.step(500)
    row = app.db.bot_runtime.find_one({"_id": ARCHIVE})
    assert row["state"] == "running" and row["due"] > time() + 60
    assert row["post"] == 1592
    app.bot.forward_message.assert_not_called()
