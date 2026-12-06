# Thread/Worker Dönüşümü Yol Haritası

Bu belge, HAVTEK HSS dashboard'unun arayüz, görüntü işleme ve MCU haberleşme
işlerini güvenli worker sınırlarına ayırma çalışmalarını takip eder. Mevcut sistem
mesajları, protokol ve çalışan operasyon davranışları açık kullanıcı onayı olmadan
değiştirilmeyecektir.

## Güncel durum

- Toplam ana adım: **8**
- Bulunduğumuz adım: **8/8 — Uçtan uca kabul ve saha regresyonu**
- Genel durum: **Devam ediyor — fiziksel saha tekrarı bekleniyor**
- Son güncelleme: **2026-07-27**

İşaretler:

- `[ ]` Başlanmadı
- `[-]` Devam ediyor
- `[x]` Tamamlandı ve doğrulandı
- `[!]` Engelli; açıklaması ilerleme kaydında bulunur

## Değiştirilmeyecek sözleşmeler

Aşağıdaki alanlar bu çalışmanın tamamında dondurulmuştur:

- 24 bayt UART çerçevesi, CRC ve big-endian alan düzeni
- `MessageType`, `CommandCode`, `ControlFlag`, `FaultCode`, telemetri ve ACK anlamları
- Config → HOME → PARK → READY başlangıç sırası
- Operasyon sonundaki FIRE=0 → PARK → READY/PARKED akışı
- Mevcut sistem ve operatör mesajlarının metinleri ile kritik sıraları
- Manuel, otonom, Yetenek-5, Aşama-2 ve Aşama-3 karar davranışları
- Atışa ve harekete yasak alanların staging/commit ve güvenlik davranışları
- MCU watchdog, lazer lease ve non-blocking hareket/homing yapısı

Bu alanlardan birinde değişiklik gerekirse çalışma durdurulur ve kullanıcıdan açık
onay alınır.

## Hedef yöntem

Kalıcı `QObject + QThread + queued signal/slot` worker modeli ve GIL'den bağımsız
bir model süreci kullanılacaktır:

1. Ana GUI thread'i yalnız widget, kullanıcı olayı ve `QImage/QPixmap` işlemlerini yapar.
2. `VisionWorker` kamera, `PhaseController` ve görüntü çiziminin sahibi olur.
3. `ModelProcess` PyTorch/YOLO ve BoT-SORT'un sahibi olarak GUI sürecinin GIL'inden ayrılır.
4. `ControlLinkWorker` seri port, 25 ms kontrol döngüsü, telemetri ve oturum akışının sahibi olur.
5. Worker/process sınırlarında doğrudan paylaşılan mutable nesne kullanılmaz; timestamp'li snapshot aktarılır.
6. Görüntü ve kontrol verisinde FIFO biriktirme yapılmaz; yalnız en güncel değer kullanılır.

## Ana adımlar

| No | Adım | Durum | Tamamlanma kapısı |
|---:|---|:---:|---|
| 1 | Referans davranışı dondurma | `[x]` | Test, mesaj ve zamanlama referansları kayıtlı |
| 2 | Worker sözleşmeleri ve koordinatör | `[x]` | Boş worker altyapısı davranış değiştirmeden çalışıyor |
| 3 | Model yükleme ve warm-up'ı GUI sürecinden ayırma | `[x]` | GUI hemen açılıyor, model ayrı süreçte hazırlanıyor |
| 4 | Kamera ve vision sonuç akışını VisionWorker'a taşıma | `[x]` | GUI donmuyor, eski kare birikmiyor |
| 5 | Haberleşmeyi ControlLinkWorker'a taşıma | `[x]` | 25 ms kontrol akışı inference'dan izole |
| 6 | Merkezi kontrol hakemliği | `[x]` | Aynı girdiler aynı `DesiredControl` çıktısını üretiyor |
| 7 | Kapanış ve hata senaryoları | `[x]` | HOLD ve kaynak kapatma akışı güvenli |
| 8 | Uçtan uca kabul ve saha regresyonu | `[-]` | Tüm otomatik ve fiziksel kabul kapıları geçildi |

---

## 1/8 — Referans davranışı dondurma

Durum: `[x] Tamamlandı ve saha regresyonu giderildi`

- [x] Dashboard birim testlerini çalıştır: **52/52 geçti**
- [x] `uno_r4_minima`, `lidar_test`, `laser_test`, `limit_test` ortamlarını derle
- [x] Sabit HOLD/TRACK protokol vektörlerini testlerle doğrula
- [x] Mevcut makinede model yükleme + warm-up süresini ölç: **yaklaşık 7003 ms**
- [x] Isınmış boş kare inference ölçümünü al: **ortalama yaklaşık 15,2 ms**
- [x] Sistem ve operatör mesajlarını golden/snapshot referansı olarak kaydet
- [x] Manuel, Yetenek-5, Aşama-2 ve Aşama-3 `DesiredControl` senaryolarını kaydet
- [x] Yasak alan config ve reddetme senaryolarının referans çıktılarını kaydet
- [x] Kontrol timer jitter ve kamera kare yaşı ölçüm altyapısını belirle
- [x] Adım 1 kabul kontrolünü tamamla

Ölçüm sözleşmesi:

- Kontrol timer'ı `time.monotonic()` ile ardışık tick aralığını ölçecek; p50, p95,
  p99, maksimum, 50 ms ve 100 ms aşım sayıları raporlanacak.
- Görüntü snapshot'ı `captured_at`, `inference_finished_at` ve `published_at`
  zamanlarını taşıyacak; kontrol anındaki kare yaşı `now - captured_at` olacaktır.
- Kamera okuma süresi ayrıca ölçülecek; güvenlik kararı mevcut 350 ms vision
  tazelik sınırını değiştirmeden kullanacaktır.
- Ölçüm kodu yalnız telemetri/teşhis üretecek ve kontrol kararına yeni davranış
  eklemeyecektir.

Tamamlanma kapısı:

- Thread dönüşümünden önceki davranış otomatik test veya snapshot ile karşılaştırılabilir olmalı.
- Kaydedilen protokol baytları ve sistem mesajları daha sonraki adımlarda değişmemeli.

## 2/8 — Worker sözleşmeleri ve RuntimeCoordinator

Durum: `[x] Tamamlandı`

- [x] `RuntimeCoordinator` sorumluluklarını tanımla
- [x] `VisionSnapshot`, `ControlStateSnapshot` ve `LinkSnapshot` veri sözleşmelerini tanımla
- [x] Snapshot'lara monotonik ölçüm zamanı ve geçerlilik süresi ekle
- [x] `VisionWorker` ve `ControlLinkWorker` yaşam döngüsü sinyallerini tanımla
- [x] Worker'lardan GUI nesnelerine doğrudan erişimi yasaklayan test/inceleme kapısını ekle
- [x] Mevcut mesajları coordinator üzerinden değiştirmeden aktar
- [x] Boş worker altyapısıyla tüm mevcut testleri çalıştır

Tamamlanma kapısı:

- Worker altyapısı eklenmiş olsa da uygulamanın komut, mesaj ve operasyon davranışı aynı kalmalı.
- Uygulama kapanışında açık thread veya kaynak kalmamalı.

## 3/8 — Model yükleme ve warm-up'ı VisionWorker'a taşıma

Durum: `[x] Tamamlandı`

- [x] `ModelDetector` örneğini yalnız `ModelProcess` içinde oluştur
- [x] YOLO yükleme, CUDA seçimi ve BoT-SORT warm-up işlemlerini model sürecinde çalıştır
- [x] Mevcut model hazırlanıyor/hazır/hata mesajlarını aynen koru
- [x] Model hazır olmadan otonom operasyonu kilitli tut
- [x] Model yüklenirken pencere ve kullanıcı etkileşiminin kesintisiz çalıştığını doğrula
- [x] Model yalnız kendi sürecinden çağrılıyor kontrolünü ekle

Tamamlanma kapısı:

- İlk pencere hedefi `<500 ms`, model hazırlığı ise arka planda olmalı.
- Mevcut model hazır/hata davranışı ve mesajları değişmemeli.

## 4/8 — Kamera ve vision sonuç akışını VisionWorker'a taşıma

Durum: `[x] Tamamlandı`

- [x] Kamera açma, okuma ve kapatma sahipliğini VisionWorker'a taşı
- [x] `ModelDetector.predict()` çağrılarını yalnız model sürecinde çalıştır
- [x] BoT-SORT ve `PhaseController` durumunu aynı worker'da tut
- [x] OpenCV/PIL çizimini worker'da, `QImage/QPixmap` işlemini GUI'de tut
- [x] Tek elemanlı latest-frame/latest-result mailbox uygula
- [x] Eski karelerin FIFO olarak birikmediğini doğrula
- [x] Vision ölçümü 350 ms'yi aşınca mevcut HOLD davranışını doğrula
- [x] Manuel, Yetenek-5, Aşama-2 ve Aşama-3 regresyonlarını çalıştır

Tamamlanma kapısı:

- Inference sırasında GUI donmamalı ve aynı model/tracker'a eşzamanlı erişim olmamalı.
- Hedef seçimi, ateş penceresi ve takip ID davranışı referans çıktıyla eşleşmeli.

## 5/8 — Haberleşmeyi ControlLinkWorker'a taşıma

Durum: `[x] Tamamlandı`

- [x] `CommunicationManager` ve `SerialTransport` nesnelerini worker içinde oluştur
- [x] Seri portun tek sahibini ControlLinkWorker yap
- [x] 25 ms kontrol timer'ını worker event loop'unda çalıştır
- [x] Config, ACK, HOME, PARK ve telemetri akışlarını değiştirmeden taşı
- [x] Mevcut `LinkEvent` mesajlarını aynen GUI'ye aktar
- [x] Telemetri bayatlığında mevcut HOLD/operasyon iptali davranışını doğrula
- [x] Inference ve ağır GUI işlemleri altında kontrol aralığını ölç

Tamamlanma kapısı:

- Kontrol paket aralığı p99 `<50 ms`, normal testte maksimum `<100 ms` olmalı.
- Protokol vektörleri, mesajlar ve config/HOME/PARK sırası değişmemeli.

## 6/8 — Merkezi kontrol hakemliği

Durum: `[x] Tamamlandı`

- [x] Mevcut `_desired_control()` kurallarını davranış değiştirmeden ControlLinkWorker'a taşı
- [x] Güvenlik önceliğini bağlantı → vision → park → manuel → otonom → HOLD olarak koru
- [x] Manuel joystick/klavye durumunu immutable snapshot olarak aktar
- [x] Vision snapshot için timestamp ve `valid_until` denetimi uygula
- [x] Ateş kapatma isteğini görüntü kuyruğundan bağımsız tut
- [x] Eski ve yeni yapının aynı girdide aynı `DesiredControl` ürettiğini karşılaştır

Tamamlanma kapısı:

- Manuel lazer, Yetenek-5 ateş yasağı ve otonom SEARCH/TRACK çıktıları değişmemeli.
- Bayat veya eksik girdide varsayılan sonuç her zaman `HOLD/FIRE=0` olmalı.

## 7/8 — Kapanış ve hata senaryoları

Durum: `[x] Tamamlandı`

- [x] Kapanışta mevcut üç HOLD paketini gönder
- [x] Yeni inference kabulünü durdur ve kamerayı worker thread'inde serbest bırak
- [x] Worker'ları `quit()` ve sınırlı `wait()` ile kapat
- [x] `QThread.terminate()` kullanımını yasakla
- [x] Model yükleme, kamera, inference, MCU, PS5 ve telemetri hata senaryolarını test et
- [x] Model hazırlanırken ve operasyon sırasında pencere kapatmayı test et
- [x] Hatalarda eski FIRE/TRACK durumunun yaşamamasını doğrula

Tamamlanma kapısı:

- Kapanıştan sonra açık thread, kamera veya seri port kalmamalı.
- Her hata yolu güvenli HOLD/FIRE=0 sonucuna ulaşmalı.

## 8/8 — Uçtan uca kabul ve saha regresyonu

Durum: `[-] Devam ediyor`

- [x] Dashboard testlerini çalıştır: **80/80 geçti**
- [x] Dört PlatformIO ortamını derle
- [x] Protokol byte ve sistem mesajı snapshot karşılaştırmasını yap
- [x] Manuel normal ve L2 hassas hareketi otomatik testlerle doğrula
- [x] Üçgen set, X reset ve kamera kaybında lazer kapanmasını otomatik testlerle doğrula
- [x] Yetenek-5 en düşük ilk ID ve ateş yok davranışını otomatik testlerle doğrula
- [x] Aşama-2 ve Aşama-3 ateş/takip akışlarını otomatik testlerle doğrula
- [x] Hareket ve atış yasak alanlarını otomatik testlerle doğrula
- [x] MCU/telemetri kaybı ve watchdog güvenlik çıktısını otomatik testlerle doğrula
- [x] Operasyon sonu PARK → READY/PARKED akışını otomatik testlerle doğrula
- [ ] Kullanıcı onaylı donanımlı saha kabulünü tamamla

Tamamlanma kapısı:

- Otomatik testler, zamanlama sınırları ve fiziksel saha regresyonu birlikte geçmeli.
- Kullanıcı onayı alınmadan thread dönüşümü tamamlanmış sayılmamalı.

## Opsiyonel — Ayrı CameraWorker

Bu çalışma sekiz ana adıma dahil değildir ve başlangıçta uygulanmayacaktır. Yalnız
`VideoCapture.read()` bloklaması veya kare yaşının düzenli olarak güvenlik sınırına
yaklaşması ölçülürse kamera edinimi ayrı bir worker'a taşınacaktır.

- [ ] Kamera `read()` süresi ve kare yaşını saha görüntüsünde ölç
- [ ] Ayrı worker gerekip gerekmediğine ölçümle karar ver
- [ ] Gerekirse tek elemanlı latest-frame mailbox ile uygula

## Her adım sonrası raporlama standardı

Her tamamlanan veya ilerletilen adım kullanıcıya tam **iki cümleyle** bildirilecektir:

1. İlk cümle yapılan işi ve doğrulama sonucunu açıklar.
2. İkinci cümle `Toplam 8 adım; tamamlanan X/8, bulunduğumuz adım Y/8` biçiminde ilerlemeyi bildirir.

## İlerleme kaydı

### 2026-07-27 — Yol haritası oluşturuldu

Thread/worker dönüşümü sekiz ana adıma ayrıldı ve mevcut test/derleme sonuçları birinci adıma işlendi. Toplam 8 adım; tamamlanan 0/8, bulunduğumuz adım 1/8.

### 2026-07-27 — Adım 1 tamamlandı

Sistem mesajları ve manuel/otonom kontrol çıktıları sekiz yeni baseline testiyle donduruldu; tam test paketi 60/60 geçti. Toplam 8 adım; tamamlanan 1/8, bulunduğumuz adım 2/8.

### 2026-07-27 — Adım 2 tamamlandı

Immutable snapshot sözleşmeleri, iki worker yaşam döngüsü ve kontrollü `RuntimeCoordinator` thread sahipliği eklendi; tam test paketi 63/63 geçti. Toplam 8 adım; tamamlanan 2/8, bulunduğumuz adım 3/8.

### 2026-07-27 — Adım 3 tamamlandı

Model yükleme, warm-up ve inference çağrıları `VisionWorker` thread'ine taşındı; thread sahipliği testiyle birlikte 64/64 test geçti ve pencere kurucusu 5,1 ms ölçüldü. Toplam 8 adım; tamamlanan 3/8, bulunduğumuz adım 4/8.

### 2026-07-27 — Adım 4 tamamlandı

Kamera, model/tracker, `PhaseController`, OpenCV/PIL çizimi ve dijital zoom tek `VisionWorker` sahibine taşındı; latest-frame kapısı doğrulandı, 68/68 test geçti ve pencere kurucusu 4,2 ms ölçüldü. Toplam 8 adım; tamamlanan 4/8, bulunduğumuz adım 5/8.

### 2026-07-27 — Adım 5 tamamlandı

`CommunicationManager`, `SerialTransport` ve 25 ms kontrol döngüsü `ControlLinkWorker` sahibine taşındı; 69/69 test geçti ve 50 örnekte p50/p95/p99/maksimum 31,00 ms ölçüldü. Toplam 8 adım; tamamlanan 5/8, bulunduğumuz adım 6/8.

### 2026-07-27 — Adım 6 tamamlandı

Merkezi `ControlArbiter`, immutable operatör/vision snapshot'larından golden kontrol çıktısını üretir hale getirildi; bayat veya eski nesil girdilerde `HOLD/FIRE=0` doğrulandı ve 73/73 test geçti. Toplam 8 adım; tamamlanan 6/8, bulunduğumuz adım 7/8.

### 2026-07-27 — Adım 7 tamamlandı

Asenkron güvenli kapanış, worker-thread kaynak bırakma, üç HOLD ve model/kamera/inference/PS5/telemetri hata yolları doğrulandı; `QThread.terminate()` kullanılmadan 80/80 test geçti. Toplam 8 adım; tamamlanan 7/8, bulunduğumuz adım 8/8.

### 2026-07-27 — Adım 8 otomatik kabul tamamlandı

Dashboard 80/80 test, dört PlatformIO derlemesi, mesaj/protokol snapshot'ları ve 4,1 ms pencere kurucusu kabul kapılarından geçti; yalnız kullanıcı onaylı donanımlı saha kabulü açık kaldı. Toplam 8 adım; tamamlanan 7/8, bulunduğumuz adım 8/8.

### 2026-07-27 — Model yükleme saha regresyonu

Gerçek YOLO yüklemesi 6,02 saniye sürerken ana Python heartbeat'inde 1.934,6 ms boşluk ölçüldü; QThread'in PyTorch/Ultralytics GIL tutmasını engelleyemediği doğrulandı. Toplam 8 adım; tamamlanan kabul 6/8, yeniden açılan adım 3/8.

### 2026-07-27 — Model süreci izolasyonu doğrulandı

PyTorch/YOLO ve BoT-SORT ayrı `spawn` sürecine taşındı; gerçek yükleme ve ilk inference sırasında ana Qt heartbeat maksimum 22,4 ms, 100 ms üstü boşluk sayısı sıfır ve inference round-trip 19,3 ms ölçüldü. Toplam 8 adım; tamamlanan 7/8, bulunduğumuz adım 8/8.

### 2026-07-27 — Aşama-2 fiziksel kabulü durduruldu

Otonom kilit sonrasında lazer etkinleştiği anda yükseliş ekseninde ani aşağı hareket saha bulgusu bildirildi; aynı hedef için FIRE=0/FIRE=1 paket karşılaştırmasında TRACK, hedef ID ve X/Y değerleri değişmediği için elektriksel besleme/enable/toprak hattı ile mekanik tutma ayrıca incelenecek. Toplam 8 adım; tamamlanan 7/8, bulunduğumuz adım 8/8 ve donanımlı saha kabulü başarısız/açık.
