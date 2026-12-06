from dataclasses import FrozenInstanceError
import inspect
import threading
import time
from types import SimpleNamespace
import unittest

import cv2
import numpy as np
from PyQt5.QtCore import QCoreApplication

from communication import CommandCode, ControlFlag, DesiredControl, LinkEvent
from control import ControlIntent, IntentState, PhaseDecision
from runtime import (
    CameraCaptureWorker,
    CameraFrameSnapshot,
    CameraStatusSnapshot,
    ControlArbiter,
    ControlLinkWorker,
    ControlStateSnapshot,
    DisplayFrameSnapshot,
    LinkSnapshot,
    ModelStatusSnapshot,
    RuntimeCoordinator,
    VisionSnapshot,
    VisionWorker,
)
from vision import InferenceOutput
from vision.detector import ModelDetector


class RefCalibrationControlTests(unittest.TestCase):
    def test_stage_2_preparation_moves_to_ref_without_fire(self):
        arbiter = ControlArbiter()
        arbiter.update_control_state(
            ControlStateSnapshot(
                stage2_ref_preparing=True,
                stage2_ref_az_cdeg=12345,
                stage2_ref_el_cdeg=4275,
                manual_fire=True,
                laser_authorized=True,
                created_at=10.0,
                valid_until=10.25,
            )
        )

        desired = arbiter.desired(10.0)

        self.assertEqual(desired.command, CommandCode.GOTO_STAGE2_REF)
        self.assertEqual(
            desired.flags,
            ControlFlag.AZ_ENABLE | ControlFlag.EL_ENABLE,
        )
        self.assertFalse(desired.flags & ControlFlag.FIRE_REQUEST)
        self.assertEqual((desired.command_x, desired.command_y), (12345, 4275))

    def test_ref_calibration_is_manual_and_can_never_fire(self):
        arbiter = ControlArbiter()
        arbiter.update_control_state(
            ControlStateSnapshot(
                calibration_manual=True,
                gamepad_x=-1000,
                gamepad_y=1000,
                manual_precision=True,
                manual_fire=True,
                laser_authorized=True,
                created_at=10.0,
                valid_until=10.25,
            )
        )

        desired = arbiter.desired(10.0)

        self.assertEqual(desired.command, CommandCode.MANUAL_RATE)
        self.assertEqual((desired.command_x, desired.command_y), (-1000, 1000))
        self.assertTrue(desired.flags & ControlFlag.MANUAL_PRECISION)
        self.assertFalse(desired.flags & ControlFlag.FIRE_REQUEST)

    def test_stage_2_holds_search_for_ten_seconds_then_scans(self):
        arbiter = ControlArbiter()
        arbiter.update_control_state(ControlStateSnapshot(
            operating=True, phase=3, stage2_search_wait_until=20.0,
            vision_generation=1, created_at=10.0, valid_until=21.0,
        ))
        arbiter.update_vision(VisionSnapshot(
            intent=ControlIntent(state=IntentState.SEARCH),
            generation=1, captured_at=19.0,
        ))
        self.assertEqual(arbiter.desired(19.1).command, CommandCode.HOLD)
        arbiter.update_vision(VisionSnapshot(
            intent=ControlIntent(state=IntentState.SEARCH),
            generation=1, captured_at=20.0,
        ))
        self.assertEqual(arbiter.desired(20.0).command, CommandCode.SEARCH)

    def test_stage_2_can_track_detected_balloon_before_wait_expires(self):
        arbiter = ControlArbiter()
        arbiter.update_control_state(ControlStateSnapshot(
            operating=True, phase=3, stage2_search_wait_until=20.0,
            vision_generation=1, created_at=10.0, valid_until=20.0,
        ))
        arbiter.update_vision(VisionSnapshot(
            intent=ControlIntent(state=IntentState.TRACK, target_track_id=9,
                                 error_x=12, error_y=-5),
            generation=1, captured_at=19.0,
        ))
        self.assertEqual(arbiter.desired(19.1).command, CommandCode.TRACK)

    def test_stage_2_empty_sweep_returns_to_reference_without_fire(self):
        arbiter = ControlArbiter()
        arbiter.update_control_state(ControlStateSnapshot(
            operating=True, phase=3, stage2_returning_to_ref=True,
            stage2_ref_az_cdeg=13200, stage2_ref_el_cdeg=4100,
            laser_authorized=True, created_at=10.0, valid_until=11.0,
        ))
        desired = arbiter.desired(10.1)
        self.assertEqual(desired.command, CommandCode.GOTO_STAGE2_REF)
        self.assertEqual((desired.command_x, desired.command_y), (13200, 4100))
        self.assertFalse(desired.flags & ControlFlag.FIRE_REQUEST)

    def test_stage_2_reference_hold_masks_search_and_direction_token_is_sent(self):
        arbiter = ControlArbiter()
        arbiter.update_control_state(ControlStateSnapshot(
            operating=True, phase=3, stage2_waiting_at_ref=True,
            stage2_search_direction_token=-4,
            vision_generation=2, created_at=10.0, valid_until=11.0,
        ))
        arbiter.update_vision(VisionSnapshot(
            intent=ControlIntent(state=IntentState.SEARCH), generation=2,
            captured_at=10.0,
        ))
        self.assertEqual(arbiter.desired(10.1).command, CommandCode.HOLD)
        arbiter.update_control_state(ControlStateSnapshot(
            operating=True, phase=3, stage2_search_direction_token=-4,
            vision_generation=2, created_at=10.0, valid_until=11.0,
        ))
        desired = arbiter.desired(10.1)
        self.assertEqual(desired.command, CommandCode.SEARCH)
        self.assertEqual(desired.command_x, -4)

    def test_stage_3_reuses_field_wait_return_and_direction(self):
        arbiter = ControlArbiter()
        arbiter.update_control_state(ControlStateSnapshot(
            operating=True, phase=4, stage2_search_wait_until=20.0,
            vision_generation=3, created_at=10.0, valid_until=21.0,
        ))
        arbiter.update_vision(VisionSnapshot(
            intent=ControlIntent(state=IntentState.SEARCH), generation=3,
            captured_at=19.0,
        ))
        self.assertEqual(arbiter.desired(19.1).command, CommandCode.HOLD)
        arbiter.update_control_state(ControlStateSnapshot(
            operating=True, phase=4, stage2_returning_to_ref=True,
            stage2_ref_az_cdeg=12225, stage2_ref_el_cdeg=4450,
            vision_generation=3, created_at=20.0, valid_until=21.0,
        ))
        desired = arbiter.desired(20.1)
        self.assertEqual(desired.command, CommandCode.GOTO_STAGE2_REF)
        self.assertEqual((desired.command_x, desired.command_y), (12225, 4450))
        arbiter.update_control_state(ControlStateSnapshot(
            operating=True, phase=4, stage2_waiting_at_ref=True,
            vision_generation=3, created_at=20.0, valid_until=21.0,
        ))
        self.assertEqual(arbiter.desired(20.1).command, CommandCode.HOLD)
        arbiter.update_control_state(ControlStateSnapshot(
            operating=True, phase=4, stage2_search_direction_token=7,
            vision_generation=3, created_at=20.0, valid_until=21.0,
        ))
        arbiter.update_vision(VisionSnapshot(
            intent=ControlIntent(state=IntentState.SEARCH), generation=3,
            captured_at=20.0,
        ))
        desired = arbiter.desired(20.1)
        self.assertEqual(desired.command, CommandCode.SEARCH)
        self.assertEqual(desired.command_x, 7)


class FakeDetector:
    def __init__(self):
        self.is_loaded = False
        self.use_half = True
        self.tracker_name = "fake-tracker"
        self.confidence = 0.25
        self.load_thread = None
        self.predict_thread = None
        self.reset_count = 0

    def load(self):
        self.load_thread = threading.get_ident()
        self.is_loaded = True

    def predict(self, frame, track=True):
        self.predict_thread = threading.get_ident()
        return InferenceOutput(frame=frame, detections=[], inference_ms=1.0)

    def reset_tracker(self):
        self.reset_count += 1


class BlockingDetector(FakeDetector):
    def __init__(self, entered, release):
        super().__init__()
        self.entered = entered
        self.release = release

    def load(self):
        self.load_thread = threading.get_ident()
        self.entered.set()
        self.release.wait(2.0)
        self.is_loaded = True


class FailingInferenceDetector(FakeDetector):
    def predict(self, frame, track=True):
        self.predict_thread = threading.get_ident()
        raise RuntimeError("inference-test-error")


class FailingLoadDetector(FakeDetector):
    def load(self):
        self.load_thread = threading.get_ident()
        raise RuntimeError("model-load-test-error")


class FakeCapture:
    def __init__(self, index, backend=None):
        self.index = index
        self.backend = backend
        self.opened = True
        self.read_count = 0
        self.read_threads = []
        self.release_thread = None
        self.set_calls = []

    def isOpened(self):
        return self.opened

    def set(self, _property, _value):
        self.set_calls.append((_property, _value))
        return True

    def get(self, _property):
        return 30.0

    def read(self):
        self.read_count += 1
        self.read_threads.append(threading.get_ident())
        return True, np.full((24, 32, 3), 32, dtype=np.uint8)

    def release(self):
        self.release_thread = threading.get_ident()
        self.opened = False


class RaisingCapture(FakeCapture):
    def read(self):
        self.read_count += 1
        self.read_threads.append(threading.get_ident())
        raise RuntimeError("camera-read-test-error")


class BlackFrameCapture(FakeCapture):
    def read(self):
        self.read_count += 1
        self.read_threads.append(threading.get_ident())
        return True, np.zeros((24, 32, 3), dtype=np.uint8)


class FakeController:
    def __init__(self):
        self.update_thread = None

    def set_reticle_normalized(self, _value):
        pass

    def start(self, _phase):
        pass

    def stop(self):
        pass

    def invalidate_measurement(self):
        pass

    def update(self, _detections, _shape, measurement_time=None):
        self.update_thread = threading.get_ident()
        return PhaseDecision()

    def fire_window_limits(self):
        return 0.0, None


class FakeRenderer:
    def __init__(self):
        self.render_thread = None

    def render(self, frame, _detections, _phase, _decision):
        self.render_thread = threading.get_ident()
        return frame


class FakeCommunicationManager:
    def __init__(self):
        self.created_thread = threading.get_ident()
        self.mode = SimpleNamespace(value="disconnected")
        self.mode_label = "MCU: BAĞLI DEĞİL"
        self.session_state = "idle"
        self.can_start_operation = False
        self.park_complete = False
        self.telemetry = None
        self.configure_thread = None
        self.tick_threads = []
        self.desired_values = []
        self.shutdown_thread = None
        self.park_requested = False

    def configure(self, _zones, *, home_after=True, increment_revision=False):
        self.configure_thread = threading.get_ident()
        self.session_state = "config"

    def request_park(self):
        self.park_requested = True

    def clear_park_request(self):
        self.park_requested = False

    def tick(self, desired, now=None):
        self.tick_threads.append(threading.get_ident())
        self.desired_values.append(desired)
        if len(self.tick_threads) == 1:
            return [LinkEvent("test", "worker-event")]
        return []

    def shutdown(self):
        self.shutdown_thread = threading.get_ident()


class SnapshotContractTests(unittest.TestCase):
    def test_vision_snapshot_freshness_uses_capture_time(self):
        snapshot = VisionSnapshot(
            intent=ControlIntent(state=IntentState.TRACK),
            captured_at=10.0,
            inference_finished_at=10.1,
            published_at=10.2,
        )

        self.assertTrue(snapshot.is_fresh(10.3, 0.35))
        self.assertFalse(snapshot.is_fresh(10.36, 0.35))
        self.assertFalse(snapshot.is_fresh(9.9, 0.35))

    def test_snapshots_are_frozen(self):
        for snapshot in (
            VisionSnapshot(),
            ControlStateSnapshot(),
            LinkSnapshot(),
            ModelStatusSnapshot("CPU", False, "test", 0.2),
            CameraStatusSnapshot(),
            CameraFrameSnapshot(frame="frame", captured_at=1.0, sequence=1),
            DisplayFrameSnapshot("frame", 1.0),
        ):
            with self.subTest(snapshot=type(snapshot).__name__):
                with self.assertRaises(FrozenInstanceError):
                    snapshot.captured_at = 1.0

    def test_detector_uses_lightweight_sparse_optical_flow_profile(self):
        gmc = SimpleNamespace(
            method="sparseOptFlow",
            downscale=2,
            feature_params={"maxCorners": 1000, "minDistance": 1},
        )
        detector = ModelDetector()
        detector.model = SimpleNamespace(
            predictor=SimpleNamespace(
                trackers=(SimpleNamespace(gmc=gmc),),
            )
        )

        detector._configure_tracker_runtime()

        self.assertEqual(gmc.downscale, 4)
        self.assertEqual(gmc.feature_params["maxCorners"], 180)
        self.assertEqual(gmc.feature_params["minDistance"], 6)

    def test_detector_drops_boxes_below_competition_minimum_size(self):
        class FakeBoxTensor:
            def __init__(self, rows):
                self.rows = rows

            def detach(self):
                return self

            def cpu(self):
                return self

            def numpy(self):
                return self.rows

        result = SimpleNamespace(
            boxes=SimpleNamespace(
                data=FakeBoxTensor(
                    np.array(
                        [
                            [0, 0, 9, 100, 0.9, 0],
                            [0, 0, 100, 9, 0.9, 0],
                            [10, 10, 29, 29, 0.9, 0],
                            [20, 20, 40, 40, 0.9, 0],
                            [100, 100, 125, 120, 0.9, 0],
                            [50, 50, 100, 90, 0.9, 6],
                        ],
                        dtype=np.float32,
                    )
                ),
                is_track=False,
            ),
            names={0: "kirmizi_balistik_fuze", 6: "kirmizi_balon"},
            speed={"inference": 1.0},
        )
        detector = ModelDetector()
        detector.model = SimpleNamespace(track=lambda *_args, **_kwargs: [result])

        output = detector.predict(np.zeros((720, 1280, 3), dtype=np.uint8))

        self.assertEqual([item.box for item in output.detections], [
            (100, 100, 125, 120),
            (50, 50, 100, 90),
        ])
        self.assertEqual(output.diagnostics.tracker_box_count, 6)
        self.assertEqual(output.diagnostics.accepted_box_count, 2)
        self.assertEqual(output.diagnostics.size_rejected_count, 4)
        self.assertEqual(output.diagnostics.tracker_balloon_count, 1)
        self.assertEqual(output.diagnostics.accepted_balloon_count, 1)
        self.assertAlmostEqual(output.diagnostics.best_balloon_confidence, 0.9)

    def test_vision_worker_has_no_qt_widget_or_pixmap_dependency(self):
        source = inspect.getsource(VisionWorker)
        for forbidden_name in (
            "QWidget",
            "QImage",
            "QPixmap",
            "VideoCapture",
            "CAP_PROP_",
        ):
            self.assertNotIn(forbidden_name, source)

        camera_source = inspect.getsource(CameraCaptureWorker)
        self.assertIn("VideoCapture", camera_source)


class RuntimeCoordinatorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QCoreApplication.instance() or QCoreApplication([])

    def wait_until(self, predicate, timeout=2.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.application.processEvents()
            if predicate():
                return True
            time.sleep(0.005)
        self.application.processEvents()
        return predicate()

    def test_workers_start_and_stop_without_leaking_threads(self):
        detector = FakeDetector()
        coordinator = RuntimeCoordinator(
            vision_worker=VisionWorker(detector_factory=lambda: detector)
        )
        events = []
        coordinator.control_started.connect(lambda: events.append("control"))
        coordinator.vision_started.connect(lambda: events.append("vision"))
        coordinator.all_stopped.connect(lambda: events.append("stopped"))

        try:
            coordinator.start()
            self.assertTrue(
                self.wait_until(lambda: "control" in events and "vision" in events)
            )
            self.assertTrue(coordinator.running)

            coordinator.stop()
            self.assertTrue(self.wait_until(lambda: not coordinator.running))
            self.assertTrue(coordinator.wait(1000))
            self.assertTrue(self.wait_until(lambda: "stopped" in events))
        finally:
            if coordinator.running:
                coordinator.stop()
                self.wait_until(lambda: not coordinator.running)
                coordinator.wait(1000)

    def test_model_and_inference_stay_in_vision_thread(self):
        detector = FakeDetector()
        coordinator = RuntimeCoordinator(
            vision_worker=VisionWorker(detector_factory=lambda: detector)
        )
        statuses = []
        results = []
        coordinator.vision_worker.model_ready.connect(statuses.append)
        coordinator.vision_worker.inference_ready.connect(
            lambda output, measured_at, generation: results.append(
                (output, measured_at, generation)
            )
        )

        try:
            coordinator.start_vision()
            self.assertTrue(self.wait_until(lambda: len(statuses) == 1))
            self.assertEqual(statuses[0].tracker_name, "fake-tracker")

            coordinator.request_inference("frame", 12.5, 7)
            self.assertTrue(self.wait_until(lambda: len(results) == 1))
            self.assertEqual(results[0][1:], (12.5, 7))
            self.assertEqual(results[0][0].frame, "frame")
            self.assertEqual(detector.load_thread, detector.predict_thread)
            self.assertNotEqual(detector.load_thread, threading.get_ident())
        finally:
            coordinator.stop()
            self.wait_until(lambda: not coordinator.running)
            coordinator.wait(1000)

    def test_camera_capture_isolated_from_controller_renderer_and_model_thread(self):
        detector = FakeDetector()
        capture = FakeCapture(0)
        controller = FakeController()
        renderer = FakeRenderer()
        camera_worker = CameraCaptureWorker(
            capture_factory=lambda _index, _backend=None: capture,
            camera_sources=((0, "Test kamera"),),
            capture_interval_ms=1,
        )
        vision_worker = VisionWorker(
            detector_factory=lambda: detector,
            controller_factory=lambda: controller,
            renderer_factory=lambda: renderer,
        )
        coordinator = RuntimeCoordinator(
            camera_worker=camera_worker,
            vision_worker=vision_worker,
        )
        statuses = []
        frames = []
        snapshots = []
        vision_worker.model_ready.connect(statuses.append)
        vision_worker.frame_ready.connect(frames.append)
        vision_worker.snapshot_ready.connect(snapshots.append)

        try:
            coordinator.start_vision()
            self.assertTrue(self.wait_until(lambda: len(statuses) == 1))
            coordinator.initialize_camera()
            self.assertTrue(self.wait_until(lambda: len(frames) == 1))
            coordinator.acknowledge_frame()
            coordinator.configure_operation(True, 3, 9)
            coordinator.set_capture_enabled(True)
            self.assertTrue(self.wait_until(lambda: len(snapshots) >= 1))
            self.assertTrue(self.wait_until(lambda: renderer.render_thread is not None))

            vision_owner = detector.load_thread
            camera_owner = capture.read_threads[0]
            self.assertTrue(all(item == camera_owner for item in capture.read_threads))
            self.assertEqual(detector.predict_thread, vision_owner)
            self.assertEqual(controller.update_thread, vision_owner)
            self.assertEqual(renderer.render_thread, vision_owner)
            self.assertNotEqual(camera_owner, vision_owner)
            self.assertNotEqual(camera_owner, threading.get_ident())
            self.assertNotEqual(vision_owner, threading.get_ident())
        finally:
            coordinator.stop()
            self.wait_until(lambda: not coordinator.running)
            coordinator.wait(1000)

        self.assertEqual(capture.release_thread, camera_owner)

    def test_camera_requests_transport_properties_without_image_adjustments(self):
        detector = FakeDetector()
        capture = FakeCapture(0)
        camera_worker = CameraCaptureWorker(
            capture_factory=lambda _index, _backend=None: capture,
            camera_sources=((0, "Test kamera"),),
            camera_width=1280,
            camera_height=720,
            camera_target_fps=30.0,
            camera_fourcc="MJPG",
            capture_interval_ms=1,
        )
        coordinator = RuntimeCoordinator(
            camera_worker=camera_worker,
            vision_worker=VisionWorker(detector_factory=lambda: detector),
        )

        try:
            coordinator.start_vision()
            self.assertTrue(self.wait_until(lambda: detector.is_loaded))
            coordinator.initialize_camera()
            self.assertTrue(self.wait_until(lambda: capture.read_count >= 1))
        finally:
            coordinator.stop()
            self.wait_until(lambda: not coordinator.running)
            coordinator.wait(1000)

        requested = dict(capture.set_calls)
        self.assertEqual(requested[cv2.CAP_PROP_FRAME_WIDTH], 1280)
        self.assertEqual(requested[cv2.CAP_PROP_FRAME_HEIGHT], 720)
        self.assertEqual(requested[cv2.CAP_PROP_FPS], 30.0)
        self.assertEqual(
            int(requested[cv2.CAP_PROP_FOURCC]),
            cv2.VideoWriter_fourcc(*"MJPG"),
        )
        for image_property in (
            cv2.CAP_PROP_AUTO_EXPOSURE,
            cv2.CAP_PROP_EXPOSURE,
            cv2.CAP_PROP_GAIN,
            cv2.CAP_PROP_BRIGHTNESS,
            cv2.CAP_PROP_CONTRAST,
        ):
            with self.subTest(image_property=image_property):
                self.assertNotIn(image_property, requested)

    def test_disabling_capture_releases_camera_and_enable_opens_fresh_handle(self):
        detector = FakeDetector()
        captures = []

        def capture_factory(index, backend=None):
            capture = FakeCapture(index, backend)
            captures.append(capture)
            return capture

        camera_worker = CameraCaptureWorker(
            capture_factory=capture_factory,
            camera_sources=((0, "Test kamera"),),
            capture_interval_ms=1,
        )
        coordinator = RuntimeCoordinator(
            camera_worker=camera_worker,
            vision_worker=VisionWorker(detector_factory=lambda: detector),
        )

        try:
            coordinator.start_vision()
            self.assertTrue(self.wait_until(lambda: detector.is_loaded))
            coordinator.initialize_camera()
            self.assertTrue(self.wait_until(lambda: len(captures) == 1))
            first_capture = captures[0]

            coordinator.set_capture_enabled(False)
            self.assertTrue(self.wait_until(lambda: not first_capture.opened))

            coordinator.set_capture_enabled(True)
            self.assertTrue(self.wait_until(lambda: len(captures) == 2))
            self.assertIsNot(captures[1], first_capture)
            self.assertTrue(captures[1].opened)
        finally:
            coordinator.stop()
            self.wait_until(lambda: not coordinator.running)
            coordinator.wait(1000)

    def test_consecutive_black_frames_trigger_camera_reconnect(self):
        detector = FakeDetector()
        capture = BlackFrameCapture(0)
        camera_worker = CameraCaptureWorker(
            capture_factory=lambda _index, _backend=None: capture,
            camera_sources=((0, "Test kamera"),),
            capture_interval_ms=1,
            black_frame_retry_count=3,
        )
        coordinator = RuntimeCoordinator(
            camera_worker=camera_worker,
            vision_worker=VisionWorker(detector_factory=lambda: detector),
        )
        statuses = []
        coordinator.camera_status.connect(statuses.append)

        try:
            coordinator.start_vision()
            self.assertTrue(self.wait_until(lambda: detector.is_loaded))
            coordinator.initialize_camera()
            coordinator.set_capture_enabled(True)
            self.assertTrue(
                self.wait_until(
                    lambda: any(item.reason == "signal_lost" for item in statuses)
                )
            )
            self.assertFalse(capture.opened)
        finally:
            coordinator.stop()
            self.wait_until(lambda: not coordinator.running)
            coordinator.wait(1000)

    def test_unacknowledged_display_frame_is_replaced_not_queued(self):
        detector = FakeDetector()
        capture = FakeCapture(0)
        camera_worker = CameraCaptureWorker(
            capture_factory=lambda _index, _backend=None: capture,
            camera_sources=((0, "Test kamera"),),
            capture_interval_ms=1,
        )
        vision_worker = VisionWorker(detector_factory=lambda: detector)
        coordinator = RuntimeCoordinator(
            camera_worker=camera_worker,
            vision_worker=vision_worker,
        )
        frames = []
        vision_worker.frame_ready.connect(frames.append)

        try:
            coordinator.start_vision()
            self.assertTrue(self.wait_until(lambda: detector.is_loaded))
            coordinator.initialize_camera()
            self.assertTrue(self.wait_until(lambda: len(frames) == 1))
            coordinator.set_capture_enabled(True)
            self.assertTrue(self.wait_until(lambda: capture.read_count >= 4))
            self.assertEqual(len(frames), 1)
        finally:
            coordinator.stop()
            self.wait_until(lambda: not coordinator.running)
            coordinator.wait(1000)

    def test_camera_delivery_backpressure_keeps_only_latest_frame(self):
        capture = FakeCapture(0)
        worker = CameraCaptureWorker(
            capture_factory=lambda _index, _backend=None: capture,
            camera_sources=((0, "Test kamera"),),
            capture_interval_ms=1,
        )
        frames = []
        worker.frame_captured.connect(frames.append)

        worker.start()
        worker._capture = capture
        try:
            worker._capture_once()
            first = frames[0]
            worker._capture_once()
            worker._capture_once()

            self.assertEqual(len(frames), 1)
            self.assertIsNotNone(worker._latest_snapshot)
            self.assertGreaterEqual(
                worker._latest_snapshot.captured_at,
                first.captured_at,
            )
            latest_sequence = worker._latest_snapshot.sequence
            self.assertGreater(latest_sequence, first.sequence)

            worker.acknowledge_frame(first.sequence)
            self.assertEqual(len(frames), 2)
            self.assertIsNone(worker._latest_snapshot)
            self.assertEqual(frames[-1].sequence, latest_sequence)

            second = frames[-1]
            worker._capture_once()
            worker.acknowledge_frame(first.sequence)
            self.assertEqual(len(frames), 2)
            self.assertIsNotNone(worker._latest_snapshot)

            worker.acknowledge_frame(second.sequence)
            self.assertEqual(len(frames), 3)
            self.assertIsNone(worker._latest_snapshot)
        finally:
            worker.stop()

    def test_link_manager_and_25ms_loop_stay_in_control_thread(self):
        managers = []

        def manager_factory():
            manager = FakeCommunicationManager()
            managers.append(manager)
            return manager

        worker = ControlLinkWorker(
            manager_factory=manager_factory,
            control_interval_ms=25,
        )
        coordinator = RuntimeCoordinator(control_worker=worker)
        cycles = []
        intervals = []
        worker.cycle_ready.connect(lambda snapshot, events: cycles.append((snapshot, events)))
        worker.tick_interval_measured.connect(intervals.append)
        desired = DesiredControl(
            CommandCode.MANUAL_RATE,
            flags=ControlFlag.AZ_ENABLE | ControlFlag.EL_ENABLE,
            command_x=400,
        )

        try:
            coordinator.start_control()
            self.assertTrue(self.wait_until(lambda: len(managers) == 1))
            coordinator.configure_link((), home_after=True)
            now = time.monotonic()
            coordinator.set_control_state(
                ControlStateSnapshot(
                    operating=True,
                    phase=1,
                    gamepad_x=400,
                    created_at=now,
                    valid_until=now + 2.0,
                )
            )
            coordinator.set_link_ticking_enabled(True)
            self.assertTrue(self.wait_until(lambda: len(cycles) >= 25))

            manager = managers[0]
            owner_thread = manager.created_thread
            self.assertEqual(manager.configure_thread, owner_thread)
            self.assertTrue(all(item == owner_thread for item in manager.tick_threads))
            self.assertNotEqual(owner_thread, threading.get_ident())
            self.assertEqual(manager.desired_values[-1], desired)
            self.assertEqual(cycles[0][1], (LinkEvent("test", "worker-event"),))
            self.assertTrue(intervals)
            ordered = sorted(intervals)
            p99 = ordered[min(len(ordered) - 1, round(0.99 * len(ordered)))]
            self.assertLess(p99, 50.0)
            self.assertLess(max(intervals), 100.0)
        finally:
            coordinator.stop()
            self.wait_until(lambda: not coordinator.running)
            coordinator.wait(1000)

        self.assertEqual(managers[0].shutdown_thread, managers[0].created_thread)

    def test_stop_during_model_load_is_bounded_and_finishes_without_terminate(self):
        entered = threading.Event()
        release = threading.Event()
        detector = BlockingDetector(entered, release)
        coordinator = RuntimeCoordinator(
            vision_worker=VisionWorker(detector_factory=lambda: detector)
        )

        coordinator.start_vision()
        self.assertTrue(entered.wait(1.0))
        coordinator.stop()
        started = time.monotonic()
        self.assertFalse(coordinator.wait(20))
        self.assertLess(time.monotonic() - started, 0.10)
        release.set()
        self.assertTrue(self.wait_until(lambda: not coordinator.running))
        self.assertTrue(coordinator.wait(1000))
        self.assertNotIn(".terminate(", inspect.getsource(RuntimeCoordinator))

    def test_inference_failure_is_latched_until_next_operation(self):
        detector = FailingInferenceDetector()
        capture = FakeCapture(0)
        camera_worker = CameraCaptureWorker(
            capture_factory=lambda _index, _backend=None: capture,
            camera_sources=((0, "Test kamera"),),
            capture_interval_ms=1,
        )
        vision_worker = VisionWorker(detector_factory=lambda: detector)
        coordinator = RuntimeCoordinator(
            camera_worker=camera_worker,
            vision_worker=vision_worker,
        )
        failures = []
        frames = []
        vision_worker.inference_failed.connect(failures.append)
        vision_worker.frame_ready.connect(frames.append)

        try:
            coordinator.start_vision()
            self.assertTrue(self.wait_until(lambda: detector.is_loaded))
            coordinator.initialize_camera()
            self.assertTrue(self.wait_until(lambda: len(frames) == 1))
            coordinator.acknowledge_frame()
            coordinator.configure_operation(True, 3, 4)
            coordinator.set_capture_enabled(True)
            self.assertTrue(self.wait_until(lambda: len(failures) == 1))
            self.assertTrue(self.wait_until(lambda: capture.read_count >= 5))
            self.assertEqual(failures, ["inference-test-error"])
        finally:
            coordinator.stop()
            self.wait_until(lambda: not coordinator.running)
            coordinator.wait(1000)

    def test_model_load_failure_reports_and_stops_cleanly(self):
        detector = FailingLoadDetector()
        coordinator = RuntimeCoordinator(
            vision_worker=VisionWorker(detector_factory=lambda: detector)
        )
        failures = []
        coordinator.vision_worker.failed.connect(failures.append)

        try:
            coordinator.start_vision()
            self.assertTrue(self.wait_until(lambda: len(failures) == 1))
            self.assertEqual(failures, ["model-load-test-error"])
            self.assertTrue(coordinator.running)
        finally:
            coordinator.stop()
            self.wait_until(lambda: not coordinator.running)
            coordinator.wait(1000)

    def test_camera_read_exception_becomes_signal_lost_and_releases_in_worker(self):
        detector = FakeDetector()
        capture = RaisingCapture(0)
        camera_worker = CameraCaptureWorker(
            capture_factory=lambda _index, _backend=None: capture,
            camera_sources=((0, "Test kamera"),),
            capture_interval_ms=1,
        )
        coordinator = RuntimeCoordinator(
            camera_worker=camera_worker,
            vision_worker=VisionWorker(detector_factory=lambda: detector),
        )
        statuses = []
        coordinator.camera_status.connect(statuses.append)

        try:
            coordinator.start_vision()
            self.assertTrue(self.wait_until(lambda: detector.is_loaded))
            coordinator.initialize_camera()
            self.assertTrue(
                self.wait_until(
                    lambda: any(item.reason == "signal_lost" for item in statuses)
                )
            )
            self.assertIsNotNone(capture.release_thread)
            self.assertNotEqual(capture.release_thread, detector.load_thread)
            self.assertNotEqual(capture.release_thread, threading.get_ident())
        finally:
            coordinator.stop()
            self.wait_until(lambda: not coordinator.running)
            coordinator.wait(1000)


if __name__ == "__main__":
    unittest.main()
