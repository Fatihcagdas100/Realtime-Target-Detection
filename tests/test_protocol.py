import unittest

from communication import (
    Ack,
    AckResult,
    CommandCode,
    ControlFlag,
    FaultCode,
    Frame,
    FrameStreamParser,
    MessageType,
    ProtocolError,
    Telemetry,
    TelemetryFlag,
    TelemetryStatus,
    ZoneType,
    build_ack_frame,
    build_config_commit_frame,
    build_control_frame,
    build_telemetry_frame,
    build_zone_config_frame,
    crc16_ccitt_false,
    decode_ack,
    decode_config_commit,
    decode_control,
    decode_telemetry,
    decode_zone_config,
)


class CrcTests(unittest.TestCase):
    def test_standard_check_value(self):
        self.assertEqual(crc16_ccitt_false(b"123456789"), 0x29B1)

    def test_fixed_hold_vector(self):
        frame = build_control_frame(1, CommandCode.HOLD, config_revision=1)
        self.assertEqual(
            frame.encode().hex().upper(),
            "A55A020100010000FFFFFFFF00000000000100000000464C",
        )

    def test_fixed_track_vector(self):
        frame = build_control_frame(
            0x1234,
            CommandCode.TRACK,
            flags=(
                ControlFlag.FIRE_REQUEST
                | ControlFlag.TARGET_VALID
                | ControlFlag.AZ_ENABLE
                | ControlFlag.EL_ENABLE
            ),
            target_id=0x01020304,
            command_x=15,
            command_y=-8,
            config_revision=0x002A,
            measurement_sequence=0x3344,
            measurement_age_ms=0x0055,
        )
        self.assertEqual(
            frame.encode().hex().upper(),
            "A55A02011234050F01020304000FFFF8002A33440055E23C",
        )

    def test_fixed_slow_search_vector(self):
        frame = build_control_frame(
            0x0013,
            CommandCode.SEARCH,
            flags=ControlFlag.AZ_ENABLE | ControlFlag.SEARCH_SLOW,
            config_revision=1,
        )
        self.assertEqual(
            frame.encode().hex().upper(),
            "A55A020100130444FFFFFFFF0000000000010000000048E0",
        )


class ProtocolRoundTripTests(unittest.TestCase):
    def test_control_round_trip(self):
        raw = build_control_frame(
            4,
            CommandCode.MANUAL_RATE,
            flags=ControlFlag.AZ_ENABLE | ControlFlag.EL_ENABLE,
            command_x=-700,
            command_y=350,
            config_revision=9,
        ).encode()
        command = decode_control(Frame.decode(raw))
        self.assertEqual(command.command, CommandCode.MANUAL_RATE)
        self.assertEqual((command.command_x, command.command_y), (-700, 350))

    def test_precision_track_flag_round_trip(self):
        raw = build_control_frame(
            5,
            CommandCode.TRACK,
            flags=(
                ControlFlag.TARGET_VALID
                | ControlFlag.AZ_ENABLE
                | ControlFlag.EL_ENABLE
                | ControlFlag.PRECISION_TRACK
            ),
            target_id=12,
            command_x=24,
            command_y=-9,
            config_revision=1,
            measurement_sequence=42,
            measurement_age_ms=37,
        ).encode()

        command = decode_control(Frame.decode(raw))

        self.assertTrue(command.flags & ControlFlag.PRECISION_TRACK)
        self.assertEqual(command.measurement_sequence, 42)
        self.assertEqual(command.measurement_age_ms, 37)

    def test_manual_precision_flag_round_trip(self):
        frame = build_control_frame(
            18,
            CommandCode.MANUAL_RATE,
            flags=(
                ControlFlag.AZ_ENABLE
                | ControlFlag.EL_ENABLE
                | ControlFlag.MANUAL_PRECISION
            ),
            command_x=-1000,
            command_y=1000,
        )
        command = decode_control(Frame.decode(frame.encode()))
        self.assertTrue(command.flags & ControlFlag.MANUAL_PRECISION)
        self.assertEqual((command.command_x, command.command_y), (-1000, 1000))

    def test_slow_search_flag_round_trip(self):
        frame = build_control_frame(
            19,
            CommandCode.SEARCH,
            flags=ControlFlag.AZ_ENABLE | ControlFlag.SEARCH_SLOW,
        )

        command = decode_control(Frame.decode(frame.encode()))

        self.assertEqual(command.command, CommandCode.SEARCH)
        self.assertTrue(command.flags & ControlFlag.SEARCH_SLOW)

    def test_search_direction_token_round_trip(self):
        for token in (1, -2, 32767, -32767):
            with self.subTest(token=token):
                frame = build_control_frame(
                    19, CommandCode.SEARCH, flags=ControlFlag.AZ_ENABLE,
                    command_x=token,
                )
                self.assertEqual(decode_control(Frame.decode(frame.encode())).command_x,
                                 token)
        with self.assertRaises(ProtocolError):
            build_control_frame(19, CommandCode.SEARCH, command_x=-32768)

    def test_goto_scan_ref_round_trip_and_zero_axes(self):
        frame = build_control_frame(
            21,
            CommandCode.GOTO_SCAN_REF,
            flags=ControlFlag.AZ_ENABLE | ControlFlag.EL_ENABLE,
            config_revision=3,
        )

        command = decode_control(Frame.decode(frame.encode()))

        self.assertEqual(command.command, CommandCode.GOTO_SCAN_REF)
        self.assertEqual((command.command_x, command.command_y), (0, 0))
        with self.assertRaises(ProtocolError):
            build_control_frame(
                22,
                CommandCode.GOTO_SCAN_REF,
                command_x=1,
            )

    def test_stage2_reference_round_trip_and_invalid_targets(self):
        flags = ControlFlag.AZ_ENABLE | ControlFlag.EL_ENABLE
        frame = build_control_frame(22, CommandCode.GOTO_STAGE2_REF,
                                    flags=flags, command_x=12345, command_y=4275)
        command = decode_control(Frame.decode(frame.encode()))
        self.assertEqual(command.command, CommandCode.GOTO_STAGE2_REF)
        self.assertEqual((command.command_x, command.command_y), (12345, 4275))
        for az, el, used_flags in ((27001, 3500, flags), (13500, 9001, flags),
                                   (-1, 3500, flags), (13500, 3500, ControlFlag.AZ_ENABLE)):
            with self.subTest(az=az, el=el, flags=used_flags):
                with self.assertRaises(ProtocolError):
                    build_control_frame(23, CommandCode.GOTO_STAGE2_REF,
                                        flags=used_flags, command_x=az, command_y=el)

    def test_slow_search_flag_is_rejected_for_other_commands(self):
        with self.assertRaises(ProtocolError):
            build_control_frame(
                20,
                CommandCode.HOLD,
                flags=ControlFlag.SEARCH_SLOW,
            )

    def test_zone_and_commit_round_trip(self):
        zone_frame = build_zone_config_frame(
            10,
            zone_type=ZoneType.FIRE_FORBIDDEN,
            zone_index=2,
            enabled=True,
            config_revision=7,
            az_min_cdeg=1200,
            az_max_cdeg=3400,
            el_min_cdeg=0,
            el_max_cdeg=9000,
        )
        zone = decode_zone_config(Frame.decode(zone_frame.encode()))
        self.assertEqual(zone.zone_index, 2)
        self.assertEqual(zone.az_max_cdeg, 3400)

        commit = build_config_commit_frame(11, config_revision=7)
        self.assertEqual(
            decode_config_commit(Frame.decode(commit.encode())),
            (4, 4, 7, 0x00FF),
        )

    def test_telemetry_and_ack_round_trip(self):
        telemetry = Telemetry(
            TelemetryStatus.READY,
            FaultCode.NONE,
            TelemetryFlag.AZ_HOMED
            | TelemetryFlag.EL_HOMED
            | TelemetryFlag.PARKED
            | TelemetryFlag.CONFIG_VALID,
            42,
            13500,
            4500,
            3,
            0xFFFFFFFF,
        )
        decoded = decode_telemetry(
            Frame.decode(build_telemetry_frame(8, telemetry).encode())
        )
        self.assertEqual(decoded, telemetry)

        for fault in (
            FaultCode.EL_HOME_NO_STEP,
            FaultCode.AZ_HOME_NO_STEP,
            FaultCode.EL_HOME_TRAVEL,
            FaultCode.AZ_HOME_TRAVEL,
        ):
            with self.subTest(fault=fault):
                failed_homing = Telemetry(
                    TelemetryStatus.FAULT,
                    fault,
                    TelemetryFlag.FAULT_PRESENT,
                    43,
                    0xFFFF,
                    0xFFFF,
                    3,
                    0xFFFFFFFF,
                )
                self.assertEqual(
                    decode_telemetry(
                        Frame.decode(
                            build_telemetry_frame(9, failed_homing).encode()
                        )
                    ),
                    failed_homing,
                )

        ack = Ack(MessageType.CONFIG_COMMIT, AckResult.COMMITTED, 19, 3, 0)
        decoded_ack = decode_ack(Frame.decode(build_ack_frame(9, ack).encode()))
        self.assertEqual(decoded_ack, ack)

    def test_unsafe_or_inconsistent_control_is_rejected(self):
        with self.assertRaises(ProtocolError):
            build_control_frame(
                1,
                CommandCode.HOLD,
                flags=ControlFlag.FIRE_REQUEST,
            )
        with self.assertRaises(ProtocolError):
            build_control_frame(1, CommandCode.TRACK, target_id=12)
        with self.assertRaises(ProtocolError):
            build_control_frame(
                1,
                CommandCode.MANUAL_RATE,
                flags=ControlFlag.PRECISION_TRACK,
            )
        with self.assertRaises(ProtocolError):
            build_config_commit_frame(
                2,
                config_revision=1,
                movement_slots=3,
            )

    def test_non_track_vision_metadata_is_rejected(self):
        with self.assertRaises(ProtocolError):
            build_control_frame(
                1,
                CommandCode.HOLD,
                measurement_sequence=1,
            )

        raw = bytearray(build_control_frame(1, CommandCode.HOLD).encode())
        raw[21] = 1
        crc = crc16_ccitt_false(bytes(raw[:22]))
        raw[22:24] = crc.to_bytes(2, "big")
        with self.assertRaises(ProtocolError):
            decode_control(Frame.decode(bytes(raw)))


class StreamParserTests(unittest.TestCase):
    def test_fragmentation_noise_and_crc_resynchronization(self):
        first = build_control_frame(1, CommandCode.HOLD).encode()
        second = build_control_frame(2, CommandCode.SEARCH).encode()
        corrupt = bytearray(first)
        corrupt[10] ^= 0x01

        parser = FrameStreamParser()
        self.assertEqual(parser.feed(b"noise\xA5"), [])
        self.assertEqual(parser.feed(first[1:10]), [])
        frames = parser.feed(first[10:] + bytes(corrupt) + second)
        self.assertEqual([frame.sequence for frame in frames], [1, 2])
        self.assertGreaterEqual(parser.discarded_frames, 1)


if __name__ == "__main__":
    unittest.main()
