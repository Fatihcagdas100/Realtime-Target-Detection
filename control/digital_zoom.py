import cv2


class DigitalZoom:
    """Aşama-1 için nişangah noktasını sabit tutan yazılımsal zoom."""

    def __init__(
        self,
        levels=(1.0, 1.5, 2.0, 3.0),
        zoom_in_button=None,
        zoom_out_button=None,
        anchor_normalized=(0.5, 0.5),
    ):
        self.levels = tuple(levels)
        self.zoom_in_button = zoom_in_button
        self.zoom_out_button = zoom_out_button
        anchor_x, anchor_y = anchor_normalized
        if not 0.0 <= anchor_x <= 1.0 or not 0.0 <= anchor_y <= 1.0:
            raise ValueError("Zoom ankrajı 0..1 aralığında olmalı.")
        self.anchor_normalized = (float(anchor_x), float(anchor_y))
        self.level_index = 0

    def set_anchor_normalized(self, value):
        anchor_x, anchor_y = value
        if not 0.0 <= anchor_x <= 1.0 or not 0.0 <= anchor_y <= 1.0:
            raise ValueError("Zoom ankrajı 0..1 aralığında olmalı.")
        self.anchor_normalized = (float(anchor_x), float(anchor_y))

    @property
    def factor(self):
        return self.levels[self.level_index]

    def zoom_in(self):
        self.level_index = min(self.level_index + 1, len(self.levels) - 1)
        return self.factor

    def zoom_out(self):
        self.level_index = max(self.level_index - 1, 0)
        return self.factor

    def reset(self):
        self.level_index = 0

    def apply(self, frame):
        if self.factor <= 1.0:
            return frame

        height, width = frame.shape[:2]
        crop_width = max(1, round(width / self.factor))
        crop_height = max(1, round(height / self.factor))
        anchor_x = self.anchor_normalized[0] * width
        anchor_y = self.anchor_normalized[1] * height
        # Ankraj altındaki sahne noktası zoom sonrasında da aynı ekran pikselinde
        # kalır. Böylece kalibre edilmiş lazer/nişangah zoom sırasında kaymaz.
        x1 = round(anchor_x * (1.0 - 1.0 / self.factor))
        y1 = round(anchor_y * (1.0 - 1.0 / self.factor))
        x1 = max(0, min(x1, width - crop_width))
        y1 = max(0, min(y1, height - crop_height))
        crop = frame[y1 : y1 + crop_height, x1 : x1 + crop_width]
        return cv2.resize(crop, (width, height), interpolation=cv2.INTER_LINEAR)
