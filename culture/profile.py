from hashlib import sha256

from telebot import types

from config import BRAND, COMMUNITY, ROOT, env
from health import record_profile

ABOUT = f"{BRAND} · {COMMUNITY} — Mədəniyyət yarışları, musiqi və günün faktı."
DESCRIPTION = f"""📜 {BRAND} · {COMMUNITY}

🎭 /culture ilə dostlarınla mədəniyyət yarışına qoşul.
🏅 /cultureleague ilə mövsümün liderlərini gör.
🌐 /cultureapp ilə şəxsi kabineti aç və Mini App-də yarış.
🎧 /culturemusic ilə arxivdən təsadüfi bir mahnı dinlə.
📚 /fakt ilə hər gün yeni bir məlumat öyrən."""
START = f"""<b>{BRAND}</b> · {COMMUNITY}

Xoş gəlmisən, sənətsevər!

Qrupda yarış açmaq üçün /culture yaz.
Mini App-də oynamaq üçün «App-də oyna» düyməsinə bas. Ozan Liqası üçün /cultureleague yaz.
Arxivdən bir mahnı dinləmək üçün /culturemusic yaz."""
PRIVACY = """<b>Məxfilik</b>

Telegram mesaj və düymə kliklərində IP ünvanını bota göndərmir. Oyun üçün Telegram ID-si, görünən ad, qrup ID-si, iştirak və xal qeydləri saxlanılır. Adın qoşulma panelində və reytinqdə görünə bilər. Yazdığın cavabın mətni bazada saxlanılmır.

Mini App Telegram-ın imzalı giriş məlumatını və yarışa başlamazdan əvvəl kanal üzvlüyünü yoxlayır. Mini App-də edilən seçimlər və nəticələr xal hesablanması üçün saxlanılır. Veb bağlantısında hostinq xidməti IP ünvanını görə bilər. Xarici mənbə linkini açsan, həmin sayt da bağlantının IP ünvanını görə bilər.

/passport şəxsi çatda, /cultureme isə əmri yazdığın çatda Ozan kartını göstərir. Yalnız bu əmrlərdə Telegram-da əlçatan profil şəklin və istifadəçi adın kart üçün alınır. Bazada xam avatar yox, kartın rəqəmsal izi və Telegram fayl identifikatoru saxlanılır. Klub kanalında avtomatik film tövsiyələri və həftəsonu müzakirə mövzuları paylaşılır; oyun nəticələri paylaşılmır."""
COMMANDS = {
    "start": "Botu başlat",
    "help": "İstifadə qaydaları",
    "sitat": "Təsadüfi sitat",
    "fakt": "Günün faktı və yeni faktlar",
    "tovsiye": "Kitab, film və sənət tövsiyəsi",
    "culture": "Yarış aç və ya qeydiyyatı yenilə",
    "culturemusic": "Arxivdən təsadüfi mahnı dinlə",
    "culturestart": "Yarışı başlat",
    "cultureleave": "Qeydiyyatdan çıx",
    "privacy": "Məxfilik",
    "culturestop": "Oyunu dayandır",
    "culturetop": "Qrup liderləri · ümumi xal",
    "cultureglobal": "Ümumi liderlər · cəmi xal",
    "cultureme": "Profil və statistikam",
    "passport": "Şəxsi Ozan kartı",
    "cultureleague": "Ozan Liqası · həftəlik və aylıq",
    "culturehelp": "Oyunun qaydaları",
    "ayarlar": "Qrup və paylaşım ayarları",
}
if env("PASSPORT_ENABLED", "true").lower() in ("0", "false", "off", "no"):
    COMMANDS.pop("passport", None)
    COMMANDS["cultureme"] = "Şəxsi statistikam"
HELP = (
    f"<b>{BRAND}</b>\n\n"
    + "\n".join("/" + k + " — " + v for k, v in COMMANDS.items())
    + "\n\nOyun üçün məni qrupa əlavə edin və adi mesajları oxuya bildiyimə əmin olun."
)


def rules(cfg):
    return f"""🏆 <b>{BRAND}</b>

İstənilən üzv /culture ilə mövzu seçib yarış aça bilər. İştirak etmək istəyən hər kəs, o cümlədən təşkilatçı, «Qoşul» düyməsinə basmalıdır. Ən azı bir nəfər qoşulduqdan sonra istənilən qrup üzvü «Başlat» düyməsi və ya /culturestart ilə yarışı başlada bilər.

🟢 <b>Asan:</b> Yeni oyun menyusunda standart olaraq seçilib. Dörd mövzuya uyğun variantdan birini seç. İlk düzgün cavab 10, ikinci 8, sonrakılar 6 xal gətirir. Yanlış cavaba xal verilmir. Seçimlər digər iştirakçılara göstərilmir.
🟡 <b>Klassik:</b> Cavabı özün yaz, ipuclarından istifadə et.
Ozan Liqasında bütün rejimlərin xalları birlikdə hesablanır. Ozan kartı: Silver (LVL 1–35), Platinum (LVL 36–75), Gold (LVL 76–100). Maksimum LVL 100-dür; sonra da xallar Liqaya əlavə olunur. Mini App-də təkbaşına da oynamaq mümkündür; bunun üçün Ozanlar kanalına abunə olmaq lazımdır.

<b>Hər tur ən çox {cfg.duration} saniyədir.</b> Asan rejimdə variantı seç; Klassik rejimdə cavabı qrupa yaz və ya «Gizli cavab yaz» düyməsinə basıb botun şəxsi mesajına cavab ver. Klassik rejimdə ilk düzgün cavab gələn kimi ipucları dayanır. Bütün qeydiyyatlı oyunçular cavab verəndə və ya vaxt bitəndə nəticə avtomatik açıqlanır, sonra növbəti sual gəlir.

Əsərin və ya tikilinin adını yaz. Fəlsəfədə filosofun adı və ya soyadı, tarixdə soruşulan şəxs, hadisə və ya anlayış kifayətdir. 🌎 Dünya Mədəniyyətində şəkildən milli yeməyi, festivalı, geyimi, sənətkarlığı və ya musiqi alətini tanı. 🏳️ Bayraqlar kateqoriyasında ölkəni bayrağına görə tap. 💬 Aforizmlərdə sözün müəllifini, 🐾 Heyvanlarda şəkildən heyvanın adını tap.

«🎼 Musiqi» mövzusunda səsli sual gələndə 20 saniyəlik parçaya qulaq as: Asan rejimdə uyğun variantı seç, Klassik rejimdə yalnız mahnının adını yaz. Tur bitəndə «Tam musiqini dinlə» düyməsi kanaldakı paylaşımı açır.

Düzgün cavab verən hər kəs turda bir dəfə xal alır. Klassik rejimdə ipucundan əvvəl düzgün cavab 10, ipuclarından sonra 7, 5 və ya 3 xal gətirir. Ən çox xal toplayanlar birinciliyi bölüşür.

/cultureleave ilə qeydiyyatdan çıx, /culture ilə açıq qeydiyyat panelini yenilə. Təşkilatçı və ya inzibatçı /culturestop ilə yarışı dayandıra bilər."""


def sync_profile(bot, db, mini_app_url=""):
    record_profile(False)
    path = ROOT / "assets/avatar.jpg"
    avatar = sha256(path.read_bytes()).hexdigest()
    meta = sha256(str((COMMANDS, BRAND)).encode()).hexdigest()
    previous = db.bot_runtime.find_one({"_id": "profile"}) or {}
    if previous.get("meta") != meta:
        commands = [types.BotCommand(k, v) for k, v in COMMANDS.items()]
        # About and Description are managed manually by the bot owner.
        if not (
            bot.set_my_name(BRAND)
            and bot.set_my_commands(commands)
        ):
            return
        db.bot_runtime.update_one(
            {"_id": "profile"}, {"$set": {"meta": meta}}, upsert=True
        )
    if previous.get("avatar") != avatar:
        with path.open("rb") as f:
            if not bot.set_my_profile_photo(types.InputProfilePhotoStatic(f)):
                return
            db.bot_runtime.update_one(
                {"_id": "profile"}, {"$set": {"avatar": avatar}}, upsert=True
            )
    if mini_app_url and previous.get("menu_url") != mini_app_url:
        if bot.set_chat_menu_button(menu_button=types.MenuButtonWebApp(
            text="App-də oyna", web_app=types.WebAppInfo(url=mini_app_url)
        )):
            db.bot_runtime.update_one(
                {"_id": "profile"}, {"$set": {"menu_url": mini_app_url}}, upsert=True
            )
    record_profile(True)
