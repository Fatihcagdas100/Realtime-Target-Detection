# Realtime Target Detection

HAVTEK KUŞKONMAZ takımının 2026 TEKNOFEST Çelikkubbe Hava Savunma Sistemleri
yarışması için geliştirdiği, kameradan gerçek zamanlı hedef tespiti ve takibi yapan,
tespit edilen hedefin konumunu gömülü kontrol kartına ileten hava savunma sistemidir.
YOLO26m ile tespit, BoT-SORT ile takip, PyQt5 operatör arayüzü ve PC–MCU haberleşmesi
bu repoda yer alır.

## Sistem Akışı

| Mod | Ne yapar |
|---|---|
| **Aşama-1** | Operatör namluyu klavye veya PS5 kolu ile manuel sürer. |
| **Aşama-2** | Otonom. Önce dikeyde 35° referansa gelir, sonra yatayda 105–165° arasında 10°/sn tarama yapar. Balon görününce yavaşlar (7°/sn), 3 ölçümden 2'si uyumlu olursa takibe geçer, merkez kilidi 200 ms korunursa ateş isteği üretir. |
| **Aşama-3** | Otonom. Camgöbeği hedefler dost, kırmızılar düşman sayılır; balon–hedef eşleştirmesi yapılır ve yalnız düşman hedefe eşleşen balon ateş adayı olur. |
| **YTNK5** | Tek hedefi otonom takip eder, ateş komutu üretmez. |
| **YTNK6** | Namluyu yalnız PS5 kolu ile sürer; hedef sınıflarını ve hedef–balon eşleşmesini gösterir, ateş üretmez. |

Global lazer yetkisi varsayılan olarak kapalıdır; kapalıyken hiçbir modda `FIRE_REQUEST`
gönderilmez. Ayrıntılar: [SAHA_TEST_PLANI.md](SAHA_TEST_PLANI.md), [ROADMAP.md](ROADMAP.md).

## Çalıştırma

```powershell
conda activate havtek_c2
python -m pip install -r requirements.txt
python main.py
```

## TensorRT modeli

Uygulama `models/best.engine` dosyasını öncelikli olarak kullanır. Engine eksikse,
bu bilgisayarla uyumsuzsa veya yüklenemezse `models/best.pt` modeline otomatik ve
loglanmış biçimde geri döner.

Engine'i yarışma bilgisayarında yeniden üretmek için:

```powershell
conda activate havtek_c2
python tools/export_tensorrt.py
```

Export sabit `640×640`, `batch=1`, `dynamic=False` ve FP16 yapılandırmasını kullanır.
Üretilen `.engine` dosyası TensorRT/GPU ortamına bağlı olduğundan başka bilgisayara
taşımak yerine hedef bilgisayarda yeniden üretilmelidir.

Donanımsız FPS mikro benchmark'ı ve gerçek kamera okuma testi:

```powershell
python tools/fps_benchmark.py --iterations 100
python tools/camera_fps_probe.py --seconds 10
python tools/vision_pipeline_probe.py --seconds 15
```

Son komut gerçek kamera + TensorRT + BoT-SORT + worker + renderer hattının ekrana
hazır kare FPS'ini, vision FPS'ini ve capture-to-inference gecikmesini MCU olmadan ölçer.

Uygulama önce ArduCam'ı, bulunamazsa dizüstü kamerasını açar. Arduino UNO R4 USB
VID üzerinden otomatik bulunur; fiziksel kart yoksa komut üretmez ve operasyon
butonlarını güvenli biçimde kilitli tutar. Kart bağlandığında config → HOME → PARK
el sıkışması yapılır. Aşama-1'de ok tuşları yedek hareket, `+/-` yedek dijital
zoom kontrolüdür; klavyeden ateş komutu yoktur.

PS5 atamaları: sağ analog yatay, sol analog dikey, Üçgen lazer AÇ, X lazer KAPAT,
R1 zoom-in, L1 zoom-out ve L2 basılıyken ayrı sabit düşük hızlı hassas harekettir. Kamera
görüntüsü kesilir veya bayatlarsa manuel ateş isteği kapatılır; otonom komut HOLD olur.

`YTNK5` tek hedefi otonom ve ateşsiz takip eder. `YTNK6`, hedef sınıflandırma ve
hedef–balon eşleştirmesini gösterirken namluyu yalnız PS5 joystick ile manuel sürer ve
ateş üretmez. Sağ üstteki global lazer yetki butonu varsayılan olarak kapalıdır;
kapalıyken manuel veya otonom hiçbir `FIRE_REQUEST` protokole çıkamaz.

Otoritatif paket sözleşmesi: [HABERLESME_PROTOKOLU.md](HABERLESME_PROTOKOLU.md)

## Testler

```powershell
python -m unittest discover -s tests
```

Mevcut 195 testin tamamı geçmektedir.

## Geliştirici Katkılarım

Bu proje HAVTEK KUŞKONMAZ takımının TEKNOFEST 2026 Çelikkubbe Hava Savunma
Sistemleri yarışması çalışmasıdır (takım reposu:
[taqume/hss-dashboard](https://github.com/taqume/hss-dashboard)). Aşağıda benim
sorumlu olduğum kısımlar yer alıyor.

### 1. Model eğitimi ve veri seti hazırlığı
- Veri seti, sistemin kullanacağı kamera ile çekilen görüntülerden oluşturuldu;
  görüntüler [Label Studio](https://labelstud.io/) ile etiketlendi ve düzenlendi.
  Veri setinin kendisi boyutu nedeniyle repoda yer almıyor.
- YOLO26m modelinin bu veri seti üzerinde eğitimi
- Model sınıfları (`models/classes.txt`): `kirmizi_balistik_fuze`, `kirmizi_f16`,
  `kirmizi_iha`, `kirmizi_helikopter`, `camgobegi_helikopter`, `camgobegi_f16`,
  `kirmizi_balon`
- Eğitim: önceden eğitilmiş `yolo26m.pt` üzerinden, 640×640 görüntü boyutu, 150 epoch
  (patience=30), batch 16; toplam yaklaşık 9000 görüntü. Betik: [training/train.py](training/train.py)
  (`data.yaml` veri setiyle birlikte tutulduğu için repoda yok)
- Eğitilen model: `models/best.pt` (TensorRT sürümü `tools/export_tensorrt.py` ile üretilir)
- Eğitim ve doğrulama kümeleri, aynı çekim oturumundaki karelerin iki kümeye karışmaması için farklı çekim oturumlarından ayrıldı.
- Sonuç: tüm sınıflarda **mAP@0.5 = 0.994** (sınıf bazında 0.991–0.995),
  **F1 = 0.99** (güven eşiği 0.668). Grafikler: [docs/egitim/](docs/egitim/)

| Precision–Recall | F1–Confidence |
|---|---|
| ![Precision-Recall](docs/egitim/precision_recall.png) | ![F1-Confidence](docs/egitim/f1_confidence.png) |

### 2. Sistem aşamalarındaki algoritmalar
- Aşama geçişleri ve durum yönetimi: `control/phase_controller.py`
- Aşama-2 tarama: `runtime/stage2_sweep.py`
- Aşama-3 mesafe: `runtime/stage3_distance.py`
- Hedef–balon eşleştirme, nokta filtreleme, bölgeler:
  `control/association.py`, `control/point_filter.py`, `control/zones.py`

### 3. Arayüz tasarımı
- PyQt5 operatör arayüzü: `ui.py`, `styles.py`
- Görüntü çizimi: `vision/renderer.py`

![Operatör arayüzü](docs/arayuz.png)

### 4. Hedef konumlarının gömülü sisteme gönderilmesi
- Paket sözleşmesi: `communication/protocol.py`, [HABERLESME_PROTOKOLU.md](HABERLESME_PROTOKOLU.md)
- Gönderim katmanı: `communication/manager.py`, `transport.py`, `xbee_motor.py`
- Gömülü tarafla entegrasyon: [GOMULU_ENTEGRASYON_NOTLARI.md](GOMULU_ENTEGRASYON_NOTLARI.md)
