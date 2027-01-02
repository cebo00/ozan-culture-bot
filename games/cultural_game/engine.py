"""Persisted finite-state machine. Transport and clock are replaceable in tests."""

import logging
from html import escape
from threading import RLock
from time import time
from uuid import uuid4

from pymongo.errors import DuplicateKeyError

from culture.film_posters import cached_digests, poster_caption
from culture.delivery import PromptDeferred
from culture.visual_media import requires_image, ready as visual_ready

from . import hints, scoring
from .answer_validator import match, normalize
from .models import ANSWER_WINDOW, NEW_MODES, PROMPTS, Match, aliases, category_label
from .questions import RETIRED_IDS, choose, refresh_clue

log = logging.getLogger(__name__)
ACTIVE = ("lobby", "sending", "question", "reveal", "pause")
SOLVED_PAUSE = 3
ALL_ANSWERED_PAUSE = 2
POSTER_ATTEMPTS = 3
POSTER_COOLDOWN = 30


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

    def start(self, chat, host, categories, name="Oyunçu", *, listen=False, mode="classic"):
        with self.lock(chat):
            if self.games.find_one(
                {"_id": chat, "phase": {"$in": list(ACTIVE)}}, {"_id": 1}
            ):
                return "Qrupda artıq oyun gedir."
            if mode not in NEW_MODES:
                return "Yanlış oyun rejimi."
            opts = self.db.group_settings.find_one({"_id": chat}) or {}
            count = max(1, min(int(opts.get("rounds", 10)), 30))
            questions = choose(self.db, chat, categories, count, listen=listen, mode=mode)
            if not questions:
                return "Bu mövzuda hələ sual yoxdur."
            g = {
                "_id": chat,
                "host": host,
                "sid": uuid4().hex,
                "rev": 0,
                "phase": "lobby",
                "members": {},
                "categories": list(categories),
                "listen": listen,
                "mode": mode,
                "scoring_version": 2,
                "questions": questions,
                "index": 0,
                "duration": self.cfg.duration,
                "schedule": list(self.cfg.hints) if mode == "classic" and opts.get("hints", True) else [],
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
            msg = self.io.invite(chat, g)
            if not msg:
                self.save(g, phase="stopped")
                return "Dəvət göndərilmədi. /culture ilə yenidən sınayın."
            self.save(
                g,
                invite_id=msg.message_id,
                invite_photo=bool(getattr(msg, "photo", None)),
            )
            return ""

    def repost_invite(self, chat):
        """Move an open registration to the newest message, without restarting it."""
        with self.lock(chat):
            g = self.games.find_one({"_id": chat, "phase": "lobby"})
            if not g:
                return None
            old = dict(g)
            msg = self.io.invite(chat, g)
            if not msg:
                return "Panel yenilənmədi. Qeydiyyat əvvəlki paneldə açıqdır."
            g.pop("invite_refresh", None)
            g.pop("due", None)
            new = dict(g, invite_id=msg.message_id,
                       invite_photo=bool(getattr(msg, "photo", None)))
            if not self.save(g, invite_id=new["invite_id"],
                             invite_photo=new["invite_photo"], invite_edited=self.clock()):
                self.io.retire_invite(new)
                return "Qeydiyyat dəyişdi. Yenidən /culture yazın."
            if old.get("invite_id") != msg.message_id:
                self.io.retire_invite(old)
            return ""

    def lobby(self, chat, sid, player, action, admin=False):
        with self.lock(chat):
            query = {"_id": chat, "phase": "lobby"}
            if sid is not None:
                query["sid"] = sid
            g = self.games.find_one(query)
            if not g:
                return "Bu yarışa qeydiyyat bitib."
            uid = str(player.uid)
            members = g["members"]
            if action == "play":
                if not members:
                    return "Yarışa başlamaq üçün ən azı bir nəfər «Qoşul» düyməsinə basmalıdır."
                self.begin(g)
                return "Yarış başlayır!" if sid is not None else ""
            if action == "join":
                if uid in members:
                    return "Artıq qoşulmusunuz."
                members[uid] = player.name
                notice = f"Qoşuldunuz! İştirakçı sayı · {len(members)}"
            elif action == "leave":
                if uid not in members:
                    return "Bu yarışa qoşulmamısınız."
                del members[uid]
                notice = "Yarışdan ayrıldınız."
            else:
                return "Yanlış seçim."
            now = self.clock()
            refresh = max(
                now, g.get("invite_refresh", 0), g.get("invite_edited", 0) + 1.5
            )
            if not self.save(g, invite_refresh=refresh):
                return "Qeydiyyat dəyişdi. Yenidən cəhd edin."
            self.refresh_invite(g, now)
            return notice

    def refresh_invite(self, g, now):
        # Coalesce rapid joins without creating a timer per player.
        if "invite_refresh" not in g or now < g["invite_refresh"]:
            return
        delay = self.io.update_invite(g)
        if delay:
            g["invite_refresh"] = now + delay
        else:
            g.pop("invite_refresh")
        self.save(g, invite_edited=now)

    def begin(self, g):
        if self.save(g, phase="sending", due=self.clock()):
            self.io.close_invite(g)
            self.tick(g["_id"])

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
            lobby = g["phase"] == "lobby"
            if g["phase"] == "question" and (
                g.get("pending") or self.clock() >= g["deadline"]
            ):
                # A host stopping during the short closing window cannot void a correct guess.
                self._step(g, self.clock())
                g = self.games.find_one({"_id": chat})
            if g["phase"] in ("question", "reveal"):
                self.archive(g)
            if self.save(g, phase="stopped"):
                if lobby:
                    self.io.close_invite(g)
                    return "Qeydiyyat dayandırıldı."
                return "Oyun dayandırıldı.\n" + scoring.board(self.db, session=g["sid"])
            return "Oyun dəyişdi. Yenidən cəhd edin."

    @staticmethod
    def all_answered(g, uid=None):
        roster = g.get("members", {})
        players = set(g.get("players", {}))
        return bool(roster) and set(roster) <= (players | ({uid} if uid is not None else set()))

    def vote(self, chat, player, sid, index, choice, message_id):
        with self.lock(chat):
            uid = str(player.uid)
            # A process-local lock alone cannot serialize simultaneous votes from
            # different workers. Rank and store an accepted vote in the same
            # revision-checked MongoDB write; retry on conflict using fresh state.
            for _ in range(32):
                now = self.clock()
                query = {
                    "_id": chat, "phase": "question", "mode": "easy",
                    "sid": sid, "index": index, "last_id": message_id,
                    "deadline": {"$gt": now},
                }
                g = self.games.find_one(query)
                if not g:
                    return "Bu sual artıq aktiv deyil."
                if uid not in g.get("members", {}):
                    return "Bu yarışda qeydiyyatdan keçməmisiniz."
                if uid in g.get("players", {}):
                    return "Bu suala artıq cavab vermisiniz."
                q = g["questions"][index]
                if not 0 <= choice < len(q.get("choices", [])):
                    return "Yanlış variant."
                changes = {f"players.{uid}": {"name": player.name, "at": now}}
                if choice == q["correct_choice"]:
                    changes[f"pending.{uid}"] = {
                        "user": player.uid, "name": player.name,
                        "points": scoring.easy_points(len(g.get("pending", {}))), "at": now,
                    }
                all_voted = self.all_answered(g, uid)
                if all_voted:
                    changes.update(due=now)
                query.update(rev=g["rev"])
                query[f"players.{uid}"] = {"$exists": False}
                result = self.games.update_one(query, {"$set": changes, "$inc": {"rev": 1}})
                if result.matched_count:
                    if all_voted:
                        self.tick(chat)
                    return "Cavabınız qəbul edildi."
            return "Cavab qəbul edilmədi. Yenidən cəhd edin."

    def answer(self, chat, player, text, message_id=None, sent=None, *, route=None):
        """Record one participation per player, retaining valid retries until settlement."""
        with self.lock(chat):
            uid = str(player.uid)
            query = {
                "_id": chat,
                "phase": "question",
                "$or": [
                    {"members": {"$exists": False}},
                    {f"members.{uid}": {"$exists": True}},
                ],
                f"pending.{uid}": {"$exists": False},
            }
            if route is not None:
                query.update(sid=route["sid"], index=route["index"])
            g = self.games.find_one(query)
            if not g or g.get("mode") == "easy":
                return
            now = self.clock()
            if route is None and message_id is not None and message_id <= g["last_id"]:
                return
            if sent and sent < int(g["started"]):
                return
            if now >= g["deadline"]:
                self.tick(chat)
                return
            if not text or len(text) > 300 or not normalize(text):
                return
            q = g["questions"][g["index"]]
            result = match(text, aliases(q), self.cfg.threshold)
            changes = {}
            if uid not in g["players"]:
                changes[f"players.{uid}"] = {"name": player.name, "at": now}
            roster_classic = g.get("mode", "classic") == "classic" and bool(g.get("members"))
            close_now = roster_classic and self.all_answered(g, uid)
            if close_now:
                changes["due"] = now
            if result == Match.CORRECT:
                pending = g.get("pending", {})
                if not pending and not close_now:
                    # Preserve time for registered players who have not tried yet.
                    # Legacy Expert and old rosterless rounds keep the tie window.
                    ends = g["deadline"] if roster_classic else min(g["deadline"], now + ANSWER_WINDOW)
                    changes.update(deadline=ends, due=ends)
                if not roster_classic and g.get("members") and len(pending) + 1 == len(g["members"]):
                    close_now = True
                    changes["due"] = now
                changes[f"pending.{uid}"] = {
                    "user": player.uid,
                    "name": player.name,
                    "points": scoring.main_points(
                        g["hint"], legacy=g.get("mode") != "classic" or g.get("scoring_version") != 2
                    ),
                    "at": now,
                }
            if changes:
                # Atomic, narrow writes even in a busy group. Replays cannot overwrite
                # a player's first correct submission or reopen a closed round.
                query.update(sid=g["sid"], index=g["index"], deadline={"$gt": now})
                update = self.games.update_one(
                    query, {"$set": changes, "$inc": {"rev": 1}}
                )
                if close_now and update.matched_count:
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
                if g["phase"] == "lobby":
                    # Refresh pre-upgrade invitations once, discarding their auto-start timer.
                    if "due" in g:
                        g.pop("due")
                        g["invite_refresh"] = now
                    self.refresh_invite(g, now)
                    return
                answered = (
                    g["phase"] == "question"
                    and g.get("mode", "classic") in NEW_MODES
                    and self.all_answered(g)
                )
                if answered or now >= g["due"]:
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
                rows = scoring.totals(self.db, limit=None, session=g["sid"])
                # The game is complete; record tied winners idempotently before
                # the final state saves, so a restart cannot lose the achievement.
                scoring.record_game_winners(self.db, g["sid"], rows)
                if self.save(g, phase="done"):
                    self.io.final(chat, rows, len(g["questions"]))
                return
            if self.save(
                g,
                phase="sending",
                index=idx,
                players={},
                pending={},
                awards={},
                levelups=None,
                due=now,
            ):
                self.tick(chat)
            return
        if phase == "sending":
            # Saved sessions contain snapshots, including old questions not yet shown.
            if q["_id"] in RETIRED_IDS:
                used = {row["_id"] for row in g["questions"]}
                replacement = choose(self.db, chat, ["history"], 1, exclude=used, mode=g.get("mode", "classic"))
                if not replacement:
                    self.save(g, phase="stopped")
                    self.io.text(
                        chat, "Tarix sualı qalmadı. Yeni yarış üçün /culture yazın."
                    )
                    return
                q = g["questions"][g["index"]] = replacement[0]
            if requires_image(q) and not visual_ready(q):
                current = self.db.cultural_questions.find_one(
                    {"_id": q.get("parent", q["_id"]), "category": q["category"], "enabled": True}
                )
                if current and visual_ready(current):
                    q.update(media=current["media"], question_type="image")
                else:
                    self.replace_failed_poster(g, q)
                    return
            # Existing groups keep the timing already announced for the current turn.
            g["duration"] = self.cfg.duration
            g["schedule"] = list(self.cfg.hints) if g["schedule"] else []
            refresh_clue(q)
            # Telegram's native buttons use category-specific emoji rather than
            # arbitrary typefaces or per-category colors. Keep the category name
            # as its own bold header, separate from the compact round metadata.
            title = f"<b>{escape(category_label(q['category']))}</b>\n<i>{g['index'] + 1}/{len(g['questions'])} · {g['duration']} san.</i>"
            ask = escape(q.get("ask") or PROMPTS[q["category"]])
            prompt = f"{title}\n\n{escape(q['text'])}\n\n✍️ {ask}"
            if g.get("mode") == "easy":
                # Keep caption under Telegram's media limit, while the options
                # are available on their respective buttons.
                prompt = f"{title}\n\n{escape(q['text'][:700])}\n\n👇 Variantı seçin."
            if q.get("film_poster") and not q.get("ask"):
                prompt = f"{title}\n\n{poster_caption(q)}"
            if not self.save(g, due=now + 15):
                return
            try:
                msg = self.io.prompt(chat, q, prompt, game=g)
            except PromptDeferred as exc:
                from health import record_poster_retry
                record_poster_retry(exc.reason)
                # A network/flood limit is not a bad image. Keep the same
                # question and the original score; start its timer only after send.
                failures = g.get("telegram_waits", 0) + 1
                delay = exc.delay if exc.reason == "rate" else max(exc.delay, min(60, 5 * 2 ** min(failures, 4)))
                until = self.clock() + delay
                self.save(g, due=until, poster_wait_until=until, telegram_waits=failures)
                return
            if not msg:
                if q.get("film_poster") or requires_image(q):
                    self.replace_failed_poster(g, q)
                    return
                attempts = g.get("retry", 0) + 1
                self.save(
                    g, retry=attempts, phase="stopped" if attempts >= 3 else "sending"
                )
                return
            start = self.clock()
            g.pop("poster_wait_until", None)
            g.pop("poster_notice", None)
            g.pop("telegram_waits", None)
            g.update(
                hint=0,
                deadline=start + g["duration"],
                started=start,
                last_id=msg.message_id,
                retry=0,
            )
            self.save(g, phase="question", due=g["deadline"] if q.get("film_poster") else hints.next_due(g))
            return
        if (
            phase == "question"
            and g.get("mode") != "easy"
            and not g.get("pending")
            and now < g["deadline"]
            and not (g.get("mode", "classic") == "classic" and self.all_answered(g))
        ):
            n = 0 if q.get("film_poster") else hints.level(g["schedule"], now - g["started"])
            if n > g["hint"]:
                if self.io.text(chat, f"💡 İpucu {n} · {escape(q['hints'][n - 1])}"):
                    g["hint"] = n
                    self.save(g, due=hints.next_due(g))
                else:
                    self.save(g, due=min(now + 3, g["deadline"]))
            return
        if phase == "question":
            awards = {
                f"main:{uid}": event for uid, event in g.get("pending", {}).items()
            }
            if not self.save(g, phase="reveal", awards=awards, pending={}, due=now):
                return
        # Archive before advancing. A crash can replay the same immutable award IDs.
        self.archive(g)
        if (g.get("mode", "classic") in NEW_MODES and self.all_answered(g)
                and now < g["deadline"]):
            # Everyone has answered; don't spend the rest of the timer waiting
            # for impossible additional votes. Allow a brief readable reveal.
            pause = ALL_ANSWERED_PAUSE
        else:
            pause = SOLVED_PAUSE if g["awards"] else 5
        if g.get("levelups") is None:
            from culture.levelup import crossings
            from culture.passport import enabled
            g["levelups"] = crossings(self.db, g) if enabled() else []
        if self.save(g, phase="pause", due=now + pause):
            try:
                self.io.reveal(chat, q, g["awards"], levelups=g["levelups"])
            except PromptDeferred as exc:
                from health import record_poster_retry
                record_poster_retry(exc.reason)
                # Score ledger is immutable; re-attempt the same result after
                # Telegram's wait rather than racing into a new poster.
                self.save(g, phase="reveal", due=self.clock() + exc.delay)
                return
            self.save(g, due=self.clock() + pause)

    def replace_failed_poster(self, g, q):
        """Never finish a game or start a text-only visual round because an image failed."""
        from health import record_poster_retry
        record_poster_retry("image")
        chat = g["_id"]
        attempts = g.get("retry", 0) + 1
        failed = list(dict.fromkeys([*g.get("failed_posters", []), q["_id"]]))
        used = {row["_id"] for row in g["questions"]} | set(failed)
        replacement = []
        if attempts < POSTER_ATTEMPTS:
            category = q["category"]
            # During a partial CDN outage, prioritize already downloaded posters
            # and files Telegram previously accepted. Unreviewed images never enter.
            cached = cached_digests() | set(self.db.media_cache.distinct(
                "_id", {"file_id": {"$exists": True}, "poster_path": {"$exists": True}}
            ))
            if category == "film" and cached:
                unavailable = {
                    row["_id"] for row in self.db.cultural_questions.find(
                        {"category": "film", "film_poster": {"$exists": True}},
                        {"film_poster.sha256": 1}
                    ) if row.get("film_poster", {}).get("sha256") not in cached
                }
                replacement = choose(self.db, chat, ["film"], 1, exclude=used | unavailable,
                                     mode=g.get("mode", "classic"))
            if not replacement:
                replacement = choose(self.db, chat, [category], 1, exclude=used,
                                     mode=g.get("mode", "classic"))
        if replacement and (replacement[0].get("film_poster") or
                            (requires_image(replacement[0]) and visual_ready(replacement[0]))):
            g["questions"][g["index"]] = replacement[0]
            self.save(g, retry=attempts, failed_posters=failed,
                      due=self.clock() + 1)
            return
        # A wider outage is not the end of the game. Retry after a cooldown.
        # The round never starts its timer and no new score is recorded.
        until = self.clock() + POSTER_COOLDOWN
        notify = not g.get("poster_notice")
        if self.save(g, retry=0, failed_posters=[], due=until,
                     poster_wait_until=until, poster_notice=True) and notify:
            label = "Afişalar" if q.get("film_poster") else "Şəkillər"
            self.io.text(chat, f"{label} müvəqqəti yüklənmir. Oyun və xallar saxlanılıb; bağlantı bərpa olunanda avtomatik davam edəcək.")

    def recover(self):
        for g in self.games.find({"phase": {"$nin": ["stopped", "done", "invalid"]}}):
            try:
                if g["phase"] not in (*ACTIVE, "bonus") or (
                    g["phase"] != "lobby" and not isinstance(g["due"], (float, int))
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
                if g["phase"] == "lobby" and not isinstance(g.get("members"), dict):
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
                if g["phase"] == "question" and g.get("mode") != "easy" and g.get("pending"):
                    # Older rounds could still have a scheduled hint after a correct answer.
                    first = min(event["at"] for event in g["pending"].values())
                    roster_classic = g.get("mode", "classic") == "classic" and bool(g.get("members"))
                    ends = g["deadline"] if roster_classic else min(g["deadline"], first + ANSWER_WINDOW)
                    complete = self.all_answered(g) if roster_classic else len(g["pending"]) == len(g.get("members", {}))
                    due = min(ends, self.clock()) if complete else ends
                    if not self.save(g, deadline=ends, due=due):
                        continue
                if (g["phase"] == "question" and g.get("mode", "classic") in NEW_MODES
                        and self.all_answered(g) and g["due"] > self.clock()):
                    # Recover older/stale due values after the final answer.
                    if not self.save(g, due=self.clock()):
                        continue
                # A previous release could leave a bonus window open. Keep any
                # existing awards and finish it without asking for another answer.
                if g["phase"] == "bonus" and not self.save(
                    g, phase="reveal", due=self.clock()
                ):
                    continue
                if g["phase"] in ("reveal", "pause"):
                    scoring.sync(self.db, g)
                if g["phase"] == "sending":
                    self.save(g, due=max(self.clock(), g.get("poster_wait_until", 0)))
                self.tick(g["_id"])
            except (KeyError, IndexError, TypeError, ValueError):
                log.error("Corrupt game %s", g["_id"])
                self.games.update_one({"_id": g["_id"]}, {"$set": {"phase": "invalid"}})
