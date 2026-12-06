from dataclasses import dataclass, field
from typing import Optional, Tuple

from communication import Telemetry
from control import BalloonAssignment, ControlIntent
from vision.types import Detection, InferenceDiagnostics


@dataclass(frozen=True)
class ModelStatusSnapshot:
    """GUI'nin worker içindeki modele dokunmadan gösterdiği hazır bilgisi."""

    device_name: str
    use_half: bool
    tracker_name: str
    confidence: float
    backend_name: str = "Bilinmiyor"
    model_path: str = ""
    fallback_reason: Optional[str] = None


@dataclass(frozen=True)
class VisionSnapshot:
    """Vision worker'dan kontrol katmanına taşınan değişmez son ölçüm."""

    intent: ControlIntent = field(default_factory=ControlIntent)
    detections: Tuple[Detection, ...] = ()
    selected: Optional[Detection] = None
    assignments: Tuple[BalloonAssignment, ...] = ()
    diagnostics: InferenceDiagnostics = field(default_factory=InferenceDiagnostics)
    event: Optional[str] = None
    fire_started: bool = False
    fire_completed: bool = False
    phase: int = 0
    generation: int = 0
    measurement_sequence: int = 0
    fire_duration_deadline: float = 0.0
    fire_loss_deadline: Optional[float] = None
    captured_at: float = 0.0
    inference_finished_at: float = 0.0
    published_at: float = 0.0

    def is_fresh(self, now, timeout_seconds):
        return (
            self.captured_at > 0.0
            and now >= self.captured_at
            and now - self.captured_at <= timeout_seconds
        )


@dataclass(frozen=True)
class CameraStatusSnapshot:
    """Kamera kaynağının worker tarafından yayımlanan değişmez durum özeti."""

    available: bool = False
    source_index: Optional[int] = None
    source_name: Optional[str] = None
    width: int = 0
    height: int = 0
    fps: float = 0.0
    fourcc: str = ""
    backend_name: str = ""
    reason: Optional[str] = None


@dataclass(frozen=True)
class CameraFrameSnapshot:
    """Kamera worker'inin vision'a devrettigi zaman damgali ham kare."""

    frame: object
    captured_at: float
    sequence: int = 0


@dataclass(frozen=True)
class DisplayFrameSnapshot:
    """GUI'ye yalnız gösterim için devredilen en güncel BGR kare."""

    frame: object
    captured_at: float
    generation: int = 0


@dataclass(frozen=True)
class ControlStateSnapshot:
    """GUI/girdi katmanının kontrol worker'ına gönderdiği son operatör durumu."""

    operating: bool = False
    # Operasyon dışında REFERANS/TARAMA seçimi: Aşama-1 ile aynı manuel hareket
    # yolunu kullanir, fakat lazer istegi arbiter tarafindan daima kapatilir.
    calibration_manual: bool = False
    # stage2_* adları mevcut runtime arayüzünde korunur; Aşama-2/3 aynı SAHA
    # hazırlık, tarama ve dönüş durumunu kullanır.
    stage2_ref_preparing: bool = False
    stage2_ref_az_cdeg: int = 10500
    stage2_ref_el_cdeg: int = 3500
    # İlk balon görülene veya süre dolana kadar SEARCH yerine HOLD.
    stage2_search_wait_until: float = 0.0
    stage2_search_direction_token: int = 0
    stage2_returning_to_ref: bool = False
    stage2_waiting_at_ref: bool = False
    # SAHA asamalari ilk baslarken vision kararlarini gecici olarak bastirip MCU'nun
    phase: int = 0
    keyboard_x: int = 0
    keyboard_y: int = 0
    gamepad_x: int = 0
    gamepad_y: int = 0
    manual_precision: bool = False
    manual_fire: bool = False
    laser_authorized: bool = False
    camera_frame_at: Optional[float] = None
    vision_generation: int = 0
    created_at: float = 0.0
    valid_until: float = 0.0

    def is_fresh(self, now):
        return (
            self.created_at > 0.0
            and now >= self.created_at
            and now <= self.valid_until
        )


@dataclass(frozen=True)
class LinkSnapshot:
    """Kontrol worker'ından GUI'ye taşınan değişmez bağlantı özeti."""

    mode: str = "disconnected"
    mode_label: str = "MCU: BAĞLI DEĞİL"
    session_state: str = "idle"
    can_start_operation: bool = False
    park_complete: bool = False
    telemetry: Optional[Telemetry] = None
    telemetry_at: Optional[float] = None
    # MCU'nun onayladığı son tarama ayarı (communication.SearchSettings) ve
    # kullanıcıya gösterilecek durum metni.
    search_active: Optional[object] = None
    search_status: str = ""
    captured_at: float = 0.0
