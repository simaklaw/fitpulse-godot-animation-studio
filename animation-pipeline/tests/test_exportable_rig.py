"""T7.43 stage 1: the rebind experiment is frozen evidence, not a fix."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))

from exportable_rig import OUTPUT, ExportRig, evaluate


class ExportRigExperimentTests(unittest.TestCase):
    def test_rebind_preserves_captured_surface(self):
        rig = ExportRig('Male')
        for side, evidence in rig.evidence.items():
            self.assertGreater(evidence['rebased_vertices'], 1000)
            self.assertLess(evidence['max_rebind_error_mm'], 0.01)

    def test_experiment_reports_frozen(self):
        for donor in ('Male', 'Female'):
            with self.subTest(donor=donor):
                detail = evaluate(donor)
                saved = json.loads((OUTPUT / (donor + '.json')).read_bytes())
                self.assertEqual(saved['detail'], detail)
                # The curled bind jams neighbours in BOTH donors: this is
                # the documented reason the rebind approach is rejected.
                left = detail['hands']['Left']['bind_surface']
                self.assertGreater(left['index-middle']['intersections'], 0)


if __name__ == '__main__':
    unittest.main()
