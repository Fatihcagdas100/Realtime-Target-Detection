# HAVTEK C2 - Gömülü Entegrasyon Notları

> Bu belge tarihsel planlama notlarını da içerir. Uygulanan 24 baytlık V2 paket
> sözleşmesi için otoritatif kaynak `HABERLESME_PROTOKOLU.md` dosyasıdır.

Bu belge, arayüz ile gömülü sistem arasındaki iletişimde kesinleşen konuları,
açık kararları ve önerilen ilk protokolü tek yerde toplar.

## 1. Kesinleşen bilgiler

- Arayüz: PyQt5
- Görüntü işleme: YOLO26m, `imgsz=640`
- Kamera: ArduCam, `1280x720`, 25 derece lens
- Kontrolcü: PS5 DualSense
- Manuel ateşleme: Üçgen set, X reset; kamera yoksa/bayatsa ateş isteği yok
- Aşama-3 dost hedefleri: Yalnız camgöbeği F-16 ve helikopter
- Yasak alanlar: Başlangıç ve bitiş açıları parametrik girilecek
- Güncel çalışma zamanı: kamera, vision ve control için ayrık `QThread` worker'ları;
  model çıkarımı ayrı process, PS5 polling Qt ana olay döngüsünde `QTimer`

Kamera çözünürlüğü ve FPS değeri cihaz bağlandığında kesin olarak okunmalıdır.

## 2. PC ve gömülü sistemin sorumlulukları

### PC tarafı

- Kamera görüntüsünü almak ve göstermek
- YOLO çıkarımı yapmak
- Hedef sınıfını ve takip kimliğini belirlemek
- Nişangâha göre X/Y kontrol hatasını hesaplamak
- Aşamaya göre hedef seçmek
- Joystick girdilerini okumak
- Yasak alan için ilk güvenlik kontrolünü yapmak
- Sabit uzunluklu UART komut paketini göndermek
- Gelen telemetriyi güvenlik hesabında kullanmak
- Yalnız kritik olayları arayüz terminaline yazmak

### Gömülü taraf

- Motorların gerçek zamanlı kontrolünü yapmak
- PID veya motor hız/açı kontrolünü yürütmek
- Limit switch, encoder ve mekanik limitleri izlemek
- Yasak hareket ve yasak ateş alanlarını son kez kontrol etmek
- Geçersiz paket, haberleşme kaybı veya hata durumunda motoru ve lazeri güvenli
  duruma geçirmek
- Mümkünse gerçek pan/tilt açısını ve hata durumunu PC'ye bildirmek

Güvenlik yalnız PC tarafına bırakılmamalıdır. PC kontrolü ilk filtre, gömülü
kontrolü son güvenlik katmanı olmalıdır.

## 3. Pan/tilt açısı neden gereklidir?

Arayüzde pan/tilt değerlerini göstermek zorunlu değildir. Ancak parametrik yasak
alan kontrolü için sistemin fiziksel olarak hangi açıda olduğunu bilmek gerekir.

Pan/tilt geri bildirimi gelmezse:

- Görüntüdeki hedef yine takip edilebilir.
- Nişangâh-hedef piksel hatası yine hesaplanabilir.
- Fakat namlunun yasak açıda olup olmadığı kesin bilinemez.
- Gönderilen komutlardan açı tahmini yapılabilir ama motor kayması, paket kaybı,
  adım kaçırma veya yeniden başlatma nedeniyle hata birikir.

Limit switch yalnızca referans/sıfır noktası verir. Sürekli açı bilgisi için:

- Step motor kullanılıyorsa homing sonrası adım sayımı yapılabilir.
- DC/servo motor kullanılıyorsa encoder geri bildirimi önerilir.
- Her açılışta güvenli homing yapılmalı ve limit switch noktası `0 derece`
  kabul edilmelidir.

Öneri: Gömülü sistem pan/tilt açısını içeride mutlaka bilsin. PC'ye açı paketi
gelmese bile yasak alanı gömülü taraf kesin olarak uygulasın. PC'ye geri bildirim
gelirse aynı kontrol iki tarafta da yapılabilir ve hata loglanabilir.

## 4. Önerilen 10 baytlık PC -> gömülü paketi

| Byte | Alan | Açıklama |
|---:|---|---|
| 0 | STX | Başlangıç, öneri `0x02` |
| 1 | STATE | Kontrol durumu |
| 2 | TARGET_ID | Takip kimliği, hedef yoksa `0` |
| 3 | CMD_X_H | X komutunun yüksek byte'ı |
| 4 | CMD_X_L | X komutunun düşük byte'ı |
| 5 | CMD_Y_H | Y komutunun yüksek byte'ı |
| 6 | CMD_Y_L | Y komutunun düşük byte'ı |
| 7 | FIRE | `0x00` pasif, `0x01` aktif |
| 8 | CHECKSUM | Checksum veya CRC-8 |
| 9 | ETX | Bitiş, öneri `0x03` |

Paket uzunluğu her durumda 10 bayt kalmalıdır.

`CMD_X` ve `CMD_Y`, signed 16-bit ve big-endian önerilir.

### Duruma göre CMD_X/CMD_Y anlamı

- Manuel durumda: Joystick pan/tilt hız isteği
- Otonom takip/kilit durumunda: Hedefin nişangâha göre piksel hatası
- Arama durumunda: Gömülüde sabit tarama hızı kullanılabilir veya `CMD_X`
  tarama hız isteği olarak yorumlanabilir

Bu anlamlar firmware yazılmadan önce kesinleştirilmelidir.

### Otonom piksel hata yönleri

```text
ERR_X = hedef_merkez_x - görüntü_merkez_x
Pozitif: hedef sağda
Negatif: hedef solda

ERR_Y = görüntü_merkez_y - hedef_merkez_y
Pozitif: hedef yukarıda
Negatif: hedef aşağıda
```

Kontrol hatası, kamera çözünürlüğünden bağımsız olması için 640x640 model
koordinatına dönüştürülerek gönderilebilir.

### İlk STATE taslağı

| Değer | Durum |
|---:|---|
| `0x00` | SAFE / IDLE |
| `0x01` | MANUAL |
| `0x02` | AUTO_SEARCH |
| `0x03` | AUTO_TRACK |
| `0x04` | AUTO_LOCK |
| `0x05` | STOP |
| `0xFF` | FAULT / EMERGENCY STOP |

Bu değerler taslaktır. Gömülü ekip ile birlikte kesinleştirilmeden koda sabit
olarak yazılmamalıdır.

### TARGET_ID önerisi

`TARGET_ID` sınıf numarası yerine takip kimliği olmalıdır. Aşama-2'de bütün
balonlar aynı sınıf olduğu için sınıf numarası farklı balonları ayıramaz.

- `0`: Hedef yok
- `1-255`: Aktif takip kimliği

Hedef sınıfı ve dost/düşman kararı PC tarafında tutulur.

## 5. Checksum kararı

Mevcut toplama yöntemi kullanılacaksa:

```text
CHECKSUM = (STX + STATE + TARGET_ID + CMD_X_H + CMD_X_L
            + CMD_Y_H + CMD_Y_L + FIRE) mod 256
```

- STX hesaba dahildir.
- CHECKSUM ve ETX hesaba dahil değildir.
- Verilen örnek paketin sonucu bu yöntemle `0x0D` olur.

Basit toplam yerine aynı 1 baytlık alanda CRC-8 kullanılması daha güvenlidir.
Karar gömülü ekip ile ortak verilmelidir. Her iki tarafta da aynı sabit test
paketleri kullanılmalıdır.

## 6. Paket gönderme sıklığı ve ateşleme

Tarihsel 10 baytlık başlangıç önerisi (güncel uygulama değildir):

- UART: `115200`, `8N1`
- Gönderim: `50 Hz`, her 20 ms'de bir paket
- Gömülü watchdog: Son geçerli paketten yaklaşık 100-150 ms sonra güvenli duruş

115200 baud 8N1'de 10 baytlık paket yaklaşık 0,87 ms sürer. 50 Hz gönderim
hat kapasitesinin yaklaşık yüzde 4,3'ünü kullanır. Güncel V2 uygulama 24 baytlık
CONTROL paketini `25 ms / 40 Hz` yeniler; otoritatif süreler protokol belgesindedir.

### Manuel lazer

- PS5 Üçgen basıldı: PC'nin manuel lazer isteği kurulur (`FIRE=1` yenilenir)
- PS5 X basıldı: manuel lazer isteği sıfırlanır (`FIRE=0`)
- Kamera görüntüsü yok/bayatsa: istek kurulmaz veya mevcut istek kapatılır
- Bağlantı koptu: Gömülü watchdog lazeri kapatır
- Geçersiz checksum/CRC: Paket uygulanmaz ve lazer kapalı kalır
- Yasak ateş alanı: PC ve gömülü taraf `FIRE=1` komutunu reddeder

Tek bir ateş paketi gönderilmemelidir. Lazer, yalnız geçerli ve güncel
paketlerde `FIRE=1` geldiği sürece aktif kalmalıdır.

### Otonom lazer

Otonom aşamalarda `FIRE=1` yalnız şu koşullarda üretilebilir:

- Hedef sınıfı aşamaya uygundur.
- Dost hedefe ait balon seçilmemiştir.
- Hedef en az `200 ms` kesintisiz kilit alanındadır.
- Tespit güveni eşik üstündedir.
- Sistem yasak ateş alanında değildir.
- UART ve gömülü sistem sağlıklıdır.

Bu onaydan sonra PC `1,5 saniye` boyunca `FIRE=1` seviyesini yeniler. Aşama-2 ve
Aşama-3'te balon–owner eşleşmesi atış başlangıcında dondurulur; başlangıç balon
noktası `B0`, owner merkezi `O0`, güncel owner merkezi `Ot` olmak üzere PC
`B0 + (Ot-O0)` sanal balon noktasını `TRACK+FIRE` ile izler. Owner ilk `120 ms`
kaybolursa son sanal nokta korunur; daha uzun kayıpta motor sıfır hızlı
`MANUAL_RATE+FIRE` ile tutulur ve başka owner ID'sine geçilmez. Kamera/UART
bayatlığı, global FIRE yetkisi, yasak alan, limit/fault ve aşama sonu güvenlikleri
pencereyi koşulsuz keser. PC, aktif pencere sırasında en az bir güncel MCU
`LASER_ON` telemetrisi görmeden hedefi tamamlanmış kabul etmez.

Yetenek-5 sırasında `FIRE` her zaman `0` olmalıdır.

## 7. Gömülü -> PC dönüş paketi

Dönüş paketi kesinleşmemiştir fakat önerilir. En az şu bilgiler gereklidir:

- Gömülü sistem durumu
- Gerçek pan açısı
- Gerçek tilt açısı
- Limit switch/encoder durumu
- Hata bayrakları
- Son komutun kabul bilgisi veya ACK
- Lazerin gerçek aktiflik durumu

Dönüş paketi de sabit 10 bayt olabilir. Kesin alanlar MCU ve kontrol mimarisi
netleşince tasarlanmalıdır.

## 8. Gömülü ekibe sorulacak sorular

1. Kullanılan MCU ve motor sürücüleri nedir?:
2. UART fiziksel bağlantısı ve USB-UART dönüştürücüsü nedir?:
3. Baud rate, parity, stop bit ve byte sırası ne olacak?:
4. Motorlar hız, hedef açı veya piksel hatası komutlarından hangisini bekleyecek?:
5. PID PC'de mi, MCU'da mı çalışacak? Öneri: MCU'da çalışması.:
6. Pan ve tilt için motor tipi nedir?
7. Encoder var mı? Yalnız limit switch mi kullanılacak?
8. Başlangıçta homing işlemi nasıl yapılacak?
9. `0 derece` fiziksel olarak hangi yön olacak?
10. Pozitif pan/tilt yönleri nasıl tanımlanacak?
11. Mekanik pan/tilt limitleri nelerdir?
12. Yasak alan kontrolü firmware içinde de uygulanacak mı?
13. PC'ye pan/tilt, ACK ve hata paketi gönderilecek mi?
14. UART gönderim sıklığı için firmware'in tercih ettiği değer nedir?
15. Haberleşme watchdog süresi ne olacak?
16. Lazer sürücüsü `FIRE=1` boyunca seviye kontrollü çalışabiliyor mu?
17. Lazer için fiziksel enable, emergency stop veya ayrı güvenlik hattı var mı?
18. Basit checksum mı, CRC-8 mi kullanılacak?
19. Arama/tarama hızı PC'den mi gönderilecek, MCU'da mı parametrik tutulacak?

## 9. Kamera, model ve yarışma alanı notları

- ArduCam gerçek çözünürlük/FPS bilgisi cihaz bağlandığında okunmalıdır.
- Arayüz görüntüyü kırpmadan tüm görüş alanını göstermelidir.
- 1280x720 görüntü, modele aspect ratio korunarak letterbox yöntemiyle
  640x640 olarak verilmelidir.
- Model sonucu tekrar orijinal görüntü koordinatına dönüştürülmelidir.
- 25 derece lens dar görüş sağladığı için otonom tarama davranışı önemlidir.
- Yarışma alanında hedefler ayrı kollarda ve balonlar hedeflerin altında
  bulunuyor. Aşama-3 eşleştirmesinde hedef-balon yatay yakınlığı, hedefin balonun
  üstünde olması ve önceki karelerdeki takip ilişkisi birlikte kullanılmalıdır.

## 10. PS5 DualSense notları

- İlk tercih olarak `pygame` ile olay döngüsünde, thread kullanmadan okunabilir.
- Windows'un verdiği axis ve button numaraları bağlantı şekline göre
  doğrulanmalıdır.
- Tuş ataması cihaz bağlandığında bir joystick tanılama ekranıyla çıkarılmalıdır.
- Üçgen lazer isteğini kurar, X sıfırlar; X kenarında öncelikli `FIRE=0` üretilmelidir.
- Joystick bağlantısı koparsa hareket ve ateş komutları sıfırlanmalıdır.
- Dead-zone ve maksimum hız değerleri parametrik olmalıdır.

## 11. data.yaml durumu

Geçersiz yerel yollar içeren `models/data.yaml`, canlı inference için gerekli
olmadığından kaldırıldı. `best.pt` sınıf adlarını kendi içinde taşımaktadır.

Doğrulama, yeniden eğitim veya INT8 kalibrasyonu yapılacaksa gerçek veri seti
yolu ve ayrı train/validation dizinleriyle yeni bir `data.yaml` eklenmelidir.

## 12. Önerilen geliştirme sırası

1. Temiz `havtek_c2` ortamı
2. Threadsiz ve kırpmasız kamera görüntüsü
3. YOLO26m model yükleme ve 640 letterbox inference
4. Tespit kutuları, sınıflar ve gerçek FPS
5. PS5 joystick tanılama ve manuel hareket
6. UART paket oluşturucu, ayrıştırıcı ve test vektörleri
7. MCU loopback/masaüstü paket testi
8. Aşama-1 manuel hareket, zoom ve Üçgen/X lazer set-reset
9. Aşama-2 balon seçimi, arama, takip ve kilit
10. Aşama-3 dost/düşman ve hedef-balon eşleştirmesi
11. Yetenek-5 yalnız takip
12. Yasak alan, homing, watchdog ve hata senaryoları

## 13. Geliştirme ortamı

`havtek_c2` Conda ortamı oluşturuldu ve aşağıdaki temel sürümler doğrulandı:

| Paket | Sürüm |
|---|---|
| Python | 3.10.20 |
| PyQt5 | 5.15.9 |
| OpenCV | 4.11.0.86 |
| NumPy | 2.2.6 |
| Ultralytics | 8.4.48 |
| PyTorch | 2.5.1 + CUDA 12.1 |
| torchvision | 0.20.1 + CUDA 12.1 |
| pySerial | 3.5 |
| pygame | 2.6.1 |
| lap | 0.5.13 |

Ortamı etkinleştirmek için Anaconda Prompt içinde:

```powershell
conda activate havtek_c2
```

Doğrulananlar:

- RTX 4050 CUDA üzerinden kullanılabiliyor.
- `models/best.pt` YOLO26m modeli yükleniyor.
- 640x640 FP16 sentetik çıkarım çalışıyor.
- Mevcut PyQt5 arayüzü açılıyor.
- 10 baytlık örnek UART paketi pySerial loopback testinden geçiyor.
- pygame başlatılıyor; PS5 kolu bağlandığında tuş/axis haritası çıkarılacak.
# 2026-07-21 Fiziksel entegrasyon sonucu

## 2026-07-21 tarihli firmware kabulü

- Arduino Renesas DFU sürücüsü kuruldu; UNO R4 Minima firmware'i DFU ile başarıyla yüklendi.
- Güncel firmware sekiz `ZONE_CONFIG` kaydına `STAGED`, commit'e `COMMITTED` ACK döndürdü.
- Telemetride `CONFIG_VALID=1`, `config_revision=1`, `ACK_SEQUENCE=9` doğrulandı.
- Homing öncesi iki açı da doğru şekilde `UNKNOWN_ANGLE=0xFFFF` raporlandı.
- Güncel MCU, dikey `35°` hizasından sonra yatay `105–165°` arasında `10°/sn`
  hızlı veya `7°/sn SEARCH_SLOW` profilli parametrik ping-pong tarama uygular;
  hareket-yasak rota algılanırsa tarama HOLD'a düşer.
- Homing sırası dikey, ardından yataydır; iki limit switch de güncel kaynakta etkindir.
- Lazer çıkışı toggle değildir: güncel `25 ms` kontrol aralığında `FIRE=1` geldikçe pin kesintisiz HIGH
  kalır; `FIRE=0`, paket kesilmesi veya güvenlik kilidiyle LOW olur. Ek 3 saniye sınırı yoktur.


## Eski firmware ile alınan tarihsel sonuç

- UNO R4 Minima `COM4` / `115200 8N1` üzerinde bulundu.
- V2 24 bayt CRC16, görüntü ölçüm metadatası, telemetri ve `CONTROL/HOLD` paketi
  yazılımsal olarak karşılıklı doğrulandı; gerçek kart testi bekliyor.
- Kart `ZONE_CONFIG` paketini kabul etmedi; `ACK_SEQUENCE` değişmedi ve revizyon `0` kaldı.
- Doğrudan tanılama `HOME` komutu kabul edildi fakat dikey eksen alt switch'i bulamadan
  `HOME_TIMEOUT` verdi. Homing sırasında açı `uint16` taşmasıyla 65421 gibi değerler üretti.
- Bu config ve geçici-açı problemleri güncel firmware ile giderildi. Dikey switch mekanik
  teyidi ve motor gücüyle HOME/PARK kabulü hâlâ tamamlanmalıdır.
