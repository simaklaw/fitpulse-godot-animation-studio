import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools'))
from rest_field import OUTPUT, ROOT, evaluate
from test_hand_graft import pixels
from audit_raw_gltf_skin import sha256_file


class RestFieldTests(unittest.TestCase):
    def test_geometry_and_contact(self):
        results, image = evaluate()
        self.assertEqual(set(results), {'Male','Female'})
        for profile,stats in results.items():
            self.assertEqual(stats['distortion']['normal_reversals'], 0)
            self.assertGreater(stats['distortion']['faces'], 275000)
            self.assertLess(stats['max_length_error_m'],1e-8)
            for hand in stats['hands'].values():
                self.assertLess(hand['wrist_drift_mm'],1)
                self.assertLess(hand['surface_horizontal_motion_mm'],1.5)
                self.assertLess(hand['surface_vertical_travel_mm'],1.5)
            plane = stats['diagnostic_plane']['clearance_mm']
            self.assertEqual(set(plane), {'LeftFoot','RightFoot','LeftHand','RightHand'})
            print(profile, 'support residuals (mm)',plane)
        data = OUTPUT/'field.json'
        picture = OUTPUT/'field.png'
        self.assertEqual(results,json.loads(data.read_bytes()))
        self.assertTrue(pixels(image)==pixels(picture.read_bytes()),'field pixels changed')
        if 'GITHUB_STEP_SUMMARY' in os.environ:
            repo,sha = os.environ['GITHUB_REPOSITORY'],os.environ['GITHUB_SHA']
            with open(os.environ['GITHUB_STEP_SUMMARY'],'a') as f:
                print('### T7.38 · Rest geometry, NOT approved for release',file=f)
                for name,d in results.items():
                    print(name, 'clearance mm:', d['diagnostic_plane']['clearance_mm'],file=f)
                for path in (data,picture):
                    url = f'https://github.com/{repo}/blob/{sha}/{path.relative_to(ROOT)}'
                    print(f'[{path.name}]({url}) · {sha256_file(path)}  ',file=f)
