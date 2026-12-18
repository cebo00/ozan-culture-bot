from hashlib import sha256

from telebot import types

from config import BRAND, ROOT

ABOUT = "Ozanlar Derneyi — Ədəbiyyat, incəsənət və mədəniyyət dünyasına açılan qapı."
DESCRIPTION = """📜 Ozanlar Derneyi

Ədəbiyyat, kino, rəssamlıq, musiqi və fəlsəfə dünyasını bizimlə kəşf et.

🎭 Mədəniyyət Ovçusu oyununda iştirak et.
📚 Hər gün yeni məlumatlar öyrən.
🎨 Dünya sənətinin incilərini tanı.
🏆 Dostlarınla yarış və lider ol."""
START = """📜 <b>Ozanlar Derneyi</b>

Xoş gəlmisən, sənətsevər!

Burada hər əsərin bir hekayəsi, hər sualın isə bir kəşfi var.

Səyahətinə başlamaq üçün bir mövzu seç."""
COMMANDS = {
    "start": "Botu başlat",
    "help": "İstifadə qaydaları",
    "cultureday": "Günün mədəniyyət paylaşımı",
    "sitat": "Təsadüfi sitat",
    "fakt": "Maraqlı mədəniyyət faktı",
    "tovsiye": "Kitab, film və sənət tövsiyəsi",
    "culture": "Mədəniyyət Ovçusunu başlat",
    "culturestop": "Oyunu dayandır",
    "culturetop": "Qrupun liderlər cədvəli",
    "cultureglobal": "Ümumi liderlər cədvəli",
    "cultureme": "Şəxsi statistikam",
    "culturehelp": "Oyunun qaydaları",
    "ayarlar": "Qrup və paylaşım ayarları",
}
HELP = (
    "<b>Ozanlar Derneyi</b>\n\n"
    + "\n".join("/" + k + " — " + v for k, v in COMMANDS.items())
    + "\n\nOyun üçün məni qrupa əlavə edin və adi mesajları oxuya bildiyimə əmin olun."
)


def rules(cfg):
    return f"""🎭 <b>Mədəniyyət Ovçusu</b>

Qrupda /culture yaz və mövzu seç. Hər tur {cfg.duration} saniyədir.

Bir cavab kifayətdir. Film, kitab, rəsm, şeir, pyes, musiqi və tikili üçün yalnız adı yaz. Fəlsəfədə filosofun adı və ya soyadı, tarixdə isə soruşulan şəxs, hadisə və ya anlayış kifayətdir.

İlk düzgün cavab turu bitirir. İpucundan əvvəl 10 xal, ipuclarından sonra 7, 5 və ya 3 xal qazanırsan.

Oyunu başladan şəxs və ya inzibatçı /culturestop ilə oyunu dayandıra bilər."""


def sync_profile(bot, db):
    path = ROOT / "assets/avatar.jpg"
    avatar = sha256(path.read_bytes()).hexdigest()
    meta = sha256(str((ABOUT, DESCRIPTION, COMMANDS, BRAND)).encode()).hexdigest()
    previous = db.bot_runtime.find_one({"_id": "profile"}) or {}
    if previous.get("meta") != meta:
        bot.set_my_name(BRAND)
        bot.set_my_description(DESCRIPTION)
        bot.set_my_short_description(ABOUT)
        bot.set_my_commands([types.BotCommand(k, v) for k, v in COMMANDS.items()])
        db.bot_runtime.update_one(
            {"_id": "profile"}, {"$set": {"meta": meta}}, upsert=True
        )
    if previous.get("avatar") != avatar:
        with path.open("rb") as f:
            if bot.set_my_profile_photo(types.InputProfilePhotoStatic(f)):
                db.bot_runtime.update_one(
                    {"_id": "profile"}, {"$set": {"avatar": avatar}}, upsert=True
                )
