import logging
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Thread
from time import time

from pymongo.errors import PyMongoError

from database import acquire
from culture.weekly_posts import WeeklyPosts
from culture.discussion_posts import DiscussionPosts
from games.cultural_game.engine import ACTIVE

log = logging.getLogger(__name__)


class Dispatcher:
    """FIFO execution within a chat, bounded parallelism between chats."""

    def __init__(self):
        self.workers = [
            ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"chat-{i}")
            for i in range(16)
        ]

    def submit(self, chat, fn, *args, **kwargs):
        return self.workers[hash(str(chat)) % len(self.workers)].submit(
            self.safe, fn, args, kwargs
        )

    @staticmethod
    def safe(fn, args, kwargs):
        try:
            fn(*args, **kwargs)
            return True
        except Exception as exc:  # noqa: BLE001 - isolate each Telegram update
            log.error("Dispatch %s failed (%s)", fn.__name__, type(exc).__name__)
            return not isinstance(exc, PyMongoError)

    def close(self):
        for worker in self.workers:
            worker.shutdown(wait=True, cancel_futures=True)


class Scheduler:
    def __init__(self, game, culture, dispatcher, owner):
        self.game, self.culture, self.queue, self.owner = (
            game,
            culture,
            dispatcher,
            owner,
        )
        self.stop = Event()
        self.db = game.db
        self.pending = {}
        self.daily_at = 0
        self.weekly = WeeklyPosts(self.db, culture.io.bot)
        self.weekly_future = None
        self.discussions = DiscussionPosts(self.db, culture.io.bot)
        self.discussion_future = None
        self.thread = Thread(target=self.run, daemon=True, name="schedule")

    def once(self):
        now = time()
        self.pending = {k: f for k, f in self.pending.items() if not f.done()}
        for g in self.db.cultural_games.find(
            {
                "$or": [
                    {"phase": {"$in": list(ACTIVE)}, "due": {"$lte": now}},
                    {"phase": "lobby", "invite_refresh": {"$lte": now}},
                ]
            },
            {"_id": 1},
        ):
            chat = g["_id"]
            if chat not in self.pending:
                self.pending[chat] = self.queue.submit(chat, self.game.tick, chat)
        if now < self.daily_at:
            return
        self.daily_at = now + 30
        if self.weekly_future is None or self.weekly_future.done():
            self.weekly_future = self.queue.submit("weekly-channel", self.weekly.tick)
        if self.discussion_future is None or self.discussion_future.done():
            self.discussion_future = self.queue.submit("discussion-channel", self.discussions.tick)
        self.db.bot_runtime.delete_many(
            {"created": {"$lt": now - 3600}, "_id": {"$regex": "^(menu|reply):"}}
        )
        self.db.bot_runtime.delete_many(
            {"created": {"$lt": now - 48 * 3600}, "_id": {"$regex": "^(passport_panel|settings_panel):"}}
        )
        local = self.culture.now()
        if local.hour < 9:
            return
        day = local.date().isoformat()
        for row in self.db.group_settings.find(
            {"daily": True, "last_daily": {"$ne": day}}, {"_id": 1}
        ):
            chat = row["_id"]
            if ("daily", chat) not in self.pending:
                self.pending[("daily", chat)] = self.queue.submit(
                    chat, self.culture.send, chat, automatic=True
                )

    def run(self):
        renewal = 0
        while not self.stop.wait(0.5):
            try:
                if time() >= renewal:
                    if not acquire(self.db, self.owner, time()):
                        self.stop.set()
                        break
                    renewal = time() + 10
                self.once()
            except PyMongoError:
                log.error("MongoDB unavailable; pausing scheduler and polling")
                self.stop.set()
            except (KeyError, ValueError, TypeError) as exc:
                log.warning("Scheduler %s", type(exc).__name__)
