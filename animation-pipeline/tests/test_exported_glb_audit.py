"""T7.43: the shipped GLB passes the digit audit on its own bytes."""
import hashlib
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from audit_exported_glb import OUTPUT, audit
from hand_graft import ROOT, SHA


class ExportedGlbAuditTests(unittest.TestCase):
    def test_exported_glb_audit_frozen(self):
        data = audit("Female")
        saved = json.loads(OUTPUT.read_bytes())
        self.assertEqual(saved, data)
        self.assertEqual(data["failures"], [])
        self.assertEqual(data["joints"], 64)
        for hand in data["hands"].values():
            for pair in hand["surface"].values():
                self.assertEqual(pair["intersections"], 0)
        production = ROOT / "characters/meshy/meshy_rigged.glb"
        self.assertEqual(hashlib.sha256(production.read_bytes()).hexdigest(), SHA)


if __name__ == "__main__":
    unittest.main()
