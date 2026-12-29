from datetime import datetime
from unicodedata import normalize
from types import SimpleNamespace

import mongomock
import pytest
from telebot.apihelper import ApiTelegramException

from culture import discussion_posts as d
from culture import weekly_posts as w


class Bot:
    def __init__(self):
        self.posts = []
        self.allowed = True
        self.reject = None

    def get_me(self):
        return SimpleNamespace(id=42)

    def get_chat_member(self, chat, uid):
        assert (chat, uid) == ("@ozanlaraz", 42)
        return SimpleNamespace(status="administrator", can_post_messages=self.allowed)

    def send_message(self, chat, text, **kwargs):
        assert chat == "@ozanlaraz"
        assert kwargs == {"parse_mode": "HTML", "disable_web_page_preview": True}
        if self.reject:
            raise self.reject
        self.posts.append(("text", text))
        return SimpleNamespace(message_id=len(self.posts))


def timestamp(day, hour=18, minute=0):
    return datetime(2027, 1, day, hour, minute, tzinfo=d.BAKU).timestamp()


def error(code, delay=30):
    return ApiTelegramException("sendMessage", SimpleNamespace(), {
        "error_code": code, "description": "Test", "parameters": {"retry_after": delay},
    })


@pytest.fixture
def setup(monkeypatch):
    monkeypatch.setenv("CULTURE_DISCUSSION_POSTS", "1")
    db, bot, now = mongomock.MongoClient().db, Bot(), [timestamp(1)]
    posts = d.DiscussionPosts(db, bot, lambda: now[0], queue=lambda: {})
    return db, bot, now, posts


def test_slots_and_existing_film_schedule():
    for day in (1, 2, 3, 8, 9, 10):
        assert d.slot(timestamp(day)) == f"2027-01-{day:02}"
        assert d.slot(timestamp(day, 17, 59)) is None
        assert d.slot(timestamp(day, 19)) is None
    for day in (4, 5, 6, 7):
        assert d.slot(timestamp(day)) is None
    assert d.slot(datetime(2026, 12, 27, 18, tzinfo=d.BAKU).timestamp()) is None
    assert w.slot(timestamp(5, 15)) == ("film", "2027-01-05")
    assert w.slot(timestamp(1)) is None
    assert not w.enabled("top3")


def test_exact_template_and_unique_bank():
    book = d.local_queue()
    topics = [*book["scheduled"].values(), *book["fallback"]]
    assert len(topics) == len(set(map(d.fingerprint, topics))) == 39
    assert all(d.valid_topic(x) for x in topics)
    text = d.payload(topics[0])
    assert text == (
        f"<i>{d.greeting_style(d.FIRST_LINE)}</i>\n\n"
        "📝 Günün müzakirə mövzusu:\n\n"
        f"<i>{topics[0]}</i>\n\n"
        "⏰ Saat: 22:00~23:00\n\n"
        '💬<a href="https://t.me/+4fooufs6tQUzNTEy">Müzakirə chatda olacaq.</a>\n\n'
        "✍🏻Gələcək həftə üçün mövzu tövsiyələrinizi şərhə qeyd edin🫠"
    )
    assert "<code>" not in text and "<mark>" not in text
    assert d.greeting_style(d.FIRST_LINE).startswith("𝑆𝑎𝑙𝑎𝑚")
    assert normalize("NFKC", d.greeting_style(d.FIRST_LINE)) == d.FIRST_LINE
    for bad in ("", "<b>Invalid question?</b>", "A long topic inviting people to https://example.com site?", "A long question\nwith a second paragraph?"):
        assert not d.valid_topic(bad)
        with pytest.raises(ValueError):
            d.payload(bad)


def test_weekend_posts_once_even_across_restarts(setup):
    db, bot, now, posts = setup
    for day in (1, 2, 3):
        now[0] = timestamp(day)
        posts.tick()
        d.DiscussionPosts(db, bot, lambda: now[0], queue=lambda: {}).tick()
    assert len(bot.posts) == 3
    events = list(db.channel_posts.find().sort("_id"))
    assert len({x["topic_hash"] for x in events}) == 3
    assert all(x["state"] == "done" for x in events)
    assert all(x[0] == "text" for x in bot.posts)
    from health import _discussion_status
    assert _discussion_status == "2027-01-03; done"


def test_date_queue_and_no_repeated_question(setup):
    db, bot, now, posts = setup
    topic = "İnsanların gündəlik həyatında seçmək azadlığı nə qədər vacibdir?"
    posts.queue = lambda: {"2027-01-01": topic, "2027-01-02": topic}
    posts.tick()
    first = db.channel_posts.find_one({"_id": "discussion:2027-01-01"})
    assert first["topic"] == topic
    now[0] = timestamp(2)
    posts.tick()
    second = db.channel_posts.find_one({"_id": "discussion:2027-01-02"})
    assert first["topic_hash"] != second["topic_hash"]
    assert second["topic"] == d.local_queue()["scheduled"]["2027-01-02"]


def test_remote_invalid_topic_falls_back(setup):
    db, bot, now, posts = setup
    posts.queue = lambda: {"2027-01-01": "Go to https://example.com and perform some action?"}
    posts.tick()
    assert db.channel_posts.find_one()["topic"] == d.local_queue()["scheduled"]["2027-01-01"]


def test_rate_limit_definite_retry(setup):
    db, bot, now, posts = setup
    bot.reject = error(429, 60)
    posts.tick()
    assert not bot.posts
    assert db.channel_posts.find_one()["state"] == "ready"
    bot.reject = None
    now[0] += 60
    posts.tick()
    assert not bot.posts
    now[0] += 1
    posts.tick()
    assert len(bot.posts) == 1
    assert db.channel_posts.find_one()["state"] == "done"


def test_ambiguous_send_never_replays(setup):
    db, bot, now, posts = setup
    bot.reject = OSError("connection")
    posts.tick()
    assert db.channel_posts.find_one()["state"] == "unknown"
    bot.reject = None
    posts.tick()
    assert not bot.posts
    now[0] = timestamp(2)
    posts.tick()
    assert len(bot.posts) == 1


def test_disabled_no_permission_and_no_catchup(setup, monkeypatch):
    db, bot, now, posts = setup
    bot.allowed = False
    posts.tick()
    assert not bot.posts
    bot.allowed = True
    now[0] = timestamp(1, 19)
    posts.tick()
    assert not bot.posts
    now[0] = timestamp(2)
    monkeypatch.setenv("CULTURE_DISCUSSION_POSTS", "0")
    posts.tick()
    assert not bot.posts and not db.channel_posts.find_one()


def test_scheduler_hooks_discussion_and_film_independently(app, monkeypatch):
    from scheduler import Dispatcher, Scheduler
    queue = Dispatcher()
    try:
        sched = Scheduler(app.game, app.culture, queue, "test")
        sent = []
        monkeypatch.setattr(sched.weekly, "tick", lambda: sent.append("film"))
        monkeypatch.setattr(sched.discussions, "tick", lambda: sent.append("discussion"))
        sched.once()
        assert sched.weekly_future.result() and sched.discussion_future.result()
        assert sorted(sent) == ["discussion", "film"]
    finally:
        queue.close()


def test_preview_private_only_and_does_not_reserve_slot(app, monkeypatch):
    from test_telegram import update
    monkeypatch.setattr(d, "scheduled_topics", lambda: {})
    app.handlers.handle(update("/discussionpreview"))
    before = len(app.bot.messages)
    app.handlers.handle(update("/discussionpreview", chat=1))
    assert len(app.bot.messages) == before + 1 and app.bot.messages[-1][0] == 1
    assert "Günün müzakirə mövzusu:" in app.bot.messages[-1][1]
    assert d.CHAT_LINK in app.bot.messages[-1][1]
    assert app.db.channel_posts.count_documents({}) == 0
