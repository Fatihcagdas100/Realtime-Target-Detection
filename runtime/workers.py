import time

from PyQt5.QtCore import QObject, QTimer, Qt, pyqtSignal, pyqtSlot

from app_config import (
    AUTONOMOUS_ACQUIRE_MAX_SAMPLES,
    AUTONOMOUS_ACQUIRE_REQUIRED_HITS,
    AUTONOMOUS_ACQUIRE_WINDOW_SECONDS,
    AUTONOMOUS_AIM_UP_FRACTION,
    AUTONOMOUS_ASSOCIATION_LATCH_SECONDS,
    AUTONOMOUS_HANGER_AVERAGE_FRAMES,
    AUTONOMOUS_HANGER_SIZE_TOLERANCE,
    AUTONOMOUS_FIRE_DWELL_MIN_RATIO,
    AUTONOMOUS_FIRE_DWELL_SECONDS,
    AUTONOMOUS_FIRE_ZONE_FRACTION,
    AUTONOMOUS_FIRE_ZONE_MAX_PX,
    AUTONOMOUS_FIRE_ZONE_MIN_PX,
    AUTONOMOUS_MAX_LOCK_SAMPLE_GAP_SECONDS,
    AUTONOMOUS_TRACK_LOSS_HOLD_SECONDS,
    AUTONOMOUS_FIRE_DURATION_SECONDS,
    AUTONOMOUS_LASER_FEEDBACK_TIMEOUT_SECONDS,
    AUTONOMOUS_ATTEMPTS_PER_TARGET,
    AUTONOMOUS_POST_FIRE_COOLDOWN_SECONDS,
    AUTONOMOUS_RESCAN_ABSENCE_SECONDS,
    AUTONOMOUS_SLOW_REACQUIRE_SECONDS,
    CONTROL_INTERVAL_MS,
)
from communication import CommunicationManager, TelemetryFlag
from control import DigitalZoom, PhaseController
from vision import FrameRenderer, InferenceDiagnostics, InferenceOutput

from .control_arbiter import ControlArbiter
from .model_backend import InlineModelBackend, ProcessModelBackend
from .lifecycle import WorkerLifecycle
from .snapshots import DisplayFrameSnapshot, LinkSnapshot, VisionSnapshot


class VisionWorker(WorkerLifecycle):
    VISION_PHASES = (2, 3, 4, 5)

    model_ready = pyqtSignal(object)
    camera_frame_consumed = pyqtSignal(int)
    snapshot_ready = pyqtSignal(object)
    frame_ready = pyqtSignal(object)
    inference_ready = pyqtSignal(object, float, int)
    inference_failed = pyqtSignal(str)

    def __init__(
        self,
        detector_factory=None,
        model_backend_factory=None,
        controller_factory=None,
        renderer_factory=None,
        zoom_factory=None,
        parent=None,
    ):
        super().__init__(parent)
        self._detector_factory = detector_factory
        self._model_backend_factory = model_backend_factory
        self._controller_factory = controller_factory or self._default_controller
        self._renderer_factory = renderer_factory or FrameRenderer
        self._zoom_factory = zoom_factory or DigitalZoom

        self._model_backend = None
        self._controller = None
        self._renderer = None
        self._zoom = None
        self._model_poll_timer = None
        self._display_pending = False
        self._operating = False
        self._phase = 0
        self._generation = 0
        self._zoom_factor = 1.0
        self._reticle_normalized = (0.5, 0.5)
        self._inference_failed = False
        self._request_sequence = 0
        self._measurement_sequence = 0
        self._pending_requests = {}
        self._latest_camera_snapshot = None
        self._fire_authorized = False

    @staticmethod
    def _default_controller():
        return PhaseController(
            fire_dwell_seconds=AUTONOMOUS_FIRE_DWELL_SECONDS,
            fire_dwell_min_ratio=AUTONOMOUS_FIRE_DWELL_MIN_RATIO,
            fire_zone_fraction=AUTONOMOUS_FIRE_ZONE_FRACTION,
            fire_zone_min_px=AUTONOMOUS_FIRE_ZONE_MIN_PX,
            fire_zone_max_px=AUTONOMOUS_FIRE_ZONE_MAX_PX,
            track_loss_hold_seconds=AUTONOMOUS_TRACK_LOSS_HOLD_SECONDS,
            max_lock_sample_gap=AUTONOMOUS_MAX_LOCK_SAMPLE_GAP_SECONDS,
            hanger_average_frames=AUTONOMOUS_HANGER_AVERAGE_FRAMES,
            hanger_size_tolerance=AUTONOMOUS_HANGER_SIZE_TOLERANCE,
            fire_duration_seconds=AUTONOMOUS_FIRE_DURATION_SECONDS,
            laser_feedback_timeout_seconds=AUTONOMOUS_LASER_FEEDBACK_TIMEOUT_SECONDS,
            post_fire_cooldown_seconds=AUTONOMOUS_POST_FIRE_COOLDOWN_SECONDS,
            attempts_per_target=AUTONOMOUS_ATTEMPTS_PER_TARGET,
            rescan_absence_seconds=AUTONOMOUS_RESCAN_ABSENCE_SECONDS,
            require_laser_feedback=True,
            association_latch_seconds=AUTONOMOUS_ASSOCIATION_LATCH_SECONDS,
            acquire_required_hits=AUTONOMOUS_ACQUIRE_REQUIRED_HITS,
            acquire_max_samples=AUTONOMOUS_ACQUIRE_MAX_SAMPLES,
            acquire_window_seconds=AUTONOMOUS_ACQUIRE_WINDOW_SECONDS,
            slow_reacquire_seconds=AUTONOMOUS_SLOW_REACQUIRE_SECONDS,
            engagement_aim_up_fraction=AUTONOMOUS_AIM_UP_FRACTION,
        )

    @property
    def detector_loaded(self):
        return bool(self._model_backend and self._model_backend.ready)

    @pyqtSlot()
    def start(self):
        if self._active:
            return
        super().start()
        self._controller = self._controller_factory()
        if hasattr(self._controller, "set_fire_authorized"):
            self._controller.set_fire_authorized(self._fire_authorized)
        self._controller.set_reticle_normalized(self._reticle_normalized)
        self._renderer = self._renderer_factory()
        self._zoom = self._zoom_factory(anchor_normalized=self._reticle_normalized)
        self._model_poll_timer = QTimer(self)
        self._model_poll_timer.setTimerType(Qt.PreciseTimer)
        self._model_poll_timer.setInterval(5)
        self._model_poll_timer.timeout.connect(self._poll_model_events)
        self._model_poll_timer.start()
        try:
            if self._model_backend_factory is not None:
                self._model_backend = self._model_backend_factory()
            elif self._detector_factory is not None:
                self._model_backend = InlineModelBackend(self._detector_factory)
            else:
                self._model_backend = ProcessModelBackend()
            self._model_backend.start()
        except Exception as exc:
            self._model_backend = None
            self.failed.emit(str(exc))

    def _poll_model_events(self):
        if self._model_backend is None:
            return
        for event in self._model_backend.poll():
            if event.kind == "ready":
                self.model_ready.emit(event.payload)
            elif event.kind == "load_failed":
                self.failed.emit(str(event.payload))
            elif event.kind == "inference_failed":
                request = self._pending_requests.pop(event.request_id, None)
                if request is not None and request[1]:
                    self.inference_failed.emit(str(event.payload))
                elif not self._inference_failed:
                    self._inference_failed = True
                    self.inference_failed.emit(str(event.payload))
            elif event.kind == "inference":
                self._handle_model_result(event)
        self._consume_latest_camera_frame()

    def _handle_model_result(self, event):
        request = self._pending_requests.pop(event.request_id, None)
        if request is None:
            return
        frame, diagnostic, phase = request
        if len(event.payload) >= 3:
            detections, inference_ms, diagnostics = event.payload
        else:
            # Eski/fake test backend'leriyle geriye donuk uyumluluk.
            detections, inference_ms = event.payload
            diagnostics = InferenceDiagnostics()
        if diagnostic:
            self.inference_ready.emit(
                InferenceOutput(
                    frame=frame,
                    detections=list(detections),
                    inference_ms=inference_ms,
                    diagnostics=diagnostics,
                ),
                event.measurement_time,
                event.generation,
            )
            return
        if (
            event.generation != self._generation
            or not self._operating
            or phase not in self.VISION_PHASES
            or self._inference_failed
        ):
            return
        try:
            decision = self._controller.update(
                detections,
                frame.shape,
                measurement_time=event.measurement_time,
            )
            inference_finished_at = time.monotonic()
            fire_duration_deadline, fire_loss_deadline = (
                self._controller.fire_window_limits()
            )
            self._measurement_sequence = (self._measurement_sequence + 1) & 0xFFFF
            snapshot = VisionSnapshot(
                intent=decision.intent,
                detections=tuple(detections),
                selected=decision.selected,
                assignments=tuple(decision.assignments),
                diagnostics=diagnostics,
                event=decision.event,
                fire_started=decision.fire_started,
                fire_completed=decision.fire_completed,
                phase=phase,
                generation=event.generation,
                measurement_sequence=self._measurement_sequence,
                fire_duration_deadline=fire_duration_deadline,
                fire_loss_deadline=fire_loss_deadline,
                captured_at=event.measurement_time,
                inference_finished_at=inference_finished_at,
                published_at=time.monotonic(),
            )
            self.snapshot_ready.emit(snapshot)
            if not self._display_pending:
                display_frame = self._renderer.render(
                    frame,
                    detections,
                    phase,
                    decision,
                )
                self._display_pending = True
                self.frame_ready.emit(
                    DisplayFrameSnapshot(
                        frame=display_frame,
                        captured_at=event.measurement_time,
                        generation=event.generation,
                    )
                )
        except Exception as exc:
            self._inference_failed = True
            self.inference_failed.emit(str(exc))

    @pyqtSlot(bool, int, int)
    def configure_operation(self, operating, phase, generation):
        self._operating = bool(operating)
        self._phase = int(phase) if operating else 0
        self._generation = int(generation)
        self._display_pending = False
        self._inference_failed = False
        self._measurement_sequence = 0
        self._pending_requests.clear()
        self._latest_camera_snapshot = None
        if self._controller is None:
            return
        if self._operating:
            if self.detector_loaded and self._phase in self.VISION_PHASES:
                self._model_backend.reset_tracker()
            self._controller.start(self._phase)
        else:
            self._controller.stop()

    @pyqtSlot(int)
    def invalidate_vision(self, generation):
        self._generation = int(generation)
        self._measurement_sequence = 0
        self._latest_camera_snapshot = None
        if self._controller is not None:
            self._controller.invalidate_measurement()

    @pyqtSlot(object)
    def set_reticle_normalized(self, value):
        self._reticle_normalized = tuple(value)
        if self._controller is not None:
            self._controller.set_reticle_normalized(self._reticle_normalized)
        if self._zoom is not None:
            self._zoom.set_anchor_normalized(self._reticle_normalized)

    @pyqtSlot(float)
    def set_zoom_factor(self, factor):
        self._zoom_factor = float(factor)
        if self._zoom is None:
            return
        try:
            self._zoom.level_index = self._zoom.levels.index(self._zoom_factor)
        except ValueError:
            self._zoom.level_index = 0

    @pyqtSlot(bool)
    def set_fire_authorized(self, authorized):
        self._fire_authorized = bool(authorized)
        if (
            self._controller is not None
            and hasattr(self._controller, "set_fire_authorized")
        ):
            self._controller.set_fire_authorized(self._fire_authorized)

    @pyqtSlot(object)
    def set_link_snapshot(self, snapshot):
        telemetry = snapshot.telemetry
        if (
            self._controller is None
            or not hasattr(self._controller, "set_laser_feedback")
            or telemetry is None
        ):
            return
        self._controller.set_laser_feedback(
            bool(snapshot.telemetry.flags & TelemetryFlag.LASER_ON),
            snapshot.telemetry_at,
        )

    @pyqtSlot()
    def acknowledge_frame(self):
        self._display_pending = False

    @pyqtSlot(object, float, int)
    def infer(self, frame, measurement_time, generation):
        """Doğrudan test/teşhis isteği; model yine yalnız bu worker'da çağrılır."""
        if not self.detector_loaded:
            self.inference_failed.emit("Model henüz hazır değil.")
            return
        request_id = self._next_request_id()
        if self._model_backend.submit(
            frame,
            measurement_time,
            generation,
            request_id,
        ):
            self._pending_requests[request_id] = (frame, True, self._phase)
        else:
            self.inference_failed.emit("Model çıkarım kuyruğu dolu.")

    @pyqtSlot()
    def reset_tracker(self):
        if self.detector_loaded:
            self._model_backend.reset_tracker()

    def _next_request_id(self):
        self._request_sequence += 1
        return self._request_sequence

    @pyqtSlot(object)
    def handle_camera_frame(self, snapshot):
        """Kamera karesini alir ve teslim ACK'ini sequence ile eslestirir."""
        try:
            if self._active:
                self._process_camera_frame(snapshot)
        finally:
            self.camera_frame_consumed.emit(int(snapshot.sequence))

    def _process_camera_frame(self, snapshot):
        frame = snapshot.frame
        vision_active = (
            self._operating
            and self._phase in self.VISION_PHASES
            and self.detector_loaded
            and not self._inference_failed
        )
        if vision_active:
            if self._has_production_request():
                self._latest_camera_snapshot = snapshot
                return
            if self._submit_camera_snapshot(snapshot):
                return
            # Backend kisa sureligine mesgulse eski kare yerine yalniz en yenisi
            # saklanir; model polling'i uygun oldugunda bu kareyi yollar.
            self._latest_camera_snapshot = snapshot
            return

        display_frame = frame
        if self._operating and self._phase == 1 and self._zoom is not None:
            display_frame = self._zoom.apply(frame)

        if not self._display_pending:
            self._display_pending = True
            self.frame_ready.emit(
                DisplayFrameSnapshot(
                    frame=display_frame,
                    captured_at=snapshot.captured_at,
                    generation=self._generation,
                )
            )

    def _submit_camera_snapshot(self, snapshot):
        if not self.detector_loaded or self._model_backend is None:
            return False
        request_id = self._next_request_id()
        if not self._model_backend.submit(
            snapshot.frame,
            snapshot.captured_at,
            self._generation,
            request_id,
        ):
            return False
        self._pending_requests[request_id] = (
            snapshot.frame,
            False,
            self._phase,
        )
        return True

    def _has_production_request(self):
        return any(
            not diagnostic
            for _frame, diagnostic, _phase in self._pending_requests.values()
        )

    def _consume_latest_camera_frame(self):
        if self._latest_camera_snapshot is None or self._has_production_request():
            return
        snapshot = self._latest_camera_snapshot
        self._latest_camera_snapshot = None
        if (
            self._operating
            and self._phase in self.VISION_PHASES
            and not self._inference_failed
            and not self._submit_camera_snapshot(snapshot)
        ):
            self._latest_camera_snapshot = snapshot

    @pyqtSlot()
    def stop(self):
        if self._model_poll_timer is not None:
            self._model_poll_timer.stop()
        if self._model_backend is not None:
            self._model_backend.stop()
        self._model_backend = None
        self._pending_requests.clear()
        self._latest_camera_snapshot = None
        self._controller = None
        self._renderer = None
        self._zoom = None
        super().stop()


class ControlLinkWorker(WorkerLifecycle):
    snapshot_ready = pyqtSignal(object)
    events_ready = pyqtSignal(object)
    cycle_ready = pyqtSignal(object, object)
    tick_failed = pyqtSignal(str)
    tick_interval_measured = pyqtSignal(float)

    def __init__(
        self,
        manager_factory=None,
        arbiter_factory=None,
        control_interval_ms=CONTROL_INTERVAL_MS,
        parent=None,
    ):
        super().__init__(parent)
        self._manager_factory = manager_factory or CommunicationManager
        self._arbiter_factory = arbiter_factory or ControlArbiter
        self._control_interval_ms = control_interval_ms
        self._manager = None
        self._timer = None
        self._ticking_enabled = False
        self._arbiter = None
        self._last_tick_at = None

    @pyqtSlot()
    def start(self):
        if self._active:
            return
        try:
            self._manager = self._manager_factory()
            self._arbiter = self._arbiter_factory()
            self._timer = QTimer(self)
            self._timer.setTimerType(Qt.PreciseTimer)
            self._timer.setInterval(self._control_interval_ms)
            self._timer.timeout.connect(self._tick)
            super().start()
        except Exception as exc:
            self._manager = None
            self.failed.emit(str(exc))

    @pyqtSlot(object, bool, bool)
    def configure(self, zones, home_after, increment_revision):
        if self._manager is None:
            return
        try:
            self._manager.configure(
                zones,
                home_after=bool(home_after),
                increment_revision=bool(increment_revision),
            )
        except (ValueError, TypeError) as exc:
            self.tick_failed.emit(str(exc))

    @pyqtSlot(object)
    def set_search_settings(self, settings):
        if self._manager is None:
            return
        try:
            self._manager.set_search_settings(settings)
        except (ValueError, TypeError) as exc:
            self.tick_failed.emit(str(exc))

    @pyqtSlot()
    def request_park(self):
        if self._manager is not None:
            self._manager.request_park()

    @pyqtSlot()
    def clear_park_request(self):
        if self._manager is not None:
            self._manager.clear_park_request()

    @pyqtSlot()
    def request_rehome(self):
        if self._manager is not None:
            self._manager.request_rehome()

    @pyqtSlot(object, bool)
    def set_control_state(self, snapshot, immediate):
        if self._arbiter is None:
            return
        self._arbiter.update_control_state(snapshot)
        if immediate and self._ticking_enabled:
            self._tick()

    @pyqtSlot(object)
    def set_vision_snapshot(self, snapshot):
        if self._arbiter is None:
            return
        self._arbiter.update_vision(snapshot)
        now = time.monotonic()
        if (
            self._ticking_enabled
            and (
                self._last_tick_at is None
                or now - self._last_tick_at >= self._control_interval_ms / 1000.0
            )
        ):
            self._tick()

    @pyqtSlot(bool)
    def set_ticking_enabled(self, enabled):
        self._ticking_enabled = bool(enabled)
        if self._timer is None:
            return
        if self._ticking_enabled:
            if not self._timer.isActive():
                self._last_tick_at = None
                self._timer.start()
        else:
            self._timer.stop()

    @pyqtSlot()
    def _tick(self):
        if not self._ticking_enabled or self._manager is None:
            return
        now = time.monotonic()
        if self._last_tick_at is not None:
            self.tick_interval_measured.emit((now - self._last_tick_at) * 1000.0)
        self._last_tick_at = now
        try:
            desired = self._arbiter.desired(now)
            events = tuple(self._manager.tick(desired, now=now))
        except Exception as exc:
            self.tick_failed.emit(str(exc))
            return
        snapshot = LinkSnapshot(
            mode=self._manager.mode.value,
            mode_label=self._manager.mode_label,
            session_state=self._manager.session_state,
            can_start_operation=self._manager.can_start_operation,
            park_complete=self._manager.park_complete,
            telemetry=self._manager.telemetry,
            telemetry_at=getattr(self._manager, "last_telemetry_at", None),
            search_active=getattr(self._manager, "search_active", None),
            search_status=getattr(self._manager, "search_status", ""),
            captured_at=now,
        )
        self.events_ready.emit(events)
        self.snapshot_ready.emit(snapshot)
        self.cycle_ready.emit(snapshot, events)

    @pyqtSlot()
    def stop(self):
        if self._timer is not None:
            self._timer.stop()
        if self._manager is not None:
            self._manager.shutdown()
        self._manager = None
        self._arbiter = None
        super().stop()
