"""Tarama ayarı: protokol mesajı, ayar doğrulama, kalıcılık ve MCU ayar akışı."""

import json
import pathlib
import tempfile
import unittest
from unittest.mock import Mock

from communication import (
    Ack,
    AckResult,
    CommunicationManager,
    Frame,
    LinkMode,
    MessageType,
    ProtocolError,
    SearchSettings,
    ZoneDefinition,
    ZoneType,
    build_ack_frame,
    build_search_config_frame,
    decode_search_config,
)
from operator_settings import (
    load_search_settings,
    save_reticle_normalized,
    save_search_settings,
)


def empty_zones():
    return [
        ZoneDefinition(zone_type, index, False, 0, 0, 0, 9000)
        for zone_type in (ZoneType.MOVEMENT_FORBIDDEN, ZoneType.FIRE_FORBIDDEN)
        for index in range(4)
    ]


class SearchConfigProtocolTests(unittest.TestCase):
    def test_round_trip(self):
        frame = build_search_config_frame(
            7, config_revision=3, az_min_cdeg=10500, az_max_cdeg=16500,
            el_cdeg=3500, fast_cdeg_s=1300, slow_cdeg_s=750,
        )
        decoded = decode_search_config(Frame.decode(frame.encode()))
        self.assertEqual(frame.message_type, MessageType.SEARCH_CONFIG)
        self.assertEqual(
            (decoded.config_revision, decoded.az_min_cdeg, decoded.az_max_cdeg,
             decoded.el_cdeg, decoded.fast_cdeg_s, decoded.slow_cdeg_s),
            (3, 10500, 16500, 3500, 1300, 750),
        )

    def test_inverted_range_and_reserved_bytes_are_rejected(self):
        with self.assertRaises(ProtocolError):
            build_search_config_frame(
                1, config_revision=1, az_min_cdeg=16500, az_max_cdeg=10500,
                el_cdeg=3500, fast_cdeg_s=1300, slow_cdeg_s=750,
            )
        frame = build_search_config_frame(
            1, config_revision=1, az_min_cdeg=10500, az_max_cdeg=16500,
            el_cdeg=3500, fast_cdeg_s=1300, slow_cdeg_s=750,
        )
        dirty = Frame(frame.message_type, 1, frame.payload[:12] + b"\x00\x01\x00\x00")
        with self.assertRaises(ProtocolError):
            decode_search_config(dirty)


class SearchSettingsTests(unittest.TestCase):
    def test_defaults_match_firmware_and_are_valid(self):
        settings = SearchSettings()
        self.assertEqual(
            (settings.az_min_deg, settings.az_max_deg, settings.el_deg,
             settings.fast_deg_s, settings.slow_deg_s),
            (105.0, 165.0, 35.0, 13.0, 7.5),
        )
        self.assertEqual(settings.problems(), [])
        self.assertAlmostEqual(settings.sweep_seconds(), 60.0 / 13.0)

    def test_limits_match_firmware(self):
        narrow = SearchSettings(az_min_deg=130, az_max_deg=135)
        self.assertTrue(any("10°" in item for item in narrow.problems()))
        too_fast = SearchSettings(fast_deg_s=31.0)
        self.assertTrue(too_fast.problems())
        slow_above_fast = SearchSettings(fast_deg_s=8.0, slow_deg_s=9.0)
        self.assertTrue(slow_above_fast.problems())
        with self.assertRaises(ValueError):
            slow_above_fast.validate()

    def test_frame_fields_and_dict_round_trip(self):
        settings = SearchSettings(100.0, 170.0, 30.0, 12.5, 6.0)
        self.assertEqual(
            settings.frame_fields(),
            dict(az_min_cdeg=10000, az_max_cdeg=17000, el_cdeg=3000,
                 fast_cdeg_s=1250, slow_cdeg_s=600),
        )
        self.assertEqual(SearchSettings.from_dict(settings.to_dict()), settings)
        self.assertIsNone(SearchSettings.from_dict({"az_min_deg": 100}))
        broken = dict(settings.to_dict(), slow_deg_s=99.0)
        self.assertIsNone(SearchSettings.from_dict(broken))


class SearchSettingsPersistenceTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = pathlib.Path(self.directory.name) / "operator_settings.json"

    def tearDown(self):
        self.directory.cleanup()

    def test_missing_or_broken_file_gives_firmware_defaults(self):
        self.assertEqual(load_search_settings(self.path), SearchSettings())
        self.path.write_text("{bozuk", encoding="utf-8")
        self.assertEqual(load_search_settings(self.path), SearchSettings())

    def test_save_keeps_reticle_calibration(self):
        save_reticle_normalized((0.45, 0.64), self.path)
        settings = SearchSettings(95.0, 175.0, 30.0, 14.0, 7.0)
        save_search_settings(settings, self.path)
        self.assertEqual(load_search_settings(self.path), settings)
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(data["reticle_normalized"], [0.45, 0.64])


class ManagerSearchConfigTests(unittest.TestCase):
    def make_manager(self, settings=None):
        manager = CommunicationManager(probe_serial=False)
        manager.configure(empty_zones(), home_after=False)
        manager.mode = LinkMode.SERIAL
        manager.transport.serial_port = Mock(
            is_open=True, in_waiting=0, write=lambda raw: len(raw)
        )
        manager.transport.connected_at = 0.0
        manager.set_search_settings(settings)
        self.sent = []
        manager._send = lambda frame, description, now, **kw: self.sent.append(frame)
        self.events = []
        self.now = 1.0
        return manager

    def tick(self, manager, advance=0.01):
        self.now += advance
        self.events.extend(manager.tick(now=self.now))

    def ack(self, manager, result):
        frame = self.sent[-1]
        manager._process_frame(
            build_ack_frame(
                90,
                Ack(frame.message_type, result, frame.sequence, manager.config_revision, 0),
            ),
            self.now,
        )
        self.events.extend(manager.drain_events())

    def send_zones(self, manager):
        for _ in range(8):
            self.tick(manager)
            self.assertEqual(self.sent[-1].message_type, MessageType.ZONE_CONFIG)
            self.ack(manager, AckResult.STAGED)

    def test_search_config_goes_between_zones_and_commit(self):
        settings = SearchSettings(100.0, 170.0, 30.0, 12.0, 6.0)
        manager = self.make_manager(settings)
        self.send_zones(manager)
        self.tick(manager)
        frame = self.sent[-1]
        self.assertEqual(frame.message_type, MessageType.SEARCH_CONFIG)
        decoded = decode_search_config(frame)
        self.assertEqual((decoded.az_min_cdeg, decoded.az_max_cdeg), (10000, 17000))
        self.assertEqual(decoded.config_revision, manager.config_revision)
        self.ack(manager, AckResult.OK)
        self.assertEqual(manager.search_active, settings)
        self.assertTrue(any("MCU'da aktif" in item.message for item in self.events))

        self.tick(manager)
        self.assertEqual(self.sent[-1].message_type, MessageType.CONFIG_COMMIT)
        self.ack(manager, AckResult.COMMITTED)
        self.assertEqual(manager.session_state, "active")

    def test_rejected_search_config_does_not_stop_session(self):
        manager = self.make_manager(SearchSettings())
        self.send_zones(manager)
        self.tick(manager)
        self.ack(manager, AckResult.REJECTED)
        self.assertEqual(manager.session_state, "config")
        self.assertIsNone(manager.search_active)
        self.assertIn("reddetti", manager.search_status)
        self.tick(manager)
        self.assertEqual(self.sent[-1].message_type, MessageType.CONFIG_COMMIT)

    def test_old_firmware_without_ack_falls_back_to_default_search(self):
        manager = self.make_manager(SearchSettings())
        self.send_zones(manager)
        self.tick(manager)
        self.assertEqual(self.sent[-1].message_type, MessageType.SEARCH_CONFIG)
        for _ in range(manager.SEARCH_ACK_MAX_RETRIES + 1):
            self.tick(manager, advance=0.6)
        self.assertEqual(self.sent[-1].message_type, MessageType.CONFIG_COMMIT)
        self.assertNotEqual(manager.session_state, "fault")
        self.assertIn("yanıt vermedi", manager.search_status)

    def test_without_search_settings_commit_follows_zones(self):
        manager = self.make_manager(None)
        self.send_zones(manager)
        self.tick(manager)
        self.assertEqual(self.sent[-1].message_type, MessageType.CONFIG_COMMIT)


if __name__ == "__main__":
    unittest.main()
