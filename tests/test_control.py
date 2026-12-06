import unittest

import numpy as np

from control import (
    AngularZoneSelection,
    DigitalZoom,
    IntentState,
    PhaseController,
)
from control.association import associate_balloons_to_targets
from control.zones import snap_selectable_angle, zone_definitions_for_selection
from communication import ZoneDefinition, ZoneType
from vision.renderer import FrameRenderer
from vision.types import Detection


def detection(class_id, box, track_id, confidence=0.9):
    x1, y1, x2, y2 = box
    names = {
        0: "kirmizi_balistik_fuze",
        1: "kirmizi_f16",
        2: "kirmizi_iha",
        3: "kirmizi_helikopter",
        4: "camgobegi_helikopter",
        5: "camgobegi_f16",
        6: "kirmizi_balon",
    }
    return Detection(
        class_id=class_id,
        class_name=names[class_id],
        confidence=confidence,
        box=box,
        center=((x1 + x2) // 2, (y1 + y2) // 2),
        track_id=track_id,
    )


class ManualClock:
    def __init__(self):
        self.value = 0.0

    def __call__(self):
        return self.value


class AssociationTests(unittest.TestCase):
    def test_balloon_is_assigned_only_to_nearest_target_above(self):
        friendly = detection(4, (100, 40, 220, 120), 1)
        hostile = detection(3, (300, 60, 420, 140), 2)
        balloon = detection(6, (325, 190, 375, 240), 3)
        below_target = detection(1, (320, 260, 400, 330), 4)

        assignments = associate_balloons_to_targets(
            [friendly, hostile, balloon, below_target]
        )

        self.assertEqual(len(assignments), 1)
        self.assertEqual(assignments[0].owner.track_id, hostile.track_id)
        self.assertFalse(assignments[0].is_friendly)

    def test_one_target_can_never_receive_two_balloons(self):
        target = detection(3, (280, 80, 380, 160), 10)
        balloon_a = detection(6, (295, 210, 335, 250), 20)
        balloon_b = detection(6, (335, 210, 375, 250), 21)

        assignments = associate_balloons_to_targets(
            [target, balloon_a, balloon_b]
        )

        self.assertEqual(len(assignments), 1)
        self.assertEqual(assignments[0].owner.track_id, target.track_id)

    def test_global_matching_beats_per_balloon_greedy_choice(self):
        target_a = detection(3, (50, 60, 150, 140), 1)
        target_b = detection(4, (150, 60, 250, 140), 2)
        balloon_first = detection(6, (110, 190, 150, 230), 10)
        balloon_second = detection(6, (90, 190, 130, 230), 11)

        assignments = associate_balloons_to_targets(
            [balloon_second, target_b, balloon_first, target_a]
        )
        mapping = {
            item.balloon.track_id: item.owner.track_id for item in assignments
        }

        self.assertEqual(mapping, {10: 2, 11: 1})
        self.assertEqual(len(set(mapping.values())), len(mapping))

    def test_weak_geometric_edge_is_left_unassigned(self):
        target = detection(3, (80, 60, 120, 140), 1)
        weak_balloon = detection(6, (160, 190, 200, 230), 10)

        self.assertEqual(
            associate_balloons_to_targets([target, weak_balloon]),
            [],
        )

    def test_matching_is_independent_of_detection_input_order(self):
        target_a = detection(3, (50, 60, 150, 140), 1)
        target_b = detection(4, (150, 60, 250, 140), 2)
        balloon_a = detection(6, (110, 190, 150, 230), 10)
        balloon_b = detection(6, (90, 190, 130, 230), 11)
        forward = associate_balloons_to_targets(
            [target_a, target_b, balloon_a, balloon_b]
        )
        reverse = associate_balloons_to_targets(
            [balloon_b, balloon_a, target_b, target_a]
        )

        def ids(items):
            return [
                (item.balloon.track_id, item.owner.track_id) for item in items
            ]

        self.assertEqual(ids(forward), ids(reverse))

    def test_noisy_candidate_storm_fails_closed_instead_of_running_exponential_dp(self):
        targets = [
            detection(3, (20 + i * 40, 60, 55 + i * 40, 130), i)
            for i in range(9)
        ]
        balloons = [
            detection(6, (20 + i * 40, 180, 55 + i * 40, 220), 100 + i)
            for i in range(9)
        ]

        self.assertEqual(
            associate_balloons_to_targets(targets + balloons),
            [],
        )


class PhaseControllerTests(unittest.TestCase):
    FRAME_SHAPE = (640, 640, 3)

    def setUp(self):
        self.clock = ManualClock()
        # Bu sınıftaki eski odaklı testler doğrudan TRACK davranışını sınar.
        # Üretim varsayılanı olan 2/3 yavaş edinim ayrı testlerde doğrulanır.
        self.controller = PhaseController(
            time_source=self.clock,
            acquire_required_hits=1,
            max_lock_sample_gap=0.50,
        )

    def test_stage_2_timeout_returns_to_search(self):
        balloon = detection(6, (200, 200, 240, 240), 5)
        self.controller.start(3)
        self.controller.update([balloon], self.FRAME_SHAPE)

        self.clock.value = 15.1
        decision = self.controller.update([balloon], self.FRAME_SHAPE)

        self.assertEqual(decision.intent.state, IntentState.SEARCH)
        self.assertFalse(decision.intent.search_slow)
        self.assertIn("zaman aşımı", decision.event)

        self.clock.value = 15.61
        retried = self.controller.update([balloon], self.FRAME_SHAPE)
        self.assertEqual(retried.selected.track_id, balloon.track_id)

    def test_stage_3_never_selects_friendly_balloon(self):
        friendly = detection(4, (80, 80, 180, 150), 1)
        friendly_balloon = detection(6, (105, 190, 145, 230), 2)
        hostile = detection(3, (400, 80, 500, 150), 3)
        hostile_balloon = detection(6, (425, 190, 465, 230), 4)
        self.controller.start(4)

        decision = self.controller.update(
            [friendly, friendly_balloon, hostile, hostile_balloon],
            self.FRAME_SHAPE,
        )

        self.assertEqual(decision.selected.track_id, hostile_balloon.track_id)
        self.assertEqual(len(decision.assignments), 2)

    def test_ability_6_only_classifies_and_associates(self):
        friendly = detection(4, (80, 80, 180, 150), 1)
        friendly_balloon = detection(6, (105, 190, 145, 230), 2)
        hostile = detection(3, (400, 80, 500, 150), 3)
        hostile_balloon = detection(6, (425, 190, 465, 230), 4)
        self.controller.start(5)

        decision = self.controller.update(
            [friendly, friendly_balloon, hostile, hostile_balloon],
            self.FRAME_SHAPE,
        )

        self.assertEqual(decision.intent.state, IntentState.IDLE)
        self.assertFalse(decision.intent.fire_requested)
        self.assertIsNone(decision.selected)
        self.assertEqual(len(decision.assignments), 2)

    def test_autonomous_control_uses_selected_box_center(self):
        balloon = detection(6, (380, 260, 420, 300), 12)
        self.controller.start(3)

        stage_2 = self.controller.update([balloon], self.FRAME_SHAPE)

        self.assertEqual(stage_2.intent.target_center, (400, 280))
        self.assertEqual((stage_2.intent.error_x, stage_2.intent.error_y), (80, 40))

        target = detection(3, (380, 260, 420, 300), 5)
        self.controller.start(2)
        tracking = self.controller.update([target], self.FRAME_SHAPE)

        self.assertEqual(tracking.intent.target_center, (400, 280))
        self.assertEqual((tracking.intent.error_x, tracking.intent.error_y), (80, 40))

    def test_nearby_new_id_is_reacquired_without_search(self):
        original = detection(6, (280, 280, 320, 320), 7)
        reacquired = detection(6, (288, 282, 328, 322), 19)
        self.controller.start(3)
        self.controller.update([original], self.FRAME_SHAPE)

        decision = self.controller.update([reacquired], self.FRAME_SHAPE)

        self.assertEqual(decision.selected.track_id, 19)
        self.assertEqual(self.controller.active_target_key, 19)
        self.assertEqual(decision.intent.target_track_id, 7)
        self.assertNotEqual(decision.intent.state, IntentState.SEARCH)

    def test_tracking_latches_lowest_initial_id_and_does_not_switch(self):
        id_9 = detection(3, (200, 200, 260, 260), 9)
        id_2 = detection(1, (400, 200, 460, 260), 2)
        self.controller.start(2)

        first = self.controller.update([id_9, id_2], self.FRAME_SHAPE)
        missing = self.controller.update([id_9], self.FRAME_SHAPE)

        self.assertEqual(first.selected.track_id, 2)
        self.assertEqual(missing.intent.state, IntentState.WAIT)
        self.assertIsNone(missing.selected)

    def test_runtime_reticle_is_used_for_tracking_error(self):
        target = detection(3, (380, 260, 420, 300), 5)
        self.controller.set_reticle_normalized((0.60, 0.40))
        self.controller.start(2)

        decision = self.controller.update([target], self.FRAME_SHAPE)

        self.assertEqual((decision.intent.error_x, decision.intent.error_y), (16, -24))

    def test_bbox_edge_does_not_request_precision_tracking(self):
        large_target = detection(3, (300, 250, 500, 450), 11)
        self.controller.start(2)

        decision = self.controller.update([large_target], self.FRAME_SHAPE)

        self.assertFalse(decision.intent.precision_tracking)
        self.assertEqual(decision.intent.state, IntentState.TRACK)

    def test_target_center_near_crosshair_requests_precision_tracking(self):
        near_center = detection(3, (306, 300, 346, 340), 11)
        self.controller.start(2)

        decision = self.controller.update([near_center], self.FRAME_SHAPE)

        self.assertTrue(decision.intent.precision_tracking)

    def test_fire_lock_hysteresis_does_not_zero_centering_command(self):
        centered = detection(3, (304, 300, 344, 340), 11)
        jittered = detection(3, (308, 300, 348, 340), 11)
        moved = detection(3, (312, 300, 352, 340), 11)
        self.controller.start(2)

        locked = self.controller.update([centered], self.FRAME_SHAPE)
        self.clock.value = 0.1
        held = self.controller.update([jittered], self.FRAME_SHAPE)
        self.clock.value = 0.2
        released = self.controller.update([moved], self.FRAME_SHAPE)

        self.assertEqual(locked.intent.state, IntentState.LOCKED)
        self.assertEqual((locked.intent.error_x, locked.intent.error_y), (4, 0))
        self.assertEqual(held.intent.state, IntentState.LOCKED)
        self.assertGreater(held.intent.error_x, 0)
        self.assertEqual(released.intent.state, IntentState.TRACK)

    def test_production_acquisition_slows_on_first_hit_then_confirms(self):
        controller = PhaseController(time_source=self.clock)
        balloon = detection(6, (380, 280, 420, 320), 8)
        controller.start(3)

        first = controller.update([balloon], self.FRAME_SHAPE)
        self.assertEqual(first.intent.state, IntentState.SEARCH)
        self.assertTrue(first.intent.search_slow)
        self.assertIsNone(first.selected)

        self.clock.value = 0.04
        confirmed = controller.update([balloon], self.FRAME_SHAPE)
        self.assertEqual(confirmed.intent.state, IntentState.TRACK)
        self.assertEqual(confirmed.selected.track_id, balloon.track_id)

    def test_acquisition_accepts_two_of_three_samples(self):
        controller = PhaseController(time_source=self.clock)
        balloon = detection(6, (380, 280, 420, 320), 8)
        controller.start(3)
        controller.update([balloon], self.FRAME_SHAPE)

        self.clock.value = 0.03
        missed = controller.update([], self.FRAME_SHAPE)
        self.assertTrue(missed.intent.search_slow)
        self.clock.value = 0.06
        confirmed = controller.update([balloon], self.FRAME_SHAPE)

        self.assertEqual(confirmed.intent.state, IntentState.TRACK)
        self.assertEqual(confirmed.selected.track_id, balloon.track_id)

    def test_stage_2_candidate_storm_does_not_select_or_fire(self):
        balloons = [
            detection(6, (20 + i * 40, 280, 55 + i * 40, 320), 100 + i)
            for i in range(9)
        ]
        self.controller.start(3)

        decision = self.controller.update(balloons, self.FRAME_SHAPE)

        self.assertEqual(decision.intent.state, IntentState.SEARCH)
        self.assertIsNone(decision.selected)
        self.assertFalse(decision.intent.fire_requested)
        self.assertEqual(decision.assignments, [])

    def test_unconfirmed_glimpse_returns_to_fast_search_after_grace(self):
        controller = PhaseController(time_source=self.clock)
        balloon = detection(6, (380, 280, 420, 320), 8)
        controller.start(3)
        first = controller.update([balloon], self.FRAME_SHAPE)
        self.assertTrue(first.intent.search_slow)

        self.clock.value = 0.56
        fast = controller.update([], self.FRAME_SHAPE)

        self.assertEqual(fast.intent.state, IntentState.SEARCH)
        self.assertFalse(fast.intent.search_slow)

    def test_stage_3_owner_dropout_before_fire_keeps_balloon_candidate_briefly(self):
        hostile = detection(3, (270, 120, 370, 190), 3)
        balloon = detection(6, (380, 280, 420, 320), 4)
        self.controller.start(4)
        first = self.controller.update(
            [hostile, balloon], self.FRAME_SHAPE
        )
        self.assertEqual(first.selected.track_id, balloon.track_id)

        self.clock.value = 0.10
        owner_missed = self.controller.update([balloon], self.FRAME_SHAPE)

        self.assertEqual(owner_missed.selected.track_id, balloon.track_id)
        self.assertNotEqual(owner_missed.intent.state, IntentState.SEARCH)
        self.assertEqual(len(owner_missed.assignments), 1)

    def test_zoom_keeps_original_frame_shape_and_reticle_anchor(self):
        frame = np.zeros((100, 200, 3), dtype=np.uint8)
        frame[70:74, 48:52] = 255
        zoom = DigitalZoom(levels=(1.0, 2.0), anchor_normalized=(0.25, 0.72))
        zoom.zoom_in()

        output = zoom.apply(frame)

        self.assertEqual(output.shape, frame.shape)
        self.assertGreater(output[72, 50].mean(), 200)
        self.assertIsNone(zoom.zoom_in_button)
        self.assertIsNone(zoom.zoom_out_button)

    def test_runtime_anchor_update_is_used(self):
        zoom = DigitalZoom(levels=(1.0, 2.0))
        zoom.set_anchor_normalized((0.25, 0.75))
        self.assertEqual(zoom.anchor_normalized, (0.25, 0.75))


class ZoneSelectionTests(unittest.TestCase):
    def test_direct_interval_does_not_cross_forward_corridor(self):
        self.assertEqual(AngularZoneSelection(20, 80).intervals(), [(20, 80)])

    def test_100_to_200_keeps_forward_open_via_rear(self):
        selection = AngularZoneSelection(100, 200)
        self.assertEqual(selection.intervals(), [(0, 100), (200, 270)])

    def test_explicit_rear_selection_uses_two_protocol_slots(self):
        definitions = zone_definitions_for_selection(
            AngularZoneSelection(50, 240, True),
            ZoneType.MOVEMENT_FORBIDDEN,
            ZoneDefinition,
        )
        enabled = [definition for definition in definitions if definition.enabled]
        self.assertEqual(
            [(item.az_min_cdeg, item.az_max_cdeg) for item in enabled],
            [(0, 5000), (24000, 27000)],
        )
        self.assertEqual(len(definitions), 4)

    def test_protected_angles_snap_outside_133_to_137(self):
        self.assertEqual(snap_selectable_angle(133), 132)
        self.assertEqual(snap_selectable_angle(137), 138)


class RendererLabelTests(unittest.TestCase):
    def test_tracking_id_is_appended_to_label(self):
        tracked = detection(3, (10, 20, 50, 70), 42)
        untracked = detection(3, (10, 20, 50, 70), None)

        self.assertEqual(FrameRenderer._label_with_id("DÜŞMAN", tracked), "DÜŞMAN #42")
        self.assertEqual(FrameRenderer._label_with_id("DÜŞMAN", untracked), "DÜŞMAN")

    def test_ability_6_draws_prominent_boxes_and_relationships(self):
        friendly = detection(4, (80, 80, 180, 150), 1)
        friendly_balloon = detection(6, (105, 190, 145, 230), 2)
        hostile = detection(3, (400, 80, 500, 150), 3)
        hostile_balloon = detection(6, (425, 190, 465, 230), 4)
        unassigned = detection(6, (260, 260, 300, 300), 5)
        detections = [
            friendly,
            friendly_balloon,
            hostile,
            hostile_balloon,
            unassigned,
        ]
        controller = PhaseController()
        controller.start(5)
        decision = controller.update(detections, (640, 640, 3))
        frame = np.zeros((640, 640, 3), dtype=np.uint8)

        output = FrameRenderer().render(frame, detections, 5, decision)

        self.assertGreater(output[80, 80].sum(), 0)
        self.assertGreater(output[170, 128].sum(), 0)
        self.assertGreater(output[260, 260].sum(), 0)
        self.assertGreater(np.count_nonzero(output), 1500)

    def test_stage_3_draws_unassigned_balloon_without_making_it_a_target(self):
        friendly = detection(4, (80, 80, 180, 150), 1)
        friendly_balloon = detection(6, (105, 190, 145, 230), 2)
        hostile = detection(3, (400, 80, 500, 150), 3)
        hostile_balloon = detection(6, (425, 190, 465, 230), 4)
        unassigned = detection(6, (590, 260, 630, 300), 5)
        detections = [
            friendly,
            friendly_balloon,
            hostile,
            hostile_balloon,
            unassigned,
        ]
        controller = PhaseController()
        controller.start(4)
        decision = controller.update(detections, (640, 640, 3))
        frame = np.zeros((640, 640, 3), dtype=np.uint8)

        output = FrameRenderer().render(frame, detections, 4, decision)

        self.assertGreater(output[260, 590].sum(), 0)
        self.assertNotEqual(decision.selected, unassigned)
        self.assertNotIn(
            unassigned,
            [assignment.balloon for assignment in decision.assignments],
        )

    def test_stage_3_marks_selected_balloon_as_destruction_target_with_id(self):
        hostile = detection(3, (400, 80, 500, 150), 3)
        hostile_balloon = detection(6, (425, 190, 465, 230), 4)
        detections = [hostile, hostile_balloon]
        controller = PhaseController()
        controller.start(4)
        controller.update(detections, (640, 640, 3))
        decision = controller.update(detections, (640, 640, 3))
        frame = np.zeros((640, 640, 3), dtype=np.uint8)
        rendered_labels = []
        renderer = FrameRenderer()
        renderer._draw_unicode_labels = (
            lambda _frame, labels: rendered_labels.extend(labels)
        )

        renderer.render(frame, detections, 4, decision)

        target_label = next(
            item for item in rendered_labels if item[0] == "İMHA HEDEFİ ID:4"
        )
        self.assertEqual(target_label[2], FrameRenderer.ENEMY_COLOR)
        self.assertTrue(target_label[3])

    def test_renderer_label_cache_is_bounded(self):
        renderer = FrameRenderer()
        for index in range(renderer._label_cache_limit + 20):
            renderer._label_sprite(f"HEDEF #{index}", renderer.ENEMY_COLOR, False)

        self.assertEqual(len(renderer._label_cache), renderer._label_cache_limit)


if __name__ == "__main__":
    unittest.main()
