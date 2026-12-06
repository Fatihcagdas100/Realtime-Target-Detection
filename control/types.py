from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional, Tuple

from vision.types import Detection


class IntentState(str, Enum):
    IDLE = "idle"
    SEARCH = "search"
    WAIT = "wait"
    TRACK = "track"
    LOCKED = "locked"


@dataclass(frozen=True)
class ControlIntent:
    state: IntentState = IntentState.IDLE
    error_x: int = 0
    error_y: int = 0
    pan_rate: float = 0.0
    fire_requested: bool = False
    target_track_id: Optional[int] = None
    target_center: Optional[Tuple[int, int]] = None
    aim_point: Optional[Tuple[int, int]] = None
    precision_tracking: bool = False
    # SEARCH komutunun hızlı genel tarama yerine geçici yavaş edinim/tarama
    # profilini istemesini sağlar. Protokole nasıl çevrileceğine arbiter karar verir.
    search_slow: bool = False
    # Otonom FIRE penceresinde motorun sabit tutulması yerine dondurulmuş owner
    # eşleşmesinden üretilen sanal balon noktasını TRACK etmesini ister.
    fire_motion_tracking: bool = False
    # False: bu intent'in hata değeri yeni bir görüntü ölçümüne dayanmıyor
    # (owner kaçağı/şüpheli ölçüm). Arbiter son taze TRACK ölçümünü yaşı
    # dürüstçe büyüyerek tekrar gönderir; MCU yeni hata işlemez ve 200 ms
    # sonra yumuşak frenler.
    measurement_fresh: bool = True


@dataclass(frozen=True)
class BalloonAssignment:
    balloon: Detection
    owner: Detection

    @property
    def is_friendly(self):
        return self.owner.is_friendly


@dataclass
class PhaseDecision:
    intent: ControlIntent = field(default_factory=ControlIntent)
    selected: Optional[Detection] = None
    assignments: List[BalloonAssignment] = field(default_factory=list)
    event: Optional[str] = None
    fire_started: bool = False
    fire_completed: bool = False
