"""Culture-only passport, generated only on the player's explicit request."""
import hashlib
import json
import logging
import os
from io import BytesIO
from datetime import datetime
from zoneinfo import ZoneInfo
from html import escape

from PIL import Image, ImageDraw, ImageOps
from telebot.apihelper import ApiTelegramException
from pymongo.errors import PyMongoError

from config import ROOT
from culture.progression import MAX_LEVEL, level_for, rank_for, tier_for
from culture import mastery_badges
from games.cultural_game import scoring
from games.cultural_game.visuals import fit, font, center

log = logging.getLogger(__name__)
TIERS = {
    "Silver": ("#DFE6F0", "#F1F5FA", "#ABB9C9", "#283440", "#8D9BAF"),
    "Platinum": ("#F0F7FF", "#F8FAFF", "#CEDDEC", "#344B64", "#B8D3E9"),
    "Gold": ("#FFE4A1", "#FFF2D5", "#E7C57B", "#4B3813", "#D6AD56"),
}


def template_for(profile):
    # Derive, never trust a caller-provided tier label or style path.
    tier = tier_for(profile["level"])
    return ROOT / "assets" / f"passport_bg_{tier.lower()}.png"
MAX_AVATAR = 2 * 1024 * 1024


def card_year(now=None):
    zone = ZoneInfo("Asia/Baku")
    return (now.astimezone(zone) if now is not None else datetime.now(zone)).year


def enabled():
    return os.getenv("PASSPORT_ENABLED","true").strip().lower() not in ("0","false","off","no")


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
    wins = p["wins"]
    latest = db.cultural_scores.find_one({"user": uid, "award": {"$in": ["main","player"]}},
                                        sort=[("at", -1)])
    level = level_for(p["score"])
    return p | {
        "uid": uid, "nick": ("@" + username.lstrip("@")) if username else p["name"], "username": ("@" + username.lstrip("@")) if username else "İstifadəçi adı yoxdur",
        "level": level, "rank": rank_for(level), "tier": tier_for(level),
        "role": "Culture iştirakçısı" if p["games"] else "Yeni oyunçu",
        "wins": wins, "attempted": len(rounds), "right": len(correct),
        "iq": f"{round(100*len(correct)/len(rounds))}%" if rounds else "N/A",
        "recent": ("Son fəaliyyət · Düzgün cavab" if latest and latest["award"] == "main"
                   else "Son fəaliyyət · Yarışda iştirak" if latest else "Son fəaliyyət · Hələ oyun yoxdur"),
        "card_year": card_year(),
        "badges": p["mastery_badges"],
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
    with Image.open(template_for(profile)) as template:
        im = template.convert("RGB")
    d = ImageDraw.Draw(im)
    gold, cream, muted, chip, rim = TIERS[tier_for(profile["level"])]
    nick = profile.get("nick") or profile.get("username") or profile["name"]
    if nick == "İstifadəçi adı yoxdur":
        nick = profile["name"]
    if picture is None:
        picture = Image.new("RGB", (300,326), chip)
        initials = nick.lstrip("@")[:2].upper()
        pd = ImageDraw.Draw(picture)
        pd.ellipse((74,86,226,238),outline=rim,width=2)
        pd.text((150,162),initials or "O",font=font(78,"Serif-Bold"),fill=gold,anchor="mm")
    else:
        picture = ImageOps.fit(picture,(300,326),Image.Resampling.LANCZOS)
    mask = Image.new("L",(300,326))
    ImageDraw.Draw(mask).rounded_rectangle((0,0,299,325),radius=17,fill=255)
    im.paste(picture,(93,265),mask)
    d.text((243,642),f"#OD-{profile.get('card_year', card_year())}",
           font=font(28,"Serif-Bold"),fill=gold,anchor="mm")
    title, nf = fit(d,nick,57,"Serif-Bold",895,28)
    d.text((450,316),title,font=nf,fill=cream,anchor="lm")
    rank, rf = fit(d,f"LVL {profile['level']}  ·  {profile['rank']}",32,"Serif-Bold",620,20)
    d.text((450,402),rank,font=rf,fill=gold,anchor="lm")
    progress = ("LVL 100 · MAKSİMUM" if profile["level"] >= MAX_LEVEL
                else f"LVL {profile['level']+1} · {profile.get('xp_to_next', 0):,} XP qalıb".replace(",", " "))
    pt,pf = fit(d,progress,20,"Sans-Regular",300,15)
    d.text((1355,402),pt,font=pf,fill=muted,anchor="rm")
    role, rof=fit(d,profile["role"],22,"Sans-Regular",310,16)
    d.text((243,738),role,font=rof,fill=cream,anchor="mm")
    for x,val in ((465,profile["score"]),(765,profile["wins"]),(1080,profile["iq"])):
        value = f"{val:,}".replace(",", " ") if isinstance(val, int) else str(val)
        t, vf=fit(d,value,72,"Serif-Bold",275,26)
        d.text((x,552),t,font=vf,fill=gold,anchor="lm")
    mastery_badges.draw(d, profile.get("mastery_badges", ()), cream, muted)
    recent,fr=fit(d,profile["recent"],23,"Sans-Regular",1000,16)
    d.text((83,839),recent,font=fr,fill=muted,anchor="lm")
    out=BytesIO();out.name="ozan-karti.png";im.save(out,"PNG");out.seek(0)
    return out


def card_hash(profile, picture=None, avatar_id=None):
    avatar_hash = ("telegram:" + hashlib.sha256(avatar_id.encode()).hexdigest() if avatar_id
                   else hashlib.sha256(picture.tobytes()).hexdigest() if picture else "initials")
    # Hash only rendered fields. A background mastery-progress change which
    # does not change the displayed three badges need not regenerate a PNG.
    visible = {k: profile.get(k) for k in
               ("nick","username","name","level","rank","xp_to_next","role","score","wins","iq","recent")}
    visible["badges"] = [{k: badge[k] for k in ("category","name","rank","title")}
                          for badge in profile.get("mastery_badges", ())[:3]]
    return hashlib.sha256(json.dumps({"profile":visible, "avatar":avatar_hash,
        "tier":tier_for(profile["level"]),
        "bg":hashlib.sha256(template_for(profile).read_bytes()).hexdigest(),
        "year":profile.get("card_year",card_year()), "version":6},
        sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def send(bot, db, chat, uid, display_name=None, username=None):
    p = data(db, uid, display_name, username)
    caption = scoring.stats(db, uid, display_name, profile=p)
    caption += f"\n\nLVL {p['level']} · {p['tier']} · {escape(p['rank'])}\nKültür IQ · {p['iq']} ({p['right']}/{p['attempted']} cavablandırılan tur)\nTəsdiqlənmiş Culture qələbələri · {p['wins']}"
    progress = ("\nMaksimum səviyyə · LVL 100" if p["level"] >= MAX_LEVEL
                else f"\nNövbəti səviyyəyə · {p['xp_to_next']} XP")
    # Mastery points are shown once in the detailed statistics, not on the card.
    caption += progress
    expanded = None
    if len(caption.encode("utf-16-le")) // 2 > 980:
        expanded = caption
        caption = f"👤 <b>Statistikam</b> · {escape(p['nick'])}\nOyun sayı · {p['games']}\nDüzgün cavablar · {p['correct']}\nXal · {p['score']}\nLVL {p['level']} · {p['tier']} · {escape(p['rank'])}\nKültür IQ · {p['iq']} ({p['right']}/{p['attempted']})\nCulture qələbələri · {p['wins']}" + progress
    def with_details(msg):
        if expanded:
            try:
                bot.send_message(chat, expanded, parse_mode="HTML")
            except Exception as exc:
                log.info("Passport expanded stats unavailable: %s", type(exc).__name__)
        return msg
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
                return with_details(bot.send_photo(chat,existing["file_id"],caption=caption,parse_mode="HTML"))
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
        return with_details(msg)
    except Exception as exc:
        log.warning("Passport delivery fallback: %s",type(exc).__name__)
        if isinstance(exc, ApiTelegramException) and exc.error_code == 429:
            return None
        try:
            return bot.send_message(chat,expanded or caption,parse_mode="HTML")
        except Exception as fallback_error:
            log.warning("Passport text unavailable: %s", type(fallback_error).__name__)
            return None
