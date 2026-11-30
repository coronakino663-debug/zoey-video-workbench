import copy
import json
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from pipeline.workflow import Workflow, Worker, TaskDeleted, now, encode
from review_engine.tasks import TaskEditor


class TrashTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.wf=Workflow(self.root)
        self.original=self.root/'实拍原片.mp4';self.original.write_bytes(b'original immutable source')

    def create(self, name='任务'):
        return self.wf.create_preparation(dict(paths=[str(self.original)],name=name))

    def recognized(self,prep):
        with self.wf.db() as db:
            prep.update(state='recognized',recognition_complete=True)
            self.wf._save(db,prep)
            db.execute("UPDATE jobs SET state='done' WHERE target_id=?",(prep['id'],))
        folder=self.root/'data/task-workspaces'/prep['id'];folder.mkdir(parents=True)
        fixture=dict(taskId=prep['id'],taskName=prep['name'],clips=[dict(id='01',first=0,last=0,sourceId='source')],
                     words=[[0,0,1000,'原话','source']],sources={},wave=[])
        (folder/'fixture.json').write_text(json.dumps(fixture))
        return folder

    def editor(self):
        with patch.object(TaskEditor,'_template',return_value='__FIXTURE__'):
            editor=TaskEditor(self.wf,threading.RLock())
        self.addCleanup(editor.close)
        return editor

    def test_queued_delete_is_idempotent_and_does_not_touch_shared_source(self):
        a,b=self.create('A'),self.create('B');self.wf.trash(a['id']);first=self.wf.trashed()[0]['deleted_at']
        self.wf.trash(a['id'])
        self.assertEqual([p['id'] for p in self.wf.preparations()],[b['id']])
        self.assertEqual(self.wf.trashed()[0]['deleted_at'],first)
        with self.assertRaises(TaskDeleted):self.wf.get_preparation(a['id'])
        self.assertEqual(self.wf.claim_job()['target_id'],b['id'])
        self.assertEqual(self.original.read_bytes(),b'original immutable source')
        with self.assertRaises(ValueError):self.wf.trash('../outside')
        self.wf.restore(a['id']);self.assertEqual(len(self.wf.preparations()),2)

    def test_active_recognition_stops_without_recreating_task_and_restores_as_queued(self):
        prep=self.create();started=threading.Event();release=threading.Event()
        def recognize(root,source,progress):
            progress('本地语音转写');started.set();release.wait(5)
            progress('转写完成')
            return {'segments':[{'words':[{'word':'原话','start':0,'end':1}]}]}
        worker=Worker(self.wf,recognize=recognize);thread=threading.Thread(target=worker.run_once)
        thread.start();self.assertTrue(started.wait(3))
        try:
            self.assertTrue(self.wf.trash(prep['id'])['stopping'])
            with self.assertRaisesRegex(ValueError,'正在停止'):self.wf.restore(prep['id'])
        finally:release.set();thread.join(3)
        self.assertFalse(thread.is_alive());self.assertEqual(self.wf.preparations(),[])
        self.assertFalse(self.wf.trashed()[0]['stopping'])
        with self.wf.db() as db:self.assertEqual(db.execute('SELECT state FROM jobs').fetchone()[0],'cancelled')
        restored=self.wf.restore(prep['id']);self.assertEqual(restored['state'],'queued')
        self.assertEqual(restored['candidates'],[])

    def test_restart_never_resumes_trashed_jobs(self):
        prep=self.create();self.wf.claim_job();self.wf.trash(prep['id'])
        restarted=Workflow(self.root);restarted.recover()
        self.assertIsNone(restarted.claim_job());self.assertEqual(restarted.preparations(),[])
        self.assertFalse(restarted.trashed()[0]['stopping'])
        restarted.restore(prep['id']);self.assertEqual(restarted.claim_job()['target_id'],prep['id'])

    def test_editor_versions_generated_files_and_other_task_survive_restore(self):
        a,b=self.create('A'),self.create('B');folder=self.recognized(a);self.recognized(b)
        editor=self.editor();_,store,finish=editor.session(a['id'])
        saved=editor.state(a['id']);saved['state']['decisions']['01']='keep';editor.save(a['id'],saved)
        before=editor.state(a['id']);other=editor.state(b['id'])
        media=folder/'已生成预览.mp4';media.write_bytes(b'generated preview to restore')
        self.assertFalse(editor.trash(a['id'])['stopping'])
        with self.assertRaises(TaskDeleted):editor.save(a['id'],before)
        self.assertEqual(editor.state(b['id']),other)
        self.assertTrue(media.exists())
        editor.restore(a['id']);self.assertEqual(editor.state(a['id']),before)
        self.assertEqual(media.read_bytes(),b'generated preview to restore')

    def test_inflight_request_blocks_restore_until_it_returns(self):
        prep=self.create();self.recognized(prep);editor=self.editor()
        with self.wf.task_operation(prep['id']):
            editor.trash(prep['id'])
            with self.assertRaisesRegex(ValueError,'正在停止'):editor.restore(prep['id'])
        self.assertEqual(editor.restore(prep['id'])['id'],prep['id'])

    def test_active_render_cancels_at_next_phase_and_can_be_retried_after_restore(self):
        prep=self.create();self.recognized(prep);editor=self.editor();_,_,finish=editor.session(prep['id'])
        with finish.db() as db:db.execute("INSERT INTO cuts(id,clip,ver,status,phase) VALUES('cut','01',1,'queued','等待剪辑')")
        entered=threading.Event();release=threading.Event()
        def render(key):
            with finish.db() as db:db.execute("UPDATE cuts SET status='running' WHERE id=?",(key,))
            entered.set();release.wait(5);finish._progress(key,'自动跟踪主讲位置、遮挡旁人并渲染')
        with patch.object(finish,'_render',side_effect=render):
            thread=threading.Thread(target=finish.render,args=('cut',));thread.start();self.assertTrue(entered.wait(3))
            try:
                editor.trash(prep['id'])
                with self.assertRaisesRegex(ValueError,'正在停止'):editor.restore(prep['id'])
            finally:release.set();thread.join(3)
        self.assertFalse(thread.is_alive())
        with finish.db() as db:self.assertEqual(db.execute('SELECT status FROM cuts').fetchone()[0],'cancelled')
        editor.restore(prep['id'])
        with finish.db() as db:self.assertEqual(db.execute('SELECT status FROM cuts').fetchone()[0],'cancelled')

    def test_old_queued_render_and_draft_callbacks_cannot_restart_after_undo(self):
        prep=self.create();self.recognized(prep);editor=self.editor();_,_,finish=editor.session(prep['id'])
        with finish.db() as db:
            db.execute("INSERT INTO cuts(id,clip,ver,status,phase) VALUES('render','01',1,'queued','等待剪辑')")
            db.execute("INSERT INTO cuts(id,clip,ver,status,phase,draft,plan) VALUES('draft','01',1,'ready','待审片','running','{}')")
        editor.trash(prep['id']);editor.restore(prep['id'])
        with patch('review_engine.finishing.zoey_media.render') as render,patch.object(finish,'_make_draft') as draft:
            finish.render('render');finish.make_draft('draft')
            render.assert_not_called();draft.assert_not_called()
        with finish.db() as db:
            self.assertEqual(db.execute("SELECT status FROM cuts WHERE id='render'").fetchone()[0],'cancelled')
            self.assertEqual(db.execute("SELECT draft FROM cuts WHERE id='draft'").fetchone()[0],'failed')


    def test_late_cancellation_cannot_stop_a_new_retry_after_restore(self):
        prep=self.create();self.recognized(prep);editor=self.editor();_,_,finish=editor.session(prep['id'])
        with finish.db() as db:db.execute("INSERT INTO cuts(id,clip,ver,status,phase) VALUES('cut','01',1,'queued','等待剪辑')")
        editor.trash(prep['id']);editor.restore(prep['id'])
        with finish.db() as db:db.execute("UPDATE cuts SET status='queued',draft='running' WHERE id='cut'")
        finish._cancel_deleted('cut');finish._cancel_deleted('cut',draft=True)
        with finish.db() as db:self.assertEqual(tuple(db.execute('SELECT status,draft FROM cuts').fetchone()),('queued','running'))


if __name__=='__main__':unittest.main()
