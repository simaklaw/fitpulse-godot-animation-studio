"""T7.42: diagnosis is frozen; numbers may not drift without review."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))

from male_clearance import OUTPUT, evaluate


class MaleClearanceDiagnosisTests(unittest.TestCase):
    def test_reports_match(self):
        for donor in ('Male', 'Female'):
            with self.subTest(donor=donor):
                detail = evaluate(donor)
                saved = json.loads((OUTPUT / (donor + '.json')).read_bytes())
                self.assertEqual(saved['detail'], detail)
                for hand in detail['hands'].values():
                    # Tissue stretch exists in BOTH donors, so it cannot be
                    # used to explain the Male-only intersections.
                    self.assertGreater(hand['max_edge_stretch_fitted_to_posed'], 3.0)


if __name__ == '__main__':
    unittest.main()
