"""T7.45: real source/experimental GLBs and static HTML viewer contract."""
import hashlib, json, sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from audit_viewer_models import OUT
from hand_graft import ROOT

SOURCE_SHA="4523b5f9f568148f5f14b14d293d9b23130dd046f0a0263b2bb3d5fc52b71aab"

class ViewerModelTests(unittest.TestCase):
    def test_audit_frozen(self):
        data=json.loads(OUT.read_bytes())
        self.assertEqual(data["source"]["sha256_before"],SOURCE_SHA)
        self.assertEqual(data["source"]["sha256_after"],SOURCE_SHA)
        self.assertEqual(data["source"]["joints"],24)
        self.assertEqual(len(data["source"]["animations"]),1)
        exp=data["experimental_female"]
        self.assertEqual(exp["sha256"],"c0a85e7daf1778eabe80d00fb2810350864f8f40904d6e8a9f8827c7382829d3")
        self.assertEqual((exp["bytes"],exp["vertices"],exp["triangles"],exp["joints"],exp["nodes"]),(11295700,152728,278118,64,66))
        self.assertEqual(exp["animations"],[])
        self.assertEqual(exp["serialized_digit_audit_failures"],[])
        for moment in data["normal_reversals_captured_004_female"].values():
            self.assertIn("normal_reversals",moment)
    def test_viewer_is_real_glb_viewer(self):
        html=(ROOT/"docs/viewer/index.html").read_text()
        for token in ("GLTFLoader","OrbitControls","AnimationMixer","SkeletonHelper","characters/meshy/meshy_rigged.glb"):
            self.assertIn(token,html)
        tracked=[p for p in ROOT.rglob("fitpulse_meshy_hands_female.glb")]
        self.assertEqual(tracked,[])
        self.assertEqual(hashlib.sha256((ROOT/"characters/meshy/meshy_rigged.glb").read_bytes()).hexdigest(),SOURCE_SHA)

if __name__=="__main__": unittest.main()
