import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from pushup_contact import OUTPUT, ROOT, evaluate, rotation, sample, raw
from test_hand_graft import pixels


class PushupContactTests(unittest.TestCase):
    def test_interpolation(self):
        rows = [[0, 0,0,0,1], [1, 0,0,0,-1]]
        self.assertEqual(rotation(sample(rows,.5,True)), raw.mat_identity())
        self.assertEqual(sample([[0,1,2,3],[2,3,4,5]],1),[2,3,4])

    def test_measured_review(self):
        report,image = evaluate()
        self.assertEqual(report['frames'],68)
        self.assertEqual(report['lowest_pelvis_frame'],33)
        for start,low,end in report['source_elbow_degrees'].values():
            self.assertGreater(start-low,90)
            self.assertAlmostEqual(start,end,delta=.1)
        for donor in report['donors'].values():
            for side in donor.values():
                metric = 'initial_contact_zone_motion_mm'
                self.assertLess(side['wrist_drift_mm'],1)
                self.assertLess(side[metric],1.5)
                self.assertLess(side[metric],side['before'][metric])
        data = OUTPUT/'contact.json'
        picture = OUTPUT/'contact.png'
        self.assertEqual(report,json.loads(data.read_bytes()))
        self.assertTrue(pixels(image)==pixels(picture.read_bytes()),'side views changed')
        if 'GITHUB_STEP_SUMMARY' in os.environ:
            repo,sha = os.environ['GITHUB_REPOSITORY'],os.environ['GITHUB_SHA']
            with open(os.environ['GITHUB_STEP_SUMMARY'],'a') as f:
                print('### T7.36 · Push-up contact diagnostic (not a release gate)',file=f)
                print('Surface below nominal floor:',report['below_reference'],file=f)
                for path in (data,picture):
                    url = f'https://github.com/{repo}/blob/{sha}/{path.relative_to(ROOT)}'
                    print(f'[{path.name}]({url}) · {raw.sha256_file(path)}  ',file=f)
