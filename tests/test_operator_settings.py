import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from app_config import RETICLE_X_NORMALIZED, RETICLE_Y_NORMALIZED
from operator_settings import (load_reticle_normalized, save_reticle_normalized,
                               load_search_settings, save_search_settings)
from operator_settings import (load_stage2_wait_seconds, save_stage2_wait_seconds,
                               load_stage2_field, save_stage2_field)
from communication import SearchSettings


class OperatorSettingsTests(unittest.TestCase):
    def test_reticle_round_trip(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            save_reticle_normalized((0.42, 0.68), path)
            self.assertEqual(load_reticle_normalized(path), (0.42, 0.68))
            self.assertEqual(
                json.loads(path.read_text(encoding="utf-8"))["reticle_normalized"],
                [0.42, 0.68],
            )

    def test_stage2_start_uses_second_field_azimuth_and_scan_elevation(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            path.write_text('{"stage2_reference": [114.74, 35.01]}', encoding="utf-8")
            points = (105.0, 122.25, 150.0, 165.0)
            scan = SearchSettings(el_deg=44.5)
            save_stage2_field(points, scan, path)
            self.assertEqual((load_stage2_field(path)[1], load_search_settings(path).el_deg),
                             (122.25, 44.5))
            self.assertNotIn("stage2_reference", json.loads(path.read_text(encoding="utf-8")))

    def test_stage2_wait_and_field_persist(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            self.assertEqual(load_stage2_wait_seconds(path), 10)
            save_stage2_wait_seconds(24, path)
            self.assertEqual(load_stage2_wait_seconds(path), 24)
            save_stage2_wait_seconds(0, path)
            self.assertEqual(load_stage2_wait_seconds(path), 0)
            with self.assertRaises(ValueError):
                save_stage2_wait_seconds(301, path)
            points = (105.0, 120.0, 150.0, 165.0)
            save_stage2_field(points, SearchSettings(), path)
            self.assertEqual(load_stage2_field(path), points)
            with self.assertRaises(ValueError):
                save_stage2_field((105.0, 150.0, 120.0, 165.0), SearchSettings(), path)

    def test_missing_or_invalid_file_uses_safe_project_default(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            self.assertEqual(
                load_reticle_normalized(path),
                (RETICLE_X_NORMALIZED, RETICLE_Y_NORMALIZED),
            )
            path.write_text('{"reticle_normalized": [4, -2]}', encoding="utf-8")
            self.assertEqual(
                load_reticle_normalized(path),
                (RETICLE_X_NORMALIZED, RETICLE_Y_NORMALIZED),
            )


if __name__ == "__main__":
    unittest.main()
