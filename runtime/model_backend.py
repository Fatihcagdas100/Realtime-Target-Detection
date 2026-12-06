from dataclasses import dataclass
import multiprocessing
from queue import Empty, Full

import numpy as np

from app_config import MODEL_IPC_BUFFER_COUNT, MODEL_IPC_MAX_FRAME_BYTES

from .snapshots import ModelStatusSnapshot


@dataclass(frozen=True)
class ModelBackendEvent:
    kind: str
    payload: object = None
    measurement_time: float = 0.0
    generation: int = 0
    request_id: int = 0


def _model_process_main(command_queue, result_queue, frame_buffers):
    """YOLO/PyTorch'u GUI sürecinin GIL'inden tamamen ayıran child entrypoint."""
    try:
        from vision import ModelDetector

        detector = ModelDetector()
        detector.load()
        result_queue.put(
            (
                "ready",
                {
                    "device_name": "CUDA" if detector.use_half else "CPU",
                    "use_half": bool(detector.use_half),
                    "tracker_name": detector.tracker_name,
                    "confidence": float(detector.confidence),
                    "backend_name": getattr(detector, "backend_name", "Bilinmiyor"),
                    "model_path": str(getattr(detector, "loaded_model_path", "") or ""),
                    "fallback_reason": getattr(detector, "fallback_reason", None),
                },
            )
        )
    except BaseException as exc:
        result_queue.put(("load_failed", str(exc)))
        return

    while True:
        command = command_queue.get()
        kind = command[0]
        if kind == "stop":
            return
        if kind == "reset":
            try:
                detector.reset_tracker()
                result_queue.put(("reset_done",))
            except BaseException as exc:
                result_queue.put(("inference_failed", str(exc), 0, 0.0, 0, -1))
            continue
        if kind not in ("infer", "infer_shared"):
            continue

        buffer_index = -1
        if kind == "infer_shared":
            (
                _,
                buffer_index,
                frame_shape,
                frame_size,
                measurement_time,
                generation,
                request_id,
            ) = command
            frame = np.frombuffer(
                frame_buffers[buffer_index],
                dtype=np.uint8,
                count=frame_size,
            ).reshape(frame_shape)
        else:
            _, frame, measurement_time, generation, request_id = command
        try:
            output = detector.predict(frame, track=True)
            result_queue.put(
                (
                    "inference",
                    tuple(output.detections),
                    float(output.inference_ms),
                    float(measurement_time),
                    int(generation),
                    int(request_id),
                    int(buffer_index),
                    output.diagnostics,
                )
            )
        except BaseException as exc:
            result_queue.put(
                (
                    "inference_failed",
                    str(exc),
                    int(request_id),
                    float(measurement_time),
                    int(generation),
                    int(buffer_index),
                )
            )


class ProcessModelBackend:
    """Spawn sürecindeki kalıcı model/tracker için non-blocking IPC köprüsü."""

    def __init__(
        self,
        context=None,
        buffer_count=MODEL_IPC_BUFFER_COUNT,
        max_frame_bytes=MODEL_IPC_MAX_FRAME_BYTES,
    ):
        self._context = context or multiprocessing.get_context("spawn")
        self._buffer_count = max(1, int(buffer_count))
        self._max_frame_bytes = max(1, int(max_frame_bytes))
        self._commands = None
        self._results = None
        self._process = None
        self._frame_buffers = None
        self._free_buffer_indices = []
        self._inflight_buffers = {}
        self._ready = False
        self._exit_reported = False
        self._stopping = False

    @property
    def ready(self):
        return self._ready

    def start(self):
        if self._process is not None:
            return
        self._commands = self._context.Queue(maxsize=4)
        self._results = self._context.Queue(maxsize=4)
        self._frame_buffers = tuple(
            self._context.RawArray("B", self._max_frame_bytes)
            for _ in range(self._buffer_count)
        )
        self._free_buffer_indices = list(range(self._buffer_count))
        self._inflight_buffers.clear()
        self._process = self._context.Process(
            target=_model_process_main,
            args=(self._commands, self._results, self._frame_buffers),
            name="HSSModelProcess",
            daemon=True,
        )
        self._process.start()

    def submit(self, frame, measurement_time, generation, request_id):
        if not self.ready or self._commands is None:
            return False
        buffer_index = None
        try:
            if (
                isinstance(frame, np.ndarray)
                and frame.dtype == np.uint8
                and frame.ndim == 3
                and frame.nbytes <= self._max_frame_bytes
                and self._free_buffer_indices
            ):
                contiguous = np.ascontiguousarray(frame)
                buffer_index = self._free_buffer_indices.pop()
                shared_view = np.frombuffer(
                    self._frame_buffers[buffer_index],
                    dtype=np.uint8,
                    count=contiguous.size,
                ).reshape(contiguous.shape)
                np.copyto(shared_view, contiguous)
                self._commands.put_nowait(
                    (
                        "infer_shared",
                        buffer_index,
                        contiguous.shape,
                        contiguous.size,
                        measurement_time,
                        generation,
                        request_id,
                    )
                )
                self._inflight_buffers[int(request_id)] = buffer_index
            else:
                self._commands.put_nowait(
                    ("infer", frame, measurement_time, generation, request_id)
                )
            return True
        except Full:
            if buffer_index is not None:
                self._free_buffer_indices.append(buffer_index)
            return False
        except Exception:
            if (
                buffer_index is not None
                and buffer_index not in self._free_buffer_indices
            ):
                self._free_buffer_indices.append(buffer_index)
            raise

    def reset_tracker(self):
        if not self.ready or self._commands is None:
            return False
        try:
            self._commands.put_nowait(("reset",))
            return True
        except Full:
            return False

    def poll(self):
        events = []
        if self._results is not None:
            while True:
                try:
                    raw = self._results.get_nowait()
                except Empty:
                    break
                kind = raw[0]
                if kind == "ready":
                    status = raw[1]
                    self._ready = True
                    events.append(
                        ModelBackendEvent(
                            "ready",
                            ModelStatusSnapshot(
                                device_name=status["device_name"],
                                use_half=status["use_half"],
                                tracker_name=status["tracker_name"],
                                confidence=status["confidence"],
                                backend_name=status.get("backend_name", "Bilinmiyor"),
                                model_path=status.get("model_path", ""),
                                fallback_reason=status.get("fallback_reason"),
                            ),
                        )
                    )
                elif kind == "load_failed":
                    self._exit_reported = True
                    events.append(ModelBackendEvent("load_failed", raw[1]))
                elif kind == "inference":
                    self._release_buffer(raw[5], raw[6])
                    events.append(
                        ModelBackendEvent(
                            "inference",
                            (raw[1], raw[2], raw[7]),
                            measurement_time=raw[3],
                            generation=raw[4],
                            request_id=raw[5],
                        )
                    )
                elif kind == "inference_failed":
                    self._release_buffer(raw[2], raw[5])
                    events.append(
                        ModelBackendEvent(
                            "inference_failed",
                            raw[1],
                            request_id=raw[2],
                            measurement_time=raw[3],
                            generation=raw[4],
                        )
                    )

        if (
            self._process is not None
            and not self._process.is_alive()
            and not self._exit_reported
            and not self._stopping
        ):
            self._exit_reported = True
            if not self._ready:
                events.append(
                    ModelBackendEvent(
                        "load_failed",
                        f"Model süreci beklenmedik biçimde durdu (kod {self._process.exitcode}).",
                    )
                )
            else:
                events.append(
                    ModelBackendEvent(
                        "inference_failed",
                        f"Model süreci beklenmedik biçimde durdu (kod {self._process.exitcode}).",
                    )
                )
        return events

    def _release_buffer(self, request_id, buffer_index):
        expected = self._inflight_buffers.pop(int(request_id), None)
        if expected is None:
            return
        index = int(buffer_index)
        if index != expected:
            index = expected
        if index not in self._free_buffer_indices:
            self._free_buffer_indices.append(index)

    def stop(self, timeout_seconds=0.75):
        self._stopping = True
        self._ready = False
        if self._process is not None and self._process.is_alive():
            try:
                self._commands.put_nowait(("stop",))
            except Full:
                pass
            self._process.join(timeout_seconds)
            if self._process.is_alive():
                self._process.terminate()
                self._process.join(timeout_seconds)
        for queue in (self._commands, self._results):
            if queue is not None:
                queue.cancel_join_thread()
                queue.close()
        self._process = None
        self._commands = None
        self._results = None
        self._frame_buffers = None
        self._free_buffer_indices.clear()
        self._inflight_buffers.clear()


class InlineModelBackend:
    """Birim testleri için aynı arayüzü kullanan, süreç açmayan backend."""

    def __init__(self, detector_factory):
        self._detector_factory = detector_factory
        self._detector = None
        self._events = []

    @property
    def ready(self):
        return bool(self._detector and self._detector.is_loaded)

    def start(self):
        try:
            self._detector = self._detector_factory()
            self._detector.load()
            self._events.append(
                ModelBackendEvent(
                    "ready",
                    ModelStatusSnapshot(
                        device_name="CUDA" if self._detector.use_half else "CPU",
                        use_half=bool(self._detector.use_half),
                        tracker_name=self._detector.tracker_name,
                        confidence=float(self._detector.confidence),
                        backend_name=getattr(
                            self._detector, "backend_name", "Bilinmiyor"
                        ),
                        model_path=str(
                            getattr(self._detector, "loaded_model_path", "") or ""
                        ),
                        fallback_reason=getattr(
                            self._detector, "fallback_reason", None
                        ),
                    ),
                )
            )
        except Exception as exc:
            self._detector = None
            self._events.append(ModelBackendEvent("load_failed", str(exc)))

    def submit(self, frame, measurement_time, generation, request_id):
        if not self.ready:
            return False
        try:
            output = self._detector.predict(frame, track=True)
            self._events.append(
                ModelBackendEvent(
                    "inference",
                    (
                        tuple(output.detections),
                        float(output.inference_ms),
                        output.diagnostics,
                    ),
                    measurement_time=measurement_time,
                    generation=generation,
                    request_id=request_id,
                )
            )
        except Exception as exc:
            self._events.append(
                ModelBackendEvent(
                    "inference_failed",
                    str(exc),
                    measurement_time=measurement_time,
                    generation=generation,
                    request_id=request_id,
                )
            )
        return True

    def reset_tracker(self):
        if self.ready:
            self._detector.reset_tracker()
            return True
        return False

    def poll(self):
        events = self._events
        self._events = []
        return events

    def stop(self, timeout_seconds=0.0):
        self._detector = None
        self._events = []
