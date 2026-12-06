import time

from PyQt5.QtCore import QObject, QThread, Qt, pyqtSignal, pyqtSlot

from .camera_worker import CameraCaptureWorker
from .workers import ControlLinkWorker, VisionWorker


class RuntimeCoordinator(QObject):
    """Worker thread sahipliğini ve kontrollü kapanışı tek yerde toplar."""

    stop_camera_requested = pyqtSignal()
    stop_vision_requested = pyqtSignal()
    stop_control_requested = pyqtSignal()
    inference_requested = pyqtSignal(object, float, int)
    tracker_reset_requested = pyqtSignal()
    camera_initialization_requested = pyqtSignal()
    capture_enabled_requested = pyqtSignal(bool)
    operation_requested = pyqtSignal(bool, int, int)
    vision_invalidation_requested = pyqtSignal(int)
    reticle_requested = pyqtSignal(object)
    zoom_factor_requested = pyqtSignal(float)
    fire_authorization_requested = pyqtSignal(bool)
    frame_acknowledged = pyqtSignal()
    link_config_requested = pyqtSignal(object, bool, bool)
    search_settings_requested = pyqtSignal(object)
    park_requested = pyqtSignal()
    park_clear_requested = pyqtSignal()
    rehome_requested = pyqtSignal()
    control_state_requested = pyqtSignal(object, bool)
    link_ticking_requested = pyqtSignal(bool)
    camera_status = pyqtSignal(object)
    camera_started = pyqtSignal()
    vision_started = pyqtSignal()
    control_started = pyqtSignal()
    worker_failed = pyqtSignal(str, str)
    all_stopped = pyqtSignal()

    def __init__(
        self,
        vision_worker=None,
        control_worker=None,
        camera_worker=None,
        parent=None,
    ):
        super().__init__(parent)
        self.camera_worker = camera_worker or CameraCaptureWorker()
        self.vision_worker = vision_worker or VisionWorker()
        self.control_worker = control_worker or ControlLinkWorker()
        self.camera_thread = QThread(self)
        self.vision_thread = QThread(self)
        self.control_thread = QThread(self)
        self._stopped_announced = False

        self.camera_worker.moveToThread(self.camera_thread)
        self.vision_worker.moveToThread(self.vision_thread)
        self.control_worker.moveToThread(self.control_thread)

        self.camera_thread.started.connect(self.camera_worker.start)
        self.vision_thread.started.connect(self.vision_worker.start)
        self.control_thread.started.connect(self.control_worker.start)
        self.stop_camera_requested.connect(
            self.camera_worker.stop,
            type=Qt.QueuedConnection,
        )
        self.stop_vision_requested.connect(
            self.vision_worker.stop,
            type=Qt.QueuedConnection,
        )
        self.stop_control_requested.connect(
            self.control_worker.stop,
            type=Qt.QueuedConnection,
        )
        self.inference_requested.connect(
            self.vision_worker.infer,
            type=Qt.QueuedConnection,
        )
        self.tracker_reset_requested.connect(
            self.vision_worker.reset_tracker,
            type=Qt.QueuedConnection,
        )
        self.camera_initialization_requested.connect(
            self.camera_worker.initialize_camera,
            type=Qt.QueuedConnection,
        )
        self.capture_enabled_requested.connect(
            self.camera_worker.set_capture_enabled,
            type=Qt.QueuedConnection,
        )
        self.operation_requested.connect(
            self.vision_worker.configure_operation,
            type=Qt.QueuedConnection,
        )
        self.vision_invalidation_requested.connect(
            self.vision_worker.invalidate_vision,
            type=Qt.QueuedConnection,
        )
        self.reticle_requested.connect(
            self.vision_worker.set_reticle_normalized,
            type=Qt.QueuedConnection,
        )
        self.zoom_factor_requested.connect(
            self.vision_worker.set_zoom_factor,
            type=Qt.QueuedConnection,
        )
        self.fire_authorization_requested.connect(
            self.vision_worker.set_fire_authorized,
            type=Qt.QueuedConnection,
        )
        self.frame_acknowledged.connect(
            self.vision_worker.acknowledge_frame,
            type=Qt.QueuedConnection,
        )
        self.link_config_requested.connect(
            self.control_worker.configure,
            type=Qt.QueuedConnection,
        )
        self.search_settings_requested.connect(
            self.control_worker.set_search_settings,
            type=Qt.QueuedConnection,
        )
        self.park_requested.connect(
            self.control_worker.request_park,
            type=Qt.QueuedConnection,
        )
        self.park_clear_requested.connect(
            self.control_worker.clear_park_request,
            type=Qt.QueuedConnection,
        )
        self.rehome_requested.connect(
            self.control_worker.request_rehome,
            type=Qt.QueuedConnection,
        )
        self.control_state_requested.connect(
            self.control_worker.set_control_state,
            type=Qt.QueuedConnection,
        )
        self.link_ticking_requested.connect(
            self.control_worker.set_ticking_enabled,
            type=Qt.QueuedConnection,
        )
        self.vision_worker.snapshot_ready.connect(
            self.control_worker.set_vision_snapshot,
            type=Qt.QueuedConnection,
        )
        self.control_worker.snapshot_ready.connect(
            self.vision_worker.set_link_snapshot,
            type=Qt.QueuedConnection,
        )
        self.camera_worker.frame_captured.connect(
            self.vision_worker.handle_camera_frame,
            type=Qt.QueuedConnection,
        )
        self.vision_worker.camera_frame_consumed.connect(
            self.camera_worker.acknowledge_frame,
            type=Qt.QueuedConnection,
        )

        self.camera_worker.started.connect(self.camera_started)
        self.vision_worker.started.connect(self.vision_started)
        self.control_worker.started.connect(self.control_started)
        self.camera_worker.camera_status.connect(self.camera_status.emit)
        self.camera_worker.stopped.connect(self.camera_thread.quit)
        self.vision_worker.stopped.connect(self.vision_thread.quit)
        self.control_worker.stopped.connect(self.control_thread.quit)
        self.camera_worker.failed.connect(
            lambda message: self.worker_failed.emit("camera", message)
        )
        self.vision_worker.failed.connect(
            lambda message: self.worker_failed.emit("vision", message)
        )
        self.control_worker.failed.connect(
            lambda message: self.worker_failed.emit("control", message)
        )
        self.camera_thread.finished.connect(self._announce_stopped_if_ready)
        self.vision_thread.finished.connect(self._announce_stopped_if_ready)
        self.control_thread.finished.connect(self._announce_stopped_if_ready)

    @property
    def running(self):
        return (
            self.camera_thread.isRunning()
            or self.vision_thread.isRunning()
            or self.control_thread.isRunning()
        )

    @pyqtSlot()
    def start(self):
        self._stopped_announced = False
        self.start_control()
        self.start_vision()

    @pyqtSlot()
    def start_vision(self):
        if not self.camera_thread.isRunning():
            self.camera_thread.start()
        if not self.vision_thread.isRunning():
            self.vision_thread.start()

    @pyqtSlot()
    def start_control(self):
        if not self.control_thread.isRunning():
            self.control_thread.start()

    def request_inference(self, frame, measurement_time, generation):
        self.inference_requested.emit(frame, measurement_time, generation)

    def request_tracker_reset(self):
        self.tracker_reset_requested.emit()

    def initialize_camera(self):
        self.camera_initialization_requested.emit()

    def set_capture_enabled(self, enabled):
        self.capture_enabled_requested.emit(bool(enabled))

    def configure_operation(self, operating, phase, generation):
        self.operation_requested.emit(bool(operating), int(phase), int(generation))

    def invalidate_vision(self, generation):
        self.vision_invalidation_requested.emit(int(generation))

    def set_reticle_normalized(self, value):
        self.reticle_requested.emit(tuple(value))

    def set_zoom_factor(self, factor):
        self.zoom_factor_requested.emit(float(factor))

    def set_fire_authorized(self, authorized):
        self.fire_authorization_requested.emit(bool(authorized))

    def acknowledge_frame(self):
        self.frame_acknowledged.emit()

    def configure_link(self, zones, *, home_after=True, increment_revision=False):
        self.link_config_requested.emit(
            tuple(zones),
            bool(home_after),
            bool(increment_revision),
        )

    def set_search_settings(self, settings):
        """Sonraki ayar akışında MCU'ya gidecek tarama ayarı."""
        self.search_settings_requested.emit(settings)

    def request_park(self):
        self.park_requested.emit()

    def clear_park_request(self):
        self.park_clear_requested.emit()

    def request_rehome(self):
        self.rehome_requested.emit()

    def set_control_state(self, snapshot, *, immediate=False):
        self.control_state_requested.emit(snapshot, bool(immediate))

    def set_link_ticking_enabled(self, enabled):
        self.link_ticking_requested.emit(bool(enabled))

    @pyqtSlot()
    def stop(self):
        if self.camera_thread.isRunning():
            self.stop_camera_requested.emit()
        if self.vision_thread.isRunning():
            self.stop_vision_requested.emit()
        if self.control_thread.isRunning():
            self.stop_control_requested.emit()
        self._announce_stopped_if_ready()

    def wait(self, timeout_ms=5000):
        deadline = time.monotonic() + max(0, timeout_ms) / 1000.0
        camera_remaining = max(0, round((deadline - time.monotonic()) * 1000))
        camera_done = self.camera_thread.wait(camera_remaining)
        vision_remaining = max(0, round((deadline - time.monotonic()) * 1000))
        vision_done = self.vision_thread.wait(vision_remaining)
        control_remaining = max(0, round((deadline - time.monotonic()) * 1000))
        control_done = self.control_thread.wait(control_remaining)
        return camera_done and vision_done and control_done

    @pyqtSlot()
    def _announce_stopped_if_ready(self):
        if self.running or self._stopped_announced:
            return
        self._stopped_announced = True
        self.all_stopped.emit()
