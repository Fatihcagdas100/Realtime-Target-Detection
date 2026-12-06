"""Thread dönüşümünde değişmemesi gereken dış davranış sözleşmeleri."""

from dataclasses import replace
import unittest

from communication import (
    CommandCode,
    CommunicationManager,
    ControlFlag,
    DesiredControl,
    ZoneDefinition,
    ZoneType,
)
from control import ControlIntent, IntentState
from hardware import GamepadState
from runtime import ControlArbiter, ControlStateSnapshot, VisionSnapshot


def empty_zones():
    return [
        ZoneDefinition(zone_type, index, False, 0, 0, 0, 9000)
        for zone_type in (ZoneType.MOVEMENT_FORBIDDEN, ZoneType.FIRE_FORBIDDEN)
        for index in range(4)
    ]


def control_subject(
    phase,
    *,
    intent=None,
    operating=True,
    vision_fresh=True,
    camera_fresh=True,
    manual_laser=False,
    laser_authorized=True,
    gamepad=None,
    keyboard=(0, 0),
    fire_window=True,
):
    now = 10.0
    gamepad = gamepad or GamepadState()
    arbiter = ControlArbiter()
    arbiter.update_control_state(
        ControlStateSnapshot(
            operating=operating,
            phase=phase,
            keyboard_x=keyboard[0],
            keyboard_y=keyboard[1],
            gamepad_x=round(gamepad.pan * 1000),
            gamepad_y=round(gamepad.tilt * 1000),
            manual_precision=gamepad.precision,
            manual_fire=manual_laser,
            laser_authorized=laser_authorized,
            camera_frame_at=9.9 if camera_fresh else None,
            vision_generation=1,
            created_at=9.9,
            valid_until=10.25,
        )
    )
    arbiter.update_vision(
        VisionSnapshot(
            intent=intent or ControlIntent(),
            generation=1,
            fire_duration_deadline=20.0 if fire_window else 0.0,
            captured_at=9.9 if vision_fresh else 9.0,
            inference_finished_at=9.95,
            published_at=9.96,
            measurement_sequence=27,
        )
    )
    return arbiter, now


class SystemMessageBaselineTests(unittest.TestCase):
    def test_link_session_messages_are_unchanged(self):
        manager = CommunicationManager(probe_serial=False)
        manager.configure(empty_zones(), home_after=True)
        manager.request_park()

        self.assertEqual(
            [(event.kind, event.message, event.is_error) for event in manager.events],
            [
                (
                    "link",
                    "MCU bekleniyor; fiziksel bağlantı kurulmadan komut gönderilmeyecek.",
                    False,
                ),
                ("config", "Yasak alan revizyonu hazırlanıyor: 1", False),
                ("park", "PARK istendi: referans 135° / 21°.", False),
            ],
        )

    def test_control_description_messages_are_unchanged(self):
        controls = [
            DesiredControl(CommandCode.HOLD),
            DesiredControl(CommandCode.HOME),
            DesiredControl(CommandCode.PARK),
            DesiredControl(CommandCode.SEARCH),
            DesiredControl(
                CommandCode.MANUAL_RATE,
                ControlFlag.AZ_ENABLE
                | ControlFlag.EL_ENABLE
                | ControlFlag.FIRE_REQUEST,
                command_x=1000,
                command_y=-1000,
            ),
            DesiredControl(
                CommandCode.TRACK,
                ControlFlag.TARGET_VALID
                | ControlFlag.AZ_ENABLE
                | ControlFlag.EL_ENABLE
                | ControlFlag.PRECISION_TRACK,
                target_id=9,
                command_x=20,
                command_y=-6,
            ),
        ]
        self.assertEqual(
            [CommunicationManager._describe_control(item) for item in controls],
            [
                "BEKLE: motorlar konumu koruyor, ATEŞ=PASİF",
                "SIFIR BUL: limit switch'lere git, ardından referansa dön",
                "REFERANSA DÖN: yatay=135°, dikey=21°, ATEŞ=PASİF",
                "OTONOM ARAMA: profil=HIZLI, ATEŞ=PASİF",
                "MANUEL: yatay=SAĞ %100, dikey=AŞAĞI %100, "
                "hız=NORMAL-SABİT, ATEŞ=AKTİF",
                "TAKİP: hedef #9, yatay=SAĞDA (+20px), "
                "dikey=AŞAĞIDA (-6px), ölçüm=0, yaş=0ms, ATEŞ=PASİF, "
                "mod=HASSAS (MERKEZ YAKINI)",
            ],
        )


class DesiredControlBaselineTests(unittest.TestCase):
    @staticmethod
    def desired(subject):
        arbiter, now = subject
        return arbiter.desired(now)

    def test_fire_window_boundary_contract_is_unchanged(self):
        snapshot = VisionSnapshot(
            fire_duration_deadline=10.0,
            fire_loss_deadline=8.0,
        )
        self.assertTrue(ControlArbiter._fire_window_active(snapshot, 8.0))
        self.assertFalse(ControlArbiter._fire_window_active(snapshot, 8.0001))
        snapshot = VisionSnapshot(fire_duration_deadline=10.0)
        self.assertFalse(ControlArbiter._fire_window_active(snapshot, 10.0))

    def test_inactive_operation_is_hold(self):
        self.assertEqual(
            self.desired(control_subject(1, operating=False)),
            DesiredControl(CommandCode.HOLD),
        )

    def test_manual_gamepad_precision_and_fire_contract(self):
        subject = control_subject(
            1,
            camera_fresh=True,
            manual_laser=True,
            gamepad=GamepadState(
                connected=True,
                pan=1.0,
                tilt=-1.0,
                precision=True,
            ),
        )

        self.assertEqual(
            self.desired(subject),
            DesiredControl(
                CommandCode.MANUAL_RATE,
                ControlFlag.AZ_ENABLE
                | ControlFlag.EL_ENABLE
                | ControlFlag.MANUAL_PRECISION
                | ControlFlag.FIRE_REQUEST,
                command_x=1000,
                command_y=-1000,
            ),
        )

    def test_manual_keyboard_axes_override_gamepad(self):
        subject = control_subject(
            1,
            gamepad=GamepadState(connected=True, pan=1.0, tilt=1.0),
            keyboard=(-1000, 1000),
        )

        desired = self.desired(subject)

        self.assertEqual((desired.command_x, desired.command_y), (-1000, 1000))

    def test_manual_fire_is_removed_when_camera_timestamp_is_stale(self):
        subject = control_subject(
            1,
            camera_fresh=False,
            manual_laser=True,
            gamepad=GamepadState(connected=True, pan=0.4),
        )
        desired = self.desired(subject)
        self.assertEqual(desired.command, CommandCode.MANUAL_RATE)
        self.assertFalse(desired.flags & ControlFlag.FIRE_REQUEST)

    def test_global_laser_guard_blocks_manual_and_autonomous_fire(self):
        manual = control_subject(
            1,
            manual_laser=True,
            laser_authorized=False,
            camera_fresh=True,
        )
        autonomous = control_subject(
            3,
            laser_authorized=False,
            intent=ControlIntent(
                state=IntentState.LOCKED,
                fire_requested=True,
                target_track_id=19,
            ),
        )

        self.assertFalse(
            self.desired(manual).flags & ControlFlag.FIRE_REQUEST
        )
        self.assertFalse(
            self.desired(autonomous).flags & ControlFlag.FIRE_REQUEST
        )
        blocked_autonomous = self.desired(autonomous)
        self.assertEqual(blocked_autonomous.command, CommandCode.TRACK)
        self.assertFalse(
            blocked_autonomous.flags & ControlFlag.FIRE_REQUEST
        )

    def test_global_fire_reenable_cannot_replay_old_firing_snapshot(self):
        arbiter = ControlArbiter()

        def state(authorized, created_at):
            return ControlStateSnapshot(
                operating=True,
                phase=3,
                laser_authorized=authorized,
                vision_generation=1,
                created_at=created_at,
                valid_until=created_at + 1.0,
            )

        firing = VisionSnapshot(
            intent=ControlIntent(
                state=IntentState.TRACK,
                error_x=2,
                fire_requested=True,
                fire_motion_tracking=True,
                target_track_id=8,
            ),
            generation=1,
            fire_duration_deadline=20.0,
            captured_at=10.0,
        )
        arbiter.update_control_state(state(True, 9.9))
        arbiter.update_vision(firing)
        self.assertTrue(arbiter.desired(10.05).flags & ControlFlag.FIRE_REQUEST)

        arbiter.update_control_state(state(False, 10.06))
        self.assertFalse(arbiter.desired(10.06).flags & ControlFlag.FIRE_REQUEST)
        arbiter.update_control_state(state(True, 10.07))
        self.assertFalse(arbiter.desired(10.07).flags & ControlFlag.FIRE_REQUEST)

        arbiter.update_vision(
            VisionSnapshot(
                intent=ControlIntent(
                    state=IntentState.LOCKED,
                    target_track_id=8,
                ),
                generation=1,
                captured_at=10.08,
            )
        )
        fresh_firing = replace(
            firing,
            captured_at=10.09,
            fire_duration_deadline=20.0,
        )
        arbiter.update_vision(fresh_firing)
        self.assertTrue(arbiter.desired(10.10).flags & ControlFlag.FIRE_REQUEST)

    def test_slow_search_profile_reaches_protocol_flag(self):
        subject = control_subject(
            3,
            intent=ControlIntent(
                state=IntentState.SEARCH,
                search_slow=True,
            ),
        )

        desired = self.desired(subject)

        self.assertEqual(desired.command, CommandCode.SEARCH)
        self.assertTrue(desired.flags & ControlFlag.SEARCH_SLOW)

    def test_manual_fire_request_survives_global_guard_cycle(self):
        arbiter = ControlArbiter()

        def update(authorized, now):
            arbiter.update_control_state(
                ControlStateSnapshot(
                    operating=True,
                    phase=1,
                    manual_fire=True,
                    laser_authorized=authorized,
                    camera_frame_at=now,
                    created_at=now,
                    valid_until=now + 0.25,
                )
            )
            return arbiter.desired(now)

        first_allowed = update(True, 10.0)
        blocked = update(False, 10.1)
        allowed_again = update(True, 10.2)
        blocked_again = update(False, 10.3)
        allowed_third = update(True, 10.4)

        self.assertTrue(first_allowed.flags & ControlFlag.FIRE_REQUEST)
        self.assertFalse(blocked.flags & ControlFlag.FIRE_REQUEST)
        self.assertTrue(allowed_again.flags & ControlFlag.FIRE_REQUEST)
        self.assertFalse(blocked_again.flags & ControlFlag.FIRE_REQUEST)
        self.assertTrue(allowed_third.flags & ControlFlag.FIRE_REQUEST)

    def test_ability_6_is_joystick_manual_and_never_fires(self):
        subject = control_subject(
            5,
            vision_fresh=False,
            manual_laser=True,
            laser_authorized=True,
            keyboard=(-1000, -1000),
            gamepad=GamepadState(
                connected=True,
                pan=0.4,
                tilt=0.6,
                precision=True,
            ),
        )

        desired = self.desired(subject)

        self.assertEqual(desired.command, CommandCode.MANUAL_RATE)
        self.assertEqual((desired.command_x, desired.command_y), (400, 600))
        self.assertTrue(desired.flags & ControlFlag.MANUAL_PRECISION)
        self.assertFalse(desired.flags & ControlFlag.FIRE_REQUEST)

    def test_tracking_phase_search_is_hold_and_never_fires(self):
        search = control_subject(
            2,
            intent=ControlIntent(state=IntentState.SEARCH),
        )
        tracking = control_subject(
            2,
            intent=ControlIntent(
                state=IntentState.LOCKED,
                error_x=12,
                error_y=-4,
                fire_requested=True,
                target_track_id=7,
                precision_tracking=True,
            ),
        )

        self.assertEqual(self.desired(search), DesiredControl(CommandCode.HOLD))
        desired = self.desired(tracking)
        self.assertEqual(desired.command, CommandCode.TRACK)
        self.assertFalse(desired.flags & ControlFlag.FIRE_REQUEST)
        self.assertTrue(desired.flags & ControlFlag.PRECISION_TRACK)
        self.assertEqual(desired.measurement_sequence, 27)
        self.assertEqual(desired.measurement_age_ms, 100)

    def test_repeated_control_ticks_keep_measurement_sequence_and_update_age(self):
        arbiter, now = control_subject(
            2,
            intent=ControlIntent(
                state=IntentState.TRACK,
                error_x=20,
                target_track_id=7,
            ),
        )

        first = arbiter.desired(now)
        second = arbiter.desired(now + 0.025)

        self.assertEqual(first.measurement_sequence, second.measurement_sequence)
        self.assertEqual(first.measurement_sequence, 27)
        self.assertEqual(second.measurement_age_ms - first.measurement_age_ms, 25)

    def test_stage_2_search_and_fire_contract(self):
        search = control_subject(
            3,
            intent=ControlIntent(state=IntentState.SEARCH),
        )
        firing = control_subject(
            3,
            intent=ControlIntent(
                state=IntentState.LOCKED,
                error_x=5,
                error_y=-2,
                fire_requested=True,
                target_track_id=11,
            ),
            fire_window=True,
        )

        self.assertEqual(
            self.desired(search),
            DesiredControl(CommandCode.SEARCH, ControlFlag.AZ_ENABLE),
        )
        desired = self.desired(firing)
        self.assertEqual(desired.command, CommandCode.MANUAL_RATE)
        self.assertEqual((desired.command_x, desired.command_y), (0, 0))
        self.assertTrue(desired.flags & ControlFlag.FIRE_REQUEST)

    def test_owner_motion_fire_uses_track_with_level_fire(self):
        firing = control_subject(
            3,
            intent=ControlIntent(
                state=IntentState.TRACK,
                error_x=7,
                error_y=-3,
                fire_requested=True,
                fire_motion_tracking=True,
                target_track_id=11,
            ),
            fire_window=True,
        )

        desired = self.desired(firing)

        self.assertEqual(desired.command, CommandCode.TRACK)
        self.assertEqual((desired.command_x, desired.command_y), (7, -3))
        self.assertTrue(desired.flags & ControlFlag.FIRE_REQUEST)
        self.assertTrue(desired.flags & ControlFlag.TARGET_VALID)

    def test_stale_hanger_intent_repeats_last_fresh_track_measurement(self):
        arbiter = ControlArbiter()
        arbiter.update_control_state(
            ControlStateSnapshot(
                operating=True,
                phase=3,
                laser_authorized=True,
                vision_generation=1,
                created_at=9.9,
                valid_until=10.5,
            )
        )
        arbiter.update_vision(
            VisionSnapshot(
                intent=ControlIntent(
                    state=IntentState.TRACK,
                    error_x=12,
                    error_y=-3,
                    fire_requested=True,
                    fire_motion_tracking=True,
                    target_track_id=8,
                ),
                generation=1,
                measurement_sequence=40,
                fire_duration_deadline=20.0,
                captured_at=10.0,
            )
        )
        fresh = arbiter.desired(10.01)
        arbiter.update_vision(
            VisionSnapshot(
                intent=ControlIntent(
                    state=IntentState.TRACK,
                    error_x=0,
                    error_y=0,
                    fire_requested=True,
                    fire_motion_tracking=True,
                    target_track_id=8,
                    measurement_fresh=False,
                ),
                generation=1,
                measurement_sequence=41,
                fire_duration_deadline=20.0,
                captured_at=10.05,
            )
        )
        stale = arbiter.desired(10.06)

        self.assertEqual(fresh.measurement_sequence, 40)
        self.assertEqual(stale.command, CommandCode.TRACK)
        self.assertEqual(stale.measurement_sequence, 40)
        self.assertEqual((stale.command_x, stale.command_y), (12, -3))
        self.assertEqual(stale.measurement_age_ms, 60)
        # Lazer yetkisi güncel inference'a bağlıdır; bayat hata ateşi kesmez.
        self.assertTrue(stale.flags & ControlFlag.FIRE_REQUEST)

    def test_stale_intent_without_history_is_sent_past_mcu_age_limit(self):
        subject = control_subject(
            3,
            intent=ControlIntent(
                state=IntentState.TRACK,
                error_x=5,
                target_track_id=9,
                measurement_fresh=False,
            ),
        )

        desired = self.desired(subject)

        self.assertEqual(desired.command, CommandCode.TRACK)
        self.assertGreater(desired.measurement_age_ms, 200)

    def test_slow_reacquire_uses_last_track_during_dropout_hold(self):
        arbiter = ControlArbiter(track_dropout_hold_seconds=0.12)
        arbiter.update_control_state(
            ControlStateSnapshot(
                operating=True,
                phase=3,
                laser_authorized=True,
                vision_generation=1,
                created_at=9.9,
                valid_until=10.5,
            )
        )
        arbiter.update_vision(
            VisionSnapshot(
                intent=ControlIntent(
                    state=IntentState.TRACK,
                    error_x=30,
                    target_track_id=7,
                ),
                generation=1,
                measurement_sequence=10,
                captured_at=10.0,
            )
        )
        arbiter.update_vision(
            VisionSnapshot(
                intent=ControlIntent(
                    state=IntentState.SEARCH,
                    search_slow=True,
                ),
                generation=1,
                measurement_sequence=11,
                captured_at=10.10,
            )
        )

        held = arbiter.desired(10.10)

        self.assertEqual(held.command, CommandCode.TRACK)
        self.assertEqual(held.command_x, 30)
        self.assertEqual(held.measurement_sequence, 10)

    def test_brief_detection_dropout_keeps_last_track_without_new_prediction(self):
        arbiter = ControlArbiter(track_dropout_hold_seconds=0.12)
        arbiter.update_control_state(
            ControlStateSnapshot(
                operating=True,
                phase=3,
                laser_authorized=True,
                vision_generation=1,
                created_at=9.9,
                valid_until=10.5,
            )
        )
        tracked = VisionSnapshot(
            intent=ControlIntent(
                state=IntentState.TRACK,
                error_x=40,
                target_track_id=7,
            ),
            generation=1,
            measurement_sequence=10,
            captured_at=10.0,
        )
        arbiter.update_vision(tracked)
        arbiter.update_vision(
            VisionSnapshot(
                intent=ControlIntent(state=IntentState.WAIT, target_track_id=7),
                generation=1,
                measurement_sequence=11,
                captured_at=10.10,
            )
        )

        held = arbiter.desired(10.10)

        self.assertEqual(held.command, CommandCode.TRACK)
        self.assertEqual(held.command_x, 40)
        self.assertEqual(held.measurement_sequence, 10)
        self.assertEqual(held.measurement_age_ms, 100)

        arbiter.update_vision(
            VisionSnapshot(
                intent=ControlIntent(state=IntentState.WAIT, target_track_id=7),
                generation=1,
                measurement_sequence=12,
                captured_at=10.13,
            )
        )
        self.assertEqual(arbiter.desired(10.13), DesiredControl(CommandCode.HOLD))

    def test_dropout_hold_expires_without_requiring_another_snapshot(self):
        arbiter = ControlArbiter(track_dropout_hold_seconds=0.12)
        arbiter.update_control_state(
            ControlStateSnapshot(
                operating=True,
                phase=3,
                laser_authorized=True,
                vision_generation=1,
                created_at=9.9,
                valid_until=10.5,
            )
        )
        arbiter.update_vision(
            VisionSnapshot(
                intent=ControlIntent(
                    state=IntentState.TRACK,
                    error_x=30,
                    target_track_id=7,
                ),
                generation=1,
                measurement_sequence=10,
                captured_at=10.0,
            )
        )
        arbiter.update_vision(
            VisionSnapshot(
                intent=ControlIntent(
                    state=IntentState.SEARCH,
                    search_slow=True,
                ),
                generation=1,
                measurement_sequence=11,
                captured_at=10.10,
            )
        )

        self.assertEqual(arbiter.desired(10.11).command, CommandCode.TRACK)
        transitioned = arbiter.desired(10.12)
        self.assertEqual(transitioned.command, CommandCode.SEARCH)
        self.assertTrue(transitioned.flags & ControlFlag.SEARCH_SLOW)

    def test_stale_vision_forces_hold(self):
        subject = control_subject(
            4,
            vision_fresh=False,
            intent=ControlIntent(
                state=IntentState.LOCKED,
                fire_requested=True,
                target_track_id=12,
            ),
        )

        self.assertEqual(self.desired(subject), DesiredControl(CommandCode.HOLD))

    def test_stale_operator_snapshot_forces_hold(self):
        arbiter = ControlArbiter()
        arbiter.update_control_state(
            ControlStateSnapshot(
                operating=True,
                phase=1,
                gamepad_x=1000,
                created_at=9.0,
                valid_until=9.25,
            )
        )
        self.assertEqual(arbiter.desired(10.0), DesiredControl(CommandCode.HOLD))

    def test_previous_operation_vision_generation_forces_hold(self):
        arbiter = ControlArbiter()
        arbiter.update_control_state(
            ControlStateSnapshot(
                operating=True,
                phase=3,
                vision_generation=2,
                created_at=9.9,
                valid_until=10.25,
            )
        )
        arbiter.update_vision(
            VisionSnapshot(
                intent=ControlIntent(
                    state=IntentState.LOCKED,
                    fire_requested=True,
                    target_track_id=44,
                ),
                generation=1,
                fire_duration_deadline=20.0,
                captured_at=9.9,
            )
        )
        self.assertEqual(arbiter.desired(10.0), DesiredControl(CommandCode.HOLD))

    def test_fire_deadline_closes_without_a_new_vision_snapshot(self):
        arbiter = ControlArbiter()
        arbiter.update_control_state(
            ControlStateSnapshot(
                operating=True,
                phase=3,
                laser_authorized=True,
                vision_generation=3,
                created_at=9.5,
                valid_until=10.5,
            )
        )
        arbiter.update_vision(
            VisionSnapshot(
                intent=ControlIntent(
                    state=IntentState.LOCKED,
                    fire_requested=True,
                    target_track_id=8,
                ),
                generation=3,
                fire_duration_deadline=10.0,
                captured_at=9.8,
            )
        )
        self.assertTrue(arbiter.desired(9.99).flags & ControlFlag.FIRE_REQUEST)
        self.assertEqual(arbiter.desired(10.0), DesiredControl(CommandCode.HOLD))

    def test_autonomous_fire_is_cut_at_track_measurement_age_limit(self):
        arbiter = ControlArbiter()
        arbiter.update_control_state(
            ControlStateSnapshot(
                operating=True,
                phase=3,
                laser_authorized=True,
                vision_generation=4,
                created_at=9.5,
                valid_until=10.5,
            )
        )
        arbiter.update_vision(
            VisionSnapshot(
                intent=ControlIntent(
                    state=IntentState.TRACK,
                    error_x=4,
                    fire_requested=True,
                    fire_motion_tracking=True,
                    target_track_id=8,
                ),
                generation=4,
                fire_duration_deadline=20.0,
                captured_at=10.0,
            )
        )

        fresh = arbiter.desired(10.20)
        stale = arbiter.desired(10.201)

        self.assertTrue(fresh.flags & ControlFlag.FIRE_REQUEST)
        self.assertEqual(stale.command, CommandCode.TRACK)
        self.assertFalse(stale.flags & ControlFlag.FIRE_REQUEST)


if __name__ == "__main__":
    unittest.main()
