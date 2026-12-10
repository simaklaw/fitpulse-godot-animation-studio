from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ViewerContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "index.html").read_text(encoding="utf-8")
        cls.js = (ROOT / "viewer.js").read_text(encoding="utf-8")
        cls.css = (ROOT / "styles.css").read_text(encoding="utf-8")

    def test_viewer_has_all_requested_playback_controls(self):
        for control in ("play", "scrub", "step-back", "step-forward", "speed"):
            with self.subTest(control=control):
                self.assertIn(f'id="{control}"', self.html)

    def test_viewer_has_camera_presets_and_touch_friendly_stage(self):
        for view in ("front", "side", "three-quarter", "back", "reset"):
            with self.subTest(view=view):
                self.assertIn(f'data-view="{view}"', self.html)
        self.assertIn("touch-action: none", self.css)
        self.assertIn("OrbitControls", self.js)

    def test_only_embedded_gltf_animation_is_played(self):
        self.assertIn("gltf.animations", self.js)
        self.assertIn("new THREE.AnimationMixer(model)", self.js)
        self.assertNotIn("Quaternion.slerp", self.js)
        self.assertNotIn("procedural", self.js.lower())

    def test_source_is_explicit_and_viewer_is_not_app_integration(self):
        self.assertIn("assiamahs.github.io/opengym3d/assets/push_up.glb", self.js)
        self.assertIn("не утверждённый ассет FitPulse", self.html)
        self.assertIn("не связан с приложением forma", self.html)


if __name__ == "__main__":
    unittest.main()
