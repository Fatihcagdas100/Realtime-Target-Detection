"""ArduCam + gercek model + worker hattinin uctan uca FPS'ini MCU olmadan olc."""

import argparse
import multiprocessing
from pathlib import Path
import statistics
import sys
import time

from PyQt5.QtCore import QCoreApplication, QTimer


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from runtime import RuntimeCoordinator  # noqa: E402


def _summary(name, timestamps):
    intervals = [
        right - left for left, right in zip(timestamps, timestamps[1:])
        if right > left
    ]
    if not intervals:
        print(f"{name}=olculemedi")
        return
    ordered = sorted(intervals)
    p95 = ordered[min(len(ordered) - 1, round((len(ordered) - 1) * 0.95))]
    print(
        f"{name}_fps={1.0 / statistics.fmean(intervals):.2f} "
        f"frames={len(timestamps)} interval_p50_ms="
        f"{statistics.median(intervals) * 1000.0:.2f} "
        f"interval_p95_ms={p95 * 1000.0:.2f}"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=float, default=10.0)
    args = parser.parse_args()

    app = QCoreApplication.instance() or QCoreApplication([])
    runtime = RuntimeCoordinator()
    display_times = []
    vision_times = []
    processing_latencies = []
    end_to_end_latencies = []
    started_at = None
    stopping = False

    def stop_probe(message=None):
        nonlocal stopping
        if stopping:
            return
        stopping = True
        if message:
            print(message)
        runtime.stop()
        QTimer.singleShot(3000, app.quit)

    def on_model_ready(status):
        print(
            f"model={status.backend_name} tracker={status.tracker_name} "
            f"device={status.device_name} path={status.model_path}"
        )
        if status.fallback_reason:
            print(f"fallback={status.fallback_reason}")
        runtime.initialize_camera()

    def on_camera_status(status):
        nonlocal started_at
        if not status.available or started_at is not None:
            if not status.available:
                stop_probe(f"camera_error={status.reason}")
            return
        print(
            f"camera={status.source_name}[{status.source_index}] "
            f"{status.width}x{status.height} {status.fps:.2f}FPS "
            f"{status.backend_name}/{status.fourcc}"
        )
        started_at = time.monotonic()
        runtime.configure_operation(True, 3, 1)
        runtime.set_capture_enabled(True)
        QTimer.singleShot(round(max(1.0, args.seconds) * 1000), stop_probe)

    def on_frame(_snapshot):
        if started_at is not None:
            display_times.append(time.monotonic())
        runtime.acknowledge_frame()

    def on_vision(snapshot):
        now = time.monotonic()
        vision_times.append(now)
        processing_latencies.append(
            (snapshot.inference_finished_at - snapshot.captured_at) * 1000.0
        )
        end_to_end_latencies.append((now - snapshot.captured_at) * 1000.0)

    runtime.vision_worker.model_ready.connect(on_model_ready)
    runtime.camera_status.connect(on_camera_status)
    runtime.vision_worker.frame_ready.connect(on_frame)
    runtime.vision_worker.snapshot_ready.connect(on_vision)
    runtime.vision_worker.inference_failed.connect(
        lambda message: stop_probe(f"inference_error={message}")
    )
    runtime.worker_failed.connect(
        lambda worker, message: stop_probe(f"worker_error={worker}:{message}")
    )
    runtime.all_stopped.connect(app.quit)

    QTimer.singleShot(45000, lambda: stop_probe("startup_timeout=45s"))
    runtime.start_vision()
    app.exec_()
    runtime.wait(3000)

    _summary("display_ready", display_times)
    _summary("vision", vision_times)
    if processing_latencies:
        ordered_processing = sorted(processing_latencies)
        processing_p95 = ordered_processing[
            min(
                len(ordered_processing) - 1,
                round((len(ordered_processing) - 1) * 0.95),
            )
        ]
        print(
            f"capture_to_inference_p50_ms={statistics.median(processing_latencies):.2f} "
            f"capture_to_inference_p95_ms={processing_p95:.2f} "
            f"capture_to_gui_p50_ms={statistics.median(end_to_end_latencies):.2f}"
        )


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
