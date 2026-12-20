from hashlib import sha256

from telebot import types

from config import BRAND, ROOT
from games.cultural_game.models import ANSWER_WINDOW

ABOUT = "Ozanlar Derneyi — Ədəbiyyat, incəsənət və mədəniyyət dünyasına açılan qapı."
DESCRIPTION = """📜 Ozanlar Derneyi

Ədəbiyyat, kino, rəssamlıq, musiqi və fəlsəfə dünyasını bizimlə kəşf et.

🎭 Ozanlar Culture yarışına qoşul.
📚 Hər gün yeni məlumatlar öyrən.
🎨 Dünya sənətinin incilərini tanı.
🏆 Dostlarınla yarış və lider ol."""
START = """<b>Ozanlar Culture</b> · Ozanlar Derneyi

Xoş gəlmisən, sənətsevər!

Burada hər əsərin bir hekayəsi, hər sualın isə bir kəşfi var.

Səyahətinə başlamaq üçün bir mövzu seç."""
PRIVACY = """<b>Məxfilik</b>

Telegram mesaj və düymə kliklərində IP ünvanını bota göndərmir. Oyun üçün Telegram ID-si, görünən ad, qrup ID-si, iştirak və xal qeydləri saxlanılır. Adın qoşulma panelində və reytinqdə görünə bilər. Yazdığın cavabın mətni bazada saxlanılmır.

Xarici mənbə linkini açsan, həmin sayt bağlantının IP ünvanını görə bilər."""
COMMANDS = {
    "start": "Botu başlat",
    "help": "İstifadə qaydaları",
    "sitat": "Təsadüfi sitat",
    "fakt": "Günün faktı və yeni faktlar",
    "tovsiye": "Kitab, film və sənət tövsiyəsi",
    "culture": "Qrupda yarış aç",
    "dinle": "Dinlə və tap · mahnı yarışı",
    "culturestart": "Yarışı başlat",
    "cultureleave": "Qeydiyyatdan çıx",
    "culturelist": "İştirakçı siyahısı",
    "privacy": "Məxfilik",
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
    return f"""🏆 <b>Ozanlar Culture</b>

İstənilən üzv /culture ilə mövzu seçib yarış aça bilər. Təşkilatçı avtomatik qoşulur. Digər oyunçular «Qoşul» düyməsinə basır. Yarış yalnız təşkilatçı və ya qrup inzibatçısı «Başlat» düyməsinə basanda və ya /culturestart yazanda başlayır.

<b>Hər tur ən çox {cfg.duration} saniyədir.</b> Cavabı qrupa yaz və ya «Gizli cavab yaz» düyməsinə basıb botun şəxsi mesajına cavab ver. İlk düzgün cavab gələn kimi ipucları dayanır. Eyni anda yazanlar üçün ən çox {ANSWER_WINDOW} saniyə gözləyirik. Sonra cavab və qaliblər göstərilir.

Əsərin və ya tikilinin adını yaz. Fəlsəfədə filosofun adı və ya soyadı, tarixdə soruşulan şəxs, hadisə və ya anlayış kifayətdir.

«🎧 Dinlə və tap» rejimində 20 saniyəlik parçaya qulaq asıb yalnız mahnının adını yaz. Tur bitəndə «Tam musiqini dinlə» düyməsi kanaldakı paylaşımı açır.

Düzgün cavab verən hər kəs turda bir dəfə xal alır. İlk düzgün cavabın ipucundan əvvəl 10, ipuclarından sonra 7, 5 və ya 3 xal gətirir. Ən çox xal toplayanlar birinciliyi bölüşür.

/cultureleave ilə qeydiyyatdan çıx, /culturelist ilə siyahını gör. Təşkilatçı və ya inzibatçı /culturestop ilə yarışı dayandıra bilər."""


def sync_profile(bot, db):
    path = ROOT / "assets/avatar.jpg"
    avatar = sha256(path.read_bytes()).hexdigest()
    meta = sha256(
        str((ABOUT, DESCRIPTION, COMMANDS, BRAND, "Ozanlar Culture")).encode()
    ).hexdigest()
    previous = db.bot_runtime.find_one({"_id": "profile"}) or {}
    if previous.get("meta") != meta:
        bot.set_my_name("Ozanlar Culture")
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
