"""Telegram boundary. Only validated group commands can mutate a session."""

import logging
import re
from html import escape
from time import time

from telebot.apihelper import ApiException
from telebot.types import ForceReply, WebAppInfo
from telebot.types import InlineKeyboardButton as Button
from telebot.types import InlineKeyboardMarkup as Keyboard

from config import BRAND, USERNAME
from culture import profile
from culture.archive import counts
from culture.music import Music

from . import league, scoring
from .models import CATEGORIES, NEW_MODES, Player, public_category

log = logging.getLogger(__name__)
GROUPS = {"group", "supergroup"}
DEFAULT_MENU_MODE = "easy"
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
            [("🏅 Ozan Liqası", "cmd:cultureleague"), ("🎮 App-də oyna", "cmd:cultureapp")],
            [("📖 Qaydalar", "cmd:culturehelp")],
        ]
    )


def league_keyboard(period, scope, group):
    def option(label, p, s, selected):
        return (("✓ " if selected else "") + label, f"league:{p}:{s}")

    rows = [
        [option(label, p, scope, period == p) for p, label in league.PERIODS.items()],
    ]
    if group:
        rows.append([option(label, period, s, scope == s)
                     for s, label in (("group", "Qrup"), ("global", "Ümumi"))])
    return buttons(rows)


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
            [("✖ Bağla", "set:close")],
        ]
    )


def menu(db, uid, selected=None, mode=DEFAULT_MENU_MODE):
    enabled = {public_category(k) for k in db.cultural_questions.distinct("category", {"enabled": True})}
    if selected is not None:
        selected = {public_category(k) for k in selected}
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
    # Keep the national flags as a full-width row, with the two new topics
    # together below it. Telegram itself controls the native button artwork.
    rows, pair = [], []
    for opt in opts:
        if opt[1].endswith(":flags"):
            if pair:
                rows.append(pair)
                pair = []
            rows.append([opt])
            continue
        pair.append(opt)
        if len(pair) == 2:
            rows.append(pair)
            pair = []
    if pair:
        rows.append(pair)
    if custom:
        rows.append([("Başla", f"go:{uid}:selected"), ("Geri", f"go:{uid}:back")])
    else:
        rows.append(
            [
                ("🎲 Qarışıq rejim", f"go:{uid}:all"),
                ("☑️ Bir neçə mövzu", f"go:{uid}:custom"),
            ]
        )
    rows.append([
        ((("✓ " if mode == key else "") + label), f"mode:{uid}:{key}")
        for key, label in NEW_MODES.items()
    ])
    # Telegram Bot API supports only three semantic colors. Use a limited
    # palette for themed categories, keep unselected custom choices neutral,
    # and never use an image pretending to be a clickable keyboard.
    palettes = {"film": "danger", "literature": "success", "architecture": "primary",
                "music": "primary", "world_culture": "primary", "flags": "primary",
                "animals": "success", "all": "primary", "custom": "primary",
                "selected": "success"}
    keyboard = Keyboard()
    for row in rows:
        styled = []
        for label, callback in row:
            action, _, key = callback.split(":", 2)
            if action == "mode":
                style = "success" if mode == key else None
            elif action == "pick":
                style = "success" if key in selected else None
            else:
                style = palettes.get(key)
            styled.append(Button(label, callback_data=callback, style=style))
        keyboard.row(*styled)
    return keyboard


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
                            chat, uid, group, "fakt" if cmd == "cultureday" else cmd,
                            display_name=player_for(user).name, username=getattr(user,"username",None)
                        )
                elif (
                    m.chat.type == "private"
                    and chat == uid
                    and cb.data.startswith("music:")
                ):
                    alert = self.music.click(uid, cb.data, m.message_id)
                elif cb.data.startswith("card:"):
                    from culture import passport_panel
                    alert = passport_panel.click(self.bot, self.db, chat, uid, m.message_id, cb.data,
                                                  player_for(user).name, getattr(user, "username", None))
                elif cb.data.startswith("league:"):
                    parts = cb.data.split(":")
                    if len(parts) == 3 or (len(parts) == 4 and parts[2] in league.LEGACY_MODES):
                        period, scope = parts[1], parts[-1]
                        if period in league.PERIODS and scope in ("group", "global") and (group or scope == "global"):
                            body = league.board(self.db, chat=chat if scope == "group" else None,
                                                period=period, now=self.game.clock())
                            try:
                                self.bot.edit_message_text(body, chat, m.message_id,
                                    reply_markup=league_keyboard(period, scope, group), parse_mode="HTML")
                            except ApiException:
                                pass  # Selecting the current filter can be a Telegram no-op.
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
                    return self.private_prompt(chat, uid, payload[1], user=user)
                self.command(
                    chat, uid, group, cmd,
                    args=payload[1].split() if cmd in ("cultureleague", "culturetop", "cultureglobal") and len(payload) == 2 else (),
                    display_name=player_for(user).name, username=getattr(user,"username",None),
                )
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

    def private_prompt(self, chat, uid, payload, user=None):
        if payload in ("filmpreview", "discussionpreview"):
            return self.command(chat, uid, False, payload)
        if payload == "passport":
            return self.command(chat, uid, False, "passport", display_name=player_for(user).name if user else None, username=getattr(user,"username",None))
        if payload == "app":
            return self.command(chat, uid, False, "cultureapp")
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
        if q.get("film_poster"):
            from .models import media_kind
            clue = ("Qrupdakı serial afişasına bax və serialın adını yaz."
                    if media_kind(q) == "tv" else "Qrupdakı film afişasına bax və filmin adını yaz.")
        else:
            clue = q["text"]
        prompt = self.io.text(
            chat,
            f"🔒 <b>{g['index'] + 1}-ci tur</b>\n{escape(clue)}\n\nHər cəhddə bu mesaja cavab yazın. Hamı cavab verdikdə və ya vaxt bitdikdə nəticə qrupda göstərilir.",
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

    def command(self, chat, uid, group, cmd, *, args=(), display_name=None, username=None):
        cmd = COMMAND_ALIASES.get(cmd, cmd)

        def send(text, markup=None):
            return self.io.text(chat, text, markup)

        if cmd == "credits":
            from culture.film_posters import credits
            return credits(self.bot, self.db, chat)

        if cmd == "start":
            return send(profile.START, home())
        if cmd == "privacy":
            return send(profile.PRIVACY)
        if cmd == "help":
            return send(profile.HELP, home())
        if cmd == "culturehelp":
            return send(profile.rules(self.game.cfg), home())
        if cmd == "cultureapp":
            url = getattr(self.game.cfg, "mini_app_url", "")
            if not url:
                return send("Şəxsi kabinet hələ aktiv deyil. /cultureme ilə statistikana baxa bilərsən.")
            keyboard = Keyboard()
            if group:
                keyboard.row(Button("🎮 App-də oyna", url=f"https://t.me/{USERNAME}?start=app"))
            else:
                keyboard.row(Button("🎮 App-də oyna", web_app=WebAppInfo(url=url)))
            return send("<b>OzanCulture</b> · Təkbaşına yarış, profilin, nailiyyətlərin və liqa nəticələrin bir yerdə.", keyboard)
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
        if cmd in ("cultureglobal", "culturetop") and (group or cmd == "cultureglobal"):
            filters = {"chat": chat} if cmd == "culturetop" else {}
            return send(scoring.board(self.db, **filters))
        if cmd in ("cultureme", "passport"):
            from culture import passport
            if not passport.enabled():
                return send(scoring.stats(self.db, uid, display_name))
            if cmd == "passport" and group:
                keyboard = Keyboard()
                keyboard.row(Button("📇 Ozan kartı", url=f"https://t.me/{USERNAME}?start=passport"))
                return send("Ozan kartını botun şəxsi çatında aç.", keyboard)
            return passport.send(self.bot, self.db, chat, uid, display_name, username)
        if cmd == "discussionpreview":
            if group:
                keyboard = Keyboard()
                keyboard.row(Button("💬 Müzakirə postu nümunəsi", url=f"https://t.me/{USERNAME}?start=discussionpreview"))
                return send("Nümunəyə botun şəxsi çatında baxa bilərsiniz.", keyboard)
            from culture.discussion_posts import preview
            return preview(self.bot, chat)
        if cmd == "filmpreview":
            if group:
                keyboard = Keyboard()
                keyboard.row(Button("🎬 Film postu nümunəsi", url=f"https://t.me/{USERNAME}?start=filmpreview"))
                return send("Nümunəyə botun şəxsi çatında bax.", keyboard)
            from culture.weekly_posts import preview
            return preview(self.bot, chat)
        if cmd == "cultureleague":
            body = league.from_command(
                self.db, args, chat=chat if group else None, now=self.game.clock()
            )
            filters = league.command_filters(args, group=group)
            markup = league_keyboard(*filters, group) if filters else None
            return send(body, markup)
        if cmd not in (
            "culture",
            "culturestart",
            "cultureleave",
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
            )
            return send(notice) if notice else None
        if cmd == "culturetop":
            return send(scoring.board(self.db, chat=chat))
        if cmd == "culturestop":
            return send(self.game.stop(chat, uid, self.admin(chat, uid)))
        if cmd == "ayarlar":
            if not self.admin(chat, uid):
                return send("Bu əmrdən yalnız qrup inzibatçıları istifadə edə bilər.")
            msg = send(
                "⚙️ Qrup ayarları · gündəlik fakt saat 09.00-da (Bakı vaxtı)\nTur və ipucu ayarları növbəti oyuna tətbiq edilir.",
                options(self.db, chat),
            )
            if msg:
                self.db.bot_runtime.update_one(
                    {"_id": f"settings_panel:{chat}:{msg.message_id}"},
                    {"$set": {"created": time()}}, upsert=True,
                )
            return msg
        # Open lobby: /culture refreshes the existing registration at the bottom.
        refreshed = self.game.repost_invite(chat)
        if refreshed is not None:
            return send(refreshed) if refreshed else None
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

        if len(parts) == 4 and parts[0] == "vote":
            _, sid, index, choice = parts
            if re.fullmatch(r"[a-f0-9]{32}", sid) and index.isdecimal() and choice in "0123" and len(choice) == 1:
                return self.game.vote(chat, player_for(cb.from_user), sid, int(index), int(choice), mid)
            return "Yanlış variant."
        if len(parts) == 3 and parts[0] == "lobby":
            _, sid, action = parts
            return self.game.lobby(
                chat,
                sid,
                player_for(cb.from_user),
                action,
            )
        if len(parts) == 2 and parts[0] == "set":
            if not self.admin(chat, uid):
                return "Yalnız qrup inzibatçısı ayarları dəyişə bilər."
            key = parts[1]
            if key == "close":
                panel = f"settings_panel:{chat}:{mid}"
                if not self.db.bot_runtime.find_one({"_id": panel}):
                    return "Bu panel artıq aktiv deyil."
                try:
                    self.bot.delete_message(chat, mid)
                except (ApiException, OSError, ValueError):
                    try:
                        self.bot.edit_message_text("Panel bağlandı.", chat, mid, reply_markup=None)
                    except (ApiException, OSError, ValueError):
                        return "Paneli bağlamaq mümkün olmadı."
                self.db.bot_runtime.delete_one({"_id": panel})
                return "Panel bağlandı."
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
        if len(parts) != 3 or parts[0] not in ("go", "pick", "mode"):
            return "Yanlış seçim."
        action, owner, key = parts
        # The owner field identifies the original menu for legacy buttons.
        # Group members share its selections; the member who starts the
        # selected game becomes its host, not the member who opened the menu.
        if not re.fullmatch(r"[0-9]{1,20}", owner):
            return "Yanlış seçim."
        if cb.message.date and time() - cb.message.date > 600:
            return "Menyunun vaxtı bitib. /culture yazın."
        menu_id = f"menu:{chat}:{mid}"
        record = self.db.bot_runtime.find_one({"_id": menu_id}) or {}
        if record.get("used"):
            return "Bu seçim artıq istifadə edilib."
        chosen = {public_category(k) for k in record.get("chosen", []) if public_category(k) in CATEGORIES}
        if action in ("go", "pick"):
            key = public_category(key)
        # The legacy /dinle shortcut has no mode menu and can play with
        # fewer than four imported tracks; preserve its written-answer default.
        default_mode = "classic" if action == "go" and key == "listen" else DEFAULT_MENU_MODE
        mode = record.get("mode", default_mode)
        if mode not in NEW_MODES:
            mode = default_mode
        if action == "mode":
            if key not in NEW_MODES:
                return "Yanlış oyun rejimi."
            self.db.bot_runtime.update_one(
                {"_id": menu_id},
                {"$set": {"mode": key, "created": time()}},
                upsert=True,
            )
            edit(menu(self.db, owner, chosen if record.get("custom") else None, key))
            return ""
        if action == "pick" or key in ("back", "custom"):
            if action == "pick":
                if key not in CATEGORIES:
                    return "Yanlış seçim."
                chosen.symmetric_difference_update({key})
            else:
                chosen.clear()
            self.db.bot_runtime.update_one(
                {"_id": menu_id},
                {"$set": {"chosen": sorted(chosen), "created": time(), "custom": key != "back"}},
                upsert=True,
            )
            edit(menu(self.db, owner, None if key == "back" else chosen, mode))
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
            mode=mode,
        )
        if not msg:
            self.db.bot_runtime.update_one(
                {"_id": menu_id},
                {"$set": {"used": True, "created": time()}},
                upsert=True,
            )
            edit(None)
        return msg
