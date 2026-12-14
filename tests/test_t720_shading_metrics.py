import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "animation-pipeline" / "tools"))
from t720_shading_metrics import summarize_edge_flags, summarize_smooth_flags


class ShadingMetadataTests(unittest.TestCase):
    def test_edge_flags(self):
        rows = [
            {"sharp": True, "seam": False, "bevel_weight_nonzero": False, "crease_nonzero": False,
             "smooth_face_mismatch": True, "material_boundary": False},
            {"sharp": False, "seam": True, "bevel_weight_nonzero": True, "crease_nonzero": True,
             "smooth_face_mismatch": False, "material_boundary": True},
        ]
        self.assertEqual(summarize_edge_flags(rows), {
            "count": 2, "sharp": 1, "seam": 1, "bevel_weight_nonzero": 1,
            "crease_nonzero": 1, "smooth_face_mismatch": 1, "material_boundary": 1,
        })

    def test_smooth_flags(self):
        self.assertEqual(summarize_smooth_flags([True, False, True]),
                         {"count": 3, "smooth": 2, "flat": 1})


if __name__ == "__main__":
    unittest.main()
