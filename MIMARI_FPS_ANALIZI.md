# HAVTEK HSS — Worker ve FPS Analizi

İlk analiz: 2026-07-31

TensorRT güncellemesi: 2026-08-06

FPS hattı optimizasyonu: 2026-08-06

Bu belge mevcut worker yapısının analizini ve FPS geliştirme sırasını tutar.
2026-08-06 tarihinde model backend'i TensorRT-öncelikli hale getirilmiş; sonraki FPS
branch'inde hedef seçimi, takip, kilit, ateş ve kontrol protokolü değiştirilmeden
kamera/IPC/renderer/Qt sunum maliyetleri azaltılmıştır.

## Mevcut bilgisayar ve ölçüm

- CPU: Intel Core i5-14450HX, 10 çekirdek / 16 mantıksal işlemci
- GPU: NVIDIA RTX 4050 Laptop, 6 GB VRAM
- Python 3.10.20, PyTorch 2.5.1 + CUDA 12.1, Ultralytics 8.4.48
- Model: `best.pt`, yaklaşık 42 MB; PyTorch yolunda FP16 etkin
- TensorRT 10.13.3.9; sabit 640, batch=1 FP16 `best.engine`, yaklaşık 45 MB

Kamera olmadan, ısınmış sentetik karede alınan sonuçlar:

| Ölçüm | Sonuç |
|---|---:|
| `.pt` yükleme + BoT-SORT warm-up | 5,91 sn |
| Doğrudan `.pt` + BoT-SORT toplam duvar süresi | ort. 13,65 ms |
| Ultralytics'in raporladığı yalnız inference | ort. 9,20 ms |
| Doğrudan `.pt` model döngüsü | yaklaşık 73,3 FPS |
| Doğrudan `.engine` model döngüsü | yaklaşık 101,5 FPS |
| TensorRT sentetik model-yolu kazancı | yaklaşık %38 |
| `.engine` ayrı süreç inference gidiş-dönüşü | yaklaşık 14,9 ms |
| Model yüklenirken GUI heartbeat maksimum boşluğu | 20,9 ms |
| Ayrı model sürecine tek 640×640 kare gidiş-dönüş | 25,0 ms |
| YTNK6 1280×720 kutu/etiket çizimi | ort. 6,07 ms |
| Qt renk dönüşümü + kopya + smooth scale | ort. 3,01 ms |
| 1280×720 BGR kare boyutu | 2.764.800 bayt |
| Kareyi pickle etme | ort. 0,46 ms |

TensorRT model yolunda ölçülebilir bir hızlanma sağlamıştır; ancak kullanıcının gerçek
arayüzde gördüğü 7–8 FPS yalnız model çıkarımıyla açıklanamaz. Kamera okuma biçimi,
süreçler arası tam kare kopyası, gerçek hedefli BoT-SORT, çizim ve GUI sunum süreleri
ayrı ölçülmeden uçtan uca darboğaz kesinleştirilemez.

### FPS branch'i sentetik A/B ölçümü

Aynı bilgisayar, aynı `best.engine`, aynı BoT-SORT ayarı, 1280×720 sentetik kare ve
aynı detection çizimleriyle alınmıştır. Kamera dahil değildir.

| Ölçüm | Önce | Sonra | Değişim |
|---|---:|---:|---:|
| Model process gidiş-dönüş medyanı | 20,64 ms | 13,94 ms | -%32 |
| Model process gidiş-dönüş p95 | 27,84 ms | 20,92 ms | -%25 |
| Aşama-3 renderer medyanı | 7,13 ms | 2,29 ms | -%68 |
| YTNK6 renderer medyanı | 6,04 ms | 1,68 ms | -%72 |
| Qt öncesi BGR→RGB + derin kopya | 1,07 ms | kaldırıldı | -1,07 ms/kare |

Bu değerler `python tools/fps_benchmark.py --iterations 100` ile tekrarlanabilir.
Model process kazancı tam kareyi Queue ile pickle etmek yerine iki sabit paylaşımlı
tampona kopyalamaktan; renderer kazancı tam kare PIL dönüşümü yerine önbellekli küçük
etiket sprite'ları kullanmaktan gelir.

### ArduCam ile uçtan uca saha ölçümü

Yeni ayrı kamera-worker mimarisi 6 Ağustos 2026 tarihinde gerçek ArduCam,
1280×720 MJPG, TensorRT FP16 ve BoT-SORT ile ölçüldü. Kameranın doğal otomatik
pozlaması açıkken 10 saniyelik örnekte ekrana hazır ve vision hızları 26,5 FPS;
capture → inference ve capture → GUI medyan gecikmeleri 16 ms ölçüldü. Karanlık
ortamda kameranın kendi pozlama süresi FPS'i etkileyebileceğinden aydınlık saha
koşulunda ölçüm tekrar edilmelidir.

BoT-SORT `sparseOptFlow` kamera telafisi kapatılmadı; 4× küçültülmüş görüntüde 180
güçlü köşeyle çalışır. Kamera edinimi inference'tan bağımsızdır; teslimat beklerken
yalnız en yeni kare saklanır ve model süreci sıralı kare düzenini korur.

Kamera görüntüsü sürücünün doğal/orijinal ayarlarıyla korunur. Uygulama pozlama,
gain, parlaklık, kontrast veya renk kontrollerini okumaz ve değiştirmez. Kamera
karakteristiğiyle FPS arasında bir ilişki gözlenirse görüntüyü yazılımdan karartarak
hız kazanmak yerine kamera/sürücü ayarı saha koşullarında ayrıca doğrulanmalıdır.

Gerçek worker hattı MCU olmadan şu komutla tekrar ölçülebilir:

```powershell
python tools/vision_pipeline_probe.py --seconds 15
```

Uygulanan diğer düşük riskli değişiklikler:

- Kamera açılışında 1280×720, MJPG ve 30 FPS istenir; sürücü desteklemiyorsa mevcut
  moda devam edilir. Efektif backend/FOURCC/FPS olay günlüğünde gösterilir.
- Kamera edinimi ayrı `CameraCaptureWorker` thread'inde sürekli çalışır ve yalnız en
  güncel bekleyen kareyi tutar; yavaş inference eski kare kuyruğu oluşturmaz.
- Detection kutuları GPU'dan dört ayrı senkronizasyon yerine tek `Boxes.data`
  aktarımıyla alınır.
- Qt `QImage.Format_BGR888` ile doğrudan BGR kareyi tüketir; tam kare renk dönüşümü
  ve gereksiz derin kopya kaldırılmıştır.
- İnce kutu/metin kalitesi için Qt yumuşak ölçekleme korunmuştur; mikro ölçümde hızlı
  ölçekleme bu bilgisayarda daha hızlı çıkmadığı için varsayılan yapılmamıştır.

## Worker/multi-core kararı

Mevcut taşıma genel olarak doğru ve gerçek bir izolasyon sağlıyor:

1. Ana Qt thread'i widget ve `QImage/QPixmap` işlerini yapıyor.
2. `CameraCaptureWorker` ayrı `QThread` içinde kameranın ve `VideoCapture` nesnesinin
   tek sahibidir. Görüntü özelliği kontrollerine dokunmadan zaman damgalı kare üretir.
3. `VisionWorker` ayrı `QThread` içinde karar, kontrol girdisi ve OpenCV/PIL çizimini
   yürütür; kamera API'sine erişmez.
4. YOLO + BoT-SORT ayrı `spawn` Python sürecinde çalışıyor; GIL ve model warm-up'ı
   GUI ile MCU kontrolünü durdurmuyor.
5. `ControlLinkWorker` ayrı `QThread` içinde seri port ve 25 ms kontrol döngüsünün
   tek sahibi.
6. Kamera→vision geçişinde en fazla bir teslimat bekler; worker bu sırada yalnız en
   güncel kareyi saklar. Vision tarafında da tek inference isteği ve display ACK kapıları
   eski kare kuyruğu oluşmasını engeller.
7. Bayat snapshot'ta kontrol hakemi güvenli `HOLD/FIRE=0` üretiyor.

Bu nedenle ikinci/üçüncü paralel YOLO süreci açılmamalıdır. BoT-SORT sıralı kare
durumu taşır; paralel frame inference hem ID sırasını bozar hem 6 GB GPU belleğini
ve CUDA kaynaklarını yarıştırarak gecikmeyi artırabilir.

İzlenmesi gereken noktalar:

- Kamera thread'i ile vision thread'i arasındaki numpy kare aktarımı süreç içi bir
  referanstır; teslim/ACK kapısının hiçbir koşulda sınırsız kuyruk üretmediği ölçülmelidir.
- Otonom/yetenek görüntüsünde GUI yalnız işlenmiş kareyi görüyor; detection 20 FPS
  olursa kamera 30 FPS olsa bile arayüz de 20 FPS görünüyor.
- Ekrandaki tek FPS sayacı kamera, inference, process RTT, render ve present
  sürelerini birbirinden ayırmıyor.

## Önerilen optimizasyon sırası

### 1. Önce aşama bazlı profil

Gerçek kamera ve hedeflerle en az 60 saniye boyunca şu değerler ayrı ölçülmeli:

- kamera gerçek FOURCC / çözünürlük / FPS ve `read()` p50/p95/p99;
- frame capture → model process sonucu gecikmesi;
- preprocess, inference, postprocess + tracker;
- renderer süresi, GUI present FPS ve kontrol anındaki kare yaşı;
- GPU kullanım, saat, sıcaklık ve güç sınırlaması.

Kazanç üretmez ama yanlış optimizasyona gitmeyi engeller ve sonraki her adım için
A/B kabul kapısı oluşturur.

Donanım geldiğinde önce uygulama kapalıyken şu komut çalıştırılmalıdır:

```powershell
python tools/camera_fps_probe.py --seconds 10
```

`reported_fps` yerine özellikle `measured_fps` ve `read_p95_ms` değerlendirilmelidir.

### 2. Kamera formatını ve doğal görüntüyü doğrula

ArduCam'in 1280×720 modunda gerçek `FOURCC/FPS` okunmalıdır. Uygulama aktarım formatı,
çözünürlük ve hedef FPS isteyebilir; ancak pozlama, gain, parlaklık, kontrast ve renk
kontrollerine müdahale etmez. Böylece arayüz, kamera sürücüsünün orijinal görüntüsünü
korur. YUY2 düşük FPS'e düşüyorsa MJPG 30 modu görüntü kalitesiyle birlikte denenmelidir.

Beklenen etki: Kamera yanlış moddaysa 5–15 FPS'ten 30 FPS'e kadar en büyük tek
kazanç olabilir; zaten 30 FPS ise kazanç yoktur.

### 3. TensorRT FP16, sabit 640 ve batch=1

Durum: **Tamamlandı.** Uygulama `best.engine` dosyasını öncelikli açar; engine eksik
veya uyumsuzsa `best.pt` modeline otomatik geri döner ve sebebi olay günlüğüne yazar.
Tekrarlanabilir export komutu `python tools/export_tensorrt.py` olarak eklenmiştir.

İlk engine denemesi sabit şekilli `imgsz=640`, `batch=1`, `dynamic=False` ve FP16
olmalıdır. Canlı takipte batch büyütmek throughput artırsa da gecikme ve frame yaşı
oluşturacağı için uygun değildir. `.pt` zaten FP16 kullandığından kazanç yalnız
hassasiyetten değil TensorRT layer fusion ve kernel auto-tuning'den gelecektir.

Engine yarışma bilgisayarındaki RTX 4050 üzerinde oluşturulmalı ve aynı
TensorRT/CUDA çalışma ortamında kullanılmalıdır; `.engine` taşınabilir model olarak
kabul edilmemelidir. Önce aynı kayıt/veri setinde `.pt` ve `.engine` recall, balon
kaçırma, ID sürekliliği ve p95 gecikme karşılaştırılmalıdır.

Beklenen etki: Model aşamasında yaklaşık `%20–50` makul deney hedefidir; toplam
arayüz kazancı darboğaza göre `0–15 FPS` olabilir. Ultralytics'in "5×'e kadar"
ifadesi genel üst sınırdır, bu özel model için vaat değildir.

INT8 ancak FP16 sonrası düşünülmelidir. Temsilî kalibrasyon verisi ister ve küçük
balonlarda confidence/recall kaybı oluşturabileceği için saha doğrulaması olmadan
kullanılmamalıdır.

### 4. Kamera edinimini inference hızından ayır

Durum: **Tamamlandı.** `CameraCaptureWorker` kamerayı kendi thread'inde okur;
`VisionWorker` model hazır olduğunda en yeni kareyi sıralı olarak işler. İki aşamadaki
latest-frame/ACK kapıları yavaş çıkarım sırasında birikmeyi ve eski görüntüyle kontrolü
önler. Kontrol, çıkarımı yapılan karenin zaman damgasını kullanmaya devam eder.

Beklenen etki: Bloklayan kamera okuması vision olay döngüsünü tutmaz; arayüz, seri
iletişim ve model sonucu birbirinden izole olur. Otonom görüntü hâlâ işlenmiş kareyle
sunulduğundan görünür FPS model hattının hızını aşmaz. Mevcut 350 ms interlock korunur.

### 5. Queue yerine çift tampon shared memory

Durum: **Tamamlandı.** İki sabit 1280×720×3 paylaşımlı tampon kullanılır. Aynı anda
en fazla mevcut serbest tampon kadar istek kabul edilir; eski kare kuyruğu oluşmaz.
Beklenmeyen boyut/format için önceki pickle yolu güvenli fallback olarak korunur.

Model sürecine her kareyi pickle etmek yerine iki sabit 1280×720 BGR shared-memory
slotu ve küçük bir sequence/timestamp mesajı kullanılabilir. Model yalnız son
tamamlanmış slotu okur; yazılmakta olan slota erişmez.

Beklenen etki: Genellikle frame başına birkaç ms ve daha düşük bellek baskısı;
30 FPS yakınında yaklaşık `1–4 FPS` hedeflenebilir. Kazanç gerçek process RTT
profiliyle teyit edilmelidir.

### 6. Render/present maliyetini azalt

- Türkçe etiket raster'larını metin/renk bazında cache et.
- Her kare tam BGR→RGB dönüşümü yerine Qt 5.15'te mevcut `Format_BGR888` yolunu
  yaşam süresi güvenli olacak şekilde dene.
- `SmoothTransformation` ile `FastTransformation` kalite/FPS A/B testi yap.
- Kutuları ve metni mümkünse tek çizim katmanında üret.

Mevcut sentetik YTNK6 render + GUI maliyeti yaklaşık 9 ms'dir. Bunun 3–5 ms
azaltılması, seri uçtan uca darboğazda yaklaşık `2–5 FPS` sağlayabilir.

### 7. Tracker değişiklikleri yalnız ölçümle

BoT-SORT'ta ReID zaten kapalıdır; bu doğru. `sparseOptFlow`, hareket eden taret
kamerasında ID kararlılığı için değerlidir. Statik testte `gmc_method: none` birkaç
ms kazandırabilir fakat gerçek hareketli sistemde ID kaybını artırabileceği için
varsayılan yapılmamalıdır. ByteTrack ancak aynı hareketli saha kaydında FPS ve ID
kopma sayısıyla BoT-SORT'tan iyi çıkarsa seçilmelidir.

### 8. Son seçenekler

- `torch.compile(mode="reduce-overhead")`: TensorRT kurulamazsa sabit 640 için A/B
  denenebilir; ilk derleme süresi, graph break ve ekstra VRAM izlenmelidir.
- `imgsz=512` veya daha küçük model: hız kazandırır ama uzak/küçük balon recall'ını
  düşürme riski yüksek olduğundan yeniden validation ve saha testi olmadan yapılmaz.
- GPU'yu beslemede tutmak için bilgisayar prize takılı ve yüksek performans güç
  profilinde olmalı; termal/power throttling ölçülmelidir.

## 30 FPS için önerilen kabul kapısı

- En az 10 dakikalık gerçek kamera + hedef koşusu
- Display FPS p50 ≥ 30, p5 ≥ 27
- Capture → kontrol snapshot yaşı p95 < 100 ms, maksimum < 350 ms
- Kontrol worker tick p99 < 50 ms, maksimum < 100 ms
- Aynı kayıt üzerinde `.engine` recall ve kritik balon kaçırma oranı `.pt`'den kötü değil
- Kare kuyruğu büyümüyor; kullanılan kare her zaman en güncel kare

## Yarın uygulanacak A/B sırası

1. Yarışmada kullanılacak laptopta aynı `havtek_c2` ortamını kur ve o cihazda
   `python tools/export_tensorrt.py` ile yeni `best.engine` üret.
2. Uygulama kapalıyken `python tools/camera_fps_probe.py --seconds 10` çalıştır.
   Beklenti: ArduCam, 1280×720, MJPG, ölçülen en az 28 FPS ve p95 read süresi
   yaklaşık 40 ms'nin altında.
3. `python tools/fps_benchmark.py --iterations 100` sonucunu kaydet. Bu test kamera
   olmadan IPC/model/renderer regresyonunu ayırır.
4. Uygulamayı sırasıyla bekleme, Aşama-1 zoomsuz, Aşama-1 zoomlu, YTNK5,
   Aşama-2, Aşama-3 ve YTNK6 modlarında en az 60'ar saniye çalıştır; ekrandaki
   kararlı FPS'i ve GPU kullanımını kaydet.
5. Aynı koşuyu önceki commit `84b9184` üzerinde tekrarla. Kamera konumu, çözünürlük,
   güç profili, model ve sahne değişmemeli.
6. FPS yanında balon/araç kaçırma sayısı, ID kopması, bbox konumu, nişangah merkezi,
   kontrol interlock'u ve MCU heartbeat davranışı da karşılaştırılmalı. Bu branch
   ancak işlevsel sonuçlar aynı veya daha iyi ise FPS branch'i olarak kabul edilmeli.

## Resmî teknik kaynaklar

- Ultralytics TensorRT: https://docs.ultralytics.com/integrations/tensorrt/
- Ultralytics export: https://docs.ultralytics.com/modes/export/
- Ultralytics tracker ayarları: https://docs.ultralytics.com/modes/track/
- NVIDIA TensorRT best practices:
  https://docs.nvidia.com/deeplearning/tensorrt/latest/performance/best-practices.html
- Python shared memory:
  https://docs.python.org/3/library/multiprocessing.shared_memory.html
- Qt 5.15 QImage/Format_BGR888: https://doc.qt.io/qt-5/qimage.html
