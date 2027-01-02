import logging
from hashlib import sha256
from html import escape
from io import BytesIO
from threading import RLock

from pymongo.errors import PyMongoError
from telebot.apihelper import ApiException, ApiTelegramException
from telebot.types import InlineKeyboardButton as Button
from telebot.types import InlineKeyboardMarkup as Keyboard

from config import BRAND, USERNAME
from culture.clips import post_url
from culture.delivery import PromptDeferred, telegram_wait
from culture.image_credits import credit_url
from culture.visual_media import requires_image, read_visual
from culture.film_posters import DIGEST, FILE_PATH, read_remote, filename
from games.cultural_game.models import CATEGORIES, MODES, category_label, primary, public_category
from games.cultural_game.visuals import daily_card, media_path, podium_card, result_card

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

    @staticmethod
    def invitation(g, *, closed=False, max_units=1024):
        categories = list(dict.fromkeys(public_category(k) for k in g["categories"]))
        subjects = (
            "Qarışıq"
            if set(categories) == set(CATEGORIES)
            else " · ".join(category_label(k) for k in categories)
        )
        if g.get("listen"):
            subjects = "🎧 Dinlə və tap"
        if g.get("mode") in ("easy", "expert"):
            subjects += " · " + MODES[g["mode"]]
        status = "Qeydiyyat bağlandı" if closed else "Qeydiyyat açıqdır"
        members = g["members"]
        head = (
            f"<b>{BRAND}</b> · {subjects}\n"
            f"{len(g['questions'])} tur · {status}\n\n"
            f"👥 <b>İştirakçılar · {len(members)}</b>"
        )
        # Text invites can show much more of the roster than old photo captions.
        # Keep the newest arrivals visible if Telegram's limit is reached.
        budget = max_units - 64 - len(head.encode("utf-16-le")) // 2
        lines = []
        for i, name in enumerate(reversed(members.values())):
            label = name if len(name) <= 32 else name[:31] + "…"
            line = f"{len(members) - i:02}  {label}"
            budget -= 1 + len(line.encode("utf-16-le")) // 2
            if budget < 0:
                break
            lines.append(escape(line))
        if len(lines) < len(members):
            head += f"\n… daha {len(members) - len(lines)} nəfər"
        keyboard = (
            None
            if closed
            else Keyboard().row(
                Button("Qoşul", callback_data=f"lobby:{g['sid']}:join"),
                Button("Başlat", callback_data=f"lobby:{g['sid']}:play"),
            )
        )
        return "\n".join([head, *reversed(lines)]), keyboard

    def invite(self, chat, g):
        body, keyboard = self.invitation(g, max_units=4096)
        return self.text(chat, body, keyboard)

    def update_invite(self, g, *, closed=False):
        """Edit the signup message, including older photo invitations. Return a retry delay."""
        if not g.get("invite_id"):
            return 0
        body, keyboard = self.invitation(g, closed=closed,
                                         max_units=1024 if g.get("invite_photo", True) else 4096)
        args = {
            "chat_id": g["_id"],
            "message_id": g["invite_id"],
            "reply_markup": keyboard,
        }
        try:
            if g.get("invite_photo", True):
                self.bot.edit_message_caption(caption=body, **args)
            else:
                self.bot.edit_message_text(
                    text=body, disable_web_page_preview=True, **args
                )
        except ApiTelegramException as exc:
            if exc.error_code == 429:
                return max(
                    1, exc.result_json.get("parameters", {}).get("retry_after", 3)
                )
            if "message is not modified" not in exc.description.lower():
                log.warning("Invitation edit failed (%s)", exc.error_code)
            return 3 if exc.error_code >= 500 else 0
        except (ApiException, OSError, ValueError) as exc:
            log.warning("Invitation edit failed (%s)", type(exc).__name__)
            return 3
        return 0

    def retire_invite(self, g):
        """Delete our previous panel only after the new one was persisted."""
        mid = g.get("invite_id")
        if not mid:
            return
        chat = g["_id"]
        try:
            self.bot.delete_message(chat, mid)
            return
        except (ApiException, OSError, ValueError):
            pass
        try:
            payload = "Qoşulma paneli yeniləndi. Yeni panel aşağıdadır."
            if g.get("invite_photo", True):
                self.bot.edit_message_caption(payload, chat, mid, reply_markup=None)
            else:
                self.bot.edit_message_text(payload, chat, mid, reply_markup=None)
        except (ApiException, OSError, ValueError) as exc:
            log.warning("Old invitation retirement failed (%s)", type(exc).__name__)

    def close_invite(self, g):
        self.update_invite(g, closed=True)

    def prompt(self, chat, q, caption, game=None):
        keyboard = None
        if game and game.get("mode") == "easy":
            keyboard = Keyboard()
            options = [
                Button(option, callback_data=f"vote:{game['sid']}:{game['index']}:{i}")
                for i, option in enumerate(q["choices"])
            ]
            keyboard.row(*options[:2]).row(*options[2:])
        elif game and game.get("members"):
            url = f"https://t.me/{USERNAME}?start=q_{game['sid']}_{game['index']}"
            keyboard = Keyboard().row(Button("🔒 Gizli cavab yaz", url=url))
        if post := q.get("audio_post"):
            msg = self.audio(chat, post, caption, keyboard)
            if msg:
                return msg
            # Keep a playable clue if Telegram cannot deliver the audio.
            return self.text(
                chat,
                caption.replace(
                    escape(q["text"]), "Səs açılmadı. " + escape(
                        q["text"] if game and game.get("mode") in ("easy", "expert")
                        else " ".join(q["hints"])
                    )
                ),
                keyboard,
            )
        media = q.get("film_poster") or q.get("media")
        mandatory = bool(q.get("film_poster") or requires_image(q))
        if media and media.get("clue", True):
            try:
                return self.photo(chat, media, caption, keyboard)
            except ApiTelegramException as e:
                if mandatory:
                    deferred = telegram_wait(e)
                    if deferred:
                        log.warning("Poster Telegram temporary rejection: HTTP %s, wait %s", e.error_code, deferred.delay)
                        raise deferred from None
                    log.warning("Poster Telegram rejected: HTTP %s", e.error_code)
                    return None
                log.warning("Using text clue Telegram HTTP %s", e.error_code)
            except ApiException as e:
                if mandatory:
                    log.warning("Poster Telegram connection: %s", type(e).__name__)
                    raise PromptDeferred(10) from None
                log.warning("Using text clue %s", type(e).__name__)
            except (OSError, ValueError, PyMongoError) as e:
                if mandatory:
                    log.warning("Poster image unavailable: %s", type(e).__name__)
                    return None
                log.warning("Using text clue %s", type(e).__name__)
        if mandatory:
            return None
        return self.text(chat, caption, keyboard)

    def audio(self, chat, post, caption, keyboard=None):
        key = f"audio:{post}"
        options = {
            "caption": caption,
            "performer": BRAND,
            "title": "Dinlə və tap",
            "reply_markup": keyboard,
        }
        with self.locks[post % len(self.locks)]:
            try:
                stored = self.cache.find_one({"_id": key}, {"file_id": 1}) or {}
                if stored.get("file_id"):
                    try:
                        return self.bot.send_audio(chat, stored["file_id"], **options)
                    except ApiTelegramException as exc:
                        if exc.error_code != 400 or not any(
                            x in exc.description.lower()
                            for x in ("file", "identifier", "reference")
                        ):
                            raise
                stored = self.cache.find_one({"_id": key})
                if not stored or not stored.get("clip"):
                    return None
                f = BytesIO(stored["clip"])
                f.name = f"{BRAND}.mp3"
                msg = self.bot.send_audio(chat, f, **options)
                try:
                    self.cache.update_one(
                        {"_id": key}, {"$set": {"file_id": msg.audio.file_id}}
                    )
                except (AttributeError, PyMongoError) as exc:
                    log.warning("Audio cache %s", type(exc).__name__)
                return msg
            except (ApiException, OSError, ValueError, PyMongoError) as exc:
                log.warning("Music delivery %s", type(exc).__name__)
                return None

    def photo(self, chat, media, caption, keyboard=None):
        path = media_path(media)
        remote = media.get("poster_path")
        data = None
        if remote:
            key = media.get("sha256")
            if (not isinstance(key, str) or not DIGEST.fullmatch(key)
                    or not isinstance(remote, str) or not FILE_PATH.fullmatch(remote)
                    or path.name != filename(key)):
                raise ValueError("Invalid reviewed poster reference")
        else:
            if media.get("sha256") and not path.name.startswith("tmdb-"):
                data = read_visual(media)
                key = sha256(data).hexdigest()
            else:
                key = sha256(path.read_bytes()).hexdigest()
            if path.name.startswith("tmdb-") and path.name != f"tmdb-{key}.jpg":
                raise ValueError("Reviewed film poster did not match its stored digest")
        with self.locks[int(key[:6], 16) % len(self.locks)]:
            stored = self.cache.find_one({"_id": key})
            if stored and stored.get("file_id"):
                try:
                    return self.bot.send_photo(
                        chat, stored["file_id"], caption=caption, reply_markup=keyboard
                    )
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
            # A file_id is tied to the verified digest used when first uploaded.
            # Only fetch the CDN bytes if Telegram has no usable cached copy.
            if remote:
                data = read_remote(remote, key)
            f = BytesIO(data) if data is not None else path.open("rb")
            if data is not None:
                f.name = path.name
            with f:
                msg = self.bot.send_photo(
                    chat, f, caption=caption, reply_markup=keyboard
                )
            try:
                self.cache.update_one(
                    {"_id": key},
                    {"$set": dict(media, file_id=msg.photo[-1].file_id)},
                    upsert=True,
                )
            except (PyMongoError, IndexError, AttributeError) as e:
                log.warning("Media cache %s", type(e).__name__)
            return msg

    def reveal(self, chat, q, awards, *, levelups=()):
        winners = sorted(
            (v for k, v in awards.items() if k == "main" or k.startswith("main:")),
            key=lambda v: (-v["points"], v["at"]),
        )
        heading = (
            f"✦ Düzgün cavab verənlər · {len(winners)}"
            if winners
            else "Düzgün cavab olmadı."
        )
        answer = escape(primary(q))
        # The answer itself links to the image license, rather than adding a
        # separate source block to the result. Film credits remain in /credits.
        if q.get("media") and q.get("_id"):
            answer = f'<a href="{escape(credit_url(q.get("parent", q["_id"])))}">{answer}</a>'
        parts = [heading, f"<b>{answer}</b>"]
        for event in winners[:6]:
            parts.append(f"{escape(event['name'][:28])}  +{event['points']} xal")
        if len(winners) > 6:
            parts.append(f"və daha {len(winners) - 6} iştirakçı")
        media = q.get("film_poster") or q.get("media")
        if levelups:
            labels = [f"{escape(row['name'][:24])} · LVL {row['level']}" for row in levelups[:4]]
            if len(levelups) > 4:
                labels.append(f"və daha {len(levelups) - 4} nəfər")
            parts.insert(2, "🎖 <b>Yeni səviyyə!</b> " + " · ".join(labels))
        caption = "\n".join(parts)
        keyboard = None
        if post := q.get("audio_post"):
            keyboard = Keyboard().row(
                Button("🎧 Tam musiqini dinlə", url=post_url(post))
            )
        try:
            if winners:
                return self.bot.send_photo(
                    chat,
                    result_card(q, winners),
                    caption=caption,
                    reply_markup=keyboard,
                )
            if media and not media.get("clue", True):
                return self.photo(chat, media, caption)
        except ApiTelegramException as e:
            deferred = telegram_wait(e) if q.get("film_poster") or requires_image(q) else None
            if deferred:
                raise deferred from None
            log.warning("Optional visual Telegram HTTP %s", e.error_code)
        except (ApiException, OSError, ValueError, PyMongoError) as e:
            log.warning("Optional visual %s", type(e).__name__)
        if q.get("film_poster") or requires_image(q):
            # The no-winner path is plain text; don't silently swallow 429.
            try:
                return self.bot.send_message(chat, caption, reply_markup=keyboard,
                                             disable_web_page_preview=True)
            except ApiTelegramException as e:
                deferred = telegram_wait(e)
                if deferred:
                    raise deferred from None
                log.warning("Poster result Telegram HTTP %s", e.error_code)
                return None
            except (ApiException, OSError, ValueError, PyMongoError) as e:
                log.warning("Poster result delivery %s", type(e).__name__)
                return None
        return self.text(chat, caption, keyboard)

    def final(self, chat, rows, rounds):
        if not rows:
            return self.text(
                chat,
                "<b>Yarış bitdi</b> · Heç kim xal qazanmadı.\nYeni yarış üçün /culture yazın.",
            )
        champions = [r for r in rows if r["score"] == rows[0]["score"]]
        header = f"🏆 <b>Yarışın nəticələri</b> · {rounds} tur"
        if len(champions) > 1:
            header += f"\n{len(champions)} iştirakçı birinciliyi bölüşür."
        lines = [header]
        last = None
        for i, row in enumerate(rows[: max(10, len(champions))], 1):
            if last != row["score"]:
                rank = i
                last = row["score"]
            label = "🥇" if rank == 1 else f"{rank}."
            lines.append(f"{label} {escape(row['name'][:36])} · {row['score']} xal")
        lines.append("\nYeni yarış · /culture")
        caption = "\n".join(lines)
        try:
            self.bot.send_photo(
                chat,
                podium_card(rows, rounds),
                caption=caption if len(caption) <= 960 else header,
            )
            if len(caption) <= 960:
                return
        except (ApiException, OSError, ValueError) as e:
            log.warning("Podium fallback %s", type(e).__name__)
        chunk = ""
        for line in lines:
            if len(chunk) + len(line) > 3500:
                self.text(chat, chunk)
                chunk = ""
            chunk += line + "\n"
        self.text(chat, chunk)

    def daily(self, chat, item, caption):
        try:
            return self.bot.send_photo(chat, daily_card(item), caption=caption)
        except (ApiException, OSError, ValueError, PyMongoError) as e:
            log.warning("Daily card %s", type(e).__name__)
            return self.text(chat, caption)
