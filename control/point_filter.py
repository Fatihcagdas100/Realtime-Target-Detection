"""Hız tahmini olmayan, boyut ve sıçrama kapılı hareketli medyan.

Lazer açıkken balon görünmez; nişan, balonun üstündeki hedefin (askı) son
birkaç karedeki konumunun medyanıyla taşınır. Hız tahmini/öngörü yoktur:
ölçüm gelmediğinde nokta yerinde kalır, ileri doğru sürüklenmez.

- Kutu genişliği o anki medyan genişlikten ``size_tolerance`` oranından fazla
  saparsa x noktası, yüksekliği saparsa y noktası o karede alınmaz (lazer
  parlaması kutuyu büyütür). Boyut geçmişi her karede güncellendiği için
  kalıcı boyut değişimi birkaç kare sonra kabul edilir.
- Medyandan fiziksel olmayan uzaklıktaki nokta aykırı sayılır; art arda
  ``max_outliers`` kez gelirse hedefin gerçekten yer değiştirdiği kabul
  edilip ortalama yeniden başlatılır.
"""

from collections import deque
import math
import statistics


class MovingMedianTrack:
    def __init__(
        self,
        window=5,
        size_tolerance=0.30,
        reset_gap_seconds=0.50,
        gate_scale=1.0,
        gate_min_px=12.0,
        max_outliers=3,
    ):
        self.window = max(1, int(window))
        self.size_tolerance = float(size_tolerance)
        self.reset_gap_seconds = float(reset_gap_seconds)
        self.gate_scale = float(gate_scale)
        self.gate_min_px = float(gate_min_px)
        self.max_outliers = max(1, int(max_outliers))
        self.reset()

    def reset(self):
        self._xs = deque(maxlen=self.window)
        self._ys = deque(maxlen=self.window)
        self._widths = deque(maxlen=self.window)
        self._heights = deque(maxlen=self.window)
        self.last_time = None
        self.last_update_time = None
        self._outliers = 0

    @property
    def initialized(self):
        return self.last_time is not None

    @property
    def position(self):
        return (statistics.median(self._xs), statistics.median(self._ys))

    @property
    def size(self):
        return (statistics.median(self._widths), statistics.median(self._heights))

    def _start(self, detection, timestamp, point):
        self.reset()
        self._xs.append(float(point[0]))
        self._ys.append(float(point[1]))
        self._widths.append(float(detection.width))
        self._heights.append(float(detection.height))
        self.last_time = timestamp
        self.last_update_time = timestamp

    def update(self, detection, timestamp, point=None):
        """Ölçümü işler; en az bir eksen alındıysa True döner."""

        point = detection.center if point is None else point
        if not self.initialized:
            self._start(detection, timestamp, point)
            return True
        dt = timestamp - self.last_time
        if dt <= 0.0:
            return False
        if dt > self.reset_gap_seconds:
            self._start(detection, timestamp, point)
            return True

        width, height = self.size
        center_x, center_y = self.position
        gate = max(self.gate_scale * max(width, height), self.gate_min_px)
        self.last_time = timestamp
        if math.hypot(point[0] - center_x, point[1] - center_y) > gate:
            self._outliers += 1
            if self._outliers >= self.max_outliers:
                self._start(detection, timestamp, point)
                return True
            return False
        self._outliers = 0

        width_ok = abs(detection.width - width) <= self.size_tolerance * width
        height_ok = abs(detection.height - height) <= self.size_tolerance * height
        self._widths.append(float(detection.width))
        self._heights.append(float(detection.height))
        if width_ok:
            self._xs.append(float(point[0]))
        if height_ok:
            self._ys.append(float(point[1]))
        accepted = width_ok or height_ok
        if accepted:
            self.last_update_time = timestamp
        return accepted
