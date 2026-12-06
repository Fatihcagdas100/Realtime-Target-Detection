from dataclasses import dataclass
from enum import Enum
import time

from .protocol import (
    AckResult,
    CommandCode,
    ControlFlag,
    FaultCode,
    INVALID_TARGET_ID,
    MessageType,
    ProtocolError,
    TelemetryFlag,
    TelemetryStatus,
    TRACK_MEASUREMENT_MAX_AGE_MS,
    ZoneType,
    build_config_commit_frame,
    build_control_frame,
    build_search_config_frame,
    build_zone_config_frame,
    decode_ack,
    decode_telemetry,
)
from .transport import SerialTransport


class LinkMode(str, Enum):
    DISCONNECTED = "disconnected"
    SERIAL = "serial"


@dataclass(frozen=True)
class DesiredControl:
    command: CommandCode = CommandCode.HOLD
    flags: ControlFlag = ControlFlag(0)
    target_id: int = INVALID_TARGET_ID
    command_x: int = 0
    command_y: int = 0
    measurement_sequence: int = 0
    measurement_age_ms: int = 0


@dataclass(frozen=True)
class ZoneDefinition:
    zone_type: ZoneType
    zone_index: int
    enabled: bool
    az_min_cdeg: int
    az_max_cdeg: int
    el_min_cdeg: int
    el_max_cdeg: int


@dataclass(frozen=True)
class LinkEvent:
    kind: str
    message: str
    is_error: bool = False


class CommunicationManager:
    ACK_TIMEOUT_SECONDS = 0.50
    ACK_MAX_RETRIES = 10
    SERIAL_SETTLE_SECONDS = 2.0
    TELEMETRY_TIMEOUT_SECONDS = 0.50
    # Yeniden HOME gönderildikten sonra MCU paketi işleyene kadar gelen eski
    # FAULT telemetrisi oturumu tekrar fault'a düşürmesin.
    REHOME_FAULT_GRACE_SECONDS = 1.5
    # SEARCH_CONFIG'i tanımayan eski firmware ACK üretmez: birkaç denemeden
    # sonra oturum düşürülmez, MCU'nun kendi varsayılan taramasıyla devam edilir.
    SEARCH_ACK_MAX_RETRIES = 3

    def __init__(self, probe_serial=True):
        self.transport = SerialTransport(enabled=probe_serial)
        self.mode = LinkMode.DISCONNECTED
        self.sequence = 1
        self.config_revision = 1
        self.zones = []
        self.session_state = "idle"
        self.config_index = 0
        self.home_after_config = True
        self.pending_frame = None
        self.pending_kind = None
        self.pending_sent_at = 0.0
        self.pending_retries = 0
        self.telemetry = None
        self.last_telemetry_at = None
        self._telemetry_stale_announced = False
        self.park_requested = False
        self._rehome_grace_until = 0.0
        # Arayüzdeki tarama ayarı (None: gönderme, MCU varsayılanı). Aktif olan,
        # MCU'nun ACK ile onayladığı son ayardır.
        self.search_settings = None
        self.search_active = None
        self.search_status = "MCU varsayılanı (ayar gönderilmedi)"
        self._search_done = True
        # Operatör HOME istediyse MCU fiilen HOMING'e girene kadar "zaten park
        # edilmiş" telemetrisi homing tamamlandı sayılmaz.
        self._rehome_requested = False
        self.events = [
            LinkEvent(
                "link",
                "MCU bekleniyor; fiziksel bağlantı kurulmadan komut gönderilmeyecek.",
            )
        ]
        self._last_tx_signature = None
        self._last_status_signature = None

    def _next_sequence(self):
        value = self.sequence
        self.sequence = (self.sequence + 1) & 0xFFFF
        return value

    @property
    def mode_label(self):
        if self.mode == LinkMode.SERIAL:
            return f"MCU: {self.transport.port_name or 'SERİ'}"
        return "MCU: BAĞLI DEĞİL"

    @property
    def can_start_operation(self):
        if (
            self.telemetry is None
            or not self.telemetry_fresh
            or self.session_state != "active"
        ):
            return False
        required = (
            TelemetryFlag.AZ_HOMED
            | TelemetryFlag.EL_HOMED
            | TelemetryFlag.CONFIG_VALID
        )
        return (
            self.telemetry.flags & required == required
            and self.telemetry.status
            in (TelemetryStatus.READY, TelemetryStatus.HOLDING)
            and not self.telemetry.flags & TelemetryFlag.FAULT_PRESENT
        )

    @property
    def park_complete(self):
        return self._park_complete_at()

    def _park_complete_at(self, now=None):
        return bool(
            self._telemetry_is_fresh(now)
            and self.telemetry
            and self.telemetry.status in (TelemetryStatus.READY, TelemetryStatus.HOLDING)
            and self.telemetry.flags & TelemetryFlag.PARKED
        )

    @property
    def telemetry_fresh(self):
        return self._telemetry_is_fresh()

    def _telemetry_is_fresh(self, now=None):
        now = time.monotonic() if now is None else now
        return bool(
            self.last_telemetry_at is not None
            and now - self.last_telemetry_at <= self.TELEMETRY_TIMEOUT_SECONDS
        )

    def configure(self, zones, *, home_after=True, increment_revision=False):
        zones = list(zones)
        expected_slots = {
            (zone_type, index)
            for zone_type in (
                ZoneType.MOVEMENT_FORBIDDEN,
                ZoneType.FIRE_FORBIDDEN,
            )
            for index in range(4)
        }
        actual_slots = {(zone.zone_type, zone.zone_index) for zone in zones}
        if len(zones) != 8 or actual_slots != expected_slots:
            raise ValueError(
                "V1 requires one unique definition for every movement/fire slot 0..3"
            )
        for zone in zones:
            valid_bounds = (
                0 <= zone.az_min_cdeg <= zone.az_max_cdeg <= 27000
                and 0 <= zone.el_min_cdeg <= zone.el_max_cdeg <= 9000
            )
            if not valid_bounds:
                raise ValueError(
                    f"Invalid bounds for {zone.zone_type.name} slot {zone.zone_index}"
                )
            if (
                zone.enabled
                and zone.az_min_cdeg <= 13700
                and zone.az_max_cdeg >= 13300
            ):
                raise ValueError(
                    "Enabled zones cannot overlap the protected 133..137° corridor"
                )
        zones.sort(key=lambda zone: (int(zone.zone_type), zone.zone_index))
        if increment_revision:
            self.config_revision = (self.config_revision + 1) & 0xFFFF
            if self.config_revision == 0:
                self.config_revision = 1
        self.zones = zones
        self.home_after_config = home_after
        self.session_state = "config"
        self.config_index = 0
        self._search_done = False
        self.pending_frame = None
        self.pending_kind = None
        self.telemetry = None if home_after else self.telemetry
        if home_after:
            self.last_telemetry_at = None
            self._telemetry_stale_announced = False
        self.park_requested = False
        self.events.append(
            LinkEvent("config", f"Yasak alan revizyonu hazırlanıyor: {self.config_revision}")
        )

    def set_search_settings(self, settings):
        """Sonraki ayar akışında MCU'ya gidecek tarama ayarı (None: gönderme)."""
        self.search_settings = None if settings is None else settings.validate()

    def request_park(self):
        self.park_requested = True
        self.events.append(LinkEvent("park", "PARK istendi: referans 135° / 21°."))

    def clear_park_request(self):
        self.park_requested = False

    def request_rehome(self, now=None):
        """Operatör onaylı yeniden homing. Başarıyla sıraya alındıysa True.

        MCU FAULT/WAIT_HOME'daysa (config geçerli kalır) doğrudan HOME akışı
        başlatılır. MCU çalışıyor fakat oturum başka bir sebeple durmuşsa
        (ör. ACK reddi) yasak alanlar yeniden yüklenip ardından homing yapılır.
        """

        now = time.monotonic() if now is None else now
        if self.mode != LinkMode.SERIAL or not self._telemetry_is_fresh(now):
            self.events.append(
                LinkEvent(
                    "rehome",
                    "Yeniden homing gönderilemedi: güncel MCU telemetrisi yok.",
                    True,
                )
            )
            return False
        status = self.telemetry.status
        if status in (TelemetryStatus.HOMING, TelemetryStatus.PARKING):
            self.events.append(
                LinkEvent("rehome", "Homing/park zaten sürüyor; istek yok sayıldı.")
            )
            return False
        self.pending_frame = None
        self.pending_kind = None
        self.park_requested = False
        if status in (TelemetryStatus.FAULT, TelemetryStatus.WAIT_HOME):
            self.session_state = "home"
            self._rehome_grace_until = now + self.REHOME_FAULT_GRACE_SECONDS
            detail = (
                f"MCU {status.name} (fault={self.telemetry.fault.name}); "
                "HOME gönderiliyor."
            )
        else:
            self.configure(self.zones, home_after=True)
            detail = "yasak alanlar yeniden yüklenip homing yapılacak."
        self._rehome_requested = True
        self.events.append(
            LinkEvent("rehome", f"Operatör YENİDEN HOMING istedi: {detail}")
        )
        return True

    def _restart_session_for_link(self, home_after=True):
        self._rehome_requested = False
        self.sequence = 1
        self._last_tx_signature = None
        self._last_status_signature = None
        self.configure(self.zones, home_after=home_after)

    def _switch_link_if_needed(self, now):
        poll = self.transport.poll(now)
        for message in poll.messages:
            self.events.append(LinkEvent("link", message, "kesildi" in message))

        if self.transport.connected and self.mode != LinkMode.SERIAL:
            self.mode = LinkMode.SERIAL
            self.events.append(
                LinkEvent("link_changed", "Fiziksel Arduino bağlantısına geçildi; güvenli başlangıç yapılıyor.")
            )
            self._restart_session_for_link(home_after=self.home_after_config)
            self.session_state = "settling"
            return []

        if not self.transport.connected and self.mode == LinkMode.SERIAL:
            self.mode = LinkMode.DISCONNECTED
            self.events.append(
                LinkEvent(
                    "link_changed",
                    "Arduino ayrıldı; fiziksel kontrol durduruldu. MCU yeniden bağlanana kadar komut gönderilmeyecek.",
                    True,
                )
            )
            self.session_state = "disconnected"
            self.telemetry = None
            self.last_telemetry_at = None
            self._telemetry_stale_announced = False
            self.pending_frame = None
            self.pending_kind = None
            self.park_requested = False
            return []
        return poll.frames

    def _format_tx(self, frame, description):
        raw = frame.encode()
        hex_text = " ".join(f"{byte:02X}" for byte in raw)
        mode = "SERİ"
        return f"TX[{mode}] {description} | {hex_text}"

    def _send(self, frame, description, now, *, always_log=False, log_signature=None):
        raw = frame.encode()
        if self.mode != LinkMode.SERIAL or not self.transport.connected:
            return
        sent, error = self.transport.write(raw, now)
        if error:
            self.events.append(LinkEvent("link", error, True))
        if not sent:
            return

        signature = description if log_signature is None else log_signature
        if always_log or signature != self._last_tx_signature:
            self.events.append(LinkEvent("tx", self._format_tx(frame, description)))
            self._last_tx_signature = signature

    def _process_frame(self, frame, now):
        try:
            message_type = MessageType(frame.message_type)
            if message_type == MessageType.ACK:
                ack = decode_ack(frame)
                if self.pending_frame and ack.acknowledged_sequence == self.pending_frame.sequence:
                    expected_result = {
                        "zone": AckResult.STAGED,
                        "search": AckResult.OK,
                    }.get(self.pending_kind, AckResult.COMMITTED)
                    if (
                        ack.acknowledged_type != self.pending_frame.message_type
                        or ack.config_revision != self.config_revision
                        or (
                            ack.result != AckResult.REJECTED
                            and ack.result != expected_result
                        )
                    ):
                        self.events.append(
                            LinkEvent(
                                "ack",
                                "MCU ACK eşleşmedi; paket yeniden denenecek: "
                                f"type=0x{ack.acknowledged_type:02X}, "
                                f"sonuç={ack.result.name}, rev={ack.config_revision}.",
                                True,
                            )
                        )
                        return
                    if ack.result == AckResult.REJECTED and self.pending_kind == "search":
                        # Tarama ayarı reddi oturumu durdurmaz: MCU eski/varsayılan
                        # taramasıyla çalışmayı sürdürür.
                        try:
                            detail_text = FaultCode(ack.detail_code).name
                        except ValueError:
                            detail_text = f"BİLİNMEYEN_{ack.detail_code}"
                        self._finish_search_config(
                            None,
                            f"MCU tarama ayarını reddetti ({detail_text}); "
                            "MCU'daki önceki/varsayılan tarama kullanılıyor.",
                            True,
                        )
                    elif ack.result == AckResult.REJECTED:
                        try:
                            detail_text = FaultCode(ack.detail_code).name
                        except ValueError:
                            detail_text = f"BİLİNMEYEN_{ack.detail_code}"
                        self.events.append(
                            LinkEvent(
                                "ack",
                                "MCU paketi reddetti: "
                                f"type=0x{ack.acknowledged_type:02X}, "
                                f"hata={detail_text} ({ack.detail_code})",
                                True,
                            )
                        )
                        self.session_state = "fault"
                    else:
                        if self.pending_kind == "zone":
                            self.config_index += 1
                        elif self.pending_kind == "search":
                            self._finish_search_config(
                                self.search_settings,
                                "Tarama ayarı MCU'da aktif: "
                                f"{self.search_settings.describe()}.",
                            )
                        elif self.pending_kind == "commit":
                            self.session_state = "home" if self.home_after_config else "active"
                            if not self.home_after_config:
                                self.events.append(
                                    LinkEvent(
                                        "ready",
                                        f"Yasak alan revizyonu {ack.config_revision} aktif.",
                                    )
                                )
                        self.events.append(
                            LinkEvent(
                                "ack",
                                f"ACK: seq={ack.acknowledged_sequence}, sonuç={ack.result.name}, rev={ack.config_revision}",
                            )
                        )
                    self.pending_frame = None
                    self.pending_kind = None
                return

            if message_type == MessageType.TELEMETRY:
                telemetry = decode_telemetry(frame)
                self.telemetry = telemetry
                self.last_telemetry_at = now
                if self._telemetry_stale_announced:
                    self.events.append(
                        LinkEvent("telemetry_recovered", "MCU telemetrisi yeniden güncel.")
                    )
                    self._telemetry_stale_announced = False
                rehome_pending = (
                    self.session_state == "home" and now < self._rehome_grace_until
                )
                if (
                    telemetry.status == TelemetryStatus.FAULT
                    or telemetry.flags & TelemetryFlag.FAULT_PRESENT
                ) and not rehome_pending:
                    self.session_state = "fault"
                    self.pending_frame = None
                    self.pending_kind = None
                    self.park_requested = False
                if (
                    self.pending_frame
                    and telemetry.acknowledged_sequence == self.pending_frame.sequence
                    and (
                        self.pending_kind in ("zone", "search")
                        or telemetry.config_revision == self.config_revision
                    )
                ):
                    acknowledged_sequence = self.pending_frame.sequence
                    if self.pending_kind == "zone":
                        self.config_index += 1
                    elif self.pending_kind == "search":
                        self._finish_search_config(
                            self.search_settings,
                            "Tarama ayarı MCU'da aktif: "
                            f"{self.search_settings.describe()}.",
                        )
                    elif self.pending_kind == "commit":
                        self.session_state = "home" if self.home_after_config else "active"
                    self.events.append(
                        LinkEvent(
                            "ack",
                            f"TELEMETRİ-ACK: seq={acknowledged_sequence}, rev={telemetry.config_revision}",
                        )
                    )
                    self.pending_frame = None
                    self.pending_kind = None
                signature = (
                    telemetry.status,
                    telemetry.fault,
                    bool(telemetry.flags & TelemetryFlag.LASER_ON),
                    telemetry.active_target_id,
                    int(
                        telemetry.flags
                        & (
                            TelemetryFlag.POSITION_REACHED
                            | TelemetryFlag.AZ_MIN_ACTIVE
                            | TelemetryFlag.EL_MIN_ACTIVE
                            | TelemetryFlag.WATCHDOG_ACTIVE
                        )
                    )
                    if telemetry.status == TelemetryStatus.HOMING
                    else 0,
                )
                if signature != self._last_status_signature:
                    laser = "AÇIK" if telemetry.flags & TelemetryFlag.LASER_ON else "KAPALI"
                    target = (
                        "-"
                        if telemetry.active_target_id == INVALID_TARGET_ID
                        else str(telemetry.active_target_id)
                    )
                    homing_detail = ""
                    if telemetry.status == TelemetryStatus.HOMING:
                        step_target = (
                            "YOK"
                            if telemetry.flags & TelemetryFlag.POSITION_REACHED
                            else "AKTIF"
                        )
                        az_switch = int(
                            bool(telemetry.flags & TelemetryFlag.AZ_MIN_ACTIVE)
                        )
                        el_switch = int(
                            bool(telemetry.flags & TelemetryFlag.EL_MIN_ACTIVE)
                        )
                        heartbeat = (
                            "BAYAT"
                            if telemetry.flags & TelemetryFlag.WATCHDOG_ACTIVE
                            else "OK"
                        )
                        homing_detail = (
                            f", step-hedefi={step_target}, "
                            f"switch(AZ/EL)={az_switch}/{el_switch}, heartbeat={heartbeat}"
                        )
                    self.events.append(
                        LinkEvent(
                            "telemetry",
                            f"MCU {telemetry.status.name}: lazer={laser}, hedef={target}, "
                            f"açı={self._angle_text(telemetry)}, fault={telemetry.fault.name}"
                            f"{homing_detail}",
                            telemetry.fault.value != 0,
                        )
                    )
                    self._last_status_signature = signature
        except (ProtocolError, ValueError) as exc:
            self.events.append(LinkEvent("rx", f"Geçersiz MCU paketi: {exc}", True))

    def _update_telemetry_health(self, now):
        if self.last_telemetry_at is None:
            return
        stale = now - self.last_telemetry_at > self.TELEMETRY_TIMEOUT_SECONDS
        if stale and not self._telemetry_stale_announced:
            age_ms = round((now - self.last_telemetry_at) * 1000)
            self.events.append(
                LinkEvent(
                    "telemetry_stale",
                    f"MCU telemetrisi {age_ms} ms gecikti; tüm hareket/ateş komutları HOLD'a alındı.",
                    True,
                )
            )
            self._telemetry_stale_announced = True

    @staticmethod
    def _angle_text(telemetry):
        if telemetry.azimuth_cdeg == 0xFFFF or telemetry.elevation_cdeg == 0xFFFF:
            return "bilinmiyor"
        if telemetry.azimuth_cdeg > 27000 or telemetry.elevation_cdeg > 9000:
            return "geçersiz/geçici"
        return f"{telemetry.azimuth_cdeg / 100:.1f}°/{telemetry.elevation_cdeg / 100:.1f}°"

    def _build_zone_frame(self, zone):
        return build_zone_config_frame(
            self._next_sequence(),
            zone_type=zone.zone_type,
            zone_index=zone.zone_index,
            enabled=zone.enabled,
            config_revision=self.config_revision,
            az_min_cdeg=zone.az_min_cdeg,
            az_max_cdeg=zone.az_max_cdeg,
            el_min_cdeg=zone.el_min_cdeg,
            el_max_cdeg=zone.el_max_cdeg,
        )

    def _build_search_frame(self):
        return build_search_config_frame(
            self._next_sequence(),
            config_revision=self.config_revision,
            **self.search_settings.frame_fields(),
        )

    def _finish_search_config(self, active, message, is_error=False):
        self._search_done = True
        if active is not None:
            self.search_active = active
            self.search_status = "MCU'da aktif"
        else:
            self.search_status = message
        self.events.append(LinkEvent("search", message, is_error))

    def _start_pending(self, frame, kind, description, now):
        self.pending_frame = frame
        self.pending_kind = kind
        self.pending_sent_at = now
        self.pending_retries = 0
        self._send(frame, description, now, always_log=True)

    def _tick_pending(self, now):
        if self.pending_frame is None:
            return False
        if now - self.pending_sent_at < self.ACK_TIMEOUT_SECONDS:
            return True
        if (
            self.pending_kind == "search"
            and self.pending_retries >= self.SEARCH_ACK_MAX_RETRIES
        ):
            self.pending_frame = None
            self.pending_kind = None
            self._finish_search_config(
                None,
                "MCU tarama ayarına yanıt vermedi (firmware SEARCH_CONFIG "
                "desteklemiyor olabilir); MCU varsayılan taraması kullanılıyor.",
                True,
            )
            return False
        if self.pending_retries >= self.ACK_MAX_RETRIES:
            self.events.append(LinkEvent("ack", "MCU ACK zaman aşımı; oturum durduruldu.", True))
            self.session_state = "fault"
            self.pending_frame = None
            return True
        self.pending_retries += 1
        self.pending_sent_at = now
        self._send(
            self.pending_frame,
            f"YENİDEN {self.pending_kind} seq={self.pending_frame.sequence}",
            now,
            always_log=self.pending_retries in (1, self.ACK_MAX_RETRIES),
        )
        return True

    def _send_control(self, desired, now):
        flags = desired.flags
        revision = self.config_revision
        frame = build_control_frame(
            self._next_sequence(),
            desired.command,
            flags=flags,
            target_id=desired.target_id,
            command_x=desired.command_x,
            command_y=desired.command_y,
            config_revision=revision,
            measurement_sequence=desired.measurement_sequence,
            measurement_age_ms=desired.measurement_age_ms,
        )
        fire = 1 if flags & ControlFlag.FIRE_REQUEST else 0
        precision = 1 if flags & ControlFlag.PRECISION_TRACK else 0
        manual_precision = 1 if flags & ControlFlag.MANUAL_PRECISION else 0
        slow_search = 1 if flags & ControlFlag.SEARCH_SLOW else 0
        target = "-" if desired.target_id == INVALID_TARGET_ID else desired.target_id
        measurement_stale = (
            desired.command == CommandCode.TRACK
            and desired.measurement_age_ms > TRACK_MEASUREMENT_MAX_AGE_MS
        )
        semantic = self._describe_control(desired)
        description = (
            f"CONTROL seq={frame.sequence} rev={revision} | {semantic}"
        )
        x_bucket = self._direction_bucket(
            desired.command_x,
            16 if desired.command == CommandCode.TRACK else 0,
        )
        y_bucket = self._direction_bucket(
            desired.command_y,
            16 if desired.command == CommandCode.TRACK else 0,
        )
        signature = (
            f"CONTROL:{desired.command.name}:{fire}:{precision}:{manual_precision}:"
            f"slow={slow_search}:{target}:{x_bucket}:{y_bucket}:"
            f"stale={int(measurement_stale)}"
        )
        self._send(frame, description, now, log_signature=signature)

    @staticmethod
    def _direction_bucket(value, center_threshold=0):
        if value > center_threshold:
            return 1
        if value < -center_threshold:
            return -1
        return 0

    @classmethod
    def _describe_control(cls, desired):
        fire = "AKTİF" if desired.flags & ControlFlag.FIRE_REQUEST else "PASİF"
        if desired.command == CommandCode.HOLD:
            return "BEKLE: motorlar konumu koruyor, ATEŞ=PASİF"
        if desired.command == CommandCode.HOME:
            return "SIFIR BUL: limit switch'lere git, ardından referansa dön"
        if desired.command == CommandCode.PARK:
            return "REFERANSA DÖN: yatay=135°, dikey=21°, ATEŞ=PASİF"
        if desired.command == CommandCode.GOTO_SCAN_REF:
            return "ESKİ TARAMA REFERANSI: sol sınıra git, ATEŞ=PASİF"
        if desired.command == CommandCode.GOTO_STAGE2_REF:
            return (f"AŞAMA-2 REFERANS: yatay={desired.command_x / 100:.2f}°, "
                    f"dikey={desired.command_y / 100:.2f}°, ATEŞ=PASİF")
        if desired.command == CommandCode.SEARCH:
            profile = (
                "ADAY-YAVAŞ"
                if desired.flags & ControlFlag.SEARCH_SLOW
                else "HIZLI"
            )
            return f"OTONOM ARAMA: profil={profile}, ATEŞ=PASİF"
        if desired.command == CommandCode.MANUAL_RATE:
            horizontal = cls._manual_axis_text(desired.command_x, "SAĞ", "SOL")
            vertical = cls._manual_axis_text(desired.command_y, "YUKARI", "AŞAĞI")
            mode = (
                "HASSAS-SABİT"
                if desired.flags & ControlFlag.MANUAL_PRECISION
                else "NORMAL-SABİT"
            )
            return f"MANUEL: yatay={horizontal}, dikey={vertical}, hız={mode}, ATEŞ={fire}"
        if desired.command == CommandCode.TRACK:
            horizontal = cls._track_axis_text(desired.command_x, "SAĞDA", "SOLDA")
            vertical = cls._track_axis_text(desired.command_y, "YUKARIDA", "AŞAĞIDA")
            precision = (
                ", mod=HASSAS (MERKEZ YAKINI)"
                if desired.flags & ControlFlag.PRECISION_TRACK
                else ""
            )
            age_state = (
                " [BAYAT-FREN]"
                if desired.measurement_age_ms > TRACK_MEASUREMENT_MAX_AGE_MS
                else ""
            )
            return (
                f"TAKİP: hedef #{desired.target_id}, yatay={horizontal}, "
                f"dikey={vertical}, ölçüm={desired.measurement_sequence}, "
                f"yaş={desired.measurement_age_ms}ms{age_state}, "
                f"ATEŞ={fire}{precision}"
            )
        return desired.command.name

    @staticmethod
    def _manual_axis_text(value, positive, negative):
        if value == 0:
            return "DUR"
        direction = positive if value > 0 else negative
        return f"{direction} %{round(abs(value) / 10)}"

    # MCU takip ölü bandının çıkış eşiği (640 ölçeğinde px). Log etiketi
    # "MERKEZDE" yalnız gerçekten bu bantta iken yazılır.
    TRACK_CENTER_LOG_PX = 5

    @classmethod
    def _track_axis_text(cls, value, positive, negative):
        if abs(value) <= cls.TRACK_CENTER_LOG_PX:
            return f"MERKEZDE ({value:+d}px)"
        direction = positive if value > 0 else negative
        return f"{direction} ({value:+d}px)"

    def tick(self, desired=None, now=None):
        now = time.monotonic() if now is None else now
        desired = desired or DesiredControl()
        incoming = self._switch_link_if_needed(now)
        for frame in incoming:
            self._process_frame(frame, now)

        self._update_telemetry_health(now)

        if self.mode != LinkMode.SERIAL:
            return self.drain_events()

        if self.session_state == "settling":
            if self.transport.connected_at is not None and now - self.transport.connected_at >= self.SERIAL_SETTLE_SECONDS:
                self.session_state = "config"
            return self.drain_events()

        if self._tick_pending(now):
            return self.drain_events()

        if self.session_state == "config":
            if self.config_index < len(self.zones):
                zone = self.zones[self.config_index]
                frame = self._build_zone_frame(zone)
                description = (
                    f"ZONE_CONFIG seq={frame.sequence} type={zone.zone_type.name} "
                    f"slot={zone.zone_index} enabled={int(zone.enabled)} "
                    f"az={zone.az_min_cdeg / 100:.0f}..{zone.az_max_cdeg / 100:.0f}° "
                    f"el={zone.el_min_cdeg / 100:.0f}..{zone.el_max_cdeg / 100:.0f}° "
                    f"rev={self.config_revision}"
                )
                self._start_pending(frame, "zone", description, now)
            elif self.search_settings is not None and not self._search_done:
                frame = self._build_search_frame()
                settings = self.search_settings
                description = (
                    f"SEARCH_CONFIG seq={frame.sequence} "
                    f"yatay={settings.az_min_deg:g}..{settings.az_max_deg:g}° "
                    f"dikey={settings.el_deg:g}° hızlı={settings.fast_deg_s:g}°/s "
                    f"aday={settings.slow_deg_s:g}°/s rev={self.config_revision}"
                )
                self._start_pending(frame, "search", description, now)
            else:
                frame = build_config_commit_frame(
                    self._next_sequence(),
                    config_revision=self.config_revision,
                )
                self._start_pending(
                    frame,
                    "commit",
                    f"CONFIG_COMMIT seq={frame.sequence} rev={self.config_revision}",
                    now,
                )
            return self.drain_events()

        if self.session_state == "home":
            if not self._telemetry_is_fresh(now):
                # Bayat/eksik durum bilgisiyle HOME'u tekrar tetikleme.
                self._send_control(DesiredControl(CommandCode.HOLD), now)
            elif (
                self._rehome_requested
                and self.telemetry.status == TelemetryStatus.HOMING
            ):
                # İstenen homing fiilen başladı; bundan sonraki PARKED gerçektir.
                self._rehome_requested = False
                self._send_control(DesiredControl(CommandCode.HOLD), now)
            elif not self._rehome_requested and self._park_complete_at(now):
                self.session_state = "active"
                self.events.append(LinkEvent("ready", "Sistem homing ve park işlemini tamamladı; HAZIR."))
                self._send_control(DesiredControl(CommandCode.HOLD), now)
            elif (
                self.telemetry is not None
                and self.telemetry.status
                in (TelemetryStatus.HOMING, TelemetryStatus.PARKING)
            ):
                # HOME'u READY gecisine tasima; yalniz HOLD heartbeat gonder.
                self._send_control(DesiredControl(CommandCode.HOLD), now)
            else:
                self._send_control(
                    DesiredControl(
                        CommandCode.HOME,
                        ControlFlag.AZ_ENABLE | ControlFlag.EL_ENABLE,
                    ),
                    now,
                )
            return self.drain_events()

        if self.session_state == "active":
            if not self._telemetry_is_fresh(now):
                self._send_control(DesiredControl(CommandCode.HOLD), now)
            elif self.park_requested:
                if self._park_complete_at(now):
                    self._send_control(DesiredControl(CommandCode.HOLD), now)
                else:
                    self._send_control(DesiredControl(CommandCode.PARK), now)
            else:
                self._send_control(desired, now)
            return self.drain_events()

        return self.drain_events()

    def drain_events(self):
        events = self.events
        self.events = []
        return events

    def shutdown(self):
        if self.transport.connected:
            try:
                frame = build_control_frame(self._next_sequence(), CommandCode.HOLD)
                raw = frame.encode()
                for _ in range(3):
                    self.transport.write(raw)
            except (ProtocolError, OSError):
                pass
        self.transport.close()
