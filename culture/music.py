"""Channel-only intake. No writes to the source channel or access to user sessions."""

import logging
import re
from html import escape
from subprocess import SubprocessError
from threading import Event
from time import time

from pymongo import ReturnDocument
from pymongo.errors import PyMongoError
from telebot.apihelper import ApiException, ApiTelegramException
from telebot.types import InlineKeyboardButton as Button
from telebot.types import InlineKeyboardMarkup as Keyboard

from games.cultural_game.questions import validate
from health import record_channel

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

    def admin(self, uid):
        try:
            return self.bot.get_chat_member(CHANNEL_ID, uid).status in (
                "administrator",
                "creator",
            )
        except (ApiException, OSError, ValueError):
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

    def enqueue(self, post, *, uid=None, song=None, fields=None):
        # One durable job per channel post, even when Telegram repeats an update.
        job = {"due": time(), "tries": 0, "state": "queued", "uid": uid}
        if song:
            job["song"] = song
        if fields:
            job["fields"] = fields
        added = self.jobs.update_one({"_id": post}, {"$setOnInsert": job}, upsert=True)
        if not added.upserted_id:
            if not uid:
                return ""
            retry = self.jobs.update_one(
                {"_id": post, "state": {"$in": ["failed", "removed"]}},
                {"$set": job, "$unset": {"error": "", "song": ""}},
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
        if not (link or cmd or remove or text == "/musiqi"):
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
                "İstifadə icazəsi olan MP3-ü seçin. Bot paylaşımı bu şəxsi çata yönləndirib "
                "oyun üçün 20 saniyəlik nümunə hazırlayacaq. Kanala heç nə yazılmayacaq."
            )
            keys.row(Button("Mahnını əlavə et", callback_data=f"music:add:{post}"))
            if not self.automatic():
                body += "\n\nİkinci seçim gələcək MP3-ləri də avtomatik əlavə edir. Yalnız hamısına icazəniz varsa seçin."
                keys.row(
                    Button(
                        "Əlavə et və avtomatik qəbulu aç",
                        callback_data=f"music:auto:{post}",
                    )
                )
        else:
            auto = self.automatic()
            total = self.db.cultural_questions.count_documents(
                {"enabled": True, "audio_post": {"$exists": True}}
            )
            failed = self.jobs.find_one({"state": "failed"}, sort=[("_id", -1)])
            body = (
                f"🎧 <b>Mahnılar</b> · {total} sual\nAvtomatik qəbul · {'açıq' if auto else 'bağlı'}\n\n"
                "Köhnə mahnı üçün paylaşımın linkini göndərin. Yalnız istifadəsinə icazə verilmiş MP3-ləri qoşun. "
                "Avtomatik qəbul bütün yeni MP3-lərə aiddir.\n"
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
        match = re.fullmatch(rf"music:(add|auto):({POST})", data)
        if not match and data not in ("music:on", "music:off"):
            return "Yanlış seçim."
        auto = data != "music:off"
        result = []
        if not match or match[1] == "auto":
            self.db.bot_runtime.update_one(
                {"_id": SETTINGS}, {"$set": {"auto": auto}}, upsert=True
            )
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
            # The API cannot list old channel messages. Telegram only returns the
            # message object when forwarded to the admin who requested the import.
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
            body = f"✅ <b>{title}</b> oyuna əlavə edildi.\n/culture → 🎧 Dinlə və tap\n/musiqi · Kanal ayarları"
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
                    {"$set": {"state": "queued", "due": time() + 30 * job["tries"]}},
                )
                return True
            error = (
                str(exc)
                if isinstance(exc, InvalidSong)
                else "Mahnı hazırlanmadı. Paylaşımın açıq, yönləndirilə bilən MP3 olduğunu yoxlayın."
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
            try:
                if time() >= check_at:
                    check_at = time() + 300
                    record_channel(self.admin(bot_id))
                if self.once():
                    continue
            except (PyMongoError, KeyError, AttributeError, TypeError) as exc:
                log.warning("Music worker failed (%s)", type(exc).__name__)
            self.wake.wait(10)
            self.wake.clear()
