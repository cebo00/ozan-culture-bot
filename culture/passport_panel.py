"""Compact requester-owned /cultureme menu on the original card message."""
import logging
from html import escape
from time import time

from pymongo.errors import PyMongoError
from telebot.apihelper import ApiException
from telebot.types import InlineKeyboardButton as Button, InlineKeyboardMarkup as Keyboard

from culture.progression import MAX_LEVEL
from games.cultural_game.models import CATEGORIES

log = logging.getLogger(__name__)
PAGES = {"home", "games", "categories", "awards", "level", "close"}


def keyboard(uid, page="home"):
    def button(label, target):
        return Button(label, callback_data=f"card:{uid}:{target}")
    keys = Keyboard()
    if page == "home":
        keys.row(button("🎮 Oyun məlumatları", "games"), button("📚 Kateqoriyalar", "categories"))
        keys.row(button("🎖 Nailiyyətlər", "awards"), button("📈 LVL", "level"))
        keys.row(button("✖ Bağla", "close"))
    else:
        keys.row(button("⬅️ Geri", "home"), button("✖ Bağla", "close"))
    return keys


def caption(p, page="home"):
    nick = escape(p["nick"])
    if page == "home":
        return f"👤 <b>Statistikam</b> · {nick}\nBaxmaq istədiyin bölməni seç."
    if page == "games":
        return "\n".join([
            f"🎮 <b>Oyun məlumatları</b> · {nick}",
            f"Oyun sayı · {p['games']}",
            f"Düzgün cavablar · {p['correct']}",
            f"Xal · {p['score']}",
            f"Culture qələbələri · {p['wins']}",
            f"Kültür IQ · {p['iq']} ({p['right']}/{p['attempted']})",
        ])
    if page == "categories":
        rows = {r["id"]: r for r in p["categories"]}
        lines = [f"📚 <b>Kateqoriyalar</b> · {nick}"]
        for cat, label in CATEGORIES.items():
            row = rows.get(cat, {})
            lines.append(f"{escape(label)} · {row.get('games',0)} oyun · {row.get('correct',0)} doğru · {row.get('score',0)} xal")
        return "\n".join(lines)
    if page == "awards":
        lines = [f"🎖 <b>Kateqoriya ustalığı</b> · {nick}",
                 f"Ustalıq xalı · {p['mastery_points']}"]
        for row in p["mastery"]:
            title = row["title"] or "—"
            if row["rank"] == 3:
                progress = "✓"
            else:
                acc = (f"{row['accuracy']}%" if row["recent_total"] >= 30
                       else f"{row['recent_total']}/30 cəhd")
                progress = f"{min(row['distinct_correct'],row['next_correct'])}/{row['next_correct']} · {acc} → {row['next_accuracy']}%"
            lines.append(f"{escape(row['name'])} · {escape(title)} · {progress}")
        return "\n".join(lines)
    if page == "level":
        goal = ("Maksimum səviyyə · LVL 100" if p["level"] >= MAX_LEVEL
                else f"Növbəti səviyyəyə · {p['xp_to_next']} XP")
        return "\n".join([f"📈 <b>Səviyyə</b> · {nick}",
                          f"LVL {p['level']} · {p['tier']} · {escape(p['rank'])}",
                          f"Ümumi XP · {p['score']}", goal,
                          "Silver 1–35 · Platinum 36–75 · Gold 76–100"])
    raise ValueError("unknown panel page")


def key(chat, mid):
    return f"passport_panel:{chat}:{mid}"


def register(db, chat, uid, msg, kind):
    # Bind the callback to a real message that this bot sent and its requester.
    # A forged callback cannot edit/delete some other bot message.
    try:
        db.bot_runtime.update_one({"_id": key(chat, msg.message_id)},
                                  {"$set": {"owner": uid, "kind": kind, "created": time(), "page": "home"}},
                                  upsert=True)
    except (PyMongoError, AttributeError, ValueError) as exc:
        log.warning("Passport panel registration %s", type(exc).__name__)
    return msg


def click(bot, db, chat, uid, mid, code, display_name=None, username=None):
    parts = code.split(":")
    if len(parts) != 3 or parts[0] != "card" or parts[2] not in PAGES:
        return "Yanlış seçim."
    _, owner, page = parts
    if owner != str(uid):
        return "Bu panel yalnız kartın sahibinə aiddir."
    panel = db.bot_runtime.find_one({"_id": key(chat, mid), "owner": uid})
    if not panel or panel.get("kind") not in ("photo", "text"):
        return "Panel artıq aktiv deyil. /cultureme yaz."
    kind = panel["kind"]
    if page == "close":
        try:
            bot.delete_message(chat, mid)
        except (ApiException, OSError, ValueError):
            # Telegram does not always allow deleting older messages. In that
            # case remove controls and the long caption, without posting anew.
            try:
                if kind == "photo":
                    bot.edit_message_caption("Panel bağlandı.", chat, mid, reply_markup=None)
                else:
                    bot.edit_message_text("Panel bağlandı.", chat, mid, reply_markup=None)
            except (ApiException, OSError, ValueError):
                return "Paneli bağlamaq mümkün olmadı. Yenidən cəhd et."
        db.bot_runtime.delete_one({"_id": key(chat, mid), "owner": uid})
        return "Panel bağlandı."
    from culture.passport import data
    p = data(db, uid, display_name, username)
    body = caption(p, page)
    keys = keyboard(uid, page)
    try:
        if kind == "photo":
            bot.edit_message_caption(body, chat, mid, reply_markup=keys)
        else:
            bot.edit_message_text(body, chat, mid, reply_markup=keys)
    except ApiException as exc:
        if "message is not modified" not in str(exc).lower():
            return "Panel yenilənmədi. Yenidən cəhd et."
    except (OSError, ValueError):
        return "Panel yenilənmədi. Yenidən cəhd et."
    db.bot_runtime.update_one({"_id": key(chat, mid), "owner": uid},
                              {"$set": {"page": page, "created": time()}})
    return ""
