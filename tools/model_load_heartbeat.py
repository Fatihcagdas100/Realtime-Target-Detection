"""Gerçek model yüklemesi sırasında ana Qt event-loop gecikmesini ölçer."""

import argparse
import multiprocessing
import sys
import time
from pathlib import Path

import numpy as np
from PyQt5.QtCore import QCoreApplication, QTimer, Qt


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from runtime import RuntimeCoordinator


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--stop-after-ms", type=int)
    args = parser.parse_args()
    application = QCoreApplication([])
    runtime = RuntimeCoordinator()
    gaps = []
    last_heartbeat = time.perf_counter()
    started_at = last_heartbeat
    result = {"status": "timeout"}
    timings = {"inference_started_at": None, "inference_roundtrip_ms": None}

    def heartbeat():
        nonlocal last_heartbeat
        now = time.perf_counter()
        gaps.append((now - last_heartbeat) * 1000.0)
        last_heartbeat = now

    def finish(status):
        if result["status"] != "timeout" or not runtime.running:
            return
        result["status"] = status
        runtime.stop()

    def request_inference(_status):
        timings["inference_started_at"] = time.perf_counter()
        runtime.request_inference(
            np.zeros((640, 640, 3), dtype=np.uint8),
            time.monotonic(),
            1,
        )

    def inference_ready(_output, _measured_at, _generation):
        timings["inference_roundtrip_ms"] = (
            time.perf_counter() - timings["inference_started_at"]
        ) * 1000.0
        finish("ready")

    heartbeat_timer = QTimer()
    heartbeat_timer.setTimerType(Qt.PreciseTimer)
    heartbeat_timer.setInterval(20)
    heartbeat_timer.timeout.connect(heartbeat)
    heartbeat_timer.start()

    runtime.vision_worker.model_ready.connect(request_inference)
    runtime.vision_worker.inference_ready.connect(inference_ready)
    runtime.vision_worker.inference_failed.connect(
        lambda message: finish(f"failed:{message}")
    )
    runtime.vision_worker.failed.connect(lambda message: finish(f"failed:{message}"))
    runtime.all_stopped.connect(application.quit)
    QTimer.singleShot(30000, lambda: finish("timeout"))
    runtime.start_vision()
    if args.stop_after_ms is not None:
        QTimer.singleShot(args.stop_after_ms, lambda: finish("stopped"))
    application.exec_()

    elapsed_ms = (time.perf_counter() - started_at) * 1000.0
    max_gap_ms = max(gaps) if gaps else -1.0
    print(f"result={result['status']}")
    print(f"elapsed_ms={elapsed_ms:.1f}")
    print(f"heartbeat_count={len(gaps)}")
    print(f"heartbeat_max_gap_ms={max_gap_ms:.1f}")
    print(f"heartbeat_gaps_over_100ms={sum(gap > 100.0 for gap in gaps)}")
    inference_roundtrip = timings["inference_roundtrip_ms"]
    print(
        "inference_roundtrip_ms="
        + (f"{inference_roundtrip:.1f}" if inference_roundtrip is not None else "n/a")
    )
    accepted_status = "stopped" if args.stop_after_ms is not None else "ready"
    return 0 if result["status"] == accepted_status and max_gap_ms < 100.0 else 1


if __name__ == "__main__":
    multiprocessing.freeze_support()
    raise SystemExit(main())
