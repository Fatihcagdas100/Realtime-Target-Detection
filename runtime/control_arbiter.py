from dataclasses import replace

from app_config import (
    CAMERA_FRAME_TIMEOUT_SECONDS,
    VISION_RESULT_TIMEOUT_SECONDS,
    VISION_TRACK_DROPOUT_HOLD_SECONDS,
)
from communication import (
    CommandCode,
    ControlFlag,
    DesiredControl,
    TRACK_MEASUREMENT_MAX_AGE_MS,
)
from control import IntentState


class ControlArbiter:
    """GUI'den bağımsız, snapshot tabanlı tek kontrol kararı üreticisi."""

    def __init__(self, track_dropout_hold_seconds=VISION_TRACK_DROPOUT_HOLD_SECONDS):
        self._state = None
        self._vision = None
        self._track_dropout_hold_seconds = max(
            0.0, float(track_dropout_hold_seconds)
        )
        self._pending_dropout = None
        self._fire_rearm_blocked = False
        # (generation, target_id, measurement_sequence, captured_at, x, y)
        self._last_track_measurement = None

    def update_control_state(self, snapshot):
        if (
            self._state is not None
            and snapshot.vision_generation != self._state.vision_generation
        ):
            self._pending_dropout = None
        if (
            self._state is not None
            and self._state.laser_authorized
            and not snapshot.laser_authorized
        ):
            self._fire_rearm_blocked = True
        self._state = snapshot
        if (
            not snapshot.laser_authorized
            and self._vision is not None
            and self._vision.intent.fire_requested
        ):
            self._vision = self._without_fire(self._vision)

    def update_vision(self, snapshot):
        if self._state is not None and snapshot.generation < self._state.vision_generation:
            return

        if self._state is not None and not self._state.laser_authorized:
            if snapshot.intent.fire_requested:
                self._fire_rearm_blocked = True
        if self._fire_rearm_blocked:
            if snapshot.intent.fire_requested:
                snapshot = self._without_fire(snapshot)
            else:
                # Vision FSM yetki iptalini gördü; sonraki yeni 200 ms kilit
                # doğrulamasından doğacak FIRE snapshot'ı tekrar geçebilir.
                self._fire_rearm_blocked = False

        previous = self._vision
        dropout_or_slow_reacquire = (
            snapshot.intent.state == IntentState.WAIT
            or (
                snapshot.intent.state == IntentState.SEARCH
                and getattr(snapshot.intent, "search_slow", False)
            )
        )
        brief_tracking_dropout = (
            dropout_or_slow_reacquire
            and previous is not None
            and previous.generation == snapshot.generation
            and previous.intent.state in (IntentState.TRACK, IntentState.LOCKED)
            and not previous.intent.fire_requested
            and snapshot.captured_at >= previous.captured_at
            and snapshot.captured_at - previous.captured_at
            <= self._track_dropout_hold_seconds
        )
        if brief_tracking_dropout:
            # Son gerçek ölçüm snapshot'ını değiştirmemek measurement_age_ms'nin
            # dürüstçe büyümesini sağlar. Yeni tahmin üretilmez; motor yalnız kısa
            # detection boşluğunda önceki sürekli hızını korur. Süre dolunca
            # yeni yavaş SEARCH snapshot'ı kabul edilerek edinim taramasına geçilir.
            self._pending_dropout = snapshot
            return
        self._vision = snapshot
        self._pending_dropout = None

    def desired(self, now):
        self._activate_pending_dropout(now)
        state = self._state
        if (
            state is None
            or not state.is_fresh(now)
            or not (
                state.operating
                or state.calibration_manual
                or state.stage2_ref_preparing
            )
        ):
            return DesiredControl(CommandCode.HOLD)

        if state.stage2_ref_preparing:
            # Operasyon başlamadan SAHA 2. noktasına git; FIRE kapalı.
            return DesiredControl(
                CommandCode.GOTO_STAGE2_REF,
                ControlFlag.AZ_ENABLE | ControlFlag.EL_ENABLE,
                command_x=state.stage2_ref_az_cdeg,
                command_y=state.stage2_ref_el_cdeg,
            )

        if state.operating and state.phase in (3, 4) and state.stage2_returning_to_ref:
            return DesiredControl(
                CommandCode.GOTO_STAGE2_REF,
                ControlFlag.AZ_ENABLE | ControlFlag.EL_ENABLE,
                command_x=state.stage2_ref_az_cdeg,
                command_y=state.stage2_ref_el_cdeg,
            )

        if state.calibration_manual:
            # SAHA ayarında yalnız hareket vardır. Global lazer yetkisi ve
            # gamepad tuslari ne olursa olsun FIRE biti uretilmez.
            keyboard_active = state.keyboard_x != 0 or state.keyboard_y != 0
            flags = ControlFlag.AZ_ENABLE | ControlFlag.EL_ENABLE
            if state.manual_precision:
                flags |= ControlFlag.MANUAL_PRECISION
            return DesiredControl(
                CommandCode.MANUAL_RATE,
                flags,
                command_x=state.keyboard_x if keyboard_active else state.gamepad_x,
                command_y=state.keyboard_y if keyboard_active else state.gamepad_y,
            )

        desired = self._desired_operating(state, now)
        # Yeniden-kurma kilidi yalnız eski otonom VisionSnapshot'ının tekrar
        # ateş üretmesini engeller. Aşama 1 manuel FIRE isteği güncel kontrol
        # durumundan her tikte üretildiği için bu kilide takılmamalıdır.
        fire_authorized = state.laser_authorized and (
            state.phase == 1 or not self._fire_rearm_blocked
        )
        if fire_authorized or not (desired.flags & ControlFlag.FIRE_REQUEST):
            return desired
        # Global FIRE kilidi yalnız lazeri keser; geçerli bbox/owner takibi
        # kesilmez. Böylece yetki tekrar açılsa bile namlu başka hedefe atlamaz.
        return DesiredControl(
            command=desired.command,
            flags=desired.flags & ~ControlFlag.FIRE_REQUEST,
            target_id=desired.target_id,
            command_x=desired.command_x,
            command_y=desired.command_y,
            measurement_sequence=desired.measurement_sequence,
            measurement_age_ms=desired.measurement_age_ms,
        )

    def _desired_operating(self, state, now):
        """Global lazer yetkisinden önce hareket/takip kararını üretir."""

        if state.phase in (1, 5):
            keyboard_active = state.keyboard_x != 0 or state.keyboard_y != 0
            use_keyboard = state.phase == 1 and keyboard_active
            flags = ControlFlag.AZ_ENABLE | ControlFlag.EL_ENABLE
            if state.manual_precision:
                flags |= ControlFlag.MANUAL_PRECISION
            if (
                state.phase == 1
                and state.manual_fire
                and self._camera_fresh(state, now)
            ):
                flags |= ControlFlag.FIRE_REQUEST
            return DesiredControl(
                CommandCode.MANUAL_RATE,
                flags,
                command_x=state.keyboard_x if use_keyboard else state.gamepad_x,
                command_y=state.keyboard_y if use_keyboard else state.gamepad_y,
            )

        vision = self._vision
        if (
            vision is None
            or vision.generation != state.vision_generation
            or not vision.is_fresh(now, VISION_RESULT_TIMEOUT_SECONDS)
        ):
            return DesiredControl(CommandCode.HOLD)

        intent = vision.intent

        # Owner eşleşmesi olmayan güvenli fallback, atış noktasında sıfır hız
        # ister. Eşleşmiş hareketli hedefte fire_motion_tracking=True olduğunda
        # aşağıdaki normal TRACK yolu hata+FIRE paketini üretmeye devam eder.
        if (
            intent.fire_requested
            and state.phase in (3, 4)
            and not getattr(intent, "fire_motion_tracking", False)
        ):
            if (
                not self._fire_window_active(vision, now)
                or not self._fire_measurement_fresh(vision, now)
            ):
                return DesiredControl(CommandCode.HOLD)
            return DesiredControl(
                CommandCode.MANUAL_RATE,
                ControlFlag.AZ_ENABLE
                | ControlFlag.EL_ENABLE
                | ControlFlag.FIRE_REQUEST,
            )

        if intent.state == IntentState.SEARCH:
            if state.phase == 2:
                return DesiredControl(CommandCode.HOLD)
            if state.phase in (3, 4) and (
                now < state.stage2_search_wait_until or state.stage2_waiting_at_ref
            ):
                return DesiredControl(CommandCode.HOLD)
            flags = ControlFlag.AZ_ENABLE
            if getattr(intent, "search_slow", False):
                flags |= ControlFlag.SEARCH_SLOW
            return DesiredControl(
                CommandCode.SEARCH, flags,
                command_x=(state.stage2_search_direction_token if state.phase in (3, 4) else 0),
            )

        if (
            intent.state in (IntentState.TRACK, IntentState.LOCKED)
            and intent.target_track_id is not None
        ):
            flags = (
                ControlFlag.TARGET_VALID
                | ControlFlag.AZ_ENABLE
                | ControlFlag.EL_ENABLE
            )
            if (
                intent.fire_requested
                and state.phase in (3, 4)
                and self._fire_window_active(vision, now)
                and self._fire_measurement_fresh(vision, now)
            ):
                flags |= ControlFlag.FIRE_REQUEST
            if intent.precision_tracking:
                flags |= ControlFlag.PRECISION_TRACK
            target_id = int(intent.target_track_id) & 0xFFFFFFFF
            sequence, measured_at, error_x, error_y = self._track_measurement(
                vision, intent, target_id, now
            )
            return DesiredControl(
                CommandCode.TRACK,
                flags,
                target_id=target_id,
                command_x=error_x,
                command_y=error_y,
                measurement_sequence=sequence,
                measurement_age_ms=min(
                    0xFFFF,
                    max(0, round((now - measured_at) * 1000)),
                ),
            )
        return DesiredControl(CommandCode.HOLD)

    def _track_measurement(self, vision, intent, target_id, now):
        """TRACK paketinin ölçüm alanları; bayat intent yeni ölçüm uydurmaz.

        Taze intent son ölçüm olarak saklanır. Bayat intent (ör. atışta owner
        kaçağı) aynı hedefin son taze ölçümünü aynı sıra numarası ve büyüyen
        yaşla tekrar gönderir: MCU yeni hata işlemez, son hızını korur ve yaş
        sınırında yumuşak frenler. Uygun geçmiş yoksa ölçüm doğrudan bayat
        yaşla gönderilir.
        """

        if getattr(intent, "measurement_fresh", True):
            measurement = (
                vision.generation,
                target_id,
                int(vision.measurement_sequence) & 0xFFFF,
                vision.captured_at,
                int(intent.error_x),
                int(intent.error_y),
            )
            self._last_track_measurement = measurement
            return measurement[2:]
        last = self._last_track_measurement
        if last is not None and last[0] == vision.generation and last[1] == target_id:
            return last[2:]
        return (
            int(vision.measurement_sequence) & 0xFFFF,
            now - (TRACK_MEASUREMENT_MAX_AGE_MS + 1) / 1000.0,
            int(intent.error_x),
            int(intent.error_y),
        )

    @staticmethod
    def _camera_fresh(state, now):
        return (
            state.camera_frame_at is not None
            and now >= state.camera_frame_at
            and now - state.camera_frame_at <= CAMERA_FRAME_TIMEOUT_SECONDS
        )

    @staticmethod
    def _fire_window_active(vision, now):
        return (
            vision.fire_duration_deadline > 0.0
            and now < vision.fire_duration_deadline
            and (
                vision.fire_loss_deadline is None
                or now <= vision.fire_loss_deadline
            )
        )

    @staticmethod
    def _fire_measurement_fresh(vision, now):
        """Inference durursa lazeri MCU'nun TRACK yaş sınırında keser."""

        age_seconds = now - vision.captured_at
        return (
            0.0 <= age_seconds
            <= TRACK_MEASUREMENT_MAX_AGE_MS / 1000.0
        )

    def _activate_pending_dropout(self, now):
        pending = self._pending_dropout
        current = self._vision
        if pending is None:
            return
        if (
            current is None
            or pending.generation != current.generation
            or now >= current.captured_at + self._track_dropout_hold_seconds
        ):
            self._vision = pending
            self._pending_dropout = None

    @staticmethod
    def _without_fire(snapshot):
        return replace(
            snapshot,
            intent=replace(
                snapshot.intent,
                fire_requested=False,
                fire_motion_tracking=False,
            ),
            fire_duration_deadline=0.0,
            fire_loss_deadline=None,
        )
