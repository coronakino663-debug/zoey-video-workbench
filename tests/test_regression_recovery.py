import copy
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from pipeline import recognition
from pipeline.workflow import Workflow, Worker, fingerprint, transcript_words
from review_engine.finishing import source_units, frozen_plan
from review_engine.tasks import TaskEditor, make_fixture, blank_state, validate_state


class ManuscriptCompatibilityTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        src = Path(self.temp.name)/'source.mp4'
        src.write_bytes(b'isolated test source')
        self.fixture = dict(taskId='test', words=[[i,i*1000,(i+1)*1000,t,'s'] for i,t in enumerate(['这是','运','线','结束'])],
            sources={'s':dict(fingerprint=fingerprint(src))}, clips=[dict(id='01',sourceId='s',first=0,last=3)])
        self.draft = dict(name='项目',title='标题',copy='',first=0,last=3,keep={'2':True},fix={},heard={},titleBasis='这是运结束')

    def state(self,draft):
        state=blank_state(self.fixture);state['decisions']['01']='keep'
        state['edits']['01']=dict(d=copy.deepcopy(draft),base=1,handoff=1,
            versions=[dict(id=1,parent=None,at='original',kind='确认',confirmed=True,d=copy.deepcopy(draft))])
        return state

    def test_unmarked_legacy_deletions_keep_the_same_word_and_video_intervals(self):
        state=self.state(self.draft);before=copy.deepcopy(state)
        validate_state(state,state,self.fixture)
        plan=frozen_plan(state,'01',1,self.fixture)
        self.assertEqual(plan['ranges'],[dict(sourceStart=0,sourceEnd=2000,targetStart=0),dict(sourceStart=3000,sourceEnd=4000,targetStart=2000)])
        self.assertEqual(''.join(w[2] for g in plan['speech'] for w in g),'这是运结束')
        self.assertEqual(state,before)

    def test_new_grouping_and_old_versions_coexist_and_restore_without_rewriting(self):
        state=self.state(self.draft)
        new=dict(self.draft,unitRevision='v2',keep={},fix={'1':'孕线'},heard={'1':True},titleBasis='这是孕线结束')
        state['edits']['01']['versions'].append(dict(id=2,parent=1,at='new',kind='确认',confirmed=True,d=copy.deepcopy(new)))
        state['edits']['01'].update(d=copy.deepcopy(new),base=2,handoff=2)
        before=copy.deepcopy(state)
        validate_state(state,state,self.fixture)
        plan=frozen_plan(state,'01',2,self.fixture)
        self.assertEqual(''.join(w[2] for g in plan['speech'] for w in g),'这是孕线结束')
        state['edits']['01'].update(d=copy.deepcopy(self.draft),base=1,handoff=1)
        validate_state(state,before,self.fixture)
        self.assertEqual(frozen_plan(state,'01',1,self.fixture)['duration'],3000)
        self.assertEqual(state['edits']['01']['versions'],before['edits']['01']['versions'])
        bad=copy.deepcopy(state);bad['edits']['01']['versions'][0]['d']['unitRevision']='v2'
        with self.assertRaises(ValueError):validate_state(bad,state,self.fixture)

    def test_unknown_grouping_and_old_interior_ids_cannot_be_used_with_new_grouping(self):
        for revision in ('future',[], 'v2'):
            state=self.state(dict(self.draft,unitRevision=revision))
            with self.assertRaises(ValueError):validate_state(state,None,self.fixture)


class RetryTranscriptTest(unittest.TestCase):
    def test_recovered_source_without_highlights_adds_full_text_and_preserves_review(self):
        # Recover the first source after the second has already been reviewed.
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for name in ('a.mp4','b.mp4'):(root/name).write_bytes(name.encode())
            wf=Workflow(root);prep=wf.create_preparation(dict(paths=[str(root/'a.mp4'),str(root/'b.mp4')]))
            failing=True
            def recognize(r,s,progress):
                if failing and s['name']=='a.mp4':raise ValueError('temporary failure')
                return dict(segments=[dict(words=[dict(start=0,end=2,word='完整表达')])])
            def screen(words,theme,progress):
                if words[0]['source'].endswith('a.mp4'):return []
                return [dict(words=words,label='高光',theme='主题',why='理由',check='核听',start=0,end=2,fillers=[])]
            Worker(wf,recognize=recognize,screen=screen).run_once()
            meta=SimpleNamespace(video_tracks=[SimpleNamespace(duration=2000,width=544,height=960,frame_rate=20,color_primaries='BT.709',bit_depth=8,format='AVC')])
            with patch('review_engine.tasks.MediaInfo.parse',return_value=meta),patch.object(TaskEditor,'_template',return_value='__FIXTURE__'):
                editor=TaskEditor(wf,threading.RLock())
                try:
                    st=editor.state(prep['id']);st['state']['decisions']['01']='keep';editor.save(prep['id'],st)
                    old_fixture=copy.deepcopy(editor.session(prep['id'])[0])
                    failing=False;wf.retry(prep['id']);Worker(wf,recognize=recognize,screen=screen).run_once()
                    fixture,_,_=editor.session(prep['id']);updated=editor.state(prep['id'])
                    self.assertEqual(len(fixture['sources']),2)
                    self.assertEqual(len(fixture['clips']),2)
                    self.assertEqual(fixture['clips'][0],old_fixture['clips'][0])
                    self.assertEqual(fixture['clips'][1]['method'],'原片全文 · 待人工初筛')
                    self.assertEqual([w[0] for w in fixture['words']],[0,1000000])
                    self.assertEqual(updated['state']['decisions'],{'01':'keep'})
                    self.assertEqual(editor.state(prep['id']),updated)
                    self.assertIsNone(editor.save(prep['id'],st))  # stale pre-retry browser
                finally:editor.close()
                again=TaskEditor(wf,threading.RLock())
                try:
                    self.assertEqual(again.state(prep['id']),updated)
                    self.assertEqual(len(again.session(prep['id'])[0]['clips']),2)
                finally:again.close()

    def test_new_task_transcript_does_not_replace_old_task_word_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);src=root/'source.mp4';src.write_bytes(b'unchanged')
            wf=Workflow(root)
            a=wf.create_preparation(dict(paths=[str(src)]));source=a['sources'][0]
            old=transcript_words(dict(segments=[dict(words=[dict(start=0,end=2,word='旧词')])]),source)
            wf.save_transcript(source,old)  # database from before task snapshots existed
            with wf.db() as db:
                a['sources'][0]['transcript_ready']=True;wf._save(db,a)
            b=wf.create_preparation(dict(paths=[str(src)]))
            new=transcript_words(dict(segments=[dict(words=[dict(start=0,end=1,word='新'),dict(start=1,end=2,word='词')])]),source)
            wf.save_transcript(b['sources'][0],new,b['id'])
            self.assertEqual(wf.transcript_words(a['sources'][0],a['id']),old)
            self.assertEqual(wf.transcript_words(b['sources'][0],b['id']),new)
            with self.assertRaisesRegex(ValueError,'不能覆盖'):wf.save_transcript(b['sources'][0],old,b['id'])
            self.assertEqual(wf.transcript_words(b['sources'][0],b['id']),new)

    def test_screen_retry_reuses_task_transcript_even_when_recognizer_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);src=root/'source.mp4';src.write_bytes(b'source')
            wf=Workflow(root);p=wf.create_preparation(dict(paths=[str(src)]))
            old=lambda *args:dict(segments=[dict(words=[dict(start=0,end=2,word='已核对的旧原话')])])
            def fail(*args):raise ValueError('screen failed')
            Worker(wf,recognize=old,screen=fail).run_once()
            source=wf.get_preparation(p['id'])['sources'][0];before=wf.transcript_words(source,p['id'])
            wf.retry(p['id'])
            with patch('pipeline.recognition.recognize_source',side_effect=AssertionError('must not re-transcribe reviewed words')) as recognizer:
                Worker(wf,recognize=recognizer,screen=lambda *args:[]).run_once()
            self.assertEqual(recognizer.call_count,0)
            self.assertEqual(wf.transcript_words(source,p['id']),before)


class RecognitionCacheTest(unittest.TestCase):
    def test_cache_separates_models_prompts_and_weight_revisions_preserving_legacy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/'source.mp4';source.write_bytes(b'source')
            item=dict(id='s',**fingerprint(source));cache=root/'data/recognition-cache/s';cache.mkdir(parents=True)
            legacy=json.dumps(dict(fingerprint=fingerprint(source),transcript={'text':'old'},model='whisper-small-mlx'))
            (cache/'transcript.json').write_text(legacy);(cache/'audio.wav').write_bytes(b'isolated audio')
            for name,folder in recognition.WHISPER_CANDIDATES:
                model=root/'models/huggingface/hub'/folder; (model/'refs').mkdir(parents=True)
                (model/'refs/main').write_text('revision-a');(model/'snapshots/revision-a').mkdir(parents=True)
                (model/'snapshots/revision-a/config.json').write_text('{}')
            calls=[]
            def run(command,path,progress,env=None):
                calls.append((command[3],env['WORKBENCH_ASR_PROMPT']))
                Path(command[4]).write_text(json.dumps(dict(segments=[dict(words=[dict(start=0,end=1,word='真实转写')])],text='真实转写')))
                return SimpleNamespace(returncode=0)
            def recognize(model,prompt):
                with patch.dict(os.environ,{'WORKBENCH_WHISPER_MODEL':model,'WORKBENCH_ASR_PROMPT':prompt}):
                    return recognition.recognize_source(root,item,lambda *a,**kw:None)
            with patch.dict(os.environ,{},clear=True),patch.object(recognition.subprocess,'run',return_value=SimpleNamespace(stderr='Duration: 00:00:01 Video: AVC Audio: AAC',returncode=0)),patch.object(recognition,'run_with_progress',side_effect=run):
                a=recognize('whisper-small-mlx','A');self.assertEqual(len(calls),1)
                self.assertEqual(recognize('whisper-small-mlx','A'),a);self.assertEqual(len(calls),1)
                b=recognize('whisper-large-v3-turbo','A');self.assertEqual(len(calls),2);self.assertEqual(b['model'],'whisper-large-v3-turbo')
                recognize('whisper-large-v3-turbo','B');self.assertEqual(len(calls),3)
                recognize('whisper-small-mlx','A');self.assertEqual(len(calls),3)
                model=root/'models/huggingface/hub/models--mlx-community--whisper-large-v3-turbo'
                (model/'snapshots/revision-b').mkdir();(model/'snapshots/revision-b/config.json').write_text('{}');(model/'refs/main').write_text('revision-b')
                recognize('whisper-large-v3-turbo','B');self.assertEqual(len(calls),4)
            self.assertEqual((cache/'transcript.json').read_text(),legacy)
            self.assertEqual(len(list((cache/'whisper').glob('*/transcript.json'))),4)


if __name__=='__main__':unittest.main()
