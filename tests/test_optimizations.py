import copy
import io
import json
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pipeline import recognition, stage03_media
from pipeline.workflow import Workflow, Worker
from review_engine import semantic_director as director, visual_language
from review_engine.finishing import Finishing
from review_engine.tasks import TaskEditor, make_fixture


class OptimizationTests(unittest.TestCase):
    def test_whisper_model_prefers_turbo_and_supports_override_and_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for folder in ('models--mlx-community--whisper-small-mlx', 'models--mlx-community--whisper-large-v3-turbo'):
                snap = root / 'models/huggingface/hub' / folder / 'snapshots/rev1'
                snap.mkdir(parents=True)
                (snap / 'config.json').write_text('{}')
                refs = snap.parent.parent / 'refs'
                refs.mkdir()
                (refs / 'main').write_text('rev1')
            with patch.dict('os.environ', {}, clear=False):
                name, path = recognition.whisper_model(root)
                self.assertEqual(name, 'whisper-large-v3-turbo')
                self.assertIn('whisper-large-v3-turbo', str(path))
            with patch.dict('os.environ', {'WORKBENCH_WHISPER_MODEL': 'whisper-small-mlx'}):
                name, _ = recognition.whisper_model(root)
                self.assertEqual(name, 'whisper-small-mlx')

    def test_partial_multisource_failure_retries_only_failed_source_and_preserves_edits(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_a = root / 'a.mp4'
            src_b = root / 'b.mp4'
            src_a.write_bytes(b'source-a-media')
            src_b.write_bytes(b'source-b-media')
            wf = Workflow(root)
            prep = wf.create_preparation({'paths': [str(src_a), str(src_b)], 'name': '双片'})
            calls = []
            fail_b = True

            def fake_recognize(r, source, progress):
                calls.append(source['name'])
                if source['name'] == 'b.mp4' and fail_b:
                    raise RuntimeError('临时解码失败')
                return {'segments': [{'words': [{'start': 0.0, 'end': 1.2, 'word': source['name'] + '原话'}]}]}

            Worker(wf, recognize=fake_recognize).run_once()
            after_partial = wf.get_preparation(prep['id'])
            self.assertEqual(after_partial['state'], 'recognized')
            self.assertEqual(len(after_partial['candidates']), 1)
            self.assertEqual(after_partial['sources'][0]['stage'], 'done')
            self.assertEqual(after_partial['sources'][1]['stage'], 'failed')

            fake_meta = SimpleNamespace(video_tracks=[SimpleNamespace(
                duration=2000, width=544, height=960, frame_rate=20,
                color_primaries='BT.709', bit_depth=8, format='AVC'
            )])
            with patch('review_engine.tasks.MediaInfo.parse', return_value=fake_meta), \
                 patch.object(TaskEditor, '_template', return_value='__FIXTURE__'):
                editor = TaskEditor(wf, threading.RLock())
                try:
                    st = editor.state(prep['id'])
                    st['state']['decisions']['01'] = 'keep'
                    editor.save(prep['id'], st)
                    fail_b = False
                    calls.clear()
                    wf.retry(prep['id'])
                    Worker(wf, recognize=fake_recognize).run_once()
                    self.assertEqual(calls, ['b.mp4'])
                    fixture, _, _ = editor.session(prep['id'])
                    self.assertEqual(len(fixture['sources']), 2)
                    self.assertEqual(len(fixture['clips']), 2)
                    self.assertEqual(editor.state(prep['id'])['state']['decisions'], {'01': 'keep'})
                finally:
                    editor.close()

    def test_semantic_director_blocks_fillers_and_unreviewed_typos_and_skips_decompose(self):
        from review_engine import rea_agent as agent
        words_list = ['pinbar', '那', '这是', '什么', '是', '运线', '大阳线', '火车', '一半', '找机会']
        plan = dict(
            agentIdentity={}, reviewNote='', visualLanguage=visual_language.REVISION,
            speech=[[[i * 300, (i + 1) * 300, w] for i, w in enumerate(words_list)]],
            captions=[[0, 1500, 'pinbar那这是什么是运线'], [1500, 3000, '大阳线火车一半找机会']],
        )
        m = director.ground(plan, [dict(role='并列要点', quote='pinbar那这是什么是运线大阳线火车一半找机会', phrases=['找机会'])])[0][0]
        opts = director.label_options(plan, m)
        texts = {o['text'] for o in opts}
        self.assertNotIn('这是', texts)
        self.assertNotIn('什么', texts)
        self.assertNotIn('运线', texts)
        self.assertNotIn('火车一半', texts)
        self.assertFalse(director.substantive_phrase('这是'))
        self.assertFalse(director.substantive_phrase('什么'))
        self.assertTrue(director.substantive_phrase('找机会'))
        with self.assertRaisesRegex(ValueError, '因果步骤'):
            director.row_from_choice(plan, m, dict(kind='parallel', labels=['这是', '找机会'], reason='bad'),
                                     [dict(choice='这是', span=[2, 2]), dict(choice='找机会', span=[9, 9])])

        plan_clean = dict(
            agentIdentity={}, reviewNote='', visualLanguage=visual_language.REVISION,
            speech=[[[0, 500, '空单'], [500, 1000, '割掉'], [1000, 1500, '往上串']]],
            captions=[[0, 1500, '空单割掉往上串']],
        )
        responses = [
            dict(moments=[dict(role='机制演示', quote='空单割掉往上串', phrases=['空单', '割掉', '往上串'])]),
            dict(m0=dict(kind='diagram', steps=dict(subject='空单', action='割掉', result='往上串'), reason='因果')),
        ]
        streams = [io.BytesIO(json.dumps(dict(message=dict(content=json.dumps(r)), done_reason='stop')).encode()) for r in responses]
        context = dict(revision='test', handbookSHA256='test', referenceSHA256={},
                       boundary='b', rules=['## 4 搭配'],
                       references=[dict(name='ref', recipe='r', techniques=[
                           dict(id='t1', name='a', supports=['diagram'], frames=[0, 10], observation='obs1'),
                           dict(id='t2', name='b', supports=['burst'], frames=[10, 20], observation='obs2'),
                       ])])
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            picture = folder / 'frame.jpg'
            picture.write_bytes(b'img')
            with patch.object(agent, 'identity', return_value={}), \
                 patch.object(agent, 'analysis_source', side_effect=AssertionError('must not transcode dead analysis-input')), \
                 patch.object(agent, 'run_cli', side_effect=AssertionError('must not run dead decompose')), \
                 patch.object(agent, 'frame_at', return_value=(picture, dict(highConfidenceFaces=0))), \
                 patch.object(agent.OPENER, 'open', side_effect=streams), \
                 patch.object(director.edit_guidance, 'load', return_value=context):
                result = director.propose(plan_clean, folder, lambda _: None, threading.RLock())
            self.assertEqual([n['type'] for n in result['nodes']], ['diagram'])
            focused = director._focused_guidance(context, plan_clean, {'m0': ['diagram', 'plain']})
            self.assertEqual([t['id'] for t in focused['references'][0]['techniques']], ['t1'])

    def test_splice_fade_filter_only_marks_internal_cut_boundaries(self):
        self.assertEqual(stage03_media.splice_fade_filter(0, 1, 5.0), '')
        self.assertEqual(stage03_media.splice_fade_filter(0, 2, 0.05), '')
        self.assertEqual(stage03_media.splice_fade_filter(0, 3, 2.0), 'afade=t=out:st=1.995000:d=0.005')
        self.assertEqual(stage03_media.splice_fade_filter(1, 3, 2.0), 'afade=t=in:st=0:d=0.005,afade=t=out:st=1.995000:d=0.005')
        self.assertEqual(stage03_media.splice_fade_filter(2, 3, 2.0), 'afade=t=in:st=0:d=0.005')

    def test_finishing_reuses_v8_semantic_plan_across_presentation_option_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / 'clip.mp4'
            src.write_bytes(b'video-bytes')
            fp = dict(path=str(src.resolve()), name='clip.mp4', size=src.stat().st_size,
                      mtime_ns=src.stat().st_mtime_ns, edge_sha256='abc123')
            store = root / 'review.sqlite3'
            fixture = dict(taskId='prep-1', taskName='t', words=[[0, 0, 1000, '空单', 's1']], clips=[], sources={}, wave=[])
            finish = Finishing(store, threading.RLock(), fixture)
            try:
                base_plan = dict(
                    template='zoey-seven-v3', projectName='p', title='title',
                    source=fp, duration=1000, ranges=[{'sourceStart': 0, 'sourceEnd': 1000, 'targetStart': 0}],
                    speech=[[(0, 1000, '空单')]], captions=[[0, 1000, '空单']],
                    risk=['r1', 'r2'], reviewNote='', confirmedAt='now',
                    agentIdentity={'engine': 'rea-video-agent-v8-grounded-scenes'},
                    transcriptReview={'schema': 1, 'numbers': [], 'terms': []},
                )
                opts_a = dict(mode='ai', showTitle=False, engine='rea-video-agent-v8-grounded-scenes')
                opts_b = dict(mode='ai-muted', showTitle=True, engine='rea-video-agent-v8-grounded-scenes')
                with finish.db() as db:
                    for cid, opts in (('cut-a', opts_a), ('cut-b', opts_b)):
                        db.execute("INSERT INTO cuts(id,clip,ver,created,options,base,phase,status) VALUES(?,'01',1,0,?,?,'等待','queued')",
                                   (cid, json.dumps(opts), json.dumps(base_plan)))
                calls = []
                def fake_propose(plan, folder, update, lock):
                    calls.append(plan['showTitle'])
                    return dict(nodes=[dict(type='opening', first=0, last=0, start=0, end=1000, quote='空单', reason='r', labels=[], enabled=True, position='auto', decoration='glow')],
                                agent=dict(summary='开场包装', model='qwen3.5:9b'), modelSeconds=42.0)

                with patch('review_engine.finishing.fingerprint', return_value=fp), \
                     patch('review_engine.finishing.color_conversion.prepare'), \
                     patch('review_engine.finishing.rea_agent.propose', side_effect=fake_propose), \
                     patch('review_engine.finishing.zoey_media.locate'), \
                     patch('review_engine.finishing.zoey_media.render'):
                    finish._render('cut-a')
                    finish._render('cut-b')

                self.assertEqual(len(calls), 1)
                with finish.db() as db:
                    plan_b = json.loads(db.execute("SELECT plan FROM cuts WHERE id='cut-b'").fetchone()[0])
                self.assertTrue(plan_b['agent']['cached'])
                self.assertFalse(plan_b['nodes'][0]['enabled'])
            finally:
                finish.pool.shutdown(wait=True)

    def test_worker_unloads_ollama_before_whisper_and_releases_lock_between_batches(self):
        from pipeline import highlight_windows, highlights
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / 'a.mp4'
            src.write_bytes(b'video')
            wf = Workflow(root)
            wf.create_preparation({'paths': [str(src)], 'targetDuration': {'min': 20, 'max': 40}})
            lock = threading.RLock()
            events = []

            def fake_recognize(r, s, progress):
                events.append('recognize')
                return {'segments': [{'words': [
                    {'start': i * 10.0, 'end': i * 10.0 + 9.0, 'word': '完整观点。'} for i in range(4)
                ]}]}

            worker = Worker(wf, recognize=fake_recognize, screen=highlights.select_highlights, resource_lock=lock)
            # Trigger the real select_highlights -> screen branch while mocking Ollama HTTP.
            lock_state_during_screen = []
            interleaved_stage02_ok = []

            def fake_local(path, payload=None, timeout=180, lock=None):
                if path == '/api/tags':
                    return {'models': [{'name': highlights.MODEL}]}
                # Prove Worker is not holding resource_lock outside the HTTP call itself.
                def probe():
                    acquired = lock.acquire(blocking=False)
                    if acquired:
                        lock.release()
                    interleaved_stage02_ok.append(acquired)
                t = threading.Thread(target=probe)
                t.start()
                t.join()
                lock_state_during_screen.append(lock is not None)
                return {'message': {'content': json.dumps({'highlights': []})}}

            with patch('pipeline.workflow.unload_model', side_effect=lambda: events.append('unload')), \
                 patch('pipeline.highlights._local', side_effect=fake_local):
                worker.run_once()

            self.assertEqual(events, ['unload', 'recognize'])
            self.assertTrue(lock_state_during_screen and all(lock_state_during_screen))
            self.assertTrue(interleaved_stage02_ok and all(interleaved_stage02_ok))

    def test_scan_geometry_downscales_wide_frames_in_ffmpeg(self):
        from review_engine import face_protection
        cmds = []

        class FakeProc:
            def __init__(self, frames_bytes):
                self.stdout = io.BytesIO(frames_bytes)
            def wait(self):
                return 0
            def poll(self):
                return 0

        # 1080x1920 -> downscaled to 560x996 in FFmpeg (yuv420p = 560*996*3//2 bytes per frame)
        dw, dh = 560, 996
        frame = b'\x80' * (dw * dh * 3 // 2)
        def fake_popen(cmd, stdout=None):
            cmds.append(cmd)
            return FakeProc(frame)

        with patch('review_engine.face_protection.subprocess.Popen', side_effect=fake_popen), \
             patch('review_engine.face_protection.boxes', return_value=[]):
            frames, cuts = face_protection.scan_geometry('fake.mp4', 1080, 1920, object())
        self.assertEqual(len(frames), 1)
        self.assertEqual(cuts, [])
        self.assertTrue(any('scale=560:996:flags=bilinear' in arg for arg in cmds[0]))


if __name__ == '__main__':
    unittest.main()
