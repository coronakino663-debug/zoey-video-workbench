import copy
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

from pipeline import processing_progress as p
from pipeline.recognition import run_with_progress
from pipeline.workflow import Workflow
from review_engine.finishing import Finishing


class ProgressTest(unittest.TestCase):
    def test_percent_only_changes_on_observed_events_and_never_completes_early(self):
        first=p.advance(None,'analysis','转写',phase='transcribe',completed=30,total=100,at=10)
        self.assertEqual(p.view(first,at=10)['percent'],22)
        self.assertEqual(p.view(first,at=900)['percent'],22)
        end=p.advance(first,'analysis','筛选完成',phase='screen',completed=10,total=10,at=910)
        self.assertEqual(end['percent'],98)
        self.assertEqual(p.finish(end,False,at=912)['percent'],98)
        self.assertEqual(p.finish(end,True,at=912)['percent'],100)

    def test_batch_eta_wait_exclusion_and_overrun(self):
        initial=p.advance(None,'analysis','高光筛选',phase='screen',completed=0,total=10,at=0)
        self.assertIsNone(p.view(initial,at=5)['eta_seconds'])
        one=p.advance(initial,'analysis','高光筛选',phase='screen',completed=2,total=10,at=20)
        self.assertEqual(p.view(one,at=20)['eta_seconds'],85)
        wait=p.advance(one,'analysis','等待模型',waiting=True,at=21)
        self.assertIsNone(p.view(wait,at=100)['eta_seconds'])
        resume=p.advance(wait,'analysis','高光筛选',phase='screen',at=121)
        self.assertEqual(resume['phase_started'],100)
        self.assertEqual(p.view(resume,at=121)['elapsed_seconds'],21)
        self.assertEqual(p.view(resume,at=300)['estimate_state'],'overrun')
        self.assertIsNone(p.view(resume,at=300)['eta_seconds'])

    def test_multisource_scope_and_legacy_active_task(self):
        progress=p.advance(None,'analysis','高光筛选',phase='screen',completed=0,total=4,at=0)
        progress=p.advance(progress,'analysis','高光筛选',phase='screen',completed=1,total=4,at=10)
        prep=dict(state='recognizing',sources=[dict(processing=progress,stage='筛选'),dict(stage='queued')])
        value=p.analysis_view(prep,at=10)
        self.assertEqual(value['percent'],34)
        self.assertEqual(value['eta_scope'],'source')
        self.assertIn('素材 1/2',value['phase'])
        self.assertIsNone(p.analysis_view(dict(state='recognized',sources=[])))
        self.assertIsNone(p.analysis_view(dict(state='recognizing',stage='旧版转写',sources=[{}]))['percent'])
        self.assertTrue(p.analysis_view(dict(state='queued',sources=[]))['waiting'])

    def test_historical_render_eta_uses_matching_mode_and_excludes_queue_wait(self):
        history=dict(kind='render',status='done',elapsed=120,workload=30000,profile='rea|ai')
        current=p.advance(None,'render','准备确认稿',workload=30000,profile='rea|ai',at=100)
        self.assertEqual(p.view(current,[history],at=130)['eta_seconds'],90)
        wrong=dict(history,profile='|manual',elapsed=10)
        self.assertIsNone(p.view(current,[wrong],at=130)['eta_seconds'])
        wait=p.advance(current,'render','等待模型',waiting=True,at=130)
        resume=p.advance(wait,'render','AI 摘选',at=230)
        self.assertEqual(p.view(resume,[history],at=230)['eta_seconds'],90)

    def test_running_version_not_unrelated_historical_cut(self):
        row=dict(id='new',clip='02',ver=2,status='running',phase='渲染',elapsed=0,base='{}',options='{}')
        old=dict(row,id='old',ver=1,status='failed')
        record=p.advance(None,'render','渲染',at=0)
        value=p.rendering_view([old,row],{'02':2},{'new':record},at=20)
        self.assertEqual(value['percent'],80)
        self.assertIn('片段 02',value['phase'])
        self.assertIsNone(p.rendering_view([row],{'02':3},{'new':record},at=20))

    def test_persistence_retry_and_restart_reset_previous_attempt(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);source=root/'test.mp4';source.write_bytes(b'unit fixture')
            wf=Workflow(root);prep=wf.create_preparation(dict(paths=[str(source)]));sid=prep['sources'][0]['id']
            wf.claim_job()
            wf.update_progress(prep['id'],sid,'高光筛选',processing=dict(phase='screen',completed=4,total=5))
            restored=Workflow(root)
            self.assertEqual(restored.get_preparation(prep['id'])['sources'][0]['processing']['percent'],90)
            restored.recover()
            recovered=restored.get_preparation(prep['id'])
            self.assertEqual(recovered['state'],'queued')
            self.assertNotIn('processing',recovered['sources'][0])
            wf.update_progress(prep['id'],sid,'转写')
            wf.finish_job(dict(id=1,kind='recognize',target_id=prep['id']),'failed')
            retried=wf.retry(prep['id'])
            self.assertEqual(retried['sources'][0]['stage'],'queued')
            self.assertNotIn('processing',retried['sources'][0])
            self.assertEqual(source.read_bytes(),b'unit fixture')

    def test_cut_progress_is_persisted_and_failure_does_not_report_100(self):
        with tempfile.TemporaryDirectory() as folder:
            finish=Finishing.__new__(Finishing);finish.store=Path(folder)/'review.sqlite3';finish.check_task=lambda:None
            with sqlite3.connect(finish.store) as db:
                db.executescript('CREATE TABLE cuts(id TEXT, phase TEXT);CREATE TABLE cut_progress(id TEXT PRIMARY KEY,body TEXT);INSERT INTO cuts VALUES("cut","");')
            finish._progress('cut','准备确认稿');finish._progress('cut','自动跟踪主讲位置、遮挡旁人并渲染')
            with finish.db() as db:
                finish._finish_progress(db,'cut',False)
            with finish.db() as db:
                result=json.loads(db.execute('SELECT body FROM cut_progress').fetchone()[0])
                self.assertEqual(result['percent'],80)
                self.assertEqual(result['status'],'failed')

    def test_asr_child_progress_and_failure_propagation(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'progress.json';events=[]
            command=[sys.executable,'-c',"import pathlib,sys,time;pathlib.Path(sys.argv[1]).write_text('{\"completed\":50,\"total\":100}');time.sleep(1.1)",str(path)]
            result=run_with_progress(command,path,lambda label,**metadata:events.append(metadata),timeout=5)
            self.assertEqual(result.returncode,0)
            self.assertEqual(events[0]['processing']['completed'],50)
            result=run_with_progress([sys.executable,'-c','import sys;sys.exit(3)'],path,lambda *a,**kw:None,timeout=5)
            self.assertEqual(result.returncode,3)
            self.assertFalse(path.exists())


if __name__=='__main__':unittest.main()
