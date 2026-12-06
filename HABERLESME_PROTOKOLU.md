# HAVTEK C2 PC–MCU Haberleşme Protokolü

Bu belge PC arayüzü ile Arduino UNO R4 Minima firmware'i arasındaki otoritatif
protokol sözleşmesidir. Protokol sürümü `2` ve her paket tam `24` bayttır.

## 1. Fiziksel bağlantı ve zamanlama

- USB CDC seri bağlantı: `115200 baud`, `8N1`
- PC kontrol gönderimi: en çok `40 Hz` (`25 ms`); her yeni YOLO sonucundan sonra
  periyot dolmuşsa taze TRACK komutu render beklenmeden gönderilir
- MCU telemetri gönderimi: önerilen `20 Hz`, en az `10 Hz`
- MCU kontrol watchdog: `250 ms`
- Watchdog sonucunda lazer kapanır, yeni hareket üretilmez ve konum korunur.
- Paket kaybında otomatik park yapılmaz. Park yalnız açık `PARK` komutuyla başlar.
- Çok baytlı bütün alanlar big-endian kodlanır.
- C/C++ struct belleği doğrudan hatta yazılmaz; alanlar byte dizisine açıkça yazılır.

## 2. Ortak 24 baytlık çerçeve

| Ofset | Alan | Tür | Açıklama |
|---:|---|---|---|
| 0–1 | `MAGIC` | 2 byte | Sabit `A5 5A` |
| 2 | `VERSION` | `uint8` | `0x02` |
| 3 | `MESSAGE_TYPE` | `uint8` | Mesaj türü |
| 4–5 | `SEQUENCE` | `uint16` | Gönderenin sıra numarası |
| 6–21 | `PAYLOAD` | 16 byte | Mesaja özel içerik |
| 22–23 | `CRC16` | `uint16` | CRC sonucu |

CRC parametreleri:

- Varyant: `CRC-16/CCITT-FALSE`
- Polynomial: `0x1021`
- Init: `0xFFFF`
- RefIn/RefOut: `false`
- XorOut: `0x0000`
- Check: `"123456789" -> 0x29B1`
- CRC, ofset `0–21` dahil bütün gövde üzerinden hesaplanır.
- CRC sonucu ofset `22–23` içinde big-endian gönderilir.

`SEQUENCE` her gönderilen pakette bir artar ve `0xFFFF -> 0x0000` taşmasına izin
verilir. Sıra numarası tanılama ve ACK içindir; geçerli, idempotent bir komut
yalnız sıra numarası daha küçük diye reddedilmez. Böylece PC yeniden başladığında
sıra numarasının sıfırlanması sistemi kilitlemez.

## 3. Mesaj türleri

| Değer | İsim | Yön |
|---:|---|---|
| `0x01` | `CONTROL` | PC → MCU |
| `0x02` | `ZONE_CONFIG` | PC → MCU |
| `0x03` | `CONFIG_COMMIT` | PC → MCU |
| `0x04` | `SEARCH_CONFIG` | PC → MCU |
| `0x80` | `TELEMETRY` | MCU → PC |
| `0x81` | `ACK` | MCU → PC |

Bilinmeyen sürüm veya mesaj türü uygulanmaz. CRC'si bozuk paket sessizce atılır;
güvenilir bir sıra numarası olmadığı için bu pakete ACK üretilmez.

## 4. CONTROL (`0x01`)

| Payload | Alan | Tür |
|---:|---|---|
| 0 | `COMMAND` | `uint8` |
| 1 | `FLAGS` | `uint8` |
| 2–5 | `TARGET_ID` | `uint32` |
| 6–7 | `CMD_X` | `int16` |
| 8–9 | `CMD_Y` | `int16` |
| 10–11 | `CONFIG_REVISION` | `uint16` |
| 12–13 | `VISION_SEQ` | `uint16` |
| 14–15 | `MEASUREMENT_AGE_MS` | `uint16` |

Komutlar:

| Değer | Komut | X/Y anlamı |
|---:|---|---|
| `0x00` | `HOLD` | Sıfır; hareketi durdur, konumu koru |
| `0x01` | `HOME` | Sıfır; limitleri bul, sonra otomatik park et |
| `0x02` | `PARK` | Sıfır; MCU'daki `135°/35°` saha referansına git |
| `0x03` | `MANUAL_RATE` | Yön komutu; PC `-1000/0/+1000` gönderir |
| `0x04` | `SEARCH` | Sıfır; MCU parametrik yatay tarama uygular |
| `0x05` | `TRACK` | 640 letterbox kontrol uzayında signed piksel hatası |
| `0x06` | `GOTO_SCAN_REF` | Sıfır; taramayı başlatmadan kayıtlı sol REF/dikey açıya git |

`FLAGS`:

| Bit | İsim |
|---:|---|
| 0 | `FIRE_REQUEST` |
| 1 | `TARGET_VALID` |
| 2 | `AZ_ENABLE` |
| 3 | `EL_ENABLE` |
| 4 | `PRECISION_TRACK` |
| 5 | `MANUAL_PRECISION` |
| 6 | `SEARCH_SLOW` |
| 7 | Ayrılmış, sıfır |

- Geçersiz hedef kimliği `0xFFFFFFFF` değeridir.
- `TARGET_ID`, seçilen fiziksel hedefin kontrol oturumu kimliğidir ve yalnız `TRACK`
  için geçerlidir. BoT-SORT aynı sınıftaki yakın hedefi yeniden edindiğinde ekranda
  gösterilen tracker ID değişebilir; kontrol kimliği gerçek hedef değişene kadar sabit
  tutularak MCU'nun gereksiz dur/kalk yapması engellenir.
- `FIRE_REQUEST`, yalnız `MANUAL_RATE` ve `TRACK` paketlerinde kabul edilir.
- `HOLD`, `HOME`, `PARK`, `SEARCH` ve `GOTO_SCAN_REF` lazeri koşulsuz kapatır.
- Aşama-1'de Üçgen `FIRE_REQUEST=1` durumunu kurar; X bu durumu sıfırlar.
- PC yalnız güncel kamera karesi varken manuel `FIRE_REQUEST=1` üretir. Kamera
  kesilir/bayatlarsa kurulu istek silinir ve kamera dönünce otomatik kurulmaz.
- Yetenek-5 sırasında `FIRE_REQUEST` daima sıfırdır.
- `PRECISION_TRACK` yalnız `TRACK` komutunda geçerlidir. Ham bbox merkezi
  nişangâha `10 px` yaklaştığında PC bu biti `1` yapar, `16 px` dışına çıkınca
  bırakır; MCU sürekli hız denetiminin üst hızını düşürür.
- `MANUAL_PRECISION` yalnız `MANUAL_RATE` komutunda geçerlidir. L2 basılıyken `1` olur.
  Stick büyüklüğü hız ölçeği değildir: dead-zone dışında normal kip sabit, L2 kipi
  ayrı ve çok daha düşük sabit hız kullanır.
- `SEARCH_SLOW` yalnız `SEARCH` komutunda geçerlidir. Bit sıfırken MCU yatayda
  `10°/sn` hızlı genel tarama, bit birken `7°/sn` aday edinme/yeniden edinme profili
  uygular. Profil değişimi mevcut tarama yönünü veya sınır hedefini sıfırlamaz.
- MCU bütün lazer interlock'larını ayrıca uygular; PC isteği tek başına ateş izni değildir.
- `MANUAL_RATE`, `SEARCH`, `TRACK` ve `GOTO_SCAN_REF` için paket revizyonu aktif MCU konfigürasyonuyla
  eşleşmelidir. `HOLD`, `HOME` ve `PARK` kurtarma amacıyla revizyondan bağımsızdır.

### 4.1 Lazer seviye ve lease davranışı

`FIRE_REQUEST` bir darbe veya toggle komutu değildir; idempotent, istenen çıkış
seviyesidir. Aynı `FIRE_REQUEST=1` paketinin tekrar alınması lazeri kapatıp açmaz ve
yeni bir atış olayı üretmez.

Manuel kullanım akışı (operatör set/reset, hat üzerinde seviye kontrolü):

```text
Üçgen basıldı → PC ateş durumunu kurar; sonraki MANUAL_RATE paketinde FIRE_REQUEST=1
Tuş bırakıldı → PC her kontrol paketinde 1'i yeniler; lazer paketler arasında HIGH kalır
X basıldı     → PC durumu sıfırlar; öncelikli FIRE_REQUEST=0 paketiyle lazer LOW olur
```

MCU çıkışı yalnız aşağıdaki şartların tamamı sürerken `HIGH` tutar:

- Son geçerli komut `MANUAL_RATE` veya `TRACK` türündedir.
- Son komutta `FIRE_REQUEST=1` vardır.
- Komutun lazer lease süresi dolmamıştır.
- Homing, park, limit, yasak alan, config, fault ve fiziksel interlock şartları uygundur.

Önerilen lazer lease süresi `150 ms`'dir. Her geçerli `FIRE_REQUEST=1` kontrol paketi
bu süreyi yeniler. `40 Hz` gönderimde bu altı paket aralığıdır. Lease dolarsa genel
`250 ms` haberleşme watchdog'u beklenmeden lazer kapanır. Lease yalnız lazeri
etkiler; motor watchdog davranışını değiştirmez.

PC, X/KAPAT kenarında periyodik `25 ms` zamanlayıcıyı beklemeden öncelikli bir
`FIRE_REQUEST=0` paketi üretir. Normal durumda kapatma gecikmesi joystick poll ve
seri aktarım süresi kadardır; kayıp halinde `150 ms` lease güvenli kapanmayı sağlar.
PC tarafında eski `FIRE_REQUEST=1` komutları kuyrukta biriktirilmez; yalnız en güncel
kontrol durumu gönderilir.

Mevcut firmware azami kesintisiz ateş süresi uygulamaz. Üçgen ile kurulan istek;
X/KAPAT, `HOLD/PARK`, aşama sonu, limit/yasak/fault kilidi veya `150 ms` paket lease
kesilene kadar sürer. Süre sınırı ileride eklenecekse hem firmware güvenlik sabiti
hem de saha test planı birlikte güncellenmelidir.

Otonom aşamalarda ilk `200 ms` geçerli kilitten sonra PC `1,5 saniyelik` ateş
penceresi başlatır. Pencere bitince PC `FIRE_REQUEST=0` üretip normal balon
aramasına döner. Ateşlenen kontrol kimliği o aşama boyunca tamamlanmış kabul edilir
ve otomatik olarak yeniden ateşlenmez; bunun için aktif pencere sırasında MCU'dan
en az bir güncel `LASER_ON` telemetrisi alınmış olmalıdır. Lazer firmware interlock'u
tarafından reddedilmişse hedef tamamlanmış sayılmaz. BoT-SORT ID yenilemesi tek
başına pencereyi sonlandırmaz.

Global arayüz FIRE yetkisi kapalıyken bu pencere hedef FSM'inde başlatılmaz ve hedef
tamamlanmış sayılmaz. Yetki pencere sırasında kapatılırsa atış durumu iptal edilir;
yeniden açıldığında merkez kilidi `200 ms` boyunca baştan doğrulanır.

Aşama-2'de hedef seçimi doğrudan balonlardan yapılır; üst hedef eşleştirmesi ateş
sırasındaki hareket telafisi için kullanılır. Aşama-3'te eşleştirme aynı zamanda
dost/düşman kararının zorunlu girdisidir. Her hedef ve balon en fazla bir eşleşmede
yer alabilir; eşleşme atış başlayınca dondurulur.

Bbox merkezi `200 ms` katı kilitle doğrulandıktan sonra, eşleşmiş owner varsa PC
`TRACK+FIRE_REQUEST` üretir. Ateş başlangıcındaki balon noktası `B0`, owner merkezi
`O0`, güncel owner merkezi `Ot` olmak üzere nişan noktası `B0 + (Ot - O0)` olur.
Owner ilk `120 ms` kaybolursa son sanal nokta `TRACK+FIRE` ile korunur; daha uzun
kayıpta PC `MANUAL_RATE(0,0)+FIRE_REQUEST` güvenli fallback'ine geçer. Başka owner
ID'sine atlanmaz; owner aynı pencerede geri dönse bile hareket takibi yeniden açılmaz.
Her iki durumda da toplam pencere `1,5 saniyedir`.

Bayat kamera/çıkarım, bağlantı kaybı, yasak alan, limit/fault, aşama sonu ve
operatör durdurması her durumda bu süreleri beklemeden lazer isteğini kapatır.

### 4.2 TRACK koordinatı

Hata, seçilen bbox'ın ham merkezinden 640 YOLO letterbox ölçeğine çevrilir.
`reticle_x/y`, operatörün kamera üzerinde üç tıklamayla kalibre ettiği ve kalıcı
saklanan çalışma-zamanı nişangah koordinatıdır:

```text
scale = 640 / max(frame_width, frame_height)
reticle_x = frame_width  * RETICLE_X_NORMALIZED
reticle_y = frame_height * RETICLE_Y_NORMALIZED
CMD_X = round((target_x - reticle_x) * scale)
CMD_Y = round((reticle_y - target_y) * scale)
```

Pozitif X sağ, pozitif Y yukarıdır. `1280×720` kamera için ölçek `0.5` olur;
X aralığı yaklaşık `-320…+320`, Y aralığı `-180…+180` olur. Dikey letterbox
padding hata hesabını değiştirmez. Bu tanım, görüntünün her eksenini bağımsız
olarak `-320…+320` aralığına germek değildir.

PC normal edinim/takipte uzamsal filtre veya gelecek-konum tahmini uygulamaz; her
güncel çıkarımda bbox merkezini doğrudan gönderir. MCU yalnız yeni `VISION_SEQ`
taşıyan ardışık ham hata örneklerinden filtreli türev çıkarır; P, sınırlı I hız
hafızası ve D sönümlemesiyle sürekli hız denetimi uygular. Böylece komut noktası her
zaman kutunun gerçek merkezi kalır.

`MANUAL_RATE` ve `TRACK`, paket başına konum/adım komutu değildir. MCU son istenen hızı
paketler arasında `runSpeed()` ile kesintisiz uygular; hızlanma ve frenleme ana döngüde
ivme sınırlarıyla güncellenir. `250 ms` watchdog veya `HOLD` hız kipini anında keser.

PC, arayüzdeki `LOCKED` durumu için `5 px` giriş ve `10 px` çıkış histerezisi
uygular; fakat ateş zamanlayıcısı her ölçümde katı olarak gerçek hatanın `≤5 px`
olmasını ister. MCU motor duruşunu ayrı olarak `3 px` giriş ve `5 px` çıkış
histerezisiyle belirler. Böylece görsel durum kararlı kalırken merkezden kayan hedefe
eski kilit bilgisiyle ateş edilmez.

Aşama-2/3 ateş isteği için merkez kilidi en az `200 ms` kesintisiz korunmalıdır.
Kilit kaybı, hedef/ID değişimi, `120 ms`'den uzun ölçüm aralığı veya kamera/çıkarım
kesintisi onay süresini sıfırlar. Son geçerli çıkarım `350 ms` içinde yenilenmezse PC
eski `TRACK/FIRE_REQUEST` yerine `HOLD/FIRE_REQUEST=0` gönderir. MCU ayrıca
`MEASUREMENT_AGE_MS > 200` olduğunda eski bbox yönünde ilerlemeyi sürdürmez ve takip
hızını ivme sınırlı biçimde sıfıra indirir.

### 4.3 Görüntü ölçümü kimliği ve zamanı

- `VISION_SEQ`, yalnız yeni ve kabul edilmiş bir görüntü işleme sonucu üretildiğinde bir
  artar; `0xFFFF → 0x0000` taşmasına izin verilir.
- 40 Hz kontrol heartbeat'i aynı bbox sonucunu tekrar gönderirse `VISION_SEQ` değişmez.
  Böylece MCU aynı ölçümü ikinci kez türev örneği kabul etmez.
- `MEASUREMENT_AGE_MS`, kamera karesinin yakalandığı andan CONTROL paketinin üretildiği
  ana kadar geçen süredir. Her heartbeat'te güncellenir ve `0…65535 ms` aralığındadır.
- MCU gerçek örnek zamanını yerel olarak yaklaşık `millis() - MEASUREMENT_AGE_MS`
  şeklinde kurar. PC ve MCU saatlerinin mutlak olarak eşit olması gerekmez; ardışık zaman
  farkları kullanılır.
- `TRACK` dışındaki bütün CONTROL komutlarında iki alan da sıfır olmak zorundadır.

## 5. ZONE_CONFIG (`0x02`)

Her tür için dört slot, toplam sekiz yasak bölge vardır.

| Payload | Alan | Tür |
|---:|---|---|
| 0 | `ZONE_TYPE` | `1=hareket`, `2=ateş` |
| 1 | `ZONE_INDEX` | `0…3` |
| 2 | `FLAGS` | Bit 0: `ENABLED` |
| 3 | `RESERVED` | Sıfır |
| 4–5 | `CONFIG_REVISION` | `uint16` |
| 6–7 | `AZ_MIN_CDEG` | `uint16`, derece × 100 |
| 8–9 | `AZ_MAX_CDEG` | `uint16`, derece × 100 |
| 10–11 | `EL_MIN_CDEG` | `uint16`, derece × 100 |
| 12–13 | `EL_MAX_CDEG` | `uint16`, derece × 100 |
| 14–15 | `RESERVED` | Sıfır |

Kurallar:

- Azimut `0…27000`, yükseliş `0…9000` aralığındadır.
- Minimum değer maksimumdan büyük olamaz; wrap-around yoktur.
- Sınırlar dahildir. Sınır üzerindeki konum yasak bölge içindedir.
- Mantıksal namlu referansı `135°` kadranın yukarısıdır; `13300…13700` koridoruyla
  kesişen etkin hareket veya ateş slotu hem PC hem MCU tarafından reddedilir.
- Korumalı koridoru kapatacak bir seçim arka taraftan tamamlayıcı iki aralığa bölünür.
  Örnek: `100°→200°`, `[0°,100°]` ve `[200°,270°]` slotları olarak gönderilir.
- Kullanılmayan slotlar da `ENABLED=0` olarak gönderilir; eski slot bırakılmaz.
- Paket önce staging tabloya yazılır ve `ACK/STAGED` döner; hemen aktif olmaz.

## 6. CONFIG_COMMIT (`0x03`)

| Payload | Alan | Tür |
|---:|---|---|
| 0 | `MOVEMENT_SLOT_COUNT` | `4` |
| 1 | `FIRE_SLOT_COUNT` | `4` |
| 2–3 | `CONFIG_REVISION` | `uint16` |
| 4–5 | `RECORD_MASK` | Bu sürüm için `0x00FF` |
| 6–15 | `RESERVED` | Sıfır |

MCU sekiz kaydın tamamı aynı revizyonla alınmadan commit'i kabul etmez. Bütün
alanları doğrular, staging tabloyu atomik olarak aktifleştirir ve `ACK/COMMITTED`
döner. Konfigürasyon yalnız RAM'dedir; MCU yeniden başladığında revizyon sıfır ve
`CONFIG_VALID=0` olur. PC her bağlantıda sekiz kaydı yeniden yollar.

Konfigürasyon yükleme ve değiştirme yalnız `HOLD/READY` sırasında, lazer kapalıyken
yapılır. Park konumu bir hareket yasağının içine düşüyorsa commit reddedilir.

### 6.1 SEARCH_CONFIG (`0x04`)

Otonom taramanın yatay aralığı, hızlı taramanın dikey açısı ve iki tarama hızı.
Arayüzdeki "Y" (tarama) ekranından gelir; PC her ayar akışında sekiz
`ZONE_CONFIG`'den sonra, `CONFIG_COMMIT`'ten önce gönderir.

| Payload | Alan | Tür |
|---:|---|---|
| 0–1 | `CONFIG_REVISION` | O akışın revizyonu (ACK'te geri döner) |
| 2–3 | `AZ_MIN_CDEG` | `uint16`, 0–27000 |
| 4–5 | `AZ_MAX_CDEG` | `uint16`, `AZ_MIN`'den büyük |
| 6–7 | `EL_CDEG` | Hızlı taramada dikey açı, 0–9000 |
| 8–9 | `FAST_CDEG_S` | Hızlı tarama, 300–3000 (3–30 °/s) |
| 10–11 | `SLOW_CDEG_S` | Aday (yavaş) tarama, 300..`FAST` |
| 12–15 | `RESERVED` | Sıfır |

- Aralık en az 10° olmalıdır. Hatalı değer `ACK/REJECTED`, `DETAIL=COMMAND_RANGE` döner.
- Kabul edilen değer hemen uygulanır ve `ACK/OK` döner. Değer RAM'dedir; MCU
  yeniden başlayınca `config.h` varsayılanına (105–165°, 35°, 13 / 7,5 °/s) döner.
- Yalnız `ZONE_CONFIG` ile aynı güvenli durumlarda (WAIT_HOME/READY/HOLDING,
  lazer kapalı) kabul edilir.
- Oturumu durdurmaz: red ya da yanıtsızlık (bu mesajı tanımayan eski firmware,
  3 deneme) arayüzde uyarı olarak görünür; MCU önceki/varsayılan taramayla sürer.

## 7. TELEMETRY (`0x80`)

| Payload | Alan | Tür |
|---:|---|---|
| 0 | `STATUS` | `uint8` |
| 1 | `FAULT_CODE` | `uint8` |
| 2–3 | `STATUS_FLAGS` | `uint16` |
| 4–5 | `ACK_SEQUENCE` | Son geçerli PC paketi |
| 6–7 | `AZIMUTH_CDEG` | Hesaplanan açı × 100 |
| 8–9 | `ELEVATION_CDEG` | Hesaplanan açı × 100 |
| 10–11 | `CONFIG_REVISION` | Aktif revizyon |
| 12–15 | `ACTIVE_TARGET_ID` | `uint32` |

Referans bulunmadan açı alanı `0xFFFF`, hedef yokken target ID `0xFFFFFFFF` olur.
Pan açık çevrim olduğu için açı, homing sonrası adım sayımından hesaplanır; ölçülmüş
encoder açısı olarak yorumlanmaz.

Durumlar:

| Değer | Durum |
|---:|---|
| `0x00` | `BOOT` |
| `0x01` | `WAIT_HOME` |
| `0x02` | `HOMING` |
| `0x03` | `PARKING` |
| `0x04` | `READY` |
| `0x05` | `HOLDING` |
| `0x06` | `MANUAL` |
| `0x07` | `SEARCHING` |
| `0x08` | `TRACKING` |
| `0x09` | `REF_POSITIONING` |
| `0xFF` | `FAULT` |

`STATUS_FLAGS` bitleri:

| Bit | İsim | Bit | İsim |
|---:|---|---:|---|
| 0 | `AZ_HOMED` | 8 | `CONFIG_VALID` |
| 1 | `EL_HOMED` | 9 | `WATCHDOG_ACTIVE` |
| 2 | `PARKED` | 10 | `COMMAND_REJECTED` |
| 3 | `POSITION_REACHED` | 11 | `MANUAL_ACTIVE` |
| 4 | `AZ_MIN_ACTIVE` | 12 | `SEARCH_ACTIVE` |
| 5 | `AZ_MAX_ACTIVE` | 13 | `TRACK_ACTIVE` |
| 6 | `EL_MIN_ACTIVE` | 14 | `FAULT_PRESENT` |
| 7 | `LASER_ON` | 15 | Ayrılmış |

Başlangıç fault kodları: `NONE`, `BAD_VERSION`, `BAD_MESSAGE_TYPE`, `BAD_PAYLOAD`,
`CONFIG_MISMATCH`, `NOT_HOMED`, `HOME_TIMEOUT`, `AZ_MIN_STUCK`, `AZ_MAX_STUCK`,
`EL_MIN_STUCK`, `LIMIT_CONFLICT`, `WATCHDOG`, `FORBIDDEN_MOTION`,
`FORBIDDEN_FIRE`, `COMMAND_RANGE`, `INTERNAL`, `EL_HOME_NO_STEP`,
`AZ_HOME_NO_STEP`, `EL_HOME_TRAVEL`, `AZ_HOME_TRAVEL`.

Son dört kod 24 baytlık çerçeveyi değiştirmeden homing teşhisini ayrıştırır:
`*_NO_STEP`, MCU yazılım konumunun 1,5 saniye boyunca hiç ilerlemediğini;
`*_TRAVEL`, ilgili switch görülmeden güvenli arama mesafesinin tükendiğini bildirir.

## 8. ACK (`0x81`)

| Payload | Alan | Tür |
|---:|---|---|
| 0 | `ACKED_MESSAGE_TYPE` | `uint8` |
| 1 | `RESULT` | `0=OK`, `1=STAGED`, `2=COMMITTED`, `0x80=REJECTED` |
| 2–3 | `ACKED_SEQUENCE` | `uint16` |
| 4–5 | `CONFIG_REVISION` | `uint16` |
| 6–7 | `DETAIL_CODE` | `uint16` |
| 8–15 | `RESERVED` | Sıfır |

Periyodik kontrol komutlarının ACK'i telemetrideki `ACK_SEQUENCE` ile taşınır.
`ZONE_CONFIG` ve `CONFIG_COMMIT` için açık ACK zorunludur. Masaüstü uygulaması,
ileride firmware aynı kabulü güncel `ACK_SEQUENCE` ile bildirirse telemetri-ACK'yi
de anlayabilir; mevcut fiziksel kartın bu iki mesajı henüz kabul etmediği testte
görülmüştür. Oturum sıra numarası belirsiz başlangıç değeriyle çakışmaması için
`1`'den başlar.

## 9. Güvenli durum akışları

Başlangıç:

```text
Seri bağlan → HOLD/FIRE=0 → sekiz ZONE_CONFIG → SEARCH_CONFIG → CONFIG_COMMIT
→ HOME → HOMING → otomatik PARKING → READY+PARKED
→ arayüz aşamalarını etkinleştir
```

Aşama sonu:

```text
FIRE=0 → PARK komutunu tekrarla → READY+PARKED telemetrisi
→ HOLD ile bekle
```

Hedef yok:

```text
SEARCH hızlı 10°/sn → ilk adayda SEARCH_SLOW 7°/sn
→ 120 ms içinde 2/3 doğrulama → TRACK
→ kısa hedef kaybında 120 ms son TRACK + 550 ms yavaş yeniden edinim
→ bulunamazsa hızlı SEARCH
```

Bağlantı kaybı:

```text
250 ms geçerli CONTROL yok → lazer kapalı → motor hedefi iptal
→ konumu koru → WATCHDOG_ACTIVE/FAULT telemetrisi
```

`HOME` sırasında da kontrol heartbeat'i gerekir. Switch bulunamazsa timeout veya
maksimum adım sınırında motor durur, lazer kapalı kalır ve fault latched olur.

## 10. Ortak test vektörleri

Vektör 1 — `CONTROL/HOLD`, sequence `1`, config revision `1`:

```text
A5 5A 02 01 00 01 00 00 FF FF FF FF 00 00 00 00 00 01 00 00 00 00 46 4C
CRC = 0x464C
```

Vektör 2 — `CONTROL/TRACK`, sequence `0x1234`, `FIRE/TARGET/AZ/EL` flag'leri açık,
target `0x01020304`, X `+15`, Y `-8`, revision `42`, vision sequence `0x3344`,
measurement age `85 ms`:

```text
A5 5A 02 01 12 34 05 0F 01 02 03 04 00 0F FF F8 00 2A 33 44 00 55 E2 3C
CRC = 0xE23C
```

Vektör 3 — `CONTROL/SEARCH_SLOW`, sequence `0x0013`, `AZ_ENABLE` ve
`SEARCH_SLOW` açık, config revision `1`:

```text
A5 5A 02 01 00 13 04 44 FF FF FF FF 00 00 00 00 00 01 00 00 00 00 48 E0
CRC = 0x48E0
```

Her iki taraf ayrıca standart `123456789 -> 0x29B1` CRC kontrolünü geçmelidir.
`SEARCH_SLOW` bit 6 aynı V2 çerçevesine sonradan eklendiği için yeni dashboard
eski firmware ile birlikte kullanılmamalıdır: eski parser bu biti reddeder ve
watchdog heartbeat'i tazelenmez. Dashboard ve ana firmware sahada birlikte
güncellenmelidir.

## 11. V2 dışı konular

- Tarama hızı, PID kazançları, homing timeout ve lazer azami açık kalma süresi
  firmware güvenlik parametresidir; V2'de PC tarafından değiştirilemez.
- Yeni parametre mesajları ancak protokol sürümü değiştirilmeden geriye uyumlu bir
  mesaj türü ayrılarak eklenir.
- Azimut maksimum switch pinini gömülü ekip/donanımcı kesinleştirecektir.
- Gerçek lazer ve motor testleri fiziksel güvenlik kontrolleri tamamlanmadan yapılmaz.
