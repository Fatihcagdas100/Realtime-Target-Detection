from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent
MODEL_ENGINE_PATH = PROJECT_ROOT / "models" / "best.engine"
MODEL_PT_PATH = PROJECT_ROOT / "models" / "best.pt"
# Varsayilan hizli yol TensorRT'tir. ModelDetector, engine eksik/uyumsuzsa
# ayni sinif metadata'sini tasiyan PyTorch modele kontrollu olarak geri doner.
MODEL_PATH = MODEL_ENGINE_PATH
MODEL_IMAGE_SIZE = 640
MODEL_CONFIDENCE = 0.20
# Aynı fiziksel nesnenin iki farklı sınıf etiketiyle yinelenmesini bastırır.
MODEL_AGNOSTIC_NMS = True
# Ultralytics kutuları 1280x720 kamera uzayına geri ölçekler. Yarışmada gerçek
# hedeflerin bu boyutların altına inmeyeceği kabulüyle küçük parça/yalancı
# pozitifler çizim, sınıflandırma ve kontrol katmanına alınmaz. 500 px2 alan
# yaklaşık 22x22 kutudur; 10 px kısa-kenar sınırı gerçek uzun/ince hedefleri korur.
MODEL_MIN_BOX_WIDTH_PX = 10
MODEL_MIN_BOX_HEIGHT_PX = 10
MODEL_MIN_BOX_AREA_PX = 500

# Varsayılan takipçi: kamera hareketini telafi eden BoT-SORT.
TRACKER_CONFIG = PROJECT_ROOT / "configs" / "botsort.yaml"

# BoT-SORT kamera hareket telafisi korunur, ancak optical-flow tam 1280x720
# karede calistirilmaz. 4x downscale ve 180 guclu kose, saha tipi yatay/dikey
# kamera hareketini korurken CPU maliyetini belirgin bicimde dusurur.
TRACKER_GMC_DOWNSCALE = 4
TRACKER_GMC_MAX_CORNERS = 180
TRACKER_GMC_MIN_DISTANCE = 6

# Bu bilgisayardaki DirectShow sırası: 0=ArduCam, 1=laptop kamerası.
# ArduCam açılamazsa laptop kamerasına düşülür.
CAMERA_SOURCES = (
    (0, "ArduCam"),
    (1, "Laptop kamera"),
)
CAMERA_WIDTH = 1280
CAMERA_HEIGHT = 720
# DirectShow/USB kamera için düşük bant genişlikli 30 FPS isteği. Sürücü bu modu
# desteklemiyorsa OpenCV mevcut moda devam eder; gerçekleşen değer arayüzde loglanır.
CAMERA_TARGET_FPS = 30.0
CAMERA_FOURCC = "MJPG"

# Model sürecine tam kare pickle etmek yerine kullanılan sabit paylaşımlı tamponlar.
MODEL_IPC_BUFFER_COUNT = 2
MODEL_IPC_MAX_FRAME_BYTES = CAMERA_WIDTH * CAMERA_HEIGHT * 3

# Sahadaki son lazer/nisangah kalibrasyonu (22.09.2026, 1280x720: 580.5, 459.9).
# Arayuz kalibrasyonu configs/operator_settings.json'a yazar ve bu degeri ezer;
# JSON git'te tutulmadigi icin yeni kalibrasyondan sonra deger buraya da islenmeli.
# Onceki 13,5 m kalibrasyonu: 0.48826291, 0.70942721.
RETICLE_X_NORMALIZED = 0.45349583066067994
RETICLE_Y_NORMALIZED = 0.6386986301369864

# TRACK komut gecikmesini azaltir; 24 bayt x 40 Hz USB CDC icin cok dusuk yuktur.
CONTROL_INTERVAL_MS = 25
JOYSTICK_POLL_INTERVAL_MS = 10

# Ateş isteği yalnız güncel kamera/çıkarım verisi varken üretilebilir.
CAMERA_FRAME_TIMEOUT_SECONDS = 0.35
VISION_RESULT_TIMEOUT_SECONDS = 0.35
# Tek bir BoT-SORT/detection kaçağı TRACK->HOLD->TRACK dur-kalkı üretmesin.
# Eski ölçüm zamanı korunur; MCU'nun 200 ms yaş sınırı nihai güvenlik katmanıdır.
VISION_TRACK_DROPOUT_HOLD_SECONDS = 0.12

# Ayrı motor Arduino'suna XBee S2C (transparent/AT mod) üzerinden AÇ/KAPA
# komutu gönderen ikinci XBee'nin bağlı olduğu USB-seri port. XCTU'daki
# gönderici modülle aynı ayar: 9600 baud, API disabled (transparent mod).
XBEE_MOTOR_PORT = "COM7"
XBEE_MOTOR_BAUD = 9600

# Aşama-2/3 takip YTNK5 ile aynıdır: nişangâh doğrudan ham bbox merkezine
# götürülür (filtre/öngörü yok). Lazer açıkken nişan, üstteki hedefin (askı)
# son HANGER_AVERAGE_FRAMES karedeki üst-orta noktasının medyanıyla taşınır;
# kutu boyutu bir karede HANGER_SIZE_TOLERANCE'tan fazla değişirse o eksen
# o karede alınmaz (lazer parlaması).
AUTONOMOUS_HANGER_AVERAGE_FRAMES = 5
AUTONOMOUS_HANGER_SIZE_TOLERANCE = 0.30
# Otonom ateş kapısı: bbox merkezi, nişangâh etrafındaki merkez
# alanında (yarıçap = ZONE_FRACTION * kutunun kısa kenarı, 640 ölçeğinde
# MIN..MAX px) DWELL_SECONDS boyunca kalmalı; penceredeki ölçümlerin en az
# DWELL_MIN_RATIO kadarı alan içinde olmalı (tek kare sapma süreyi sıfırlamaz).
AUTONOMOUS_FIRE_DWELL_SECONDS = 0.50
AUTONOMOUS_FIRE_DWELL_MIN_RATIO = 0.80
AUTONOMOUS_FIRE_ZONE_FRACTION = 0.25
# Alt sınır MCU takip ölü bandının çıkış eşiğinden (5 px) + ölçüm gürültüsünden
# (~2 px) büyük olmalı: MCU "merkezdeyim" deyip düzeltmeyi bıraktığında
# nişangâh her zaman ateş alanının içinde kalır. 4 px iken küçük balonda MCU
# 5-6 px'te durup dashboard alan dışı saydığı için atış gecikiyordu.
AUTONOMOUS_FIRE_ZONE_MIN_PX = 7
AUTONOMOUS_FIRE_ZONE_MAX_PX = 12
# Aşama-2/3 nişan noktası balon bbox merkezinin bu kadar (kutu yüksekliği
# oranı) üstü. 0.10 = merkezden üst kenara olan mesafenin 1/5'i. Sahada
# manuel atışta balon merkezin biraz üstünden vurulunca daha rahat patladı.
# Takip, ateş alanı, lazer açıkken askı ofseti ve imha doğrulaması bu noktaya
# göredir. YTNK5 takibi ham merkezde kalır. 0.0 = eski davranış (tam merkez).
# 0.20 (2/5) sahada merkezden iyiydi ama fazla yukarıda kaldı (24.09).
AUTONOMOUS_AIM_UP_FRACTION = 0.10
# Takip edilen balon bu süreye kadar görünmezse SEARCH gönderilmez; YTNK5'teki
# gibi WAIT/HOLD ile namlu olduğu yerde durur ve aynı balonu bekler. Süre
# dolunca önce yavaş, sonra hızlı tarama başlar.
AUTONOMOUS_TRACK_LOSS_HOLD_SECONDS = 1.00
# Ölçümler arası bu süreden uzun boşlukta ateş bekleme süresi baştan başlar.
AUTONOMOUS_MAX_LOCK_SAMPLE_GAP_SECONDS = 0.25
# Geçerli kilitten sonra FIRE_REQUEST bu pencere boyunca seviye olarak yenilenir.
AUTONOMOUS_FIRE_DURATION_SECONDS = 1.50
# FIRE_REQUEST ile MCU LASER_ON geri bildirimi arasinda izin verilen azami sure.
# Geri bildirim geldikten sonra fiziksel uygulama suresi bu andan itibaren sayilir.
AUTONOMOUS_LASER_FEEDBACK_TIMEOUT_SECONDS = 0.35
# Atış bitince namlu bu süre yerinde bekler; aynı balon (kimlik/konum) bu
# sürede yeniden seçilmez. Görünmeye devam eden balon süre bitince yeniden
# hedef alınabilir; fiziksel vuruş sonucu ayrı bir karar katmanının konusudur.
AUTONOMOUS_POST_FIRE_COOLDOWN_SECONDS = 0.50
# Aşama-2'de bir hedefe en fazla bu kadar atış uygulanır. Aşama-3 aynı görünür
# düşman balonu süre sınırı olmadan yeniden hedefleyebilir. Hakkı biten hedef
# (balon veya askı kimliği) görüşten bu süre çıkıp yeniden görülene kadar
# seçilmez.
AUTONOMOUS_ATTEMPTS_PER_TARGET = 2
AUTONOMOUS_RESCAN_ABSENCE_SECONDS = 0.35
# İlk aday namluyu tek karelik yalancı pozitife sürüklemez; 3 ölçümün 2'si
# 120 ms pencere içinde uyumluysa TRACK'e geçilir. Kayıpta önce yavaş tarama
# profiliyle kısa yeniden edinim denenir.
AUTONOMOUS_ACQUIRE_REQUIRED_HITS = 2
AUTONOMOUS_ACQUIRE_MAX_SAMPLES = 3
AUTONOMOUS_ACQUIRE_WINDOW_SECONDS = 0.12
AUTONOMOUS_SLOW_REACQUIRE_SECONDS = 0.55
# Hedef sınıfı bir-iki kare kaçtığında Aşama-3 balon-owner bağı kopmasın.
AUTONOMOUS_ASSOCIATION_LATCH_SECONDS = 0.20

# Aşama hazırlık listesi: kamera görüntüsünün sol üstündeki logo düğmesi
# listeyi hemen altında kart olarak açar/kapatır; aşama başlayınca kapanır.
# Üç aşama sekmeyle gezilir; operatör maddeleri elle tikler, bütün maddeleri
# biten aşamanın sekmesi yeşile döner. Sistem durumu otomatik işaretlemez ve
# liste bitmeden de aşama başlatılabilir.
# Anahtar faz kimliğidir (1=Aşama-1, 3=Aşama-2, 4=Aşama-3); sekme sırası bu
# sözlüğün sırasıdır. Madde metni/sırası buradan değiştirilir.
CHECKLIST_LOGO_PATH = PROJECT_ROOT / "assets" / "kuskonmaz_logo.png"
STAGE_CHECKLISTS = {
    1: (
        "MCU hazır (homing ve park tamamlandı)",
        "Kamera görüntüsü ve PS5 kolu bağlı",
        "YASAKLAMA: hareket/atış yasak alanları girildi",
        "NİŞANGAH: nişangah açıldı",
        "Nişangah kalibrasyonu kontrol edildi",
        "FIRE yetkisi açıldı",
        "AŞAMAYI BAŞLAT (5 dk sayaç)",
    ),
    3: (
        "MCU hazır, YOLO modeli yüklendi",
        "Kamera görüntüsü geliyor",
        "YASAKLAMA: hareket/atış yasak alanları girildi",
        "Nişangah kalibrasyonu kontrol edildi",
        "84: SAHA 4 noktası, bekleme ve hızlar ayarlı",
        "SAHA 2. noktasına ulaşıldı",
        "FIRE yetkisi açıldı",
        "AŞAMAYI BAŞLAT",
    ),
    4: (
        "MCU hazır, YOLO modeli yüklendi",
        "Kamera görüntüsü geliyor",
        "YASAKLAMA: hareket/atış yasak alanları girildi",
        "Nişangah kalibrasyonu kontrol edildi",
        "84: SAHA 4 noktası, bekleme ve hızlar ayarlı",
        "SAHA 2. noktasına ulaşıldı",
        "FIRE yetkisi açıldı",
        "AŞAMAYI BAŞLAT",
    ),
}

# Kamera piksel başına derece (CAMERA_WIDTH genişliğinde, firmware derecesi).
# Yalnız tarama ekranında kamera görüş genişliğini çizmek için kullanılır.
# 23.09 ölçümü (xx.mp4): takipte dikey 35,0° -> 32,9° iken balon ~93 px kaydı
# (~0,023°/px); iki eksenin video izi de 640 ölçeğinde 0,044-0,05°/px ile
# uyuyor. Yatay görüş ~32°. Önceki 0,075 (110° lens tahmini) ~3 kat büyüktü.
# Mercek/kamera modu değişince ölçülmeli: bir hedefi merkeze alıp yatayı
# bilinen açı kadar çevirin; derece / piksel kayması = yeni değer.
CAMERA_DEG_PER_PX = 0.025
