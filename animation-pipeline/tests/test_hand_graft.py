"""Rebuild measured evidence in the existing catalog job. No source media export."""
import hashlib
import json
import os
import struct
import zlib
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from hand_review import OUTPUT, review
from hand_graft import ROOT, SOURCE, SHA, raw, section, primitive


def pixels(data):
    # zlib builds can compress identical scanlines differently.
    size, tag = struct.unpack_from('>I4s', data, 33)
    if tag != b'IDAT':
        raise ValueError('unexpected review format')
    return data[:33], zlib.decompress(data[41:41+size])


class HandGraftTest(unittest.TestCase):
    def test_original_closed_cross_sections(self):
        doc_bytes = SOURCE.read_bytes()
        _, doc, buf = raw.parse_glb(doc_bytes)
        points, _, _, faces = primitive(doc, buf, 0)
        triangles = [tuple(points[i] for i in f) for f in faces
                     if any(abs(points[i][0]) > .80 for i in f)]
        for sign in (-1, 1):
            self.assertEqual([section(triangles, sign*x) for x in (.82,.86,.88)], [2,1,1])

    def test_rebuild_review(self):
        for donor in ('Male', 'Female'):
            with self.subTest(donor=donor):
                report, image = review(donor)
                self.assertEqual(report['source_sha256'], SHA)
                self.assertLess(report['bind_error'], 1e-5)
                for hand in report['hands'].values():
                    self.assertEqual(hand['sections'], [2,4,4,4])
                    self.assertGreater(hand['seam_edges'], 0)
                for pose in report['exercises'].values():
                    for data in pose.values():
                        self.assertLess(data['max_seam_stretch'], 1.35)
                for data in report['exercises']['004'].values():
                    self.assertGreater(data['wrist_keys'], 60)
                    self.assertGreater(data['displacement_from_first_mm'], 0)
                self.assertEqual(raw.sha256_file(SOURCE), SHA)
                picture = OUTPUT / (donor+'.png')
                summary = OUTPUT / (donor+'.json')
                self.assertTrue(pixels(image) == pixels(picture.read_bytes()), 'review pixels differ')
                saved = json.loads(summary.read_bytes())
                self.assertEqual(saved.pop('png_sha256'), raw.sha256_file(picture))
                report.pop('png_sha256')
                self.assertAlmostEqual(report.pop('bind_error'), saved.pop('bind_error'), places=12)
                self.assertEqual(report, saved)
                print(json.dumps(report['exercises']))
                if 'GITHUB_STEP_SUMMARY' in os.environ:
                    sha = os.environ['GITHUB_SHA']
                    repo = os.environ['GITHUB_REPOSITORY']
                    with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as out:
                        print(f'### T7.35 · {donor} donor — wrist only, not approved', file=out)
                        for file in (picture, summary):
                            url = f'https://github.com/{repo}/blob/{sha}/{file.relative_to(ROOT)}'
                            print(f'[{file.name}]({url}) · {hashlib.sha256(file.read_bytes()).hexdigest()}  ', file=out)
