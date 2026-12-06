import unittest

from runtime.stage2_sweep import Stage2Sweep


class Stage2SweepTests(unittest.TestCase):
    def make(self, *, rearm_after_target_loss=False):
        sweep = Stage2Sweep()
        sweep.begin(
            (105.0, 120.0, 150.0, 165.0), 13.0,
            rearm_after_target_loss=rearm_after_target_loss,
        )
        return sweep

    def test_first_search_requests_right_and_empty_round_trip_returns(self):
        sweep = self.make()
        self.assertGreater(sweep.direction_token, 0)
        for az in (135.0, 155.0, 164.5, 165.0, 164.6, 130.0, 106.0, 105.0):
            self.assertFalse(sweep.observe_search_azimuth(az))
        self.assertTrue(sweep.observe_search_azimuth(105.3))
        self.assertTrue(sweep.returning)
        sweep.reached_reference()
        self.assertTrue(sweep.waiting_at_reference)
        self.assertEqual(sweep.direction_token, 0)
        sweep.observe_balloon(True, 20.0)
        self.assertFalse(sweep.waiting_at_reference)

    def test_seen_balloon_disables_empty_sweep_return(self):
        sweep = self.make()
        sweep.observe_balloon(True, 1.0)
        sweep.observe_balloon(False, 2.0)
        sweep.observe_balloon(False, 3.0)
        self.assertTrue(sweep.target_seen)
        for az in (165.0, 164.0, 105.0, 106.0):
            self.assertFalse(sweep.observe_search_azimuth(az))
        self.assertFalse(sweep.returning)

    def test_stage3_rearms_empty_sweep_after_hostile_disappears(self):
        sweep = self.make(rearm_after_target_loss=True)
        sweep.observe_balloon(True, 1.0)
        sweep.observe_balloon(False, 2.0)  # Mavi hedefe bağlı balon hedef sayılmaz.
        self.assertTrue(sweep.target_seen)
        sweep.observe_balloon(False, 2.5)
        self.assertFalse(sweep.target_seen)
        for az in (135.0, 164.5, 165.0, 164.6, 130.0, 106.0, 105.0):
            self.assertFalse(sweep.observe_search_azimuth(az))
        self.assertTrue(sweep.observe_search_azimuth(105.3))
        self.assertTrue(sweep.returning)

    def test_stage3_brief_hostile_loss_does_not_rearm(self):
        sweep = self.make(rearm_after_target_loss=True)
        sweep.observe_balloon(True, 1.0)
        sweep.observe_balloon(False, 2.0)
        sweep.observe_balloon(True, 2.3)
        sweep.observe_balloon(False, 2.6)
        self.assertTrue(sweep.target_seen)
        self.assertFalse(sweep.observe_search_azimuth(165.0))

    def test_stage3_post_shot_reverse_can_sweep_left_then_right(self):
        sweep = self.make(rearm_after_target_loss=True)
        sweep.observe_balloon(True, 1.0)
        sweep.start_shot(160.0)
        sweep.mark_laser_on()
        sweep.finish_shot(2.0)
        self.assertIsNone(sweep.observe_balloon(False, 2.0))
        self.assertEqual(sweep.observe_balloon(False, 2.5), -1)
        self.assertFalse(sweep.target_seen)
        for az in (155.0, 130.0, 106.0, 105.0, 105.3, 130.0, 164.5, 165.0):
            self.assertFalse(sweep.observe_search_azimuth(az))
        self.assertTrue(sweep.observe_search_azimuth(164.6))
        self.assertTrue(sweep.returning)

    def test_left_and_right_shot_loss_reverses_after_half_second(self):
        sweep = self.make()
        sweep.start_shot(110.0)
        sweep.mark_laser_on()
        sweep.finish_shot(10.0)
        self.assertIsNone(sweep.observe_balloon(False, 10.0))
        self.assertIsNone(sweep.observe_balloon(False, 10.49))
        self.assertEqual(sweep.observe_balloon(False, 10.5), +1)
        self.assertGreater(sweep.direction_token, 0)

        sweep.start_shot(160.0)
        sweep.mark_laser_on()
        sweep.finish_shot(20.0)
        sweep.observe_balloon(False, 20.0)
        self.assertEqual(sweep.observe_balloon(False, 20.5), -1)
        self.assertLess(sweep.direction_token, 0)

    def test_reappearing_balloon_and_no_laser_cancel_reverse(self):
        sweep = self.make()
        sweep.start_shot(160.0)
        sweep.mark_laser_on()
        sweep.finish_shot(1.0)
        sweep.observe_balloon(False, 1.0)
        sweep.observe_balloon(True, 1.2)
        self.assertIsNone(sweep.observe_balloon(False, 2.0))
        sweep.start_shot(110.0)
        sweep.finish_shot(3.0)
        sweep.observe_balloon(False, 3.0)
        self.assertIsNone(sweep.observe_balloon(False, 4.0))


if __name__ == "__main__":
    unittest.main()
