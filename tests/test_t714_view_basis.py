import sys
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "animation-pipeline" / "tools"
sys.path.insert(0, str(TOOLS))

from t714_view_basis import normalize, orthogonalize


class HandViewBasisTests(unittest.TestCase):
    def test_normalize_returns_unit_vector(self):
        result = normalize((3.0, 0.0, 4.0))
        self.assertAlmostEqual(sum(value * value for value in result), 1.0)

    def test_orthogonalize_removes_component_along_primary_axis(self):
        primary, secondary = orthogonalize((1, 0, 0), (1, 2, 0))
        self.assertAlmostEqual(sum(primary[i] * secondary[i] for i in range(3)), 0.0)
        self.assertAlmostEqual(sum(value * value for value in secondary), 1.0)

    def test_degenerate_vectors_are_rejected(self):
        with self.assertRaises(ValueError):
            normalize((0, 0, 0))
        with self.assertRaises(ValueError):
            orthogonalize((1, 0, 0), (2, 0, 0))


if __name__ == "__main__":
    unittest.main()
