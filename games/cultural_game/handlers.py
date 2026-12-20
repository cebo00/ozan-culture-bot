"""Telegram boundary. Only validated group commands can mutate a session."""

import logging
import re
from html import escape
from time import time

from telebot.apihelper import ApiException
from telebot.types import ForceReply
from telebot.types import InlineKeyboardButton as Button
from telebot.types import InlineKeyboardMarkup as Keyboard

from config import BRAND, USERNAME
from culture import profile
from culture.archive import counts
from culture.music import Music

from . import scoring
from .models import CATEGORIES, Player

log = logging.getLogger(__name__)
GROUPS = {"group", "supergroup"}
# Keep saved commands and the buttons on older Telegram messages working.
COMMAND_ALIASES = {
    "medeniyyetyardim": "culturehelp",
    "medeniyyetdayan": "culturestop",
    "medeniyyetxal": "culturetop",
    "medeniyyetqlobal": "cultureglobal",
    "medeniyyetmen": "cultureme",
    "gunun_medeniyyeti": "fakt",
    "gunun_medaniyyeti": "fakt",
    "medeniyyet": "culture",
    "culturedayan": "culturestop",
    "culturexal": "culturetop",
    "cultureqlobal": "cultureglobal",
    "culturemen": "cultureme",
    "cultureyardim": "culturehelp",
}


def player_for(user):
    name = " ".join(filter(None, [user.first_name, user.last_name]))
    return Player(user.id, " ".join(name.split())[:80] or "Oyunçu")


def buttons(rows):
    keyboard = Keyboard()
    for row in rows:
        keyboard.row(*(Button(label, callback_data=data) for label, data in row))
    return keyboard


def home():
    return buttons(
        [
            [("🏆 Yarış aç", "cmd:culture")],
            [
                ("📜 Günün faktı", "cmd:fakt"),
                ("🎨 Sənət dünyası", "cmd:world"),
            ],
            [
                ("🏆 Liderlər cədvəli", "cmd:culturetop"),
                ("👤 Statistikam", "cmd:cultureme"),
            ],
            [("📖 Qaydalar", "cmd:culturehelp")],
        ]
    )


def options(db, chat):
    settings = db.group_settings.find_one({"_id": chat}) or {}
    return buttons(
        [
            [
                (
                    "Gündəlik fakt · " + ("açıq" if settings.get("daily") else "bağlı"),
                    "set:daily",
                )
            ],
            [
                (
                    "İpucları · "
                    + ("açıq" if settings.get("hints", True) else "bağlı"),
                    "set:hints",
                )
            ],
            [
                (
                    ("✓ " if settings.get("rounds", 10) == n else "") + str(n) + " tur",
                    "set:" + str(n),
                )
                for n in (5, 10, 15, 20, 30)
            ],
        ]
    )


def menu(db, uid, selected=None):
    enabled = set(db.cultural_questions.distinct("category", {"enabled": True}))
    custom = selected is not None
    prefix = "pick" if custom else "go"
    labels = CATEGORIES.copy()
    if not custom and "music" in enabled:
        tracks = db.cultural_questions.count_documents(
            {"category": "music", "enabled": True, "audio_post": {"$gt": 0}}
        )
        if tracks:
            labels["music"] += f" · {tracks} mahnı"
    opts = [
        (("✓ " if selected and k in selected else "") + v, f"{prefix}:{uid}:{k}")
        for k, v in labels.items()
        if k in enabled
    ]
    rows = [opts[i : i + 2] for i in range(0, len(opts), 2)]
    if custom:
        rows.append([("Başla", f"go:{uid}:selected"), ("Geri", f"go:{uid}:back")])
    else:
        rows.append(
            [
                ("🎲 Qarışıq rejim", f"go:{uid}:all"),
                ("☑️ Bir neçə mövzu", f"go:{uid}:custom"),
            ]
        )
    return buttons(rows)


class Handlers:
    def __init__(self, engine, culture):
        self.game, self.culture = engine, culture
        self.db, self.io, self.bot = engine.db, engine.io, engine.io.bot
        self.music = Music(self.db, self.io)

    def admin(self, chat, uid):
        try:
            return self.bot.get_chat_member(chat, uid).status in (
                "administrator",
                "creator",
            )
        except (ApiException, OSError, ValueError) as e:
            log.warning("Admin lookup %s", type(e).__name__)
            return False

    def handle(self, update):
        if update.channel_post:
            return self.music.channel(update.channel_post)
        cb = update.callback_query
        m = cb.message if cb else update.message
        if not m:
            return
        user = cb.from_user if cb else m.from_user
        if not user or user.is_bot or (not cb and m.sender_chat):
            return
        chat, uid = m.chat.id, user.id
        group = m.chat.type in GROUPS
        if cb:
            alert = ""
            try:
                if not cb.data or cb.data.startswith("cmd:"):
                    if cb.data:
                        cmd = cb.data[4:]
                        self.command(
                            chat, uid, group, "fakt" if cmd == "cultureday" else cmd
                        )
                elif (
                    m.chat.type == "private"
                    and chat == uid
                    and cb.data.startswith("music:")
                ):
                    alert = self.music.click(uid, cb.data, m.message_id)
                elif group:
                    alert = self.callback(cb, chat, uid)
            finally:
                try:
                    self.bot.answer_callback_query(cb.id, text=alert or None)
                except (ApiException, OSError, ValueError) as e:
                    log.warning("Callback %s", type(e).__name__)
            return
        if not m.text:
            return
        text = m.text.strip()
        if (
            m.chat.type == "private"
            and uid == chat
            and not getattr(m, "forward_origin", None)
            and self.music.private(uid, text)
        ):
            return
        if text.startswith("/"):
            cmd, _, address = text.split()[0][1:].lower().partition("@")
            if not address or address == USERNAME:
                payload = text.split(maxsplit=1)
                if m.chat.type == "private" and cmd == "start" and len(payload) == 2:
                    return self.private_prompt(chat, uid, payload[1])
                self.command(chat, uid, group, cmd)
        elif text and not getattr(m, "forward_origin", None):
            if group:
                self.game.answer(chat, player_for(user), text, m.message_id, m.date)
            elif m.chat.type == "private" and m.reply_to_message:
                route = self.db.bot_runtime.find_one(
                    {"_id": f"reply:{uid}:{m.reply_to_message.message_id}"}
                )
                if route and self.game.clock() < route["until"]:
                    self.game.answer(
                        route["chat"], player_for(user), text, sent=m.date, route=route
                    )
                elif route:
                    self.io.text(chat, "Bu turun vaxtı bitib.")

    def private_prompt(self, chat, uid, payload):
        # Each reply targets its own session and round even across several groups.
        key = re.fullmatch(r"q_([a-f0-9]{32})_(\d{1,2})", payload)
        if not key:
            return self.command(chat, uid, False, "start")
        ref = {"sid": key[1], "index": int(key[2])}
        g = self.game.games.find_one(
            {
                **ref,
                "phase": "question",
                f"members.{uid}": {"$exists": True},
                "deadline": {"$gt": self.game.clock()},
            }
        )
        if not g:
            return self.io.text(chat, "Bu tur bitib və ya yarışa qoşulmamısınız.")
        q = g["questions"][g["index"]]
        prompt = self.io.text(
            chat,
            f"🔒 <b>{g['index'] + 1}-ci tur</b>\n{escape(q['text'])}\n\nHər cəhddə bu mesaja cavab yazın. Düzgün cavab tapılan kimi tur bağlanır və nəticə qrupda göstərilir.",
            ForceReply(),
        )
        if prompt:
            self.db.bot_runtime.update_one(
                {"_id": f"reply:{uid}:{prompt.message_id}"},
                {
                    "$set": {
                        **ref,
                        "chat": g["_id"],
                        "created": self.game.clock(),
                        "until": g["deadline"],
                    }
                },
                upsert=True,
            )

    def command(self, chat, uid, group, cmd):
        cmd = COMMAND_ALIASES.get(cmd, cmd)

        def send(text, markup=None):
            return self.io.text(chat, text, markup)

        if cmd == "start":
            return send(profile.START, home())
        if cmd == "privacy":
            return send(profile.PRIVACY)
        if cmd == "help":
            return send(profile.HELP, home())
        if cmd == "culturehelp":
            return send(profile.rules(self.game.cfg), home())
        if cmd == "culturemusic":
            return self.music.random_track(chat)
        # Keep old audio-only links working without a second music menu item.
        if cmd == "dinle":
            tracks, _ = counts(self.db)
            if not tracks:
                return send(
                    "🎧 Hələ hazır mahnı yoxdur. Kanal inzibatçısı botun şəxsi çatında /musiqi ilə idxalı yoxlaya bilər."
                )
            if not group:
                return send(
                    f"🎧 {tracks} mahnı hazırdır. Qrupda /culture → 🎼 Musiqi seçin."
                )
            return send(
                f"🎧 <b>Dinlə və tap</b> · {tracks} mahnı\n20 saniyəlik parçanı dinlə və mahnının adını tap.",
                buttons([[("🎧 Yarış aç", f"go:{uid}:listen")]]),
            )
        if cmd == "world":
            return send(
                "Mövzu seçin",
                buttons(
                    [
                        [
                            ("📜 Sitat", "cmd:sitat"),
                            ("🧩 Tapmaca", "cmd:tapmaca"),
                            ("📚 Tövsiyə", "cmd:tovsiye"),
                        ]
                    ]
                ),
            )
        if cmd in ("sitat", "fakt", "tovsiye", "tapmaca"):
            return self.culture.send(chat, cmd)
        if cmd == "cultureglobal":
            return send(scoring.board(self.db))
        if cmd == "cultureme":
            return send(scoring.stats(self.db, uid))
        if cmd not in (
            "culture",
            "culturestart",
            "cultureleave",
            "culturelist",
            "culturestop",
            "culturetop",
            "ayarlar",
        ):
            return
        if not group:
            return send(
                "Bu əmr qrup üçündür. Məni qrupa əlavə edin və orada yenidən yoxlayın."
            )
        if cmd in ("culturestart", "cultureleave"):
            action = "play" if cmd == "culturestart" else "leave"
            notice = self.game.lobby(
                chat,
                None,
                Player(uid, ""),
                action,
                admin=action == "play" and self.admin(chat, uid),
            )
            return send(notice) if notice else None
        if cmd == "culturelist":
            g = self.game.games.find_one(
                {"_id": chat, "phase": "lobby"}, {"members": 1}
            )
            if not g:
                return send("Açıq qeydiyyat yoxdur.")
            members = g["members"]
            text = f"👥 <b>İştirakçılar · {len(members)}</b>"
            for i, name in enumerate(members.values(), 1):
                line = f"{i:02}  {escape(name)}"
                if len(text) + len(line) > 2000:
                    send(text)
                    text = ""
                text += "\n" + line
            return send(text.strip())
        if cmd == "culturetop":
            return send(scoring.board(self.db, chat=chat))
        if cmd == "culturestop":
            return send(self.game.stop(chat, uid, self.admin(chat, uid)))
        if cmd == "ayarlar":
            if not self.admin(chat, uid):
                return send("Bu əmrdən yalnız qrup inzibatçıları istifadə edə bilər.")
            return send(
                "⚙️ Qrup ayarları · gündəlik fakt saat 09.00-da (Bakı vaxtı)\nTur və ipucu ayarları növbəti oyuna tətbiq edilir.",
                options(self.db, chat),
            )
        if self.db.cultural_games.find_one(
            {"_id": chat, "phase": {"$nin": ["done", "invalid", "stopped"]}}, {"_id": 1}
        ):
            return send("Qrupda artıq oyun gedir.")
        if not self.db.cultural_questions.find_one({"enabled": True}):
            return send("Hazırda oynamaq üçün sual yoxdur.")
        return send(
            f"<b>{BRAND}</b>\n\nHansı mövzuda oynamaq istəyirsiniz?",
            menu(self.db, uid),
        )

    def callback(self, cb, chat, uid):
        parts = cb.data.split(":")
        mid = cb.message.message_id

        def edit(keyboard):
            self.bot.edit_message_reply_markup(chat, mid, reply_markup=keyboard)

        if len(parts) == 3 and parts[0] == "lobby":
            _, sid, action = parts
            return self.game.lobby(
                chat,
                sid,
                player_for(cb.from_user),
                action,
                admin=action == "play" and self.admin(chat, uid),
            )
        if len(parts) == 2 and parts[0] == "set":
            if not self.admin(chat, uid):
                return "Yalnız qrup inzibatçısı ayarları dəyişə bilər."
            key = parts[1]
            old = self.db.group_settings.find_one({"_id": chat}) or {}
            if key in ("daily", "hints"):
                change = {key: not old.get(key, key == "hints")}
            elif key in ("5", "10", "15", "20", "30"):
                change = {"rounds": int(key)}
            else:
                return "Yanlış seçim."
            self.db.group_settings.update_one(
                {"_id": chat}, {"$set": change}, upsert=True
            )
            edit(options(self.db, chat))
            return "Ayar saxlanıldı."
        if len(parts) != 3 or parts[0] not in ("go", "pick"):
            return "Yanlış seçim."
        action, owner, key = parts
        if str(uid) != owner:
            return "Mövzunu oyunu başladan şəxs seçir."
        if cb.message.date and time() - cb.message.date > 600:
            return "Menyunun vaxtı bitib. /culture yazın."
        menu_id = f"menu:{chat}:{mid}"
        record = self.db.bot_runtime.find_one({"_id": menu_id}) or {}
        if record.get("used"):
            return "Bu seçim artıq istifadə edilib."
        chosen = set(record.get("chosen", []))
        if action == "pick" or key in ("back", "custom"):
            if action == "pick":
                if key not in CATEGORIES:
                    return "Yanlış seçim."
                chosen.symmetric_difference_update({key})
            else:
                chosen.clear()
            self.db.bot_runtime.update_one(
                {"_id": menu_id},
                {"$set": {"chosen": sorted(chosen), "created": time()}},
                upsert=True,
            )
            edit(menu(self.db, uid, None if key == "back" else chosen))
            return ""
        if key == "selected":
            if not chosen:
                return "Ən azı bir mövzu seçin."
        elif key == "listen":
            chosen = {"music"}
        elif key == "all":
            chosen = set(CATEGORIES)
        elif key in CATEGORIES:
            chosen = {key}
        else:
            return "Yanlış seçim."
        msg = self.game.start(
            chat,
            uid,
            sorted(chosen),
            player_for(cb.from_user).name,
            listen=key == "listen",
        )
        if not msg:
            self.db.bot_runtime.update_one(
                {"_id": menu_id},
                {"$set": {"used": True, "created": time()}},
                upsert=True,
            )
            edit(None)
        return msg
