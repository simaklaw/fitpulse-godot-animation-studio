from __future__ import annotations

import sys
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))

from build_pushup_html_preview import (  # noqa: E402
    build_preview_html,
    validate_contract_manifest,
    validate_video_probe,
)


FORMA_CONTRACT = {
    "formaRepository": "simaklaw/forma",
    "formaMainCommit": "2ca7bd5514f706725e60b974082c1c05349affdb",
    "mediaKey": "pushup",
    "exerciseId": "push_up",
    "canonicalExerciseIds": [10, 59],
    "profiles": ["male", "female"],
}

MANIFEST = {
    "schemaVersion": 1,
    "exerciseId": "push_up",
    "generatedFrom": {
        "repository": "simaklaw/fitpulse-godot-animation-studio",
        "commit": "1c67e67b7d464122c904a25dacf462d17206f768",
        "workflowRunId": 40668509966,
    },
    "video": {
        "width": 720,
        "height": 720,
        "fps": 30,
        "frames": 97,
        "durationSeconds": 3.233333,
        "loopSeamMaxMeanAbsoluteRgbDifference": 3.0,
    },
    "profiles": {
        "male": {
            "video": "assets/fitpulse/push-up/male/push_up.mp4",
            "poster": "assets/fitpulse/push-up/male/poster.png",
            "videoSha256": "a" * 64,
            "posterSha256": "b" * 64,
            "videoBytes": 100,
            "loopSeamMeanAbsoluteRgbDifference": 0.9,
        },
        "female": {
            "video": "assets/fitpulse/push-up/female/push_up.mp4",
            "poster": "assets/fitpulse/push-up/female/poster.png",
            "videoSha256": "c" * 64,
            "posterSha256": "d" * 64,
            "videoBytes": 90,
            "loopSeamMeanAbsoluteRgbDifference": 0.8,
        },
    },
}


class PushUpPreviewTests(unittest.TestCase):
    def test_contract_requires_both_profiles_and_exact_forma_ids(self):
        validate_contract_manifest(MANIFEST, FORMA_CONTRACT)

        missing_female = dict(MANIFEST)
        missing_female["profiles"] = {"male": MANIFEST["profiles"]["male"]}
        with self.assertRaisesRegex(ValueError, "male.*female|female.*male"):
            validate_contract_manifest(missing_female, FORMA_CONTRACT)

        wrong_ids = dict(FORMA_CONTRACT, canonicalExerciseIds=[10, 48, 49, 59])
        with self.assertRaisesRegex(ValueError, "canonicalExerciseIds"):
            validate_contract_manifest(MANIFEST, wrong_ids)

    def test_video_probe_must_match_manifest_not_assumptions(self):
        stream = {
            "width": 720,
            "height": 720,
            "r_frame_rate": "30/1",
            "nb_frames": "97",
            "duration": "3.233333",
        }
        validate_video_probe(MANIFEST["video"], stream)

        wrong_frames = dict(stream, nb_frames="96")
        with self.assertRaisesRegex(ValueError, "nb_frames"):
            validate_video_probe(MANIFEST["video"], wrong_frames)

    def test_html_is_standalone_and_labels_existing_assets_as_baseline(self):
        assets = {
            "male": {"video": b"male-mp4", "poster": b"male-png"},
            "female": {"video": b"female-mp4", "poster": b"female-png"},
        }
        samples = {
            "male": [b"male-frame"] * 12,
            "female": [b"female-frame"] * 12,
        }
        html = build_preview_html(MANIFEST, FORMA_CONTRACT, assets, samples)

        self.assertIn('src="data:video/mp4;base64,bWFsZS1tcDQ="', html)
        self.assertIn('src="data:video/mp4;base64,ZmVtYWxlLW1wNA=="', html)
        self.assertIn("T7.43", html)
        self.assertIn("1c67e67b7d464122c904a25dacf462d17206f768", html)
        self.assertIn("2ca7bd5514f706725e60b974082c1c05349affdb", html)
        self.assertIn("НЕ является новым результатом T7.43", html)
        self.assertIn("controls", html)
        self.assertIn("loop", html)
        self.assertIn("playsinline", html)
        self.assertEqual(html.count('class="sample-frame"'), 24)
        self.assertNotIn("https://", html)


if __name__ == "__main__":
    unittest.main()
