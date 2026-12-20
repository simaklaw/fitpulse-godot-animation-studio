"""Local integration checks; licensed data stays in the subprocess pipe."""
import json
import math
from pathlib import Path
import re
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / 'assets sport'
READER = ROOT / 'animation-pipeline/tools/hand_motion.cjs'
FINGER = re.compile(r'(thumb|index|middle|ring|pinky)_0[123]_[lr]')


class HandMotionTest(unittest.TestCase):
    def test_imported_tracks(self):
        for clip, count, fingers in [('001', 123, 27), ('004', 121, 30),
                                     ('044', 125, 30), ('016', 132, 30)]:
            with self.subTest(clip=clip):
                scene, = ASSETS.glob(f'AS_*_{clip}_*.scn')
                report = json.loads(subprocess.check_output(['node', READER, scene]))
                self.assertEqual(report['rotations'], count)
                self.assertEqual(report['fingers'], fingers)
                self.assertEqual(report['multiKey'], 0)
                self.assertEqual(report['maxDegreesFromFirst'], 0)
                self.assertNotIn('samples', report)
                tracks = json.loads(subprocess.check_output(['node', READER, '--samples', scene]))
                self.assertEqual(len(tracks), count)
                self.assertEqual(len({t['bone'] for t in tracks}), count)
                self.assertTrue(any(len(t['samples']) > 1 for t in tracks))
                digits = [t for t in tracks if FINGER.fullmatch(t['bone'])]
                self.assertEqual(len(digits), fingers)
                for track in digits:
                    self.assertTrue(bool(track['animation']))
                    self.assertEqual(len(track['samples']), 1)
                    rest = track['rest']
                    time, *q = track['samples'][0]
                    self.assertTrue(math.isfinite(time))
                    for rotation in (rest, q):
                        self.assertEqual(len(rotation), 4)
                        self.assertAlmostEqual(math.hypot(*rotation), 1, places=4)
                    # A single authored pose is not the same as the bind pose.
                    dot = sum(a*b for a, b in zip(rest, q)) / math.hypot(*q)
                    self.assertTrue(abs(dot) < math.cos(math.radians(1) / 2))

    def test_refuses_non_pipe_output(self):
        scene = next(ASSETS.glob('*.scn'))
        result = subprocess.run(['node', READER, '--samples', scene],
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b'subprocess.PIPE', result.stderr)


if __name__ == '__main__':
    unittest.main()
