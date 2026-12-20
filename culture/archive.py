"""Resumable backfill for the authorized Mahnılar archive. Never post in the channel."""

from time import time
from uuid import uuid4

from pymongo import ReturnDocument
from telebot.apihelper import ApiException, ApiTelegramException

from health import record_archive

from .clips import CHANNEL_ID, InvalidSong, metadata

ARCHIVE = "mahnilar_before_1592_v1"
REFERENCE = 1592
TARGET = 100


def counts(db):
    """Count playable questions only, without pulling MP3 blobs into memory."""
    posts = db.cultural_questions.distinct(
        "audio_post", {"category": "music", "enabled": True, "audio_post": {"$gt": 0}}
    )
    if not posts:
        return 0, 0
    keys = set(
        db.media_cache.distinct(
            "_id",
            {
                "_id": {"$in": [f"audio:{post}" for post in posts]},
                "clip": {"$exists": True},
            },
        )
    )
    return len(keys), sum(
        post < REFERENCE and f"audio:{post}" in keys for post in posts
    )


def intake_state(jobs):
    """Classify both legacy and current failures without exposing any source data."""
    row = (
        jobs.find_one(
            {"state": {"$ne": "removed"}}, {"state": 1, "error": 1}, sort=[("_id", -1)]
        )
        or {}
    )
    if row.get("state") in ("queued", "running"):
        return "pending"
    if row.get("state") != "failed":
        return "empty"
    message = row.get("error", "")
    for fragment, reason in (
        ("20 MB", "size"),
        ("Adı dəqiqləşdirin", "metadata"),
        ("20 saniyəlik", "clip"),
        ("MP3 tapılmadı", "media"),
        ("səs faylı tapılmadı", "media"),
        ("səs faylı deyil", "format"),
        ("Yalnız MP3", "format"),
        ("inzibatçıları", "permission"),
        ("artıq oyundadır", "duplicate"),
    ):
        if fragment in message:
            return reason
    return "processing_error"


def unavailable_post(exc):
    """Retry a different source only if Telegram definitely rejected this post."""
    return (
        isinstance(exc, ApiTelegramException)
        and exc.error_code == 400
        and any(
            part in exc.description.lower()
            for part in (
                "message to forward not found",
                "message_id_invalid",
                "message can't be forwarded",
                "message cannot be forwarded",
            )
        )
    )


def retry_delay(exc, default):
    if isinstance(exc, ApiTelegramException) and exc.error_code == 429:
        return max(
            default, exc.result_json.get("parameters", {}).get("retry_after", 30) + 1
        )
    return default


class Archive:
    def __init__(self, music):
        self.music = music
        self.state = music.db.bot_runtime

    def initial(self, bot_id):
        # One requested migration for this specific archive. Never infer a DM
        # recipient from a past import. Only the bot's own chat can be automatic.
        if (
            not self.state.find_one({"_id": ARCHIVE})
            and self.music.jobs.find_one(
                {"_id": REFERENCE, "state": {"$ne": "removed"}}
            )
            and self.music.admin(bot_id)
        ):
            self.state.update_one(
                {"_id": ARCHIVE},
                {
                    "$setOnInsert": {
                        "state": "running",
                        "post": REFERENCE,
                        "due": time(),
                    }
                },
                upsert=True,
            )

    def start(self, uid):
        # Only invoked by a verified channel admin in their own private chat.
        self.state.update_one(
            {"_id": ARCHIVE},
            {"$setOnInsert": {"post": REFERENCE, "state": "idle"}},
            upsert=True,
        )
        started = self.state.update_one(
            {"_id": ARCHIVE, "state": {"$in": ["idle", "paused", "admin_required"]}},
            {"$set": {"uid": uid, "state": "running", "due": time(), "tries": 0}},
        )
        self.music.wake.set()
        return bool(started.modified_count)

    def pause(self):
        self.state.update_one(
            {"_id": ARCHIVE, "state": "running"},
            {"$set": {"state": "paused"}, "$unset": {"uid": "", "claim": ""}},
        )
        self.music.wake.set()

    def finish(self, row, state):
        changed = self.state.update_one(
            {"_id": ARCHIVE, "claim": row["claim"]},
            {"$set": {"state": state}, "$unset": {"claim": "", "uid": ""}},
        )
        if changed.matched_count and row.get("uid"):
            notice = {
                "done": "✅ Arxivdən 100 mahnı oyuna hazırdır. Qrupda /culture → 🎼 Musiqi seçin.",
                "exhausted": "Arxiv bitdi. Hazır mahnıların sayı üçün /musiqi yazın.",
                "paused": "Arxiv idxalı dayandı. Davam etmək üçün /musiqi yazın.",
                "admin_required": "Telegram yönləndirməyə icazə vermədi. /musiqi ilə yenidən yoxlayın.",
            }
            self.music.io.text(row["uid"], notice[state])

    def fetch(self, target, post):
        if type(target) is not int or target <= 0:
            raise RuntimeError("Invalid destination")
        message = self.music.bot.forward_message(
            target, CHANNEL_ID, post, disable_notification=True
        )
        # Never delete anything except the exact temporary copy returned by
        # this request. Stop if cleanup fails, instead of filling up a chat.
        if message.chat.id != target or message.chat.type != "private":
            raise RuntimeError("Unexpected destination")
        try:
            song = metadata(message)
        except InvalidSong:
            song = None
        try:
            if not self.music.bot.delete_message(target, message.message_id):
                raise RuntimeError("Temporary message retained")
        except (ApiException, OSError, ValueError) as exc:
            raise RuntimeError("Temporary message retained") from exc
        if song:
            self.music.enqueue(post, song=song, retry_failed=True)

    def step(self, bot_id):
        """At most one forward per step, behind ordinary intake on the same worker."""
        current = self.state.find_one({"_id": ARCHIVE}) or {}
        total, older = counts(self.music.db)
        intake = "ready" if total else intake_state(self.music.jobs)
        record_archive(
            current.get("state", "idle"),
            total,
            older,
            intake,
            max(0, REFERENCE - current.get("post", REFERENCE)),
        )
        if current.get("state") != "running":
            return 10
        now = time()
        if current["due"] > now:
            return min(10, current["due"] - now)
        row = self.state.find_one_and_update(
            {"_id": ARCHIVE, "state": "running", "due": {"$lte": now}},
            {"$set": {"claim": uuid4().hex, "due": now + 120}},
            return_document=ReturnDocument.AFTER,
        )
        if not row:
            return 2
        post = row["post"]
        target = row.get("uid", bot_id)
        if older >= TARGET:
            self.finish(row, "done")
            return 0
        if post < 1:
            self.finish(row, "exhausted")
            return 0
        changes = {"post": post - 1, "tries": 0, "due": now}
        # A running MP3-only import may already have passed the original request.
        # Retry that one rejected source once, without rewinding the archive.
        if (
            post < REFERENCE
            and not row.get("formats_checked")
            and self.music.jobs.find_one(
                {
                    "_id": REFERENCE,
                    "state": "failed",
                    "error": {"$regex": "^Yalnız MP3"},
                }
            )
        ):
            changes["post"] = post
            post = REFERENCE
        changes["formats_checked"] = True
        previous = self.music.jobs.find_one({"_id": post}, {"state": 1})
        if not previous or previous["state"] == "failed":
            try:
                if not self.music.admin(target):
                    self.finish(row, "admin_required")
                    return 0
                self.fetch(target, post)
                changes["due"] = now + 1.3
            except RuntimeError:
                self.finish(row, "paused" if row.get("uid") else "admin_required")
                return 0
            except (ApiException, OSError, ValueError) as exc:
                code = getattr(exc, "error_code", None)
                if unavailable_post(exc):
                    changes["due"] = now + 1.3
                elif code in (400, 403):
                    self.finish(row, "admin_required")
                    return 0
                else:
                    tries = row.get("tries", 0) + 1
                    if tries > 4 and code != 429:
                        self.finish(row, "paused")
                        return 0
                    changes = {
                        "tries": tries,
                        "due": time() + retry_delay(exc, min(60, 5 * tries)),
                    }
        self.state.update_one(
            {"_id": ARCHIVE, "claim": row["claim"]},
            {"$set": changes, "$unset": {"claim": ""}},
        )
        return 0
