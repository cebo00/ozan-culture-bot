import logging
from hashlib import sha256
from html import escape
from threading import RLock

from pymongo.errors import PyMongoError
from telebot.apihelper import ApiException, ApiTelegramException
from telebot.types import InlineKeyboardButton as Button
from telebot.types import InlineKeyboardMarkup as Keyboard

from config import ROOT, USERNAME
from games.cultural_game.models import CATEGORIES, LOBBY_SECONDS, primary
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
    def invitation(g, *, closed=False):
        subjects = (
            "Qarışıq"
            if len(g["categories"]) == len(CATEGORIES)
            else " · ".join(CATEGORIES[k] for k in g["categories"])
        )
        status = "Qeydiyyat bağlandı" if closed else f"Qeydiyyat · {LOBBY_SECONDS} san."
        members = g["members"]
        head = (
            f"<b>Ozanlar Culture</b> · {subjects}\n"
            f"{len(g['questions'])} tur · {status}\n\n"
            f"👥 <b>İştirakçılar · {len(members)}</b>"
        )
        # Leave room for the overflow notice within Telegram's 1024-unit caption.
        # Keep the newest arrivals visible, in their original order.
        budget = 960 - len(head.encode("utf-16-le")) // 2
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
            if not closed:
                head += " · /culturelist"
        keyboard = (
            None
            if closed
            else Keyboard().row(Button("Qoşul", callback_data=f"lobby:{g['sid']}:join"))
        )
        return "\n".join([head, *reversed(lines)]), keyboard

    def invite(self, chat, g):
        caption, keyboard = self.invitation(g)
        try:
            return self.photo(
                chat, {"file": "avatar.jpg"}, caption, keyboard, avatar=True
            )
        except (ApiException, OSError, ValueError, PyMongoError) as e:
            log.warning("Invitation fallback %s", type(e).__name__)
            return self.text(chat, caption, keyboard)

    def update_invite(self, g, *, closed=False):
        """Edit the original caption or its text fallback. Return a retry delay."""
        if not g.get("invite_id"):
            return 0
        body, keyboard = self.invitation(g, closed=closed)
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

    def close_invite(self, g):
        self.update_invite(g, closed=True)

    def prompt(self, chat, q, caption, game=None):
        keyboard = None
        if game and game.get("members"):
            url = f"https://t.me/{USERNAME}?start=q_{game['sid']}_{game['index']}"
            keyboard = Keyboard().row(Button("🔒 Gizli cavab yaz", url=url))
        media = q.get("media")
        if media and media.get("clue", True):
            try:
                return self.photo(chat, media, caption, keyboard)
            except (ApiException, OSError, ValueError, PyMongoError) as e:
                log.warning("Using text clue %s", type(e).__name__)
        return self.text(chat, caption, keyboard)

    def photo(self, chat, media, caption, keyboard=None, *, avatar=False):
        path = ROOT / "assets/avatar.jpg" if avatar else media_path(media)
        key = sha256(path.read_bytes()).hexdigest()
        with self.locks[int(key[:6], 16) % len(self.locks)]:
            stored = self.cache.find_one({"_id": key})
            if stored:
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
            with path.open("rb") as f:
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

    def reveal(self, chat, q, awards):
        winners = sorted(
            (v for k, v in awards.items() if k == "main" or k.startswith("main:")),
            key=lambda v: (-v["points"], v["at"]),
        )
        heading = (
            f"✦ Düzgün cavab verənlər · {len(winners)}"
            if winners
            else "⏳ Vaxt bitdi. Düzgün cavab olmadı."
        )
        parts = [heading, f"<b>{escape(primary(q))}</b>"]
        for event in winners[:6]:
            parts.append(f"{escape(event['name'][:28])}  +{event['points']} xal")
        if len(winners) > 6:
            parts.append(f"və daha {len(winners) - 6} iştirakçı")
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
        caption = "\n".join(parts)
        try:
            if winners:
                return self.bot.send_photo(
                    chat, result_card(q, winners), caption=caption
                )
            if media and not media.get("clue", True):
                return self.photo(chat, media, caption)
        except (ApiException, OSError, ValueError, PyMongoError) as e:
            log.warning("Optional visual %s", type(e).__name__)
        return self.text(chat, caption)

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
