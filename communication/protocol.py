from dataclasses import dataclass
from enum import IntEnum, IntFlag
import struct


MAGIC = b"\xA5\x5A"
PROTOCOL_VERSION = 2
FRAME_SIZE = 24
PAYLOAD_SIZE = 16
INVALID_TARGET_ID = 0xFFFFFFFF
UNKNOWN_ANGLE = 0xFFFF
TRACK_MEASUREMENT_MAX_AGE_MS = 200


class ProtocolError(ValueError):
    pass


class MessageType(IntEnum):
    CONTROL = 0x01
    ZONE_CONFIG = 0x02
    CONFIG_COMMIT = 0x03
    # Tarama aralığı/hızları; ZONE_CONFIG'ler ile CONFIG_COMMIT arasında gider.
    SEARCH_CONFIG = 0x04
    TELEMETRY = 0x80
    ACK = 0x81


class CommandCode(IntEnum):
    HOLD = 0x00
    HOME = 0x01
    PARK = 0x02
    MANUAL_RATE = 0x03
    SEARCH = 0x04  # X: signed one-shot direction token; 0 keeps current direction
    TRACK = 0x05
    GOTO_SCAN_REF = 0x06
    GOTO_STAGE2_REF = 0x07


class ControlFlag(IntFlag):
    FIRE_REQUEST = 1 << 0
    TARGET_VALID = 1 << 1
    AZ_ENABLE = 1 << 2
    EL_ENABLE = 1 << 3
    PRECISION_TRACK = 1 << 4
    MANUAL_PRECISION = 1 << 5
    # SEARCH komutunda MCU'nun yavas aday-dogrulama profilini secmesini ister.
    # Paket boyutu degismez; bit 7 gelecekteki genislemeler icin rezerve kalir.
    SEARCH_SLOW = 1 << 6


class ZoneType(IntEnum):
    MOVEMENT_FORBIDDEN = 0x01
    FIRE_FORBIDDEN = 0x02


class ZoneFlag(IntFlag):
    ENABLED = 1 << 0


class TelemetryStatus(IntEnum):
    BOOT = 0x00
    WAIT_HOME = 0x01
    HOMING = 0x02
    PARKING = 0x03
    READY = 0x04
    HOLDING = 0x05
    MANUAL = 0x06
    SEARCHING = 0x07
    TRACKING = 0x08
    REF_POSITIONING = 0x09
    FAULT = 0xFF


class TelemetryFlag(IntFlag):
    AZ_HOMED = 1 << 0
    EL_HOMED = 1 << 1
    PARKED = 1 << 2
    POSITION_REACHED = 1 << 3
    AZ_MIN_ACTIVE = 1 << 4
    AZ_MAX_ACTIVE = 1 << 5
    EL_MIN_ACTIVE = 1 << 6
    LASER_ON = 1 << 7
    CONFIG_VALID = 1 << 8
    WATCHDOG_ACTIVE = 1 << 9
    COMMAND_REJECTED = 1 << 10
    MANUAL_ACTIVE = 1 << 11
    SEARCH_ACTIVE = 1 << 12
    TRACK_ACTIVE = 1 << 13
    FAULT_PRESENT = 1 << 14


class FaultCode(IntEnum):
    NONE = 0x00
    BAD_VERSION = 0x01
    BAD_MESSAGE_TYPE = 0x02
    BAD_PAYLOAD = 0x03
    CONFIG_MISMATCH = 0x04
    NOT_HOMED = 0x05
    HOME_TIMEOUT = 0x06
    AZ_MIN_STUCK = 0x07
    AZ_MAX_STUCK = 0x08
    EL_MIN_STUCK = 0x09
    LIMIT_CONFLICT = 0x0A
    WATCHDOG = 0x0B
    FORBIDDEN_MOTION = 0x0C
    FORBIDDEN_FIRE = 0x0D
    COMMAND_RANGE = 0x0E
    INTERNAL = 0x0F
    EL_HOME_NO_STEP = 0x10
    AZ_HOME_NO_STEP = 0x11
    EL_HOME_TRAVEL = 0x12
    AZ_HOME_TRAVEL = 0x13


class AckResult(IntEnum):
    OK = 0x00
    STAGED = 0x01
    COMMITTED = 0x02
    REJECTED = 0x80


def crc16_ccitt_false(data: bytes) -> int:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def _uint(name: str, value: int, maximum: int) -> int:
    value = int(value)
    if not 0 <= value <= maximum:
        raise ProtocolError(f"{name} must be between 0 and {maximum}")
    return value


def _int16(name: str, value: int) -> int:
    value = int(value)
    if not -32768 <= value <= 32767:
        raise ProtocolError(f"{name} must fit signed int16")
    return value


@dataclass(frozen=True)
class Frame:
    message_type: int
    sequence: int
    payload: bytes
    version: int = PROTOCOL_VERSION

    def encode(self) -> bytes:
        if len(self.payload) != PAYLOAD_SIZE:
            raise ProtocolError(f"payload must be exactly {PAYLOAD_SIZE} bytes")
        version = _uint("version", self.version, 0xFF)
        message_type = _uint("message_type", self.message_type, 0xFF)
        sequence = _uint("sequence", self.sequence, 0xFFFF)
        body = struct.pack(">2sBBH", MAGIC, version, message_type, sequence) + self.payload
        crc = crc16_ccitt_false(body)
        return body + struct.pack(">H", crc)

    @classmethod
    def decode(cls, raw: bytes) -> "Frame":
        if len(raw) != FRAME_SIZE:
            raise ProtocolError(f"frame must be exactly {FRAME_SIZE} bytes")
        if raw[:2] != MAGIC:
            raise ProtocolError("invalid frame magic")
        expected_crc = crc16_ccitt_false(raw[:22])
        received_crc = struct.unpack(">H", raw[22:24])[0]
        if received_crc != expected_crc:
            raise ProtocolError(
                f"CRC mismatch: received 0x{received_crc:04X}, expected 0x{expected_crc:04X}"
            )
        _, version, message_type, sequence = struct.unpack(">2sBBH", raw[:6])
        if version != PROTOCOL_VERSION:
            raise ProtocolError(f"unsupported protocol version: {version}")
        return cls(message_type, sequence, raw[6:22], version)


@dataclass(frozen=True)
class ControlCommand:
    command: CommandCode
    flags: ControlFlag
    target_id: int
    command_x: int
    command_y: int
    config_revision: int
    measurement_sequence: int
    measurement_age_ms: int


@dataclass(frozen=True)
class ZoneConfig:
    zone_type: ZoneType
    zone_index: int
    flags: ZoneFlag
    config_revision: int
    az_min_cdeg: int
    az_max_cdeg: int
    el_min_cdeg: int
    el_max_cdeg: int


@dataclass(frozen=True)
class SearchConfig:
    config_revision: int
    az_min_cdeg: int
    az_max_cdeg: int
    el_cdeg: int
    fast_cdeg_s: int
    slow_cdeg_s: int


@dataclass(frozen=True)
class Telemetry:
    status: TelemetryStatus
    fault: FaultCode
    flags: TelemetryFlag
    acknowledged_sequence: int
    azimuth_cdeg: int
    elevation_cdeg: int
    config_revision: int
    active_target_id: int


@dataclass(frozen=True)
class Ack:
    acknowledged_type: int
    result: AckResult
    acknowledged_sequence: int
    config_revision: int
    detail_code: int


def _expect_type(frame: Frame, expected: MessageType) -> None:
    if frame.message_type != expected:
        raise ProtocolError(
            f"expected message type 0x{expected:02X}, got 0x{frame.message_type:02X}"
        )


def build_control_frame(
    sequence: int,
    command: CommandCode,
    *,
    flags: ControlFlag = ControlFlag(0),
    target_id: int = INVALID_TARGET_ID,
    command_x: int = 0,
    command_y: int = 0,
    config_revision: int = 0,
    measurement_sequence: int = 0,
    measurement_age_ms: int = 0,
) -> Frame:
    command = CommandCode(command)
    flags = ControlFlag(flags)
    if int(flags) & ~0x7F:
        raise ProtocolError("CONTROL contains unknown flag bits")
    target_id = _uint("target_id", target_id, 0xFFFFFFFF)
    command_x = _int16("command_x", command_x)
    command_y = _int16("command_y", command_y)
    config_revision = _uint("config_revision", config_revision, 0xFFFF)
    measurement_sequence = _uint(
        "measurement_sequence", measurement_sequence, 0xFFFF
    )
    measurement_age_ms = _uint("measurement_age_ms", measurement_age_ms, 0xFFFF)

    if flags & ControlFlag.FIRE_REQUEST and command not in (
        CommandCode.MANUAL_RATE,
        CommandCode.TRACK,
    ):
        raise ProtocolError("fire request is only valid for MANUAL_RATE or TRACK")
    if flags & ControlFlag.PRECISION_TRACK and command != CommandCode.TRACK:
        raise ProtocolError("precision tracking flag is only valid for TRACK")
    if flags & ControlFlag.MANUAL_PRECISION and command != CommandCode.MANUAL_RATE:
        raise ProtocolError("manual precision flag is only valid for MANUAL_RATE")
    if flags & ControlFlag.SEARCH_SLOW and command != CommandCode.SEARCH:
        raise ProtocolError("slow search flag is only valid for SEARCH")
    if command == CommandCode.MANUAL_RATE and not (
        -1000 <= command_x <= 1000 and -1000 <= command_y <= 1000
    ):
        raise ProtocolError("manual rate commands must be between -1000 and +1000")
    if command == CommandCode.TRACK:
        if not flags & ControlFlag.TARGET_VALID or target_id == INVALID_TARGET_ID:
            raise ProtocolError("TRACK requires TARGET_VALID and a target ID")
    elif (
        flags & ControlFlag.TARGET_VALID
        or target_id != INVALID_TARGET_ID
        or measurement_sequence != 0
        or measurement_age_ms != 0
    ):
        raise ProtocolError(
            "target ID and vision measurement metadata are only valid for TRACK"
        )
    if command in (
        CommandCode.HOLD,
        CommandCode.HOME,
        CommandCode.PARK,
        CommandCode.GOTO_SCAN_REF,
    ) and (command_x != 0 or command_y != 0):
        raise ProtocolError(f"{command.name} must use zero X/Y values")
    if command == CommandCode.SEARCH and (command_y != 0 or command_x == -32768):
        raise ProtocolError("SEARCH X must be a signed direction token and Y zero")
    if command == CommandCode.GOTO_STAGE2_REF and not (
        0 <= command_x <= 27000 and 0 <= command_y <= 9000
        and flags == (ControlFlag.AZ_ENABLE | ControlFlag.EL_ENABLE)
    ):
        raise ProtocolError("GOTO_STAGE2_REF requires valid azimuth/elevation and both axes")

    payload = struct.pack(
        ">BBIhhHHH",
        command,
        int(flags),
        target_id,
        command_x,
        command_y,
        config_revision,
        measurement_sequence,
        measurement_age_ms,
    )
    return Frame(MessageType.CONTROL, sequence, payload)


def decode_control(frame: Frame) -> ControlCommand:
    _expect_type(frame, MessageType.CONTROL)
    (
        command,
        flags,
        target_id,
        command_x,
        command_y,
        revision,
        measurement_sequence,
        measurement_age_ms,
    ) = struct.unpack(
        ">BBIhhHHH", frame.payload
    )
    if flags & ~0x7F:
        raise ProtocolError("CONTROL contains unknown flag bits")
    command = CommandCode(command)
    flags = ControlFlag(flags)
    if flags & ControlFlag.FIRE_REQUEST and command not in (
        CommandCode.MANUAL_RATE,
        CommandCode.TRACK,
    ):
        raise ProtocolError("fire request is only valid for MANUAL_RATE or TRACK")
    if flags & ControlFlag.PRECISION_TRACK and command != CommandCode.TRACK:
        raise ProtocolError("precision tracking flag is only valid for TRACK")
    if flags & ControlFlag.MANUAL_PRECISION and command != CommandCode.MANUAL_RATE:
        raise ProtocolError("manual precision flag is only valid for MANUAL_RATE")
    if flags & ControlFlag.SEARCH_SLOW and command != CommandCode.SEARCH:
        raise ProtocolError("slow search flag is only valid for SEARCH")
    if command != CommandCode.TRACK and (
        measurement_sequence != 0 or measurement_age_ms != 0
    ):
        raise ProtocolError(
            "vision measurement metadata are only valid for TRACK"
        )
    if command == CommandCode.TRACK:
        if not flags & ControlFlag.TARGET_VALID or target_id == INVALID_TARGET_ID:
            raise ProtocolError("TRACK requires TARGET_VALID and a target ID")
    elif flags & ControlFlag.TARGET_VALID or target_id != INVALID_TARGET_ID:
        raise ProtocolError("target ID is only valid for TRACK")
    if command == CommandCode.MANUAL_RATE and not (
        -1000 <= command_x <= 1000 and -1000 <= command_y <= 1000
    ):
        raise ProtocolError("manual rate commands must be between -1000 and +1000")
    if command in (
        CommandCode.HOLD,
        CommandCode.HOME,
        CommandCode.PARK,
        CommandCode.GOTO_SCAN_REF,
    ) and (command_x != 0 or command_y != 0):
        raise ProtocolError(f"{command.name} must use zero X/Y values")
    if command == CommandCode.SEARCH and (command_y != 0 or command_x == -32768):
        raise ProtocolError("SEARCH X must be a signed direction token and Y zero")
    if command == CommandCode.GOTO_STAGE2_REF and not (
        0 <= command_x <= 27000 and 0 <= command_y <= 9000
        and flags == (ControlFlag.AZ_ENABLE | ControlFlag.EL_ENABLE)
    ):
        raise ProtocolError("GOTO_STAGE2_REF requires valid azimuth/elevation and both axes")
    return ControlCommand(
        command,
        flags,
        target_id,
        command_x,
        command_y,
        revision,
        measurement_sequence,
        measurement_age_ms,
    )


def build_zone_config_frame(
    sequence: int,
    *,
    zone_type: ZoneType,
    zone_index: int,
    enabled: bool,
    config_revision: int,
    az_min_cdeg: int,
    az_max_cdeg: int,
    el_min_cdeg: int,
    el_max_cdeg: int,
) -> Frame:
    zone_type = ZoneType(zone_type)
    zone_index = _uint("zone_index", zone_index, 3)
    config_revision = _uint("config_revision", config_revision, 0xFFFF)
    az_min_cdeg = _uint("az_min_cdeg", az_min_cdeg, 27000)
    az_max_cdeg = _uint("az_max_cdeg", az_max_cdeg, 27000)
    el_min_cdeg = _uint("el_min_cdeg", el_min_cdeg, 9000)
    el_max_cdeg = _uint("el_max_cdeg", el_max_cdeg, 9000)
    if az_min_cdeg > az_max_cdeg or el_min_cdeg > el_max_cdeg:
        raise ProtocolError("zone minimum values must not exceed maximum values")
    flags = ZoneFlag.ENABLED if enabled else ZoneFlag(0)
    payload = struct.pack(
        ">BBBBHHHHH2x",
        zone_type,
        zone_index,
        int(flags),
        0,
        config_revision,
        az_min_cdeg,
        az_max_cdeg,
        el_min_cdeg,
        el_max_cdeg,
    )
    return Frame(MessageType.ZONE_CONFIG, sequence, payload)


def decode_zone_config(frame: Frame) -> ZoneConfig:
    _expect_type(frame, MessageType.ZONE_CONFIG)
    values = struct.unpack(">BBBBHHHHH2x", frame.payload)
    zone_type, zone_index, flags, reserved, revision, az_min, az_max, el_min, el_max = values
    if reserved != 0 or frame.payload[14:16] != b"\x00\x00":
        raise ProtocolError("ZONE_CONFIG reserved bytes must be zero")
    if flags & ~int(ZoneFlag.ENABLED):
        raise ProtocolError("ZONE_CONFIG contains unknown flag bits")
    return ZoneConfig(
        ZoneType(zone_type),
        zone_index,
        ZoneFlag(flags),
        revision,
        az_min,
        az_max,
        el_min,
        el_max,
    )


def build_search_config_frame(
    sequence: int,
    *,
    config_revision: int,
    az_min_cdeg: int,
    az_max_cdeg: int,
    el_cdeg: int,
    fast_cdeg_s: int,
    slow_cdeg_s: int,
) -> Frame:
    """SEARCH_CONFIG: [REV][AZ_MIN][AZ_MAX][EL][HIZLI][YAVAŞ] uint16 + 4 bayt sıfır.

    Anlamsal sınırlar (genişlik, hız aralığı) MCU'da da denetlenir ve
    ``SearchSettings.problems`` ile aynıdır.
    """

    az_min_cdeg = _uint("az_min_cdeg", az_min_cdeg, 27000)
    az_max_cdeg = _uint("az_max_cdeg", az_max_cdeg, 27000)
    if az_min_cdeg >= az_max_cdeg:
        raise ProtocolError("search azimuth minimum must be below maximum")
    payload = struct.pack(
        ">HHHHHH4x",
        _uint("config_revision", config_revision, 0xFFFF),
        az_min_cdeg,
        az_max_cdeg,
        _uint("el_cdeg", el_cdeg, 9000),
        _uint("fast_cdeg_s", fast_cdeg_s, 0xFFFF),
        _uint("slow_cdeg_s", slow_cdeg_s, 0xFFFF),
    )
    return Frame(MessageType.SEARCH_CONFIG, sequence, payload)


def decode_search_config(frame: Frame) -> SearchConfig:
    _expect_type(frame, MessageType.SEARCH_CONFIG)
    if frame.payload[12:16] != b"\x00" * 4:
        raise ProtocolError("SEARCH_CONFIG reserved bytes must be zero")
    return SearchConfig(*struct.unpack(">HHHHHH4x", frame.payload))


def build_config_commit_frame(
    sequence: int,
    *,
    config_revision: int,
    movement_slots: int = 4,
    fire_slots: int = 4,
    record_mask: int = 0x00FF,
) -> Frame:
    if movement_slots != 4 or fire_slots != 4 or record_mask != 0x00FF:
        raise ProtocolError("V1 commit requires all four movement and four fire slots")
    payload = struct.pack(
        ">BBHH10x",
        _uint("movement_slots", movement_slots, 4),
        _uint("fire_slots", fire_slots, 4),
        _uint("config_revision", config_revision, 0xFFFF),
        _uint("record_mask", record_mask, 0xFFFF),
    )
    return Frame(MessageType.CONFIG_COMMIT, sequence, payload)


def decode_config_commit(frame: Frame):
    _expect_type(frame, MessageType.CONFIG_COMMIT)
    if frame.payload[6:16] != b"\x00" * 10:
        raise ProtocolError("CONFIG_COMMIT reserved bytes must be zero")
    movement_slots, fire_slots, revision, record_mask = struct.unpack(
        ">BBHH10x", frame.payload
    )
    if movement_slots != 4 or fire_slots != 4 or record_mask != 0x00FF:
        raise ProtocolError("V1 commit must contain all eight zone records")
    return movement_slots, fire_slots, revision, record_mask


def build_telemetry_frame(sequence: int, telemetry: Telemetry) -> Frame:
    if int(telemetry.flags) & 0x8000:
        raise ProtocolError("TELEMETRY reserved flag bit must be zero")
    payload = struct.pack(
        ">BBHHHHHI",
        TelemetryStatus(telemetry.status),
        FaultCode(telemetry.fault),
        _uint("telemetry_flags", int(telemetry.flags), 0xFFFF),
        _uint("acknowledged_sequence", telemetry.acknowledged_sequence, 0xFFFF),
        _uint("azimuth_cdeg", telemetry.azimuth_cdeg, 0xFFFF),
        _uint("elevation_cdeg", telemetry.elevation_cdeg, 0xFFFF),
        _uint("config_revision", telemetry.config_revision, 0xFFFF),
        _uint("active_target_id", telemetry.active_target_id, 0xFFFFFFFF),
    )
    return Frame(MessageType.TELEMETRY, sequence, payload)


def decode_telemetry(frame: Frame) -> Telemetry:
    _expect_type(frame, MessageType.TELEMETRY)
    status, fault, flags, ack_seq, azimuth, elevation, revision, target_id = struct.unpack(
        ">BBHHHHHI", frame.payload
    )
    if flags & 0x8000:
        raise ProtocolError("TELEMETRY reserved flag bit must be zero")
    return Telemetry(
        TelemetryStatus(status),
        FaultCode(fault),
        TelemetryFlag(flags),
        ack_seq,
        azimuth,
        elevation,
        revision,
        target_id,
    )


def build_ack_frame(sequence: int, ack: Ack) -> Frame:
    payload = struct.pack(
        ">BBHHH8x",
        _uint("acknowledged_type", ack.acknowledged_type, 0xFF),
        AckResult(ack.result),
        _uint("acknowledged_sequence", ack.acknowledged_sequence, 0xFFFF),
        _uint("config_revision", ack.config_revision, 0xFFFF),
        _uint("detail_code", ack.detail_code, 0xFFFF),
    )
    return Frame(MessageType.ACK, sequence, payload)


def decode_ack(frame: Frame) -> Ack:
    _expect_type(frame, MessageType.ACK)
    if frame.payload[8:16] != b"\x00" * 8:
        raise ProtocolError("ACK reserved bytes must be zero")
    message_type, result, ack_seq, revision, detail = struct.unpack(
        ">BBHHH8x", frame.payload
    )
    return Ack(message_type, AckResult(result), ack_seq, revision, detail)
