# HAVTEK C2 Roadmap

## Yeni şartname — yetenekler ve lazer yetkilendirme

- [x] Aşama-1/2/3 seçimlerini MANUEL/OTONOM mod seçimine bağlı tut
- [x] Modlardan bağımsız, yan yana `YTNK5` ve `YTNK6` seçimlerini ekle
- [x] YTNK5'te tek hedefe otonom takip ve ateşsiz çalışma davranışını koru
- [x] YTNK6'da PS5 manuel hareket + belirgin sınıflandırma + balon eşleştirme uygula
- [x] YTNK6'da TRACK/SEARCH/FIRE üretimini engelle
- [x] Varsayılan kapalı global lazer yetkisi ve merkezi `FIRE_REQUEST` filtresi ekle
- [x] Global kilit kapatıldığında manuel lazer isteğini anında temizle
- [ ] Yeni buton düzeni, YTNK5/YTNK6 ve global lazer kilidini MCU/kamera/PS5 ile doğrula

## Tamamlananlar

- [x] Temiz `havtek_c2` ortamı ve YOLO26m/CUDA doğrulaması
- [x] Kamera, vision ve control için ayrık `QThread` worker'ları; model için ayrı process mimarisi
- [x] Karşılama/manuel modda inference kapalı, otonomda aktif çalışma
- [x] Kırpmasız kamera gösterimi ve yeniden bağlantı altyapısı
- [x] Model, çizim, aşama kontrolü ve zoom kodlarının modülerleştirilmesi
- [x] `0.20` detection eşiği ve değiştirilebilir tracker ayarı
- [x] BoT-SORT entegrasyonu ve örnek karelerde ID sürekliliği
- [x] BoT-SORT kayıp tamponunu 120 kareye çıkarma, 2 sn kayıp toleransı ve yakın-ID yeniden bağlama
- [x] Tüm bbox etiketlerinde küçük takip ID gösterimi
- [x] Farklı sınıf etiketli yinelenen kutular için class-agnostic NMS
- [x] Aşama-2 ince hedef kutuları, kalın kırmızı balon kutuları ve küçük etiketler
- [x] Aşama-2 nişangâha en yakın balonu seçme ve merkez hatası hesabı
- [x] Aşama-2 hedef yokken düşük hızlı yatay tarama niyeti üretme
- [x] Merkez kilidi ve donanıma gönderilmeyen ateş niyeti üretme
- [x] Hedef kaybolunca veya 15 saniye dolunca yeni hedefe geçme
- [x] Aşama-3 `DOST/DÜŞMAN` çizimleri ve üstteki hedef-balon eşleştirmesi
- [x] Aşama-3 dost hedefin balonunu hedef seçiminden çıkarma
- [x] Yetenek-5 başlangıçtaki en düşük ID'yi seçip yalnız onu takip etme
- [x] Aşama-1 merkez tabanlı dijital zoom altyapısı; tuşlar şimdilik `None`
- [x] Tekrar etmeyen kritik aşama/takip logları
- [x] İki gerçek JPG ve sentetik senaryolarla temel algoritma testleri
- [x] 24 baytlık V2 PC–MCU protokolü, CRC16 ve ortak test vektörleri
- [x] Kontrol, yasak bölge, config commit, telemetri ve ACK kodlayıcı/çözücüleri
- [x] Gürültü, parçalı paket ve bozuk CRC için yeniden senkronizasyon testleri
- [x] Arduino otomatik keşif, kopma yönetimi ve ayrı control worker üzerinde Qt seri taşıma katmanı
- [x] Ürün çalışma zamanından sahte MCU/simülasyon yolunun kaldırılması
- [x] MCU yokken güvenli kilit, yeniden bağlanma ve gerçek seri bağlantı akışı
- [x] Kritik komut geçişlerinde okunabilir paket özeti ve 24 bayt hex logu
- [x] Manuel/otonom paketlerde Türkçe yön, hedef ve ateş özeti; yön bazlı spam filtresi
- [x] Aşama bitiminde lazeri kesip PARKED telemetrisi bekleme
- [x] Kamera/görüntü işleme tazelik interlock'u; eski veride ateşi kesip otonomu HOLD'a alma
- [x] Otonom ateş için `200 ms` kesintisiz merkez kilidi doğrulaması
- [x] MCU USB CDC TX doluluğunda ACK/telemetri düşürerek motor loop'unu bloklamama
- [x] PC'de `500 ms` telemetri tazelik interlock'u ve bayat veride zorunlu HOLD
- [x] Homing/park sırasında canlı kamera timer'ını durdurup READY sonrası yeniden başlatma

## Yazılım hazır, gerçek görüntü testi bekleyenler

- [ ] Balon içeren gerçek Aşama-2/Aşama-3 görüntülerinde eşleştirme testi
- [ ] Hareketli kayıt üzerinde ByteTrack ID değişimi ve hedef kaybı testi
- [ ] Kilit yarıçapı, kayıp toleransı ve güven eşiklerinin saha ayarı
- [x] Süre tabanlı kesintisiz kilit koşulu ve ateş kararı için titreşim önleme
- [ ] Hareketli hedefte BoT-SORT ID kaybı testi; gerekirse ReID etkinleştirme
- [ ] UI içinde kayıtlı video/test kaynağı seçebilme
- [ ] Tüm aşamalar için daha geniş görüntü test seti

## Kamera ve PS5 kolu

- [x] ArduCam indeks 0, gerçek `1280x720` ve Aşama-2'de yaklaşık 30 FPS testi
- [x] ArduCam → CUDA YOLO26m → BoT-SORT gerçek kare testi (`74.6 ms` inference)
- [x] PS5 DualSense bağlantı ve `6 eksen / 17 tuş` tanılaması
- [x] PS5 dead-zone sonrası yön-only komut; normal ve L2 için iki sabit manuel hız kademesi
- [x] Manuel pan/tilt değerlerini `-1000…+1000` pakete dönüştürme
- [x] Aşama-1 için oklar ve `+/-` zoom klavye yedeği; klavye ateşinin kaldırılması
- [x] Üçgen lazer AÇ / X lazer KAPAT set-reset ataması
- [x] R1 zoom-in / L1 zoom-out ataması
- [x] L2 basılıyken analog pan/tilt komutunu `%20`'ye indiren hassas hareket
- [ ] Yeni PS5 tuşlarının operatörle canlı basma testi
- [ ] ArduCam görüş alanı ve hedefli gecikme ölçümü

## Gömülü bilgiler netleştiğinde

- [x] UART alanları, baud rate, byte sırası ve CRC16 kararı
- [x] PC → MCU komut/config ve MCU → PC telemetri/ACK sözleşmesi
- [x] Seri port taşıma katmanı ve Qt olay döngüsü entegrasyonu
- [x] UNO R4 `COM4` üzerinde V1 CRC16 telemetri uyumluluk testi
- [ ] V2 `VISION_SEQ/MEASUREMENT_AGE_MS` protokolünün gerçek kartta doğrulanması
- [x] Gerçek kartta `HOLD` kabulü ve telemetri `ACK_SEQUENCE` doğrulaması
- [x] Arduino Renesas DFU sürücüsü kurulumu ve UNO R4 firmware upload
- [x] Gerçek kartta 8× `ZONE_CONFIG` ACK ve `CONFIG_COMMIT/CONFIG_VALID` testi
- [x] MCU içinde `10°/sn` hızlı ve `7°/sn SEARCH_SLOW` aday profilli yatay ping-pong tarama
- [x] Otonom TRACK sens/deadband/adım/ivme ayarı ve `35° EL → 105–165° AZ` tarama sınırı
- [x] Özel Kalman/gelecek-konum tahminini kaldırıp ham bbox merkezini doğrudan TRACK hatasına çevirme
- [x] MCU tarafında P + sınırlı I hız hafızası + filtreli D sönümleme ve hassas takip profili
- [x] Merkez uzaklığına göre `PRECISION_TRACK` histerezisi ve eksen bazlı hız sınırı
- [x] Paket başına kısa `moveTo` darbelerini kaldırıp kesintisiz, ivme sınırlı hız sürüşüne geçiş
- [x] Takipte ham bbox hatası üzerinden sürekli hız denetimi; motor merkezi `3/5 px`, görsel kilit `5/10 px`, ateş kapısı katı `≤5 px`
- [x] Aynı bbox'ın 40 Hz heartbeat'te tekrarını yeni türev örneği saymayan ölçüm-zamanlı takip
- [x] Yakın aynı-sınıf BoT-SORT re-ID sırasında fiziksel kontrol kimliğini sabit tutma
- [ ] Sabit manuel hızlar ile takip P/D, üst hız, ivme ve fren değerlerinin yüklü sistemde saha kalibrasyonu
- [ ] Yazılım sonrası titreşim kalırsa TMC5160 microstep/MicroPlyer-chopper ve SERVO42C akım/kapalı çevrim ayarlarını mekanikle birlikte doğrulama
- [x] Aşama-2 boş görüntüde görüntü işleme → SEARCH → PARK testi
- [x] Tarama niyetinin gerçek motor hızına dönüştürülmesi
- [x] Ham bbox merkez piksel hatasının MCU hız-PD/motor komutuna dönüştürülmesi
- [x] Model-process çıkarımında taze TRACK'i render öncesi gönderme ve kontrolü `25 ms`ye çekme
- [x] Aşama-2/Aşama-3 için `2/3` aday doğrulama, `550 ms` yavaş yeniden edinim ve ateş öncesi kayıpta hedefi tamamlamama
- [x] Global bire-bir balon–owner eşleştirmesi ve `200 ms` zamansal eşleşme kilidi
- [x] Aday fırtınasında eşleştirmeyi sekiz balon/hedef ile sınırlandırıp güvenli biçimde eşleşmesiz kalma
- [x] Aşama-2/Aşama-3 merkez kilidi sonrası owner deplasmanını izleyen `1,5 sn` seviyeli ateş penceresi
- [x] Owner `120 ms`den uzun kaybolduğunda aynı atış penceresinde hareket takibini yeniden açmama
- [x] Kısa detection kaybında tahmin üretmeden son TRACK ölçümünü `120 ms` koruma
- [x] Global FIRE yetkisini hedef FSM'ine taşıyıp yetkisiz/iptal edilmiş atışı tamamlanmış saymama
- [x] MCU `LASER_ON` geri bildirimini atış çevrimine bağlayıp firmware vetosunda hedefi tekrar aranabilir bırakma
- [x] L2 tetik histerezisiyle normal/hassas hız kademesi arasındaki anlık sıçramayı engelleme
- [x] Çift limit switch homing sırası ve `135°/35°` gerçek saha referansı
- [x] Parametrik hareket/ateş yasaklarının 4+4 slot, ACK/commit ve rota/lazer interlock uygulaması
- [ ] Parametrik hareket ve ateş yasaklarının motor/lazerle fiziksel saha testi
- [ ] Watchdog, bağlantı kaybı ve güvenli duruş
- [ ] Üçgen set, X reset, aşama sonu ve acil lazer kapatma testleri
- [x] Gerçek Arduino ile config/CRC/ACK/telemetri masaüstü testi

## Fiziksel testte bulunan gömülü engeller

- [x] Firmware'e `ZONE_CONFIG (0x02)` ve `CONFIG_COMMIT (0x03)` parser/ACK desteği eklenmesi
- [x] Dikey D12 switch etkinleştirilmesi ve önce dikey homing akışının doğrulanması
- [x] Homing sırasında açıların protokolde `UNKNOWN_ANGLE=0xFFFF` olarak raporlanması
- [ ] Son hızlarla config → HOME → 135°/35° PARKED fiziksel kabul testi

## Son doğrulamalar

- [ ] Aşama-1, Aşama-2, Aşama-3, YTNK5 ve YTNK6 uçtan uca testleri
- [ ] FPS, gecikme, UART sıklığı ve uzun süreli kararlılık testi
- [ ] Yarışma alanı provası ve son parametre ayarları
