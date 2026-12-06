from .protocol import FRAME_SIZE, MAGIC, Frame, ProtocolError


class FrameStreamParser:
    """Parçalı ve gürültülü seri akıştan geçerli 24 baytlık paketleri çıkarır."""

    def __init__(self):
        self._buffer = bytearray()
        self.discarded_frames = 0

    def reset(self):
        self._buffer.clear()
        self.discarded_frames = 0

    def feed(self, data: bytes):
        self._buffer.extend(data)
        frames = []

        while True:
            start = self._buffer.find(MAGIC)
            if start < 0:
                keep = 1 if self._buffer[-1:] == MAGIC[:1] else 0
                if keep:
                    self._buffer[:] = self._buffer[-1:]
                else:
                    self._buffer.clear()
                break
            if start:
                del self._buffer[:start]
            if len(self._buffer) < FRAME_SIZE:
                break

            candidate = bytes(self._buffer[:FRAME_SIZE])
            try:
                frame = Frame.decode(candidate)
            except ProtocolError:
                self.discarded_frames += 1
                del self._buffer[0]
                continue

            frames.append(frame)
            del self._buffer[:FRAME_SIZE]

        return frames
