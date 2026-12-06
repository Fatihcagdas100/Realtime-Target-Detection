"""Aşama 3 mesafe tahmininin saha sınırları ve zamanla davranışı."""

import unittest

from runtime.stage3_distance import Stage3DistanceEstimator


class Stage3DistanceTests(unittest.TestCase):
    FIELD = (105.0, 120.0, 150.0, 165.0)

    def test_side_arms_use_barrel_azimuth_between_measured_endpoints(self):
        estimator = Stage3DistanceEstimator()
        self.assertIsNone(estimator.estimate(self.FIELD, 112.5, 1.0))
        estimator.note_balloon(1.0)
        for azimuth, distance in (
            (105.0, 2.5), (112.5, 9.0), (120.0, 15.5),
            (150.0, 15.5), (157.5, 9.0), (165.0, 2.5),
        ):
            with self.subTest(azimuth=azimuth):
                value, source = estimator.estimate(self.FIELD, azimuth, 1.0)
                self.assertAlmostEqual(value, distance)
                self.assertEqual(source, "açı")
        self.assertIsNone(estimator.estimate(self.FIELD, 170.0, 1.0))

    def test_middle_arm_uses_first_balloon_and_clamps_after_travel(self):
        estimator = Stage3DistanceEstimator()
        estimator.note_balloon(10.0)
        estimator.note_balloon(30.0)
        duration = estimator.MIDDLE_PATH_M / estimator.MIDDLE_SPEED_M_S
        self.assertAlmostEqual(duration, 39.0625)
        self.assertEqual(estimator.estimate(self.FIELD, 135.0, 10.0), (15.0, "zaman"))
        self.assertAlmostEqual(
            estimator.estimate(self.FIELD, 135.0, 10.0 + duration / 2)[0], 8.0
        )
        self.assertEqual(
            estimator.estimate(self.FIELD, 135.0, 10.0 + 2 * duration),
            (1.0, "zaman"),
        )
        estimator.reset()
        self.assertIsNone(estimator.estimate(self.FIELD, 135.0, 100.0))


if __name__ == "__main__":
    unittest.main()
