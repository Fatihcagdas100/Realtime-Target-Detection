from dataclasses import dataclass, field
from typing import List, Optional, Tuple

import numpy as np


@dataclass(frozen=True)
class Detection:
    class_id: int
    class_name: str
    confidence: float
    box: Tuple[int, int, int, int]
    center: Tuple[int, int]
    track_id: Optional[int] = None

    @property
    def width(self):
        return max(1, self.box[2] - self.box[0])

    @property
    def height(self):
        return max(1, self.box[3] - self.box[1])

    @property
    def is_balloon(self):
        return self.class_id == 6

    @property
    def is_friendly(self):
        return self.class_id in (4, 5)

    @property
    def is_hostile(self):
        return self.class_id in (0, 1, 2, 3)


@dataclass(frozen=True)
class InferenceDiagnostics:
    """Tek inference icin hafif, loglanabilir detection zinciri ozeti."""

    tracker_box_count: int = 0
    accepted_box_count: int = 0
    size_rejected_count: int = 0
    tracker_balloon_count: int = 0
    accepted_balloon_count: int = 0
    best_balloon_confidence: Optional[float] = None


@dataclass
class InferenceOutput:
    frame: np.ndarray
    detections: List[Detection]
    inference_ms: float
    diagnostics: InferenceDiagnostics = field(default_factory=InferenceDiagnostics)
