import json
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from pipeline.draft_sources import SourceRequired, full_digest
from pipeline.workflow import fingerprint
from review_engine.finishing import Finishing


class DraftRelinkTest(unittest.TestCase):
    def test_old_database_migrates_relink_persists_and_only_the_selected_cut_runs(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            store = folder/'review.sqlite3'
            with sqlite3.connect(store) as db:
                db.execute("""CREATE TABLE cuts(id TEXT PRIMARY KEY, clip TEXT, ver INTEGER, created REAL,
                    options TEXT, base TEXT, plan TEXT, phase TEXT, status TEXT, draft TEXT, draft_error TEXT)""")
            queue = Mock()
            finish = Finishing(store, threading.Lock(), {}, pool=queue)
            old = folder/'original.mp4'
            old.write_bytes(b'correct frames')
            plan = {'source': fingerprint(old), 'template': 'zoey-seven-test', 'sourceSha256': full_digest(old)}
            frozen = json.dumps(plan)
            with finish.db() as db:
                for key in ('selected','other'):
                    db.execute("INSERT INTO cuts(id,clip,ver,plan,status,draft) VALUES(?, '02', 3, ?, 'ready','failed')", (key, frozen))
            moved = folder/'new-name.mov'
            old.rename(moved)
            self.assertTrue(finish.draft_source('selected')['required'])
            with self.assertRaises(SourceRequired):
                finish.draft('selected')
            wrong = folder/'wrong.mp4'
            wrong.write_bytes(b'incorrect')
            with self.assertRaisesRegex(ValueError, '指纹'):
                finish.draft('selected', str(wrong))
            queue.submit.assert_not_called()
            self.assertIsNone(finish.ready('selected')['draft_source'])
            self.assertFalse(finish.draft('selected', str(moved))['reused'])
            self.assertTrue(finish.draft('selected', str(moved))['reused'])
            queue.submit.assert_called_once_with(finish.make_draft, 'selected')
            with patch('review_engine.finishing.zoey_draft.build') as build:
                finish.make_draft('selected')
            self.assertEqual(build.call_args.args[1], dict(plan, source=fingerprint(moved)))
            self.assertEqual(finish.ready('selected')['draft'], 'ready')
            self.assertEqual(finish.ready('selected')['plan'], frozen)
            self.assertEqual(finish.ready('other')['draft'], 'failed')
            self.assertIsNone(finish.ready('other')['draft_source'])
            restarted = Finishing(store, threading.Lock(), {}, pool=queue)
            self.assertFalse(restarted.draft_source('selected')['required'])
            self.assertTrue(restarted.draft_source('other')['required'])
