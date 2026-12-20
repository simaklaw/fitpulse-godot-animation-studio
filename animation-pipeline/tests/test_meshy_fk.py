"""QA for the T7.37 comparison, not approval of either variant."""
import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from meshy_fk import OUTPUT, ROOT, evaluate, raw
from test_hand_graft import pixels


class FixedLengthReview(unittest.TestCase):
    def test_rebuild(self):
        report,image = evaluate()
        self.assertEqual(report['frames'],68)
        self.assertEqual(set(report['profiles']), {'Male','Female'})
        for profile in report['profiles'].values():
            fitted = profile['rest_fit']
            original = profile['original_lengths']
            for metrics in (original,fitted):
                self.assertLess(metrics['max_length_error_m'],1e-8)
                self.assertEqual(set(metrics['hands']),{'l','r'})
                for hand in metrics['hands'].values():
                    self.assertLess(hand['wrist_loop_gap_mm'],.1)
            for side,data in fitted['hands'].items():
                self.assertLess(data['wrist_drift_mm'],1.)
                self.assertLess(data['surface_horizontal_motion_mm'],1.5)
                self.assertLess(data['surface_vertical_travel_mm'],1.5)
                self.assertLess(data['wrist_drift_mm'],original['hands'][side]['wrist_drift_mm'])
            stat = fitted['rest_distortion']
            self.assertEqual(stat['normal_reversals'],sum(stat['regions'].values()))
            print('Review required: normal reversals',stat['normal_reversals'],
                  'feet Y mm',fitted['foot_low_mm'])
        data = OUTPUT/'fk.json'
        picture = OUTPUT/'fk.png'
        self.assertEqual(report,json.loads(data.read_bytes()))
        self.assertTrue(pixels(image)==pixels(picture.read_bytes()),'FK pixels changed')
        if 'GITHUB_STEP_SUMMARY' in os.environ:
            repo,sha = os.environ['GITHUB_REPOSITORY'],os.environ['GITHUB_SHA']
            with open(os.environ['GITHUB_STEP_SUMMARY'],'a') as f:
                print('### T7.37 · Full FK comparison — NOT ready for forma',file=f)
                for donor,variants in report['profiles'].items():
                    stats = variants['rest_fit']
                    print(donor, 'normal reversals:',stats['rest_distortion']['normal_reversals'],
                          'feet Y mm:',stats['foot_low_mm'],file=f)
                for path in (data,picture):
                    url = f'https://github.com/{repo}/blob/{sha}/{path.relative_to(ROOT)}'
                    print(f'[{path.name}]({url}) · {raw.sha256_file(path)}  ',file=f)
