import json
import os
import tempfile
import unittest
from pathlib import Path

from pipeline import draft_sources
from pipeline.workflow import fingerprint


class DraftSourceTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.original = self.root/'source.mp4'
        self.original.write_bytes(b'a' * (3 * 1024 * 1024))
        self.plan = {'source': fingerprint(self.original), 'sourceSha256': draft_sources.full_digest(self.original)}
        self.moved = self.root/'renamed.mov'
        self.original.rename(self.moved)
        os.utime(self.moved, (100, 100))

    def test_relocated_legacy_and_new_plans_keep_their_original_identity(self):
        with self.assertRaises(draft_sources.SourceRequired):
            draft_sources.check(self.plan['source'])
        for plan in (self.plan, {'source': self.plan['source']}):
            with self.subTest(new='sourceSha256' in plan):
                row = {'plan': json.dumps(plan)}
                bound = draft_sources.match(plan, str(self.moved))
                draft_sources.check(bound)
                self.assertEqual(draft_sources.plan_for_draft(row), plan)
                row['draft_source'] = json.dumps(bound)
                self.assertEqual(draft_sources.plan_for_draft(row)['source'], fingerprint(self.moved))
                self.assertEqual(json.loads(row['plan']), plan)

    def test_matching_edges_do_not_authorize_a_different_middle_for_new_plans(self):
        with self.moved.open('r+b') as media:
            media.seek(1024 * 1024 + 23)
            media.write(b'b')
        self.assertEqual(self.plan['source']['edge_sha256'], fingerprint(self.moved)['edge_sha256'])
        with self.assertRaisesRegex(ValueError, '完整内容'):
            draft_sources.match(self.plan, str(self.moved))
        self.moved.write_bytes(b'other')
        with self.assertRaisesRegex(ValueError, '内容指纹'):
            draft_sources.match({'source': self.plan['source']}, str(self.moved))


if __name__ == '__main__':
    unittest.main()
