from datetime import datetime
from html import escape
from random import choice
from threading import RLock
from time import time
from zoneinfo import ZoneInfo

from pymongo.errors import DuplicateKeyError

from config import BRAND

KINDS = {
    "sitat": "Günün sitatı",
    "fakt": "Günün faktı",
    "tovsiye": "Tövsiyə",
    "tapmaca": "Tapmaca",
}


class Culture:
    def __init__(self, db, io, cfg, clock=time):
        self.db, self.io, self.zone, self.clock = db, io, ZoneInfo(cfg.zone), clock
        self.locks = [RLock() for _ in range(83)]

    def now(self):
        return datetime.fromtimestamp(self.clock(), self.zone)

    def choose(self, chat, kind="fakt"):
        kind = kind or "fakt"
        pool = list(self.db.cultural_content.find({"enabled": True, "kind": kind}))
        if not pool:
            return None
        key = f"{chat}:{kind}"
        old = self.db.content_history.find_one({"_id": key}) or {}
        date = self.now().date().isoformat()
        available = {item["_id"]: item for item in pool}
        seen = [key for key in old.get("seen", []) if key in available]
        unused = list(available.keys() - set(seen))
        # After the first random cycle, move the oldest ID to the end.
        # Manual requests and scheduled facts share this per-chat queue.
        item = available[choice(unused) if unused else seen.pop(0)]
        self.db.content_history.update_one(
            {"_id": key},
            {
                "$set": {
                    "date": date,
                    "last": item["_id"],
                    "seen": [*seen, item["_id"]],
                    "item": item,
                }
            },
            upsert=True,
        )
        return item

    def send(self, chat, kind=None, automatic=False):
        with self.locks[chat % len(self.locks)]:
            kind = "fakt" if automatic or not kind else kind
            day = self.now().date().isoformat()
            if automatic and self.db.content_history.find_one(
                {"_id": f"auto:{chat}:{day}"}
            ):
                return
            item = self.choose(chat, kind)
            if not item:
                if not automatic:
                    self.io.text(
                        chat,
                        "Bu bölmədə hələ paylaşım yoxdur. Daha sonra yenidən yoxlayın.",
                    )
                return
            if automatic:
                # Claim before sending. Never re-send an ambiguous delivery on restart.
                try:
                    self.db.content_history.insert_one(
                        {"_id": f"auto:{chat}:{day}", "content": item["_id"]}
                    )
                except DuplicateKeyError:
                    return
                self.db.group_settings.update_one(
                    {"_id": chat}, {"$set": {"last_daily": day}}
                )
            title = KINDS[kind]
            body = f"📜 <b>{title}</b>\n\n{escape(item['text'])}"
            if item.get("answer"):
                body += f"\n\nCavab · <tg-spoiler>{escape(item['answer'])}</tg-spoiler>"
            if item.get("source_url"):
                body += f'\n\n<a href="{escape(item["source_url"])}">Mənbə</a>'
            body += f"\n\n{BRAND}"
            if kind == "fakt":
                return self.io.daily(chat, item, body)
            return self.io.text(chat, body)
