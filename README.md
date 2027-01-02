# OzanCulture

[**@ozanculture_bot**](https://t.me/ozanculture_bot) · Ozanlar Derneyi

Azerbaycan Türkçesiyle çalışan bağımsız Telegram botu. Oyun gruplarda oynanır. Günlük kültür içeriklerine özel sohbetten de erişilebilir. Doqquz kateqoriyada 1933 sual qeydi (280 film və 280 serial üçün əyani yoxlanmış afişalar daxil), 30 gerçek bilgi kartı, 18 ek kültür içeriği ve [mənbəsi göstərilən 545 şəkil](assets/SOURCES.md) depoyla birlikte gelir.

<p>
  <img src="assets/avatar.jpg" width="150" alt="OzanCulture">
  <img src="assets/templates/winner.jpg" width="200" alt="Örnek tur kartı">
  <img src="assets/templates/final.jpg" width="200" alt="Ortak kazananlar">
  <img src="assets/templates/daily.jpg" width="200" alt="Örnek günlük kart">
</p>

## İlk kurulum

1. Bot anahtarı daha önce paylaşıldıysa **@BotFather → /revoke → @ozanculture_bot** ile iptal edin. Yalnızca yeni anahtarı Render'ın gizli ortam değişkeni alanına girin. Sohbete, GitHub'a, bağlantıya veya hata raporuna anahtar eklemeyin.
2. MongoDB Atlas'ta ayrı bir veritabanı kullanıcısına yalnızca `ozan_culture` veritabanı üzerinde `readWrite` verin. Bağlantı dizesindeki kullanıcı adı ve parolada özel karakterleri URL kodlayın. Atlas Network Access bölümünde Render servisinin yayımladığı çıkış IP aralıklarına erişim verin. Yerel testlerde yalnızca gereken IP'yi açın.
3. Render'da **New → Blueprint** ile gizli `cebo00/ozan-culture-bot` deposunun `main` dalını seçin. GitHub erişimini bu depoyla sınırlandırabilirsiniz. `render.yaml` tek bir ücretli Starter web servisi tanımlar. Render'ın gösterdiği ücreti ve bölgeyi dağıtmadan önce inceleyin. Saatli işler ve sürekli polling için uykuya geçen ücretsiz servis güvenilir değildir.
4. İlk kurulumda `BOT_TOKEN` ve `MONGO_URI` değerlerini Render'a girin. Diğer ayarlar aşağıdadır. GitHub Actions açık olmalıdır. Sonraki dağıtımlar, bağlı dalın CI kontrolleri başarılı olduğunda otomatik başlar.
5. Bot bir kez MongoDB'ye bağlanır, içeriği yükler, Telegram kullanıcı adının `ozanculture_bot` olduğunu kontrol eder ve profil, avatar, komut menüsünü uygular. Loglarda `Polling ready` arayın. Profil hatası oyunları durdurmaz. Güncelleme başarısızsa ağ veya yetki sorununu düzeltip yeniden başlatın.
6. Grup üyelerinin sıradan cevaplarını almak için botu grupta yönetici yapın veya BotFather'da `/setprivacy` ile grup gizliliğini kapatıp botu gruba yeniden ekleyin. Yönetici denetiminde Telegram'ın diğer üyeler hakkında güvenilir durum döndürmesi için botun grupta yönetici olması önerilir. Kimlik doğrulanamazsa ayar değişikliği reddedilir.
7. Özel sohbette `/start`, grupta `/culture` ile deneyin. Her grup için yönetici `/ayarlar` üzerinden günlük paylaşımı açabilir. Canlı oyunda yönetici değişiklikleri sonraki oturuma uygulanır.

## Komutlar

| Komut | Açıklama |
| --- | --- |
| /start, /help | Ana menyu və əmrlər |
| /fakt | Günün faktı və növbəti faktlar |
| /sitat, /tovsiye | Sitat və tövsiyə |
| /culture, /culturehelp | Oyun menyusu və qaydalar |
| /culturemusic | Arxivdən təsadüfi tam mahnı · şəxsi çat və qrup |
| /culturestart | Qrupun istənilən üzvü yarışı başlada bilər |
| /cultureleave | Qeydiyyatdan çıxmaq |
| /privacy | Məlumatların istifadəsi və məxfilik |
| /culturestop | Oyunu başladan şəxs və ya inzibatçı üçün dayandırma |
| /culturetop, /cultureglobal | Qrup və ümumi liderlər |
| /cultureme | Şəxsi profil, ad, statistika və nailiyyətlər |
| /cultureleague | Ozan Liqası — həftəlik/aylıq, qrup/ümumi xal |
| /ayarlar | İnzibatçılar üçün gündəlik paylaşım, ipucları və tur sayı |

Eski `/medeniyyet` komutları kullanılabilir. Günün kartı ve isteğe bağlı 09.00 paylaşımı aynı 30 bilgilik sırayı kullanır. `/fakt` her çağrıda sıradaki kartı getirir. Bulmacalar ana menüde “Sənət dünyası” bölümündedir.

### OzanCulture — yeni versiya

- **Asan:** yeni oyun menyusunda standart olaraq seçilib; hər turda eyni kateqoriyadan dörd məzmun baxımından əlaqəli, qarışdırılmış cavab variantı 2×2 görünür; A/B/C/D etiketləri yoxdur. Qeydiyyatdan keçmiş hər oyunçu yalnız bir dəfə seçim edir; seçimlər və düzgünlük tur bitənədək digər oyunçulara göstərilmir. Birinci düzgün cavab 10, ikinci 8, digər düzgün cavablar 6 xal gətirir; yanlış cavablar 0 xaldır. Hamı cavab verdikdə və ya vaxt bitdikdə nəticə açıqlanır. Bütün qeydiyyatlı iştirakçılar cavab veribsə, qısa (2 saniyəlik) nəticə fasiləsindən sonra növbəti tur başlayır.
- **Klassik:** sərbəst yazılı cavab, gizli cavab və ipucu mexanikası qorunur. Bütün qeydiyyatlı oyunçular etibarlı cavab cəhdi etdikdə və ya vaxt bitdikdə nəticə avtomatik açıqlanır. İstəyə görə seçilə bilər. Ekspert yeni oyunlar üçün bağlanıb; köhnə xallar saxlanılır.
- **Qarışıq:** seçilən kateqoriyalar təsadüfi ardıcıllıqla növbələşir; hər tam dövrdə mövcud kateqoriyaların hərəsindən bir sual seçilir. Musiqi arxivinin böyük olması onun digər kateqoriyaları sıxışdırmasına səbəb olmur. Eyni balans Mini App-də də tətbiq edilir.
- **Ozan Liqası:** `/cultureleague` düymələrindən həftəlik və aylıq reytinqi, qrup və ümumi sıralamanı seçin. Həftə Bakı vaxtı ilə bazar ertəsi, ay təqvim ayının ilk günü başlayır. Birbaşa `/cultureleague month global` da mümkündür. `/culturetop` və `/cultureglobal` bütün rejimlərin xallarını birlikdə hesablayır. Mini App-in xalları ümumi reytinqə daxildir.
- **Profil və nailiyyətlər:** `/cultureme` Telegram-da görünən cari adı, oyun və düzgün cavab sayını, xalları, kateqoriya statistikalarını və qazanılan titulları göstərir. Mövcud xal qeydlərindən hesablanır; köhnə məlumatlar silinmir.
- **Dünya Mədəniyyəti:** 90 şəkilli sual (30 milli yemək, 30 festival, 30 ənənəvi geyim/sənətkarlıq/musiqi aləti). Asan rejimdə eyni subtipə aid yaxın variantlar seçilir.
- **Bayraqlar:** 195 dövlət (193 BMT üzvü və 2 müşahidəçi dövlət), hamısı şəkilli; 40 əvvəlki bayraq öz ID-si ilə köçürülüb, 155 yeni bayraq əlavə edilib. Hər bayraq üçün yalnız ölkənin adı soruşulur. Variantlar rəng və düzülüşün oxşarlığına əsaslanır.
- **Aforizmlər:** 150 təkrarsız sitat, 15 müəllif; Azərbaycan dilinə yeni tərcümə edilmiş ictimai mülkiyyətə aid klassik mətnlər ilkin nəşrlərlə yoxlanıb. Sual fikrin hansı müəllifin əsərində yer aldığını soruşur; eyni dövr və mövzuya aid müəlliflər variant kimi seçilir. Mənbə və ilkin parça hər qeyddə saxlanılır.
- **Heyvanlar:** 250 fərqli heyvanın real, lisenziyalı fotoşəkli; uyğun taksonomik/fiziki oxşarlıqları olan variantlar, yerli SHA-256 ilə yoxlanılan şəkil paketləri. [Foto müəllifləri və lisenziyalar](assets/SOURCES_ANIMALS.md).
- **Menyu:** Telegram qrupunda sadə standart düymələr; Mini App-də mövzuya uyğun illüstrasiyalı 2 sütunlu kartlar. Bayraqlar və Qarışıq rejim tam enlidir.
- **Ədəbiyyat:** kitab, poeziya və teatrın 350 sualı bir kateqoriyadadır. Əvvəlki xallar və nailiyyətlər saxlanılır; cavab variantları əsərin növünə uyğun seçilir. **Rəsm və Memarlıq:** hər kateqoriyada 130 oynanıla bilən sualın hamısında real şəkil var. Əvvəlki 220 şəkil qorunub, 40 yeni şəkil əlavə olunub. Yayımlanmasına uyğun lisenziya təsdiqlənməyən 19 rəsm əvvəlki ID-ləri və xal tarixçəsi ilə bankda qalır, lakin sual seçimindən çıxarılıb; onların yerinə 19 yeni, açıq hüquqlu əsər əlavə olunub. Telegram və Mini App şəkil yüklənməzsə yazılı suala keçmir, eyni kateqoriyadan şəkilli sualla əvəz edir və ya avtomatik yenidən sınayır.

### Ozan kartı və həftəlik kanal paylaşımları (v2.5)

- `/cultureme` profili və geniş statistikaları kartla birlikdə göstərir; `/passport` şəxsi çatda eyni kartı açır. Kart yalnız **OzanCulture** xallarına və nailiyyətlərinə əsaslanır; MIŞ və digər botların hesablamaları ilə əlaqə qurmur. Kartın loqosu, rəngləri və kimlik formatı klub brendindən gəlir; ad-soyad əvəzinə Telegram nicki (@username, yoxdursa görünən ad) avtomatik göstərilir.
- LVL 1 sıfır XP-dən başlayır. LVL L üçün tələb olunan cəmi XP = 15(L−1)² + 135(L−1): LVL 2 = 150, LVL 5 = 780, LVL 10 = 2430, LVL 20 = 7980, LVL 50 = 42630. Hər növbəti səviyyə əvvəlkindən 30 XP baha olur. Maksimum LVL 100-dür (160380 XP); ondan sonra XP və Liqa xalları toplanmağa davam edir. Ozan kartının görünüşünü oyunçunun öz səviyyəsi müəyyən edir: Silver 1–35 (gümüş-qrafit), Platinum 36–75 (parlaq soyuq platin, polad-mavi metalik), Gold 76–100 (tünd antik qızıl). Xitablar 5/10/20/30/50/75/100-cü səviyyələrdə yüksəlir. Ümumi köhnə nailiyyətlər tarixçədə saxlanılır, amma Ozan kartında və profilin nailiyyət hissəsində yalnız kateqoriya ustalığı göstərilir. Ustalıq xalları əsas XP/Liqa xallarına əlavə edilmir. Culture qələbəsi tam bitmiş qrup oyununun birinci yeri, o cümlədən bərabər birincilərdir. Köhnə qələbələr yalnız tamamlanması sübut edilən saxlanmış sessiyalardan bərpa olunur; yeni qələbələr idempotent qeydə alınır. Kültür IQ faizi cavab verilmiş unikal turların düzgün cavab nisbətidir (psixometrik IQ deyil).
- **Kateqoriya ustalığı:** I Bilici (65%, 25 ustalıq xalı), II Mütəxəssis (75%, əlavə 75), III Ustad (85%, əlavə 200). Dəqiqlik son 30 fərqli sualın ən son cavabı ilə ölçülür; eyni sual unikal düzgün cavab sayını yalnız bir dəfə artırır. Minimum fərqli düzgün cavablar: Dünya Mədəniyyəti 20/45/70; Rəsm, Memarlıq, Fəlsəfə 30/60/100; Tarix 30/70/115; Bayraqlar 40/90/150; Aforizmlər 30/70/115; Heyvanlar 40/100/190; Film/Serial, Ədəbiyyat, Musiqi 50/120/220. Qazanılmış rütbə sonradan geri alınmır; hər mərhələ bir dəfə hesablanır. Köhnə düzgün cavablar sual ID-si mövcud olduqda hesablanır, keçmiş bayraqlar ustalıq hesabında Bayraqlara daxildir. Kart ən yüksək üç kateqoriyanı (pillə, dəqiqlik, nisbi unikal düzgün cavab sayı) göstərir. Mini App-də bütün on bir kateqoriyanın irəliləyişi görünür. Kartın #OD ili Bakı təqviminə uyğun dinamikdir və il dəyişəndə köhnə file_id təkrar istifadə olunmur. /cultureme kartının altında 2×2 menyu var: Oyun məlumatları, Kateqoriyalar, Nailiyyətlər, LVL. Bölmələr eyni mesajın alt yazısını yeniləyir; Geri əsas menyuya qaytarır, Bağla mesajı silir. Düymələr yalnız kart sahibinə aiddir.
- Ozan kartı yalnız ekranda görünən məlumat və ya avatar dəyişəndə çəkilir. MongoDB `passport_cache` istifadəçi üzrə bir heş və Telegram file_id saxlayır; eyni kart yenidən yaradılmır. Fayl ID-si etibarsızlaşarsa kart yenilənir. Avatar bazada xam şəkil kimi saxlanılmır.
- Səviyyə artımı həmin qrupda normal tur nəticəsində təbriklə qeyd olunur (əlavə mesaj və ya avtomatik avatar paylaşımı yoxdur). Eyni səviyyə iki dəfə təbrik edilmir.
- **Hər çərşənbə axşamı 15:00 (Bakı):** @ozanlaraz kanalına film afişası və eyni mesajın altında spoilersız Azərbaycan dilində təhlil, sonda `#film`. 52 redaksiya yazısı növbələnir; IMDb balı rəsmi gündəlik məlumat dəstindən yoxlanılır (IMDb qeyri-kommersiya istifadəsi üçün rəsmi mənbə qeydi /credits bölməsindədir). 24 dekabr 2026 cümə axşamı saat 15:00 yalnız bir dəfə Local Hero (1983) xüsusi tövsiyəsi paylaşılır; normal çərşənbə axşamı cədvəli dəyişmir; `/filmpreview` botun şəxsi çatına kanal paylaşımının nümunəsini göndərir, canlı kanala toxunmur. Ozan Liqası və oyun nəticələri kanalda avtomatik paylaşılmır. Kanalda bot administratoru üçün yalnız mesaj paylaşma (`can_post_messages`) izni lazımdır. Uğurlu paylaşım qeydləri təkrar yayımlanmanın qarşısını alır; qeyri-müəyyən Telegram cavabının ardınca təkrar mesaj göndərilmir.
- Bu versiya əvvəlki sabit `84a183c` (v2.4.1) üzərində ayrıca dəyişiklikdir. Geri qaytarmaq üçün `PASSPORT_ENABLED=0`, `CULTURE_FILM_POSTS=0` təyin edin və yenidən yayımlayın, yaxud v2.5 merge commit-inə revert tətbiq edin. Əvvəlki xallar və qələbə qeydləri silinmir. About/Description yalnız sahib tərəfindən əl ilə idarə olunur.
- `/health` → `X-Culture-Channel-Posts: ready` kanal paylaşım iznini göstərir; `X-Culture-Weekly-Film` və `X-Culture-Weekly-Top3` son cəhdin tarixini və nəticəsini göstərir.

- **Cümə, şənbə, bazar 18:00 (Bakı):** @ozanlaraz kanalında müzakirə mövzusu; müzakirə saatı 22:00~23:00. İlk paylaşım 1 yanvar 2027. Nümunə üçün botun şəxsi çatında `/discussionpreview` (kanala yazmır). Daimi şablon, kliklənən söhbət linki və yalnız dəyişən sual. Mövzular ayrıca `editorial/discussion-topics` budağındakı `data/discussion_schedule.json` faylından tarixə uyğun seçilir; GitHub əlçatan deyilsə lokal ehtiyat siyahı istifadə edilir. Eyni sual təkrarlanmır; qeyri-müəyyən çatdırılma təkrar göndərilmir. `CULTURE_DISCUSSION_POSTS=0` ilə dayandırmaq olar. Film cədvəli və oyun xalları dəyişmir.

### Telegram Mini App

Mini App Telegram daxilində açılır. 10 suallıq fərdi viktorina, hər sual üçün 30 saniyə və düzgün cavaba 10 xal, profil, nailiyyətlər, kateqoriya statistikası və həftəlik/aylıq ümumi liqa mövcuddur. Hər Bakı təqvim günündə ilk yarış reytinqə hesablanır; sonra məhdudiyyətsiz məşq oyunları mümkündür. Mini App kateqoriyalarının öz ikonları və rəng vurğuları var; Telegram qrupunda kateqoriya adı ayrıca yığcam başlıq kimi görünür. Yalnız Ozanlar kanalının abunəçiləri oynaya bilər. Bot kanalda administrator olmalıdır. `APP_CHANNEL` standart `@ozanlaraz`-dır; `APP_CHANNEL_URL` ayrıca abunə keçidini təyin edə bilər. Botun profilindən və ya şəxsi çatın «App-də oyna» düyməsindən açın. Əvvəlki giriş linkləri uyğunluq üçün işləyir.

Render eyni HTTPS xidmətində `/app/` səhifəsini təqdim edir. `RENDER_EXTERNAL_URL` mövcuddursa açılış ünvanı avtomatik qurulur; başqa HTTPS domeni üçün `MINI_APP_URL=https://your-host.example/app/` təyin edin. Bot avtomatik olaraq şəxsi çatın Menu Button-unu “App-də oyna” olaraq qurur. Bot profilindəki əsas “Open App / Launch App” düyməsi üçün bot sahibi ayrıca @BotFather → My Bots → @ozanculture_bot → Bot Settings → Main Mini App bölməsindən `https://ozan-culture-bot.onrender.com/app/` ünvanını aktiv etməlidir. Bu profil ayarı Bot API ilə dəyişdirilmir. Mini App yalnız Telegram-ın imzaladığı, müddəti bitməmiş `initData` ilə verilənlərə giriş verir. Bot tokeni brauzerə göndərilmir.

Yayımdan sonra Android Telegram-da «App-də oyna» düyməsi ilə açıb kanal abunəliyinin yoxlanmasını, oyun nəticəsini, adı və reytinqi sınaqdan keçirin. `/health` başlığında `X-Culture-App-Channel: ready` son admin yoxlamasının uğurunu göstərir. URL-ni adi brauzerdə açanda şəxsi məlumatların əlçatan olmaması gözlənilir.

### Oyun

Tek konu, karışık veya çoklu seçim kullanılabilir. Aynı grupta tek oyun olur. Farklı grupların oyunları ve ayarları ayrıdır. Varsayılan 10 turdur. Yönetici 5, 10, 15, 20 veya 30 tur seçebilir. Yeterli içerik yoksa oturum tekrarsız soru sayısında biter.

- Her üye `/culture` ile konu seçip bir yarış başlatabilir. Düzenleyen de dahil olmak üzere oynamak isteyen herkes **Qoşul** ile kaydolur. En az bir oyuncu katıldığında yarış başlatılabilir. Kayıt süresiz açıktır. Her grup üyesi en az bir kayıtlı oyuncu varsa **Başlat** düğmesiyle veya `/culturestart` komutuyla yarışı başlatabilir. Durdurma yetkisi değişmemiştir. İsimler aynı mesajda güncellenir. `/cultureleave` kaydı iptal eder. Kayıt açıkken `/culture` paneli son mesaja taşır; eski panel kaldırılır.
- Her soruda tek cevap yeterlidir. Felsefede filozofun adını veya soyadını, tarihte sorulan kişi, olay veya kavramı, diğer konularda eserin ya da yapının adını yazın. Örneğin **Kant** veya **Səfillər**.
- Katılımcılar en fazla 30 saniye içinde gruba yazabilir veya **Gizli cavab yaz** bağlantısıyla özel sohbette botun tur mesajına yanıt verebilir. Telegram isterse önce “Başlat”a basın. Özel sohbette her denemeyi ilgili mesaja yanıt olarak gönderin. Gruptaki cevapları diğer oyuncular görebilir.
- İlk doğru cevap ipuçlarını durdurur. Kayıtlı herkes geçerli bir cevap verdiğinde veya turun özgün süresi dolduğunda sonuç hemen açıklanır. Diğer oyuncular özgün süre içinde cevap verebilir. Her oyuncunun ilk doğru cevabı bir kez puanlanır. Yeni Klassik oyunlarında ilk ipucundan önce 15 puan alınır. 10, 18 ve 25. saniyelerde gelen ipuçları puanı sırasıyla 12, 9 ve 6’ya düşürür. Devam eden eski oturumlar kendi puan tablosuyla tamamlanır.
- Sonuçta cevap, doğru cevaplayanların sayısı ve en fazla altı isim görünür. Sonraki soru veya final tablosu doğru cevaptan 3 saniye, zaman aşımından 5 saniye sonra gelir. Finalde ilk 10 ve en yüksek puanı paylaşan herkes gösterilir. Sıfır puanla kazanan ilan edilmez.
- Hər qrupda əvvəlcə görülməmiş suallar seçilir. Bir yarışda eyni mənbə yalnız bir dəfə istifadə edilir. Növbəti yarışda əvvəllər göstərilmiş şəkil və sitatlara aid digər suallar daha sonra gəlir. Köhnə mifologiya sualları deaktiv qalır.
- 560 təsdiqli afişa aktiv olduqda 2 265 əsas sual və 2 700 əlavə sual, cəmi 4 965 sual oynanılır. Film/Serial 860, Ədəbiyyat 650, Rəsm və Memarlıq hərəsi 430, Fəlsəfə 430, Tarix 450, Dünya Mədəniyyəti 390, Bayraqlar 195, Aforizmlər 450, Heyvanlar 550 və Musiqi 130. Kanalın səsli arxivi bu saya daxil deyil.
- `data/variants/*.json` suallarının hər biri `parent` vasitəsilə əsas sualın şəkli, afişası və ya mətn mövzusu ilə əlaqəlidir. Müstəqil sual identifikatoru `x_<parent>_<növ>` formasındadır. `answer` qəbul edilən cavabları, `options` üç yanlış variantı, `ask` qısa cavab təlimatını saxlayır. Əsas sualın deaktiv edilməsi ona bağlı sualları da seçimdən çıxarır.
- Bot işə düşəndə çatışmayan qeydləri `cultural_variants` kolleksiyasına əlavə edir. Mövcud qeydlər, oyunlar və xallar qorunur. `python -m scripts.manage_content validate` hər iki bazanı yoxlayır. İxrac zamanı əlavə suallar ayrıca `variants/questions.json` faylına yazılır.
- Yanıt metinleri kaydedilmez. Üye kimliği, görünen ad, zaman, grup, tur ve puan bilgileri saklanır. Kişisel istatistikte ilk tur oynandığında kayıtlı katılımcılar sayılır. Kategori istatistikleri katılımcının o konuda bir mesaj göndermesine bağlıdır. Özel cevapların geçici yönlendirme kayıtları bir saat sonra temizlenir. Global tabloda görünen adlar gruplar arasında görünür.

### Film/Serial afişaları (TMDB)

Film kataloqundakı 329 filmin 280-i (278 dünya filmi, 2 Azərbaycan filmi) üçün adı görünməyən real afişa əl ilə yoxlanıb. Bunlara 280 yoxlanmış, yazısız serial afişası əlavə edilib: Film/Serial kateqoriyasında cəmi 560 afişa. Əvvəlki film qeydləri saxlanılır. Ən azı 200 dünya filminin afişası təsdiqlənəndə yalnız yoxlanmış afişalı film və seriallar qrup və Mini App oyunlarına daxil edilir. Serialların TMDB identifikatorları film identifikatorlarından ayrı yoxlanılır. Uyğun afişa tapılmayan köhnə filmlər silinmir, amma yazılı film sualı kimi göstərilmir.

1. Qeyri-kommersiya istifadə üçün [TMDB developer API](https://developer.themoviedb.org/docs/faq) hesabında API Read Access Token yaradın. Tokeni heç vaxt söhbətdə və ya repoda paylaşmayın. GitHub → Settings → Secrets and variables → Actions → New repository secret: `TMDB_READ_TOKEN`. Render üçün token lazım deyil.
2. Actions → **Discover film poster candidates** → Run workflow (limit 0 = bütün filmlər və seriallar). `film-poster-candidates` artefaktında yalnız namizəd metadata olur; bu avtomatik təsdiq deyil. Alternativ yerli yol: `TMDB_READ_TOKEN` gizli mühit dəyişəni ilə `python -m scripts.film_posters discover`.
3. `.poster-review/candidates.json` faylını götürün. Hər uyğun namizəd üçün `python -m scripts.film_posters preview film_001 1` (film ID və nömrəni dəyişin); film və ya serialın eyniliyini və afişada adın/yazının görünmədiyini vizual yoxlayın. Rəsmi TMDB kredit loqosu [Logos & Attribution](https://www.themoviedb.org/about/logos-attribution) səhifəsindən götürülüb, ölçü nisbəti və rəngləri saxlanılaraq PNG formatına çevrilib (`assets/tmdb-credit.png`). Yalnız yoxlanmış namizədi `python -m scripts.film_posters approve film_001 1 --title-free-reviewed` ilə təsdiqləyin. Standart nəticə `data/film_posters.json` link və hash manifestidir, afişa faylları repoya kütləvi yüklənmir.
4. Yetərli yoxlanmış manifest və rəsmi kredit loqosu olduqda ayrıca bake/release edin. Canlı bot yalnız təsdiqlənmiş və SHA-256 yoxlamasından keçən afişanı göstərir. Render açıldıqda 560 afişa arxa planda lokal, müvəqqəti server keşinə yüklənir (repoya şəkil əlavə edilmir). Qrupda mövcud Telegram file ID-si, sonra lokal keş, yalnız lazım gəldikdə TMDB CDN istifadə olunur; Mini App də eyni keşi istifadə edir. Telegram 429 geri qaytaranda onun retry_after vaxtı gözlənilir; tur başlamır və xallar silinmir. Afişa dəyişibsə və ya açılmırsa, həmin sualı başqa təsdiqli film və ya serialla əvəz edir; bütün cəhdlər uğursuz olarsa oyun bitmir, 30 saniyəlik fasilədən sonra avtomatik yenidən sınanır. /health-də X-Culture-Poster-Cache yüklənmiş/yoxlanmış afişaların sayını, X-Culture-Poster-Retry-* isə müvəqqəti xətaların sayını göstərir. Asan və Klassik rejimlərində və Mini App-də sualda afişa, kateqoriya başlığı və “Bu film hansıdır?” və ya “Bu serial hansıdır?” yazısı olur; Asan rejimdə variantlar müvafiq olaraq film və ya serial adlarıdır. Şəkil kreditləri `/credits` və Mini App-in ayrıca kredit bölməsindədir, botun About/Description hissəsi dəyişdirilmir.

### Mahnılar kanalından sesli sorular

`@mahnlar_77` kanalında botun yönetici olması gerekir. Kanal kimliği sabittir. Bot kanala yazmaz ve gönderileri değiştirmez. Yeni bir ortam değişkeni gerekmez.

1. Kanal yöneticisi [1592 numaralı gönderiyi açar](https://t.me/ozanculture_bot?start=music_1592) veya botun özel sohbetine tek bir `https://t.me/mahnlar_77/1592` bağlantısı gönderir. Bot yetkiyi Telegram'dan doğrular. **Mahnını əlavə et** yalnızca o gönderiyi yöneticinin özel sohbetine iletir ve örneği hazırlar. Bot API eski gönderilerin listesini vermez.
2. Yalnızca oyun için kullanma izniniz olan kayıtları ekleyin. **Əlavə et və avtomatik qəbulu aç** ayrıca yeni ses gönderilerini de alır. Otomatik alım ilk kurulumda kapalıdır. Özel sohbette `/musiqi` ile durumuna bakabilir veya kapatabilirsiniz. Yeni gönderilerin otomatik alımı ile eski arşivin taranması birbirinden bağımsızdır.
3. Kaynağın paylaşılabilir, en az 20 saniyelik ve en fazla 20 MB büyüklüğünde bir ses kaydı olması gerekir. MP3, M4A, AAC, Ogg/Opus, WebM, FLAC ve WAV kayıtları etiketsiz bir MP3 örneğine dönüştürülür. Bot başlığı ve sanatçıyı Telegram ses bilgilerinden veya “Sanatçı - Başlık” biçimindeki dosya adından ya da açıklamadan okur. Eksik bilgiyi `/mahni 1592 İfaçı — Mahnının adı` ile verin. Yanlış kaydı yeni oyunlardan çıkarmak için `/mahnisil 1592` kullanın.
4. [Arşiv panelini](https://t.me/ozanculture_bot?start=music1000) açıp **1000 mahnıya çatdır** ile başlatın. Hedef, 1592 numaralı gönderiden önceki toplam 1.000 farklı çalınabilir şarkıdır. Önceden tamamlanan 100 parça bu toplama dahildir. Yeni paylaşımlar ayrı sayılır. Bot eski konumundan devam eder. Gerekirse önceki sürümün dosya biçimi nedeniyle atladığı gönderileri de kontrol eder. Telegram geçici kopyaları yalnızca onay veren kanal yöneticisinin botla özel sohbetine sessizce iletir. Bot geçici kopyayı siler. Silme başarısız olursa tarama durur. İlerleme MongoDB'de saklanır. `/musiqi` ile duraklatabilir, devam edebilir ve sayıyı görebilirsiniz. Arşiv biterse ulaşılan gerçek sayı bildirilir.
5. Grupta `/culture` → **🎼 Musiqi** sesli ve yazılı soruları birlikte kullanır. Sesli turların sonucunda tam parçaya bağlantı verilir. Özel sohbette veya grupta `/culturemusic` ise bir oyun başlatmadan arşivden rastgele bir tam şarkıyı Telegram üzerinden iletir. Bot yalnızca kullanıma izin verilen, başarıyla işlenmiş ve etkin gönderilerden seçer. O anda sorulan parçayı atlar ve sohbet başına son 10 gönderi numarasını `content_history` içinde tutar. Eski `/dinle` kısayolu hâlâ çalışır.
6. Ayrı bir iş parçacığı `music_imports` kuyruğunu işler. FFmpeg, `imageio-ffmpeg` paketiyle kurulur. Render üzerinde tam dosya geçici bir bellek dosyasından okunur. 20 saniyelik etiketsiz MP3 (yaklaşık 240 kB) ve ilk başarılı gönderimin Telegram dosya kimliği `media_cache` içinde saklanır. JSON dışa aktarma ses verisini içermez. Taşımada MongoDB yedeğini kullanın. `/health` yanıtında `X-Culture-Music: ready` son kanal yöneticiliği kontrolünün başarılı olduğunu gösterir. `X-Culture-Tracks` hazır parça sayısını, `X-Culture-Older` 1592 öncesi hazır parça sayısını, `X-Culture-Auto` yeni parça alımının açık veya kapalı olduğunu, `X-Culture-Archive` ise kuyruğun durumunu bildirir.

## Yerel çalıştırma

Python 3.12 ve MongoDB gereklidir. `.env.example` ayar isimlerini gösterir. Uygulama doğrudan süreç değişkenlerini okur. Aşağıdaki Bash komutları gizli değerleri terminal geçmişine yazmaz. Render çalışırken aynı botu yerelde başlatmayın.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m scripts.manage_content validate
python -m pytest -q
read -rs -p "Yeni Telegram anahtarı " BOT_TOKEN && echo
read -rs -p "MongoDB bağlantısı " MONGO_URI && echo
export BOT_TOKEN MONGO_URI
python bot.py
```

| Değişken | Varsayılan |
| --- | --- |
| BOT_TOKEN, MONGO_URI | Zorunlu, gizli |
| MONGO_DB | ozan_culture |
| TIMEZONE | Asia/Baku |
| PORT | 10000 veya Render'ın sağladığı port |
| ROUND_SECONDS | 30 |
| HINT_SECONDS | 10,18,25 (artan sırada, boşsa kapalı) |
| FUZZY_THRESHOLD | 90 (80–100) |
| MINI_APP_URL | İsteğe bağlı HTTPS URL; Render otomatik |
| APP_CHANNEL | @ozanlaraz |
| APP_CHANNEL_URL | https://t.me/ozanlaraz |

Önceki kurulumda 60 saniye ve varsayılan ipuçları kullanıldıysa otomatik olarak yeni sürelere geçilir. Gönderilmiş bir sorunun süresi değişmez.

`GET /health` ve `HEAD /health` işlemin ayakta olduğunu bildirir. Telegram veya MongoDB bağlantısını garanti etmez. MongoDB kesintisinde puanlı oyun duraklar, yeniden bağlantıda UTC zaman damgalarına göre devam edilir. Geçmiş ipuçları topluca gönderilmez. Günlük paylaşım Bakü saatiyle 09.00'dan itibaren aynı günün ilk uygun taramasında gönderilir. Bot kapalıysa o gün içinde yeniden başlatıldığında telafi edilir.

## İçerik ekleme ve yedekleme

- `data/cultural_questions.json` içinde benzer kategorideki bir nesneyi kopyalayıp benzersiz bir `_id` verin. Felsefede `answers.creator`, diğer kategorilerde `answers.title` zorunludur. Dizinin ilk cevabı ekranda görünür, diğerleri kabul edilen alternatiflerdir. Diğer alanlar ve eski `bonus` bilgileri puanlamaya katılmaz. Üç ipucu ve kısa açıklama yazın. `enabled: false` ile devre dışı bırakın.
- `data/culture_data.json` içinde `sitat`, `fakt`, `tovsiye` veya `tapmaca` türünde yeni bir kayıt ekleyin. Telif hakkı olan uzun metinler veya izinsiz müzik eklemeyin. Bilgi ve lisans doğrulaması editör sorumluluğundadır.
- Görseli kullanım hakkını doğruladıktan sonra `assets/media` altında JPEG olarak saklayın. Orijinal başlık, yaratıcı, kaynak, lisans ve atıf bilgilerini `media` nesnesinde belirtin. `clue: false` görselin çözümde gösterilmesini sağlar. Çalışırken dış siteden dosya indirilmez.
- Başlangıçta eksik kayıtlar eklenir. Tek cevaplı oyuna geçerken yalnızca `data/legacy_clues.json` içindeki eski metinle birebir eşleşen altı soru metni güncellenir. Yönetici düzenlemeleri korunur. Var olan kayıtları değiştirmek için aşağıdaki komutları yetkili bir terminalde çalıştırın. Dışa aktarma yalnızca soru ve içerik JSON'larını kapsar. İçe aktarma eşleşen kayıtları günceller, listeden çıkarılmış kayıtları silmez. O anda oynanan turlar kendi soru kopyalarını kullanır.

```bash
python -m scripts.manage_content export ./backup
python -m scripts.manage_content validate ./data
python -m scripts.manage_content import ./data
```

## İşletim ve testler

`bot.py` giriş noktasıdır. `culture/` profil, içerik rotasyonu ve Telegram gönderimini yönetir. `games/cultural_game/` oyun, cevap doğrulama, puanlama ve Pillow kartlarını içerir. `database.py` bağlantı, indeksler ve tek çalışan kilidini, `scheduler.py` sıralı grup işleri ile zamanlayıcıyı yönetir.

MongoDB koleksiyonları `cultural_questions`, `cultural_content`, `cultural_games`, `cultural_scores`, `cultural_history`, `group_settings`, `content_history`, `media_cache` ve `bot_runtime` olarak ayrılır. Yeni oyunlarda `members` kayıtlı oyuncuları, `pending` tur kapanana kadar ilk doğru cevapların puanlarını tutar. Ödüller oturum, tur ve oyuncu başına benzersizdir. Mevcut puan kayıtları korunur. Durum kaydı ile puan kaydı arasında kesinti olursa başlangıçta aynı ödül kimlikleri tekrar işlenir. Telegram ağ hatalarında bir gönderinin gerçekten teslim edildiği her zaman belirlenemez. Günlük otomatik gönderim için tekrar yerine olası eksik teslim tercih edilir.

`/health` yanıtındaki `X-Culture-Poll: recent` değeri, son 60 saniyede Telegram’dan en az bir başarılı `getUpdates` yanıtı alındığını belirtir.

Telegram 409 hatasında başka bir bot sürecini veya aynı anahtarla çalışan webhook'u kontrol edin. Tek örnek kullanın. Render geçişlerindeki MongoDB kilidi aynı veritabanını paylaşan örnekleri koordine eder. Beklenmedik kapanmadan sonra kilit en fazla 45 saniyede düşer.

Varsayılan testler Telegram taklidi ve mongomock ile çalışır. Gerçek MongoDB ve HTTP testleri için **yalnızca test amaçlı yerel sunucuda** aşağıdaki komutu kullanın. Her test kendi rastgele isimli `ozan_test_` veritabanını oluşturup kaldırır.

```bash
TEST_MONGO_URI=mongodb://127.0.0.1:27017/ python -m pytest -q
```

Yayın sonrası iki test grubunda oyun başlatın. Bir grupta tur ortasında servisi yeniden başlatıp kalan süreyi, diğerinde iki oyuncunun aynı turda puan aldığını ve eşitlik durumunda birinciliği paylaştığını kontrol edin. Fotoğrafların tekrarında `media_cache` kaydını, yönetici olmayan kullanıcının ayarlara erişemediğini ve günlük gönderimin yalnızca açılan gruba gittiğini doğrulayın.
