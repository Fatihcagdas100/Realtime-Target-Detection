from pathlib import Path
import logging

import numpy as np

from app_config import (
    MODEL_AGNOSTIC_NMS,
    MODEL_CONFIDENCE,
    MODEL_ENGINE_PATH,
    MODEL_IMAGE_SIZE,
    MODEL_MIN_BOX_AREA_PX,
    MODEL_MIN_BOX_HEIGHT_PX,
    MODEL_MIN_BOX_WIDTH_PX,
    MODEL_PATH,
    MODEL_PT_PATH,
    TRACKER_CONFIG,
    TRACKER_GMC_DOWNSCALE,
    TRACKER_GMC_MAX_CORNERS,
    TRACKER_GMC_MIN_DISTANCE,
)

from .types import Detection, InferenceDiagnostics, InferenceOutput


EXPECTED_CLASSES = {
    0: "kirmizi_balistik_fuze",
    1: "kirmizi_f16",
    2: "kirmizi_iha",
    3: "kirmizi_helikopter",
    4: "camgobegi_helikopter",
    5: "camgobegi_f16",
    6: "kirmizi_balon",
}


class _GmcInsufficientPointsFilter(logging.Filter):
    """Duz sahnede her kare tekrarlanan zararsiz GMC uyarisini susturur."""

    def filter(self, record):
        return not str(record.getMessage()).startswith("not enough matching points")


class ModelDetector:
    """YOLO26m yükleme, detection ve değiştirilebilir tracking servisi."""

    def __init__(
        self,
        model_path=None,
        image_size=None,
        confidence=None,
        tracker_path=None,
    ):
        self.model_path = Path(model_path) if model_path else MODEL_PATH
        if model_path is None:
            self.model_candidates = (MODEL_ENGINE_PATH, MODEL_PT_PATH)
        elif self.model_path.suffix.lower() == ".engine":
            sibling_pt = self.model_path.with_suffix(".pt")
            self.model_candidates = (self.model_path, sibling_pt)
        else:
            self.model_candidates = (self.model_path,)
        self.tracker_path = Path(tracker_path) if tracker_path else TRACKER_CONFIG
        self.image_size = image_size or MODEL_IMAGE_SIZE
        self.confidence = confidence if confidence is not None else MODEL_CONFIDENCE
        self.model = None
        self.device = "cpu"
        self.use_half = False
        self.loaded_model_path = None
        self.backend_name = "Hazir degil"
        self.fallback_reason = None

    @property
    def is_loaded(self):
        return self.model is not None

    @property
    def tracker_name(self):
        return self.tracker_path.stem

    def load(self):
        if self.is_loaded:
            return
        if not self.tracker_path.is_file():
            raise FileNotFoundError(f"Tracker ayarı bulunamadı: {self.tracker_path}")

        import torch
        from ultralytics import YOLO
        from ultralytics.utils import LOGGER

        if not any(
            isinstance(item, _GmcInsufficientPointsFilter)
            for item in LOGGER.filters
        ):
            LOGGER.addFilter(_GmcInsufficientPointsFilter())

        self.device = 0 if torch.cuda.is_available() else "cpu"
        self.use_half = torch.cuda.is_available()
        failures = []
        available_candidates = []
        for candidate in self.model_candidates:
            candidate = Path(candidate)
            if not candidate.is_file() or candidate in available_candidates:
                continue
            available_candidates.append(candidate)
            try:
                if candidate.suffix.lower() == ".engine" and not torch.cuda.is_available():
                    raise RuntimeError("TensorRT engine icin CUDA destekli NVIDIA GPU gerekli.")
                self._load_candidate(YOLO, candidate)
                if failures:
                    self.fallback_reason = failures[-1]
                return
            except Exception as exc:
                self.model = None
                self.loaded_model_path = None
                failures.append(f"{candidate.name}: {exc}")

        if not available_candidates:
            expected = ", ".join(str(path) for path in self.model_candidates)
            raise FileNotFoundError(f"Model bulunamadi. Beklenen dosyalardan biri: {expected}")
        raise RuntimeError("Model backend'leri yuklenemedi: " + " | ".join(failures))

    def _load_candidate(self, yolo_factory, candidate):
        self.model = yolo_factory(str(candidate), task="detect")
        warmup_frame = np.zeros((self.image_size, self.image_size, 3), dtype=np.uint8)
        # Tracker ve backend kurulumu ilk otonom kareye birakilirsa yuzlerce
        # milisaniyelik acilis gecikmesi 250 ms MCU watchdog'unu tetikleyebilir.
        warmup_result = self.model.track(
            warmup_frame,
            persist=True,
            tracker=str(self.tracker_path),
            imgsz=self.image_size,
            conf=self.confidence,
            device=self.device,
            half=self.use_half,
            agnostic_nms=MODEL_AGNOSTIC_NMS,
            verbose=False,
        )[0]
        model_names = {int(key): value for key, value in warmup_result.names.items()}
        if model_names != EXPECTED_CLASSES:
            raise ValueError(
                "Model siniflari beklenen siniflarla uyusmuyor. "
                f"Beklenen: {EXPECTED_CLASSES}, gelen: {model_names}"
            )
        self.loaded_model_path = candidate
        self.backend_name = (
            "TensorRT FP16" if candidate.suffix.lower() == ".engine"
            else ("PyTorch FP16" if self.use_half else "PyTorch CPU")
        )
        self._configure_tracker_runtime()
        self.reset_tracker()

    def _configure_tracker_runtime(self):
        """BoT-SORT GMC maliyetini dusururken kamera hareket telafisini koru."""
        predictor = getattr(self.model, "predictor", None)
        for tracker in getattr(predictor, "trackers", []) or []:
            gmc = getattr(tracker, "gmc", None)
            if gmc is None or getattr(gmc, "method", None) != "sparseOptFlow":
                continue
            gmc.downscale = max(1, int(TRACKER_GMC_DOWNSCALE))
            feature_params = getattr(gmc, "feature_params", None)
            if isinstance(feature_params, dict):
                feature_params.update(
                    maxCorners=max(16, int(TRACKER_GMC_MAX_CORNERS)),
                    minDistance=max(1, int(TRACKER_GMC_MIN_DISTANCE)),
                )

    def reset_tracker(self):
        if not self.is_loaded:
            return
        predictor = getattr(self.model, "predictor", None)
        for tracker in getattr(predictor, "trackers", []) or []:
            reset = getattr(tracker, "reset", None)
            if callable(reset):
                reset()

    def predict(self, frame, track=True):
        if not self.is_loaded:
            raise RuntimeError("Model yüklenmeden çıkarım yapılamaz.")

        common_args = {
            "imgsz": self.image_size,
            "conf": self.confidence,
            "device": self.device,
            "half": self.use_half,
            "agnostic_nms": MODEL_AGNOSTIC_NMS,
            "verbose": False,
        }
        if track:
            result = self.model.track(
                frame,
                persist=True,
                tracker=str(self.tracker_path),
                **common_args,
            )[0]
        else:
            result = self.model.predict(frame, **common_args)[0]

        detections = []
        tracker_box_count = 0
        size_rejected_count = 0
        tracker_balloon_count = 0
        accepted_balloon_count = 0
        best_balloon_confidence = None
        if result.boxes is not None:
            # xyxy/id/conf/class alanlarını ayrı ayrı GPU'dan çekmek dört CUDA
            # senkronizasyonu yapar. Boxes.data tek aktarımda aynı veriyi taşır.
            box_data = result.boxes.data.detach().cpu().numpy()
            tracked = bool(result.boxes.is_track)
            tracker_box_count = len(box_data)
            for row in box_data:
                x1, y1, x2, y2 = (int(round(value)) for value in row[:4])
                if tracked:
                    track_id = int(row[4])
                    confidence = float(row[5])
                    class_id = int(row[6])
                else:
                    track_id = None
                    confidence = float(row[4])
                    class_id = int(row[5])
                if class_id == 6:
                    tracker_balloon_count += 1
                    if (
                        best_balloon_confidence is None
                        or confidence > best_balloon_confidence
                    ):
                        best_balloon_confidence = confidence
                if not self._box_is_large_enough(x1, y1, x2, y2):
                    size_rejected_count += 1
                    continue
                if class_id == 6:
                    accepted_balloon_count += 1
                detections.append(
                    Detection(
                        class_id=class_id,
                        class_name=result.names[class_id],
                        confidence=confidence,
                        box=(x1, y1, x2, y2),
                        center=((x1 + x2) // 2, (y1 + y2) // 2),
                        track_id=track_id,
                    )
                )

        return InferenceOutput(
            frame=frame,
            detections=detections,
            inference_ms=float(result.speed.get("inference", 0.0)),
            diagnostics=InferenceDiagnostics(
                tracker_box_count=tracker_box_count,
                accepted_box_count=len(detections),
                size_rejected_count=size_rejected_count,
                tracker_balloon_count=tracker_balloon_count,
                accepted_balloon_count=accepted_balloon_count,
                best_balloon_confidence=best_balloon_confidence,
            ),
        )

    @staticmethod
    def _box_is_large_enough(x1, y1, x2, y2):
        width = x2 - x1
        height = y2 - y1
        return (
            width >= MODEL_MIN_BOX_WIDTH_PX
            and height >= MODEL_MIN_BOX_HEIGHT_PX
            and width * height >= MODEL_MIN_BOX_AREA_PX
        )
