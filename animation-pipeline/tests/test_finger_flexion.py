"""T7.39 QA: independent finger flexion on isolated in-memory copy."""
import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from finger_flexion import OUTPUT, ROOT, evaluate
from test_hand_graft import pixels
from audit_raw_gltf_skin import sha256_file


class FingerFlexionTests(unittest.TestCase):
    def test_five_independent_digits(self):
        report, image = evaluate()
        self.assertEqual(report['donor'], 'Male')
        self.assertEqual(report['angle_deg'], 35.0)
        self.assertEqual(set(report['poses']), {'thumb', 'index', 'middle', 'ring', 'pinky'})
        for digit, data in report['poses'].items():
            with self.subTest(digit=digit):
                self.assertGreater(data['finger_vertex_count'], 100)
                self.assertGreater(data['max_self_disp_mm'], 50.0)
                self.assertLess(data['max_other_disp_mm'], 0.05)
                self.assertLess(data['max_edge_ratio'], 2.0)
                self.assertGreater(data['min_other_digit_dist_mm'], 1.0)
                print(digit, data)
        data_path = OUTPUT / 'fingers.json'
        picture_path = OUTPUT / 'fingers.png'
        self.assertEqual(report, json.loads(data_path.read_bytes()))
        self.assertTrue(pixels(image) == pixels(picture_path.read_bytes()), 'flexion sheet pixels changed')
        if 'GITHUB_STEP_SUMMARY' in os.environ:
            repo, sha = os.environ['GITHUB_REPOSITORY'], os.environ['GITHUB_SHA']
            with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as f:
                print('### T7.39 · Independent finger flexion QA (test poses only)', file=f)
                for digit, data in report['poses'].items():
                    print(f"- {digit}: self {data['max_self_disp_mm']} mm, other {data['max_other_disp_mm']} mm, "
                          f"max edge ratio {data['max_edge_ratio']}, min gap {data['min_other_digit_dist_mm']} mm", file=f)
                for path in (data_path, picture_path):
                    url = f'https://github.com/{repo}/blob/{sha}/{path.relative_to(ROOT)}'
                    print(f'[{path.name}]({url}) · {sha256_file(path)}  ', file=f)


if __name__ == '__main__':
    unittest.main()
