"""Persisted finite-state machine. Transport and clock are replaceable in tests."""

import logging
from html import escape
from threading import RLock
from time import time
from uuid import uuid4

from pymongo.errors import DuplicateKeyError

from . import hints, scoring
from .answer_validator import match
from .models import CATEGORIES, PROMPTS, Match, aliases
from .questions import choose, refresh_clue

log = logging.getLogger(__name__)
ACTIVE = ("sending", "question", "reveal", "pause")


class Engine:
    def __init__(self, db, io, cfg, clock=time):
        self.db, self.games, self.io, self.cfg, self.clock = (
            db,
            db.cultural_games,
            io,
            cfg,
            clock,
        )
        self.locks = [RLock() for _ in range(257)]

    def lock(self, chat):
        return self.locks[chat % len(self.locks)]

    def start(self, chat, host, categories):
        with self.lock(chat):
            if self.games.find_one(
                {"_id": chat, "phase": {"$in": list(ACTIVE)}}, {"_id": 1}
            ):
                return "Qrupda artıq oyun gedir."
            opts = self.db.group_settings.find_one({"_id": chat}) or {}
            count = max(1, min(int(opts.get("rounds", 10)), 30))
            questions = choose(self.db, chat, categories, count)
            if not questions:
                return "Bu mövzuda hələ sual yoxdur."
            g = {
                "_id": chat,
                "host": host,
                "sid": uuid4().hex,
                "rev": 0,
                "phase": "sending",
                "categories": list(categories),
                "questions": questions,
                "index": 0,
                "due": self.clock(),
                "duration": self.cfg.duration,
                "schedule": list(self.cfg.hints) if opts.get("hints", True) else [],
                "awards": {},
                "players": {},
            }
            try:
                self.games.replace_one(
                    {"_id": chat, "phase": {"$in": ["done", "stopped", "invalid"]}},
                    g,
                    upsert=True,
                )
            except DuplicateKeyError:
                return "Qrupda artıq oyun gedir."
            self.tick(chat)
            return ""

    def save(self, g, **changes):
        prev = g["rev"]
        g.update(**changes, rev=prev + 1)
        return bool(
            self.games.replace_one(
                {"_id": g["_id"], "sid": g["sid"], "rev": prev}, g
            ).matched_count
        )

    def archive(self, g):
        scoring.sync(self.db, g)
        q = g["questions"][g["index"]]
        self.db.cultural_history.update_one(
            {"_id": f"{g['sid']}:{g['index']}"},
            {
                "$setOnInsert": {
                    "session": g["sid"],
                    "chat": g["_id"],
                    "ended": self.clock(),
                    "question": q["_id"],
                    "awards": g["awards"],
                    "players": list(g["players"]),
                    "hint": g.get("hint", 0),
                }
            },
            upsert=True,
        )

    def stop(self, chat, uid, admin):
        with self.lock(chat):
            g = self.games.find_one({"_id": chat, "phase": {"$in": list(ACTIVE)}})
            if not g:
                return "Aktiv oyun yoxdur."
            if uid != g["host"] and not admin:
                return (
                    "Yalnız oyunu başladan şəxs və ya qrup inzibatçısı dayandıra bilər."
                )
            self.archive(g)
            if self.save(g, phase="stopped"):
                return "Oyun dayandırıldı.\n" + scoring.board(self.db, session=g["sid"])
            return "Oyun dəyişdi. Yenidən cəhd edin."

    def answer(self, chat, player, text, message_id=None, sent=None):
        with self.lock(chat):
            g = self.games.find_one({"_id": chat, "phase": "question"})
            if not g:
                return
            now = self.clock()
            if message_id is not None and message_id <= g["last_id"]:
                return
            if sent and sent < int(g["started"]):
                return
            if now >= g["deadline"]:
                self.tick(chat)
                return
            q = g["questions"][g["index"]]
            result = match(text, aliases(q), self.cfg.threshold)
            key = str(player.uid)
            # Store participation once, never ordinary group message bodies.
            if key not in g["players"]:
                g["players"][key] = {"name": player.name, "at": now}
            elif result == Match.WRONG:
                return
            if message_id is not None:
                g["last_id"] = message_id
            if result != Match.CORRECT:
                notify = result == Match.PARTIAL and now - g.get("clarified", -100) > 6
                if notify:
                    g["clarified"] = now
                if self.save(g) and notify:
                    self.io.text(chat, "Bir az daha dəqiq yazın.")
                return
            g["awards"]["main"] = {
                "user": player.uid,
                "name": player.name,
                "points": scoring.main_points(g["hint"]),
                "at": now,
            }
            # Claim the round before any Telegram I/O. Recovery can replay the ledger.
            if self.save(g, phase="reveal", due=now):
                self.tick(chat)

    def tick(self, chat):
        with self.lock(chat):
            g = self.games.find_one({"_id": chat})
            if not g or g.get("phase") in ("stopped", "done", "invalid"):
                return
            try:
                if g["phase"] not in ACTIVE:
                    raise ValueError
                now = self.clock()
                if now < g["due"]:
                    return
                self._step(g, now)
            except (KeyError, IndexError, ValueError, TypeError) as exc:
                log.error("Invalid session %s (%s)", chat, type(exc).__name__)
                self.games.update_one(
                    {"_id": chat, "rev": g.get("rev")}, {"$set": {"phase": "invalid"}}
                )
                self.io.text(
                    chat, "Oyunun məlumatı zədələnib. Yeni oyun başlada bilərsiniz."
                )

    def _step(self, g, now):
        chat = g["_id"]
        phase = g["phase"]
        q = g["questions"][g["index"]]
        if phase == "pause":
            idx = g["index"] + 1
            if idx >= len(g["questions"]):
                result = scoring.board(self.db, session=g["sid"])
                if self.save(g, phase="done"):
                    self.io.text(chat, result)
                return
            if self.save(g, phase="sending", index=idx, players={}, awards={}, due=now):
                self.tick(chat)
            return
        if phase == "sending":
            # Existing groups keep the timing already announced for the current turn.
            g["duration"] = self.cfg.duration
            g["schedule"] = list(self.cfg.hints) if g["schedule"] else []
            refresh_clue(q)
            title = f"{CATEGORIES[q['category']]} · {g['index'] + 1}/{len(g['questions'])} · {g['duration']} san."
            ask = PROMPTS[q["category"]]
            prompt = f"<b>{title}</b>\n\n{escape(q['text'])}\n\n✍️ {ask}"
            if not self.save(g, due=now + 15):
                return
            msg = self.io.prompt(chat, q, prompt)
            if not msg:
                attempts = g.get("retry", 0) + 1
                self.save(
                    g, retry=attempts, phase="stopped" if attempts >= 3 else "sending"
                )
                return
            start = self.clock()
            g.update(
                hint=0,
                deadline=start + g["duration"],
                started=start,
                last_id=msg.message_id,
                retry=0,
            )
            self.save(g, phase="question", due=hints.next_due(g))
            return
        if phase == "question" and now < g["deadline"]:
            n = hints.level(g["schedule"], now - g["started"])
            if n > g["hint"]:
                if self.io.text(chat, f"💡 İpucu {n} · {escape(q['hints'][n - 1])}"):
                    g["hint"] = n
                    self.save(g, due=hints.next_due(g))
                else:
                    self.save(g, due=min(now + 3, g["deadline"]))
            return
        # Archive before advancing. A crash can replay the same immutable award IDs.
        self.archive(g)
        if self.save(g, phase="pause", due=now + 5):
            self.io.reveal(chat, q, g["awards"])
            self.save(g, due=self.clock() + 5)

    def recover(self):
        for g in self.games.find({"phase": {"$nin": ["stopped", "done", "invalid"]}}):
            try:
                if g["phase"] not in (*ACTIVE, "bonus") or not isinstance(
                    g["due"], (float, int)
                ):
                    raise ValueError
                q = g["questions"][g["index"]]
                if (
                    not q["answers"]
                    or not g["sid"]
                    or not isinstance(g["rev"], int)
                    or not isinstance(g["host"], int)
                ):
                    raise ValueError
                if g["phase"] in ("question", "bonus") and not (
                    isinstance(g["started"], (float, int))
                    and isinstance(g["deadline"], (float, int))
                    and g["started"] < g["deadline"]
                    and g["due"] <= g["deadline"]
                    and isinstance(g["last_id"], int)
                    and 0 <= g["hint"] <= len(g["schedule"]) <= 3
                ):
                    raise ValueError
                # A previous release could leave a bonus window open. Keep any
                # existing awards and finish it without asking for another answer.
                if g["phase"] == "bonus" and not self.save(
                    g, phase="reveal", due=self.clock()
                ):
                    continue
                if g["phase"] in ("question", "reveal", "pause"):
                    scoring.sync(self.db, g)
                if g["phase"] == "sending":
                    self.save(g, due=self.clock())
                self.tick(g["_id"])
            except (KeyError, IndexError, TypeError, ValueError):
                log.error("Corrupt game %s", g["_id"])
                self.games.update_one({"_id": g["_id"]}, {"$set": {"phase": "invalid"}})
