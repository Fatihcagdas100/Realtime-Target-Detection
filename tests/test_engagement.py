"""Aşama-2/3 imha akışı: doğrudan merkez takibi, merkez alanı bekleme, askılık, doğrulama."""

import math
import unittest

from control import IntentState, PhaseController
from control.point_filter import MovingMedianTrack
from vision.types import Detection

FRAME = (640, 640, 3)  # nişangâh (0.5, 0.5) = (320, 320); 640 ölçeği = piksel
DT = 0.05


def detection(class_id, box, track_id, confidence=0.9):
    x1, y1, x2, y2 = box
    return Detection(
        class_id=class_id,
        class_name="balon" if class_id == 6 else "hedef",
        confidence=confidence,
        box=box,
        center=((x1 + x2) // 2, (y1 + y2) // 2),
        track_id=track_id,
    )


def balloon_at(x, y=320, size=40, track_id=8):
    half = size // 2
    return detection(6, (x - half, y - half, x + half, y + half), track_id)


def owner_at(x, top=180, width=100, height=70, track_id=3, class_id=1):
    half = width // 2
    return detection(class_id, (x - half, top, x + half, top + height), track_id)


class ManualClock:
    def __init__(self):
        self.value = 0.0

    def __call__(self):
        return self.value


class MovingMedianTrackTests(unittest.TestCase):
    def test_single_frame_spike_is_suppressed_by_median(self):
        track = MovingMedianTrack(window=5)
        for index, x in enumerate((320, 321, 334, 320, 319)):
            track.update(balloon_at(x, 320), index * DT)
        self.assertEqual(track.position[0], 320)

    def test_no_prediction_when_measurements_stop(self):
        track = MovingMedianTrack(window=3)
        for index in range(3):
            track.update(balloon_at(300 + 10 * index, 320), index * DT)
        before = track.position
        self.assertFalse(track.update(detection(6, (0, 0, 200, 200), 8), 3 * DT))
        self.assertEqual(track.position, before)

    def test_height_jump_skips_y_until_new_size_persists(self):
        track = MovingMedianTrack(window=3)
        track.update(owner_at(320), 0.0, point=(320, 180))
        glare = owner_at(320, top=180, height=100)
        self.assertTrue(track.update(glare, DT, point=(320, 185)))
        self.assertEqual(track.position, (320.0, 180.0))

    def test_outliers_are_ignored_until_they_persist(self):
        track = MovingMedianTrack()
        track.update(balloon_at(320, 320), 0.0)
        self.assertFalse(track.update(balloon_at(420, 320), DT))
        self.assertFalse(track.update(balloon_at(420, 320), 2 * DT))
        self.assertTrue(track.update(balloon_at(420, 320), 3 * DT))
        self.assertEqual(track.position[0], 420)


class EngagementTests(unittest.TestCase):
    def setUp(self):
        self.clock = ManualClock()

    def make(self, **overrides):
        phase = overrides.pop("phase", 3)
        settings = dict(time_source=self.clock, acquire_required_hits=1)
        settings.update(overrides)
        controller = PhaseController(**settings)
        controller.start(phase)
        return controller

    def step(self, controller, detections, timestamp):
        self.clock.value = timestamp
        return controller.update(detections, FRAME, measurement_time=timestamp)

    def simulate(self, controller, scene, start, end):
        """scene(t) -> detections; [start, end] aralığında DT adımlarla ilerler."""
        decisions = []
        steps = int(round((end - start) / DT))
        for index in range(steps + 1):
            timestamp = round(start + index * DT, 6)
            decisions.append((timestamp, self.step(controller, scene(timestamp), timestamp)))
        return decisions

    def fire_time(self, decisions):
        return next(
            (timestamp for timestamp, item in decisions if item.intent.fire_requested),
            None,
        )

    # --- takip -------------------------------------------------------------

    def test_stage_tracking_uses_raw_center_like_ytnk5(self):
        tracking = self.make(phase=2)
        self.step(tracking, [owner_at(320, top=300, width=40, height=40)], 0.0)
        raw = self.step(tracking, [owner_at(360, top=300, width=40, height=40)], 0.1)
        self.assertEqual(raw.intent.error_x, 40)

        stage = self.make()
        self.step(stage, [balloon_at(320)], 0.0)
        direct = self.step(stage, [balloon_at(360)], 0.1)
        self.assertEqual(direct.intent.error_x, 40)
        self.assertEqual(direct.intent.aim_point, (360, 320))

    def test_engagement_aims_slightly_above_balloon_center(self):
        stage = self.make(engagement_aim_up_fraction=0.2)
        # 40 px balon, merkez (360, 320): nişan 0,2 * 40 = 8 px yukarıda.
        decision = self.step(stage, [balloon_at(360)], 0.0)
        self.assertEqual(decision.intent.aim_point, (360, 312))
        self.assertEqual(decision.intent.target_center, (360, 320))
        self.assertEqual((decision.intent.error_x, decision.intent.error_y), (40, 8))

        # YTNK5 takibi ham merkezde kalır.
        tracking = self.make(phase=2, engagement_aim_up_fraction=0.2)
        raw = self.step(tracking, [owner_at(360, top=300, width=40, height=40)], 0.0)
        self.assertEqual(raw.intent.error_y, 0)

    def test_fire_gate_and_laser_aim_use_raised_point(self):
        controller = self.make(engagement_aim_up_fraction=0.2)
        # 80 px balon: nişan noktası 16 px yukarıda, ateş alanı en fazla 12 px.
        # Balon merkezi nişangâhtayken ateş açılmaz.
        centered = self.simulate(
            controller, lambda t: [owner_at(320, top=150), balloon_at(320, size=80)], 0.0, 0.5
        )
        self.assertIsNone(self.fire_time(centered))

        # Namlu balonu 16 px aşağıda tutunca (nişan noktası nişangâhta) açılır.
        controller = self.make(engagement_aim_up_fraction=0.2)
        raised = lambda t: [owner_at(320, top=166), balloon_at(320, y=336, size=80)]
        decisions = self.simulate(controller, raised, 0.0, 0.5)
        self.assertEqual(self.fire_time(decisions), 0.5)
        firing = decisions[-1][1]
        # Lazer nişanı yükseltilmiş noktadan başlar ve askıya bu ofsetle bağlanır.
        self.assertEqual(firing.intent.aim_point, (320, 320))
        self.assertEqual((firing.intent.error_x, firing.intent.error_y), (0, 0))

    def test_brief_loss_waits_in_place_like_ytnk5_then_searches(self):
        controller = self.make()
        self.simulate(controller, lambda t: [balloon_at(330)], 0.0, 0.05)

        held = self.simulate(controller, lambda t: [], 0.10, 1.05)
        for _timestamp, decision in held:
            self.assertEqual(decision.intent.state, IntentState.WAIT)
            self.assertEqual(decision.intent.target_track_id, 8)
            self.assertFalse(decision.intent.fire_requested)
        events = [item.event for _t, item in held if item.event]
        self.assertEqual(len(events), 1)
        self.assertIn("yerinde bekliyor", events[0])

        slow = self.step(controller, [], 1.10)
        self.assertEqual(slow.intent.state, IntentState.SEARCH)
        self.assertTrue(slow.intent.search_slow)
        fast = self.step(controller, [], 1.65)
        self.assertEqual(fast.intent.state, IntentState.SEARCH)
        self.assertFalse(fast.intent.search_slow)

    def test_balloon_returning_after_brief_loss_keeps_engagement(self):
        controller = self.make()
        self.simulate(controller, lambda t: [balloon_at(330)], 0.0, 0.05)
        self.simulate(controller, lambda t: [], 0.10, 0.30)
        back = self.step(controller, [balloon_at(332)], 0.35)
        self.assertTrue(back.intent.measurement_fresh)
        self.assertEqual(back.intent.target_track_id, 8)
        self.assertEqual(back.selected.track_id, 8)

    # --- ateş kapısı ----------------------------------------------------------

    def test_fire_requires_half_second_dwell_in_center_zone(self):
        controller = self.make()
        decisions = self.simulate(
            controller, lambda t: [owner_at(320), balloon_at(320)], 0.0, 0.6
        )
        self.assertEqual(self.fire_time(decisions), 0.5)
        # YTNK5 ile aynı: merkez yakınında hassas (frenli) profil açık.
        self.assertTrue(decisions[0][1].intent.precision_tracking)

    def test_single_off_center_frame_does_not_restart_dwell(self):
        controller = self.make()

        def scene(timestamp):
            x = 345 if timestamp == 0.25 else 320
            return [owner_at(320), balloon_at(x)]

        decisions = self.simulate(controller, scene, 0.0, 0.7)
        fired = self.fire_time(decisions)
        self.assertIsNotNone(fired)
        self.assertLessEqual(fired, 0.55)

    def test_fire_zone_always_contains_mcu_deadband(self):
        controller = self.make()
        # 20 px balonda 0.25 * 20 = 5 px olurdu; alt sınır 7 px'e çeker.
        self.assertEqual(controller.fire_zone_radius(20, 20, FRAME), 7)
        # MCU ölü bandında (6 px) duran nişan ateş alanında sayılır.
        resting = balloon_at(326, size=20)
        decisions = self.simulate(controller, lambda t: [resting], 0.0, 0.6)
        self.assertIsNotNone(self.fire_time(decisions))

    def test_steady_off_center_balloon_never_fires(self):
        controller = self.make()
        decisions = self.simulate(
            controller, lambda t: [owner_at(335), balloon_at(335)], 0.0, 1.2
        )
        self.assertIsNone(self.fire_time(decisions))
        self.assertEqual(decisions[-1][1].intent.error_x, 15)

    def test_jittering_tracked_target_fires(self):
        controller = self.make()

        def scene(timestamp):
            jitter = round(3 * math.sin(timestamp * 40))
            return [owner_at(320 + jitter), balloon_at(320 + jitter, 320 - jitter)]

        self.assertIsNotNone(self.fire_time(self.simulate(controller, scene, 0.0, 0.8)))

    def test_measurement_gap_restarts_dwell(self):
        controller = self.make()
        scene = lambda t: [owner_at(320), balloon_at(320)]
        self.assertIsNone(self.fire_time(self.simulate(controller, scene, 0.0, 0.30)))
        after_gap = self.simulate(controller, scene, 0.60, 1.20)
        self.assertEqual(self.fire_time(after_gap), 1.1)

    def test_fire_authorization_blocks_and_restarts_dwell(self):
        controller = self.make()
        controller.set_fire_authorized(False)
        scene = lambda t: [owner_at(320), balloon_at(320)]
        self.assertIsNone(self.fire_time(self.simulate(controller, scene, 0.0, 0.55)))
        controller.set_fire_authorized(True)
        self.assertEqual(self.fire_time(self.simulate(controller, scene, 0.60, 1.20)), 1.1)

    def test_invalidated_measurement_restarts_dwell(self):
        controller = self.make()
        scene = lambda t: [owner_at(320), balloon_at(320)]
        self.simulate(controller, scene, 0.0, 0.40)
        controller.invalidate_measurement()
        decisions = self.simulate(controller, scene, 0.45, 1.0)
        self.assertEqual(self.fire_time(decisions), 0.95)

    # --- lazer açıkken askılık -------------------------------------------------

    def fire_with_owner(self, controller, owner=None):
        owner = owner or owner_at(320)
        decisions = self.simulate(controller, lambda t: [owner, balloon_at(320)], 0.0, 0.5)
        self.assertEqual(self.fire_time(decisions), 0.5)
        return decisions[-1][1]

    def test_fire_aim_starts_at_balloon_and_follows_owner_average(self):
        controller = self.make()
        start = self.fire_with_owner(controller)
        self.assertTrue(start.intent.fire_requested)
        self.assertTrue(start.fire_started)
        self.assertEqual(start.intent.target_center, (320, 320))
        self.assertIn("askı: hedef #3 (eşleşme)", start.event)

        # Balon lazer altında görünmez; owner 10 adım boyunca 3 px/adım sağa
        # gider ve durur. Nişan owner'ın ortalamasını izler, durunca oturur.
        def scene(timestamp):
            steps = min(10, round((timestamp - 0.5) / DT))
            return [owner_at(320 + 3 * steps)]

        moving = self.simulate(controller, scene, 0.55, 1.20)
        middle = moving[5][1].intent
        self.assertGreater(middle.target_center[0], 320)
        final = moving[-1][1].intent
        self.assertTrue(final.fire_requested)
        self.assertTrue(final.measurement_fresh)
        self.assertEqual(final.target_center, (350, 320))

    def test_owner_bottom_glare_does_not_move_aim(self):
        controller = self.make()
        self.fire_with_owner(controller)
        glare = self.simulate(
            controller, lambda t: [owner_at(320, top=180, height=100)], 0.55, 1.0
        )
        for _timestamp, decision in glare:
            self.assertTrue(decision.intent.fire_requested)
            self.assertLessEqual(abs(decision.intent.target_center[1] - 320), 1)

    def test_owner_loss_during_fire_is_stale_and_never_hops(self):
        controller = self.make()
        self.fire_with_owner(controller)
        other = self.simulate(
            controller, lambda t: [owner_at(340, track_id=99)], 0.55, 0.80
        )
        for _timestamp, decision in other:
            self.assertTrue(decision.intent.fire_requested)
            self.assertTrue(decision.intent.fire_motion_tracking)
            self.assertFalse(decision.intent.measurement_fresh)
            self.assertEqual(decision.intent.target_center, (320, 320))

    def test_owner_returning_after_loss_reattaches(self):
        controller = self.make()
        self.fire_with_owner(controller)
        self.simulate(controller, lambda t: [], 0.55, 0.70)
        # Medyan tek karede oynamaz; yeni konum 3. karede nişana yansır.
        back = self.simulate(controller, lambda t: [owner_at(330)], 0.75, 0.85)
        self.assertTrue(back[0][1].intent.measurement_fresh)
        self.assertEqual(back[0][1].intent.target_center, (320, 320))
        self.assertEqual(back[-1][1].intent.target_center, (330, 320))

    def test_missing_owner_holds_position(self):
        controller = self.make()
        decisions = self.simulate(controller, lambda t: [balloon_at(320)], 0.0, 0.5)
        start = decisions[-1][1]
        self.assertTrue(start.intent.fire_requested)
        self.assertIn("askı hedefi yok", start.event)
        later = self.step(controller, [], 0.55)
        self.assertTrue(later.intent.fire_requested)
        self.assertFalse(later.intent.measurement_fresh)

    def test_unassociated_balloon_uses_nearest_target_above_as_hanger(self):
        controller = self.make()
        high_owner = owner_at(320, top=100, height=30)  # eşleştirme kapısı dışında
        first = self.step(controller, [high_owner, balloon_at(320)], 0.0)
        self.assertEqual(first.assignments, [])
        decisions = self.simulate(
            controller, lambda t: [high_owner, balloon_at(320)], 0.05, 0.5
        )
        self.assertIn("askı: hedef #3 (yakın hedef)", decisions[-1][1].event)

    def test_idless_pair_uses_zero_rate_fire_fallback(self):
        controller = self.make()
        scene = lambda t: [
            detection(1, (270, 180, 370, 250), None),
            detection(6, (300, 300, 340, 340), None),
        ]
        decisions = self.simulate(controller, scene, 0.0, 0.5)
        fired = decisions[-1][1].intent
        self.assertTrue(fired.fire_requested)
        self.assertFalse(fired.fire_motion_tracking)
        self.assertIsNone(fired.target_track_id)

    # --- lazer geri bildirimi ---------------------------------------------------

    def test_laser_feedback_starts_physical_fire_window(self):
        controller = self.make(require_laser_feedback=True, fire_duration_seconds=0.3)
        self.fire_with_owner(controller)
        controller.set_laser_feedback(True, observed_at=0.55)
        self.clock.value = 0.84
        self.assertTrue(controller.fire_window_active())
        self.clock.value = 0.851
        self.assertFalse(controller.fire_window_active())

    # --- atış sonrası: bekle, sağlamsa 2. atış, kalıntıyı yok say --------------

    def quick(self, **overrides):
        settings = dict(fire_duration_seconds=0.3)
        settings.update(overrides)
        return self.make(**settings)

    def test_lock_flip_on_same_target_does_not_repeat_selection_event(self):
        controller = self.make()
        controller.set_fire_authorized(False)
        # Önce alan dışında seçilir, sonra kilit alanına girip çıkar.
        scene = lambda t: [balloon_at(335 if round(t / DT) % 4 < 2 else 322)]
        decisions = self.simulate(controller, scene, 0.0, 1.0)
        states = {item.intent.state for _t, item in decisions}
        self.assertEqual(states, {IntentState.TRACK, IntentState.LOCKED})
        events = [item.event for _t, item in decisions if item.event]
        self.assertEqual(sum("Hedef seçildi" in item for item in events), 1)
        self.assertEqual(sum("kilit alanında" in item for item in events), 1)

    # --- tur arası referansta bekleme ----------------------------------------

    def test_after_fire_holds_then_intact_balloon_gets_one_more_shot(self):
        controller = self.quick()  # lazer 0,3 sn: 0,5 -> 0,8
        scene = lambda t: [owner_at(320), balloon_at(320)]
        self.fire_with_owner(controller)
        self.simulate(controller, scene, 0.55, 0.75)
        done = self.step(controller, scene(0.80), 0.80)
        self.assertIn("Atış 1/2 tamamlandı", done.event)
        self.assertTrue(done.fire_completed)
        self.assertFalse(done.intent.fire_requested)
        self.assertEqual(done.intent.state, IntentState.WAIT)

        # 0,5 sn yerinde bekleme; aynı balon bu sürede seçilmez.
        hold = self.simulate(controller, scene, 0.85, 1.25)
        for _t, item in hold:
            self.assertEqual(item.intent.state, IntentState.WAIT)
            self.assertIsNone(item.selected)

        # Balon sağlam: yeniden seçilir ve 2. atış yapılır.
        second = self.simulate(controller, scene, 1.30, 1.80)
        self.assertEqual(second[0][1].selected.track_id, 8)
        self.assertEqual(self.fire_time(second), 1.80)
        self.assertIn("Otonom atış 2/2", second[-1][1].event)

        # Hakkı bitti: görüşten çıkıp yeniden görülene kadar seçilmez.
        self.simulate(controller, scene, 1.85, 2.05)
        blocked = self.simulate(controller, scene, 2.10, 3.00)
        self.assertIn("2 atış yapıldı", blocked[0][1].event)
        self.assertTrue(all(item.selected is None for _t, item in blocked))
        self.assertEqual(blocked[-1][1].intent.state, IntentState.SEARCH)

        # Gerçek tarama dönüşü: namlu uzaklaştı (hedef ve balon görüş dışı),
        # sonra geri geldi; hakkı yenilenir.
        self.simulate(controller, lambda t: [], 3.05, 3.50)
        back = self.step(controller, scene(3.55), 3.55)
        self.assertEqual(back.selected.track_id, 8)
        returned = self.simulate(controller, scene, 3.60, 4.10)
        fired = next(item for _t, item in returned if item.intent.fire_requested)
        self.assertIn("Otonom atış 1/2", fired.event)

    def test_missing_laser_feedback_still_counts_as_an_attempt(self):
        controller = self.make(
            require_laser_feedback=True, laser_feedback_timeout_seconds=0.10
        )
        scene = lambda t: [owner_at(320), balloon_at(320)]
        self.fire_with_owner(controller)
        aborted = self.step(controller, scene(0.60), 0.60)
        self.assertFalse(aborted.intent.fire_requested)
        self.assertIn("LASER_ON", aborted.event)
        self.assertIn("(1/2)", aborted.event)
        second = self.simulate(controller, scene, 0.65, 1.80)
        self.assertIsNotNone(self.fire_time(second))
        released = next(
            item for _t, item in second if item.event and "(2/2)" in item.event
        )
        self.assertIn("2 atış yapıldı", released.event)
        self.assertIsNone(second[-1][1].selected)

    def test_lost_id_does_not_hop_to_neighbor_balloon(self):
        controller = self.make()
        self.simulate(controller, lambda t: [balloon_at(320)], 0.0, 0.10)
        # Kimlik kopar; 70 px (640 ölçeği) ötede komşu balon görünür.
        neighbor = self.step(controller, [balloon_at(390, track_id=40)], 0.15)
        self.assertEqual(neighbor.intent.state, IntentState.WAIT)
        self.assertIsNone(neighbor.selected)
        # Aynı balona yakın yeni kimlik ise devralınır.
        renamed = self.step(controller, [balloon_at(326, track_id=41)], 0.20)
        self.assertEqual(renamed.selected.track_id, 41)
        self.assertEqual(renamed.intent.target_track_id, 8)

    def test_idless_first_detection_adopts_track_id_when_it_arrives(self):
        controller = self.make()
        idless = detection(6, (390, 300, 430, 340), None)
        first = self.step(controller, [idless], 0.0)
        self.assertIsNone(first.intent.target_track_id)
        # Tracker bir sonraki karede aynı balona kimlik verir.
        tracked = self.step(controller, [balloon_at(412, track_id=17)], 0.05)
        self.assertEqual(tracked.intent.target_track_id, 17)
        self.assertIn(tracked.intent.state, (IntentState.TRACK, IntentState.LOCKED))

    def test_stage_3_fire_ignores_friendly_pair(self):
        controller = self.make(phase=4)
        friendly = owner_at(120, class_id=4, track_id=1)
        friendly_balloon = balloon_at(120, track_id=2)
        scene = lambda t: [friendly, friendly_balloon, owner_at(320), balloon_at(320)]
        decisions = self.simulate(controller, scene, 0.0, 0.5)
        self.assertEqual(self.fire_time(decisions), 0.5)
        self.assertEqual(decisions[0][1].selected.track_id, 8)

    def test_stage_3_keeps_retrying_same_visible_hostile_balloon(self):
        controller = self.quick(phase=4)
        scene = lambda t: [owner_at(320), balloon_at(320)]
        decisions = self.simulate(controller, scene, 0.0, 4.5)
        starts = [item for _time, item in decisions if item.fire_started]
        self.assertGreaterEqual(len(starts), 3)
        self.assertIn("Otonom atış 3 başladı", starts[2].event)
        self.assertFalse(controller._rescan_blocks)


if __name__ == "__main__":
    unittest.main()
