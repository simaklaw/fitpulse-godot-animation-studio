"""T7.40: handoff state integrity. Cheap checks only; heavy rebuilds stay in their own tests."""
import copy
import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import handoff_check as hc


class HandoffCheckTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.state = hc.load_state()

    def test_committed_state_is_valid(self):
        self.assertEqual(hc.validate_state(self.state), [])

    def test_production_glb_unchanged(self):
        self.assertEqual(hc.sha256_file(hc.SOURCE), hc.EXPECTED_SHA)

    def test_wrong_pinned_hash_is_rejected(self):
        broken = copy.deepcopy(self.state)
        broken['source_glb_sha256'] = '0' * 64
        self.assertTrue(any('drifted' in e for e in hc.validate_state(broken)))

    def test_missing_evidence_is_rejected(self):
        broken = copy.deepcopy(self.state)
        for stage in broken['stages']:
            if stage['status'] == 'verified':
                stage['evidence'] = ['docs/handoff/no-such-file.md']
                break
        self.assertTrue(any('evidence file missing' in e for e in hc.validate_state(broken)))

    def test_verified_without_evidence_is_rejected(self):
        broken = copy.deepcopy(self.state)
        for stage in broken['stages']:
            if stage['status'] == 'verified':
                stage['evidence'] = []
                break
        self.assertTrue(any('without evidence' in e for e in hc.validate_state(broken)))

    def test_dependency_cycle_is_rejected(self):
        broken = copy.deepcopy(self.state)
        broken['stages'][0]['dependencies'] = [broken['stages'][1]['id']]
        self.assertTrue(any('cycle' in e for e in hc.validate_state(broken)))

    def test_unknown_dependency_is_rejected(self):
        broken = copy.deepcopy(self.state)
        broken['stages'][-1]['dependencies'] = ['T99.99']
        self.assertTrue(any('unknown dependency' in e for e in hc.validate_state(broken)))

    def test_blocked_is_not_next_and_not_verified(self):
        broken = copy.deepcopy(self.state)
        for stage in broken['stages']:
            if stage['id'] == 'T7.41':
                stage['status'] = 'blocked'
        nxt = hc.next_stage(broken)
        self.assertIsNotNone(nxt)
        self.assertNotEqual(nxt['id'], 'T7.41')
        statuses = {s['id']: s['status'] for s in broken['stages']}
        self.assertEqual(statuses['T7.41'], 'blocked')

    def test_next_stage_respects_dependencies(self):
        nxt = hc.next_stage(self.state)
        self.assertIsNotNone(nxt)
        verified = {s['id'] for s in self.state['stages'] if s['status'] == 'verified'}
        self.assertTrue(set(nxt['dependencies']) <= verified)
        self.assertIn(nxt['status'], ('pending', 'running'))

    def test_capture_scenes_unique(self):
        scenes = hc.capture_scenes()
        for clip, names in scenes.items():
            self.assertEqual(len(names), 1, clip + ': ' + str(names))

    def test_preflight_passes(self):
        code, report = hc.preflight()
        self.assertEqual(code, 0, report['errors'])
        if 'GITHUB_STEP_SUMMARY' in os.environ:
            with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as summary:
                print('### T7.40 - Handoff preflight', file=summary)
                print('- Production GLB unchanged: ' + hc.EXPECTED_SHA, file=summary)
                nxt = report.get('next')
                if nxt:
                    print('- Next stage: ' + nxt['id'] + ' - ' + nxt['title'], file=summary)
                print('- Start here: docs/handoff/START_HERE_RU.md', file=summary)


if __name__ == '__main__':
    unittest.main()
