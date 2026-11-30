"""New lifecycle tests only; no media/GPU work or existing smoke-test reruns."""
import copy
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from pipeline.workflow import Workflow, Worker, extract_candidates, fingerprint


class WorkflowTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        self.source = self.root / 'source.MOV'
        self.source.write_bytes(b'original-video-fixture')
        self.original = self.source.read_bytes()
        self.flow = Workflow(self.root)
        self.transcript = {'segments': [{'words': [
            {'word': '原话', 'start': 0., 'end': 1.},
            {'word': '不能', 'start': 1., 'end': 2.},
            {'word': '改写。', 'start': 2., 'end': 3.}]}]}

    def import_source(self):
        return self.flow.create_preparation({'paths': [str(self.source)], 'kind': 'live'})

    def recognize(self, prep=None):
        prep = prep or self.import_source()
        def adapter(root, source, progress):
            progress('本地语音转写')
            return copy.deepcopy(self.transcript)
        worker = Worker(self.flow, adapter)
        worker.run_once()
        return self.flow.get_preparation(prep['id']), worker

    def review(self, prep):
        card = prep['candidates'][0]
        payload = {'title': '核对后的主题', 'revision': card['revision'],
                   'edit_version': card.get('edit_version', 0), 'keep_ids': [w['id'] for w in card['words']]}
        saved = self.flow.save_review(prep['id'], card['id'], payload)
        confirm = dict(payload, review_token=saved['review_token'], acknowledged=True)
        return card, payload, saved, confirm

    def test_import_and_save_never_create_project(self):
        prep = self.import_source()
        self.assertEqual(self.flow.projects(), [])
        prep, worker = self.recognize(prep)
        self.assertEqual(prep['state'], 'recognized')
        self.review(prep)
        self.assertEqual(self.flow.projects(), [])
        self.assertFalse(worker.run_once())
        self.assertEqual(self.source.read_bytes(), self.original)

    def test_requires_recognition_then_saved_edit_then_explicit_ack(self):
        prep = self.import_source()
        with self.assertRaises(ValueError):
            self.flow.confirm(prep['id'], 'unknown', {})
        prep, _ = self.recognize(prep)
        card = prep['candidates'][0]
        with self.assertRaisesRegex(ValueError, '先完成识别'):
            self.flow.confirm(prep['id'], card['id'], {})
        card, payload, saved, confirmation = self.review(prep)
        with self.assertRaisesRegex(ValueError, '核对原话'):
            self.flow.confirm(prep['id'], card['id'], dict(confirmation, acknowledged=False))
        project = self.flow.confirm(prep['id'], card['id'], confirmation)
        self.assertEqual(project['status'], 'creating')
        self.assertGreater(project['created_at'], prep['created_at'])

    def test_duplicate_confirmation_is_atomic_even_from_two_tabs(self):
        prep, worker = self.recognize()
        card, _, _, payload = self.review(prep)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.flow.confirm(prep['id'], card['id'], payload), range(2)))
        self.assertEqual(results[0]['id'], results[1]['id'])
        self.assertEqual(len(self.flow.projects()), 1)
        with self.flow.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM jobs WHERE kind='production'").fetchone()[0], 1)
        with self.assertRaisesRegex(ValueError, '冻结'):
            self.flow.save_review(prep['id'], card['id'], {})

    def test_stale_saved_review_and_unsaved_changes_cannot_create(self):
        prep, _ = self.recognize()
        card, payload, saved, confirm = self.review(prep)
        with self.assertRaisesRegex(ValueError, '修改记录已更新'):
            self.flow.save_review(prep['id'], card['id'], payload)
        newer = self.flow.save_review(prep['id'], card['id'], dict(payload, edit_version=1, title='新主题'))
        with self.assertRaisesRegex(ValueError, '修改版本已变化'):
            self.flow.confirm(prep['id'], card['id'], confirm)
        with self.assertRaisesRegex(ValueError, '不一致'):
            self.flow.confirm(prep['id'], card['id'], dict(confirm, review_token=newer['review_token']))
        self.assertEqual(self.flow.projects(), [])

    def test_changed_original_invalidates_confirm_without_creating_project(self):
        prep, _ = self.recognize()
        card, _, _, payload = self.review(prep)
        self.source.write_bytes(b'changed-original')
        with self.assertRaisesRegex(ValueError, '素材已变化'):
            self.flow.confirm(prep['id'], card['id'], payload)
        self.assertEqual(self.flow.projects(), [])

    def test_creation_enters_production_checks_not_technical_render(self):
        prep, worker = self.recognize()
        card, _, _, payload = self.review(prep)
        project = self.flow.confirm(prep['id'], card['id'], payload)
        self.assertTrue(worker.run_once())
        project = self.flow.projects()[0]
        self.assertEqual(project['status'], 'needs_review')
        self.assertTrue(project['blockers'])
        self.assertEqual(project['outputs'], [])
        self.assertFalse((self.root / 'outputs').exists())
        self.assertEqual(self.source.read_bytes(), self.original)

    def test_source_changed_after_creation_becomes_failed(self):
        prep, worker = self.recognize()
        card, _, _, payload = self.review(prep)
        self.flow.confirm(prep['id'], card['id'], payload)
        self.source.write_bytes(b'replaced-after-confirm')
        worker.run_once()
        self.assertEqual(self.flow.projects()[0]['status'], 'failed')
        self.assertIn('发生变化', self.flow.projects()[0]['error'])

    def test_restart_recovers_interrupted_recognition_and_persists_review(self):
        prep = self.import_source()
        job = self.flow.claim_job()
        self.assertEqual(job['kind'], 'recognize')
        resumed = Workflow(self.root)
        resumed.recover()
        worker = Worker(resumed, lambda *args: copy.deepcopy(self.transcript))
        worker.run_once()
        prep = resumed.get_preparation(prep['id'])
        self.assertTrue(prep['recognition_complete'])
        self.review(prep)
        fresh = Workflow(self.root)
        self.assertTrue(fresh.get_preparation(prep['id'])['candidates'][0]['review']['token'])
        self.assertEqual(fresh.projects(), [])

    def test_restart_after_candidate_commit_does_not_overwrite_saved_edit(self):
        prep, worker = self.recognize()
        card, _, saved, _ = self.review(prep)
        with self.flow.db() as db:
            db.execute("UPDATE jobs SET state='running' WHERE kind='recognize'")
        self.flow.recover()
        worker.run_once()
        restored = self.flow.get_preparation(prep['id'])['candidates'][0]
        self.assertEqual(restored['review']['token'], saved['review_token'])
        self.assertEqual(restored['review']['selection']['title'], '核对后的主题')

    def test_invalid_zero_duration_word_does_not_bridge_cut(self):
        source = fingerprint(self.source); source['id'] = 'test'
        transcript = {'segments':[{'words':[
            {'word':'前','start':0.,'end':1.},
            {'word':'无有效时间','start':1.,'end':1.},
            {'word':'后','start':1.1,'end':2.}]}]}
        from pipeline.review import clip_ranges
        words = extract_candidates(transcript, source)[0]['words']
        self.assertEqual(len(clip_ranges(words)), 2)

    def test_failure_is_visible_retryable_and_does_not_block_next_job(self):
        prep = self.import_source()
        def fail(*args): raise RuntimeError('ASR模型不可用')
        Worker(self.flow, fail).run_once()
        failed = self.flow.get_preparation(prep['id'])
        self.assertEqual(failed['state'], 'failed')
        self.assertIn('ASR模型不可用', failed['error'])
        self.flow.retry(prep['id'])
        Worker(self.flow, lambda *args: copy.deepcopy(self.transcript)).run_once()
        self.assertTrue(self.flow.get_preparation(prep['id'])['recognition_complete'])
        self.assertEqual(self.flow.projects(), [])

    def test_partial_failure_preserves_other_sources_candidates(self):
        second = self.root / 'second.mp4'; second.write_bytes(b'second')
        prep = self.flow.create_preparation({'paths': [str(self.source), str(second)]})
        def adapter(root, source, progress):
            if source['path'] == str(second.resolve()): raise RuntimeError('坏素材')
            return copy.deepcopy(self.transcript)
        Worker(self.flow, adapter).run_once()
        prep = self.flow.get_preparation(prep['id'])
        self.assertTrue(prep['recognition_complete'])
        self.assertEqual(len(prep['candidates']), 1)
        self.assertIn('坏素材', prep['error'])
        self.assertEqual(prep['completed_sources'], 2)

    def test_restart_keeps_source_candidates_committed_before_next_source(self):
        second=self.root/'second.mp4';second.write_bytes(b'second')
        prep=self.flow.create_preparation({'paths':[str(self.source),str(second)]})
        def first_run(root,source,progress):
            if source['path']==str(second.resolve()):
                raise KeyboardInterrupt
            return self.transcript
        with self.assertRaises(KeyboardInterrupt):
            Worker(self.flow,first_run).run_once()
        original=self.flow.get_preparation(prep['id'])['candidates']
        self.assertEqual(len(original),1)
        self.flow.recover()
        self.assertEqual(self.flow.get_preparation(prep['id'])['completed_sources'],1)
        def resumed(root,source,progress):
            self.assertEqual(source['path'],str(second.resolve()))
            return self.transcript
        Worker(self.flow,resumed).run_once()
        after=self.flow.get_preparation(prep['id'])
        self.assertEqual(len(after['candidates']),2)
        self.assertEqual(after['candidates'][0],original[0])

    def test_real_word_mapping_and_missing_word_timing(self):
        source = fingerprint(self.source); source['id'] = 'source-id'
        cards = extract_candidates(self.transcript, source)
        self.assertEqual(''.join(w['text'] for w in cards[0]['words']), '原话不能改写。')
        self.assertIn('非语意主题模型', cards[0]['selection_method'])
        with self.assertRaises(ValueError):
            extract_candidates({'segments':[{'words':[{'word':'假的'}]}]}, source)

    def test_newest_projects_first_and_preparations_separate(self):
        ids = []
        for _ in range(2):
            prep, _ = self.recognize()
            card, _, _, payload = self.review(prep)
            ids.append(self.flow.confirm(prep['id'], card['id'], payload)['id'])
            # Drain first project's preflight before queueing the next recognition.
            Worker(self.flow, lambda *args: self.transcript).run_once()
        self.assertEqual([p['id'] for p in self.flow.projects()], ids[::-1])
        self.assertEqual(len(self.flow.preparations()), 2)


if __name__ == '__main__':
    unittest.main()
