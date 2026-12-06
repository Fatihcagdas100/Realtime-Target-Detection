# Değişiklik Notları — Otonom Atış ve Tur Takibi (23.09.2026)

Branch: `eren-dobarlama-22-eylül`. Firmware tarafı: HAVTEK-HSS
`eren-dobarlanma-22-eylül`, bkz. o repodaki `DEGISIKLIK_NOTLARI.md`.

Her madde ayrı bir commit'tir; sorun çıkarsa yalnız o commit `git revert`
ile geri alınabilir. Ayarların tamamı `app_config.py` içindedir.

> Durum: yazılım testleri geçti (168 test). Madde 28–30 sahada denenmedi.
> Tur sayacı ve imha doğrulaması (madde 5, 6, 12, 23, 24) madde 29 ile kaldırıldı.

## 1. Model eşiği 0.30 → 0.20 — `167de8c`
- **Önce:** Sönük balonu elemek için eşik 0.30'a çekilmişti.
- **Sorun:** Sönük balon 0.60–0.65 ile de görüldüğü için eşik onu elemiyordu.
  Ultralytics eşiği tracker'dan önce uyguladığı için, lazer altında skoru
  düşen gerçek balon BoT-SORT'a ulaşmıyor ve ID kopuyordu.
- **Sonra:** 0.20. Sönük balon madde 5'teki imha hafızasıyla elenir.

## 2. Nişangâh varsayılanı — `60dbed7`
- **Önce:** `configs/operator_settings.json` git dışı; silinirse nişangâh
  Temmuz'daki değere dönüyordu.
- **Sonra:** 22.09 kalibrasyonu (0.4535, 0.6387) varsayılan değer oldu.
  Arayüzden kalibrasyon aynen çalışır ve JSON'a yazılır. Yeni kalibrasyondan
  sonra değer `app_config.py` dosyasına da işlenmelidir.

## 3. Ateş kapısı — `db0eaf3` (yerini madde 9 aldı)
- **Önce:** Balon merkezi nişangâha 5 px yakın kalmalı ve bu 200 ms
  kesintisiz sürmeliydi; tek kare taşarsa süre sıfırlanıyordu.
- **Bu commit:** Kutunun orta %50'si + 2 ölçüm. Sahada lazeri merkezden çok
  uzakta açtığı görüldü; madde 9 ile merkez kilidine çevrildi.

## 4. Askılık v2 — `55183a8`
- **Önce:** Lazer açıkken nişan, owner kutusunun **merkezine** göre
  taşınıyordu. Lazer parlaması owner'ın alt kenarını oynatınca nişan dikeyde
  sıçrıyordu. Owner 0,25 sn kaybolunca komut TRACK'ten MANUAL(0,0)'a geçiyor,
  her geçişte MCU ani fren yapıyordu.
- **Sonra:**
  - Referans, owner kutusunun **üst-orta** noktası.
  - Tek karede fiziksel olmayan sıçrama ve 1.6 kattan fazla genişlik
    değişimi reddedilir.
  - Owner görünmezse komut TRACK kalır ve ölçüm "bayat" işaretlenir. Arbiter
    son taze ölçümü aynı sıra numarasıyla tekrar gönderir; MCU hızını korur,
    200 ms sonra yumuşak frenler. Owner geri gelince yeniden bağlanır.
- **Entegrasyon:** `ControlIntent.measurement_fresh` alanı eklendi;
  `ControlArbiter._track_measurement()` alanı işler.
- **Ayar:** `AUTONOMOUS_HANGER_MAX_WIDTH_RATIO`, `..._MAX_JUMP_PX`,
  `..._MAX_JUMP_RATE_PX_S`.

## 5. Atış sonrası doğrulama ve imha hafızası — `a5e5c8d` (KALDIRILDI, madde 29)
- **Önce:** Lazer 1,5 sn sonra kapanınca hedef bırakılıyor ve SEARCH
  gönderiliyordu. Firmware bunu alınca dikey ekseni 35°'ye çekiyordu, yani
  namlu aşağı inip "bakınıyordu". Patladı mı bilinmiyordu; sönük balon ya da
  parça yeni ID ile tekrar hedef oluyordu.
- **Sonra (Aşama-2/3):**
  - Lazer kapanınca 0,5 sn **doğrulama** yapılır: arama yok, namlu hedefi
    askılıkla izler.
  - Balon beklenen yerde, atış öncesi alanının en az %60'ı kadar büyük ve
    düşmemiş halde 2 kez görülürse **sağlamdır**: hemen 2. atış.
  - Aksi halde **İMHA doğrulanır** ve loglanır.
  - İmha edilen owner hatırlanır. Ona asılı sönük balon ya da parça seçilmez;
    owner'ın ID'si değişirse kayıt yeni ID'ye aktarılır.
  - Hedef başına 2 atış hakkı vardır; `LASER_ON` gelmeyen deneme de haktan
    düşer. Hakkı biten sağlam hedef, görüşten çıkıp geri gelene kadar seçilmez.
- **Ayar:** `AUTONOMOUS_POST_FIRE_*`, `AUTONOMOUS_ATTEMPTS_PER_TARGET`,
  `AUTONOMOUS_RESCAN_ABSENCE_SECONDS`.

## 6. Tur sayacı ve durum paneli — `4a760f5` (KALDIRILDI, madde 29)
- **Önce:** Yoktu.
- **Sonra:** `control/round_tracker.py` yalnız gözlem yapar, atışa karışmaz.
  - Hedefler yatay açı uzayında tutulur: telemetri açısı + piksel ofseti ×
    `CAMERA_DEG_PER_PX`. Böylece taramada kenardan çıkan hedef de sayılır.
  - Tur tamamlanması: Aşama-2'de 3/3, Aşama-3'te 1/1 imha.
  - Tamamlanmadan tur geçişi: tur ≥ 20 sn sürmüşken turun en büyük
    hedefinden belirgin küçük yeni hedef belirirse (15 m'den gelen yeni
    hedef), ya da tur ≥ 40 sn olursa.
- **Arayüz:** Log kutusunda FPS satırının üstünde renkli panel (madde 12
  ile sadeleşti). Tur olayları loga `>>` ile yazılır.
- **Ayar:** `CAMERA_DEG_PER_PX` (ilk hâli 0.075, 110° lens tahmini; madde
  25'te ölçülen 0.025'e düzeltildi), `ROUND_*`.

## 7. Yeniden homing düğmesi — `8d869d0`
- **Önce:** Homing hatası (FAULT) yalnız kart reset'iyle kalkıyordu. MCU
  FAULT'a düşünce arayüz "operasyon sürüyor" durumunda kalıyordu.
- **Sonra:** Konfigürasyon satırında **HOME** düğmesi.
  - Yalnız operasyon dışında ve onay penceresiyle çalışır.
  - MCU FAULT/WAIT_HOME'daysa doğrudan HOME gönderilir. Oturum başka bir
    sebeple durmuşsa yasak alanlar yeniden yüklenip homing yapılır.
  - Homing boyunca kamera akışı kapalı tutulur.
  - FAULT gelince aktif operasyon iptal edilir.
- **Gereksinim:** Firmware `bde3b9b`. Eski firmware HOME'u FAULT'ta
  yok sayar.

---

# İlk saha denemesi sonrası (23.09.2026 gece)

Gözlem: Aşama-2'de namlu balona gitti, lazer açılınca balon kayboldu,
merkez düzeltilemedi ve boşluğa yakıldı (hedef sabitti). Log satırı:
`TAKİP ... (+15px) ... (+9px), yaş=203ms [BAYAT-FREN], ATEŞ=AKTİF`. Buna
göre lazer merkezden 15/9 px (640 ölçeği) uzakta açıldı ve atış boyunca
askılıktan tek taze ölçüm gelmedi. Ayrıca aşama bitişinde kamera donuyordu.

## 8. Kamera donması ve log — `b71500c`
- **Önce:** Aşama bitince kamera kapatılıyordu. `fbcf6ac`'den beri kapatma
  cihazı serbest bıraktığı için park sonrası kamera sıfırdan açılıyor,
  görüntü 3–4 sn donuk kalıyordu. Olay akışı da sınırsız büyüyordu.
- **Sonra:** Kamera park boyunca açık ve okunur kalır; cihaz yalnız homing
  öncesi bırakılır. Log en fazla 1500 satır tutar.

## 9. Merkez kilidi — `1c8798f` (yerini madde 13 aldı)
- **Sonra:** Lazer ancak bbox merkezi nişangâha yakınken açılır. Yakınlık
  sınırı kutunun kısa kenarının %15'i, 640 ölçeğinde 4–8 px arası.
  **Art arda 3 taze ölçümde** hata 3 px'ten fazla değişmemeli; namlu
  hedefin üzerinden kayarken ateş edilmez.
- **Ayar:** `AUTONOMOUS_FIRE_CENTER_FRACTION/MIN_PX/MAX_PX`,
  `AUTONOMOUS_FIRE_SETTLE_PX`, `AUTONOMOUS_FIRE_CONFIRM_SAMPLES`.

## 10. Askılık yedeği ve teşhis — `e20d653` (askı kısmı madde 13'te yenilendi; yedek seçim ve loglar korunuyor)
- **Sonra:** Balon-hedef eşleşmesi yoksa, balonun üstündeki en yakın hedef
  (gevşek geometri) yalnız hareket referansı olarak askıya alınır. Atışın
  ilk karesi taze sayılır.
- **Log:**
  - Atış başlarken: "askı: hedef #N (eşleşme / yakın hedef)" veya "askı
    hedefi bulunamadı".
  - Lazer kapanınca: "askı ölçümü x/y taze". Bir sonraki denemede sorunun
    kaynağını bu satır gösterir.

## 11. Log etiketi — `ec8af30`
- "MERKEZDE" yalnız hata ≤ 5 px iken yazılır. Önceden 16 px'e kadar
  "MERKEZDE" diyordu.

## 12. Tur paneli sadeleştirmesi — `ef0debe` (KALDIRILDI, madde 29)
- Panel yalnız `AŞAMA · TUR n · İMHA x/y (toplam z)` gösterir.
- Hedef en az 5 kez ve 0,3 sn görülmeden sayılmaz. Tek karelik yanlış
  kutular tur kurallarını etkilemez.

---

# İkinci saha denemesi sonrası: imha akışının yeniden tasarımı

Gözlem: balonun içine giriyor fakat merkeze gelemiyor; lazer açılınca
yukarı-aşağı anlamsız hareket. Aşama-2/3'teki hedeflerin hepsi hareketli.

## 13. Filtreli takip + merkez alanı bekleme + ortalama askı — `e719c27` (filtre kısmı madde 16 ile kaldırıldı)
- **Kök nedenler:**
  - Takip ham bbox merkezini izliyordu; kutu boyutu değiştikçe merkez
    sıçrıyordu.
  - Aktif balon 0,12 sn görünmezse SEARCH gönderiliyordu. YTNK5 ise bu
    durumda bekler. Eski firmware SEARCH'te dikeyi 35°'ye çektiği için namlu
    merkezden kopuyordu.
  - Askılık tek karelik owner kutusuna bağlıydı.
- **Yeni akış:** ARAMA → EDİNİM → TAKİP → ATEŞ → DOĞRULAMA.
  - `control/point_filter.py`: boyut kapılı alfa-beta (konum+hız) filtresi.
    Kutu bir karede %30'dan fazla değişirse o eksen güncellenmez.
  - TAKİP: namlu balonun **ortalama** merkezini izler. Balon ≤ 0,8 sn
    kaybolursa SEARCH yok; MCU son hızını korur ve yumuşak durur.
  - ATEŞ: ortalama merkez, merkez alanında (kısa kenarın %25'i, 4–12 px)
    **0,5 sn** kalınca başlar. Penceredeki ölçümlerin ≥ %80'i alan içinde
    olmalı.
  - Lazer açıkken: üstteki hedefin (askı) ortalama üst-orta noktası izlenir;
    nişan = askı + ateş anındaki ofset.
  - Aşama-2/3'te PRECISION (merkezde 5 °/s sınırı) gönderilmez.
- **Ayar:** `AUTONOMOUS_FILTER_*`, `AUTONOMOUS_FIRE_DWELL_*`,
  `AUTONOMOUS_FIRE_ZONE_*`, `AUTONOMOUS_TRACK_LOSS_HOLD_SECONDS`.

## 14. Takip simülasyon aracı — `f008d75`
- `python tools/tracking_loop_sim.py [--kp .. --ki .. --latency .. --noise ..]`
- Kapalı çevrimi simüle eder: hedef → kamera/inference gecikmesi → filtre →
  MCU takip denetleyicisi → namlu.
- Eski firmware kazançlarıyla (KP 0,13 / KI 0,12) yalpalayan hedefte
  ortalama ~13 px geride kalındığını ve 10 px alanda zamanın yalnız %28'inde
  durulduğunu gösterdi. "Merkeze gelemiyor" belirtisinin asıl nedeni buydu.

## 15. Firmware takip kazançları — HAVTEK-HSS `c923f4c` (GERİ ALINDI, madde 17)
- KP 0,13 → 0,30, KI 0,12 → 0,80 (dikey aynı oranda). Simülasyonda
  yalpalayan hedefte ~6 px hata, %96 alanda kalma; kötü koşullarda kararlı.
- **Karta yüklenmeden bu iyileşme devreye girmez.**

---

# Üçüncü saha denemesi sonrası: doğrudan merkez takibi

Gözlem: yatayda merkeze geldi, dikeyde hedefin üzerinden sürekli geçip geri
döndü (yay gibi salınım), hiç oturamadı. Tarama hızı fazla geldi.

## 16. Takip YTNK5 ile aynı — `84204c2`
- Nişangâh doğrudan ham bbox merkezine gider; filtre/öngörü yok. Merkeze
  yakınken hassas (frenli) profil açık.
- Alfa-beta filtresi kaldırıldı. Filtrenin hız tahmini, kutu yüksekliği
  değiştikçe dikey ölçümü atladığında eski hızla ilerleyip aşımı
  büyütüyordu.
- Lazer açıkken askı için hız tahmini olmayan **hareketli medyan**
  kullanılır: son 5 karenin üst-orta noktası. Ölçüm gelmezse nokta yerinde
  kalır.
- Korunanlar: kısa kayıpta SEARCH yok, 0,5 sn merkez alanı bekleme,
  doğrulama, imha hafızası.
- **Ayar:** `AUTONOMOUS_HANGER_AVERAGE_FRAMES`,
  `AUTONOMOUS_HANGER_SIZE_TOLERANCE`.

## 17. Firmware kazançları geri alındı — HAVTEK-HSS `5857cc2`
- KP 0,13/0,10, KI 0,12/0,10: YTNK5'te doğrulanmış değerler.
- Yüksek KI, yaklaşma sırasında biriken integral yüzünden hedefin üzerinden
  geçiş üretiyordu. Dikeydeki SERVO42C gecikmesi bunu büyüttü.

## 18. Simülasyon düzeltmesi ve tarama hızı
- `25c7ad5`: `tools/tracking_loop_sim.py`'ye sürücü gecikmesi
  (`--actuator-tau`) ve 40 px ilk kilitlenme senaryosu eklendi. Yeni haliyle
  yüksek kazançlarda sahadaki salınım (6 kez hedefin üzerinden geçiş)
  yeniden üretiliyor.
- HAVTEK-HSS `4149e52`: tarama hızlı profili 15 → 10 °/s, aday görülünce
  geçilen yavaş profil 7,5 → 5 °/s. Aday görülünce yavaşlama çalışmaya
  devam ediyor.

## 19. Atış öncesi kayıpta YTNK5 gibi bekleme — `0b1a568`
- **Gözlem:** Ateş kapalı, sabit balon. Nişangâh merkeze geliyor ama her yöne
  kayıyor; YTNK5 aynı sahnede merkez yakınında duruyor.
- **Analiz:** Takip yolu artık iki modda da aynı. Simülasyonda mevcut PID
  gürültülü sabit hedefte ölü banttan çıkmıyor. Fark kayıp davranışındaydı:
  - YTNK5 kayıpta WAIT → HOLD ile yerinde durup aynı ID'yi bekliyor.
  - Aşama-2/3 ise bayat TRACK ile 200 ms kayıyor, PID'yi sıfırlıyor ve
    0,8 sn sonra yavaş taramaya geçiyordu.
- **Sonra:** Atış öncesi kayıpta WAIT (YTNK5 ile aynı). 1,0 sn sonra yavaş,
  ardından hızlı tarama.
- **Log:** WAIT olayına görüntü teşhisi eklenir (güven, boyut-eleme). Log
  "görünmüyor" satırlarıyla doluyorsa balon tespiti titriyor demektir;
  sıradaki adım tespit tarafıdır (güven eşiği / küçük kutu filtresi).

## 20. Sönük balona tarama dönüşünde yeniden kilitlenme — `3739ffb` (hafıza kısmı KALDIRILDI, madde 29; yerini madde 27 aldı)
- **Gözlem:** En sağdaki balon imha edildi (söndü). Sistem taramaya gitti,
  geri döndüğünde aynı turda sönük balona yeniden kilitlendi.
- **Kök neden:** İmha hafızası tracker kimliğine ve piksele bağlıydı. Tarama
  sonrası BoT-SORT araca ve sönük balona yeni ID veriyor, kimlik devralma
  penceresi (0,5 sn) de kapanmış oluyordu.
- **Sonra:** Kamera hareketinden ve ID değişiminden etkilenmeyen iki kural:
  - **Açı hafızası:** İmha anında balonun yatay açısı (namlu telemetrisi +
    piksel ofseti) ve atış öncesi alanı saklanır. 25 sn boyunca o açının
    ~3° yakınında, atış öncesi alanın %60'ından küçük balon sönük sayılır.
    Tam boy (sağlam) balon aynı açıda yine hedef alınır.
  - **Askı oranı:** Her atışta balonun, üstündeki hedefin genişliğine oranı
    öğrenilir (mesafeden bağımsız). Bu oranın %60'ının altındaki balon sönük
    sayılır.
  - Elenen sönük balon loga bir kez yazılır.
- **Ek düzeltme:** Takipte kimlik koptuğunda yeniden edinim yarıçapı 96 px
  yerine balon boyutunun 1,5 katı. Önceden namlu komşu koldaki balona
  atlayıp merkezlemeyi baştan başlatabiliyordu.
- **Tarama:** HAVTEK-HSS `864c893`: 12 / 7,5 °/s. 10 / 5 °/s tekliyordu
  (NEMA23 düşük hız rezonansı).

## 21. Kimliksiz başlayan takipte 15 sn donma — `e6b43c8`
- **Gözlem:** 3 balonlu testte sol balonda sistem ~15 sn durdu, sonra devam
  etti.
- **Kök neden:** Tracker o karede iz üretmezse Ultralytics kutuyu ID'siz
  döndürür. Takip bu ID'siz ölçümle başlayınca sonradan gelen ID
  devralınmıyordu. TRACK komutu ID istediği için arbiter HOLD gönderdi; namlu
  15 sn'lik takip zaman aşımına kadar kıpırdamadı.
- **Sonra:** ID sonradan gelince devralınır.

## 22. Ateş alanı alt sınırı 4 → 7 px — `b2d6e96`
- **Gözlem:** Orta balonda kilit uzun sürdü.
- **Kök neden:** MCU takip ölü bandı 3/5 px (640 ölçeği). MCU 5 px içinde
  "merkezdeyim" deyip düzeltmeyi bırakır. Küçük (uzak) balonda ateş alanı
  yarıçapı 4 px'e iniyordu. Nişangâh 5-6 px'te durunca dashboard bunu alan
  dışı saydı ve atış bekledi.
- **Sonra:** Alt sınır 7 px (5 px ölü bant + ~2 px ölçüm gürültüsü).

## 23. Yanlış "Tur 2 başladı" ve log tekrarı — `65c4b52`, `ebedd3c` (tur kısmı KALDIRILDI, madde 29; log düzeltmesi duruyor)
- **Gözlem:** 3. imhadan hemen sonra "Sönük balon/parça hedef alınmadı",
  ardından "Tur 2 başladı". Log "Hedef seçildi ve merkez takibi başladı"
  satırlarıyla doluydu.
- **Kök neden:**
  - Tur sayacı balonları taşıyan araçları sayıyordu. İmha edilen balonun
    aracı sahada kalır. Tracker ona yeni ID verince yeni hedef sayıldı, turu
    tamamlanmışken de yeni tur başlattı.
  - Aynı hedefte kilit alanına her girip çıkışta (TRACK↔LOCKED) seçim mesajı
    yeniden yazılıyordu.
- **Sonra:**
  - Tur sayacı yalnız kontrolcünün hedef alabileceği canlı balonları sayar.
    Sönük, imha edilmiş ve hakkı bitmiş balonlar elenir. Atış ve doğrulama
    sırasında da beslenir.
  - Aynı hedefte TRACK↔LOCKED geçişinde "Hedef seçildi" yazılmaz. Kilit
    mesajı hedef başına bir kez yazılır.
  - `ebedd3c` (ayrı commit, tek başına geri alınabilir): Açı hafızası
    (madde 20), askısına göre sağlam oranda görülen balonu elemez (öğrenilmiş
    oranın en az %80'i). Sonraki turun balonu aynı kolda 15 m'den küçük
    göründüğü için 25 sn boyunca sönük sayılabilirdi. Askısı görünmeyen küçük
    balon eskisi gibi elenir.

## 24. Tur arası referansta bekleme — `28215e7` (KALDIRILDI, madde 29)
- **İstek:** Tur 1 bitince referans noktasına dönüp tur 2'yi beklemek.
- **Akış:**
  1. Tur tamamlanınca (Aşama-2'de 3/3, Aşama-3'te 1/1 imha) tur sayacı
     kontrolcüye bildirir.
  2. Hedef yokken tarama yerine PARK gönderilir. MCU 135°/35°'ye gider;
     varınca HOLD gönderilir ve namlu sabit bekler.
  3. Görüşe canlı balon girince edinim, takip ve atış hemen başlar. MCU park
     hareketini bitirmeden TRACK işlemez (kısa bir hareket).
  4. Tur sayacı yeni turu başlatınca bekleme biter.
  5. Yeni tur 20 sn içinde görülmezse (`AUTONOMOUS_ROUND_WAIT_MAX_SECONDS`)
     loga yazılır ve taramaya dönülür.
  6. MCU park rotasını reddederse (yasak alan) ya da 6 sn içinde varılamazsa
     namlu yerinde bekler. PARK tekrarlanmaz, loga hata yazılır.
- Firmware değişikliği yok; mevcut PARK komutu kullanılır.
- **Neden sabit bekleme:** Sabit kamerada tespit ve BoT-SORT kimlikleri
  tarama sırasındakinden daha kararlıdır.
- **Düzeltme (madde 25):** Kamera yatayda ~95° değil ~32° görüyor. 15 m'de
  görüş genişliği ~8,6 m. Üç kolun başlangıç noktalarının 135°'den kadraja
  girip girmediği sahada doğrulanmalı. Girmeyen kol varsa bekleme süresi
  kısaltılmalı ya da referans açısı değiştirilmeli.

## 25. Sabit balonda merkeze oturmama (xx.mp4) — firmware `0c730c3`, dashboard `9d0e671`, `058b41c`
- **Gözlem:** Aşama-2, sabit balon. Namlu merkeze oturmadı, etrafında
  salındı; operatör 9 sn sonra durdurdu.
- **Videodan ölçüm** (balonun nişangâha göre konumu, kare kare):
  - Balon hiç kaybolmadı; WAIT ya da arama yok.
  - İlk kilitte dikeyde +47 px'ten −23 px'e aşım (640 ölçeği).
  - Ardından iki eksende ±5–11 px, ~4 sn periyotlu, çok yavaş sönen salınım.
- **Ateş:** Bu kayıtta FIRE (global lazer yetkisi) kapalıydı. Düğme
  kırmızıydı, tüm TX satırları "ATEŞ=PASİF", "Otonom atış" satırı yok.
  FIRE açık olsaydı ~6,3–7,3 sn aralığında hata ≤4,5 px kaldığı için bir
  atış başlardı.
- **21–24. maddeler hareketi etkilemiyor:** Değişen yalnız log, tur sayacı,
  sönük balon filtresi, park ve ateş alanı eşiği. Takip komutu aynı.
- **Kök neden (firmware, YTNK5 ile ortak MCU döngüsü):**
  - Ölü bantta P/D sıfırlanıyor, I hızı korunuyor. Namlu bu hızla merkezin
    içinden karşı tarafa geçiyor.
  - Kamera ölçeği gerçekte ~0,05°/px (640 ölçeği); 0,15 varsayılıyordu. Döngü
    kazancı piksel cinsinden ~3 kat yüksek.
  - Kanıt: telemetride dikey 35,0° → 32,9° iken balon ~93 kamera pikseli
    kaydı. Video izi 0,044–0,05 ile RMS ~5 px uyuyor, 0,15 ile ~15 px.
- **Düzeltmeler:**
  - Firmware `0c730c3`: KI yatay 0,12 → 0,08, dikey 0,10 → 0,06 (tek
    değişken). Kalibre simülasyonda sabit hedefte ateş kapısı 4,6 → 2,8 sn,
    kalıcı salınım 9,8 → 4 px. 1–3 °/s hedefte alanda kalma %40–79 →
    %92–100.
  - `9d0e671`: `CAMERA_DEG_PER_PX` 0.075 → 0.025. İmha açı hafızası ve tur
    sayacı ekran kenarındaki nesnelerin açısını 3 kat uzak hesaplıyordu.
  - `058b41c`: `tools/tracking_loop_sim.py` 0,05°/px ve yeni KI ile kalibre.
    Aynı model, geri alınan KP 0,30 / KI 0,80'in sahadaki salınımını da
    öngörüyor.

## 26. Nişan balon merkezinin biraz üstünde — `99c856d`
- **Gözlem:** Ortadaki hedef tam patlamadı. Manuel atışta balon merkezin
  biraz üstünden vurulunca daha rahat patlıyor.
- **Sonra:** Aşama-2/3 nişan noktası = bbox merkezi − 0,20 × kutu yüksekliği,
  yani merkezden üst kenara olan mesafenin 2/5'i
  (`AUTONOMOUS_AIM_UP_FRACTION = 0.20`). Örnek: 40 px balonda 8 px yukarı.
  Bu noktaya göre çalışanlar:
  - Takip hatası ve hassas/kilit profili
  - Ateş alanı (0,5 sn bekleme)
  - Lazer açıkken askı ofseti (atış anındaki nokta dondurulur)
  - İmha doğrulamasında düşme payı (sağlam balonun beklenen merkezine göre)
- YTNK5 takibi ham merkezde kalır.
- Görüntüde nişan noktası sarı halka, bbox merkezi beyaz nokta olarak
  çizilir.
- **Saha sonrası ayar:** 0,20 tam merkezden iyi sonuç verdi ama fazla
  yukarıda kaldı. Değer 0,10'a indirildi: üst yarının 1/5'i, 40 px balonda 4
  px.
- `0.0` eski davranıştır (tam merkez). Aşağıdaki "balonun üstünü
  vurdurma" bölümünde anlatılan, kaldırılmış "üst yarım daire" ateş
  kapısından farklıdır: yalnız hedef noktası kayar, ek bir kapı yok.

## 27. Sönük balonu hedef boyuna oranla ayıklama — `af4637e`
- **Sorun:** Sönen balon da "balon" olarak algılanıyor; eşleşmeyi ve hedef
  seçimini bozuyor.
- **Ölçüm** (en küçük şişirilmiş balon, ekran görüntüleri):

  | Sahne | Hedef bbox | Sağlam/hedef boy | Sönük/hedef boy |
  |---|---|---|---|
  | 15 m, F-16 | 82×62 | 0,70 | 0,48 |
  | 5 m, helikopter | 264×112 | 0,72 | 0,52 |

  Genişlik oranı sınıfa göre çok değişiyor (sağlam balon F-16'da 0,52,
  helikopterde rotor yüzünden 0,30). Boy oranı iki sınıfta ve iki mesafede
  tutarlı.
- **Sonra:** Balon boyu / üstündeki hedefin boyu **0,60**'ın altındaysa balon
  sönük sayılır (`AUTONOMOUS_DEFLATED_OWNER_HEIGHT_RATIO`). Eşik iki değerin
  ortası: sağlama %17, sönüğe %15 pay.
  - Aşama-2/3 ve YTNK6'da eşleşmeye, hedef seçimine, tur sayacına ve atış
    sonrası doğrulamaya girmez.
  - Görüntüde ince gri "SÖNÜK BALON" kutusu olarak kalır. Log'a balon başına
    bir kez oranıyla yazılır.
  - Kimlikli balonda son 5 karenin medyanı kullanılır; tek karelik kutu
    gürültüsü sağlam balonu düşürmez.
  - Lazer açıkken parlama kareleri oran geçmişine eklenmez.
  - Üstünde hedef görünmeyen balon hakkında karar verilmez (tutulur).
  - Atış logu sağlam balonun oranını yazar ("Balon/hedef boy oranı 0.71"),
    sahada payı görmek için.
- **Neden eski yöntem yakalamadı:** Madde 20'deki öğrenilmiş oran genişliğe
  bakıyor ve sağlamın %60'ı altını arıyordu. Bu örneklerde sönük balon
  sağlamın ~%70'i genişlikte kaldığı için geçiyordu. O yöntem ek güvence
  olarak duruyor.
- **Sınır:** Yalnız F-16 ve helikopterle ölçüldü. FÜZE ve İHA
  sınıflarında sağlam balonun oranı sahada kontrol edilmeli.

## 28. HOME düğmesi homing yapmıyordu — `192139b`
- **Gözlem:** HOME'a basınca görüntü bir an donuyor, homing başlamıyor. İlk
  denemede çalışmıştı.
- **Kök neden:** HOME, MCU çalışırken önce yasak alanları yeniden yükleyip
  "home" aşamasına geçer. Namlu önceki operasyon sonunda park edildiği için ilk
  telemetri PARKED gösteriyordu. Manager bunu "homing ve park tamamlandı"
  sayıp HOME'u hiç göndermiyordu. Kamera homing için kapatılıp hemen geri
  açıldığı için görüntü bir an donuyordu. İlk denemede MCU FAULT'taydı; o yol
  HOME'u doğrudan gönderdiği için çalışmıştı.
- **Sonra:** Operatör homing istediyse MCU fiilen HOMING'e girene kadar PARKED
  tamamlanma sayılmaz. Homing boyunca kamera kapalı kalır (ilk açılıştaki
  gibi), homing ve park bitince açılır.

## 29. Tur sayacı, park-bekle ve imha doğrulaması kaldırıldı — `4113edb`
- **Kaldırılanlar:**
  - Tur sayacı: sol/orta/sağ kol hesabı, tur paneli ve `>>` tur logları,
    `ROUND_*` ayarları (madde 6, 12, 23).
  - Tur arası PARK ve manager'ın otomatik park yolu (madde 24).
  - Atış sonrası imha doğrulaması: sağlam/imha kararı ve 2. atışa özel yol
    (madde 5).
  - İmha edilen hedef hafızası: askı/kimlik, açı ve öğrenilmiş genişlik oranı
    (madde 5, 20); namlu açısı beslemesi.
- **Atış sonrası akış (arkadaşınızın `bc24702` kuralı korunarak):**
  1. Lazer penceresi bitince deneme sayılır.
  2. Namlu 0,5 sn yerinde bekler; aynı balon bu sürede seçilmez.
  3. Patlayan balonun kalıntısı sönük balon filtresine (madde 27) takılır.
     Sağlam kalan balon yeniden hedef alınır.
  4. Hedef başına en fazla 2 atış yapılır. Hakkı biten hedef görüşten çıkıp
     yeniden görülene kadar seçilmez.
- Log: "Atış 1/2 tamamlandı; lazer kapandı…", "Bu balona 2 atış yapıldı;
  görüşten çıkıp yeniden görülene kadar seçilmeyecek."

## 30. Tarama ayar ekranı (Y) — `bf5e137`, firmware `5f7d4b0`
- **Düğmeler:** "TEST" → "T" (aynı XBee test motoru), yanına "Y" (tarama).
- **Y ekranı** yasaklama ekranıyla aynı temada:
  - Radar: tarama aralığı (sürükleyerek seçilir), kamera görüşüyle toplam
    kapsama, hareket/atış yasakları, 133–137° koridoru, namlunun o anki yönü.
  - Ayarlar: yatay başlangıç/bitiş, hızlı taramanın dikey açısı, hızlı ve aday
    (yavaş) tarama hızı.
  - Özet: genişlik, tek geçiş süresi, kamera görüşüyle toplam kapsama.
  - **Sistemde Tanımlı:** MCU'da aktif ayar (ACK ile onaylanan), kayıtlı
    ayar, firmware varsayılanı.
  - Hareket yasağıyla çakışan aralık kaydedilemez; MCU o taramayı reddederdi.
- **Akış:** Ayar `configs/operator_settings.json`'a yazılır. Her bağlantıda ve
  kaydedince yasak alanlardan sonra yeni `SEARCH_CONFIG` (0x04) mesajıyla
  MCU'ya gider. Red ya da yanıtsızlık (eski firmware) oturumu durdurmaz; MCU
  önceki/varsayılan taramayla çalışır ve arayüzde uyarı görünür.
- **Firmware** değeri doğrular ve hemen uygular. Kabul sınırları: aralık en
  az 10°, hız 3–30 °/s, aday ≤ hızlı. Değer RAM'dedir; açılışta
  `config.h` varsayılanları geçerlidir.
- **Yasaklama "gerçekte daha geniş" hissi:** Firmware, namluyu hareket
  yasağına hızına göre önceden durdurur: `hız × 0,3 sn + fren mesafesi +
  0,2°` (bağlantı kopsa bile yasağa girmemek için güvenli pay). Manuelde
  (30 °/s) ~12°, takipte (7 °/s) ~2,5°, hassas manuelde (4 °/s) ~1,5°.
  20°'lik bir yasak manuelde iki yönden yaklaşınca fiilen ~45° gibi davranır.
  Yasaklama ekranının ipucu metni bunu açıklıyor. Radar ayrıca kameranın o
  anki görüş konisini (~32°) gösteriyor.

## 31. Aşama hazırlık listesi — `596a777`, `8eb4a5b`, `38f8d09`, `7fc715f`, son hâli `9388dd5`
- Kamera görüntüsünün sol üstünde koyu zeminli bir düğmede **KUŞKONMAZ
  logosunun üç yaprağı** vardır (`assets/kuskonmaz_logo.png`; küçük düğmede
  okunmayacağı için yazı yok). Basınca hazırlık listesi düğmenin hemen altında
  orta boy bir kart olarak açılır. Tekrar düğmeye ya da karttaki ✕'e basınca
  kapanır. Logo dosyası yoksa düğme "LİSTE" yazısıyla çalışır.
- Kartta AŞAMA-1 / AŞAMA-2 / AŞAMA-3 sekmeleri vardır. Sağ panelde aşama
  seçilince kart da o sekmeye geçer.
- Maddeler **elle** tiklenir; sistem durumu otomatik işaretlemez. Tikler her
  aşama için ayrı tutulur, sekme değişince ya da MOD SIFIRLA'da silinmez
  (uygulama kapanınca sıfırlanır). Liste bitmeden de aşama başlatılabilir;
  kartta bununla ilgili bir yazı yoktur.
- Sekmede ilerleme yazar (ör. `AŞAMA-1 2/7`). Bir aşamanın bütün maddeleri
  tiklenince sekmesi **yeşile** döner; seçili sekme mavidir. Üç aşama da
  bitince logo düğmesinin çerçevesi yeşile döner; kart açıkken çerçeve mavidir.
- **AŞAMAYI BAŞLAT** kartı kapatır. Operasyon ve nişangah/SAHA kalibrasyonu
  sürerken düğme de gizlenir; bitince geri gelir (kart kapalı).
- Metin ve sıra `app_config.py` → `STAGE_CHECKLISTS` içinden değiştirilir.

## 32. Yeniden homing onay penceresi — `7fc715f`
- HOME düğmesindeki onay artık Windows'un standart soru kutusu değil;
  yasaklama/SAHA ekranlarıyla aynı temada çerçevesiz bir pencere.
- Başlık "YENİDEN HOMING", açıklama, altta kutu içinde MCU durumu ve arıza
  kodu. Düğmeler: **Vazgeç** (varsayılan; Enter yanlışlıkla homing
  başlatmaz) ve **Homing Başlat**. Homing akışı değişmedi.

## Kontrol edilen: "balonun üstünü vurdurma" kodu
`8b18f1c` ("geri almalık commit") balonun üst yarım dairesine göre ateş
kapısı ekliyordu (`stage_2_fire_gate`, `point_inside_upper_semicircle`).
`5f84142` bunu tamamen kaldırdı; mevcut kodda kalıntı yok. Kod yalnız
`nisa-gelistirme2` ve yerel yedek branch'te duruyor.

## İncelenip değiştirilmeyenler
- **Yan kollar ve tarama aralığı:** Kamera yatayda ~32° görüyor (madde 25).
  Varsayılan 105–165° taramada toplam kapsama ~89–181°. Artık Y ekranından
  değiştirilebilir (madde 30).
- **Küçük kutu filtresi (500 px²):** 15 m'deki balonu eleyebilir. Değer
  sahada doğrulanmadan değiştirilmedi. Arama loglarındaki `boyut-eleme`
  sayısı bunu gösterir.
- **Kamera zaman damgası:** `read()` sonrasında alınıyor. Gecikme
  ölçülmeden düzeltme uydurulmadı.

## Sahada kontrol listesi
1. **Firmware'i yükleyin** (`5f7d4b0`: SEARCH_CONFIG; KI 0,08/0,06). Açılışta
   log'da "Tarama ayarı MCU'da aktif" yazıyor mu? "yanıt vermedi" yazıyorsa
   kartta eski firmware vardır.
2. **HOME:** Operasyon bitip namlu park edildikten sonra HOME'a basın. Namlu
   switch'lere gidip 135°/35°'ye dönüyor mu? Kamera homing bitince açılıyor mu?
3. **Y ekranı:** Aralığı ya da hızı değiştirip kaydedin. Log'da "Tarama ayarı
   MCU'da aktif: …" yazıyor mu, tarama gerçekten o açılar arasında mı?
4. **Atış sonrası:** Log'da "Atış 1/2 tamamlandı" yazıyor mu, namlu 0,5 sn
   yerinde bekliyor mu? Patlayan balonun kalıntısı gri "SÖNÜK BALON" mu, sistem
   sıradaki balona geçiyor mu? Sağlam kalan balona 2. atış yapılıyor mu?
5. Namlu sabit balonda ±4 px içinde duruyor mu? Hareketli hedefte takip geride
   kalıyor mu?
6. Sarı halka (nişan, üst yarının 1/5'i) balonun üst kısmında mı?
7. Sağlam balon yanlışlıkla gri oluyor mu? Atış logundaki "Balon/hedef boy
   oranı" FÜZE/İHA hedeflerinde de 0,65'in üstünde mi?
8. **Kalibrasyon kontrolü (5 dk):** Manuelde telemetri 135,0°'dan 165,0°'ye
   (30°) dönerken namlunun fiziksel olarak da 30° döndüğünü açıölçer ya da
   telefon pusulasıyla doğrulayın. Belirgin fark varsa `AZ_MICROSTEP`
   sürücünün DIP ayarıyla uyuşmuyordur.
