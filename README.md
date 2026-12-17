# Ozanlar Derneyi

[**@ozanculture_bot**](https://t.me/ozanculture_bot) · Mədəniyyət Ovçusu — Müəllifi və Əsəri Tap

Azerbaycan Türkçesiyle çalışan bağımsız Telegram botu. Oyun gruplarda oynanır. Günlük kültür içeriklerine özel sohbetten de erişilebilir. Dokuz kategoride 90 soru, 30 günlük içerik ve [kaynakları belirtilen 20 görsel](assets/SOURCES.md) depoyla birlikte gelir.

<p>
  <img src="assets/avatar.jpg" width="150" alt="Ozanlar Derneyi">
  <img src="assets/templates/winner.jpg" width="200" alt="Örnek kazanan kartı">
  <img src="assets/templates/daily.jpg" width="200" alt="Örnek günlük kart">
</p>

## İlk kurulum

1. Bot anahtarı daha önce paylaşıldıysa **@BotFather → /revoke → @ozanculture_bot** ile iptal edin. Yalnızca yeni anahtarı Render'ın gizli ortam değişkeni alanına girin. Sohbete, GitHub'a, bağlantıya veya hata raporuna anahtar eklemeyin.
2. MongoDB Atlas'ta ayrı bir veritabanı kullanıcısına yalnızca `ozan_culture` veritabanı üzerinde `readWrite` verin. Bağlantı dizesindeki kullanıcı adı ve parolada özel karakterleri URL kodlayın. Atlas Network Access bölümünde Render servisinin yayımladığı çıkış IP aralıklarına erişim verin. Yerel testlerde yalnızca gereken IP'yi açın.
3. Render'da **New → Blueprint** ile gizli `cebo00/ozan-culture-bot` deposunun `main` dalını seçin. GitHub erişimini bu depoyla sınırlandırabilirsiniz. `render.yaml` tek bir ücretli Starter web servisi tanımlar. Render'ın gösterdiği ücreti ve bölgeyi dağıtmadan önce inceleyin. Saatli işler ve sürekli polling için uykuya geçen ücretsiz servis güvenilir değildir.
4. İlk kurulumda `BOT_TOKEN` ve `MONGO_URI` değerlerini Render'a girin. Diğer ayarlar aşağıdadır. GitHub Actions açık olmalıdır. Sonraki dağıtımlar, bağlı dalın CI kontrolleri başarılı olduğunda otomatik başlar.
5. Bot bir kez MongoDB'ye bağlanır, içeriği yükler, Telegram kullanıcı adının `ozanculture_bot` olduğunu kontrol eder ve profil, avatar, komut menüsünü uygular. Loglarda `Polling ready` arayın. Profil hatası oyunları durdurmaz. Güncelleme başarısızsa ağ veya yetki sorununu düzeltip yeniden başlatın.
6. Grup üyelerinin sıradan cevaplarını almak için botu grupta yönetici yapın veya BotFather'da `/setprivacy` ile grup gizliliğini kapatıp botu gruba yeniden ekleyin. Yönetici denetiminde Telegram'ın diğer üyeler hakkında güvenilir durum döndürmesi için botun grupta yönetici olması önerilir. Kimlik doğrulanamazsa ayar değişikliği reddedilir.
7. Özel sohbette `/start`, grupta `/medeniyyet` ile deneyin. Her grup için yönetici `/ayarlar` üzerinden günlük paylaşımı açabilir. Canlı oyunda yönetici değişiklikleri sonraki oturuma uygulanır.

## Komutlar

| Komut | Açıklama |
| --- | --- |
| /start, /help | Ana menyu və əmrlər |
| /gunun_medeniyyeti, /gunun_medaniyyeti | Günün mədəniyyəti |
| /sitat, /fakt, /tovsiye | Sitat, fakt və tövsiyə |
| /medeniyyet, /medeniyyetyardim | Oyun menyusu və qaydalar |
| /medeniyyetdayan | Oyunu başladan şəxs və ya inzibatçı üçün dayandırma |
| /medeniyyetxal, /medeniyyetqlobal | Qrup və ümumi liderlər |
| /medeniyyetmen | Şəxsi statistika |
| /ayarlar | İnzibatçılar üçün gündəlik paylaşım, ipucları və tur sayı |

### Oyun

Tek konu, karışık veya çoklu seçim kullanılabilir. Aynı grupta tek oyun olur. Farklı grupların oyunları ve ayarları ayrıdır. Varsayılan 10 turdur. Yönetici 5, 10, 15, 20 veya 30 tur seçebilir. Yeterli içerik yoksa oturum tekrarsız soru sayısında biter.

- Kitap, resim, şiir, tiyatro, müzik ve felsefede iki alanı tek mesajda yazın. Örnek cevap **Səfillər — Viktor Hüqo**. Sıra serbesttir. Mimaride yapı, mimar ve üslup gerekir. Filmde başlık, tarihte istenen tek cevap yeterlidir.
- İlk doğru cevap 10 puan getirir. 20, 35 ve 50. saniyedeki ipuçları puanı 7, 5 ve 3'e düşürür. Zorunlu yaratıcı için +2 otomatik verilir. Doğru cevap gelmezse 60. saniyede çözüm açıklanır.
- Herkes 15 saniye içinde kalan bonusları ayrı mesajlarla yanıtlayabilir. Film yönetmeni +2, her bir diğer bonus +1 puandır. Her ödülü yalnızca ilk bilen alır. Tüm bonuslar bulununca bekleme sona erer. Tam çözüm ve varsa kazanan kartı ardından 5 saniye sonra yeni tur gelir.
- Kişisel oyuna katılım, açık turda en az bir normal cevap mesajı gönderen benzersiz kullanıcı ve oturum sayısına göre hesaplanır. Oyun sırasında yazılan sıradan sohbet mesajları da katılım sayılabilir. Metinler veritabanına kaydedilmez. Kullanıcı ve sohbet kimliği, görünen ad, zaman, tur ve puan saklanır. Global tabloda görünen adlar gruplar arasında görünür.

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
| ROUND_SECONDS | 60 |
| HINT_SECONDS | 20,35,50 (artan sırada, boşsa kapalı) |
| FUZZY_THRESHOLD | 90 (80–100) |

`GET /health` ve `HEAD /health` işlemin ayakta olduğunu bildirir. Telegram veya MongoDB bağlantısını garanti etmez. MongoDB kesintisinde puanlı oyun duraklar, yeniden bağlantıda UTC zaman damgalarına göre devam edilir. Geçmiş ipuçları topluca gönderilmez. Günlük paylaşım Bakü saatiyle 09.00'dan itibaren aynı günün ilk uygun taramasında gönderilir. Bot kapalıysa o gün içinde yeniden başlatıldığında telafi edilir.

## İçerik ekleme ve yedekleme

- `data/cultural_questions.json` içinde benzer kategorideki bir nesneyi kopyalayıp benzersiz bir `_id` verin. `answers` zorunlu alanları, `bonus` isteğe bağlı alanları belirtir. Her dizinin ilk cevabı ekranda görünür, diğerleri kabul edilen alternatiflerdir. `bonus_labels` alanında bonus istemini netleştirebilirsiniz. Üç ipucu ve kısa açıklama yazın. `enabled: false` ile devre dışı bırakın.
- `data/culture_data.json` içinde `sitat`, `fakt`, `tovsiye` veya `tapmaca` türünde yeni bir kayıt ekleyin. Telif hakkı olan uzun metinler veya izinsiz müzik eklemeyin. Bilgi ve lisans doğrulaması editör sorumluluğundadır.
- Görseli kullanım hakkını doğruladıktan sonra `assets/media` altında JPEG olarak saklayın. Orijinal başlık, yaratıcı, kaynak, lisans ve atıf bilgilerini `media` nesnesinde belirtin. `clue: false` görselin çözümde gösterilmesini sağlar. Çalışırken dış siteden dosya indirilmez.
- Başlangıç eksik kimlikleri ekler, yönetici düzenlemelerini korur. Var olan kayıtları değiştirmek için aşağıdaki komutları yetkili bir terminalde çalıştırın. Dışa aktarma yalnızca soru ve içerik JSON'larını kapsar. İçe aktarma eşleşen kayıtları günceller, listeden çıkarılmış kayıtları silmez. O anda oynanan turlar kendi soru kopyalarını kullanır.

```bash
python -m scripts.manage_content export ./backup
python -m scripts.manage_content validate ./data
python -m scripts.manage_content import ./data
```

## İşletim ve testler

`bot.py` giriş noktasıdır. `culture/` profil, içerik rotasyonu ve Telegram gönderimini yönetir. `games/cultural_game/` oyun, cevap doğrulama, puanlama ve Pillow kartlarını içerir. `database.py` bağlantı, indeksler ve tek çalışan kilidini, `scheduler.py` sıralı grup işleri ile zamanlayıcıyı yönetir.

MongoDB koleksiyonları `cultural_questions`, `cultural_content`, `cultural_games`, `cultural_scores`, `cultural_history`, `group_settings`, `content_history`, `media_cache` ve `bot_runtime` olarak ayrılır. Puanlar oturum, tur ve ödül başına benzersizdir. Durum kaydı ile puan kaydı arasında kesinti olursa başlangıçta aynı ödül kimlikleri tekrar işlenir. Telegram ağ hatalarında bir gönderinin gerçekten teslim edildiği her zaman belirlenemez. Günlük otomatik gönderim için tekrar yerine olası eksik teslim tercih edilir.

Telegram 409 hatasında başka bir bot sürecini veya aynı anahtarla çalışan webhook'u kontrol edin. Tek örnek kullanın. Render geçişlerindeki MongoDB kilidi aynı veritabanını paylaşan örnekleri koordine eder. Beklenmedik kapanmadan sonra kilit en fazla 45 saniyede düşer.

Varsayılan testler Telegram taklidi ve mongomock ile çalışır. Gerçek MongoDB ve HTTP testleri için **yalnızca test amaçlı yerel sunucuda** aşağıdaki komutu kullanın. Her test kendi rastgele isimli `ozan_test_` veritabanını oluşturup kaldırır.

```bash
TEST_MONGO_URI=mongodb://127.0.0.1:27017/ python -m pytest -q
```

Yayın sonrası iki test grubunda oyun başlatın. Bir grupta tur ortasında servisi yeniden başlatıp kalan süreyi, diğerinde tam cevap ve bonusları kontrol edin. Fotoğrafların tekrarında `media_cache` kaydını, yönetici olmayan kullanıcının ayarlara erişemediğini ve günlük gönderimin yalnızca açılan gruba gittiğini doğrulayın.
