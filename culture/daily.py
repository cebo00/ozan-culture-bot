from datetime import datetime
from html import escape
from random import choice
from threading import RLock
from time import time
from zoneinfo import ZoneInfo

from pymongo.errors import DuplicateKeyError

KINDS = {
    "sitat": "Günün sitatı",
    "fakt": "Mədəniyyət faktı",
    "tovsiye": "Tövsiyə",
    "tapmaca": "Tapmaca",
}


class Culture:
    def __init__(self, db, io, cfg, clock=time):
        self.db, self.io, self.zone, self.clock = db, io, ZoneInfo(cfg.zone), clock
        self.locks = [RLock() for _ in range(83)]

    def now(self):
        return datetime.fromtimestamp(self.clock(), self.zone)

    def choose(self, chat, kind):
        pool = list(
            self.db.cultural_content.find(
                {"enabled": True, **({"kind": kind} if kind else {})}
            )
        )
        if not pool:
            return None
        key = f"{chat}:{kind or 'daily'}"
        old = self.db.content_history.find_one({"_id": key}) or {}
        date = self.now().date().isoformat()
        if not kind and old.get("date") == date and old.get("item"):
            return old["item"]
        seen = old.get("seen", [])
        unused = [r for r in pool if r["_id"] not in seen]
        if not unused:
            seen = []
            unused = [r for r in pool if r["_id"] != old.get("last")] or pool
        item = choice(unused)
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
            item = self.choose(chat, kind)
            if not item:
                if not automatic:
                    self.io.text(
                        chat,
                        "Bu bölmədə hələ paylaşım yoxdur. Daha sonra yenidən yoxlayın.",
                    )
                return
            if automatic:
                day = self.now().date().isoformat()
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
            title = KINDS[item["kind"]] if kind else "Günün mədəniyyəti"
            body = f"📜 <b>{title}</b>\n\n{escape(item['text'])}"
            if item.get("answer"):
                body += f"\n\nCavab · <tg-spoiler>{escape(item['answer'])}</tg-spoiler>"
            if item.get("source_url"):
                body += f'\n\n<a href="{escape(item["source_url"])}">Mənbə</a>'
            body += "\n\nOzanlar Derneyi"
            if not kind:
                return self.io.daily(chat, item, body)
            return self.io.text(chat, body)
