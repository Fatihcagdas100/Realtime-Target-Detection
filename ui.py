# ui.py
import datetime
import math
import statistics
import time
from dataclasses import replace

from PyQt5.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
                             QLabel, QPushButton, QTextEdit, 
                             QGroupBox, QButtonGroup, QSizePolicy, QRadioButton,
                             QDialog, QComboBox, QSlider, QSpinBox, QGridLayout,
                             QCheckBox, QDoubleSpinBox, QFrame,
                             QStackedWidget)
from PyQt5.QtCore import Qt, QEvent, QTimer, pyqtSignal, QPointF
from PyQt5.QtGui import (QImage, QPixmap, QTextCursor, QFont, QPainter, QPen, QColor,
                         QBrush, QConicalGradient, QRadialGradient, QPolygonF)

from app_config import (
    CAMERA_DEG_PER_PX,
    CAMERA_FRAME_TIMEOUT_SECONDS,
    CAMERA_WIDTH,
    CHECKLIST_LOGO_PATH,
    CONTROL_INTERVAL_MS,
    JOYSTICK_POLL_INTERVAL_MS,
    STAGE_CHECKLISTS,
    VISION_RESULT_TIMEOUT_SECONDS,
    XBEE_MOTOR_BAUD,
    XBEE_MOTOR_PORT,
)
from communication import (
    SearchSettings,
    TelemetryFlag,
    TelemetryStatus,
    XBeeMotorLink,
    ZoneDefinition,
    ZoneType,
)
from control import (
    AngularZoneSelection,
    DigitalZoom,
    IntentState,
    PhaseDecision,
)
from control.zones import (
    PROTECTED_AZIMUTH_MAX_DEG,
    PROTECTED_AZIMUTH_MIN_DEG,
    snap_selectable_angle,
    zone_definitions_for_selection,
)
from communication.search_settings import (
    SEARCH_SPEED_MAX_DEG_S,
    SEARCH_SPEED_MIN_DEG_S,
)
from hardware import DualSenseController, GamepadState
from operator_settings import (
    load_reticle_normalized,
    load_search_settings,
    load_stage2_field,
    load_stage2_wait_seconds,
    save_reticle_normalized,
    save_search_settings,
    save_stage2_field,
    save_stage2_wait_seconds,
)
from runtime import ControlStateSnapshot, LinkSnapshot, RuntimeCoordinator
from runtime.stage2_sweep import Stage2Sweep
from runtime.stage3_distance import Stage3DistanceEstimator

# Kameranın yatay görüş genişliği (firmware derecesi); radarlarda koni olarak çizilir.
CAMERA_FOV_DEG = CAMERA_DEG_PER_PX * CAMERA_WIDTH

class ModernColorWheel(QWidget):
    colorChanged = pyqtSignal(QColor)
    def __init__(self, init_color, parent=None):
        super().__init__(parent)
        self.setFixedSize(220, 220)
        self.val = init_color.valueF()
        self.alpha = init_color.alphaF()
        
        hue, sat, _, _ = init_color.getHsvF()
        if sat == 0: hue = 0
        self.hue = hue
        self.sat = sat
        
        cx, cy = 110, 110
        r = 105
        self.marker_pos = QPointF(
            cx + math.cos(hue * 2 * math.pi) * sat * r,
            cy - math.sin(hue * 2 * math.pi) * sat * r
        )

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        cx, cy = 110, 110
        r = 105
        
        # Renk Çemberi (Hue)
        conical = QConicalGradient(cx, cy, 0)
        for i in range(7):
            conical.setColorAt(i/6.0, QColor.fromHsvF(i/6.0, 1.0, 1.0))
        painter.setBrush(QBrush(conical))
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(5, 5, 210, 210)
        
        # Doygunluk (Saturation - Ortaya doğru beyazlama)
        radial = QRadialGradient(cx, cy, r)
        radial.setColorAt(0, QColor(255, 255, 255, 255))
        radial.setColorAt(1, QColor(255, 255, 255, 0))
        painter.setBrush(QBrush(radial))
        painter.drawEllipse(5, 5, 210, 210)
        
        # Koyuluk (Value / Darkness yansıması)
        if self.val < 1.0:
            painter.setBrush(QColor(0, 0, 0, int((1.0 - self.val)*255)))
            painter.drawEllipse(5, 5, 210, 210)
            
        # Seçim İşaretçisi
        painter.setPen(QPen(Qt.white, 2))
        painter.setBrush(Qt.NoBrush)
        painter.drawEllipse(self.marker_pos, 5, 5)
        painter.setPen(QPen(Qt.black, 1))
        painter.drawEllipse(self.marker_pos, 6, 6)

    def mousePressEvent(self, event):
        self.update_color(event.pos())
        
    def mouseMoveEvent(self, event):
        self.update_color(event.pos())
        
    def update_color(self, pos):
        cx, cy, r = 110, 110, 105
        dx, dy = pos.x() - cx, pos.y() - cy
        dist = math.hypot(dx, dy)
        if dist > r:
            dx, dy = dx * r / dist, dy * r / dist
            dist = r
            
        self.marker_pos = QPointF(cx + dx, cy + dy)
        angle = math.atan2(-dy, dx)
        if angle < 0: angle += 2*math.pi
        
        self.hue = angle / (2*math.pi)
        self.sat = dist / r
        c = QColor.fromHsvF(self.hue, self.sat, self.val, self.alpha)
        self.colorChanged.emit(c)
        self.update()

    def set_val(self, v):
        self.val = v / 100.0
        c = QColor.fromHsvF(self.hue, self.sat, self.val, self.alpha)
        self.colorChanged.emit(c)
        self.update()

    def set_alpha(self, a):
        self.alpha = a / 100.0
        c = QColor.fromHsvF(self.hue, self.sat, self.val, self.alpha)
        self.colorChanged.emit(c)

class RadarZoneWidget(QWidget):
    """0..270 azimut alanını, namlu referansı yukarıda olacak şekilde çizer."""

    zone_changed = pyqtSignal(int, int, bool)
    CENTER = QPointF(110.0, 110.0)
    RADIUS = 88.0

    def __init__(self, selection=None, color_str="#ff4d4d", parent=None):
        super().__init__(parent)
        self.setFixedSize(220, 220)
        self.selection = (selection or AngularZoneSelection()).normalized()
        self.is_dragging = False
        self.crossed_rear = self.selection.via_rear
        self.fill_color = QColor(color_str)
        self.fill_color.setAlpha(105)
        self.camera_heading_deg = None
        self.camera_fov_deg = None

    def set_camera(self, heading_deg, fov_deg):
        """Namlunun şu anki yönü ve kamera görüş genişliği (koni)."""
        self.camera_heading_deg = heading_deg
        self.camera_fov_deg = fov_deg
        self.update()

    def _draw_camera(self, painter):
        heading = self.camera_heading_deg
        if heading is None or not self.camera_fov_deg:
            return
        half = self.camera_fov_deg / 2.0
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(88, 166, 255, 55))
        painter.drawPolygon(self._sector(heading - half, heading + half))
        painter.setPen(QPen(QColor("#58a6ff"), 1, Qt.DashLine))
        painter.drawLine(self.CENTER, self._point_at(heading))

    def set_selection(self, selection):
        self.selection = selection.normalized()
        self.crossed_rear = self.selection.via_rear
        self.update()

    @staticmethod
    def _visual_angle(logical_angle):
        return (float(logical_angle) - 135.0) % 360.0

    def _point_at(self, logical_angle, radius=None):
        radius = self.RADIUS if radius is None else radius
        radians = math.radians(self._visual_angle(logical_angle))
        return QPointF(
            self.CENTER.x() + math.sin(radians) * radius,
            self.CENTER.y() - math.cos(radians) * radius,
        )

    def _sector(self, start, end):
        points = [self.CENTER]
        span = max(1, int(end - start))
        for index in range(span + 1):
            angle = start + ((end - start) * index / span)
            points.append(self._point_at(angle))
        return QPolygonF(points)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        cx, cy, radius = self.CENTER.x(), self.CENTER.y(), self.RADIUS

        painter.setPen(QPen(QColor("#484f58"), 1))
        painter.setBrush(QColor(13, 17, 23, 210))
        painter.drawEllipse(self.CENTER, radius, radius)
        painter.setBrush(Qt.NoBrush)
        for ratio in (1 / 3, 2 / 3):
            painter.drawEllipse(self.CENTER, radius * ratio, radius * ratio)

        painter.setPen(QPen(QColor("#30363d"), 1, Qt.DashLine))
        for angle in range(0, 271, 15):
            painter.drawLine(self.CENTER, self._point_at(angle))

        # 270..360 mekanik olarak masa arkasi ve kullanilamaz.
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(75, 78, 85, 145))
        painter.drawPolygon(self._sector(270, 360))

        for start, end in self.selection.intervals():
            painter.setBrush(self.fill_color)
            painter.drawPolygon(self._sector(start, end))

        self._draw_camera(painter)
        painter.setPen(Qt.NoPen)

        # Namlunun ileri koridoru: kullanıcı da MCU da bu aralığı yasaklayamaz.
        painter.setBrush(QColor(46, 160, 67, 145))
        painter.drawPolygon(
            self._sector(PROTECTED_AZIMUTH_MIN_DEG, PROTECTED_AZIMUTH_MAX_DEG)
        )

        painter.setPen(QPen(QColor("#c9d1d9"), 2))
        for angle in (self.selection.start, self.selection.end):
            painter.drawLine(self.CENTER, self._point_at(angle))

        painter.setPen(QColor("#8b949e"))
        point_0 = self._point_at(0, radius + 14)
        point_270 = self._point_at(270, radius + 14)
        painter.drawText(int(point_0.x() - 12), int(point_0.y() + 6), "0°")
        painter.drawText(94, 14, "135°")
        painter.drawText(int(point_270.x() - 10), int(point_270.y() + 6), "270°")
        painter.setPen(QColor("#3fb950"))
        painter.drawText(80, 30, "NAMLU")
        painter.end()

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        angle, in_rear = self._angle_from_position(event.pos())
        self.is_dragging = True
        self.crossed_rear = in_rear
        self.selection = AngularZoneSelection(angle, angle, in_rear)
        self.update()

    def mouseMoveEvent(self, event):
        if not self.is_dragging:
            return
        angle, in_rear = self._angle_from_position(event.pos())
        self.crossed_rear = self.crossed_rear or in_rear
        self.selection = AngularZoneSelection(
            self.selection.start, angle, self.crossed_rear
        ).normalized()
        self.zone_changed.emit(
            self.selection.start, self.selection.end, self.selection.via_rear
        )
        self.update()

    def mouseReleaseEvent(self, event):
        if not self.is_dragging:
            return
        self.mouseMoveEvent(event)
        self.is_dragging = False

    def _angle_from_position(self, pos):
        visual = math.degrees(
            math.atan2(pos.x() - self.CENTER.x(), self.CENTER.y() - pos.y())
        ) % 360.0
        logical = (visual + 135.0) % 360.0
        in_rear = logical > 270.0
        if in_rear:
            logical = 270.0 if logical <= 315.0 else 0.0
        return snap_selectable_angle(logical), in_rear


class ForbiddenZonesDialog(QDialog):
    def __init__(self, current_zones, parent=None, camera=None):
        super().__init__(parent)
        self.setWindowTitle("Yasak Alan Konfigürasyonu")
        self.zones = current_zones
        self.camera = camera
        self.setFixedSize(680, 500)
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self._setup_ui()

    def _setup_ui(self):
        self.setStyleSheet("""
            QDialog { background-color: rgba(22, 27, 34, 0.97); color: #c9d1d9;
                      border: 1px solid #30363d; border-radius: 10px; }
            QLabel, QCheckBox { color: #8b949e; font-weight: bold; }
            QSpinBox { background: #0d1117; color: #58a6ff; padding: 4px;
                       border: 1px solid #30363d; border-radius: 4px; }
            QPushButton { background: #21262d; color: #c9d1d9; padding: 7px 14px;
                          border: 1px solid #30363d; border-radius: 6px; }
            QPushButton#btn_save { background: #0f766e; color: #ccfbf1; }
        """)
        layout = QVBoxLayout(self)
        title = QLabel("YASAK ALAN KONFİGÜRASYONU")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("color:#58a6ff;font-size:15px;font-weight:800;")
        layout.addWidget(title)
        hint = QLabel(
            "Yukarı 135° namlu referansıdır. 133–137° koridoru seçilemez. "
            "Arka yol, seçimin 0° ve 270° taraflarını yasaklar. Mavi koni "
            "kameranın o anki görüşüdür. Namlu hareket yasağına hızına göre "
            "önceden durur (manuel ~12°, takip ~2,5°, hassas ~1,5°; güvenli fren "
            "payı), bu yüzden alan sahada çizimden geniş hissedilir."
        )
        hint.setWordWrap(True)
        hint.setAlignment(Qt.AlignCenter)
        layout.addWidget(hint)

        columns = QHBoxLayout()
        (self.radar_fire, self.spin_fire_start, self.spin_fire_end,
         self.check_fire_rear, fire_box) = self._zone_column(
            "Atışa Yasak", self.zones["fire"], "#ff4d4d"
        )
        (self.radar_move, self.spin_move_start, self.spin_move_end,
         self.check_move_rear, move_box) = self._zone_column(
            "Harekete Yasak", self.zones["move"], "#e3b341"
        )
        columns.addLayout(fire_box)
        columns.addLayout(move_box)
        layout.addLayout(columns)

        self.radar_fire.zone_changed.connect(self._sync_fire_from_radar)
        self.radar_move.zone_changed.connect(self._sync_move_from_radar)
        self.spin_fire_start.valueChanged.connect(self._sync_fire_to_radar)
        self.spin_fire_end.valueChanged.connect(self._sync_fire_to_radar)
        self.check_fire_rear.toggled.connect(self._sync_fire_to_radar)
        self.spin_move_start.valueChanged.connect(self._sync_move_to_radar)
        self.spin_move_end.valueChanged.connect(self._sync_move_to_radar)
        self.check_move_rear.toggled.connect(self._sync_move_to_radar)

        buttons = QHBoxLayout()
        cancel = QPushButton("İptal")
        cancel.clicked.connect(self.reject)
        save = QPushButton("Kaydet")
        save.setObjectName("btn_save")
        save.clicked.connect(self.accept)
        buttons.addStretch()
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        layout.addLayout(buttons)

    def _zone_column(self, title, selection, color):
        box = QVBoxLayout()
        label = QLabel(title)
        label.setAlignment(Qt.AlignCenter)
        radar = RadarZoneWidget(selection, color)
        if self.camera is not None:
            radar.set_camera(*self.camera)
        start = QSpinBox()
        end = QSpinBox()
        for spin in (start, end):
            spin.setRange(0, 270)
            spin.setSuffix("°")
        start.setValue(selection.start)
        end.setValue(selection.end)
        values = QHBoxLayout()
        values.addWidget(QLabel("Başlangıç:"))
        values.addWidget(start)
        values.addWidget(QLabel("Bitiş:"))
        values.addWidget(end)
        rear = QCheckBox("Arka taraftan dolaş")
        rear.setChecked(selection.via_rear)
        box.addWidget(label)
        box.addWidget(radar, alignment=Qt.AlignCenter)
        box.addLayout(values)
        box.addWidget(rear, alignment=Qt.AlignCenter)
        return radar, start, end, rear, box

    @staticmethod
    def _set_values(start_spin, end_spin, rear_check, start, end, via_rear):
        for widget in (start_spin, end_spin, rear_check):
            widget.blockSignals(True)
        start_spin.setValue(start)
        end_spin.setValue(end)
        rear_check.setChecked(via_rear)
        for widget in (start_spin, end_spin, rear_check):
            widget.blockSignals(False)

    def _sync_fire_from_radar(self, start, end, via_rear):
        self._set_values(self.spin_fire_start, self.spin_fire_end,
                         self.check_fire_rear, start, end, via_rear)

    def _sync_move_from_radar(self, start, end, via_rear):
        self._set_values(self.spin_move_start, self.spin_move_end,
                         self.check_move_rear, start, end, via_rear)

    def _sync_fire_to_radar(self):
        selection = AngularZoneSelection(
            snap_selectable_angle(self.spin_fire_start.value()),
            snap_selectable_angle(self.spin_fire_end.value()),
            self.check_fire_rear.isChecked(),
        ).normalized()
        self._sync_fire_from_radar(selection.start, selection.end, selection.via_rear)
        self.radar_fire.set_selection(selection)

    def _sync_move_to_radar(self):
        selection = AngularZoneSelection(
            snap_selectable_angle(self.spin_move_start.value()),
            snap_selectable_angle(self.spin_move_end.value()),
            self.check_move_rear.isChecked(),
        ).normalized()
        self._sync_move_from_radar(selection.start, selection.end, selection.via_rear)
        self.radar_move.set_selection(selection)

    def get_zones(self):
        return {
            "fire": AngularZoneSelection(
                self.spin_fire_start.value(), self.spin_fire_end.value(),
                self.check_fire_rear.isChecked(),
            ).normalized(),
            "move": AngularZoneSelection(
                self.spin_move_start.value(), self.spin_move_end.value(),
                self.check_move_rear.isChecked(),
            ).normalized(),
        }


class ScanRadarWidget(RadarZoneWidget):
    """Tarama aralığı, kamera kapsaması, yasak alanlar ve namlu yönü.

    Radar üzerinde sürüklenerek tarama aralığı seçilir (0..270°).
    """

    range_changed = pyqtSignal(int, int)
    SCAN_COLOR = QColor(20, 184, 166, 125)
    COVERAGE_COLOR = QColor(88, 166, 255, 75)

    def __init__(self, az_min, az_max, move_intervals=(), fire_intervals=(),
                 fov_deg=None, parent=None):
        super().__init__(AngularZoneSelection(), "#14b8a6", parent)
        self.az_min = az_min
        self.az_max = az_max
        self.move_intervals = list(move_intervals)
        self.fire_intervals = list(fire_intervals)
        self.camera_fov_deg = fov_deg
        self._drag_start = None

    def set_range(self, az_min, az_max):
        self.az_min, self.az_max = az_min, az_max
        self.update()

    def _ring(self, start, end, inner, outer):
        span = max(1, int(abs(end - start)))
        steps = range(span + 1)
        outer_points = [
            self._point_at(start + (end - start) * i / span, outer) for i in steps
        ]
        inner_points = [
            self._point_at(start + (end - start) * i / span, inner)
            for i in reversed(steps)
        ]
        return QPolygonF(outer_points + inner_points)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        radius = self.RADIUS

        painter.setPen(QPen(QColor("#484f58"), 1))
        painter.setBrush(QColor(13, 17, 23, 210))
        painter.drawEllipse(self.CENTER, radius, radius)
        painter.setBrush(Qt.NoBrush)
        for ratio in (1 / 3, 2 / 3):
            painter.drawEllipse(self.CENTER, radius * ratio, radius * ratio)
        painter.setPen(QPen(QColor("#30363d"), 1, Qt.DashLine))
        for angle in range(0, 271, 15):
            painter.drawLine(self.CENTER, self._point_at(angle))

        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(75, 78, 85, 145))
        painter.drawPolygon(self._sector(270, 360))

        # Kamera görüşüyle birlikte taranan toplam alan: kadranın dış bandı.
        if self.camera_fov_deg:
            half = self.camera_fov_deg / 2.0
            painter.setBrush(self.COVERAGE_COLOR)
            painter.drawPolygon(
                self._ring(self.az_min - half, self.az_max + half, radius - 9, radius)
            )

        painter.setBrush(QColor(227, 179, 65, 115))
        for start, end in self.move_intervals:
            painter.drawPolygon(self._sector(start, end))
        painter.setBrush(QColor(255, 77, 77, 75))
        for start, end in self.fire_intervals:
            painter.drawPolygon(self._sector(start, end))

        painter.setBrush(self.SCAN_COLOR)
        painter.drawPolygon(self._sector(self.az_min, self.az_max))
        painter.setBrush(QColor(46, 160, 67, 145))
        painter.drawPolygon(
            self._sector(PROTECTED_AZIMUTH_MIN_DEG, PROTECTED_AZIMUTH_MAX_DEG)
        )
        painter.setPen(QPen(QColor("#5eead4"), 2))
        for angle in (self.az_min, self.az_max):
            painter.drawLine(self.CENTER, self._point_at(angle))

        self._draw_camera(painter)

        painter.setPen(QColor("#8b949e"))
        point_0 = self._point_at(0, radius + 14)
        point_270 = self._point_at(270, radius + 14)
        painter.drawText(int(point_0.x() - 12), int(point_0.y() + 6), "0°")
        painter.drawText(94, 14, "135°")
        painter.drawText(int(point_270.x() - 10), int(point_270.y() + 6), "270°")
        painter.end()

    def _logical_angle(self, pos):
        visual = math.degrees(
            math.atan2(pos.x() - self.CENTER.x(), self.CENTER.y() - pos.y())
        ) % 360.0
        logical = (visual + 135.0) % 360.0
        if logical > 270.0:
            logical = 270.0 if logical <= 315.0 else 0.0
        return int(round(logical))

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        self._drag_start = self._logical_angle(event.pos())

    def mouseMoveEvent(self, event):
        if self._drag_start is None:
            return
        low, high = sorted((self._drag_start, self._logical_angle(event.pos())))
        if high > low:
            self.set_range(low, high)
            self.range_changed.emit(low, high)

    def mouseReleaseEvent(self, event):
        if self._drag_start is None:
            return
        self.mouseMoveEvent(event)
        self._drag_start = None


class ScanConfigDialog(QDialog):
    """Joystick ile dört SAHA noktası ve Aşama-2/3 bekleme ayarları."""

    def __init__(self, settings, field_points=None, wait_seconds=10,
                 active=None, status="",
                 move_intervals=(), fire_intervals=(),
                 camera_heading_deg=None, camera_fov_deg=None, parent=None):
        super().__init__(parent)
        self.initial = settings
        self.field_points = field_points
        self.wait_seconds = wait_seconds
        self.active = active
        self.status = status
        self.move_intervals = list(move_intervals)
        self.camera_fov_deg = camera_fov_deg
        self.action = None
        self.setWindowTitle("SAHA")
        self.setFixedSize(820, 590)
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self._setup_ui(fire_intervals, camera_heading_deg)
        self._refresh()

    def _setup_ui(self, fire_intervals, camera_heading_deg):
        self.setStyleSheet("""
            QDialog { background-color: #161b22; color: #c9d1d9;
                      border: 1px solid #30363d; border-radius: 10px; }
            QLabel { color: #c9d1d9; }
            QGroupBox { color: #58a6ff; font-weight: bold; border: 1px solid #30363d;
                        border-radius: 8px; margin-top: 10px; padding: 12px 8px 6px 8px; }
            QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; }
            QSpinBox, QDoubleSpinBox { background: #0d1117; color: #58a6ff; padding: 5px;
                             border: 1px solid #30363d; border-radius: 4px; }
            QPushButton { background: #21262d; color: #c9d1d9; padding: 8px 14px;
                          border: 1px solid #30363d; border-radius: 6px; }
            QPushButton#scan_action { background: #0f766e; color: white; }
            QPushButton:disabled { background: #21262d; color: #484f58; }
        """)
        layout = QVBoxLayout(self)
        title = QLabel("SAHA")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("color:#58a6ff;font-size:16px;font-weight:800;")
        layout.addWidget(title)
        hint = QLabel(
            "Soldan sağa dört SAHA noktasını joystick Kare tuşuyla seçin. "
            "İkinci nokta Aşama 2 ve 3 başlangıcıdır; dikey açı oradan alınır."
        )
        hint.setWordWrap(True)
        hint.setAlignment(Qt.AlignCenter)
        layout.addWidget(hint)

        scan_box = QGroupBox("SAHA")
        scan_layout = QGridLayout(scan_box)
        self.btn_scan = QPushButton("SAHA")
        self.btn_scan.setObjectName("scan_action")
        self.btn_scan.clicked.connect(lambda: self._choose("scan"))
        scan_layout.addWidget(self.btn_scan, 0, 0, 1, 2)
        points = self.field_points or (
            self.initial.az_min_deg, self.initial.az_min_deg + self.initial.span_deg / 4,
            self.initial.az_max_deg - self.initial.span_deg / 4, self.initial.az_max_deg,
        )
        scan_layout.addWidget(QLabel(
            "Kayıtlı yatay noktalar: " + " / ".join(f"{point:g}°" for point in points)
        ), 1, 0, 1, 2)
        self.lbl_stage2_start = QLabel(
            f"Aşama 2/3 başlangıcı (SAHA 2): {points[1]:.2f}° / "
            f"{self.initial.el_deg:.2f}°"
        )
        scan_layout.addWidget(self.lbl_stage2_start, 2, 0, 1, 2)
        self.spin_wait = QSpinBox()
        self.spin_wait.setRange(0, 300)
        self.spin_wait.setSuffix(" sn")
        self.spin_wait.setValue(self.wait_seconds)
        scan_layout.addWidget(QLabel("İlk balon bekleme (Aşama 2/3)"), 3, 0)
        scan_layout.addWidget(self.spin_wait, 3, 1)
        self.spin_fast = QDoubleSpinBox()
        self.spin_slow = QDoubleSpinBox()
        for spin, value in (
            (self.spin_fast, self.initial.fast_deg_s),
            (self.spin_slow, self.initial.slow_deg_s),
        ):
            spin.setRange(SEARCH_SPEED_MIN_DEG_S, SEARCH_SPEED_MAX_DEG_S)
            spin.setDecimals(1)
            spin.setSingleStep(0.5)
            spin.setSuffix(" °/s")
            spin.setValue(value)
            spin.valueChanged.connect(self._refresh)
        scan_layout.addWidget(QLabel("Hızlı tarama hızı"), 4, 0)
        scan_layout.addWidget(self.spin_fast, 4, 1)
        scan_layout.addWidget(QLabel("Aday (yavaş) hızı"), 5, 0)
        scan_layout.addWidget(self.spin_slow, 5, 1)
        layout.addWidget(scan_box)

        details = QHBoxLayout()
        self.radar = ScanRadarWidget(
            self.initial.az_min_deg, self.initial.az_max_deg,
            self.move_intervals, fire_intervals, self.camera_fov_deg,
        )
        self.radar.set_camera(camera_heading_deg, self.camera_fov_deg)
        self.radar.setAttribute(Qt.WA_TransparentForMouseEvents)
        radar_column = QVBoxLayout()
        radar_column.addWidget(self.radar, alignment=Qt.AlignCenter)
        legend = QLabel(
            "<span style='color:#14b8a6'>■</span> tarama &nbsp;"
            "<span style='color:#58a6ff'>■</span> kamera &nbsp;"
            "<span style='color:#e3b341'>■</span> hareket yasağı<br>"
            "<span style='color:#ff4d4d'>■</span> atış yasağı &nbsp;"
            "<span style='color:#58a6ff'>┆</span> namlu"
        )
        legend.setTextFormat(Qt.RichText)
        legend.setAlignment(Qt.AlignCenter)
        radar_column.addWidget(legend)
        details.addLayout(radar_column)
        info = QVBoxLayout()
        self.lbl_summary = QLabel()
        self.lbl_summary.setWordWrap(True)
        self.lbl_summary.setTextFormat(Qt.RichText)
        info.addWidget(self.lbl_summary)
        self.lbl_system = QLabel()
        self.lbl_system.setWordWrap(True)
        self.lbl_system.setTextFormat(Qt.RichText)
        info.addWidget(self.lbl_system)
        self.lbl_warning = QLabel()
        self.lbl_warning.setWordWrap(True)
        self.lbl_warning.setStyleSheet("color:#ff7b72;")
        info.addWidget(self.lbl_warning)
        info.addStretch()
        details.addLayout(info, 1)
        layout.addLayout(details, 1)

        buttons = QHBoxLayout()
        cancel = QPushButton("Kapat")
        cancel.clicked.connect(self.reject)
        self.btn_save = QPushButton("Bekleme ve Hızları Kaydet")
        self.btn_save.clicked.connect(lambda: self._choose("save"))
        buttons.addStretch()
        buttons.addWidget(cancel)
        buttons.addWidget(self.btn_save)
        layout.addLayout(buttons)

    def _choose(self, action):
        if action == "scan" and self._speed_problems():
            return
        if action == "save" and self.problems():
            return
        self.action = action
        self.accept()

    def get_settings(self):
        return replace(
            self.initial,
            fast_deg_s=float(self.spin_fast.value()),
            slow_deg_s=float(self.spin_slow.value()),
        )

    def get_wait_seconds(self):
        return self.spin_wait.value()

    def problems(self):
        settings = self.get_settings()
        issues = settings.problems()
        for start, end in self.move_intervals:
            if start < settings.az_max_deg and end > settings.az_min_deg:
                issues.append(
                    f"Tarama aralığı hareket yasağı {start}–{end}° ile çakışıyor; "
                    "MCU bu taramayı reddeder."
                )
        return issues

    def _speed_problems(self):
        settings = self.get_settings()
        return settings.slow_deg_s > settings.fast_deg_s

    def _refresh(self):
        settings = self.get_settings()
        summary = (
            f"Tarama genişliği <b>{settings.span_deg:g}°</b><br>"
            f"Tek geçiş: hızlı <b>{settings.sweep_seconds():.1f} sn</b>, "
            f"aday <b>{settings.sweep_seconds(slow=True):.1f} sn</b>"
        )
        if self.camera_fov_deg:
            half = self.camera_fov_deg / 2.0
            summary += (
                f"<br>Kamera görüşü ≈ <b>{self.camera_fov_deg:.0f}°</b>; "
                f"toplam kapsama <b>{settings.az_min_deg - half:.0f}°–"
                f"{settings.az_max_deg + half:.0f}°</b>"
            )
        self.lbl_summary.setText(summary)
        active_text = (
            self.active.describe() if self.active is not None
            else (self.status or "MCU bilgisi yok")
        )
        self.lbl_system.setText(
            f"<span style='color:#3fb950'>MCU'da aktif:</span> {active_text}<br>"
            f"<span style='color:#58a6ff'>Kayıtlı:</span> {self.initial.describe()}"
        )
        issues = self.problems()
        self.lbl_warning.setText(" ".join(issues))
        self.btn_scan.setEnabled(not self._speed_problems())
        self.btn_save.setEnabled(not issues)


class CrosshairDialog(QDialog):
    def __init__(self, current_settings, reticle_normalized, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Sistem Nişangah Konfigürasyonu")
        self.settings = current_settings
        self.reticle_normalized = reticle_normalized
        self.calibration_requested = False
        self.setFixedSize(680, 410)
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setup_ui()
        self.update_preview()
        
    def setup_ui(self):
        self.setStyleSheet("""
            QDialog {
                background-color: rgba(22, 27, 34, 0.95);
                border: 1px solid rgba(255, 255, 255, 0.1);
                border-radius: 10px;
                color: #c9d1d9;
                font-family: 'Segoe UI', system-ui, sans-serif;
            }
            QLabel { color: #8b949e; font-weight: bold; font-size: 13px; font-family: 'Segoe UI', system-ui, sans-serif; }
            QComboBox {
                background-color: rgba(13, 17, 23, 0.8);
                border: 1px solid rgba(88, 166, 255, 0.3);
                border-radius: 6px;
                padding: 6px;
                color: #58a6ff;
                font-weight: bold;
                font-family: 'Segoe UI', system-ui, sans-serif;
            }
            QComboBox::drop-down { border: none; width: 24px; }
            QComboBox QAbstractItemView {
                background-color: #0d1117;
                color: #c9d1d9;
                selection-background-color: rgba(88, 166, 255, 0.2);
                border: 1px solid rgba(88, 166, 255, 0.3);
                border-radius: 4px;
            }
            QSlider::groove:horizontal { border: 1px solid rgba(255,255,255,0.1); height: 6px; background: rgba(0,0,0,0.5); border-radius: 3px; }
            QSlider::handle:horizontal { background: #58a6ff; width: 14px; margin: -4px 0; border-radius: 7px; }
            
            QSlider::groove:vertical { border: 1px solid rgba(255,255,255,0.1); width: 6px; background: rgba(0,0,0,0.5); border-radius: 3px; }
            QSlider::handle:vertical { background: #58a6ff; height: 14px; margin: 0 -4px; border-radius: 7px; }
            
            QPushButton {
                background-color: rgba(33, 38, 45, 0.6);
                color: #c9d1d9; border: 1px solid rgba(255,255,255,0.1);
                border-radius: 6px; padding: 6px 12px; font-weight: bold;
                font-family: 'Segoe UI', system-ui, sans-serif;
            }
            QPushButton#btn_save {
                background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #115e59, stop:1 #0d9488);
                color: #ccfbf1; border: 1px solid #14b8a6;
            }
            QPushButton#btn_save:hover { background-color: #0f766e; }
            QPushButton:hover { background-color: rgba(48, 54, 61, 0.8); }
        """)
        
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(20, 20, 20, 20)
        
        lbl_title = QLabel("NİŞANGAH KONFİGÜRASYONU")
        lbl_title.setStyleSheet("color: #58a6ff; font-size: 15px; font-weight: 800; letter-spacing: 1px;")
        lbl_title.setAlignment(Qt.AlignCenter)
        main_layout.addWidget(lbl_title)
        main_layout.addSpacing(10)
        
        hbox = QHBoxLayout()
        
        # Sol Panel (Tip, Kalınlık ve Ön İzleme)
        vbox_left = QVBoxLayout()
        self.cb_type = QComboBox()
        self.cb_type.addItems(["Yok", "Nokta", "Çember", "Artı (+)", "Çarpı (X)", "Klasik", "Tam Ekran (+)"])
        self.cb_type.setCurrentText(self.settings.get("type", "Yok"))
        self.cb_type.currentTextChanged.connect(self.on_type_changed)
        
        self.sl_thick = QSlider(Qt.Horizontal)
        self.sl_thick.setRange(1, 10)
        self.sl_thick.setValue(self.settings.get("thickness", 2))
        self.sl_thick.valueChanged.connect(self.on_thick_changed)
        
        self.lbl_preview = QLabel()
        self.lbl_preview.setFixedSize(160, 160)
        self.lbl_preview.setStyleSheet("background-color: #010409; border: 1px inset rgba(255,255,255,0.05); border-radius: 6px;")
        self.lbl_preview.setAlignment(Qt.AlignCenter)
        
        vbox_left.addWidget(QLabel("Nişangah Tipi:"))
        vbox_left.addWidget(self.cb_type)
        vbox_left.addSpacing(5)
        vbox_left.addWidget(QLabel("Çizgi Kalınlığı:"))
        vbox_left.addWidget(self.sl_thick)
        vbox_left.addSpacing(5)
        vbox_left.addWidget(QLabel("Ön İzleme:"))
        vbox_left.addWidget(self.lbl_preview, alignment=Qt.AlignHCenter)
        
        # Sağ Panel (Renk Seçici ve Dikey Sliderlar Yanyana)
        vbox_right = QVBoxLayout()
        vbox_right.addStretch()
        
        color_layout = QHBoxLayout()
        
        # Tekerlek
        self.wheel = ModernColorWheel(self.settings["color"])
        self.wheel.colorChanged.connect(self.on_color_changed)
        color_layout.addWidget(self.wheel, alignment=Qt.AlignCenter)
        
        color_layout.addSpacing(15)
        
        # Koyuluk Slider (Dikey)
        v_val = QVBoxLayout()
        lbl_val = QLabel("Koyuluk")
        lbl_val.setAlignment(Qt.AlignCenter)
        self.sl_val = QSlider(Qt.Vertical)
        self.sl_val.setRange(0, 100)
        self.sl_val.setMinimumHeight(200)
        self.sl_val.setValue(int(self.settings["color"].valueF() * 100))
        self.sl_val.valueChanged.connect(self.wheel.set_val)
        v_val.addWidget(lbl_val)
        v_val.addWidget(self.sl_val, alignment=Qt.AlignHCenter)
        
        # Opaklık Slider (Dikey)
        v_alpha = QVBoxLayout()
        lbl_alpha = QLabel("Opaklık")
        lbl_alpha.setAlignment(Qt.AlignCenter)
        self.sl_alpha = QSlider(Qt.Vertical)
        self.sl_alpha.setRange(0, 100)
        self.sl_alpha.setMinimumHeight(200)
        self.sl_alpha.setValue(int(self.settings["color"].alphaF() * 100))
        self.sl_alpha.valueChanged.connect(self.wheel.set_alpha)
        v_alpha.addWidget(lbl_alpha)
        v_alpha.addWidget(self.sl_alpha, alignment=Qt.AlignHCenter)
        
        color_layout.addLayout(v_val)
        color_layout.addSpacing(5)
        color_layout.addLayout(v_alpha)
        
        vbox_right.addLayout(color_layout)
        vbox_right.addStretch()
        
        hbox.addLayout(vbox_left)
        hbox.addSpacing(30)
        hbox.addLayout(vbox_right)
        
        main_layout.addLayout(hbox)
        main_layout.addStretch()
        
        calibration = QHBoxLayout()
        self.lbl_reticle_position = QLabel(
            f"Referans: X={self.reticle_normalized[0]:.4f}, "
            f"Y={self.reticle_normalized[1]:.4f}"
        )
        btn_calibrate = QPushButton("Nişangahı Kalibre Et")
        btn_calibrate.setToolTip(
            "Kamera görüntüsünde namlunun gerçek vurduğu noktayı seçin"
        )
        btn_calibrate.clicked.connect(self._request_calibration)
        calibration.addWidget(self.lbl_reticle_position)
        calibration.addStretch()
        calibration.addWidget(btn_calibrate)
        main_layout.addLayout(calibration)

        # Alt Butonlar
        hbox_btn = QHBoxLayout()
        btn_cancel = QPushButton("İptal")
        btn_cancel.clicked.connect(self.reject)
        
        btn_save = QPushButton("Kaydet")
        btn_save.setObjectName("btn_save")
        btn_save.clicked.connect(self.accept)
        
        hbox_btn.addStretch()
        hbox_btn.addWidget(btn_cancel)
        hbox_btn.addWidget(btn_save)
        main_layout.addLayout(hbox_btn)

    def on_type_changed(self, text):
        self.settings["type"] = text
        self.update_preview()
        
    def on_thick_changed(self, val):
        self.settings["thickness"] = val
        self.update_preview()
        
    def on_color_changed(self, color):
        self.settings["color"] = color
        self.update_preview()
        
    def update_preview(self):
        pixmap = QPixmap(160, 160)
        pixmap.fill(Qt.transparent)
        ct = self.settings["type"]
        if ct != "Yok":
            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.Antialiasing)
            pen = QPen(self.settings["color"])
            pen.setWidth(self.settings.get("thickness", 2))
            painter.setPen(pen)
            
            cx, cy = 80, 80
            s = 20
            
            if ct == "Nokta":
                painter.drawPoint(cx, cy)
                pen.setWidth(self.settings.get("thickness", 2) * 2)
                painter.setPen(pen)
                painter.drawPoint(cx, cy)
            elif ct == "Çember":
                painter.drawEllipse(cx - s, cy - s, s*2, s*2)
                painter.drawPoint(cx, cy)
            elif ct == "Artı (+)":
                painter.drawLine(cx - s, cy, cx + s, cy)
                painter.drawLine(cx, cy - s, cx, cy + s)
            elif ct == "Çarpı (X)":
                painter.drawLine(cx - s, cy - s, cx + s, cy + s)
                painter.drawLine(cx - s, cy + s, cx + s, cy - s)
            elif ct == "Klasik":
                g = 8
                painter.drawLine(cx - g - s, cy, cx - g, cy)
                painter.drawLine(cx + g, cy, cx + g + s, cy)
                painter.drawLine(cx, cy - g - s, cx, cy - g)
                painter.drawLine(cx, cy + g, cx, cy + g + s)
            elif ct == "Tam Ekran (+)":
                painter.drawLine(0, cy, 160, cy)
                painter.drawLine(cx, 0, cx, 160)
            painter.end()
        self.lbl_preview.setPixmap(pixmap)
        
    def get_settings(self):
        return self.settings

    def _request_calibration(self):
        self.calibration_requested = True
        self.accept()


class StageChecklistWidget(QFrame):
    """Hazırlık düğmesinin altında açılan, elle tiklenen aşama hazırlık listesi.

    Üstteki sekmelerle üç aşama arasında geçilir; tikler her aşama için ayrı
    tutulur. Bir aşamanın bütün maddeleri tiklenince sekmesi yeşile döner.
    Kart kamera etiketinin sol üstünde, ``anchor`` noktasından açılır.
    """

    close_requested = pyqtSignal()
    progress_changed = pyqtSignal()

    WIDTH = 520
    EDGE_MARGIN = 12
    TAB_STYLE = (
        "QPushButton {{ background: {background}; color: {color}; "
        "border: 1px solid {border}; border-radius: 6px; padding: 7px 10px; "
        "font-size: 12px; font-weight: 800; }}"
    )

    def __init__(self, checklists, names, parent=None):
        super().__init__(parent)
        self.setObjectName("stage_checklist")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet("""
            QFrame#stage_checklist { background-color: #161b22;
                                     border: 1px solid #30363d; border-radius: 10px; }
            QLabel#checklist_title { color: #58a6ff; font-size: 15px; font-weight: 800;
                                     letter-spacing: 1px; }
            QPushButton#checklist_close { background: #21262d; color: #c9d1d9;
                                          border: 1px solid #30363d; border-radius: 6px;
                                          font-size: 13px; font-weight: 800; }
            QPushButton#checklist_close:hover { background: #30363d; }
            QCheckBox { color: #c9d1d9; font-size: 13px; spacing: 8px; padding: 1px 0; }
            QCheckBox:checked { color: #6e7681; }
            QCheckBox::indicator { width: 16px; height: 16px; }
        """)
        self.names = dict(names)
        self.tab_buttons = {}
        self.checkboxes = {}
        self.current_key = None
        self.anchor = (self.EDGE_MARGIN, self.EDGE_MARGIN)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 16)
        layout.setSpacing(10)
        header = QHBoxLayout()
        title = QLabel("AŞAMA HAZIRLIK LİSTESİ")
        title.setObjectName("checklist_title")
        close = QPushButton("✕")
        close.setObjectName("checklist_close")
        close.setFixedSize(28, 28)
        close.setFocusPolicy(Qt.NoFocus)
        close.setToolTip("Listeyi kapat")
        close.clicked.connect(self.close_requested.emit)
        header.addWidget(title)
        header.addStretch()
        header.addWidget(close)
        layout.addLayout(header)
        tabs = QHBoxLayout()
        tabs.setSpacing(8)
        self._pages = QStackedWidget()
        self._page_index = {}
        for key, items in checklists.items():
            button = QPushButton()
            button.setFocusPolicy(Qt.NoFocus)
            button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            button.clicked.connect(lambda _checked, k=key: self.select_stage(k))
            tabs.addWidget(button)
            self.tab_buttons[key] = button
            page = QWidget()
            page_layout = QVBoxLayout(page)
            page_layout.setContentsMargins(4, 6, 4, 0)
            page_layout.setSpacing(7)
            boxes = []
            for index, text in enumerate(items, start=1):
                checkbox = QCheckBox(f"{index}. {text}")
                # Odak almaz: Space/ok tuşları operatör kısayollarında kalır.
                checkbox.setFocusPolicy(Qt.NoFocus)
                checkbox.toggled.connect(self._refresh)
                page_layout.addWidget(checkbox)
                boxes.append(checkbox)
            page_layout.addStretch()
            self.checkboxes[key] = boxes
            self._page_index[key] = self._pages.addWidget(page)
        layout.addLayout(tabs)
        layout.addWidget(self._pages, 1)
        if checklists:
            self.select_stage(next(iter(checklists)))
        if parent is not None:
            parent.installEventFilter(self)
        self.hide()

    def completed_count(self, key):
        return sum(1 for checkbox in self.checkboxes[key] if checkbox.isChecked())

    def is_complete(self, key):
        boxes = self.checkboxes[key]
        return bool(boxes) and all(checkbox.isChecked() for checkbox in boxes)

    @property
    def all_complete(self):
        return bool(self.checkboxes) and all(
            self.is_complete(key) for key in self.checkboxes
        )

    def select_stage(self, key):
        if key not in self._page_index:
            return
        self.current_key = key
        self._pages.setCurrentIndex(self._page_index[key])
        self._refresh()

    def fit_to_parent(self):
        parent = self.parentWidget()
        if parent is None:
            return
        left, top = self.anchor
        width = max(320, min(self.WIDTH, parent.width() - left - self.EDGE_MARGIN))
        # Yükseklik içeriğe göre; kamera alanının altından taşmaz.
        height = max(
            240,
            min(self.sizeHint().height(), parent.height() - top - self.EDGE_MARGIN),
        )
        self.setGeometry(left, top, width, height)

    def showEvent(self, event):
        self.fit_to_parent()
        super().showEvent(event)

    def eventFilter(self, watched, event):
        if watched is self.parentWidget() and event.type() == QEvent.Resize:
            self.fit_to_parent()
        return False

    def _refresh(self):
        for key, button in self.tab_buttons.items():
            done = self.completed_count(key)
            total = len(self.checkboxes[key])
            button.setText(f"{self.names.get(key, key)}   {done}/{total}")
            selected = key == self.current_key
            if self.is_complete(key):
                colors = dict(background="#238636", color="#ffffff",
                              border="#56d364" if selected else "#2ea043")
            elif selected:
                colors = dict(background="#1f6feb", color="#ffffff", border="#58a6ff")
            else:
                colors = dict(background="#21262d", color="#8b949e", border="#30363d")
            button.setStyleSheet(self.TAB_STYLE.format(**colors))
        self.progress_changed.emit()


class ChecklistButton(QPushButton):
    """Hazırlık listesi düğmesi: koyu zeminde takım logosu.

    Liste açıkken çerçeve mavi, bütün aşamalar tiklenince yeşildir. Logo
    dosyası bulunamazsa düğme "LİSTE" yazısıyla çalışmaya devam eder.
    """

    COMPLETE_COLOR = QColor("#3fb950")
    LOGO_MARGIN = 6

    def __init__(self, parent=None, logo_path=CHECKLIST_LOGO_PATH):
        super().__init__(parent)
        self.setCheckable(True)
        self.setFixedSize(54, 50)
        self.setFocusPolicy(Qt.NoFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.complete = False
        self.logo = QPixmap(str(logo_path))

    def set_complete(self, complete):
        complete = bool(complete)
        if complete != self.complete:
            self.complete = complete
            self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        if self.isChecked():
            background, border = QColor(31, 111, 235, 90), QColor("#58a6ff")
        elif self.complete:
            background, border = QColor(22, 27, 34, 230), self.COMPLETE_COLOR
        elif self.underMouse():
            background, border = QColor("#21262d"), QColor("#484f58")
        else:
            background, border = QColor(22, 27, 34, 230), QColor("#30363d")
        painter.setPen(QPen(border, 2.0 if self.complete or self.isChecked() else 1.5))
        painter.setBrush(background)
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 8, 8)

        area = self.rect().adjusted(
            self.LOGO_MARGIN, self.LOGO_MARGIN, -self.LOGO_MARGIN, -self.LOGO_MARGIN
        )
        if self.logo.isNull():
            painter.setPen(QColor("#c9d1d9"))
            painter.drawText(area, Qt.AlignCenter, "LİSTE")
        else:
            logo = self.logo.scaled(
                area.size() * self.devicePixelRatioF(),
                Qt.KeepAspectRatio,
                Qt.SmoothTransformation,
            )
            logo.setDevicePixelRatio(self.devicePixelRatioF())
            size = logo.size() / self.devicePixelRatioF()
            painter.drawPixmap(
                round(area.x() + (area.width() - size.width()) / 2),
                round(area.y() + (area.height() - size.height()) / 2),
                logo,
            )
        painter.end()


class ConfirmDialog(QDialog):
    """Arayüz temasıyla aynı, çerçevesiz onay penceresi (varsayılan: Vazgeç)."""

    def __init__(self, title, message, details=(), confirm_text="Onayla",
                 cancel_text="Vazgeç", parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setMinimumWidth(460)
        self.setStyleSheet("""
            QDialog { background-color: #161b22; color: #c9d1d9;
                      border: 1px solid #30363d; border-radius: 10px; }
            QLabel#confirm_title { color: #58a6ff; font-size: 15px; font-weight: 800;
                                   letter-spacing: 1px; }
            QLabel#confirm_message { color: #c9d1d9; font-size: 13px; }
            QFrame#confirm_details { background: #0d1117; border: 1px solid #30363d;
                                     border-radius: 6px; }
            QLabel#confirm_detail { color: #8b949e; font-size: 12px; }
            QPushButton { background: #21262d; color: #c9d1d9; padding: 8px 18px;
                          border: 1px solid #30363d; border-radius: 6px;
                          font-weight: bold; }
            QPushButton:hover { background: #30363d; }
            QPushButton#confirm_accept { background: #0f766e; color: #ccfbf1;
                                         border: 1px solid #14b8a6; }
            QPushButton#confirm_accept:hover { background: #115e59; }
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(12)
        lbl_title = QLabel(title)
        lbl_title.setObjectName("confirm_title")
        layout.addWidget(lbl_title)
        self.lbl_message = QLabel(message)
        self.lbl_message.setObjectName("confirm_message")
        self.lbl_message.setWordWrap(True)
        layout.addWidget(self.lbl_message)
        self.detail_labels = []
        if details:
            box = QFrame()
            box.setObjectName("confirm_details")
            box_layout = QVBoxLayout(box)
            box_layout.setContentsMargins(12, 8, 12, 8)
            box_layout.setSpacing(4)
            for text in details:
                label = QLabel(text)
                label.setObjectName("confirm_detail")
                label.setWordWrap(True)
                box_layout.addWidget(label)
                self.detail_labels.append(label)
            layout.addWidget(box)
        buttons = QHBoxLayout()
        buttons.addStretch()
        self.btn_cancel = QPushButton(cancel_text)
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_confirm = QPushButton(confirm_text)
        self.btn_confirm.setObjectName("confirm_accept")
        self.btn_confirm.clicked.connect(self.accept)
        buttons.addWidget(self.btn_cancel)
        buttons.addWidget(self.btn_confirm)
        layout.addLayout(buttons)
        # Güvenli varsayılan: Enter yanlışlıkla homing başlatmasın.
        self.btn_cancel.setDefault(True)
        self.btn_cancel.setFocus()


class HSSMainWindow(QMainWindow):
    VISION_PHASES = (2, 3, 4, 5)
    ABILITY_PHASES = (2, 5)
    FIELD_PHASES = (3, 4)
    CONTROL_STATE_VALIDITY_SECONDS = 0.25

    @property
    def stage2_reference(self):
        return self.stage2_field[1], self.search_settings.el_deg

    def _field_phase_name(self):
        return "Aşama-2" if self.current_phase == 3 else "Aşama-3"

    @staticmethod
    def _field_visibility(phase, snapshot):
        balloon_visible = any(item.is_balloon for item in snapshot.detections)
        target_visible = (
            balloon_visible if phase == 3
            else any(not assignment.is_friendly for assignment in snapshot.assignments)
        )
        return balloon_visible, target_visible

    def _clear_target_distance(self):
        self.lbl_target_distance.setText("Hedef Uzaklığı: -- m")
        self.lbl_target_distance.setToolTip("Aşama-3'te takip edilen balon için yaklaşık mesafe gösterilir.")

    def _update_stage3_distance(self, snapshot, now):
        if any(item.is_balloon for item in snapshot.detections):
            self.stage3_distance.note_balloon(now)
        tracking_balloon = (
            snapshot.selected is not None
            and snapshot.selected.is_balloon
            and snapshot.intent.state in (IntentState.TRACK, IntentState.LOCKED)
        )
        firing_balloon = snapshot.intent.fire_requested
        show_distance = self.stage3_distance.observe_engagement(
            now,
            tracking=tracking_balloon,
            firing=firing_balloon,
            hostile_visible=any(
                not assignment.is_friendly for assignment in snapshot.assignments
            ),
            searching=snapshot.intent.state == IntentState.SEARCH,
        )
        if (
            not show_distance
            or self.link_snapshot.telemetry_at is None
            or now - self.link_snapshot.telemetry_at > 0.5
        ):
            self._clear_target_distance()
            return
        result = self.stage3_distance.estimate(
            self.stage2_field, self._turret_heading_deg(), now
        )
        if result is None:
            self._clear_target_distance()
            return
        distance, source = result
        self.lbl_target_distance.setText(f"Hedef Uzaklığı: ~{distance:.1f} m")
        self.lbl_target_distance.setToolTip(
            "SAHA açısı ve uç mesafelerinden tahmin." if source == "açı"
            else "İlk görülen balondan beri geçen süre ve 0,4 m/sn hızdan tahmin."
        )

    def __init__(self):
        super().__init__()
        self.setWindowTitle("HAVTEK - Çelikkubbe C2 Merkezi")
        self.resize(1400, 800)
        
        # 0: yok, 1: Aşama-1, 2: YTNK5, 3: Aşama-2, 4: Aşama-3, 5: YTNK6
        self.current_phase = 0
        self.is_operating = False
        self.is_parking = False
        self.stage2_exit_parking = False
        self.pending_reset_after_park = False
        self.time_left = 300
        
        from PyQt5.QtGui import QColor
        self.crosshair_settings = {"type": "Yok", "color": QColor(255, 0, 0), "thickness": 2}
        self.reticle_normalized = load_reticle_normalized()
        self.search_settings = load_search_settings()
        left = self.search_settings.az_min_deg
        right = self.search_settings.az_max_deg
        span = right - left
        self.stage2_field = load_stage2_field(
            fallback=(left, left + span / 4, right - span / 4, right)
        )
        self.stage2_wait_seconds = load_stage2_wait_seconds()
        self.reticle_calibration_active = False
        self.reticle_calibration_samples = []
        self.scan_calibration_active = False
        self.scan_calibration_saving = False
        self.field_selected_points = []
        self.field_selected_el_deg = None
        self.scan_pending_speeds = None
        self.setup_stop_telemetry_at = 0.0
        self.setup_stop_deadline = 0.0
        self.stage2_ref_preparing = False
        self.stage2_ref_ready = False
        self.stage2_search_wait_until = 0.0
        self.stage2_sweep = Stage2Sweep()
        self.stage3_distance = Stage3DistanceEstimator()
        self.forbidden_zones = {
            "fire": AngularZoneSelection(),
            "move": AngularZoneSelection(),
        }
        
        self.active_queue = []
        self.MAX_QUEUE = 4

        self.detector_loaded = False
        self.detector_use_half = False
        self.detector_tracker_name = ""
        self.detector_confidence = 0.0
        self.digital_zoom = DigitalZoom(
            zoom_in_button=None,
            zoom_out_button=None,
            anchor_normalized=self.reticle_normalized,
        )
        self.runtime = RuntimeCoordinator()
        self.shutdown_started = False
        self.shutdown_complete = False
        self.runtime.all_stopped.connect(self._on_runtime_stopped)
        self.runtime.set_reticle_normalized(self.reticle_normalized)
        self.runtime.vision_worker.model_ready.connect(self._on_detector_ready)
        self.runtime.vision_worker.failed.connect(self._on_detector_load_failed)
        self.runtime.camera_status.connect(self._on_camera_status)
        self.runtime.vision_worker.snapshot_ready.connect(self._handle_vision_snapshot)
        self.runtime.vision_worker.frame_ready.connect(self._handle_display_frame)
        self.runtime.vision_worker.inference_failed.connect(
            self._handle_inference_error
        )
        self.runtime.control_worker.cycle_ready.connect(self._handle_link_cycle)
        self.runtime.control_worker.tick_failed.connect(self._handle_control_error)
        self.link_snapshot = LinkSnapshot()
        self.joystick = DualSenseController()
        self.gamepad_state = GamepadState()
        self.keyboard_keys = set()
        self.keyboard_manual_rate = 1000
        self.last_keyboard_motion = None
        self.manual_laser_enabled = False
        self.laser_authorized = False
        self.xbee_motor_link = XBeeMotorLink(XBEE_MOTOR_PORT, XBEE_MOTOR_BAUD)
        self.last_joystick_connected = False
        self.detector_error = None
        self.camera_available = False
        self.camera_error_announced = False
        self.camera_fire_block_announced = False
        self.last_camera_frame_at = None
        self.last_inference_at = None
        self.vision_interlock_active = True
        self.last_frame_time = None
        self.display_fps = 0.0
        self._last_display_fps_value = None
        self.last_detections = []
        self.last_decision = PhaseDecision()
        self.inference_error_announced = False
        self.detector_runtime_failed = False
        self.runtime_devices_initialized = False
        self.runtime_devices_completed = False
        self.vision_capture_enabled = False
        self.vision_generation = 0
        
        self.setup_ui()
        QApplication.instance().installEventFilter(self)
        self.init_timer()
        self.init_runtime()
        
    def setup_ui(self):
        self.central_widget = QWidget()
        self.setCentralWidget(self.central_widget)
        
        self.main_layout = QHBoxLayout(self.central_widget)
        self.main_layout.setContentsMargins(10, 10, 10, 10)
        self.main_layout.setSpacing(12)
        
        self.build_left_panel()
        self.build_right_panel()
        
        self.main_layout.addLayout(self.left_panel, stretch=83) 
        self.main_layout.addLayout(self.right_panel, stretch=17) 
        
        self.apply_default_state()

    def build_left_panel(self):
        self.left_panel = QVBoxLayout()
        self.left_panel.setContentsMargins(0, 0, 0, 0)
        
        self.kamera_etiketi = QLabel("KAMERA SİNYALİ YOK")
        self.kamera_etiketi.setAlignment(Qt.AlignCenter)
        self.kamera_etiketi.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.kamera_etiketi.setObjectName("camera_label")
        
        kamera_font = QFont("Segoe UI", 36, QFont.Light)
        self.kamera_etiketi.setFont(kamera_font)

        # Aşama hazırlık listesi: sol üstteki logo düğmesi kartı hemen altında
        # açar/kapatır. Aşama başlatılınca kart kapanır.
        self.stage_checklist = StageChecklistWidget(
            STAGE_CHECKLISTS,
            {1: "AŞAMA-1", 3: "AŞAMA-2", 4: "AŞAMA-3"},
            self.kamera_etiketi,
        )
        self.btn_checklist = ChecklistButton(self.kamera_etiketi)
        self.btn_checklist.setToolTip("Aşama hazırlık listesi")
        self.btn_checklist.setAccessibleName("Aşama hazırlık listesi")
        self.btn_checklist.move(12, 12)
        self.stage_checklist.anchor = (12, 12 + self.btn_checklist.height() + 6)
        self.btn_checklist.toggled.connect(
            lambda _checked: self._sync_stage_checklist()
        )
        self.stage_checklist.close_requested.connect(
            lambda: self.btn_checklist.setChecked(False)
        )
        self.stage_checklist.progress_changed.connect(self._style_checklist_button)
        self._style_checklist_button()

        self.left_panel.addWidget(self.kamera_etiketi)

    def build_right_panel(self):
        self.right_panel = QVBoxLayout()
        self.right_panel.setContentsMargins(0, 0, 0, 0)
        self.right_panel.setSpacing(10)

        # --- 0. KONFİGÜRASYON (EN ÜST) ---
        self.config_group = QGroupBox("Konfigürasyon")
        self.config_layout = QHBoxLayout(self.config_group)
        self.config_layout.setContentsMargins(8, 12, 8, 8)
        self.config_layout.setSpacing(6)
        
        self.btn_crosshair = QPushButton("NİŞANGAH")
        self.btn_crosshair.setObjectName("crosshair_btn")
        self.btn_crosshair.clicked.connect(self.open_crosshair_dialog)
        
        self.btn_forbidden = QPushButton("YASAKLAMA")
        self.btn_forbidden.setObjectName("forbidden_btn")
        self.btn_forbidden.clicked.connect(self.open_forbidden_dialog)

        self.btn_laser_guard = QPushButton("FIRE")
        self.btn_laser_guard.setObjectName("laser_guard_btn")
        self.btn_laser_guard.setCheckable(True)
        self.btn_laser_guard.setChecked(False)
        self.btn_laser_guard.setFixedSize(56, 36)
        self.btn_laser_guard.setAccessibleName("Global lazer yetkisi")
        self.btn_laser_guard.setToolTip(
            "Global lazer yetkisi KAPALI — hiçbir aşama ateş üretemez"
        )
        self.btn_laser_guard.toggled.connect(self._on_laser_guard_toggled)

        self.btn_xbee_motor = QPushButton("T")
        self.btn_xbee_motor.setObjectName("xbee_motor_btn")
        self.btn_xbee_motor.setCheckable(True)
        self.btn_xbee_motor.setChecked(False)
        self.btn_xbee_motor.setFixedSize(36, 36)
        self.btn_xbee_motor.setAccessibleName("XBee test motoru açık/kapalı")
        self.btn_xbee_motor.setToolTip(
            "T (TEST): XBee üzerinden test motoru kartına AÇ/KAPA komutu gönderir"
        )
        self.btn_xbee_motor.toggled.connect(self._on_xbee_motor_toggled)

        self.btn_scan = QPushButton("84")
        self.btn_scan.setObjectName("scan_btn")
        self.btn_scan.setFixedSize(36, 36)
        self.btn_scan.setAccessibleName("Referans ve tarama ayarları")
        self.btn_scan.setToolTip("84: Aşama-2/3 SAHA noktaları, bekleme ve tarama hızları")
        self.btn_scan.clicked.connect(self.open_scan_dialog)

        # Operatör onaylı yeniden homing: homing hatası (FAULT) veya oturum
        # durması sonrası kart reset'lenmeden limit switch referansı yenilenir.
        self.btn_rehome = QPushButton("HOME")
        self.btn_rehome.setObjectName("rehome_btn")
        self.btn_rehome.setFixedSize(56, 36)
        self.btn_rehome.setEnabled(False)
        self.btn_rehome.setAccessibleName("Yeniden homing")
        self.btn_rehome.setToolTip(
            "YENİDEN HOMING: namlu limit switch'lere gidip referansa döner "
            "(yalnız operasyon dışında, onayla)"
        )
        self.btn_rehome.clicked.connect(self._on_rehome_clicked)

        self.config_layout.addWidget(self.btn_crosshair)
        self.config_layout.addWidget(self.btn_forbidden)
        self.config_layout.addWidget(self.btn_laser_guard)
        self.config_layout.addWidget(self.btn_xbee_motor)
        self.config_layout.addWidget(self.btn_scan)
        self.config_layout.addWidget(self.btn_rehome)

        # --- 1. AŞAMA VE MOD SEÇİMİ ---
        self.phase_group = QGroupBox("Sistem Modu")
        self.phase_layout = QVBoxLayout(self.phase_group)
        self.phase_layout.setContentsMargins(8, 12, 8, 8)
        self.phase_layout.setSpacing(6)
        
        # Üst Mode Toggle Butonları
        hbox_modes = QHBoxLayout()
        hbox_modes.setSpacing(4)
        self.btn_manual = QPushButton("MANUEL")
        self.btn_auton = QPushButton("OTONOM")
        self.mode_btns = [self.btn_manual, self.btn_auton]
        self.mode_group = QButtonGroup()
        self.mode_group.setExclusive(True)
        
        for i, b in enumerate(self.mode_btns):
            b.setCheckable(True)
            b.setObjectName("mode_toggle")
            b.setEnabled(False)
            self.mode_group.addButton(b, i+1)
            hbox_modes.addWidget(b)
            
        self.mode_group.buttonClicked.connect(self._on_mode_clicked)
        self.phase_layout.addLayout(hbox_modes)
        self.phase_layout.addSpacing(6)
        
        self.btn_p1 = QPushButton("AŞAMA-1")
        self.btn_p2 = QPushButton("AŞAMA-2")
        self.btn_p3 = QPushButton("AŞAMA-3")
        self.btn_ytnk5 = QPushButton("YTNK5")
        self.btn_ytnk6 = QPushButton("YTNK6")
        
        self.stage_btns = [self.btn_p1, self.btn_p2, self.btn_p3]
        self.ability_btns = [self.btn_ytnk5, self.btn_ytnk6]
        self.phase_btns = self.stage_btns + self.ability_btns
        self.btn_group = QButtonGroup()
        self.btn_group.setExclusive(True)
        
        for btn, phase_id in (
            (self.btn_p1, 1),
            (self.btn_p2, 3),
            (self.btn_p3, 4),
            (self.btn_ytnk5, 2),
            (self.btn_ytnk6, 5),
        ):
            btn.setCheckable(True)
            btn.setObjectName(
                "ability_btn" if btn in self.ability_btns else "phase_btn"
            )
            btn.setEnabled(False) # İlk açılışta pasif
            self.btn_group.addButton(btn, phase_id)

        for btn in self.stage_btns:
            self.phase_layout.addWidget(btn)

        ability_row = QHBoxLayout()
        ability_row.setSpacing(4)
        ability_row.addWidget(self.btn_ytnk5)
        ability_row.addWidget(self.btn_ytnk6)
        self.phase_layout.addLayout(ability_row)
            
        # Sinyal koptuğu/tanınmadığı için daha sağlam ve evrensel bir bağlama (PyQt Version Mismatch fix)
        self.btn_group.buttonClicked.connect(self._on_phase_button_clicked)
        
        self.btn_reset = QPushButton("MODU SIFIRLA")
        self.btn_reset.setObjectName("reset_btn")
        self.btn_reset.clicked.connect(self.apply_default_state)
        self.phase_layout.addWidget(self.btn_reset)
        
        # --- 2. HEDEF KUYRUĞU ---
        self.queue_group = QGroupBox("Kuyruk")
        self.queue_layout = QVBoxLayout(self.queue_group)
        self.queue_layout.setContentsMargins(8, 12, 8, 8)
        self.queue_layout.setSpacing(6)
        
        hedef_tipleri = ["Balistik Füze", "Helikopter", "F-16", "Mini İHA"]
        row1, row2 = QHBoxLayout(), QHBoxLayout()
        for i, tip in enumerate(hedef_tipleri):
            btn = QPushButton(tip)
            btn.setObjectName("compact_btn")
            btn.clicked.connect(lambda ch, t=tip: self.add_to_queue(t))
            (row1 if i < 2 else row2).addWidget(btn)
        
        self.queue_layout.addLayout(row1)
        self.queue_layout.addLayout(row2)
        
        self.slots = []
        for i in range(self.MAX_QUEUE):
            slot_btn = QPushButton(f"{i+1}. [BOŞ]")
            slot_btn.setObjectName("slot_btn")
            slot_btn.clicked.connect(lambda ch, idx=i: self.remove_from_queue_by_index(idx))
            self.slots.append(slot_btn)
            self.queue_layout.addWidget(slot_btn)
            
        # --- 4. OPERASYON VE SAYAÇ ---
        self.op_group = QGroupBox("Operasyon")
        self.op_layout = QVBoxLayout(self.op_group)
        self.op_layout.setContentsMargins(8, 12, 8, 8)
        self.op_layout.setSpacing(6)
        
        self.lbl_timer = QLabel("05:00")
        self.lbl_timer.setAlignment(Qt.AlignCenter)
        self.lbl_timer.setObjectName("timer_lbl")
        
        self.btn_operation = QPushButton("AŞAMAYI BAŞLAT")
        self.btn_operation.setObjectName("op_start")
        self.btn_operation.setMinimumHeight(45)
        self.btn_operation.clicked.connect(self.toggle_operation)
        
        self.op_layout.addWidget(self.lbl_timer)
        self.op_layout.addWidget(self.btn_operation)
        
        # --- 5. LOGLAR ---
        self.log_group = QGroupBox("Olay Akışı")
        self.log_layout = QVBoxLayout(self.log_group)
        self.log_layout.setContentsMargins(8, 12, 8, 8)
        
        self.log_console = QTextEdit()
        self.log_console.setReadOnly(True)
        # Uzun oturumda sınırsız büyüyen HTML belgesi her eklemede yeniden
        # yerleşim maliyetini artırıp arayüzü yavaşlatıyordu.
        self.log_console.document().setMaximumBlockCount(1500)
        
        status_row = QHBoxLayout()
        self.lbl_link = QLabel("MCU: BAŞLATILIYOR")
        self.lbl_link.setAlignment(Qt.AlignLeft | Qt.AlignBottom)
        self.lbl_link.setStyleSheet("color: #d29922; font-size: 10px;")

        self.lbl_fps = QLabel("FPS: 0")
        self.lbl_fps.setAlignment(Qt.AlignRight | Qt.AlignBottom)
        self.lbl_fps.setStyleSheet("color: #8b949e; font-size: 10px;")

        self.lbl_target_distance = QLabel("Hedef Uzaklığı: -- m")
        self.lbl_target_distance.setAlignment(Qt.AlignRight | Qt.AlignBottom)
        self.lbl_target_distance.setStyleSheet(
            "color: #8b949e; font-size: 10px;"
        )
        status_row.addWidget(self.lbl_link)
        status_row.addStretch(1)
        status_row.addWidget(self.lbl_target_distance)
        status_row.addSpacing(8)
        status_row.addWidget(self.lbl_fps)

        self.log_layout.addWidget(self.log_console)
        self.log_layout.addLayout(status_row)
        
        self.right_panel.addWidget(self.config_group)
        self.right_panel.addWidget(self.phase_group)
        self.right_panel.addWidget(self.queue_group)
        self.right_panel.addWidget(self.op_group)
        self.right_panel.addWidget(self.log_group, stretch=1)

    # --- LOJİK VE ACTION MİMARİSİ ---
    def _on_mode_clicked(self, btn):
        was_field_phase = self.current_phase in self.FIELD_PHASES
        index = self.mode_group.id(btn)
        
        # Alt fazları temizle
        self.btn_group.blockSignals(True)
        self.btn_group.setExclusive(False)
        for b in self.phase_btns: b.setChecked(False)
        self.btn_group.setExclusive(True)
        self.btn_group.blockSignals(False)
        
        self.ui_state_reset()
        
        if index == 1:
            self.append_log("> Mod Seçildi: MANUEL")
            self.btn_p1.setEnabled(True)
            self.btn_p2.setEnabled(False)
            self.btn_p3.setEnabled(False)
        else:
            self.append_log("> Mod Seçildi: OTONOM")
            self.btn_p1.setEnabled(False)
            self.btn_p2.setEnabled(True)
            self.btn_p3.setEnabled(True)
        for ability in self.ability_btns:
            ability.setEnabled(self.link_snapshot.can_start_operation)
        if was_field_phase:
            self._start_stage2_exit_park()

    def _on_phase_button_clicked(self, btn):
        """Eski PyQt5 sürümlerinde QButtonGroup int overload alamaması hatasına karşı kesin çözüm"""
        index = self.btn_group.id(btn)
        if index in self.ABILITY_PHASES:
            # Yetenekler MANUEL/OTONOM modundan bağımsızdır. Bir yetenek seçilince
            # mod seçimi ve ona bağlı aşama erişimleri pasifleştirilir.
            self.mode_group.blockSignals(True)
            self.mode_group.setExclusive(False)
            for mode_button in self.mode_btns:
                mode_button.setChecked(False)
            self.mode_group.setExclusive(True)
            self.mode_group.blockSignals(False)
            for stage_button in self.stage_btns:
                stage_button.setEnabled(False)
        self.phase_selected(index)

    def _on_laser_guard_toggled(self, checked):
        self.laser_authorized = bool(checked)
        self.runtime.set_fire_authorized(self.laser_authorized)
        if self.laser_authorized:
            self.btn_laser_guard.setToolTip(
                "Global lazer yetkisi AÇIK — aşama ve güvenlik kuralları geçerli"
            )
            self.append_log("> Global lazer yetkisi AÇIK.", True)
        else:
            self.btn_laser_guard.setToolTip(
                "Global lazer yetkisi KAPALI — hiçbir aşama ateş üretemez"
            )
            # Global izin, kontrolcünün set/reset ile tuttuğu manuel lazer
            # isteğinden bağımsızdır. İzin kapalıyken ControlArbiter FIRE_REQUEST
            # bitini maskeler; isteği burada silersek izin ikinci kez açıldığında
            # kontrolcü hâlâ AÇIK durumunda olsa bile lazer yeniden yetkilenemez.
            self.append_log("> Global lazer yetkisi KAPALI; ateş çıkışı kilitlendi.")
        if hasattr(self, "runtime"):
            self.process_control_tick()

    def _on_xbee_motor_toggled(self, checked):
        command = "1" if checked else "0"
        ok, err = self.xbee_motor_link.send(command)
        if ok:
            self.append_log(
                f"> XBee test motoru komutu gönderildi: "
                f"{'AÇIK' if checked else 'KAPALI'}."
            )
        else:
            self.append_log(
                f"> XBee test motoru komutu gönderilemedi "
                f"({XBEE_MOTOR_PORT}): {err}",
                True,
            )
            self.btn_xbee_motor.blockSignals(True)
            self.btn_xbee_motor.setChecked(not checked)
            self.btn_xbee_motor.blockSignals(False)

    def _rehome_allowed(self):
        snapshot = self.link_snapshot
        telemetry = snapshot.telemetry
        return bool(
            not self.is_operating
            and not self.is_parking
            and not self._manual_setup_active()
            and not self.stage2_ref_preparing
            and snapshot.mode == "serial"
            and telemetry is not None
            and telemetry.status
            not in (TelemetryStatus.HOMING, TelemetryStatus.PARKING)
        )

    def _on_rehome_clicked(self):
        if not self._rehome_allowed():
            self.append_log("Yeniden homing şu an yapılamaz (operasyon/homing sürüyor veya MCU yok).", True)
            return
        telemetry = self.link_snapshot.telemetry
        dialog = ConfirmDialog(
            "YENİDEN HOMING",
            "Namlu önce dikey, sonra yatay limit switch'e gidecek ve "
            "135° / 21° referansına dönecek. Hareket alanının boş ve güvenli "
            "olduğundan emin olun.",
            details=(
                f"MCU durumu: {telemetry.status.name}",
                f"Arıza kodu: {telemetry.fault.name}",
            ),
            confirm_text="Homing Başlat",
            cancel_text="Vazgeç",
            parent=self,
        )
        if dialog.exec_() != QDialog.Accepted:
            self.append_log("> Yeniden homing iptal edildi.")
            return
        # İlk açılıştaki gibi homing boyunca kamera akışı kapalı tutulur;
        # MCU hazır olunca temiz bir VideoCapture açılır.
        self.runtime.set_capture_enabled(False)
        self.vision_capture_enabled = False
        self.last_camera_frame_at = None
        self.btn_rehome.setEnabled(False)
        self.runtime.request_rehome()
        self.append_log("> YENİDEN HOMING istendi; MCU'ya HOME gönderiliyor.", True)

    def open_crosshair_dialog(self):
        dialog = CrosshairDialog(
            self.crosshair_settings.copy(), self.reticle_normalized, self
        )
        if dialog.exec_() == QDialog.Accepted:
            self.crosshair_settings = dialog.get_settings()
            self.append_log(f"> Nişangah güncellendi: {self.crosshair_settings['type']}")
            if dialog.calibration_requested:
                self._start_reticle_calibration()

    def _start_reticle_calibration(self):
        if self.is_operating:
            self.append_log(
                "Nişangah kalibrasyonu operasyon sırasında başlatılamaz.", True
            )
            return
        if not self._camera_frame_fresh(time.monotonic()):
            self.append_log(
                "Nişangah kalibrasyonu için güncel kamera görüntüsü gerekli.", True
            )
            return
        self.reticle_calibration_active = True
        self.reticle_calibration_samples.clear()
        self.kamera_etiketi.setCursor(Qt.CrossCursor)
        self.append_log(
            "> Nişangah kalibrasyonu: namlunun vurduğu noktaya 3 kez tıklayın."
        )

    def _cancel_reticle_calibration(self):
        if not self.reticle_calibration_active:
            return
        self.reticle_calibration_active = False
        self.reticle_calibration_samples.clear()
        self.kamera_etiketi.unsetCursor()
        self.append_log("> Nişangah kalibrasyonu iptal edildi.")

    def _manual_setup_active(self):
        return self.scan_calibration_active

    def _start_manual_setup(self):
        if (self.is_operating or self.is_parking or self.stage2_ref_preparing
                or self.scan_calibration_saving or self._manual_setup_active()):
            self.append_log("Ayar işlemi operasyon veya motor hareketi sırasında başlatılamaz.", True)
            return
        if not self.link_snapshot.can_start_operation:
            self.append_log("Ayar işlemi için MCU hazır değil.", True)
            return
        if not self._camera_frame_fresh():
            self.append_log("Ayar işlemi için güncel kamera görüntüsü gerekli.", True)
            return
        if self._turret_pose_deg() is None:
            self.append_log("Ayar işlemi için geçerli motor açıları gerekli.", True)
            return
        self._clear_keyboard_control()
        self.manual_laser_enabled = False
        if self.current_phase in self.FIELD_PHASES:
            self.stage2_ref_ready = False
            self.append_log(
                "> SAHA ayarı sonrası aşamayı yeniden seçerek ikinci noktaya konumlanın."
            )
        self.scan_calibration_active = True
        self.field_selected_points = []
        self.field_selected_el_deg = None
        self.append_log(
            "> SAHA 1/4: sol tarama sınırını seçin; Kare ile kaydedin. "
            "İkinci nokta Aşama-2/3 başlangıcıdır. ESC: iptal."
        )
        for button in (self.btn_crosshair, self.btn_forbidden,
                       self.btn_scan, self.btn_rehome):
            button.setEnabled(False)
        for button in self.mode_btns + self.phase_btns:
            button.setEnabled(False)
        self.btn_reset.setEnabled(False)
        self.btn_operation.setEnabled(False)
        self.process_control_tick()

    def _start_scan_calibration(self, speeds):
        self.scan_pending_speeds = speeds
        self._start_manual_setup()
        if not self.scan_calibration_active:
            self.scan_pending_speeds = None

    def _cancel_scan_calibration(self, reopen=True):
        if not self.scan_calibration_active:
            return
        self.scan_calibration_active = False
        self.field_selected_points = []
        self.field_selected_el_deg = None
        self.scan_pending_speeds = None
        self._clear_keyboard_control()
        self.process_control_tick()
        self._refresh_ready_controls()
        self.append_log("> Tarama sınırı seçimi iptal edildi.")
        if reopen:
            QTimer.singleShot(0, self.open_scan_dialog)

    def _on_setup_square_pressed(self):
        if self.scan_calibration_active:
            self._save_scan_calibration()

    def _save_scan_calibration(self):
        self._mark_setup_stop()
        self.scan_calibration_active = False
        self.scan_calibration_saving = True
        self._clear_keyboard_control()
        self.process_control_tick()
        QTimer.singleShot(150, self._finish_scan_calibration_save)

    def _mark_setup_stop(self):
        self.setup_stop_telemetry_at = self.link_snapshot.telemetry_at or 0.0
        self.setup_stop_deadline = time.monotonic() + 1.25

    def _settled_setup_pose(self, retry):
        telemetry = self.link_snapshot.telemetry
        if (
            telemetry is not None
            and self.link_snapshot.telemetry_at is not None
            and self.link_snapshot.telemetry_at > self.setup_stop_telemetry_at
            and telemetry.status == TelemetryStatus.HOLDING
        ):
            return self._turret_pose_deg() or False
        if time.monotonic() < self.setup_stop_deadline:
            QTimer.singleShot(50, retry)
            return None
        return False

    def _resume_setup_after_save_error(self):
        self.scan_calibration_saving = False
        self.scan_calibration_active = True
        self.process_control_tick()

    def _finish_scan_calibration_save(self):
        if not self.scan_calibration_saving or self.shutdown_started:
            return
        pose = self._settled_setup_pose(self._finish_scan_calibration_save)
        if pose is None:
            return
        if pose is False:
            self.append_log("Tarama sınırı kaydedilemedi: motor açıları yok.", True)
            self._resume_setup_after_save_error()
            return
        points = self.field_selected_points + [pose[0]]
        labels = ("sol sınır", "sol kol başlangıcı", "sağ kol başlangıcı", "sağ sınır")
        if len(points) > 1 and points[-1] <= points[-2]:
            self.append_log("SAHA noktaları soldan sağa artmalı; bu noktayı yeniden seçin.", True)
            self._resume_setup_after_save_error()
            return
        if len(points) < 4:
            self.field_selected_points = points
            if len(points) == 2:
                self.field_selected_el_deg = pose[1]
            self.scan_calibration_saving = False
            self.scan_calibration_active = True
            self.append_log(
                f"> SAHA {len(points)}/4 kaydedildi: {labels[len(points) - 1]} "
                f"{pose[0]:.2f}°"
                + (f" / {pose[1]:.2f}° (Aşama-2/3 başlangıcı)." if len(points) == 2 else ".")
                + f" Şimdi {labels[len(points)]} seçin."
            )
            self.process_control_tick()
            return
        left_az, _, _, right_az = points
        fast, slow = self.scan_pending_speeds
        candidate = replace(
            self.search_settings,
            az_min_deg=left_az,
            az_max_deg=right_az,
            el_deg=self.field_selected_el_deg,
            fast_deg_s=fast,
            slow_deg_s=slow,
        )
        problems = candidate.problems()
        for start, end in self.forbidden_zones["move"].intervals():
            if start < candidate.az_max_deg and end > candidate.az_min_deg:
                problems.append(f"Tarama aralığı hareket yasağı {start}–{end}° ile çakışıyor.")
        if problems:
            self.append_log("Sağ sınır kaydedilemedi: " + " ".join(problems), True)
            self._resume_setup_after_save_error()
            return
        try:
            save_stage2_field(points, candidate)
        except (OSError, ValueError) as exc:
            self.append_log(f"Tarama ayarı kaydedilemedi: {exc}", True)
            self._resume_setup_after_save_error()
            return
        self.search_settings = candidate
        self.stage2_field = tuple(points)
        self.scan_calibration_saving = False
        self.field_selected_points = []
        self.field_selected_el_deg = None
        self.scan_pending_speeds = None
        self.runtime.set_search_settings(candidate)
        self.process_control_tick()
        self.append_log(
            f"> SAHA 4/4 kaydedildi: {candidate.describe()}. "
            f"Aşama-2/3 başlangıcı {self.stage2_reference[0]:.2f}° / "
            f"{self.stage2_reference[1]:.2f}°. "
            "Ayar ekranı yeniden açılıyor."
        )
        self._send_search_settings()
        QTimer.singleShot(0, self.open_scan_dialog)

    def _record_reticle_click(self, position):
        pixmap = self.kamera_etiketi.pixmap()
        if pixmap is None or pixmap.isNull():
            return False
        offset_x = (self.kamera_etiketi.width() - pixmap.width()) / 2.0
        offset_y = (self.kamera_etiketi.height() - pixmap.height()) / 2.0
        x = position.x() - offset_x
        y = position.y() - offset_y
        if x < 0 or y < 0 or x > pixmap.width() or y > pixmap.height():
            self.append_log("Kalibrasyon tıklaması görüntü alanının dışında.", True)
            return True
        self.reticle_calibration_samples.append(
            (x / pixmap.width(), y / pixmap.height())
        )
        count = len(self.reticle_calibration_samples)
        self.append_log(f"> Nişangah örneği alındı ({count}/3).")
        if count < 3:
            return True

        calibrated = (
            statistics.median(point[0] for point in self.reticle_calibration_samples),
            statistics.median(point[1] for point in self.reticle_calibration_samples),
        )
        self.reticle_normalized = calibrated
        self.digital_zoom.set_anchor_normalized(calibrated)
        self.runtime.set_reticle_normalized(calibrated)
        save_reticle_normalized(calibrated)
        self.reticle_calibration_active = False
        self.reticle_calibration_samples.clear()
        self.kamera_etiketi.unsetCursor()
        self.append_log(
            f"> Nişangah kalibre edildi: X={calibrated[0]:.4f}, "
            f"Y={calibrated[1]:.4f}. Zoom ve takip referansı güncellendi."
        )
        return True
    
    def init_timer(self):
        self.timer = QTimer()
        self.timer.timeout.connect(self.update_timer)
        
    def update_timer(self):
        if self.time_left > 0:
            self.time_left -= 1
            mins = self.time_left // 60
            secs = self.time_left % 60
            self.lbl_timer.setText(f"{mins:02d}:{secs:02d}")
        else:
            self.timer.stop()
            self.append_log("SÜRE DOLDU! Operasyon sonlandırılıyor.", True)
            self.toggle_operation()

    def calibrate_system(self):
        self.append_log("> Optik kalibrasyon başlatıldı. Lensler ayarlanıyor...")
        self.append_log("> Kalibrasyon başarıyla tamamlandı. Netlik: %98.4", False)

    def apply_default_state(self):
        if self.is_operating:
            self.pending_reset_after_park = True
            self._request_operation_stop()
            return
        if self.is_parking:
            self.pending_reset_after_park = True
            return
        was_field_phase = self.current_phase in self.FIELD_PHASES
        self._apply_default_state_now()
        if was_field_phase:
            self._start_stage2_exit_park()

    def _start_stage2_exit_park(self):
        if self.is_parking or self.link_snapshot.mode != "serial":
            return
        self.stage2_ref_preparing = False
        self.stage2_ref_ready = False
        self.stage2_search_wait_until = 0.0
        self.stage2_sweep.reset()
        self.stage3_distance.reset()
        self._clear_target_distance()
        self.is_parking = True
        self.stage2_exit_parking = True
        self.runtime.request_park()
        for button in self.mode_btns + self.phase_btns:
            button.setEnabled(False)
        for button in (self.btn_reset, self.btn_operation, self.btn_scan,
                       self.btn_crosshair, self.btn_forbidden, self.btn_rehome):
            button.setEnabled(False)
        self.btn_operation.setText("PARKA DÖNÜYOR...")
        self.append_log("> SAHA aşamasından çıkıldı; 135° / 21° park konumuna dönülüyor.")
        self.process_control_tick()

    def _apply_default_state_now(self):
        self.current_phase = 0
        
        self.mode_group.blockSignals(True)
        self.mode_group.setExclusive(False)
        for b in self.mode_btns:
            b.setChecked(False)
            b.setEnabled(self.link_snapshot.can_start_operation)
        self.mode_group.setExclusive(True)
        self.mode_group.blockSignals(False)
        
        self.btn_group.blockSignals(True)
        self.btn_group.setExclusive(False)
        for btn in self.phase_btns: 
            btn.setChecked(False)
            btn.setEnabled(False)
        self.btn_group.setExclusive(True)
        self.btn_group.blockSignals(False)
        
        self.ui_state_reset()
        for ability in self.ability_btns:
            ability.setEnabled(self.link_snapshot.can_start_operation)
        self.append_log(">> MOD SIFIRLANDI.")

    def ui_state_reset(self):
        self.digital_zoom.reset()
        self.runtime.set_zoom_factor(self.digital_zoom.factor)
        self.runtime.configure_operation(False, 0, self.vision_generation)
        self.stage2_ref_preparing = False
        self.stage2_ref_ready = False
        self.stage2_search_wait_until = 0.0
        self.stage2_sweep.reset()
        self.stage3_distance.reset()
        self._clear_target_distance()
        if self.scan_calibration_active:
            self._cancel_scan_calibration(reopen=False)
        self.manual_laser_enabled = False
        self.last_inference_at = None
        self.vision_interlock_active = True
        self.last_decision = PhaseDecision()
        self.queue_group.setVisible(False)
        self.lbl_timer.setVisible(False)
        
        self.active_queue.clear()
        self.refresh_queue_ui()
        
        self.btn_operation.setEnabled(False)
        self.btn_operation.setText("AŞAMAYI BAŞLAT")
        self.btn_operation.setObjectName("op_start")
        # Global QSS güncellemeleri için doğru yenileme
        self.btn_operation.style().unpolish(self.btn_operation)
        self.btn_operation.style().polish(self.btn_operation)
        
        self.time_left = 300
        self.lbl_timer.setText("05:00")
        self.current_phase = 0

    def phase_selected(self, index):
        if self.is_operating or self.is_parking:
            return
        was_field_phase = self.current_phase in self.FIELD_PHASES and index not in self.FIELD_PHASES
        self.stage2_ref_preparing = False
        self.stage2_ref_ready = False
        self.stage2_search_wait_until = 0.0
        self.stage2_sweep.reset()
        self.stage3_distance.reset()
        self._clear_target_distance()
        self.current_phase = index
        isimler = {
            1: "AŞAMA-1",
            2: "YTNK5",
            3: "AŞAMA-2",
            4: "AŞAMA-3",
            5: "YTNK6",
        }
        self.append_log(f"Aşama Değiştirildi -> {isimler[index]}")
        # Sağ panelde aşama seçilince hazırlık listesi de o aşamanın sekmesine geçer.
        self.stage_checklist.select_stage(index)

        # Kuyruk ve Timer Görünürlüğü (Sadece A1=1)
        if index == 1:
            self.queue_group.setVisible(True)
            self.lbl_timer.setVisible(True)
        else:
            self.queue_group.setVisible(False)
            self.lbl_timer.setVisible(False)
            
        if index in self.FIELD_PHASES:
            self._start_stage2_ref_preparation()
        else:
            self.btn_operation.setText("AŞAMAYI BAŞLAT")
            self.btn_operation.setEnabled(True)
            self.process_control_tick()
            if was_field_phase:
                self._start_stage2_exit_park()

    def _start_stage2_ref_preparation(self):
        if not self.link_snapshot.can_start_operation:
            self.btn_operation.setEnabled(False)
            self.append_log(
                f"{self._field_phase_name()} referans hazırlığı başlatılamadı: MCU hazır değil.", True
            )
            return
        self.stage2_ref_preparing = True
        self.stage2_ref_ready = False
        self.btn_operation.setText("REFERANSA GİDİYOR...")
        self.btn_operation.setEnabled(False)
        for button in self.mode_btns + self.phase_btns:
            button.setEnabled(False)
        self.btn_reset.setEnabled(False)
        self.btn_crosshair.setEnabled(False)
        self.btn_forbidden.setEnabled(False)
        self.btn_scan.setEnabled(False)
        self.btn_rehome.setEnabled(False)
        self.append_log(
            f"> {self._field_phase_name()} SAHA 2. noktasına gidiliyor: {self.stage2_reference[0]:.2f}° / "
            f"{self.stage2_reference[1]:.2f}°."
        )
        self.process_control_tick()

    def toggle_operation(self):
        if self.current_phase == 0 or self.is_parking:
            return
        
        if not self.is_operating:
            if not self.link_snapshot.can_start_operation:
                self.append_log("Aşama başlatılamadı: MCU homing/park/config hazır değil.", True)
                return
            if self.current_phase in self.FIELD_PHASES and not self.stage2_ref_ready:
                self.append_log(
                    f"{self._field_phase_name()} başlatılamadı: SAHA 2. noktasına ulaşılmasını bekleyin.",
                    True,
                )
                return
            if self.current_phase in self.FIELD_PHASES and self.link_snapshot.search_active is not None:
                active = self.link_snapshot.search_active
                if (abs(active.az_min_deg - self.stage2_field[0]) > 0.01
                        or abs(active.az_max_deg - self.stage2_field[3]) > 0.01):
                    self.append_log(
                        f"{self._field_phase_name()} başlatılamadı: SAHA uçları MCU tarama ayarıyla eşleşmiyor.",
                        True,
                    )
                    return
            if self.current_phase == 1 and self.manual_laser_enabled:
                self.append_log("Aşama-1 başlatılamadı: önce X ile lazeri kapatın.", True)
                return
            if self.current_phase in self.VISION_PHASES and not self.detector_loaded:
                reason = self.detector_error or "Model henüz hazır değil."
                self.append_log(f"Görüntü işleme başlatılamadı: {reason}", True)
                return
            if self.current_phase in self.VISION_PHASES and not self._camera_frame_fresh():
                self.append_log("Görüntü işleme başlatılamadı: güncel kamera görüntüsü yok.", True)
                return

            self.is_operating = True
            # Aşama başlarken hazırlık listesi kapanır; bitince düğmeyle açılır.
            self.btn_checklist.setChecked(False)
            self.stage3_distance.reset()
            self._clear_target_distance()
            if self.current_phase in self.FIELD_PHASES:
                active_search = self.link_snapshot.search_active or self.search_settings
                self.stage2_sweep.begin(
                    self.stage2_field, active_search.fast_deg_s,
                    rearm_after_target_loss=self.current_phase == 4,
                )
            # Her iki SAHA aşaması ilk hedefi SAHA 2. noktasında bekler.
            self.stage2_search_wait_until = (
                time.monotonic() + self.stage2_wait_seconds
                if self.current_phase in self.FIELD_PHASES and self.stage2_wait_seconds > 0 else 0.0
            )
            self.manual_laser_enabled = False
            self._clear_keyboard_control()
            self.last_detections = []
            self.last_decision = PhaseDecision()
            self.last_inference_at = None
            self.vision_interlock_active = True
            self.inference_error_announced = False
            self.detector_runtime_failed = False
            self.vision_generation += 1
            self.runtime.set_fire_authorized(self.laser_authorized)
            self.runtime.configure_operation(
                True,
                self.current_phase,
                self.vision_generation,
            )
            for btn in self.mode_btns: btn.setEnabled(False)
            for btn in self.phase_btns: btn.setEnabled(False)
            self.btn_reset.setEnabled(False)
            self.btn_crosshair.setEnabled(False)
            self.btn_forbidden.setEnabled(False)
            self.btn_scan.setEnabled(False)
            
            self.btn_operation.setText("AŞAMAYI SONLANDIR")
            self.btn_operation.setObjectName("op_stop")
            self.btn_operation.style().unpolish(self.btn_operation)
            self.btn_operation.style().polish(self.btn_operation)
            self.append_log(f">>> OPERASYON BAŞLADI", False)
            if self.current_phase in self.FIELD_PHASES:
                self.stage2_ref_ready = False
                if self.stage2_wait_seconds > 0:
                    self.append_log(
                        f"> {self._field_phase_name()} SAHA 2. noktasında balon bekliyor "
                        f"(en fazla {self.stage2_wait_seconds} sn)."
                    )
                else:
                    self.append_log(f"> {self._field_phase_name()} ilk bekleme kapalı; SAHA taraması başlıyor.")
            
            if self.current_phase == 1: # Zamanlayıcı Sadece A1(1) de akar
                self.timer.start(1000)
            elif self.current_phase in self.VISION_PHASES:
                self.append_log("> Görüntü işleme aktif.")
                if self.current_phase == 5:
                    self.append_log("> YTNK6: sınıflandırma aktif, hareket PS5 joystick ile manuel.")
        else:
            self._request_operation_stop()

    def _request_operation_stop(self):
        if not self.is_operating or self.is_parking:
            return
        had_vision_processing = self.current_phase in self.VISION_PHASES
        self.is_operating = False
        self.is_parking = True
        self.stage2_search_wait_until = 0.0
        self.stage2_sweep.reset()
        self.stage3_distance.reset()
        self._clear_target_distance()
        # Kamera park boyunca açık ve okunuyor kalır. Kapatmak DirectShow
        # cihazını serbest bırakıp park sonrası 3-4 sn'lik yeniden açılışa
        # (donuk görüntü) yol açıyordu. Cihaz yalnız homing öncesi bırakılır.
        self.vision_generation += 1
        self._clear_keyboard_control()
        self.manual_laser_enabled = False
        self.last_inference_at = None
        self.vision_interlock_active = True
        self.runtime.configure_operation(False, 0, self.vision_generation)
        self.timer.stop()
        self.runtime.request_park()

        for btn in self.mode_btns + self.phase_btns:
            btn.setEnabled(False)
        self.btn_reset.setEnabled(False)
        self.btn_crosshair.setEnabled(False)
        self.btn_forbidden.setEnabled(False)
        self.btn_scan.setEnabled(False)
        self.btn_operation.setEnabled(False)
        self.btn_operation.setText("REFERANSA DÖNÜYOR...")
        self.btn_operation.setObjectName("op_stop")
        self.btn_operation.style().unpolish(self.btn_operation)
        self.btn_operation.style().polish(self.btn_operation)
        self.append_log(">>> OPERASYON SONLANDI; PARK komutu gönderiliyor.", True)

        if had_vision_processing:
            self.last_detections = []
            self.last_decision = PhaseDecision()
            self.append_log("> Görüntü işleme pasif.")

        self.time_left = 300
        self.lbl_timer.setText("05:00")
        self.process_control_tick()

    def _finish_operation_stop(self):
        if not self.is_parking:
            return
        self.is_parking = False
        was_stage2_exit = self.stage2_exit_parking
        self.stage2_exit_parking = False
        self.runtime.clear_park_request()
        self.append_log(
            ">>> 135° / 21° park tamamlandı; sistem beklemede."
            if was_stage2_exit else ">>> REFERANS KONUMUNA ULAŞILDI; sistem beklemede."
        )

        if self.pending_reset_after_park:
            self.pending_reset_after_park = False
            self._apply_default_state_now()
            return

        for btn in self.mode_btns:
            btn.setEnabled(True)
        mode_id = self.mode_group.checkedId()
        if mode_id == 1:
            self.btn_p1.setEnabled(True)
        elif mode_id == 2:
            self.btn_p2.setEnabled(True)
            self.btn_p3.setEnabled(True)
        for ability in self.ability_btns:
            ability.setEnabled(True)
        self.btn_reset.setEnabled(True)
        self.btn_crosshair.setEnabled(True)
        self.btn_forbidden.setEnabled(True)
        self.btn_scan.setEnabled(True)
        self.btn_operation.setEnabled(self.current_phase != 0)
        self.btn_operation.setText("AŞAMAYI BAŞLAT")
        self.btn_operation.setObjectName("op_start")
        self.btn_operation.style().unpolish(self.btn_operation)
        self.btn_operation.style().polish(self.btn_operation)
        if self.current_phase in self.FIELD_PHASES:
            self._start_stage2_ref_preparation()

    def add_to_queue(self, tp):
        if len(self.active_queue) < self.MAX_QUEUE:
            self.active_queue.append(tp)
            self.refresh_queue_ui()
            self.append_log(f"+ Kuyruğa Eklendi: {tp}")
        else:
            self.append_log("Slotlar (4/4) Dolu!", True)

    def remove_from_queue_by_index(self, index):
        if index < len(self.active_queue):
            removed = self.active_queue.pop(index)
            self.refresh_queue_ui()
            self.append_log(f"- Silindi: {removed}", True)

    def refresh_queue_ui(self):
        for i in range(self.MAX_QUEUE):
            if i < len(self.active_queue):
                val = self.active_queue[i]
                self.slots[i].setText(f"{i+1}. {val}")
                self.slots[i].setStyleSheet("color: #d4a32c;")
            else:
                self.slots[i].setText(f"{i+1}. [BOŞ]")
                self.slots[i].setStyleSheet("color: #8b949e;")

    # --- TEK AKIŞLI KAMERA VE GÖRÜNTÜ İŞLEME ---
    def init_runtime(self):
        self.control_timer = QTimer(self)
        self.control_timer.setTimerType(Qt.PreciseTimer)
        self.control_timer.setInterval(CONTROL_INTERVAL_MS)
        self.control_timer.timeout.connect(
            lambda: self.process_control_tick(immediate=False)
        )

        self.joystick_timer = QTimer(self)
        self.joystick_timer.setTimerType(Qt.PreciseTimer)
        self.joystick_timer.setInterval(JOYSTICK_POLL_INTERVAL_MS)
        self.joystick_timer.timeout.connect(self.process_joystick_tick)
        QTimer.singleShot(0, self.initialize_runtime)

    def initialize_runtime(self):
        if self.shutdown_started:
            return
        self.append_log("> YOLO26m modeli hazırlanıyor...")
        self.runtime.start_vision()

    def _on_detector_ready(self, status):
        if self.shutdown_started:
            return
        self.detector_loaded = True
        self.detector_use_half = status.use_half
        self.detector_tracker_name = status.tracker_name
        self.detector_confidence = status.confidence
        self.append_log(
            f"> YOLO26m hazır: 640x640, {status.device_name}, "
            f"{status.backend_name}, {status.tracker_name}, eşik {status.confidence:.2f}."
        )
        if status.fallback_reason:
            self.append_log(
                f"> TensorRT kullanılamadı; PyTorch fallback aktif: "
                f"{status.fallback_reason}",
                True,
            )
        self._finish_runtime_initialization()

    def _on_detector_load_failed(self, message):
        if self.shutdown_started:
            return
        self.detector_loaded = False
        self.detector_error = str(message)
        self.append_log(f"Model yüklenemedi: {message}", True)
        self._finish_runtime_initialization()

    def _finish_runtime_initialization(self):
        if self.runtime_devices_initialized or self.shutdown_started:
            return
        self.runtime_devices_initialized = True

        self.joystick.initialize()
        self.runtime.start_control()
        # Tarama ayarı ilk ayar akışında yasak alanlarla birlikte MCU'ya gider.
        self.runtime.set_search_settings(self.search_settings)
        self.runtime.configure_link(self._zone_definitions(), home_after=True)
        self.runtime.initialize_camera()
        # Baslangic kontrol karesinden sonra UVC akisini homing boyunca acik
        # ve okunmadan birakma. READY olunca temiz bir VideoCapture acilir.
        self.runtime.set_capture_enabled(False)

    def _complete_runtime_initialization(self):
        if self.runtime_devices_completed or self.shutdown_started:
            return
        self.runtime_devices_completed = True
        self.append_log("> Kamera canlı akışı MCU homing/park tamamlanana kadar beklemede.")
        self.process_control_tick(immediate=False)
        self.runtime.set_link_ticking_enabled(True)
        self.control_timer.start()
        self.joystick_timer.start()

    def _zone_definitions(self):
        definitions = []
        for zone_type, key in (
            (ZoneType.MOVEMENT_FORBIDDEN, "move"),
            (ZoneType.FIRE_FORBIDDEN, "fire"),
        ):
            definitions.extend(
                zone_definitions_for_selection(
                    self.forbidden_zones[key], zone_type, ZoneDefinition
                )
            )
        return definitions

    def process_joystick_tick(self):
        previous = self.gamepad_state
        current = self.joystick.poll()
        self.gamepad_state = current
        for message in current.events:
            self.append_log(f"> {message}", "kesildi" in message or "açılamadı" in message)

        if current.connected != previous.connected:
            state = "BAĞLI" if current.connected else "BAĞLI DEĞİL"
            self.append_log(f"> PS5 durumu: {state}", not current.connected)
            if previous.connected and not current.connected and (
                self.is_operating or self._manual_setup_active()
            ):
                if self._manual_setup_active():
                    self.append_log(
                        "PS5 bağlantısı kesildi; ayar hareketi durduruldu. "
                        "Ok tuşları kullanılabilir.",
                        True,
                    )
                    self.process_control_tick()
                    return
                if self.current_phase == 1:
                    self.manual_laser_enabled = False
                    self.append_log("PS5 bağlantısı kesildi; Aşama-1 klavye kontrolüyle devam ediyor.", True)
                    self.append_log("> Güvenlik: manuel lazer isteği kapatıldı.", True)
                    self.process_control_tick()
                elif self.current_phase == 5:
                    self.append_log(
                        "PS5 bağlantısı kesildi; YTNK6 manuel hareketi durduruldu.",
                        True,
                    )
                    self.process_control_tick()

        if current.square_pressed and self._manual_setup_active():
            self._on_setup_square_pressed()

        # DualSense Daire: arayüzdeki T (TEST) düğmesiyle aynı XBee motor toggle'ı.
        if current.test_motor_pressed:
            self.btn_xbee_motor.toggle()

        if (
            self.is_operating
            and self.current_phase in (1, 5)
            and current.precision != previous.precision
        ):
            state = "AKTİF (sabit düşük hız)" if current.precision else "PASİF"
            self.append_log(f"> L2 hassas hareket: {state}")

        if self.is_operating and self.current_phase == 1:
            if current.zoom_in_pressed:
                factor = self.digital_zoom.zoom_in()
                self.runtime.set_zoom_factor(factor)
                self.append_log(f"> Dijital zoom: {factor:.1f}x")
            if current.zoom_out_pressed:
                factor = self.digital_zoom.zoom_out()
                self.runtime.set_zoom_factor(factor)
                self.append_log(f"> Dijital zoom: {factor:.1f}x")

            # Ayrı set/reset: X kapatma komutu Üçgen açmadan önceliklidir.
            if current.laser_off_pressed:
                self.manual_laser_enabled = False
                self.append_log("> X: manuel lazer isteği KAPALI.")
                # Set/reset kenarında 50 ms periyodik zamanlayıcı beklenmez.
                self.process_control_tick()
            elif current.laser_on_pressed:
                if not self.laser_authorized:
                    self.manual_laser_enabled = False
                    self.append_log(
                        "> Üçgen reddedildi: önce global lazer yetkisini açın.",
                        True,
                    )
                elif self._camera_frame_fresh():
                    self.manual_laser_enabled = True
                    self.camera_fire_block_announced = False
                    self.append_log("> Üçgen: manuel lazer isteği AÇIK.", True)
                else:
                    self.manual_laser_enabled = False
                    self.camera_fire_block_announced = True
                    self.append_log(
                        "> Üçgen reddedildi: güncel kamera görüntüsü yok.",
                        True,
                    )
                self.process_control_tick()

    def eventFilter(self, watched, event):
        if self._manual_setup_active() and event.type() == QEvent.KeyPress:
            if event.key() == Qt.Key_Escape:
                self._cancel_scan_calibration()
                return True
            if event.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter):
                if not event.isAutoRepeat():
                    self._on_setup_square_pressed()
                return True
        if self.reticle_calibration_active:
            if (
                watched is self.kamera_etiketi
                and event.type() == QEvent.MouseButtonPress
            ):
                if event.button() == Qt.LeftButton:
                    return self._record_reticle_click(event.pos())
                if event.button() == Qt.RightButton:
                    self._cancel_reticle_calibration()
                    return True
            if (
                event.type() == QEvent.KeyPress
                and event.key() == Qt.Key_Escape
            ):
                self._cancel_reticle_calibration()
                return True
        if (
            (self.is_operating and self.current_phase == 1)
            or self._manual_setup_active()
        ) and event.type() in (QEvent.KeyPress, QEvent.KeyRelease):
            key = event.key()
            arrows = {Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down}
            is_press = event.type() == QEvent.KeyPress
            if key in (Qt.Key_Plus, Qt.Key_Equal, Qt.Key_Minus):
                if is_press and not event.isAutoRepeat():
                    factor = (
                        self.digital_zoom.zoom_out()
                        if key == Qt.Key_Minus
                        else self.digital_zoom.zoom_in()
                    )
                    self.runtime.set_zoom_factor(factor)
                    action = "uzaklaştır" if key == Qt.Key_Minus else "yakınlaştır"
                    self.append_log(f"> Klavye zoom {action}: {factor:.1f}x")
                return True
            if key in arrows:
                if event.isAutoRepeat():
                    return True
                if is_press:
                    self.keyboard_keys.add(key)
                else:
                    self.keyboard_keys.discard(key)
                self._log_keyboard_motion()
                return True
        return super().eventFilter(watched, event)

    def _keyboard_axes(self):
        x = int(Qt.Key_Right in self.keyboard_keys) - int(Qt.Key_Left in self.keyboard_keys)
        y = int(Qt.Key_Up in self.keyboard_keys) - int(Qt.Key_Down in self.keyboard_keys)
        return x * self.keyboard_manual_rate, y * self.keyboard_manual_rate

    def _log_keyboard_motion(self):
        x, y = self._keyboard_axes()
        parts = []
        if x: parts.append("SAĞ" if x > 0 else "SOL")
        if y: parts.append("YUKARI" if y > 0 else "AŞAĞI")
        motion = "+".join(parts) if parts else "DUR"
        if motion != self.last_keyboard_motion:
            self.append_log(f"> Klavye hareket: {motion} (NORMAL-SABİT)")
            self.last_keyboard_motion = motion

    def _clear_keyboard_control(self):
        self.keyboard_keys.clear()
        self.last_keyboard_motion = None

    def _camera_frame_fresh(self, now=None):
        now = time.monotonic() if now is None else now
        return (
            self.camera_available
            and self.last_camera_frame_at is not None
            and now - self.last_camera_frame_at <= CAMERA_FRAME_TIMEOUT_SECONDS
        )

    def _vision_result_fresh(self, now=None):
        now = time.monotonic() if now is None else now
        return (
            self.last_inference_at is not None
            and now - self.last_inference_at <= VISION_RESULT_TIMEOUT_SECONDS
        )

    def _invalidate_vision(self, message=None):
        was_active = self.vision_interlock_active
        self.vision_generation += 1
        self.runtime.invalidate_vision(self.vision_generation)
        self.last_inference_at = None
        self.last_detections = []
        self.last_decision = PhaseDecision()
        self._clear_target_distance()
        self.vision_interlock_active = True
        if message and not was_active:
            self.append_log(message, True)

    def _style_checklist_button(self):
        """Logo düğmesinin çerçevesi bütün aşamalar bitince yeşile döner."""
        self.btn_checklist.set_complete(self.stage_checklist.all_complete)
        self.btn_checklist.update()

    def _sync_stage_checklist(self):
        """Operasyon ve kalibrasyon sırasında düğme ve liste görüntüyü kapatmaz."""
        free = not (
            self.is_operating
            or self.reticle_calibration_active
            or self.scan_calibration_active
            or self.scan_calibration_saving
        )
        panel_visible = free and self.btn_checklist.isChecked()
        if self.btn_checklist.isHidden() == free:
            self.btn_checklist.setVisible(free)
        if self.stage_checklist.isHidden() == panel_visible:
            self.stage_checklist.setVisible(panel_visible)
        if panel_visible:
            self.stage_checklist.raise_()
        if free:
            self.btn_checklist.raise_()
        self._style_checklist_button()

    def process_control_tick(self, immediate=True):
        self._sync_stage_checklist()
        now = time.monotonic()
        if (
            self.is_operating and self.current_phase in self.FIELD_PHASES
            and self.stage2_search_wait_until
            and now >= self.stage2_search_wait_until
        ):
            self.stage2_search_wait_until = 0.0
            self.append_log(
                f"> İlk balon için {self.stage2_wait_seconds} sn doldu; tarama başlıyor."
            )
        if self.is_operating and self.current_phase == 1:
            if self.manual_laser_enabled and not self._camera_frame_fresh(now):
                self.manual_laser_enabled = False
                if not self.camera_fire_block_announced:
                    self.append_log(
                        "> Kamera görüntüsü bayat/kesik; manuel lazer isteği kapatıldı.",
                        True,
                    )
                    self.camera_fire_block_announced = True
        elif self.is_operating and self.current_phase in self.VISION_PHASES:
            if not self._vision_result_fresh(now) and not self.vision_interlock_active:
                message = (
                    "> YTNK6 görüntü sonucu güncel değil; sınıflandırma geçersiz kılındı."
                    if self.current_phase == 5
                    else "> Görüntü işleme sonucu güncel değil; otonom komut HOLD'a alındı."
                )
                self._invalidate_vision(message)
        keyboard_x, keyboard_y = self._keyboard_axes()
        self.runtime.set_control_state(
            ControlStateSnapshot(
                operating=self.is_operating,
                calibration_manual=self._manual_setup_active(),
                stage2_ref_preparing=self.stage2_ref_preparing,
                stage2_ref_az_cdeg=round(self.stage2_reference[0] * 100),
                stage2_ref_el_cdeg=round(self.stage2_reference[1] * 100),
                stage2_search_wait_until=self.stage2_search_wait_until,
                stage2_search_direction_token=self.stage2_sweep.direction_token,
                stage2_returning_to_ref=self.stage2_sweep.returning,
                stage2_waiting_at_ref=self.stage2_sweep.waiting_at_reference,
                phase=self.current_phase,
                keyboard_x=keyboard_x,
                keyboard_y=keyboard_y,
                gamepad_x=round(self.gamepad_state.pan * 1000),
                gamepad_y=round(self.gamepad_state.tilt * 1000),
                manual_precision=self.gamepad_state.precision,
                manual_fire=self.manual_laser_enabled,
                laser_authorized=self.laser_authorized,
                camera_frame_at=self.last_camera_frame_at,
                vision_generation=self.vision_generation,
                created_at=now,
                valid_until=now + self.CONTROL_STATE_VALIDITY_SECONDS,
            ),
            immediate=immediate,
        )

    def _handle_control_error(self, message):
        if self.shutdown_started:
            return
        self.append_log(f"Kontrol paketi oluşturulamadı: {message}", True)

    def _handle_link_cycle(self, snapshot, events):
        if self.shutdown_started:
            return
        self.link_snapshot = snapshot
        telemetry = snapshot.telemetry
        if (
            self.is_operating and self.current_phase in self.FIELD_PHASES
            and self.stage2_sweep.returning and telemetry is not None
            and telemetry.flags & TelemetryFlag.COMMAND_REJECTED
        ):
            self.stage2_sweep.abort_return()
            self.append_log(
                f"SAHA sonrası referans dönüşü reddedildi ({telemetry.fault.name}); "
                "namlu HOLD konumunda. Hareket yasağını kontrol edin.", True
            )
            self.process_control_tick()
        if self.is_operating and self.current_phase in self.FIELD_PHASES and telemetry is not None:
            if telemetry.flags & TelemetryFlag.LASER_ON:
                self.stage2_sweep.mark_laser_on()
            if (
                self.stage2_sweep.returning
                and telemetry.status == TelemetryStatus.HOLDING
                and telemetry.flags & TelemetryFlag.POSITION_REACHED
                and abs(telemetry.azimuth_cdeg / 100.0 - self.stage2_reference[0]) <= 0.35
                and abs(telemetry.elevation_cdeg / 100.0 - self.stage2_reference[1]) <= 0.35
            ):
                self.stage2_sweep.reached_reference()
                self.append_log(f"> Boş SAHA turu tamamlandı; {self._field_phase_name()} referansta hedef bekliyor.")
                self.process_control_tick()
            elif (telemetry.status == TelemetryStatus.SEARCHING
                  and telemetry.azimuth_cdeg <= 27000):
                if self.stage2_sweep.observe_search_azimuth(telemetry.azimuth_cdeg / 100.0):
                    self.append_log("> Sağ ve sol SAHA dönüşleri tamamlandı; referansa dönülüyor.")
                    self.process_control_tick()
        if (
            self.stage2_ref_preparing
            and telemetry is not None
            and telemetry.flags & TelemetryFlag.COMMAND_REJECTED
        ):
            self.stage2_ref_preparing = False
            self.stage2_ref_ready = False
            self.btn_operation.setText("AŞAMAYI BAŞLAT")
            self.append_log(
                f"{self._field_phase_name()} referans hazırlığı MCU tarafından reddedildi: "
                f"{telemetry.fault.name}.",
                True,
            )
            self.process_control_tick()
        if (
            self.stage2_ref_preparing
            and self.current_phase in self.FIELD_PHASES
            and telemetry is not None
            and telemetry.status == TelemetryStatus.HOLDING
            and telemetry.flags & TelemetryFlag.POSITION_REACHED
            and telemetry.azimuth_cdeg <= 27000
            and telemetry.elevation_cdeg <= 9000
            and abs(telemetry.azimuth_cdeg / 100.0 - self.stage2_reference[0])
            <= 0.35
            and abs(telemetry.elevation_cdeg / 100.0 - self.stage2_reference[1])
            <= 0.35
        ):
            self.stage2_ref_preparing = False
            self.stage2_ref_ready = True
            self.btn_operation.setText("AŞAMAYI BAŞLAT")
            self.append_log(
                f"> {self._field_phase_name()} hazır: referans {telemetry.azimuth_cdeg / 100.0:.2f}° / "
                f"{telemetry.elevation_cdeg / 100.0:.2f}° konumunda bekleniyor."
            )
            # GOTO_STAGE2_REF heartbeat'ini hemen HOLD'a çevir.
            self.process_control_tick()
        link_changed = False
        telemetry_stale = False
        for event in events:
            self.append_log(f"> {event.message}", event.is_error)
            if event.kind == "link_changed":
                link_changed = True
            elif event.kind == "telemetry_stale":
                telemetry_stale = True
        # MCU FAULT'a düşerse (veya oturum durursa) kontrol paketi gitmez;
        # arayüz "operasyon sürüyor" durumunda kalmasın.
        session_fault = (
            snapshot.session_state == "fault"
            and (self.is_operating or self.is_parking or self.stage2_ref_preparing
                 or self._manual_setup_active())
        )

        if link_changed or telemetry_stale or session_fault:
            had_active_operation = (
                self.is_operating
                or self.is_parking
                or self._manual_setup_active()
                or self.stage2_ref_preparing
            )
            self.is_operating = False
            self.is_parking = False
            self.stage2_exit_parking = False
            self.stage2_ref_preparing = False
            self.stage2_ref_ready = False
            self.stage2_search_wait_until = 0.0
            self.stage2_sweep.reset()
            self.stage3_distance.reset()
            self._clear_target_distance()
            self.scan_calibration_active = False
            self.scan_calibration_saving = False
            self.field_selected_points = []
            self.field_selected_el_deg = None
            self.scan_pending_speeds = None
            self.runtime.set_capture_enabled(False)
            self.vision_capture_enabled = False
            self.vision_generation += 1
            self.last_camera_frame_at = None
            self.runtime.clear_park_request()
            self.runtime.configure_operation(False, 0, self.vision_generation)
            self.timer.stop()
            self.pending_reset_after_park = False
            self._apply_default_state_now()
            for btn in self.mode_btns + self.phase_btns:
                btn.setEnabled(False)
            self.btn_operation.setEnabled(False)
            if had_active_operation:
                if telemetry_stale:
                    reason = "MCU telemetrisi bayatladı"
                elif session_fault:
                    reason = "MCU FAULT/oturum durdu (gerekirse HOME ile yeniden homing)"
                else:
                    reason = "Bağlantı türü değişti"
                self.append_log(f"{reason}; aktif operasyon iptal edildi.", True)

        rehome_allowed = self._rehome_allowed()
        if self.btn_rehome.isEnabled() != rehome_allowed:
            self.btn_rehome.setEnabled(rehome_allowed)
        self._update_link_label()
        if self.is_parking and snapshot.park_complete:
            self._finish_operation_stop()
        elif snapshot.can_start_operation and not self.is_operating:
            if not self.vision_capture_enabled:
                self.runtime.set_capture_enabled(True)
                self.vision_capture_enabled = True
                self.append_log("> MCU hazır; kamera canlı akışı başlatıldı.")
            self._refresh_ready_controls()

    def _refresh_ready_controls(self):
        if self.is_parking:
            return
        if (
            self._manual_setup_active()
            or self.scan_calibration_saving
            or self.stage2_ref_preparing
        ):
            self.btn_scan.setEnabled(False)
            self.btn_operation.setEnabled(False)
            return
        for btn in self.mode_btns:
            btn.setEnabled(True)
        mode_id = self.mode_group.checkedId()
        if mode_id == 1:
            self.btn_p1.setEnabled(True)
        elif mode_id == 2:
            self.btn_p2.setEnabled(True)
            self.btn_p3.setEnabled(True)
        for ability in self.ability_btns:
            ability.setEnabled(True)
        self.btn_operation.setEnabled(
            self.current_phase != 0
            and (self.current_phase not in self.FIELD_PHASES or self.stage2_ref_ready)
        )
        self.btn_scan.setEnabled(True)
        self.btn_crosshair.setEnabled(True)
        self.btn_forbidden.setEnabled(True)
        self.btn_reset.setEnabled(True)

    def _update_link_label(self):
        telemetry = self.link_snapshot.telemetry
        status = telemetry.status.name if telemetry is not None else "BAŞLATILIYOR"
        self.lbl_link.setText(f"{self.link_snapshot.mode_label} · {status}")
        if telemetry is not None and telemetry.flags & TelemetryFlag.FAULT_PRESENT:
            color = "#ff7b72"
        elif self.link_snapshot.mode == "serial":
            color = "#3fb950"
        else:
            color = "#d29922"
        self.lbl_link.setStyleSheet(f"color: {color}; font-size: 10px;")

    def _on_camera_status(self, status):
        if self.shutdown_started:
            return
        self.camera_available = bool(status.available)
        if status.available:
            self.last_camera_frame_at = None
            self.last_frame_time = None
            self.display_fps = 0.0
            self.camera_error_announced = False
            fps_text = f"{status.fps:.1f} FPS" if status.fps > 0 else "FPS bilinmiyor"
            format_parts = [item for item in (status.backend_name, status.fourcc) if item]
            format_text = f", {'/'.join(format_parts)}" if format_parts else ""
            self.append_log(
                f"> {status.source_name}[{status.source_index}] hazır: "
                f"{status.width}x{status.height}, {fps_text}{format_text}."
            )
        else:
            self._handle_camera_unavailable()
            self.show_camera_error()
            if not self.camera_error_announced:
                message = (
                    "Kamera sinyali kesildi; yeniden bağlanılıyor."
                    if status.reason == "signal_lost"
                    else "Kamera bulunamadı; bağlantı bekleniyor."
                )
                self.append_log(message, True)
                self.camera_error_announced = True
        self._complete_runtime_initialization()

    def _handle_camera_unavailable(self):
        self.camera_available = False
        self.last_camera_frame_at = None
        if self.is_operating:
            self._invalidate_vision()
            # Eski FIRE/TRACK komutunun bir sonraki 50 ms tikini beklemeden kesilmesi.
            self.process_control_tick()

    def _handle_display_frame(self, snapshot):
        try:
            if self.shutdown_started:
                return
            if snapshot.generation != self.vision_generation:
                return
            self.camera_available = True
            self.last_camera_frame_at = snapshot.captured_at
            self.camera_fire_block_announced = False
            fps = self.update_display_fps()
            self.render_camera_frame(snapshot.frame, fps)
        finally:
            self.runtime.acknowledge_frame()

    def _handle_vision_snapshot(self, snapshot):
        if self.shutdown_started:
            return
        if snapshot.generation != self.vision_generation:
            return
        if not self.should_run_inference():
            return
        self.camera_available = True
        self.last_camera_frame_at = snapshot.captured_at
        self.last_detections = list(snapshot.detections)
        if self.current_phase == 4:
            self._update_stage3_distance(snapshot, time.monotonic())
        if self.current_phase in self.FIELD_PHASES:
            now = time.monotonic()
            balloon_visible, target_visible = self._field_visibility(self.current_phase, snapshot)
            if snapshot.fire_started:
                heading = self._turret_heading_deg()
                if heading is not None:
                    self.stage2_sweep.start_shot(heading)
            if snapshot.fire_completed:
                self.stage2_sweep.finish_shot(now)
            was_returning = self.stage2_sweep.returning
            was_waiting = self.stage2_sweep.waiting_at_reference
            had_target = self.stage2_sweep.target_seen
            direction = self.stage2_sweep.observe_balloon(target_visible, now)
            if self.current_phase == 4 and had_target and not self.stage2_sweep.target_seen:
                self.append_log("> Aşama-3 kırmızı hedef kayboldu; hedefsiz SAHA turu yeniden sayılıyor.")
            if direction is not None:
                label = "sağa" if direction > 0 else "sola"
                self.append_log(
                    f"> Atış sonrası balon 0,5 sn görünmedi; SAHA taraması {label} dönecek."
                )
                self.process_control_tick()
            elif (was_returning or was_waiting) and self.stage2_sweep.target_seen:
                self.append_log("> Referans dönüşünde/bekleyişinde balon görüldü; takip açıldı.")
                self.process_control_tick()
        if (
            self.current_phase in self.FIELD_PHASES and self.stage2_search_wait_until
            and balloon_visible
        ):
            self.stage2_search_wait_until = 0.0
            self.append_log(f"> İlk balon tanımlandı; {self._field_phase_name()} hedef arama akışı başladı.")
            self.process_control_tick()
        self.last_decision = PhaseDecision(
            intent=snapshot.intent,
            selected=snapshot.selected,
            assignments=list(snapshot.assignments),
            event=snapshot.event,
        )
        recovered = self.vision_interlock_active
        self.last_inference_at = time.monotonic()
        self.vision_interlock_active = False
        if snapshot.event:
            diagnostic_text = ""
            if snapshot.intent.state in (IntentState.WAIT, IntentState.SEARCH):
                diagnostics = snapshot.diagnostics
                confidence = diagnostics.best_balloon_confidence
                confidence_text = "--" if confidence is None else f"{confidence:.2f}"
                diagnostic_text = (
                    " [görüntü: takipçi-kutu="
                    f"{diagnostics.tracker_box_count}, kabul="
                    f"{diagnostics.accepted_box_count}, boyut-eleme="
                    f"{diagnostics.size_rejected_count}, balon="
                    f"{diagnostics.accepted_balloon_count}/"
                    f"{diagnostics.tracker_balloon_count}, güven="
                    f"{confidence_text}]"
                )
            self.append_log(f"> {snapshot.event}{diagnostic_text}")
        if recovered:
            self.append_log("> Görüntü işleme akışı güncel; otonom interlock açıldı.")

    def _handle_inference_error(self, message):
        if self.shutdown_started:
            return
        self.detector_runtime_failed = True
        self._invalidate_vision()
        self.process_control_tick()
        if not self.inference_error_announced:
            self.append_log(f"Görüntü işleme hatası: {message}", True)
            self.inference_error_announced = True

    def should_run_inference(self):
        return (
            self.is_operating
            and self.current_phase in self.VISION_PHASES
            and self.detector_loaded
            and not self.detector_runtime_failed
        )

    def update_display_fps(self):
        now = time.perf_counter()
        if self.last_frame_time is None:
            self.last_frame_time = now
            return 0.0

        elapsed = now - self.last_frame_time
        self.last_frame_time = now
        if elapsed <= 0:
            return self.display_fps

        instant_fps = 1.0 / elapsed
        if self.display_fps == 0.0:
            self.display_fps = instant_fps
        else:
            self.display_fps = (self.display_fps * 0.9) + (instant_fps * 0.1)
        return self.display_fps

    def _turret_heading_deg(self):
        telemetry = self.link_snapshot.telemetry
        if telemetry is None or telemetry.azimuth_cdeg > 27000:
            return None
        return telemetry.azimuth_cdeg / 100.0

    def _turret_pose_deg(self):
        telemetry = self.link_snapshot.telemetry
        if (
            telemetry is None
            or telemetry.azimuth_cdeg > 27000
            or telemetry.elevation_cdeg > 9000
        ):
            return None
        return telemetry.azimuth_cdeg / 100.0, telemetry.elevation_cdeg / 100.0

    def open_scan_dialog(self):
        if (self.is_operating or self.is_parking or self._manual_setup_active()
                or self.stage2_ref_preparing or self.scan_calibration_saving):
            return
        dialog = ScanConfigDialog(
            self.search_settings,
            field_points=self.stage2_field,
            wait_seconds=self.stage2_wait_seconds,
            active=self.link_snapshot.search_active,
            status=self.link_snapshot.search_status,
            move_intervals=self.forbidden_zones["move"].intervals(),
            fire_intervals=self.forbidden_zones["fire"].intervals(),
            camera_heading_deg=self._turret_heading_deg(),
            camera_fov_deg=CAMERA_FOV_DEG,
            parent=self,
        )
        if dialog.exec_() != QDialog.Accepted:
            return
        wait_seconds = dialog.get_wait_seconds()
        if wait_seconds != self.stage2_wait_seconds:
            try:
                save_stage2_wait_seconds(wait_seconds)
            except (OSError, ValueError) as exc:
                self.append_log(f"Aşama-2/3 bekleme süresi kaydedilemedi: {exc}", True)
                return
            self.stage2_wait_seconds = wait_seconds
            self.append_log(f"> Aşama-2/3 ilk balon bekleme süresi: {wait_seconds} sn.")
        settings = dialog.get_settings()
        if dialog.action == "scan":
            self._start_scan_calibration((settings.fast_deg_s, settings.slow_deg_s))
            return
        if dialog.action != "save":
            return
        try:
            save_search_settings(settings)
        except (OSError, ValueError) as exc:
            self.append_log(f"Tarama hızı kaydedilemedi: {exc}", True)
            return
        self.search_settings = settings
        self.runtime.set_search_settings(settings)
        self.append_log(f"> Tarama hızları kaydedildi: {settings.describe()}.")
        self._send_search_settings()

    def _send_search_settings(self):
        if self.is_operating or self.is_parking:
            return
        if self.link_snapshot.mode != "serial":
            self.append_log("> MCU bağlı değil; tarama ayarı bağlantıda gönderilecek.")
            return
        for button in self.mode_btns + self.phase_btns:
            button.setEnabled(False)
        self.btn_operation.setEnabled(False)
        self.runtime.configure_link(
            self._zone_definitions(),
            home_after=False,
            increment_revision=True,
        )
        self.append_log("> Tarama ayarı MCU'ya gönderiliyor.")

    def open_forbidden_dialog(self):
        dialog = ForbiddenZonesDialog(
            self.forbidden_zones.copy(),
            self,
            camera=(self._turret_heading_deg(), CAMERA_FOV_DEG),
        )
        if dialog.exec_() == QDialog.Accepted:
            zones = dialog.get_zones()
            self.forbidden_zones = zones
            move_intervals = zones["move"].intervals()
            fire_intervals = zones["fire"].intervals()
            self.append_log(
                f"> Yasak alanlar güncellendi: hareket={move_intervals or 'yok'}, "
                f"atış={fire_intervals or 'yok'}."
            )
            for btn in self.mode_btns + self.phase_btns:
                btn.setEnabled(False)
            self.btn_operation.setEnabled(False)
            self.runtime.configure_link(
                self._zone_definitions(),
                home_after=False,
                increment_revision=True,
            )
            self.append_log("> Yeni yasak alan revizyonu MCU'ya gönderiliyor.")

    def render_camera_frame(self, frame, fps):
        # QLabel metnini her karede yeniden biçimlendirmek gereksiz style/layout
        # işi üretir; yalnız ekrandaki tam sayı gerçekten değişince güncellenir.
        fps_value = int(fps)
        if fps_value != self._last_display_fps_value:
            self.lbl_fps.setText(f"FPS: {fps_value}")
            self._last_display_fps_value = fps_value

        if not frame.flags.c_contiguous:
            frame = frame.copy(order="C")
        height, width, _channels = frame.shape
        q_img = QImage(
            frame.data,
            width,
            height,
            frame.strides[0],
            QImage.Format_BGR888,
        )
        
        # Crosshair'ı çiz
        ct = self.crosshair_settings.get("type", "Yok")
        if ct != "Yok":
            painter = QPainter(q_img)
            pen = QPen(self.crosshair_settings["color"])
            pen.setWidth(self.crosshair_settings.get("thickness", 2))
            painter.setPen(pen)
            
            cx = round(q_img.width() * self.reticle_normalized[0])
            cy = round(q_img.height() * self.reticle_normalized[1])
            s = 20 # Boyut
            
            if ct == "Nokta":
                painter.drawPoint(cx, cy)
                pen.setWidth(self.crosshair_settings.get("thickness", 2) * 2)
                painter.setPen(pen)
                painter.drawPoint(cx, cy)
            elif ct == "Çember":
                painter.drawEllipse(cx - s, cy - s, s*2, s*2)
                painter.drawPoint(cx, cy)
            elif ct == "Artı (+)":
                painter.drawLine(cx - s, cy, cx + s, cy)
                painter.drawLine(cx, cy - s, cx, cy + s)
            elif ct == "Çarpı (X)":
                painter.drawLine(cx - s, cy - s, cx + s, cy + s)
                painter.drawLine(cx - s, cy + s, cx + s, cy - s)
            elif ct == "Klasik":
                g = 8
                painter.drawLine(cx - g - s, cy, cx - g, cy)
                painter.drawLine(cx + g, cy, cx + g + s, cy)
                painter.drawLine(cx, cy - g - s, cx, cy - g)
                painter.drawLine(cx, cy + g, cx, cy + g + s)
            elif ct == "Tam Ekran (+)":
                painter.drawLine(0, cy, q_img.width(), cy)
                painter.drawLine(cx, 0, cx, q_img.height())
                
            painter.end()

        if self.reticle_calibration_active:
            painter = QPainter(q_img)
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(QPen(QColor("#58a6ff"), 2))
            for sample_x, sample_y in self.reticle_calibration_samples:
                sx = round(q_img.width() * sample_x)
                sy = round(q_img.height() * sample_y)
                painter.drawEllipse(QPointF(sx, sy), 7, 7)
            painter.setPen(QColor("#ffffff"))
            painter.setBrush(QColor(0, 0, 0, 170))
            painter.drawRect(12, 12, 430, 28)
            painter.drawText(
                22,
                32,
                f"Namlunun vurduğu noktaya tıklayın "
                f"({len(self.reticle_calibration_samples) + 1}/3) — ESC: iptal",
            )
            painter.end()

        if self.scan_calibration_active or self.scan_calibration_saving:
            painter = QPainter(q_img)
            painter.setRenderHint(QPainter.Antialiasing)
            center_y = q_img.height() // 2
            painter.setPen(QPen(QColor(20, 184, 166, 220), 2))
            painter.drawLine(0, center_y, q_img.width(), center_y)
            painter.drawLine(q_img.width() // 2, center_y - 14,
                             q_img.width() // 2, center_y + 14)
            pose = self._turret_pose_deg()
            pose_text = "-- / --" if pose is None else f"{pose[0]:.2f}° / {pose[1]:.2f}°"
            painter.setPen(QColor("#ffffff"))
            painter.setBrush(QColor(0, 0, 0, 185))
            painter.drawRect(12, 12, 690, 54)
            labels = ("SOL SINIR", "SOL KOL / AŞAMA-2/3 BAŞLANGICI", "SAĞ KOL", "SAĞ SINIR")
            step = len(self.field_selected_points)
            title = f"SAHA {step + 1}/4 {labels[step]} · motor yatay/dikey: {pose_text}"
            painter.drawText(22, 34, title)
            painter.drawText(
                22, 56,
                "Joystick/ok tuşları: hareket · Kare: seçimi kaydet · ESC: iptal",
            )
            painter.end()

        pixmap = QPixmap.fromImage(q_img)
        target_size = self.kamera_etiketi.size()
        if pixmap.size() != target_size:
            pixmap = pixmap.scaled(
                target_size,
                Qt.KeepAspectRatio,
                Qt.SmoothTransformation,
            )
        self.kamera_etiketi.setPixmap(pixmap)

    def show_camera_error(self):
        self.kamera_etiketi.clear()
        self.kamera_etiketi.setText("KAMERA SİNYALİ YOK")
        self.lbl_fps.setText("FPS: 0")
        self._clear_target_distance()
        self._last_display_fps_value = 0

    def append_log(self, message, is_error=False):
        timestamp = datetime.datetime.now().strftime("%H:%M:%S")
        color = "#ff7b72" if is_error else "#8b949e"
        html_msg = f'<span style="color:{color}">[{timestamp}] {message}</span>'
        self.log_console.append(html_msg)
        self.log_console.moveCursor(QTextCursor.End)

    def closeEvent(self, event):
        if self.shutdown_complete:
            event.accept()
            return
        if self.shutdown_started:
            event.ignore()
            return
        self.shutdown_started = True
        if hasattr(self, "control_timer"):
            self.control_timer.stop()
        if hasattr(self, "joystick_timer"):
            self.joystick_timer.stop()
        if hasattr(self, "timer"):
            self.timer.stop()
        self.runtime.set_capture_enabled(False)
        self.joystick.close()
        self.xbee_motor_link.close()
        self.runtime.stop()
        if self.runtime.running:
            event.ignore()
            return
        self.shutdown_complete = True
        event.accept()

    def _on_runtime_stopped(self):
        if not self.shutdown_started or self.shutdown_complete:
            return
        self.shutdown_complete = True
        QTimer.singleShot(0, self.close)
