"""Channel-only intake. No writes to the source channel or access to user sessions."""

import logging
import re
from html import escape
from random import shuffle
from subprocess import SubprocessError
from threading import Event
from time import time

from pymongo import ReturnDocument
from pymongo.errors import PyMongoError
from telebot.apihelper import ApiException, ApiTelegramException
from telebot.types import InlineKeyboardButton as Button
from telebot.types import InlineKeyboardMarkup as Keyboard

from games.cultural_game.questions import validate
from health import record_automatic, record_channel

from .archive import ARCHIVE, TARGET, Archive, counts, retry_delay, unavailable_post
from .clips import (
    CHANNEL_ID,
    CHANNEL_NAME,
    MAX_BYTES,
    InvalidSong,
    clean,
    excerpt,
    metadata,
    question,
)

log = logging.getLogger(__name__)
SETTINGS = "music_channel"
POST = r"[1-9][0-9]{0,9}"
DENIED = "Bu seçim yalnız Mahnılar kanalının inzibatçıları üçündür."


class Music:
    def __init__(self, db, io):
        self.db, self.io, self.bot = db, io, io.bot
        self.jobs = db.music_imports
        self.wake = Event()
        self.archive = Archive(self)

    def random_track(self, chat):
        """Forward one approved original. This command never opens a game."""
        active = self.db.cultural_questions.distinct(
            "audio_post",
            {"category": "music", "enabled": True, "audio_post": {"$gt": 0}},
        )
        posts = self.jobs.distinct("_id", {"_id": {"$in": active}, "state": "done"})
        if not posts:
            return self.io.text(chat, "Arxivdə hələ hazır mahnı yoxdur.")
        game = self.db.cultural_games.find_one(
            {"_id": chat, "phase": {"$in": ["sending", "question"]}},
            {"index": 1, "questions.audio_post": 1},
        )
        if game and 0 <= game.get("index", -1) < len(game.get("questions", [])):
            current = game["questions"][game["index"]].get("audio_post")
            if current in posts:
                posts.remove(current)
        if not posts:
            return self.io.text(
                chat, "Hazırda yeganə mahnı oyundadır. Tur bitəndə yenidən yoxlayın."
            )

        # The dispatcher serializes commands per chat. Keep only recent post
        # numbers, never a second copy of the full track or the requester's ID.
        key = f"{chat}:culturemusic"
        previous = self.db.content_history.find_one({"_id": key}) or {}
        recent = previous.get("recent", [])
        shuffle(posts)
        posts.sort(key=lambda post: recent.index(post) + 1 if post in recent else 0)
        for post in posts[:4]:
            try:
                sent = self.bot.forward_message(chat, CHANNEL_ID, post)
            except (ApiException, OSError, ValueError) as exc:
                if unavailable_post(exc):
                    continue
                # Never send a second song after an ambiguous network failure.
                log.warning("Channel track delivery failed (%s)", type(exc).__name__)
                break
            try:
                kept = [item for item in recent if item != post]
                self.db.content_history.update_one(
                    {"_id": key}, {"$set": {"recent": [*kept[-9:], post]}}, upsert=True
                )
            except PyMongoError as exc:
                log.warning("Music history failed (%s)", type(exc).__name__)
            return sent
        return self.io.text(
            chat, "Mahnını göndərmək mümkün olmadı. Bir az sonra yenidən yoxlayın."
        )

    def admin(self, uid, *, propagate=False):
        try:
            return self.bot.get_chat_member(CHANNEL_ID, uid).status in (
                "administrator",
                "creator",
            )
        except (ApiException, OSError, ValueError):
            if propagate:
                raise
            return False

    def automatic(self):
        return bool(self.db.bot_runtime.find_one({"_id": SETTINGS, "auto": True}))

    def channel(self, m):
        if (
            m.chat.id != CHANNEL_ID
            or m.chat.type != "channel"
            or not (m.audio or m.document)
        ):
            return
        if not self.automatic():
            return
        try:
            song = metadata(m)
        except InvalidSong:
            return
        self.enqueue(m.message_id, song=song)

    def enqueue(self, post, *, uid=None, song=None, fields=None, retry_failed=False):
        # One durable job per channel post, even when Telegram repeats an update.
        job = {"due": time(), "tries": 0, "state": "queued", "uid": uid}
        if song:
            job["song"] = song
        if fields:
            job["fields"] = fields
        added = self.jobs.update_one({"_id": post}, {"$setOnInsert": job}, upsert=True)
        if not added.upserted_id:
            if not uid and not retry_failed:
                return ""
            states = ["failed", "removed"] if uid else ["failed"]
            clear = {k: "" for k in ("error", "song", "fields") if k not in job}
            retry = self.jobs.update_one(
                {"_id": post, "state": {"$in": states}},
                {"$set": job, "$unset": clear},
            )
            if not retry.matched_count:
                return "Bu paylaşım artıq əlavə edilib və ya hazırlanır."
        self.wake.set()
        return "🎧 Mahnı növbəyə alındı."

    def private(self, uid, text):
        """Handle admin commands only in the requesting user's own Telegram DM."""
        link = re.fullmatch(
            rf"(?:/start music_|https://t\.me/{CHANNEL_NAME}/)({POST})", text
        )
        cmd = re.fullmatch(rf"/mahni ({POST})(?: (.+))?", text)
        remove = re.fullmatch(rf"/mahnisil ({POST})", text)
        if not (
            link
            or cmd
            or remove
            or text in ("/musiqi", "/start music100", f"/start music{TARGET}")
        ):
            return False
        if not self.admin(uid):
            self.io.text(uid, DENIED)
            return True
        if remove:
            post = int(remove[1])
            self.jobs.update_one(
                {"_id": post},
                {
                    "$set": {"state": "removed"},
                    "$unset": {"due": "", "uid": "", "song": "", "fields": ""},
                },
            )
            self.db.cultural_questions.update_many(
                {"audio_post": post}, {"$set": {"enabled": False}}
            )
            self.db.media_cache.delete_one({"_id": f"audio:{post}"})
            self.io.text(uid, "Paylaşım yeni oyunlardan çıxarıldı.")
            return True

        keys = Keyboard()
        if link or cmd:
            post = int((link or cmd)[1])
            if cmd and cmd[2]:
                parts = re.split(r"\s+[-–—]\s+", cmd[2], maxsplit=1)
                if len(parts) != 2 or not all(clean(s) for s in parts):
                    self.io.text(uid, f"/mahni {post} İfaçı — Mahnının adı")
                    return True
                self.io.text(
                    uid, self.enqueue(post, uid=uid, fields=[clean(s) for s in parts])
                )
                return True
            body = (
                f"🎧 <b>Mahnılar · {post}</b>\n\n"
                "İstifadə icazəsi olan səs faylını seçin. Bot paylaşımı bu şəxsi çata yönləndirib "
                "oyun üçün 20 saniyəlik nümunə hazırlayacaq. Kanala heç nə yazılmayacaq."
            )
            keys.row(Button("Mahnını əlavə et", callback_data=f"music:add:{post}"))
            if not self.automatic():
                body += "\n\nİkinci seçim gələcək mahnıları də avtomatik əlavə edir. Yalnız hamısına icazəniz varsa seçin."
                keys.row(
                    Button(
                        "Əlavə et və avtomatik qəbulu aç",
                        callback_data=f"music:auto:{post}",
                    )
                )
        else:
            auto = self.automatic()
            total, older = counts(self.db)
            status = self.db.bot_runtime.find_one({"_id": ARCHIVE}) or {}
            failed = self.jobs.find_one({"state": "failed"}, sort=[("_id", -1)])
            latest = self.db.cultural_questions.find_one(
                {"enabled": True, "audio_post": {"$exists": True}},
                sort=[("audio_post", -1)],
            )
            body = (
                f"🎧 <b>Dinlə və tap</b> · {total} hazır mahnı\n"
                f"Köhnə arxiv · {older}/{TARGET}\n"
                f"Yeni mahnıların avtomatik qəbulu · {'açıq' if auto else 'bağlı'}\n"
            )
            if latest:
                body += f"Son paylaşım · {escape(latest['answers']['title'][0])}\n"
                body += "Qrupda /culture yazıb «🎼 Musiqi» seçin.\n"
                keys.row(Button("▶️ Nümunəni dinlə", callback_data="music:preview"))
            if status.get("state") == "running":
                body += f"\nArxiv yoxlanılır. Hədəfə {max(0, TARGET - older)} mahnı qalıb. Gedişatı görmək üçün /musiqi yazın."
                keys.row(Button("İdxalı dayandır", callback_data="music:pause"))
            elif status.get("state") == "exhausted":
                body += "\nBütün köhnə paylaşımlar yoxlanılıb."
            elif older < TARGET and status.get("state") != "done":
                body += (
                    f"\nHədəfə {TARGET - older} mahnı qalıb. Yalnız istifadə icazəniz olan arxivi qoşun. "
                    f"Cəmi {TARGET} fərqli köhnə mahnı hazır olana və ya arxiv bitənə qədər "
                    "paylaşımlar bu şəxsi çata səssiz yönləndiriləcək və müvəqqəti nüsxələr dərhal silinəcək. "
                    "Kanala heç nə yazılmır. İstənilən vaxt /musiqi ilə dayandıra bilərsiniz."
                )
                keys.row(
                    Button(
                        f"{TARGET} mahnıya çatdır",
                        callback_data=f"music:archive:{TARGET}",
                    )
                )
            body += (
                "\n\nAvtomatik qəbul yalnız bundan sonra kanala yüklənən, istifadəsinə icazə verilmiş mahnılar üçündür. "
                "Tək mahnı üçün paylaşımın linkini göndərin. "
                "Adı çatışmırsa /mahni 1592 İfaçı — Mahnının adı yazın. "
                "Mahnını çıxarmaq üçün /mahnisil 1592 yazın."
            )
            if failed:
                body += f"\n\nƏlavə olunmayan son paylaşım · {failed['_id']}\n{escape(failed['error'])}"
            keys.row(
                Button(
                    "Avtomatik qəbulu bağla" if auto else "Avtomatik qəbulu aç",
                    callback_data="music:off" if auto else "music:on",
                )
            )
        self.io.text(uid, body, keys)
        return True

    def click(self, uid, data, mid):
        if not self.admin(uid):
            return DENIED
        if data == "music:preview":
            latest = self.db.cultural_questions.find_one(
                {"enabled": True, "audio_post": {"$exists": True}},
                sort=[("audio_post", -1)],
            )
            if latest and self.io.audio(
                uid,
                latest["audio_post"],
                "🎧 Oyun nümunəsi · Qrupda /culture → 🎼 Musiqi seçin.",
            ):
                return "Nümunə hazırdır."
            return "Nümunə hazır deyil. /musiqi ilə yoxlayın."
        if data == "music:archive":
            self.private(uid, "/musiqi")
            return "Hədəf dəyişib. Yeni paneldən seçin."
        if data in (f"music:archive:{TARGET}", "music:pause"):
            if data == "music:pause":
                self.archive.pause()
                notice = "İdxal dayandırıldı."
            else:
                notice = (
                    "İdxal başladı."
                    if self.archive.start(uid)
                    else "Arxiv artıq yoxlanılır və ya tamamlanıb."
                )
            self.private(uid, "/musiqi")
            return notice
        match = re.fullmatch(rf"music:(add|auto):({POST})", data)
        if not match and data not in ("music:on", "music:off"):
            return "Yanlış seçim."
        auto = data != "music:off"
        result = []
        if not match or match[1] == "auto":
            self.db.bot_runtime.update_one(
                {"_id": SETTINGS}, {"$set": {"auto": auto}}, upsert=True
            )
            record_automatic(auto)
            result.append(
                "Avtomatik qəbul açıldı." if auto else "Avtomatik qəbul bağlandı."
            )
        if match:
            result.append(self.enqueue(int(match[2]), uid=uid))
        try:
            self.bot.edit_message_reply_markup(uid, mid, reply_markup=None)
        except (ApiException, OSError, ValueError):
            pass
        return " ".join(result)

    def process(self, job):
        post, uid = job["_id"], job["uid"]
        if uid and not self.admin(uid):
            raise InvalidSong(DENIED)
        song = job.get("song")
        if not song:
            # A single-post import requested from the administrator's DM.
            if not uid:
                raise InvalidSong(DENIED)
            m = self.bot.forward_message(
                uid, CHANNEL_ID, post, disable_notification=True
            )
            song = metadata(m)
            self.jobs.update_one(
                {"_id": post, "state": "running"}, {"$set": {"song": song}}
            )
        if job.get("fields"):
            song["artist"], song["title"] = job["fields"]
        q = question(post, song)
        validate([q])
        existing = self.db.cultural_questions.find_one(
            {"_id": q["_id"], "enabled": True}
        )
        if existing and existing["audio_post"] != post:
            raise InvalidSong("Bu ifa artıq oyundadır.")
        key = f"audio:{post}"
        if self.db.media_cache.find_one(
            {"song_id": song["unique"], "_id": {"$ne": key}}, {"_id": 1}
        ):
            raise InvalidSong("Bu səs faylı artıq oyundadır.")
        if not self.db.media_cache.find_one({"_id": key}, {"_id": 1}):
            file = self.bot.get_file(song["file_id"])
            if not file.file_path or (file.file_size or 0) > MAX_BYTES:
                raise InvalidSong("Fayl əlçatan deyil və ya 20 MB həddini keçir.")
            clip = excerpt(self.bot.download_file(file.file_path), song["duration"])
            self.db.media_cache.update_one(
                {"_id": key},
                {"$setOnInsert": {"clip": clip, "song_id": song["unique"]}},
                upsert=True,
            )
        if not self.jobs.find_one({"_id": post, "state": "running"}):
            self.db.media_cache.delete_one({"_id": key})
            return
        self.db.cultural_questions.replace_one({"_id": q["_id"]}, q, upsert=True)
        done = self.jobs.update_one(
            {"_id": post, "state": "running"},
            {
                "$set": {"state": "done"},
                "$unset": {"song": "", "fields": "", "due": "", "uid": ""},
            },
        )
        if not done.matched_count:
            self.db.cultural_questions.update_one(
                {"_id": q["_id"], "audio_post": post}, {"$set": {"enabled": False}}
            )
            return
        if uid:
            title = escape(song["title"])
            body = f"✅ <b>{title}</b> oyuna əlavə edildi.\nQrupda /culture → 🎼 Musiqi seçin.\n/musiqi · Kanal ayarları"
            if not self.io.audio(uid, post, body):
                self.io.text(uid, body)

    def once(self):
        now = time()
        job = self.jobs.find_one_and_update(
            {"due": {"$lte": now}, "state": {"$in": ["queued", "running"]}},
            {"$inc": {"tries": 1}, "$set": {"state": "running", "due": now + 180}},
            sort=[("due", 1)],
            return_document=ReturnDocument.AFTER,
        )
        if not job:
            return False
        try:
            self.process(job)
        except (
            ValueError,
            ApiException,
            OSError,
            RuntimeError,
            SubprocessError,
        ) as exc:
            permanent = isinstance(exc, ValueError) or (
                isinstance(exc, ApiTelegramException) and exc.error_code in {400, 403}
            )
            if not permanent and job["tries"] < 3:
                self.jobs.update_one(
                    {"_id": job["_id"], "state": "running"},
                    {
                        "$set": {
                            "state": "queued",
                            "due": time() + retry_delay(exc, 30 * job["tries"]),
                        }
                    },
                )
                return True
            error = (
                str(exc)
                if isinstance(exc, InvalidSong)
                else "Mahnı hazırlanmadı. Paylaşımın açıq, yönləndirilə bilən səs faylı olduğunu yoxlayın."
            )
            changed = self.jobs.update_one(
                {"_id": job["_id"], "state": "running"},
                {
                    "$set": {"state": "failed", "error": error},
                    "$unset": {"due": "", "uid": "", "song": "", "fields": ""},
                },
            )
            if job["uid"] and changed.matched_count:
                self.io.text(job["uid"], error)
            log.warning("Music import %s failed (%s)", job["_id"], type(exc).__name__)
        return True

    def run(self, stop, bot_id):
        # This worker does not block group messages, game clocks or lease renewal.
        check_at = 0
        while not stop.is_set():
            delay = 10
            try:
                if time() >= check_at:
                    record_channel(self.admin(bot_id))
                    record_automatic(self.automatic())
                    self.archive.initial(bot_id)
                    check_at = time() + 300
                if self.once():
                    continue
                delay = self.archive.step(bot_id)
            except (PyMongoError, KeyError, AttributeError, TypeError) as exc:
                log.warning("Music worker failed (%s)", type(exc).__name__)
            self.wake.wait(delay)
            self.wake.clear()
