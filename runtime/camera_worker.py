import time

import cv2
from PyQt5.QtCore import QTimer, Qt, pyqtSignal, pyqtSlot

from app_config import (
    CAMERA_FOURCC,
    CAMERA_HEIGHT,
    CAMERA_SOURCES,
    CAMERA_TARGET_FPS,
    CAMERA_WIDTH,
)

from .lifecycle import WorkerLifecycle
from .snapshots import CameraFrameSnapshot, CameraStatusSnapshot


class CameraCaptureWorker(WorkerLifecycle):
    """VideoCapture'in tek sahibi; bloklayan okumayi vision'dan ayirir."""

    camera_status = pyqtSignal(object)
    frame_captured = pyqtSignal(object)

    def __init__(
        self,
        capture_factory=None,
        camera_sources=None,
        camera_width=CAMERA_WIDTH,
        camera_height=CAMERA_HEIGHT,
        camera_target_fps=CAMERA_TARGET_FPS,
        camera_fourcc=CAMERA_FOURCC,
        camera_retry_seconds=2.0,
        capture_interval_ms=0,
        black_frame_retry_count=15,
        parent=None,
    ):
        super().__init__(parent)
        self._capture_factory = capture_factory or cv2.VideoCapture
        self._camera_sources = tuple(camera_sources or CAMERA_SOURCES)
        self._camera_width = int(camera_width)
        self._camera_height = int(camera_height)
        self._camera_target_fps = float(camera_target_fps)
        self._camera_fourcc = str(camera_fourcc)
        self._camera_retry_seconds = float(camera_retry_seconds)
        self._capture_interval_ms = max(0, int(capture_interval_ms))
        self._black_frame_retry_count = max(1, int(black_frame_retry_count))
        self._capture = None
        self._capture_enabled = False
        self._frame_timer = None
        self._delivery_pending = False
        self._pending_sequence = None
        self._latest_snapshot = None
        self._frame_sequence = 0
        self._black_frame_streak = 0

    @pyqtSlot()
    def start(self):
        if self._active:
            return
        super().start()
        self._frame_timer = QTimer(self)
        self._frame_timer.setTimerType(Qt.PreciseTimer)
        # Sifir aralikli timer'i bloklayan camera.read() fiziksel kamera hizinda
        # tempolar. Her read arasinda queued stop/ack olaylari islenebilir.
        self._frame_timer.setInterval(self._capture_interval_ms)
        self._frame_timer.timeout.connect(self._capture_once)

    @pyqtSlot()
    def initialize_camera(self):
        if not self._active:
            return
        try:
            if self._open_camera():
                self._capture_once()
        except Exception:
            self._release_camera()
            self.camera_status.emit(
                CameraStatusSnapshot(available=False, reason="not_found")
            )

    @pyqtSlot(bool)
    def set_capture_enabled(self, enabled):
        self._capture_enabled = bool(enabled)
        if self._frame_timer is None:
            return
        if self._capture_enabled:
            try:
                if self._capture is None:
                    self._open_camera()
            except Exception:
                self._release_camera()
                self.camera_status.emit(
                    CameraStatusSnapshot(available=False, reason="not_found")
                )
            self._frame_timer.setInterval(
                self._capture_interval_ms
                if self._capture is not None
                else self._retry_interval_ms
            )
            if not self._frame_timer.isActive():
                self._frame_timer.start()
        else:
            self._frame_timer.stop()
            # DirectShow/UVC akisini okunmadan acik birakmak bazi kameralari
            # homing boyunca kilitleyebiliyor. Yeniden etkinlestirmede temiz bir
            # VideoCapture acilabilmesi icin cihazi burada gercekten serbest birak.
            self._release_camera()
            self._reset_delivery()

    @pyqtSlot(int)
    def acknowledge_frame(self, sequence):
        if self._pending_sequence != int(sequence):
            return
        self._delivery_pending = False
        self._pending_sequence = None
        if self._latest_snapshot is not None:
            snapshot = self._latest_snapshot
            self._latest_snapshot = None
            self._publish(snapshot)

    @property
    def _retry_interval_ms(self):
        return max(100, round(self._camera_retry_seconds * 1000.0))

    def _capture_once(self):
        if not self._active:
            return
        if self._capture is None:
            if not self._open_camera():
                if self._frame_timer is not None:
                    self._frame_timer.setInterval(self._retry_interval_ms)
                return
            if self._frame_timer is not None:
                self._frame_timer.setInterval(self._capture_interval_ms)

        try:
            ok, frame = self._capture.read()
        except Exception:
            ok, frame = False, None
        if not ok:
            self._mark_signal_lost()
            return

        if self._is_effectively_black(frame):
            self._black_frame_streak += 1
            if self._black_frame_streak >= self._black_frame_retry_count:
                self._mark_signal_lost()
            return
        self._black_frame_streak = 0

        self._frame_sequence = (self._frame_sequence + 1) & 0x7FFFFFFF
        snapshot = CameraFrameSnapshot(
            frame=frame,
            captured_at=time.monotonic(),
            sequence=self._frame_sequence,
        )
        if self._delivery_pending:
            self._latest_snapshot = snapshot
        else:
            self._publish(snapshot)

    def _publish(self, snapshot):
        self._delivery_pending = True
        self._pending_sequence = int(snapshot.sequence)
        self.frame_captured.emit(snapshot)

    def _reset_delivery(self):
        self._latest_snapshot = None
        self._delivery_pending = False
        self._pending_sequence = None

    def _open_camera(self):
        self._release_camera()
        capture = None
        selected_index = None
        selected_name = None
        for camera_index, camera_name in self._camera_sources:
            candidate = self._make_capture(camera_index, cv2.CAP_DSHOW)
            if not candidate.isOpened():
                candidate.release()
                candidate = self._make_capture(camera_index, None)
            if candidate.isOpened():
                capture = candidate
                selected_index = camera_index
                selected_name = camera_name
                break
            candidate.release()

        if capture is None:
            self.camera_status.emit(
                CameraStatusSnapshot(available=False, reason="not_found")
            )
            return False

        # Yalniz aktarim formati/cozunurluk/FPS istenir. Exposure, gain,
        # brightness, contrast veya renk ozelliklerine kesinlikle dokunulmaz.
        if len(self._camera_fourcc) == 4:
            capture.set(
                cv2.CAP_PROP_FOURCC,
                cv2.VideoWriter_fourcc(*self._camera_fourcc),
            )
        capture.set(cv2.CAP_PROP_FRAME_WIDTH, self._camera_width)
        capture.set(cv2.CAP_PROP_FRAME_HEIGHT, self._camera_height)
        capture.set(cv2.CAP_PROP_FPS, self._camera_target_fps)
        capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        self._capture = capture
        self._black_frame_streak = 0
        self.camera_status.emit(
            CameraStatusSnapshot(
                available=True,
                source_index=selected_index,
                source_name=selected_name,
                width=int(capture.get(cv2.CAP_PROP_FRAME_WIDTH)),
                height=int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT)),
                fps=float(capture.get(cv2.CAP_PROP_FPS)),
                fourcc=self._decode_fourcc(capture.get(cv2.CAP_PROP_FOURCC)),
                backend_name=self._capture_backend_name(capture),
            )
        )
        return True

    def _mark_signal_lost(self):
        self._release_camera()
        self._reset_delivery()
        if self._frame_timer is not None:
            self._frame_timer.setInterval(self._retry_interval_ms)
        self.camera_status.emit(
            CameraStatusSnapshot(available=False, reason="signal_lost")
        )

    @staticmethod
    def _is_effectively_black(frame):
        if frame is None or getattr(frame, "size", 0) == 0:
            return True
        try:
            mean, stddev = cv2.meanStdDev(frame)
            return max(mean.flat) <= 1.0 and max(stddev.flat) <= 1.0
        except Exception:
            return False

    def _make_capture(self, camera_index, backend):
        if backend is None:
            return self._capture_factory(camera_index)
        return self._capture_factory(camera_index, backend)

    @staticmethod
    def _decode_fourcc(value):
        code = int(value or 0)
        text = "".join(
            chr((code >> (8 * index)) & 0xFF) for index in range(4)
        ).strip("\x00")
        printable = text and all(32 <= ord(character) <= 126 for character in text)
        return text if printable else ""

    @staticmethod
    def _capture_backend_name(capture):
        getter = getattr(capture, "getBackendName", None)
        if not callable(getter):
            return ""
        try:
            return str(getter())
        except Exception:
            return ""

    def _release_camera(self):
        if self._capture is not None:
            self._capture.release()
            self._capture = None
        self._black_frame_streak = 0

    @pyqtSlot()
    def stop(self):
        if self._frame_timer is not None:
            self._frame_timer.stop()
        self._release_camera()
        self._reset_delivery()
        super().stop()
