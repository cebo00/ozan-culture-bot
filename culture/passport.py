"""Culture-only passport, generated only on the player's explicit request."""
import hashlib
import json
import logging
import os
from io import BytesIO
from html import escape

from PIL import Image, ImageDraw, ImageOps
from telebot.apihelper import ApiTelegramException
from pymongo.errors import PyMongoError

from config import ROOT
from games.cultural_game import scoring
from games.cultural_game.visuals import fit, font, center

log = logging.getLogger(__name__)
BG = ROOT / "assets" / "passport_bg.png"
GOLD, CREAM = "#E6C78B", "#F5EFE6"
MAX_AVATAR = 2 * 1024 * 1024


def enabled():
    return os.getenv("PASSPORT_ENABLED","true").strip().lower() not in ("0","false","off","no")


def level_for(xp):
    return 1 + max(0, int(xp)) // 100


def rank_for(level):
    for minimum, title in [(30, "Ozan ustası"), (15, "Bilici"), (5, "Mədəniyyət səyyahı")]:
        if level >= minimum:
            return title
    return "Yeni ozan"


def data(db, uid, display_name=None, username=None):
    p = scoring.profile_data(db, uid, display_name)
    rounds = set()
    correct = set()
    for row in db.cultural_scores.find({"user": uid, "award": {"$in": ["main", "player"]}},
                                       {"session": 1, "round": 1, "award": 1}):
        if row.get("session") is None or row.get("round") is None:
            continue
        key = (row["session"], row["round"])
        rounds.add(key)
        if row["award"] == "main":
            correct.add(key)
    wins = db.cultural_game_wins.count_documents({"user": uid})
    latest = db.cultural_scores.find_one({"user": uid, "award": {"$in": ["main","player"]}},
                                        sort=[("at", -1)])
    level = level_for(p["score"])
    return p | {
        "uid": uid, "username": ("@" + username.lstrip("@")) if username else "İstifadəçi adı yoxdur",
        "level": level, "rank": rank_for(level),
        "role": "Culture iştirakçısı" if p["games"] else "Yeni oyunçu",
        "wins": wins, "attempted": len(rounds), "right": len(correct),
        "iq": f"{round(100*len(correct)/len(rounds))}%" if rounds else "N/A",
        "recent": ("Son fəaliyyət · Düzgün cavab" if latest and latest["award"] == "main"
                   else "Son fəaliyyət · Yarışda iştirak" if latest else "Son fəaliyyət · Hələ oyun yoxdur"),
        "badges": list(reversed(p["achievements"]))[:4],
    }


def avatar_reference(bot, uid):
    try:
        pictures = bot.get_user_profile_photos(uid, limit=1).photos
        if pictures:
            photo = pictures[0][-1]
            if not getattr(photo, "file_size", 0) or photo.file_size <= MAX_AVATAR:
                return photo
    except Exception as exc:
        log.info("Passport avatar unavailable: %s", type(exc).__name__)
    return None


def avatar(bot, photo):
    if photo is None:
        return None
    try:
        file = bot.get_file(photo.file_id)
        blob = bot.download_file(file.file_path)
        if len(blob) <= MAX_AVATAR:
            with Image.open(BytesIO(blob)) as im:
                if im.width * im.height <= 8_000_000:
                    return ImageOps.fit(im.convert("RGB"), (316, 299), Image.Resampling.LANCZOS)
    except Exception as exc:
        log.info("Passport avatar unavailable: %s", type(exc).__name__)
    return None


def render(profile, picture=None):
    im = Image.open(BG).convert("RGB")
    d = ImageDraw.Draw(im)
    ink, amber, light = "#661421", "#FFD28A", "#FFF0CE"
    if picture is None:
        picture = Image.new("RGB", (316, 299), "#A1222B")
        initials = "".join(x[0] for x in profile["name"].split()[:2]).upper()
        picdraw = ImageDraw.Draw(picture)
        picdraw.ellipse((82,72,234,224),outline="#E8AB62",width=2)
        picdraw.text((158,148), initials or "O", font=font(76), fill=light, anchor="mm")
    else:
        picture = ImageOps.fit(picture, (316, 299), Image.Resampling.LANCZOS)
    mask = Image.new("L", (316, 299))
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, 315, 298), radius=15, fill=255)
    im.paste(picture, (73, 264), mask)
    name, nf = fit(d, profile["name"], 59, "Serif-Bold", 860, 25)
    d.text((483,237), name, font=nf, fill=ink, anchor="lm")
    username, uf = fit(d, profile["username"], 32, "Sans-Regular", 850, 20)
    d.text((483,299), username, font=uf, fill="#924625", anchor="lm")
    rank, rf = fit(d, f"LVL {profile['level']}  ·  {profile['rank']}", 32, "Serif-Bold", 867, 22)
    d.text((483,404), rank, font=rf, fill=ink, anchor="lm")
    role, rof = fit(d, profile["role"], 24, "Sans-Regular", 314, 17)
    d.text((232,684), role, font=rof, fill=light, anchor="mm")
    d.line((130,725,334,725),fill="#BF7253",width=1)
    # Warm medallion visual identity for the rank; no other-bot statistics.
    d.ellipse((187,744,277,812),outline=amber,width=2)
    lv, lf = fit(d, str(profile["level"]), 36, "Serif-Bold", 78, 18)
    d.text((232,777), lv, font=lf, fill=amber, anchor="mm")
    for x, value in ((483,profile["score"]),(802,profile["wins"]),(1121,profile["iq"])):
        t, f = fit(d, str(value), 66, "Serif-Bold", 275, 26)
        d.text((x,548), t, font=f, fill=ink, anchor="lm")
    badges = profile["badges"]
    if not badges:
        d.text((485,685),"Hələ nailiyyət yoxdur",font=font(26,"Sans-Regular"),fill="#924625",anchor="lm")
    else:
        for i, label in enumerate(badges[:4]):
            x=485+(i%2)*435
            y=650+(i//2)*55
            d.ellipse((x,y,x+35,y+35),fill="#921B2A",outline="#7B1925",width=1)
            d.polygon([(x+17,y+7),(x+27,y+17),(x+17,y+27),(x+7,y+17)],fill=amber)
            t,f=fit(d,label,25,"Sans-Regular",385,17)
            d.text((x+48,y+17),t,font=f,fill=ink,anchor="lm")
    d.line((481,769,1356,769),fill="#B46739",width=1)
    recent,fr=fit(d,profile["recent"],24,"Sans-Regular",860,17)
    d.text((483,803),recent,font=fr,fill="#87401F",anchor="lm")
    out=BytesIO(); out.name="ozan-passport.png"; im.save(out,"PNG"); out.seek(0)
    return out

def card_hash(profile, picture=None, avatar_id=None):
    avatar_hash = ("telegram:" + hashlib.sha256(avatar_id.encode()).hexdigest() if avatar_id
                   else hashlib.sha256(picture.tobytes()).hexdigest() if picture else "initials")
    return hashlib.sha256(json.dumps({"profile":profile, "avatar":avatar_hash,
        "bg":hashlib.sha256(BG.read_bytes()).hexdigest(), "version":2},
        sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def send(bot, db, chat, uid, display_name=None, username=None):
    p = data(db, uid, display_name, username)
    caption = scoring.stats(db, uid, display_name)
    caption += f"\n\nLVL {p['level']} · {escape(p['rank'])}\nKültür IQ · {p['iq']} ({p['right']}/{p['attempted']} cavablandırılan tur)\nTəsdiqlənmiş Culture qələbələri · {p['wins']}"
    if len(caption) > 1000:
        caption = f"👤 <b>Statistikam</b> · {escape(p['name'])}\nOyun sayı · {p['games']}\nDüzgün cavablar · {p['correct']}\nXal · {p['score']}\nLVL {p['level']} · {escape(p['rank'])}\nKültür IQ · {p['iq']} ({p['right']}/{p['attempted']})\nCulture qələbələri · {p['wins']}"
    ref = avatar_reference(bot, uid)
    # Telegram's file_unique_id changes with the avatar bytes and is stable
    # across bot requests. On a cache hit avoid downloading/decoding the avatar.
    avatar_id = getattr(ref, "file_unique_id", None)
    picture = None if avatar_id else avatar(bot, ref)
    key = card_hash(p, picture, avatar_id)
    try:
        existing = db.passport_cache.find_one({"_id":uid,"card_hash":key})
        if existing and existing.get("file_id"):
            try:
                return bot.send_photo(chat,existing["file_id"],caption=caption,parse_mode="HTML")
            except ApiTelegramException as exc:
                if exc.error_code != 400 or not any(s in exc.description.lower() for s in ("file_id","file reference","file identifier","file_reference")):
                    raise
        if avatar_id:
            picture = avatar(bot, ref)
            if picture is None:
                # Do not cache a fallback under the identity of a real avatar.
                key = card_hash(p)
        with render(p,picture) as out:
            msg = bot.send_photo(chat,out,caption=caption,parse_mode="HTML")
        try:
            file_id = msg.photo[-1].file_id
            if file_id:
                db.passport_cache.update_one({"_id":uid},{"$set":{"card_hash":key,"file_id":file_id}},upsert=True)
        except (PyMongoError,IndexError,AttributeError,TypeError):
            log.info("Passport cache unavailable")
        return msg
    except Exception as exc:
        log.warning("Passport delivery fallback: %s",type(exc).__name__)
        if isinstance(exc, ApiTelegramException) and exc.error_code == 429:
            return None
        try:
            return bot.send_message(chat,caption,parse_mode="HTML")
        except Exception as fallback_error:
            log.warning("Passport text unavailable: %s", type(fallback_error).__name__)
            return None
