"""Telegram boundary. Only validated group commands can mutate a session."""

import logging
from time import time

from telebot.apihelper import ApiException
from telebot.types import InlineKeyboardButton as Button
from telebot.types import InlineKeyboardMarkup as Keyboard

from config import USERNAME
from culture import profile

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
    "gunun_medeniyyeti": "cultureday",
    "gunun_medaniyyeti": "cultureday",
    "medeniyyet": "culture",
    "culturedayan": "culturestop",
    "culturexal": "culturetop",
    "cultureqlobal": "cultureglobal",
    "culturemen": "cultureme",
    "cultureyardim": "culturehelp",
}


def buttons(rows):
    keyboard = Keyboard()
    for row in rows:
        keyboard.row(*(Button(label, callback_data=data) for label, data in row))
    return keyboard


def home():
    return buttons(
        [
            [("🎭 Mədəniyyət Ovçusu", "cmd:culture")],
            [
                ("📚 Günün mədəniyyəti", "cmd:cultureday"),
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
                    "Gündəlik paylaşım · "
                    + ("açıq" if settings.get("daily") else "bağlı"),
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
    opts = [
        (("✓ " if selected and k in selected else "") + v, f"{prefix}:{uid}:{k}")
        for k, v in CATEGORIES.items()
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
                        self.command(chat, uid, group, cb.data[4:])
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
        if text.startswith("/"):
            cmd, _, address = text.split()[0][1:].lower().partition("@")
            if not address or address == USERNAME:
                self.command(chat, uid, group, cmd)
        elif group and text and not getattr(m, "forward_origin", None):
            name = (
                " ".join(filter(None, [user.first_name, user.last_name])).strip()[:80]
                or "Oyunçu"
            )
            self.game.answer(chat, Player(uid, name), text, m.message_id, m.date)

    def command(self, chat, uid, group, cmd):
        cmd = COMMAND_ALIASES.get(cmd, cmd)

        def send(text, markup=None):
            return self.io.text(chat, text, markup)

        if cmd == "start":
            return send(profile.START, home())
        if cmd == "help":
            return send(profile.HELP, home())
        if cmd == "culturehelp":
            return send(profile.rules(self.game.cfg), home())
        if cmd == "world":
            return send(
                "Mövzu seçin",
                buttons(
                    [
                        [
                            ("📜 Sitat", "cmd:sitat"),
                            ("🎨 Fakt", "cmd:fakt"),
                            ("📚 Tövsiyə", "cmd:tovsiye"),
                        ]
                    ]
                ),
            )
        if cmd == "cultureday":
            return self.culture.send(chat)
        if cmd in ("sitat", "fakt", "tovsiye"):
            return self.culture.send(chat, cmd)
        if cmd == "cultureglobal":
            return send(scoring.board(self.db))
        if cmd == "cultureme":
            return send(scoring.stats(self.db, uid))
        if cmd not in ("culture", "culturestop", "culturetop", "ayarlar"):
            return
        if not group:
            return send(
                "Bu əmr qrup üçündür. Məni qrupa əlavə edin və orada yenidən yoxlayın."
            )
        if cmd == "culturetop":
            return send(scoring.board(self.db, chat=chat))
        if cmd == "culturestop":
            return send(self.game.stop(chat, uid, self.admin(chat, uid)))
        if cmd == "ayarlar":
            if not self.admin(chat, uid):
                return send("Bu əmrdən yalnız qrup inzibatçıları istifadə edə bilər.")
            return send(
                "⚙️ Qrup ayarları · gündəlik paylaşım saat 09.00-da (Bakı vaxtı)\nTur və ipucu ayarları növbəti oyuna tətbiq edilir.",
                options(self.db, chat),
            )
        if self.db.cultural_games.find_one(
            {"_id": chat, "phase": {"$nin": ["done", "invalid", "stopped"]}}, {"_id": 1}
        ):
            return send("Qrupda artıq oyun gedir.")
        if not self.db.cultural_questions.find_one({"enabled": True}):
            return send("Hazırda oynamaq üçün sual yoxdur.")
        return send(
            "🎭 <b>Mədəniyyət Ovçusu</b>\n\nHansı mövzuda oynamaq istəyirsiniz?",
            menu(self.db, uid),
        )

    def callback(self, cb, chat, uid):
        parts = cb.data.split(":")
        mid = cb.message.message_id

        def edit(keyboard):
            self.bot.edit_message_reply_markup(chat, mid, reply_markup=keyboard)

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
        elif key == "all":
            chosen = set(CATEGORIES)
        elif key in CATEGORIES:
            chosen = {key}
        else:
            return "Yanlış seçim."
        msg = self.game.start(chat, uid, sorted(chosen))
        if not msg:
            self.db.bot_runtime.update_one(
                {"_id": menu_id},
                {"$set": {"used": True, "created": time()}},
                upsert=True,
            )
            edit(None)
        return msg
