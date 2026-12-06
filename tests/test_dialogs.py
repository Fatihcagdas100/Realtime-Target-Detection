"""Tests for the 84 settings dialog and its actions."""

import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtWidgets import QApplication  # noqa: E402

from communication import SearchSettings  # noqa: E402
from control import IntentState  # noqa: E402
from runtime.stage3_distance import Stage3DistanceEstimator  # noqa: E402


class ScanConfigDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])
        from ui import HSSMainWindow, ScanConfigDialog

        cls.Dialog = ScanConfigDialog
        cls.Window = HSSMainWindow

    def make(self, **overrides):
        settings = dict(
            settings=SearchSettings(),
            field_points=(105.0, 120.0, 150.0, 165.0),
            active=SearchSettings(),
            move_intervals=[(40, 70)],
            fire_intervals=[(180, 200)],
            camera_heading_deg=128.0,
            camera_fov_deg=32.0,
        )
        settings.update(overrides)
        return self.Dialog(**settings)

    def test_shows_second_field_point_as_stage2_start_and_speeds(self):
        dialog = self.make()
        self.assertIn("120.00", dialog.lbl_stage2_start.text())
        self.assertIn("35.00", dialog.lbl_stage2_start.text())
        self.assertEqual(dialog.windowTitle(), "SAHA")
        self.assertFalse(hasattr(dialog, "btn_reference"))
        self.assertIn("105", dialog.lbl_system.text())
        self.assertIn("165", dialog.lbl_system.text())
        self.assertEqual(dialog.spin_fast.value(), 13.0)
        self.assertEqual(dialog.spin_slow.value(), 7.5)
        self.assertEqual(dialog.spin_wait.value(), 10)
        self.assertEqual(dialog.btn_scan.text(), "SAHA")
        self.assertTrue(dialog.btn_save.isEnabled())

    def test_action_selects_scan(self):
        dialog = self.make()
        dialog.btn_scan.click()
        self.assertEqual(dialog.action, "scan")

    def test_second_saha_selection_supplies_stage2_start_pose(self):
        window = SimpleNamespace(
            scan_calibration_saving=True,
            shutdown_started=False,
            field_selected_points=[105.0],
            field_selected_el_deg=None,
            _finish_scan_calibration_save=lambda: None,
            _settled_setup_pose=lambda retry: (122.25, 44.5),
            append_log=Mock(),
            process_control_tick=Mock(),
        )
        self.Window._finish_scan_calibration_save(window)
        self.assertEqual(window.field_selected_points, [105.0, 122.25])
        self.assertEqual(window.field_selected_el_deg, 44.5)
        window.stage2_field = (105.0, 122.25, 150.0, 165.0)
        window.search_settings = SearchSettings(el_deg=window.field_selected_el_deg)
        self.assertEqual(self.Window.stage2_reference.fget(window), (122.25, 44.5))

    def test_stage3_friendly_balloon_starts_motion_but_is_not_fire_target(self):
        frame = SimpleNamespace(
            detections=(SimpleNamespace(is_balloon=True),),
            assignments=(SimpleNamespace(is_friendly=True),),
        )
        self.assertEqual(self.Window._field_visibility(4, frame), (True, False))
        frame.assignments = (SimpleNamespace(is_friendly=False),)
        self.assertEqual(self.Window._field_visibility(4, frame), (True, True))

    def test_stage3_distance_updates_from_tracking_through_fire(self):
        label = SimpleNamespace(setText=Mock(), setToolTip=Mock())
        heading = [112.5]
        window = SimpleNamespace(
            stage3_distance=Stage3DistanceEstimator(),
            stage2_field=(105.0, 120.0, 150.0, 165.0),
            link_snapshot=SimpleNamespace(telemetry_at=10.0),
            _turret_heading_deg=lambda: heading[0],
            _clear_target_distance=lambda: label.setText("Hedef Uzaklığı: -- m"),
            lbl_target_distance=label,
        )
        balloon = SimpleNamespace(is_balloon=True)
        frame = SimpleNamespace(
            detections=(balloon,), selected=None,
            assignments=(SimpleNamespace(is_friendly=False),),
            intent=SimpleNamespace(state=IntentState.SEARCH, fire_requested=False),
        )
        self.Window._update_stage3_distance(window, frame, 10.0)
        self.assertEqual(window.stage3_distance.first_balloon_at, 10.0)
        label.setText.assert_called_with("Hedef Uzaklığı: -- m")
        frame.selected = balloon
        frame.intent.state = IntentState.TRACK
        self.Window._update_stage3_distance(window, frame, 10.1)
        label.setText.assert_called_with("Hedef Uzaklığı: ~9.0 m")
        heading[0] = 120.0
        frame.intent.state = IntentState.LOCKED
        self.Window._update_stage3_distance(window, frame, 10.2)
        label.setText.assert_called_with("Hedef Uzaklığı: ~15.5 m")
        frame.selected = None
        frame.intent.fire_requested = True
        heading[0] = 157.5
        self.Window._update_stage3_distance(window, frame, 10.3)
        label.setText.assert_called_with("Hedef Uzaklığı: ~9.0 m")
        frame.intent.fire_requested = False
        frame.intent.state = IntentState.WAIT
        self.Window._update_stage3_distance(window, frame, 10.4)
        label.setText.assert_called_with("Hedef Uzaklığı: ~9.0 m")
        heading[0] = 165.0
        window.link_snapshot.telemetry_at = 10.5
        self.Window._update_stage3_distance(window, frame, 10.5)
        label.setText.assert_called_with("Hedef Uzaklığı: ~2.5 m")
        frame.assignments = ()
        window.link_snapshot.telemetry_at = 10.6
        self.Window._update_stage3_distance(window, frame, 10.6)
        label.setText.assert_called_with("Hedef Uzaklığı: ~2.5 m")
        window.link_snapshot.telemetry_at = 11.1
        self.Window._update_stage3_distance(window, frame, 11.1)
        label.setText.assert_called_with("Hedef Uzaklığı: -- m")

    def test_wait_seconds_are_editable(self):
        dialog = self.make(wait_seconds=18)
        self.assertEqual(dialog.get_wait_seconds(), 18)
        dialog.spin_wait.setValue(24)
        self.assertEqual(dialog.get_wait_seconds(), 24)

    def test_saved_scan_angles_are_read_only_when_speed_changes(self):
        dialog = self.make()
        dialog.spin_fast.setValue(20.0)
        settings = dialog.get_settings()
        self.assertEqual((settings.az_min_deg, settings.az_max_deg, settings.el_deg),
                         (105.0, 165.0, 35.0))
        self.assertEqual(settings.fast_deg_s, 20.0)
        self.assertFalse(hasattr(dialog, "spin_az_min"))
        self.assertFalse(hasattr(dialog, "spin_az_max"))

    def test_invalid_speeds_block_scan_and_save(self):
        dialog = self.make()
        dialog.spin_slow.setValue(20.0)
        self.assertFalse(dialog.btn_scan.isEnabled())
        self.assertFalse(dialog.btn_save.isEnabled())

    def test_overlap_with_movement_zone_still_allows_reselecting_scan(self):
        dialog = self.make(settings=SearchSettings(60.0, 165.0, 35.0, 13.0, 7.5))
        self.assertTrue(dialog.btn_scan.isEnabled())
        self.assertFalse(dialog.btn_save.isEnabled())
        self.assertIn("40", dialog.lbl_warning.text())
        self.assertIn("70", dialog.lbl_warning.text())

    def test_unacknowledged_mcu_status_is_shown(self):
        dialog = self.make(active=None, status="MCU config ack missing")
        self.assertIn("ack missing", dialog.lbl_system.text())


class StageChecklistTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])
        from PyQt5.QtWidgets import QWidget
        from ui import HSSMainWindow, StageChecklistWidget

        cls.Window = HSSMainWindow
        cls.Widget = StageChecklistWidget
        cls.parent = QWidget()
        from PyQt5.QtWidgets import QPushButton
        cls.QPushButton = QPushButton

    def test_every_stage_has_a_checklist(self):
        from app_config import STAGE_CHECKLISTS

        self.assertEqual(set(STAGE_CHECKLISTS), {1, 3, 4})
        for items in STAGE_CHECKLISTS.values():
            self.assertGreaterEqual(len(items), 3)

    def make_widget(self):
        return self.Widget(
            {1: ("Nişangahı aç", "Kalibre et"), 3: ("A", "B", "C"), 4: ("D",)},
            {1: "AŞAMA-1", 3: "AŞAMA-2", 4: "AŞAMA-3"},
            self.parent,
        )

    def test_opens_on_first_stage_and_switches_between_stages(self):
        widget = self.make_widget()
        self.assertEqual(widget.current_key, 1)
        self.assertEqual(list(widget.tab_buttons), [1, 3, 4])
        self.assertIn("0/2", widget.tab_buttons[1].text())
        widget.tab_buttons[3].click()
        self.assertEqual(widget.current_key, 3)
        widget.select_stage(2)  # YTNK5 listesi yok; sekme değişmez.
        self.assertEqual(widget.current_key, 3)

    def test_ticks_are_kept_per_stage_and_completed_stage_turns_green(self):
        widget = self.make_widget()
        widget.checkboxes[1][0].setChecked(True)
        self.assertIn("1/2", widget.tab_buttons[1].text())
        self.assertFalse(widget.is_complete(1))
        widget.select_stage(3)
        widget.checkboxes[3][1].setChecked(True)
        widget.select_stage(1)
        self.assertEqual(widget.completed_count(1), 1)
        self.assertEqual(widget.completed_count(3), 1)
        widget.checkboxes[1][1].setChecked(True)
        self.assertTrue(widget.is_complete(1))
        self.assertIn("2/2", widget.tab_buttons[1].text())
        self.assertIn("#238636", widget.tab_buttons[1].styleSheet())
        self.assertNotIn("#238636", widget.tab_buttons[3].styleSheet())
        widget.checkboxes[1][0].setChecked(False)
        self.assertNotIn("#238636", widget.tab_buttons[1].styleSheet())

    def test_card_starts_closed_opens_under_the_button_and_can_close(self):
        from PyQt5.QtWidgets import QWidget

        camera = QWidget()
        camera.resize(1200, 800)
        widget = self.Widget({1: ("A",)}, {1: "AŞAMA-1"}, camera)
        widget.anchor = (12, 60)
        self.assertTrue(widget.isHidden())
        widget.fit_to_parent()
        geometry = widget.geometry()
        self.assertEqual((geometry.x(), geometry.y()), (12, 60))
        self.assertEqual(geometry.width(), widget.WIDTH)
        self.assertLessEqual(geometry.bottom(), camera.height())
        closed = Mock()
        widget.close_requested.connect(closed)
        widget.findChild(self.QPushButton, "checklist_close").click()
        closed.assert_called_once()

    def make_window(self, widget):
        from ui import ChecklistButton

        button = ChecklistButton(self.parent)
        window = SimpleNamespace(
            stage_checklist=widget, btn_checklist=button, is_operating=False,
            reticle_calibration_active=False,
            scan_calibration_active=False, scan_calibration_saving=False,
        )
        window._style_checklist_button = (
            lambda: self.Window._style_checklist_button(window)
        )
        return window

    def test_button_opens_card_and_both_hide_during_operation(self):
        widget = self.make_widget()
        window = self.make_window(widget)
        self.Window._sync_stage_checklist(window)
        self.assertFalse(window.btn_checklist.isHidden())
        self.assertTrue(widget.isHidden())
        window.btn_checklist.setChecked(True)
        self.Window._sync_stage_checklist(window)
        self.assertFalse(widget.isHidden())
        window.is_operating = True
        self.Window._sync_stage_checklist(window)
        self.assertTrue(widget.isHidden())
        self.assertTrue(window.btn_checklist.isHidden())
        window.is_operating = False
        window.btn_checklist.setChecked(False)
        window.reticle_calibration_active = True
        self.Window._sync_stage_checklist(window)
        self.assertTrue(window.btn_checklist.isHidden())
        window.reticle_calibration_active = False
        self.Window._sync_stage_checklist(window)
        self.assertFalse(window.btn_checklist.isHidden())
        self.assertTrue(widget.isHidden())

    def test_warning_triangle_turns_green_when_every_stage_is_done(self):
        widget = self.make_widget()
        window = self.make_window(widget)
        self.Window._style_checklist_button(window)
        self.assertFalse(window.btn_checklist.complete)
        for boxes in widget.checkboxes.values():
            for checkbox in boxes:
                checkbox.setChecked(True)
        self.assertTrue(widget.all_complete)
        self.Window._style_checklist_button(window)
        self.assertTrue(window.btn_checklist.complete)
        window.btn_checklist.grab()  # paintEvent hatasız çizmeli

    def test_button_shows_team_logo_and_survives_missing_file(self):
        from ui import ChecklistButton

        button = ChecklistButton(self.parent)
        self.assertFalse(button.logo.isNull())
        button.grab()
        fallback = ChecklistButton(self.parent, logo_path="yok/logo.png")
        self.assertTrue(fallback.logo.isNull())
        fallback.grab()


class ConfirmDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])
        from ui import ConfirmDialog

        cls.Dialog = ConfirmDialog

    def test_cancel_is_default_and_details_are_shown(self):
        dialog = self.Dialog(
            "YENİDEN HOMING", "Namlu switch'lere gidecek.",
            details=("MCU durumu: READY", "Arıza kodu: NONE"),
            confirm_text="Homing Başlat",
        )
        self.assertTrue(dialog.btn_cancel.isDefault())
        self.assertFalse(dialog.btn_confirm.isDefault())
        self.assertEqual(
            [label.text() for label in dialog.detail_labels],
            ["MCU durumu: READY", "Arıza kodu: NONE"],
        )
        dialog.btn_confirm.click()
        self.assertEqual(dialog.result(), dialog.Accepted)
        other = self.Dialog("X", "Y")
        other.btn_cancel.click()
        self.assertEqual(other.result(), other.Rejected)


if __name__ == "__main__":
    unittest.main()
