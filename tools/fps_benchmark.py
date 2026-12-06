"""Donanım gerektirmeyen tekrar edilebilir HSS görüntü hattı mikro benchmark'ı."""

import argparse
import multiprocessing
from pathlib import Path
import pickle
import statistics
import sys
import time

import cv2
import numpy as np


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from control import BalloonAssignment, ControlIntent, PhaseDecision  # noqa: E402
from runtime.model_backend import ProcessModelBackend  # noqa: E402
from vision import Detection, FrameRenderer  # noqa: E402


def _percentile(values, ratio):
    ordered = sorted(values)
    index = min(len(ordered) - 1, round((len(ordered) - 1) * ratio))
    return ordered[index]


def _report(name, values):
    print(
        f"{name}: median={statistics.median(values):.3f} ms "
        f"p95={_percentile(values, 0.95):.3f} ms "
        f"mean={statistics.fmean(values):.3f} ms"
    )


def _timed(callable_, iterations, warmup=10):
    for _ in range(warmup):
        callable_()
    values = []
    for _ in range(iterations):
        started = time.perf_counter()
        callable_()
        values.append((time.perf_counter() - started) * 1000.0)
    return values


def _fixture():
    detections = [
        Detection(1, "kirmizi_f16", 0.90, (110, 90, 330, 230), (220, 160), 1),
        Detection(4, "camgobegi_helikopter", 0.88, (480, 100, 700, 250), (590, 175), 2),
        Detection(2, "kirmizi_iha", 0.85, (820, 80, 1030, 220), (925, 150), 3),
        Detection(6, "kirmizi_balon", 0.92, (185, 310, 255, 390), (220, 350), 4),
        Detection(6, "kirmizi_balon", 0.91, (555, 320, 625, 400), (590, 360), 5),
        Detection(6, "kirmizi_balon", 0.89, (890, 300, 960, 380), (925, 340), 6),
    ]
    assignments = [
        BalloonAssignment(detections[3], detections[0]),
        BalloonAssignment(detections[4], detections[1]),
        BalloonAssignment(detections[5], detections[2]),
    ]
    decision = PhaseDecision(
        intent=ControlIntent(aim_point=detections[3].center),
        selected=detections[3],
        assignments=assignments,
    )
    return detections, decision


def benchmark_cpu(iterations):
    frame = np.zeros((720, 1280, 3), dtype=np.uint8)
    detections, decision = _fixture()
    renderer = FrameRenderer()

    _report("frame.copy", _timed(frame.copy, iterations))
    _report(
        "pickle.dumps(protocol=5)",
        _timed(lambda: pickle.dumps(frame, protocol=5), iterations),
    )
    _report(
        "BGR->RGB + deep copy",
        _timed(lambda: cv2.cvtColor(frame, cv2.COLOR_BGR2RGB).copy(), iterations),
    )
    _report(
        "renderer phase-3",
        _timed(lambda: renderer.render(frame, detections, 4, decision), iterations),
    )
    _report(
        "renderer YTNK6",
        _timed(lambda: renderer.render(frame, detections, 5, decision), iterations),
    )


def benchmark_model(iterations):
    frame = np.zeros((720, 1280, 3), dtype=np.uint8)
    backend = ProcessModelBackend()
    backend.start()
    try:
        deadline = time.monotonic() + 30.0
        while time.monotonic() < deadline:
            events = backend.poll()
            if any(event.kind == "load_failed" for event in events):
                raise RuntimeError(str(events[-1].payload))
            if backend.ready:
                break
            time.sleep(0.005)
        if not backend.ready:
            raise TimeoutError("Model 30 saniyede hazır olmadı.")

        values = []
        for request_id in range(1, iterations + 6):
            started = time.perf_counter()
            while not backend.submit(frame, time.monotonic(), 1, request_id):
                backend.poll()
                time.sleep(0.001)
            while True:
                events = backend.poll()
                event = next(
                    (item for item in events if item.request_id == request_id),
                    None,
                )
                if event is not None:
                    if event.kind != "inference":
                        raise RuntimeError(str(event.payload))
                    break
                time.sleep(0.0005)
            if request_id > 5:
                values.append((time.perf_counter() - started) * 1000.0)
        _report("model process roundtrip", values)
    finally:
        backend.stop()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iterations", type=int, default=100)
    parser.add_argument("--skip-model", action="store_true")
    args = parser.parse_args()
    benchmark_cpu(max(10, args.iterations))
    if not args.skip_model:
        benchmark_model(max(10, min(args.iterations, 100)))


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
