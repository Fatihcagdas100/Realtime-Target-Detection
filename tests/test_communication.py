import unittest
from unittest.mock import Mock, patch

import pygame

from communication import (
    Ack,
    AckResult,
    CommandCode,
    CommunicationManager,
    ControlFlag,
    DesiredControl,
    FaultCode,
    Frame,
    LinkMode,
    MessageType,
    Telemetry,
    TelemetryFlag,
    TelemetryStatus,
    ZoneDefinition,
    ZoneType,
    build_ack_frame,
    decode_control,
)
from hardware import (
    DualSenseController,
    axis_direction,
    latched_axis_direction,
    normalize_trigger,
)


def empty_zones():
    return [
        ZoneDefinition(zone_type, index, False, 0, 0, 0, 9000)
        for zone_type in (ZoneType.MOVEMENT_FORBIDDEN, ZoneType.FIRE_FORBIDDEN)
        for index in range(4)
    ]


class CommunicationManagerTests(unittest.TestCase):
    def test_shutdown_sends_three_hold_frames_before_closing_serial(self):
        manager = CommunicationManager(probe_serial=False)
        writes = []
        serial_port = Mock(is_open=True, in_waiting=0)
        serial_port.write.side_effect = lambda raw: writes.append(raw) or len(raw)
        manager.transport.serial_port = serial_port

        manager.shutdown()

        self.assertEqual(len(writes), 3)
        self.assertTrue(
            all(decode_control(Frame.decode(raw)).command == CommandCode.HOLD for raw in writes)
        )
        serial_port.close.assert_called_once_with()

    def test_zone_configuration_requires_all_unique_slots(self):
        manager = CommunicationManager(probe_serial=False)
        malformed = empty_zones()[:-1] + [empty_zones()[0]]
        with self.assertRaises(ValueError):
            manager.configure(malformed)

    def test_mismatched_ack_does_not_advance_zone_transaction(self):
        manager = CommunicationManager(probe_serial=False)
        manager.configure(empty_zones(), home_after=False)
        pending = manager._build_zone_frame(manager.zones[0])
        manager._start_pending(pending, "zone", "test", now=0.0)
        wrong = build_ack_frame(
            90,
            Ack(
                MessageType.CONFIG_COMMIT,
                AckResult.COMMITTED,
                pending.sequence,
                manager.config_revision,
                0,
            ),
        )

        manager._process_frame(wrong, now=0.1)

        self.assertIs(manager.pending_frame, pending)
        self.assertEqual(manager.config_index, 0)

        correct = build_ack_frame(
            91,
            Ack(
                MessageType.ZONE_CONFIG,
                AckResult.STAGED,
                pending.sequence,
                manager.config_revision,
                0,
            ),
        )
        manager._process_frame(correct, now=0.2)
        self.assertIsNone(manager.pending_frame)
        self.assertEqual(manager.config_index, 1)

    def test_disconnected_manager_never_becomes_ready(self):
        manager = CommunicationManager(probe_serial=False)
        manager.configure(empty_zones(), home_after=True)
        manager.tick(now=0.0)
        self.assertFalse(manager.can_start_operation)
        self.assertEqual(manager.mode.value, "disconnected")

    def test_human_readable_manual_control(self):
        firing = DesiredControl(
            CommandCode.MANUAL_RATE,
            ControlFlag.AZ_ENABLE
            | ControlFlag.EL_ENABLE
            | ControlFlag.FIRE_REQUEST,
            command_x=400,
            command_y=-200,
        )
        text = CommunicationManager._describe_control(firing)
        self.assertIn("yatay=SAĞ %40", text)
        self.assertIn("dikey=AŞAĞI %20", text)
        self.assertIn("ATEŞ=AKTİF", text)

    def test_human_readable_precision_track_control(self):
        tracking = DesiredControl(
            CommandCode.TRACK,
            ControlFlag.TARGET_VALID
            | ControlFlag.AZ_ENABLE
            | ControlFlag.EL_ENABLE
            | ControlFlag.PRECISION_TRACK,
            target_id=9,
            command_x=20,
            command_y=-6,
        )

        text = CommunicationManager._describe_control(tracking)

        self.assertIn("hedef #9", text)
        self.assertIn("HASSAS (MERKEZ YAKINI)", text)

    def test_track_measurement_metadata_reaches_wire_frame(self):
        manager = CommunicationManager(probe_serial=False)
        manager.mode = LinkMode.SERIAL
        writes = []
        serial_port = Mock(is_open=True, in_waiting=0)
        serial_port.write.side_effect = lambda raw: writes.append(raw) or len(raw)
        manager.transport.serial_port = serial_port

        manager._send_control(
            DesiredControl(
                CommandCode.TRACK,
                ControlFlag.TARGET_VALID
                | ControlFlag.AZ_ENABLE
                | ControlFlag.EL_ENABLE,
                target_id=9,
                command_x=20,
                command_y=-6,
                measurement_sequence=123,
                measurement_age_ms=45,
            ),
            now=1.0,
        )

        self.assertEqual(len(writes), 1)
        decoded = decode_control(Frame.decode(writes[0]))
        self.assertEqual(decoded.measurement_sequence, 123)
        self.assertEqual(decoded.measurement_age_ms, 45)


    def test_home_command_becomes_hold_after_homing_starts(self):
        for status, expected in (
            (TelemetryStatus.WAIT_HOME, CommandCode.HOME),
            (TelemetryStatus.HOMING, CommandCode.HOLD),
            (TelemetryStatus.PARKING, CommandCode.HOLD),
        ):
            with self.subTest(status=status):
                manager = CommunicationManager(probe_serial=False)
                manager.mode = LinkMode.SERIAL
                manager.session_state = "home"
                manager.transport.serial_port = Mock(
                    is_open=True,
                    in_waiting=0,
                    write=lambda raw: len(raw),
                )
                manager.transport.connected_at = 0.0
                manager.telemetry = Telemetry(
                    status,
                    FaultCode.NONE,
                    TelemetryFlag.CONFIG_VALID,
                    0, 0xFFFF, 0xFFFF, 1, 0xFFFFFFFF,
                )
                manager.last_telemetry_at = 3.0
                with patch.object(manager, "_send_control") as send:
                    manager.tick(now=3.0)
                desired = send.call_args.args[0]
                self.assertEqual(desired.command, expected)

    @staticmethod
    def _serial_manager(status, fault=FaultCode.NONE, session="fault"):
        manager = CommunicationManager(probe_serial=False)
        manager.configure(empty_zones(), home_after=False)
        manager.mode = LinkMode.SERIAL
        manager.session_state = session
        manager.transport.serial_port = Mock(
            is_open=True, in_waiting=0, write=lambda raw: len(raw)
        )
        manager.transport.connected_at = 0.0
        flags = TelemetryFlag.CONFIG_VALID
        if status == TelemetryStatus.FAULT:
            flags |= TelemetryFlag.FAULT_PRESENT
        manager.telemetry = Telemetry(
            status, fault, flags, 0, 0xFFFF, 0xFFFF, 1, 0xFFFFFFFF
        )
        manager.last_telemetry_at = 5.0
        return manager

    def test_rehome_from_homing_fault_sends_home_and_tolerates_old_fault_frame(self):
        manager = self._serial_manager(
            TelemetryStatus.FAULT, FaultCode.HOME_TIMEOUT
        )

        self.assertTrue(manager.request_rehome(now=5.0))
        self.assertEqual(manager.session_state, "home")
        with patch.object(manager, "_send_control") as send:
            manager.tick(now=5.0)
        self.assertEqual(send.call_args.args[0].command, CommandCode.HOME)

        # MCU HOME'u işlemeden önce gönderilmiş eski FAULT telemetrisi.
        from communication import build_telemetry_frame
        old_fault = build_telemetry_frame(7, manager.telemetry)
        manager._process_frame(old_fault, now=5.2)
        self.assertEqual(manager.session_state, "home")

        # Tolerans bitince hâlâ FAULT ise oturum yeniden durur.
        manager._process_frame(old_fault, now=6.6)
        self.assertEqual(manager.session_state, "fault")

    def test_rehome_from_parked_mcu_really_sends_home(self):
        manager = self._serial_manager(TelemetryStatus.READY, session="active")
        self._set_telemetry(manager, TelemetryStatus.READY, TelemetryFlag.PARKED, at=5.0)
        self.assertTrue(manager.request_rehome(now=5.0))
        self.assertEqual(manager.session_state, "config")
        # Yasak alanlar yüklendi (commit ACK) -> home aşaması. MCU hâlâ park
        # edilmiş görünüyor; bu, istenen homing'in bittiği anlamına gelmez.
        manager.session_state = "home"
        self._set_telemetry(manager, TelemetryStatus.READY, TelemetryFlag.PARKED, at=5.3)
        self.assertEqual(self._tick_command(manager, None, 5.3), CommandCode.HOME)
        self.assertEqual(manager.session_state, "home")

        self._set_telemetry(manager, TelemetryStatus.HOMING, at=5.5)
        self.assertEqual(self._tick_command(manager, None, 5.5), CommandCode.HOLD)
        self._set_telemetry(manager, TelemetryStatus.PARKING, at=9.0)
        self.assertEqual(self._tick_command(manager, None, 9.0), CommandCode.HOLD)
        self._set_telemetry(manager, TelemetryStatus.READY, TelemetryFlag.PARKED, at=10.0)
        self._tick_command(manager, None, 10.0)
        self.assertEqual(manager.session_state, "active")

    def test_rehome_with_running_mcu_reloads_zones_then_homes(self):
        manager = self._serial_manager(TelemetryStatus.READY, session="fault")

        self.assertTrue(manager.request_rehome(now=5.0))

        self.assertEqual(manager.session_state, "config")
        self.assertTrue(manager.home_after_config)

    def test_rehome_requires_fresh_telemetry(self):
        manager = self._serial_manager(TelemetryStatus.FAULT)

        self.assertFalse(manager.request_rehome(now=9.0))
        self.assertEqual(manager.session_state, "fault")

    @staticmethod
    def _set_telemetry(manager, status, flags=TelemetryFlag(0), fault=FaultCode.NONE, at=5.0):
        manager.telemetry = Telemetry(
            status,
            fault,
            TelemetryFlag.CONFIG_VALID
            | TelemetryFlag.AZ_HOMED
            | TelemetryFlag.EL_HOMED
            | flags,
            0, 13500, 3500, 1, 0xFFFFFFFF,
        )
        manager.last_telemetry_at = at

    def _tick_command(self, manager, desired, now):
        with patch.object(manager, "_send_control") as send:
            self._tick_events = manager.tick(desired, now=now)
        return send.call_args.args[0].command

    def test_stale_telemetry_forces_hold_and_disables_ready(self):
        manager = CommunicationManager(probe_serial=False)
        manager.mode = LinkMode.SERIAL
        manager.session_state = "active"
        manager.transport.serial_port = Mock(
            is_open=True,
            in_waiting=0,
            write=lambda raw: len(raw),
        )
        manager.transport.connected_at = 0.0
        manager.telemetry = Telemetry(
            TelemetryStatus.READY,
            FaultCode.NONE,
            TelemetryFlag.AZ_HOMED
            | TelemetryFlag.EL_HOMED
            | TelemetryFlag.CONFIG_VALID,
            0, 13500, 4200, 1, 0xFFFFFFFF,
        )
        manager.last_telemetry_at = 1.0

        with patch.object(manager, "_send_control") as send:
            events = manager.tick(
                DesiredControl(CommandCode.MANUAL_RATE, command_x=500),
                now=2.0,
            )

        self.assertFalse(manager.can_start_operation)
        self.assertEqual(send.call_args.args[0].command, CommandCode.HOLD)
        self.assertTrue(any(event.kind == "telemetry_stale" for event in events))

class JoystickMathTests(unittest.TestCase):
    def test_deadzone_and_trigger_normalization(self):
        self.assertEqual(axis_direction(0.10), 0)
        self.assertEqual(axis_direction(0.21), 1)
        self.assertEqual(axis_direction(0.60), 1)
        self.assertEqual(axis_direction(-1.0), -1)
        self.assertEqual(normalize_trigger(-1.0), 0.0)
        self.assertEqual(normalize_trigger(0.0), 0.0)
        self.assertEqual(normalize_trigger(1.0), 1.0)
        self.assertEqual(latched_axis_direction(0.21, 0), 1)
        self.assertEqual(latched_axis_direction(0.16, 1), 1)
        self.assertEqual(latched_axis_direction(0.10, 1), 0)

class FakeJoystick:
    def __init__(self):
        self.axes = [0.0] * 6
        self.axes[4] = -1.0
        self.buttons = [0] * 17

    def get_init(self):
        return True

    def get_numaxes(self):
        return len(self.axes)

    def get_numbuttons(self):
        return len(self.buttons)

    def get_axis(self, index):
        return self.axes[index]

    def get_button(self, index):
        return self.buttons[index]


class DualSenseMappingTests(unittest.TestCase):
    def setUp(self):
        self.controller = DualSenseController()
        self.controller.joystick = FakeJoystick()
        self.pump = patch("hardware.joystick.pygame.event.pump")
        self.pump.start()

    def tearDown(self):
        self.pump.stop()

    def test_triangle_and_x_are_distinct_button_edges(self):
        self.controller.poll()
        self.controller.joystick.buttons[3] = 1
        triangle = self.controller.poll()
        self.assertTrue(triangle.laser_on_pressed)
        self.assertFalse(triangle.laser_off_pressed)
        self.assertFalse(self.controller.poll().laser_on_pressed)
        self.controller.joystick.buttons[3] = 0
        self.controller.poll()
        self.controller.joystick.buttons[0] = 1
        cross = self.controller.poll()
        self.assertTrue(cross.laser_off_pressed)
        self.assertFalse(cross.laser_on_pressed)

    def test_circle_toggles_test_motor_only_on_press_edge(self):
        self.controller.poll()
        self.controller.joystick.buttons[1] = 1

        circle = self.controller.poll()

        self.assertTrue(circle.test_motor_pressed)
        self.assertFalse(circle.laser_on_pressed)
        self.assertFalse(circle.laser_off_pressed)
        self.assertFalse(self.controller.poll().test_motor_pressed)

    def test_l2_selects_precision_tier_without_changing_direction_command(self):
        self.controller.joystick.axes[2] = 1.0
        normal = self.controller.poll()
        self.controller.joystick.axes[4] = 1.0
        precise = self.controller.poll()

        self.assertFalse(normal.precision)
        self.assertEqual(normal.pan, 1.0)
        self.assertTrue(precise.precision)
        self.assertEqual(precise.pan, 1.0)

        self.controller.joystick.axes[2] = 0.55
        self.assertEqual(self.controller.poll().pan, 1.0)
        self.controller.joystick.axes[2] = -0.55
        self.assertEqual(self.controller.poll().pan, -1.0)

    def test_l2_precision_hysteresis_prevents_speed_tier_chatter(self):
        self.controller.joystick.axes[4] = 0.70
        self.assertTrue(self.controller.poll().precision)

        # Tek esikli yapida bu deger hassas modu kapatip normal hiza sicratiyordu.
        self.controller.joystick.axes[4] = 0.45
        self.assertTrue(self.controller.poll().precision)

        self.controller.joystick.axes[4] = 0.30
        self.assertFalse(self.controller.poll().precision)
        self.controller.joystick.axes[4] = 0.45
        self.assertFalse(self.controller.poll().precision)

    def test_r1_zoom_in_and_l1_zoom_out_are_edges(self):
        self.controller.poll()
        self.controller.joystick.buttons[10] = 1
        self.assertTrue(self.controller.poll().zoom_in_pressed)
        self.assertFalse(self.controller.poll().zoom_in_pressed)
        self.controller.joystick.buttons[9] = 1
        self.assertTrue(self.controller.poll().zoom_out_pressed)
        self.assertFalse(self.controller.poll().zoom_out_pressed)

    def test_ps5_poll_error_clears_connection_and_reports_existing_message(self):
        with patch(
            "hardware.joystick.pygame.event.pump",
            side_effect=pygame.error("test-disconnect"),
        ):
            state = self.controller.poll()
        self.assertFalse(state.connected)
        self.assertEqual(state.events, ["PS5 bağlantısı kesildi: test-disconnect"])
        self.assertIsNone(self.controller.joystick)


class DualSenseConnectionFailureTests(unittest.TestCase):
    def test_ps5_open_error_reports_existing_message(self):
        controller = DualSenseController()
        with patch.object(
            controller,
            "_connect",
            side_effect=pygame.error("test-open"),
        ):
            state = controller.poll(now=0.0)
        self.assertEqual(state.events, ["PS5 kolu açılamadı: test-open"])
        self.assertFalse(state.connected)


if __name__ == "__main__":
    unittest.main()
