"""Durable, independent channel editorial and weekly Culture rankings."""
import json
import logging
import os
from datetime import datetime, timedelta
from html import escape
from io import BytesIO
from pathlib import Path
from time import time
from zoneinfo import ZoneInfo

from pymongo.errors import DuplicateKeyError
from telebot.apihelper import ApiTelegramException

from culture.film_posters import MANIFEST, cached_digests, read_remote
from games.cultural_game.league import standings

log = logging.getLogger(__name__)
BAKU = ZoneInfo("Asia/Baku")
CHANNEL = "@ozanlaraz"
EDITORIAL = Path(__file__).resolve().parents[1] / "data/weekly_films.json"


def enabled(kind):
    return os.getenv("CULTURE_" + kind.upper() + "_POSTS", "1").strip().lower() not in {"0", "false", "off", "no"}


def slot(now):
    local = datetime.fromtimestamp(now, BAKU)
    if local.hour == 15 and local.weekday() in (0, 1):
        return ("top3" if local.weekday() == 0 else "film", local.date().isoformat())
    return None


def catalog():
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    rows = json.loads(EDITORIAL.read_text(encoding="utf-8"))
    bank = {q["_id"]: q for q in json.loads((EDITORIAL.parent / "cultural_questions.json").read_text(encoding="utf-8"))}
    assert len(rows) == len({r["qid"] for r in rows}) == 52
    return [{**manifest[r["qid"]], **r,
             "display_title": bank[r["qid"]]["answers"]["title"][0]} for r in rows
            if r["qid"] in manifest and "movie_id" in manifest[r["qid"]]
            and manifest[r["qid"]].get("title_free_reviewed") is True
            and manifest[r["qid"]].get("title") == r["expected_title"]
            and manifest[r["qid"]].get("year") == r["expected_year"]]


def film_payload(row):
    title = f"{row['title']} ({row['year']})"
    local_title = f"{row.get('display_title', row['title'])} ({row['year']})"
    return (f"🎬 <b>{escape(title)}</b>\nAfişa: TMDB",
            f"<b>{escape(local_title)}</b>\n\n{escape(row['body'])}\n\n#film")


def preview(bot, chat):
    """Explicitly requested private preview, never posts to the public channel."""
    if type(chat) is not int or chat <= 0:
        return
    for row in catalog()[:3]:
        try:
            data = read_remote(row["poster_path"], row["sha256"])
        except (OSError, ValueError):
            continue
        caption, text = film_payload(row)
        with BytesIO(data) as stream:
            stream.name = "film.jpg"
            bot.send_photo(chat, stream, caption=caption, parse_mode="HTML")
        return bot.send_message(chat, text, parse_mode="HTML", disable_web_page_preview=True)
    return bot.send_message(chat, "Afişa hazırda açılmadı. Bir az sonra yenidən yoxla.", parse_mode="HTML")


class WeeklyPosts:
    def __init__(self, db, bot, clock=time):
        self.db, self.bot, self.clock = db, bot, clock
        self.events = db.channel_posts
        self.check_at = 0
        self.allowed = False

    def permission(self, now):
        if now < self.check_at:
            return self.allowed
        from health import record_channel_posts
        self.check_at = now + 300
        if not (enabled("film") or enabled("top3")):
            self.allowed = False
            record_channel_posts("disabled")
            return False
        try:
            me = self.bot.get_me()
            member = self.bot.get_chat_member(CHANNEL, me.id)
            self.allowed = member.status == "creator" or (
                member.status == "administrator" and getattr(member, "can_post_messages", False) is True
            )
            record_channel_posts("ready" if self.allowed else "admin_required")
        except Exception:
            self.allowed = False
            record_channel_posts("unavailable")
        return self.allowed

    def tick(self):
        try:
            self.run_due()
        finally:
            # Only publication date and delivery state, no participant identifiers.
            from health import record_weekly_status
            for kind in ("film", "top3"):
                latest = self.events.find_one({"_id": {"$regex": "^" + kind + ":"}},
                                              {"state": 1}, sort=[("_id", -1)])
                record_weekly_status(kind,
                                     latest["_id"].split(":", 1)[1] if latest else "",
                                     latest.get("state", "") if latest else "")

    def run_due(self):
        now = self.clock()
        if not self.permission(now):
            return
        scheduled = slot(now)
        if not scheduled:
            return
        kind, day = scheduled
        if not enabled(kind):
            return
        key = f"{kind}:{day}"
        event = self.events.find_one({"_id": key})
        if event is None:
            if kind == "film":
                event = self.prepare_film(key)
            else:
                event = self.prepare_top(key, now)
            if event is None:
                return
        if event["state"] == "ready" and event.get("retry_at", 0) <= now:
            if kind == "film":
                if self.photo(event):
                    # The second send is safe only once the photo id is committed.
                    event = self.events.find_one({"_id": key})
            else:
                self.deliver(event, "ready", "done", lambda: self.bot.send_message(
                    CHANNEL, event["text"], parse_mode="HTML", disable_web_page_preview=True))
        if kind == "film" and event["state"] == "photo_sent" and event.get("retry_at", 0) <= now:
            self.deliver(event, "photo_sent", "done", lambda: self.bot.send_message(
                CHANNEL, event["text"], parse_mode="HTML", disable_web_page_preview=True))

    def insert(self, event):
        try:
            self.events.insert_one(event.copy())
            return event
        except DuplicateKeyError:
            return None

    def prepare_film(self, key):
        rows = catalog()
        if not rows:
            return None
        seen = set(self.events.distinct("qid", {"state": {"$in": ["done", "photo_sent", "sending", "unknown"]}}))
        unused = [r for r in rows if r["qid"] not in seen]
        cache = cached_digests()
        if not unused:
            # After all 52 have been sent, choose the least recently published.
            last = {}
            for event in self.events.find({"qid": {"$exists": True}}, {"qid": 1}):
                last[event["qid"]] = max(event["_id"], last.get(event["qid"], ""))
            unused = sorted(rows, key=lambda r: last.get(r["qid"], ""))
        else:
            # First pass prefers already-cached artwork, without repeating films.
            unused.sort(key=lambda r: r["sha256"] not in cache)
        for r in unused[:3]:
            try:
                # Verify exact bytes before choosing the editorial slot. No Telegram calls yet.
                read_remote(r["poster_path"], r["sha256"])
            except (OSError, ValueError):
                continue
            caption, text = film_payload(r)
            return self.insert({"_id": key, "state": "ready", "qid": r["qid"],
                                "path": r["poster_path"], "sha": r["sha256"],
                                "caption": caption, "text": text})
        return None

    def prepare_top(self, key, now):
        end = datetime.fromtimestamp(now, BAKU).replace(hour=0, minute=0, second=0, microsecond=0)
        start = end - timedelta(days=7)
        rows = standings(self.db, period="week", now=(end - timedelta(seconds=1)).timestamp())[:3]
        if len(rows) < 3:
            return self.insert({"_id": key, "state": "skipped"})
        lines = [f"{medal} {escape(str(r.get('name') or 'Oyunçu')[:80])} · {int(r['score'])} xal"
                 for medal, r in zip(("🥇", "🥈", "🥉"), rows)]
        text = ("🏆 <b>Ozan Liqası · Həftənin Top-3 oyunçusu</b>\n"
                f"{start:%d.%m}–{end - timedelta(days=1):%d.%m.%Y}\n\n"
                + "\n".join(lines) + "\n\nTəbriklər! ✨")
        return self.insert({"_id": key, "state": "ready", "text": text})

    def photo(self, event):
        try:
            data = read_remote(event["path"], event["sha"])
        except (OSError, ValueError):
            self.events.update_one({"_id": event["_id"], "state": "ready"},
                                   {"$set": {"retry_at": self.clock() + 60}})
            return False
        stream = BytesIO(data)
        stream.name = "film.jpg"
        return self.deliver(event, "ready", "photo_sent", lambda: self.bot.send_photo(
            CHANNEL, stream, caption=event["caption"], parse_mode="HTML"))

    def deliver(self, event, expected, next_state, send):
        # A pre-send durable claim prevents duplicate posts even if Telegram accepted
        # a request but the network response (or Mongo commit) was lost. A crash while
        # "sending" intentionally suppresses retrial; Telegram has no idempotency key.
        key = event["_id"]
        scheduled = slot(self.clock())
        if not scheduled or key != ":".join(scheduled):
            return False
        claim = self.events.update_one({"_id": key, "state": expected}, {"$set": {"state": "sending"}})
        if not claim.modified_count:
            return False
        try:
            result = send()
            msg_id = result.message_id
            if not msg_id:
                raise RuntimeError("No Telegram message ID")
        except ApiTelegramException as exc:
            if exc.error_code == 429:
                try:
                    delay = max(1, int(exc.result_json.get("parameters", {}).get("retry_after", 30))) + 1
                except (ValueError, TypeError, AttributeError):
                    delay = 31
                self.events.update_one({"_id": key, "state": "sending"}, {"$set": {
                    "state": expected, "retry_at": self.clock() + delay}})
            else:
                self.events.update_one({"_id": key, "state": "sending"}, {"$set": {"state": "unknown"}})
                log.warning("Weekly channel post rejected: HTTP %s", exc.error_code)
            return False
        except Exception as exc:
            self.events.update_one({"_id": key, "state": "sending"}, {"$set": {"state": "unknown"}})
            log.warning("Weekly channel delivery ambiguous: %s", type(exc).__name__)
            return False
        self.events.update_one({"_id": key, "state": "sending"}, {"$set": {
            "state": next_state, "retry_at": 0, next_state + "_message_id": msg_id}})
        return True
