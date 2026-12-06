# HAVTEK C2 Saha Test Planı

## 1. Güvenli hazırlık

- Lazer fiziksel olarak bağlı olmasın.
- Taret çevresi boş olsun; güç kesme anahtarı erişilebilir yerde bulunsun.
- Her iki ekseni de kendi limit switch'ine güvenle ulaşabilecek, mekanik sınırdan
  sıkışmadan hareket edebilecek başlangıç konumuna getir.
- Uygulama kapalıyken motor sürücü gücünü ver. Uygulama açıldığında config sonrası
  otomatik HOME başlayacağını unutma.

## 2. HOME ve referans testi

1. `conda activate havtek_c2` ve `python main.py` ile uygulamayı aç.
2. Loglarda sırasıyla `ZONE_CONFIG`, `CONFIG_COMMIT`, `HOME/HOMING` gör.
3. Önce dikey eksen normal manuel hızın `%62,5`'i olan yaklaşık `13,8°/sn` ile alt
   D12 switch'ine gitmeli, `0°` kabul edip `35°` saha referansına dönmelidir.
4. Dikey referansa varmadan yatay homing başlamamalıdır.
5. Ardından yatay eksen normal manuel hızın `%62,5`'i olan yaklaşık `18,8°/sn` ile
   D11 switch'ine gitmeli, `0°` kabul edip mantıksal `135°` referansına dönmelidir.
   Saha düzeltmesi nedeniyle bu referans mekanikte `131°`'ye karşılık gelir; fiziksel
   `0°` ve `270°` uçları değişmez.
6. İlk hareket switch'ten uzağa ise gücü hemen kes; ilgili `HOMING_YON` ters olmalıdır.
7. Son durumda arayüz `READY/PARKED`, telemetri yaklaşık `135°/35°` göstermeli.

## 3. Aşama-1 klavye testi

1. Operasyon kapalıyken `NİŞANGAH → Nişangahı Kalibre Et` seç; sabit vurma
   noktasına üç kez tıkla. Logdaki yeni X/Y değerini kaydet, uygulamayı yeniden
   açınca aynı değerin yüklendiğini ve zoomun bu nokta çevresinde kaldığını doğrula.
2. `MANUEL → AŞAMA-1 → AŞAMAYI BAŞLAT` seç.
3. Tuşlara önce kısa, yaklaşık yarım saniyelik basışlarla başla:
   - `→`: sağa
   - `←`: sola
   - `↑`: yukarı
   - `↓`: aşağı
   - `+`: zoom-in
   - `-`: zoom-out
   - PS5 sağ analog X: yatay, sol analog Y: dikey
   - PS5 `Üçgen`: lazer açma durumunu kur
   - PS5 `X`: lazeri kapat
   - PS5 `R1`: zoom-in, `L1`: zoom-out
   - PS5 `L2`: basılıyken ayrı sabit hassas hız (`AZ 4°/sn`, `EL 3°/sn` başlangıç)
4. Ok bırakılınca hareketin durduğunu ve logda `DUR` görüldüğünü doğrula.
5. Yatay açı `0–270°`, dikey açı `0–90°` dışına çıkmamalı.
6. PS5 testinde Üçgen bırakıldıktan sonra lazer açık kalmalı; X basılınca en geç
   sonraki öncelikli pakette kapanmalıdır.
7. Kamera kablosunu çıkar: lazer isteği kendiliğinden kapanmalı ve kamera geri gelse bile
   yeniden Üçgen basılmadan açılmamalıdır.
8. Aşamayı sonlandır. Sistem `PARK` ile tekrar `135°/35°` konumuna dönmeli.

## 4. Aşama-2 testi

1. Lazer bağlı olmadan kırmızı balonlu hedef kullan.
2. `OTONOM → AŞAMA-2` başlat.
3. Sistem önce dikeyde `35°` referansa gelmeli; ardından yalnız yatayda `105–165°`
   arasında `10°/sn` ping-pong tarama yapmalı.
4. Balon ilk kez görüntüye girince `SEARCH_SLOW=7°/sn` olmalı; `120 ms` içinde
   `2/3` uyumlu ölçümden sonra `TRACK` geçişi yapılıp balon merkezi izlenmeli.
5. Merkez kilidi `200 ms` kesintisiz korununca logda ateş isteği görünmeli; araya
   kilit kaybı girerse süre yeniden başlamalıdır.
6. Hedef sınıfı Aşama-2 hedef seçimini değiştirmemeli; yalnız balon bbox'ı seçilmeli.
   Balon–üst hedef eşleştirmesi yalnız ateş sırasındaki hareket telafisinde kullanılmalı.
7. Ateş başladıktan sonra FIRE kesintisiz `1,5 saniye` sürmeli. Balon görseli
   bozulduğunda nişan, dondurulmuş owner eşleşmesinin `B0 + (Ot-O0)` sanal
   balon noktasını izlemeli. Owner `120 ms`den uzun kaybolursa motor son noktada tutulmalı.
   Owner aynı atış penceresinde geri gelse bile motor hareket takibine dönmemelidir.
8. `1,5 saniye` sonunda FIRE kapanıp normal balon araması yeniden başlamalıdır.
   Pencere içinde güncel MCU `LASER_ON` telemetrisi görüldüyse ateşlenen takip ID'si
   tamamlanmış kabul edilip sıradaki balona geçilmelidir. Firmware ateşi reddettiyse
   aynı hedef tamamlanmış sayılmadan tekrar aranabilmelidir.
9. Aşama sonunda sistem referansa park etmeli.

## 5. Aşama-3, YTNK5 ve YTNK6

- Aşama-3'te camgöbeği hedeflerin balonları dost kabul edilmeli; yalnız kırmızı
  düşman hedefe eşleşen balon takip ve ateş adayı olmalı. Bbox merkez kilidi
  katı `≤5 px` içinde `200 ms` onaylandıktan sonra `1,5 saniyelik` ateş penceresi
  başlamalıdır. Bu sırada owner deplasmanı sanal balon noktasına taşınmalı; başka
  owner ID'sine atlanmamalıdır. Dost hedef hiçbir durumda ateş referansına dönüşmemelidir.
- YTNK5'te başlangıçtaki en düşük takip ID'si seçilmeli; başka hedef görünse bile
  aktif ID değiştirilmemeli ve ateş komutu üretilmemeli. Ham bbox merkezi
  nişangâha yaklaştığında `PRECISION_TRACK` etkinleşmeli; hareket belirgin yavaşlamalı ve merkez kilidinde
  küçük bbox titreşimlerine rağmen keskin biçimde durmalıdır.
- YTNK6 seçiminde MANUEL/OTONOM seçimi otomatik bırakılmalı; hareket yalnız PS5
  joystick ve L2 hassas kademe ile yapılmalıdır. Klavye yönleri hareket üretmemeli,
  otonom TRACK/SEARCH ve FIRE oluşmamalıdır.
- YTNK6'da dost/düşman hedeflerin sınıfı ve ID'si kalın kutuyla gösterilmeli;
  balonlar sahip hedefe ince çizgiyle bağlanmalı, eşleşmeyen balon açıkça belirtilmelidir.
- Her aşama/yetenek sonlandığında `PARKED 135°/35°` doğrulanmalı.

## 6. Global lazer yetkisi

1. Uygulama ilk açıldığında sağ üstteki `FIRE` butonu kırmızı ve kapalı olmalıdır.
2. Global yetki kapalıyken Aşama-1'de Üçgen'e bas; log reddetmeli ve pakette
   `FIRE_REQUEST=0` kalmalıdır.
3. Yetki kapalıyken Aşama-2/3 kilit koşulunu oluştur; algoritma ateş istese bile
   protokol paketinde `FIRE_REQUEST=0` kalmalı ve hedef tamamlanmış sayılmamalıdır.
4. `FIRE` butonuna basıp yeşil duruma getirerek aynı testleri tekrarla; kamera, faz, kilit ve yasak
   alan gibi mevcut güvenlik şartları sağlanıyorsa ateş isteği geçebilmelidir.
5. Yetkiyi aktif ateş isteği sırasında kapat; bir sonraki anlık kontrol paketinde
   ateş kesilmelidir. Operasyon sonu ve mod sıfırlama buton durumunu değiştirmemeli;
   yetki yalnız operatör tekrar tıkladığında veya uygulama yeniden açıldığında değişmelidir.
6. Yetkiyi tekrar aç; aynı hedef için `200 ms` merkez kilidinin baştan doğrulandığını
   ve ancak bundan sonra yeni atış penceresi başladığını gözle.

## 7. Son güvenlik testleri

- MCU USB kablosunu aktif hareket sırasında çıkar: lazer en geç 150 ms içinde kapanmalı,
  motor yeni hedef üretmeden konumunu korumalı.
- Otonom takipte kamera kablosunu çıkar: PC ilk kontrolde `HOLD/FIRE=0` göndermeli;
  görüntü dönünce hedef kilidi ve `200 ms` ateş onayı yeniden kurulmalıdır.
- Hareket ve ateş yasak bölgelerini önce geniş ve kolay gözlenen açılarla dene.
- Yasak rotada motor komutu reddedilmeli; ateş bölgesinde lazer pini LOW kalmalı.
- İlk testlerde ters yön, sert salınım veya hedef aşımı görülürse gücü kesip log ve
  telemetri açılarını kaydet.

## 8. V2 doğrudan-merkez takip doğrulaması

1. Dashboard ve firmware'in ikisinin de protokol `v2` branch'inden çalıştığını doğrula.
   Sürümler eşleşmezse sistemin operasyona geçmemesi beklenen güvenli davranıştır.
2. Lazer fiziksel olarak kapalıyken büyük ve sabit bir balonu önce nişangâhın yaklaşık
   `100 px` sağına, sonra soluna yerleştir. Her yönde hedefi kaç kez geçtiğini, en büyük
   aşımı ve merkeze yerleşme süresini videoya kaydet.
3. Aynı testi hedefi yukarı ve aşağı taşıyarak dikey eksende tekrarla. Yatay ve dikey
   sonuçları ayrı kaydet; eksenlerin mekanik yükleri farklıdır.
4. Terminaldeki ilk TRACK kaydında `ölçüm=<VISION_SEQ>` ve `yaş=<ms>` alanlarını kontrol
   et. Aynı bbox heartbeat'leri yeni vision sonucu gelmeden ölçüm numarasını artırmamalı;
   yeni çıkarımda numara ilerlemelidir.
5. Balonu yavaşça elle yatay hareket ettir. Nişangâhın geride kalma mesafesini, FPS'i ve
   ID değişimlerini kaydet. Yakın konumda BoT-SORT ID değişse bile motor aniden durup
   yeniden kalkmamalıdır.
6. Görüntü akışını kısa süre durdur: ölçüm yaşı `200 ms` üzerine çıktığında MCU eski bbox
   yönünde ilerlememeli, takip hızını yumuşakça sıfırlamalıdır. `350 ms` sonunda PC ayrıca
   `HOLD` üretmelidir.
7. İlk turda tek seferde yalnız bir eksenin parametresini değiştir. Sonuçlar uygunsa
   hareketli balon düzeneğiyle ikinci tura geç.

## Kalibrasyon notu

PC tarafında Kalman veya gelecek-konum tahmini yoktur; güncel bbox merkezi doğrudan
kalibre edilmiş nişangaha göre hata paketine çevrilir. MCU başlangıç değerleri yatay
`Kp=0.13`, `Ki=0.12`, `Kd=0.014`; dikey `Kp=0.10`, `Ki=0.10`, `Kd=0.011`; motor ölü
bölgesi `3 px`, yeniden hareket eşiği `5 px` değerindedir. Takip üst hızları
`AZ 7°/sn`, `EL 6°/sn`; hassas profilde `5°/sn` ve `4°/sn` olur. Türev filtresi sabit
alpha yerine gerçek görüntü örnek aralığına göre `85 ms` zaman sabiti kullanır.

Ayarlama sırası:

1. Sabit hedefte `Kd=0` ile yalnız ilgili eksenin `Kp` değerini artır; hedefe hızlı
   ama aşmadan yaklaşan son değerin yaklaşık `%70–80`'ini kullan.
2. Sabit hedefte aşım/salınım varsa `Kd` değerini küçük adımlarla artır; yaklaşma aşırı
   yavaşlarsa geri al. `Kd` hareketli hedef ileri-beslemesi değildir.
3. Hareketli hedefte sürekli geride kalıyorsa önce ölçüm yaşı/FPS'i, sonra `Kp` ve üst
   hızı değerlendir. Bu branch'te tahmin eklenmeyecek; Kalmanlı sürüm ayrı karşılaştırılır.
4. Ardından üst hız, ivme ve fren değerlerini sırayla ayarla. Aynı testte tek sabit
   değiştir; video, FPS, hedef ID, piksel hatası ve telemetri açısını kaydet.
5. Normal ve L2 manuel hızları en son operatör konforuna göre değiştir. Stick
   büyüklüğünün hızı değiştirmemesi ve her iki yönde aynı sabit hız gözlenmelidir.
