import json
import copy
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pipeline.workflow import Workflow,Worker
from pipeline.highlights import select_highlights
from review_engine.tasks import TaskEditor,make_fixture,blank_state,validate_state
from review_engine.finishing import frozen_plan,source_units


class TaskEditorTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.wf=Workflow(self.root)
        self.paths=[]
        for name in ('a.mp4','b.mp4'):
            p=self.root/name;p.write_bytes(b'isolated-test-source-'+name.encode());self.paths.append(str(p))
        def recognize(root,source,progress):
            return {'segments':[{'words':[{'start':0,'end':1,'word':'先核对前提'}, {'start':1,'end':2,'word':'再解释结果'}]}]}
        self.recognize=recognize
        self.meta=patch('review_engine.tasks.MediaInfo.parse',return_value=SimpleNamespace(video_tracks=[SimpleNamespace(duration=2000,width=544,height=960,frame_rate=20,color_primaries='BT.709',bit_depth=8,format='AVC')]))
        self.meta.start()

    def tearDown(self):
        self.meta.stop();self.temp.cleanup()

    def prepared(self,paths=None,screen=None):
        prep=self.wf.create_preparation({'paths':paths or self.paths,'name':'测试','theme':'复盘'})
        Worker(self.wf,recognize=self.recognize,screen=screen).run_once()
        return self.wf.get_preparation(prep['id'])

    def test_empty_ai_selection_preserves_complete_transcript_for_manual_review(self):
        prep=self.prepared(screen=lambda words,theme,progress:[])
        self.assertEqual(prep['state'],'recognized');self.assertTrue(prep['recognition_complete'])
        self.assertFalse(prep['candidates']);self.assertEqual(len(self.wf.transcript_words(prep['sources'][0])),2)
        fixture=make_fixture(self.wf,prep)
        self.assertEqual(len(fixture['clips']),2)
        self.assertTrue(all(c['method']=='原片全文 · 待人工初筛' for c in fixture['clips']))

    def test_one_source_displays_all_highlights_from_partial_screening(self):
        limit = {'min': 20, 'max': 40}
        prep = self.wf.create_preparation({'paths': self.paths[:1], 'name': '测试',
                                           'theme': '复盘', 'targetDuration': limit})
        worker = Worker(self.wf, recognize=self.recognize, screen=select_highlights)
        worker.recognize = lambda *_: {'segments': [{'words': [
            {'start': 30*i, 'end': 30*i+25, 'word': f'第{i+1}个独立案例。'} for i in range(3)
        ]}]}

        def select(words, theme, progress, target, directory, **kwargs):
            self.assertEqual(target, limit)
            progress('高光筛选有未完成区间', screening_incomplete=True, screening_note='测试区间待复核')
            return [dict(words=[w], start=w['start'], end=w['end'], theme=theme, label=w['text'],
                         why='完整', check='待核听', fillers=[]) for w in words]

        with patch('pipeline.workflow.unload_model'), patch('pipeline.highlight_cache.select', side_effect=select):
            worker.run_once()

        prep = self.wf.get_preparation(prep['id'])
        self.assertEqual(prep['state'], 'recognized')
        clips = make_fixture(self.wf, prep)['clips']
        self.assertEqual([c['label'] for c in clips], [f'第{i+1}个独立案例。' for i in range(3)])
        self.assertTrue(all(c['method'] == 'AI 初筛' and '测试区间待复核' in c['note'] for c in clips))

    def test_partial_source_can_retry_and_preserve_frozen_editor_and_old_card(self):
        def partial(words,theme,progress):
            progress('一批失败',screening_incomplete=True,screening_note='测试区间失败')
            return [dict(words=words[:1],start=words[0]['start'],end=words[0]['end'],
                         label='第一条',theme='主题',why='依据',check='核听',fillers=[])]
        prep=self.prepared(paths=self.paths[:1],screen=partial); pid=prep['id']
        original=prep['candidates'][0]
        template=patch.object(TaskEditor,'_template',return_value='__FIXTURE__')
        template.start();self.addCleanup(template.stop)
        editor=TaskEditor(self.wf,threading.RLock())
        self.addCleanup(editor.close)
        fixture,_,_=editor.session(pid)
        state=editor.state(pid);state['state']=self.confirmed(fixture,'01');editor.save(pid,state)
        self.assertTrue(json.loads(editor.page(pid))['hasFailedSources'])
        self.wf.retry(pid)
        def finish(words,theme,progress):
            # Include the existing cut again, then one recovered cut from the same source.
            return [dict(words=[w],start=w['start'],end=w['end'],label='重试',theme='主题',why='依据',check='核听',fillers=[]) for w in words]
        Worker(self.wf,recognize=lambda *_:self.fail('must reuse task transcript'),screen=finish).run_once()
        after=self.wf.get_preparation(pid)
        self.assertEqual(len(after['candidates']),2)
        self.assertEqual(after['candidates'][0],original)
        page=json.loads(editor.page(pid))
        self.assertFalse(page['hasFailedSources'])
        self.assertFalse(any('测试区间失败' in c['note'] for c in page['clips']))
        self.assertEqual(len(page['clips']),2)
        self.assertEqual(editor.state(pid)['state']['edits']['01'],state['state']['edits']['01'])

    def test_multiple_sources_have_distinct_word_ids_and_cannot_be_cross_spliced(self):
        fixture=make_fixture(self.wf,self.prepared())
        self.assertEqual(len(set(w[0] for w in fixture['words'])),4)
        state=blank_state(fixture)
        state['custom']=[dict(id='03',sourceId=fixture['clips'][0]['sourceId'],first=0,last=1000001)]
        with self.assertRaisesRegex(ValueError,'同一条原片'):validate_state(state,None,fixture)

    def test_failed_screening_retry_refreshes_open_fallback_without_erasing_review(self):
        for reviewed in (False,True):
            def fail(*args):raise ValueError('screen failed')
            prep=self.prepared(paths=self.paths[:1],screen=fail)
            self.assertEqual(prep['state'],'failed')
            with patch.object(TaskEditor,'_template',return_value='__FIXTURE__'):
                editor=TaskEditor(self.wf,threading.RLock())
            try:
                before=editor.state(prep['id'])
                if reviewed:
                    before['state']['decisions']['01']='keep';editor.save(prep['id'],before)
                self.wf.retry(prep['id'])
                self.assertFalse(self.wf.get_preparation(prep['id'])['recognition_complete'])
                Worker(self.wf,recognize=self.recognize).run_once()
                self.assertEqual(self.wf.get_preparation(prep['id'])['state'],'recognized')
                fixture,_,_=editor.session(prep['id']);after=editor.state(prep['id'])['state']
                self.assertEqual(len(fixture['clips']),2 if reviewed else 1)
                self.assertTrue(fixture['clips'][-1].get('originId'))
                if reviewed:self.assertEqual(after['decisions'],{'01':'keep'})
                self.assertEqual(len(editor.session(prep['id'])[0]['clips']),len(fixture['clips']))
            finally:editor.close()

    def confirmed(self,fixture,cid):
        c=next(c for c in fixture['clips'] if c['id']==cid);words=list(source_units(c,fixture))
        state=blank_state(fixture);state['focus']=cid;state['decisions'][cid]='keep'
        d=dict(name='测试',title='原话标题',copy='',keep={},heard={},fix={},first=words[0][0],last=words[-1][0],titleBasis=''.join(w[3] for w in words))
        state['edits'][cid]=dict(d=d,base=1,handoff=1,versions=[dict(id=1,parent=None,kind='确认',at='test',confirmed=True,d=copy.deepcopy(d))])
        return state

    def test_frozen_plan_selects_the_correct_source_and_immutable_history(self):
        fixture=make_fixture(self.wf,self.prepared());state=self.confirmed(fixture,'02')
        validate_state(state,None,fixture)
        plan=frozen_plan(state,'02',1,fixture)
        self.assertEqual(plan['source']['path'],str(Path(self.paths[1]).resolve()));self.assertEqual(plan['taskId'],fixture['taskId'])
        changed=copy.deepcopy(state);changed['edits']['02']['versions'][0]['d']['title']='overwrite'
        with self.assertRaisesRegex(ValueError,'历史版本'):validate_state(changed,state,fixture)

    def test_tasks_are_isolated_and_saving_uses_compare_and_swap(self):
        one=self.prepared();two=self.prepared()
        with patch.object(TaskEditor,'_template',return_value='__FIXTURE__'):
            editor=TaskEditor(self.wf,threading.RLock())
        try:
            first=editor.state(one['id']);second=editor.state(two['id'])
            first['state']['decisions']['01']='keep'
            self.assertEqual(editor.save(one['id'],first)['rev'],1)
            self.assertIsNone(editor.save(one['id'],first))
            self.assertEqual(editor.state(two['id']),second)
            self.assertNotEqual(editor.session(one['id'])[1],editor.session(two['id'])[1])
        finally:editor.close()

    def test_number_review_is_frozen_from_the_confirmed_version(self):
        self.recognize=lambda root,source,progress:{'segments':[{'words':[{'start':0,'end':1,'word':'5倍'}, {'start':1,'end':2,'word':'要回听'}]}]}
        fixture=make_fixture(self.wf,self.prepared());state=self.confirmed(fixture,'01')
        version=state['edits']['01']['versions'][0]
        with self.assertRaisesRegex(ValueError,'待核听'):frozen_plan(state,'01',1,fixture)
        idx=list(source_units(fixture['clips'][0],fixture))[0][0]
        version['d']['heard'][str(idx)]=True
        before=copy.deepcopy(state)
        plan=frozen_plan(state,'01',1,fixture)
        self.assertEqual(plan['transcriptReview']['numbers'],[dict(index=idx,original='5倍',text='5倍',heard=True,sourceStart=0,sourceEnd=1000)])
        self.assertEqual(state,before)

if __name__=='__main__':unittest.main()
