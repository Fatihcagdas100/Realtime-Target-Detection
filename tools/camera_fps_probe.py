"""ArduCam/DirectShow gerçek okuma FPS ve gecikmesini uygulama dışında ölç."""

import argparse
from pathlib import Path
import statistics
import sys
import time

import cv2


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app_config import (  # noqa: E402
    CAMERA_FOURCC,
    CAMERA_HEIGHT,
    CAMERA_SOURCES,
    CAMERA_TARGET_FPS,
    CAMERA_WIDTH,
)


def _fourcc_text(value):
    code = int(value or 0)
    text = "".join(chr((code >> (8 * index)) & 0xFF) for index in range(4))
    return text.strip("\x00") or "bilinmiyor"


def _percentile(values, ratio):
    ordered = sorted(values)
    index = min(len(ordered) - 1, round((len(ordered) - 1) * ratio))
    return ordered[index]


def _open_camera():
    for index, name in CAMERA_SOURCES:
        capture = cv2.VideoCapture(index, cv2.CAP_DSHOW)
        if not capture.isOpened():
            capture.release()
            capture = cv2.VideoCapture(index)
        if not capture.isOpened():
            capture.release()
            continue

        capture.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*CAMERA_FOURCC))
        capture.set(cv2.CAP_PROP_FRAME_WIDTH, CAMERA_WIDTH)
        capture.set(cv2.CAP_PROP_FRAME_HEIGHT, CAMERA_HEIGHT)
        capture.set(cv2.CAP_PROP_FPS, CAMERA_TARGET_FPS)
        capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        return capture, index, name
    raise RuntimeError("ArduCam veya laptop kamerası açılamadı.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=float, default=10.0)
    parser.add_argument("--warmup-frames", type=int, default=10)
    args = parser.parse_args()

    capture, index, name = _open_camera()
    try:
        backend_getter = getattr(capture, "getBackendName", None)
        backend = backend_getter() if callable(backend_getter) else "bilinmiyor"
        print(
            f"kaynak={name}[{index}] backend={backend} "
            f"mod={int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))}x"
            f"{int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))} "
            f"reported_fps={capture.get(cv2.CAP_PROP_FPS):.2f} "
            f"fourcc={_fourcc_text(capture.get(cv2.CAP_PROP_FOURCC))}"
        )

        for _ in range(max(0, args.warmup_frames)):
            ok, _frame = capture.read()
            if not ok:
                raise RuntimeError("Kamera warm-up sırasında kare vermedi.")

        latencies = []
        started = time.perf_counter()
        deadline = started + max(1.0, args.seconds)
        frames = 0
        while time.perf_counter() < deadline:
            read_started = time.perf_counter()
            ok, _frame = capture.read()
            read_finished = time.perf_counter()
            if not ok:
                raise RuntimeError("Kamera ölçüm sırasında kare vermedi.")
            latencies.append((read_finished - read_started) * 1000.0)
            frames += 1

        elapsed = time.perf_counter() - started
        print(
            f"measured_fps={frames / elapsed:.2f} frames={frames} "
            f"read_median_ms={statistics.median(latencies):.2f} "
            f"read_p95_ms={_percentile(latencies, 0.95):.2f} "
            f"read_max_ms={max(latencies):.2f}"
        )
    finally:
        capture.release()


if __name__ == "__main__":
    main()
