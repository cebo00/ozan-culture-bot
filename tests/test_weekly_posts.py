from datetime import datetime
from types import SimpleNamespace

import mongomock
import pytest
from telebot.apihelper import ApiTelegramException

from culture import weekly_posts as w


class Bot:
    def __init__(self):
        self.sent = []
        self.reject = None
        self.permitted = True

    def get_me(self):
        return SimpleNamespace(id=42)

    def get_chat_member(self, chat, uid):
        assert chat == "@ozanlaraz" and uid == 42
        return SimpleNamespace(status="administrator", can_post_messages=self.permitted)

    def send_photo(self, chat, file, **kwargs):
        assert chat == "@ozanlaraz" and file.read() == b"poster"
        if self.reject:
            raise self.reject
        self.sent.append(("photo", kwargs["caption"]))
        return SimpleNamespace(message_id=1)

    def edit_message_caption(self, *, caption, chat_id, message_id, **kwargs):
        assert chat_id == "@ozanlaraz" and message_id == 1
        self.sent.append(("edit", caption))
        return SimpleNamespace(message_id=1)

    def send_message(self, chat, text, **kwargs):
        assert chat == "@ozanlaraz"
        if self.reject:
            raise self.reject
        self.sent.append(("text", text))
        return SimpleNamespace(message_id=2)


def stamp(day, hour=15, minute=0):
    return datetime(2026, 12, day, hour, minute, tzinfo=w.BAKU).timestamp()


@pytest.fixture(autouse=True)
def fake_imdb_rating(monkeypatch):
    monkeypatch.setattr(w, "rating", lambda *_: "8.1")


@pytest.fixture
def setup(monkeypatch):
    monkeypatch.setattr(w, "read_remote", lambda *_: b"poster")
    monkeypatch.setattr(w, "cached_digests", lambda: set())
    monkeypatch.setenv("CULTURE_FILM_POSTS", "1")
    monkeypatch.setenv("CULTURE_TOP3_POSTS", "1")
    db = mongomock.MongoClient().db
    bot = Bot()
    now = [stamp(29)]
    return db, bot, now, w.WeeklyPosts(db, bot, lambda: now[0])


def test_schedule_and_catalog():
    catalog = w.catalog()
    assert len(catalog) == 52
    assert catalog[0]["title"] == "Dead Poets Society" and catalog[1]["title"] == "Parasite"
    assert all(r["expected_title"] == r["title"] and r["expected_year"] == r["year"] for r in catalog)
    assert w.slot(stamp(29, 14, 59)) is None
    assert w.slot(stamp(29)) == ("film", "2026-12-29")
    assert w.slot(stamp(29, 16)) is None
    assert w.slot(stamp(28)) is None
    assert w.slot(stamp(30)) is None


def test_single_post_and_durable_duplicate_prevention(setup):
    db, bot, now, posts = setup
    posts.tick()
    assert [x[0] for x in bot.sent] == ["photo"]
    assert "#film\n\n📊" in bot.sent[0][1]
    assert bot.sent[0][1].endswith("IMDb</a>: 8.1 ⭐")
    assert "Information courtesy" not in bot.sent[0][1] and "Afişa: TMDB" not in bot.sent[0][1]
    assert db.channel_posts.find_one({"_id": "film:2026-12-29"})["state"] == "done"
    w.WeeklyPosts(db, bot, lambda: now[0]).tick()
    assert len(bot.sent) == 1


def test_rate_limit_before_photo_retries_single_post(setup):
    db, bot, now, posts = setup
    bot.reject = ApiTelegramException("sendPhoto", SimpleNamespace(),
                                      {"error_code": 429, "description": "Too Many Requests", "parameters": {"retry_after": 60}})
    posts.tick()
    assert not bot.sent
    event = db.channel_posts.find_one({"_id": "film:2026-12-29"})
    assert event["state"] == "ready"
    assert event["retry_at"] == now[0] + 61
    bot.reject = None
    posts.tick()
    assert not bot.sent
    now[0] += 61
    w.WeeklyPosts(db, bot, lambda: now[0]).tick()
    assert [x[0] for x in bot.sent] == ["photo"]


def test_ambiguous_photo_send_not_retried(setup):
    db, bot, now, posts = setup
    bot.reject = OSError("connection")
    posts.tick()
    assert db.channel_posts.find_one()["state"] == "unknown"
    bot.reject = None
    w.WeeklyPosts(db, bot, lambda: now[0]).tick()
    assert not bot.sent


def test_permission_disabled_and_stale_day(setup, monkeypatch):
    db, bot, now, posts = setup
    bot.permitted = False
    posts.tick()
    assert not bot.sent
    bot.permitted = True
    now[0] = stamp(30)
    posts.tick()
    assert not bot.sent
    now[0] = stamp(29)
    monkeypatch.setenv("CULTURE_FILM_POSTS", "0")
    w.WeeklyPosts(db, bot, lambda: now[0]).tick()
    assert not bot.sent


def test_monday_rankings_never_publish_even_with_legacy_env_enabled(setup):
    db, bot, now, posts = setup
    now[0] = stamp(28)
    for uid, pts in ((1, 10), (2, 20), (3, 30), (4, 5)):
        db.cultural_scores.insert_one({"user": uid, "name": f"Player {uid}", "points": pts,
                                      "at": stamp(27), "award": "main"})
    assert not w.enabled("top3")
    before = list(db.cultural_scores.find())
    posts.tick()
    assert not bot.sent and db.channel_posts.count_documents({}) == 0
    assert list(db.cultural_scores.find()) == before


@pytest.mark.parametrize("state", ["ready", "sending", "done", "unknown"])
def test_old_top3_records_never_deliver_or_replay(setup, state):
    db, bot, now, posts = setup
    now[0] = stamp(28)
    event = {"_id": "top3:2026-12-28", "state": state, "text": "old ranking"}
    db.channel_posts.insert_one(event.copy())
    posts.tick()
    assert not bot.sent
    assert not posts.deliver(event, state, "done", lambda: bot.send_message(w.CHANNEL, event["text"]))
    assert db.channel_posts.find_one() == event
    now[0] = stamp(29)
    posts.tick()
    assert [x[0] for x in bot.sent] == ["photo"]


def test_unsent_photo_not_posted_on_next_day(setup):
    db, bot, now, posts = setup
    bot.reject = ApiTelegramException("sendPhoto", SimpleNamespace(),
                                      {"error_code": 429, "description": "Too Many Requests",
                                       "parameters": {"retry_after": 60}})
    posts.tick()
    assert db.channel_posts.find_one()["state"] == "ready"
    bot.reject = None
    now[0] = stamp(30)
    posts.tick()
    assert not bot.sent



def test_status_reports_only_dates_and_delivery_states(setup):
    from health import _weekly_status
    db, bot, now, posts = setup
    posts.tick()
    assert _weekly_status["film"] == "2026-12-29; done"
    now[0] = stamp(28)
    w.WeeklyPosts(db, bot, lambda: now[0]).tick()
    assert _weekly_status["top3"] == "disabled"


def test_repeat_cycle_prefers_oldest_post(setup):
    db, bot, now, posts = setup
    for n, row in enumerate(reversed(w.catalog())):
        db.channel_posts.insert_one({"_id": f"film:2025-{n:02}", "state": "done", "qid": row["qid"]})
    posts.tick()
    event = db.channel_posts.find_one({"_id": "film:2026-12-29"})
    assert event["qid"] == w.catalog()[-1]["qid"]


def test_preview_is_private_and_does_not_record_or_post(app, monkeypatch):
    from test_telegram import update
    monkeypatch.setattr(w, "time", lambda: stamp(29))
    monkeypatch.setattr(w,"read_remote",lambda *_: b"example-poster")
    app.handlers.handle(update("/filmpreview"))
    assert not app.bot.pictures
    assert app.bot.messages[-1][2]
    before = len(app.bot.messages)
    app.handlers.handle(update("/filmpreview",chat=1))
    assert app.bot.pictures[-1][0] == 1
    assert app.bot.pictures[-1][1] == b"example-poster"
    assert "Dead Poets Society" in app.bot.pictures[-1][2]
    assert "#film" in app.bot.pictures[-1][2]
    assert app.bot.pictures[-1][2].endswith("IMDb</a>: 8.1 ⭐")
    assert len(app.bot.messages) == before
    assert app.db.channel_posts.count_documents({}) == 0



def test_imdb_failure_does_not_send_unrated_photo(setup, monkeypatch):
    db, bot, now, posts = setup
    def fail(*_):
        raise OSError("source offline")
    monkeypatch.setattr(w, "rating", fail)
    posts.tick()
    assert not bot.sent and db.channel_posts.count_documents({}) == 0
    monkeypatch.setattr(w, "rating", lambda *_: "8.1")
    posts.tick()
    assert len(bot.sent) == 1


def test_imdb_explicit_row_not_in_catalog():
    caption = w.film_payload({"title": "Local Hero", "year": "1983", "body": "İzləməyə dəyər.", "imdb_id": "tt0085859"})
    assert "Local Hero (1983)" in caption
    assert "Information courtesy" not in caption
    assert "İzləməyə dəyər. #film" in caption
    assert caption.endswith("IMDb</a>: 8.1 ⭐")
    assert "https://www.imdb.com/title/tt0085859/" in caption



def test_one_time_december24_exception_uses_local_hero_only(setup, monkeypatch):
    db, bot, now, posts = setup
    monkeypatch.setattr(w,"rating",lambda ident: "7.3" if ident=="tt0085859" else "8.1")
    assert w.slot(stamp(24,14,59)) is None
    assert w.slot(stamp(24)) == ("film","2026-12-24")
    assert w.slot(stamp(24,16)) is None
    assert w.slot(stamp(31)) is None
    now[0]=stamp(24)
    posts.tick()
    assert len(bot.sent)==1
    assert "Local Hero (1983)" in bot.sent[0][1]
    assert bot.sent[0][1].endswith("IMDb</a>: 7.3 ⭐")
    assert db.channel_posts.find_one({"_id":"film:2026-12-24"})["qid"]=="special_local_hero_20261224"
    posts.tick()
    assert len(bot.sent)==1
    now[0]=stamp(29)
    posts.tick()
    assert len(bot.sent)==2
    assert "Dead Poets Society (1989)" in bot.sent[1][1]
    assert db.channel_posts.find_one({"_id":"film:2026-12-29"})["qid"]=="film_006"


def test_special_poster_prewarms_without_sending(setup, monkeypatch):
    db, bot, now, posts = setup
    now[0] = stamp(24, 10)
    ids=[]
    monkeypatch.setattr(w, "read_remote", lambda path, digest: ids.append(digest) or b"poster")
    posts.tick()
    posts.tick()
    assert posts.special_ready and len(ids)==1
    assert not bot.sent and db.channel_posts.count_documents({})==0


def test_all_film_captions_fit_and_have_no_source_block():
    for row in w.catalog() + [w.json.loads(w.SPECIAL.read_text(encoding="utf-8"))]:
        caption = w.film_payload(row)
        assert len(caption.encode("utf-16-le")) // 2 <= 1024
        assert "#film" in caption and "IMDb</a>: 8.1 ⭐" in caption
        assert "Information courtesy" not in caption and "Afişa: TMDB" not in caption


@pytest.mark.parametrize("state", ["ready", "photo_sent", "done"])
def test_pre_upgrade_records_never_create_second_post(setup, state):
    db, bot, now, posts = setup
    db.channel_posts.insert_one({
        "_id": "film:2026-12-29", "state": state, "qid": "film_006",
        "path": "poster", "sha": "digest", "caption": "old source block",
        "text": "full title and analysis #film", "photo_sent_message_id": 1
    })
    posts.tick()
    posts.tick()
    expected = {"ready": [("photo", "full title and analysis #film")],
                "photo_sent": [("edit", "full title and analysis #film")], "done": []}
    assert bot.sent == expected[state]
    assert db.channel_posts.find_one()["state"] == "done"
