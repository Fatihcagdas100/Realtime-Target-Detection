from pathlib import Path
from collections import OrderedDict

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from control.types import PhaseDecision


CLASS_LABELS = {
    0: "FÜZE",
    1: "F-16",
    2: "İHA",
    3: "HELİKOPTER",
    4: "HELİKOPTER",
    5: "F-16",
}


class FrameRenderer:
    FRIEND_COLOR = (255, 190, 30)  # BGR, açık mavi
    ENEMY_COLOR = (35, 35, 235)
    BALLOON_COLOR = (20, 20, 255)
    TRACK_COLOR = (30, 210, 255)
    UNASSIGNED_COLOR = (20, 190, 255)
    STAGE_3_FRIEND_BOX_THICKNESS = 2
    STAGE_3_UNASSIGNED_BOX_THICKNESS = 2
    ABILITY_6_BOX_THICKNESS = 3

    def __init__(self, font_size=13):
        self.font_size = font_size
        self.font = self._load_font(font_size)
        self.emphasis_font = self._load_font(font_size + 2, bold=True)
        self._label_cache = OrderedDict()
        self._label_cache_limit = 256

    def render(self, frame, detections, phase, decision=None):
        decision = decision or PhaseDecision()
        output = frame.copy()
        labels = []
        if phase == 3:
            self._render_stage_2(output, detections, labels)
        elif phase == 4:
            self._render_stage_3(output, detections, decision, labels)
        elif phase == 2:
            self._render_tracking(output, decision, labels)
        elif phase == 5:
            self._render_ability_6(output, detections, decision, labels)

        self._draw_control_centers(output, decision)
        self._draw_unicode_labels(output, labels)
        return output

    @staticmethod
    def _draw_control_centers(frame, decision):
        """Ham bbox merkezi ve filtrelenmiş motor hedefini görünür kılar."""
        if decision.selected is None:
            return
        raw = tuple(int(value) for value in decision.selected.center)
        cv2.circle(frame, raw, 3, (255, 255, 255), -1, cv2.LINE_AA)
        cv2.circle(frame, raw, 4, (20, 20, 20), 1, cv2.LINE_AA)
        aim = decision.intent.aim_point
        if aim is not None and np.linalg.norm(np.asarray(aim) - np.asarray(raw)) >= 3:
            aim = tuple(int(value) for value in aim)
            cv2.circle(frame, aim, 5, (30, 210, 255), 1, cv2.LINE_AA)

    def _render_stage_2(self, frame, detections, labels):
        overlay = frame.copy()
        for detection in detections:
            if detection.is_balloon:
                continue

            color = self.FRIEND_COLOR if detection.is_friendly else self.ENEMY_COLOR
            cv2.rectangle(
                overlay,
                detection.box[:2],
                detection.box[2:],
                color,
                1,
                cv2.LINE_AA,
            )
            labels.append(
                (
                    self._label_with_id(
                        CLASS_LABELS.get(detection.class_id, "HEDEF"),
                        detection,
                    ),
                    detection.box,
                    color,
                )
            )

        cv2.addWeighted(overlay, 0.55, frame, 0.45, 0, frame)

        for detection in detections:
            if not detection.is_balloon:
                continue
            cv2.rectangle(
                frame,
                detection.box[:2],
                detection.box[2:],
                self.BALLOON_COLOR,
                3,
                cv2.LINE_AA,
            )
            labels.append(
                (
                    self._label_with_id("HEDEF", detection),
                    detection.box,
                    self.BALLOON_COLOR,
                )
            )

    def _render_stage_3(self, frame, detections, decision, labels):
        overlay = frame.copy()
        enemy_boxes = []
        enemy_relationships = []
        assignments_by_balloon = {
            self._detection_key(item.balloon): item for item in decision.assignments
        }

        for detection in detections:
            if detection.is_balloon:
                assignment = assignments_by_balloon.get(self._detection_key(detection))
                if assignment is None:
                    cv2.rectangle(
                        frame,
                        detection.box[:2],
                        detection.box[2:],
                        self.UNASSIGNED_COLOR,
                        self.STAGE_3_UNASSIGNED_BOX_THICKNESS,
                        cv2.LINE_AA,
                    )
                    labels.append(
                        (
                            self._label_with_id("EŞLEŞMEMİŞ BALON", detection),
                            detection.box,
                            self.UNASSIGNED_COLOR,
                            True,
                        )
                    )
                    continue
                friendly = assignment.is_friendly
                label = "DOST" if friendly else "DÜŞMAN"
                color = self.FRIEND_COLOR if friendly else self.ENEMY_COLOR
                emphasized = False
                # AŞAMA 3 KONTROL: İmha edilmeye çalışılan balonu ID'siyle ayırt et.
                if (
                    not friendly
                    and decision.selected is not None
                    and self._detection_key(detection)
                    == self._detection_key(decision.selected)
                ):
                    label = (
                        f"İMHA HEDEFİ ID:{detection.track_id}"
                        if detection.track_id is not None
                        else "İMHA HEDEFİ"
                    )
                    emphasized = True
                if friendly:
                    self._draw_relationship(
                        overlay,
                        assignment.owner,
                        detection,
                        color,
                        True,
                        self.STAGE_3_FRIEND_BOX_THICKNESS,
                    )
                    self._draw_dashed_rectangle(
                        overlay,
                        detection.box,
                        color,
                        self.STAGE_3_FRIEND_BOX_THICKNESS,
                    )
                else:
                    enemy_relationships.append((assignment.owner, detection))
                    enemy_boxes.append(detection.box)
                labels.append(
                    (
                        label if emphasized else self._label_with_id(label, detection),
                        detection.box,
                        color,
                        emphasized,
                    )
                )
                continue

            friendly = detection.is_friendly
            label = "DOST" if friendly else "DÜŞMAN"
            color = self.FRIEND_COLOR if friendly else self.ENEMY_COLOR
            if friendly:
                self._draw_dashed_rectangle(
                    overlay,
                    detection.box,
                    color,
                    self.STAGE_3_FRIEND_BOX_THICKNESS,
                )
            else:
                enemy_boxes.append(detection.box)
            labels.append((self._label_with_id(label, detection), detection.box, color))

        cv2.addWeighted(overlay, 0.58, frame, 0.42, 0, frame)

        for box in enemy_boxes:
            cv2.rectangle(frame, box[:2], box[2:], self.ENEMY_COLOR, 1, cv2.LINE_AA)
        for owner, balloon in enemy_relationships:
            self._draw_relationship(frame, owner, balloon, self.ENEMY_COLOR, False)

    def _render_tracking(self, frame, decision, labels):
        if decision.selected is None:
            return
        cv2.rectangle(
            frame,
            decision.selected.box[:2],
            decision.selected.box[2:],
            self.TRACK_COLOR,
            1,
            cv2.LINE_AA,
        )
        labels.append(
            (
                self._label_with_id("TAKİP", decision.selected),
                decision.selected.box,
                self.TRACK_COLOR,
            )
        )

    def _render_ability_6(self, frame, detections, decision, labels):
        """YTNK6: belirgin sınıflandırma ve hedef-balon eşleştirmesi."""
        assignments_by_balloon = {
            self._detection_key(item.balloon): item for item in decision.assignments
        }

        # Eşleştirme çizgileri kutuların altında, ince ve yüksek kontrastlıdır.
        for assignment in decision.assignments:
            color = self.FRIEND_COLOR if assignment.is_friendly else self.ENEMY_COLOR
            start = (
                (assignment.owner.box[0] + assignment.owner.box[2]) // 2,
                assignment.owner.box[3],
            )
            end = (
                (assignment.balloon.box[0] + assignment.balloon.box[2]) // 2,
                assignment.balloon.box[1],
            )
            cv2.line(frame, start, end, (8, 10, 14), 2, cv2.LINE_AA)
            cv2.line(frame, start, end, color, 1, cv2.LINE_AA)

        for detection in detections:
            if detection.is_balloon:
                assignment = assignments_by_balloon.get(
                    self._detection_key(detection)
                )
                if assignment is None:
                    color = self.UNASSIGNED_COLOR
                    label = "EŞLEŞMEMİŞ BALON"
                    friendly = False
                else:
                    friendly = assignment.is_friendly
                    color = self.FRIEND_COLOR if friendly else self.ENEMY_COLOR
                    label = "DOST BALON" if friendly else "DÜŞMAN BALON"
            else:
                friendly = detection.is_friendly
                color = self.FRIEND_COLOR if friendly else self.ENEMY_COLOR
                side = "DOST" if friendly else "DÜŞMAN"
                label = f"{side} {CLASS_LABELS.get(detection.class_id, 'HEDEF')}"

            if friendly:
                self._draw_dashed_rectangle(
                    frame,
                    detection.box,
                    color,
                    self.ABILITY_6_BOX_THICKNESS,
                )
            else:
                cv2.rectangle(
                    frame,
                    detection.box[:2],
                    detection.box[2:],
                    color,
                    self.ABILITY_6_BOX_THICKNESS,
                    cv2.LINE_AA,
                )
            labels.append(
                (
                    self._label_with_id(label, detection),
                    detection.box,
                    color,
                    True,
                )
            )

    def _draw_relationship(self, overlay, owner, balloon, color, dashed, thickness=1):
        start = ((owner.box[0] + owner.box[2]) // 2, owner.box[3])
        end = ((balloon.box[0] + balloon.box[2]) // 2, balloon.box[1])
        if dashed:
            self._draw_dashed_line(overlay, start, end, color, thickness)
        else:
            cv2.line(overlay, start, end, color, thickness, cv2.LINE_AA)

    def _draw_dashed_rectangle(self, image, box, color, thickness):
        x1, y1, x2, y2 = box
        self._draw_dashed_line(image, (x1, y1), (x2, y1), color, thickness)
        self._draw_dashed_line(image, (x2, y1), (x2, y2), color, thickness)
        self._draw_dashed_line(image, (x2, y2), (x1, y2), color, thickness)
        self._draw_dashed_line(image, (x1, y2), (x1, y1), color, thickness)

    @staticmethod
    def _draw_dashed_line(image, start, end, color, thickness, dash=8, gap=6):
        start_array = np.array(start, dtype=float)
        end_array = np.array(end, dtype=float)
        vector = end_array - start_array
        length = float(np.linalg.norm(vector))
        if length == 0:
            return
        direction = vector / length
        position = 0.0
        while position < length:
            segment_end = min(position + dash, length)
            point_a = tuple(np.rint(start_array + direction * position).astype(int))
            point_b = tuple(np.rint(start_array + direction * segment_end).astype(int))
            cv2.line(image, point_a, point_b, color, thickness, cv2.LINE_AA)
            position += dash + gap

    def _draw_unicode_labels(self, frame, labels):
        if not labels:
            return
        for item in labels:
            text, box, bgr_color = item[:3]
            emphasized = len(item) > 3 and item[3]
            x = max(2, box[0])
            sprite, alpha = self._label_sprite(text, bgr_color, emphasized)
            if emphasized:
                y = max(2, box[1] - sprite.shape[0] - 1)
            else:
                y = max(2, box[1] - self.font_size - 3)
            self._blend_sprite(frame, sprite, alpha, x, y)

    def _label_sprite(self, text, bgr_color, emphasized):
        key = (text, tuple(bgr_color), bool(emphasized))
        cached = self._label_cache.pop(key, None)
        if cached is not None:
            self._label_cache[key] = cached
            return cached

        font = self.emphasis_font if emphasized else self.font
        probe = Image.new("RGBA", (1, 1), (0, 0, 0, 0))
        bounds = ImageDraw.Draw(probe).textbbox((0, 0), text, font=font)
        text_width = max(1, bounds[2] - bounds[0])
        text_height = max(1, bounds[3] - bounds[1])
        rgb_color = (bgr_color[2], bgr_color[1], bgr_color[0], 255)

        if emphasized:
            image = Image.new(
                "RGBA",
                (text_width + 9, text_height + 7),
                (7, 9, 13, 255),
            )
            drawer = ImageDraw.Draw(image)
            drawer.rectangle(
                (0, 0, text_width + 8, text_height + 6),
                outline=rgb_color,
                width=1,
            )
            drawer.text((4, 2), text, font=font, fill=rgb_color)
        else:
            width = text_width + 3
            height = text_height + 3
            image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            drawer = ImageDraw.Draw(image)
            origin = (1 - bounds[0], 1 - bounds[1])
            drawer.text(
                (origin[0] + 1, origin[1] + 1),
                text,
                font=font,
                fill=(0, 0, 0, 255),
            )
            drawer.text(origin, text, font=font, fill=rgb_color)

        rgba = np.asarray(image)
        sprite = np.ascontiguousarray(rgba[:, :, :3][:, :, ::-1])
        alpha = np.ascontiguousarray(rgba[:, :, 3])
        value = (sprite, alpha)
        self._label_cache[key] = value
        while len(self._label_cache) > self._label_cache_limit:
            self._label_cache.popitem(last=False)
        return value

    @staticmethod
    def _blend_sprite(frame, sprite, alpha, x, y):
        frame_height, frame_width = frame.shape[:2]
        x1 = max(0, int(x))
        y1 = max(0, int(y))
        x2 = min(frame_width, x1 + sprite.shape[1])
        y2 = min(frame_height, y1 + sprite.shape[0])
        if x1 >= x2 or y1 >= y2:
            return

        source = sprite[: y2 - y1, : x2 - x1]
        mask = alpha[: y2 - y1, : x2 - x1, None].astype(np.uint16)
        target = frame[y1:y2, x1:x2]
        blended = (
            source.astype(np.uint16) * mask
            + target.astype(np.uint16) * (255 - mask)
            + 127
        ) // 255
        target[:] = blended.astype(np.uint8)

    @staticmethod
    def _detection_key(detection):
        return detection.track_id, detection.class_id, detection.box

    @staticmethod
    def _label_with_id(label, detection):
        if detection.track_id is None:
            return label
        return f"{label} #{detection.track_id}"

    @staticmethod
    def _load_font(size, bold=False):
        candidates = (
            [
                Path("C:/Windows/Fonts/segoeuib.ttf"),
                Path("C:/Windows/Fonts/arialbd.ttf"),
            ]
            if bold
            else [
                Path("C:/Windows/Fonts/segoeui.ttf"),
                Path("C:/Windows/Fonts/arial.ttf"),
            ]
        )
        for path in candidates:
            if path.is_file():
                return ImageFont.truetype(str(path), size=size)
        return ImageFont.load_default()
