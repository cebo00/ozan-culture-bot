import logging
from hashlib import sha256
from html import escape
from threading import RLock

from pymongo.errors import PyMongoError
from telebot.apihelper import ApiException, ApiTelegramException

from games.cultural_game.models import label, primary
from games.cultural_game.visuals import daily_card, media_path, winner_card

log = logging.getLogger(__name__)


class Telegram:
    def __init__(self, bot, db):
        self.bot, self.cache = bot, db.media_cache
        self.locks = [RLock() for _ in range(31)]

    def text(self, chat, text, markup=None):
        try:
            return self.bot.send_message(
                chat, text, reply_markup=markup, disable_web_page_preview=True
            )
        except (ApiException, OSError, ValueError, PyMongoError) as e:
            log.warning("Text delivery %s", type(e).__name__)

    def prompt(self, chat, q, caption):
        media = q.get("media")
        if media and media.get("clue", True):
            try:
                return self.photo(chat, media, caption)
            except (ApiException, OSError, ValueError, PyMongoError) as e:
                log.warning("Using text clue %s", type(e).__name__)
        return self.text(chat, caption)

    def photo(self, chat, media, caption):
        path = media_path(media)
        key = sha256(path.read_bytes()).hexdigest()
        with self.locks[int(key[:6], 16) % len(self.locks)]:
            stored = self.cache.find_one({"_id": key})
            if stored:
                try:
                    return self.bot.send_photo(chat, stored["file_id"], caption=caption)
                except ApiTelegramException as e:
                    if e.error_code != 400 or not any(
                        x in e.description.lower()
                        for x in (
                            "file identifier",
                            "file_id",
                            "file reference",
                            "file_reference",
                        )
                    ):
                        raise
            with path.open("rb") as f:
                msg = self.bot.send_photo(chat, f, caption=caption)
            try:
                self.cache.update_one(
                    {"_id": key},
                    {"$set": dict(media, file_id=msg.photo[-1].file_id)},
                    upsert=True,
                )
            except (PyMongoError, IndexError, AttributeError) as e:
                log.warning("Media cache %s", type(e).__name__)
            return msg

    def reveal(self, chat, q, awards):
        main = awards.get("main")
        heading = "📜 Düzgün cavab" if main else "⏳ Vaxt bitdi! Düzgün cavab"
        parts = [f"<b>{heading}</b>", escape(primary(q))]
        for k, v in q["bonus"].items():
            who = awards.get(k)
            parts.append(
                f"{escape(label(q, k))} · {escape(v[0])}"
                + (f" — {escape(who['name'])} (+{who['points']})" if who else "")
            )
        parts.append("\n" + escape(q["explanation"]))
        media = q.get("media")
        if media:
            parts.append(
                f'<a href="{escape(media["source"])}">{escape(media["attribution"])}</a> · {escape(media["license"])}'
            )
            if media.get("license_url"):
                parts.append(
                    f'<a href="{escape(media["license_url"])}">Lisenziya</a> · ölçü dəyişdirilib'
                )
        if q.get("source_url"):
            parts.append(f'<a href="{escape(q["source_url"])}">Mənbə</a>')
        self.text(chat, "\n".join(parts))
        try:
            if media and not media.get("clue", True):
                self.photo(chat, media, escape(media["title"]))
            if main:
                points = sum(
                    v["points"] for v in awards.values() if v["user"] == main["user"]
                )
                self.bot.send_photo(
                    chat,
                    winner_card(q, main["name"], points),
                    caption=f"🏆 {escape(main['name'])} · +{points} xal",
                )
        except (ApiException, OSError, ValueError, PyMongoError) as e:
            log.warning("Optional visual %s", type(e).__name__)

    def daily(self, chat, item, caption):
        try:
            return self.bot.send_photo(chat, daily_card(item), caption=caption)
        except (ApiException, OSError, ValueError, PyMongoError) as e:
            log.warning("Daily card %s", type(e).__name__)
            return self.text(chat, caption)
