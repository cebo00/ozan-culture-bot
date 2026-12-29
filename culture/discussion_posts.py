"""Weekend editorial discussions, independent of quiz scores and film posts.

The only destination is the owner's public Ozanlar channel. The dated editorial
queue is plain text on a dedicated branch, so preparing a fresh topic does not
redeploy or restart the bot. A bundled queue is available during GitHub outages.
"""
import hashlib
import json
import logging
import os
import re
import unicodedata
from datetime import date, datetime
from html import escape
from pathlib import Path
from time import time
from zoneinfo import ZoneInfo

import requests
from pymongo.errors import DuplicateKeyError
from telebot.apihelper import ApiTelegramException

log = logging.getLogger(__name__)
BAKU = ZoneInfo("Asia/Baku")
CHANNEL = "@ozanlaraz"
# This is the exact public discussion invitation supplied for the channel post.
CHAT_LINK = "https://t.me/+4fooufs6tQUzNTEy"
QUEUE_URL = ("https://raw.githubusercontent.com/cebo00/ozan-culture-bot/"
             "editorial/discussion-topics/data/discussion_schedule.json")
LOCAL = Path(__file__).resolve().parents[1] / "data/discussion_schedule.json"
START = date(2027, 1, 1)
FIRST_LINE = "Salam, hər vaxtınız xeyir, əziz kanal üzvləri💫"
TIME_LINE = "⏰ Saat: 22:00~23:00"
LINK_TEXT = "Müzakirə chatda olacaq."
LAST_LINE = "✍🏻Gələcək həftə üçün mövzu tövsiyələrinizi şərhə qeyd edin🫠"


def enabled():
    return os.getenv("CULTURE_DISCUSSION_POSTS", "1").strip().lower() not in {
        "0", "false", "off", "no"
    }


def slot(now):
    local = datetime.fromtimestamp(now, BAKU)
    if local.date() >= START and local.weekday() in (4, 5, 6) and local.hour == 18:
        return local.date().isoformat()
    return None


def valid_topic(text):
    # Only a single neutral, plain-text Azerbaijani discussion question. No
    # links, markup, mentions, multiline template overrides, or control codes.
    return (isinstance(text, str) and 30 <= len(text) <= 340 and
            text == text.strip() and text.endswith("?") and
            not re.search(r"[<>@\n\r\t]|https?://|www\.|t\.me/", text, re.I) and
            all(not unicodedata.category(c).startswith("C") for c in text))


def fingerprint(text):
    plain = "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())
    return hashlib.sha256(plain.encode("utf-8")).hexdigest()


def local_queue():
    return json.loads(LOCAL.read_text(encoding="utf-8"))


def scheduled_topics():
    # Fixed HTTPS endpoint, no redirects, bounded read; remote content is data,
    # never interpreted as markup, a command, or another destination.
    try:
        with requests.get(QUEUE_URL, timeout=(3, 5), stream=True, allow_redirects=False) as response:
            if response.status_code != 200:
                return {}
            data = bytearray()
            for part in response.iter_content(16384):
                data.extend(part)
                if len(data) > 512_000:
                    return {}
            raw = json.loads(data)
        return raw.get("scheduled", {}) if isinstance(raw, dict) and isinstance(raw.get("scheduled"), dict) else {}
    except (OSError, ValueError, requests.RequestException):
        log.warning("Discussion queue unavailable; using local editorial reserve")
        return {}


def greeting_style(text):
    # Match the reference's serif mathematical italic greeting without
    # changing Azerbaijani-specific letters. Native italic covers those.
    def glyph(c):
        if "A" <= c <= "Z":
            return chr(0x1D434 + ord(c) - ord("A"))
        if "a" <= c <= "z":
            return "ℎ" if c == "h" else chr(0x1D44E + ord(c) - ord("a"))
        return c
    return "".join(map(glyph, text))


def payload(topic):
    if not valid_topic(topic):
        raise ValueError("Invalid discussion topic")
    return "\n\n".join([
        f"<i>{greeting_style(FIRST_LINE)}</i>",
        "📝 Günün müzakirə mövzusu:",
        f"<i>{escape(topic)}</i>",
        TIME_LINE,
        f'💬<a href="{CHAT_LINK}">{LINK_TEXT}</a>',
        LAST_LINE,
    ])


def preview(bot, chat, *, clock=time):
    """Private, explicitly requested sample; never reserves a publication slot."""
    if type(chat) is not int or chat <= 0:
        return None
    today = datetime.fromtimestamp(clock(), BAKU).date().isoformat()
    book = local_queue()
    remote = scheduled_topics()
    dated = {**book.get("scheduled", {}), **remote}
    topic = next((dated[key] for key in sorted(dated)
                  if key >= today and valid_topic(dated[key])), book["fallback"][0])
    return bot.send_message(chat, payload(topic),
                            parse_mode="HTML", disable_web_page_preview=True)


class DiscussionPosts:
    def __init__(self, db, bot, clock=time, queue=scheduled_topics):
        self.events = db.channel_posts
        self.bot, self.clock, self.queue = bot, clock, queue
        self.check_at = 0
        self.allowed = False

    def permission(self, now):
        from health import record_discussion_permission
        if not enabled():
            record_discussion_permission("disabled")
            return False
        if now < self.check_at:
            return self.allowed
        self.check_at = now + 300
        try:
            member = self.bot.get_chat_member(CHANNEL, self.bot.get_me().id)
            self.allowed = member.status == "creator" or (
                member.status == "administrator" and getattr(member, "can_post_messages", False) is True
            )
            record_discussion_permission("ready" if self.allowed else "admin_required")
        except Exception:
            self.allowed = False
            record_discussion_permission("unavailable")
        return self.allowed

    def select(self, day):
        book = local_queue()
        remote = self.queue()
        seen = set(self.events.distinct("topic_hash", {"_id": {"$regex": "^discussion:"}}))
        # Record the hash as soon as a slot is prepared. Even ambiguous sends
        # never reuse a question, nor does fallback cycle after exhaustion.
        choices = [remote.get(day), book.get("scheduled", {}).get(day), *book.get("fallback", [])]
        for text in choices:
            if valid_topic(text) and fingerprint(text) not in seen:
                return text
        return None

    def prepare(self, day):
        topic = self.select(day)
        if topic is None:
            return None
        event = {
            "_id": f"discussion:{day}", "state": "ready", "topic": topic,
            "topic_hash": fingerprint(topic),
        }
        try:
            self.events.insert_one(event.copy())
            return event
        except DuplicateKeyError:
            return None

    def deliver(self, event):
        now = self.clock()
        key = event["_id"]
        day = slot(now)
        if not enabled() or not day or key != f"discussion:{day}" or event.get("retry_at", 0) > now:
            return
        if not self.events.update_one({"_id": key, "state": "ready"},
                                      {"$set": {"state": "sending"}}).modified_count:
            return
        try:
            result = self.bot.send_message(CHANNEL, payload(event["topic"]),
                                           parse_mode="HTML", disable_web_page_preview=True)
            if not result.message_id:
                raise RuntimeError("Missing Telegram message ID")
        except ApiTelegramException as exc:
            if exc.error_code == 429:
                try:
                    delay = max(1, int(exc.result_json.get("parameters", {}).get("retry_after", 30))) + 1
                except (ValueError, TypeError, AttributeError):
                    delay = 31
                changes = {"state": "ready", "retry_at": self.clock() + delay}
            else:
                changes = {"state": "unknown"}
            self.events.update_one({"_id": key, "state": "sending"}, {"$set": changes})
            return
        except Exception as exc:
            log.warning("Discussion delivery ambiguous: %s", type(exc).__name__)
            self.events.update_one({"_id": key, "state": "sending"}, {"$set": {"state": "unknown"}})
            return
        self.events.update_one({"_id": key, "state": "sending"}, {"$set": {
            "state": "done", "retry_at": 0, "done_message_id": result.message_id,
        }})

    def tick(self):
        from health import record_discussion_status
        try:
            now = self.clock()
            if not self.permission(now):
                return
            day = slot(now)
            if day is None:
                return
            event = self.events.find_one({"_id": f"discussion:{day}"}) or self.prepare(day)
            if event and event["state"] == "ready":
                self.deliver(event)
        finally:
            event = self.events.find_one({"_id": {"$regex": "^discussion:"}},
                                         {"state": 1}, sort=[("_id", -1)])
            record_discussion_status(event["_id"].split(":", 1)[1] if event else "",
                                     event.get("state", "") if event else "")
