"""Exercise new HTTP contracts against an isolated temporary SQLite store."""
import http.client
import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

from pipeline.workflow import Workflow, Worker
from server.app import Handler


class QuietHandler(Handler):
    def log_message(self, *args):
        pass


class WorkflowHTTPTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)
        self.source = self.root / 'test.MOV'
        self.source.write_bytes(b'HTTP workflow fixture, never render')
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), QuietHandler)
        self.server.workflow = Workflow(self.root)
        self.server.worker = Worker(self.server.workflow, lambda *args: {'segments':[{'words':[
            {'word':'真实原话。','start':0.,'end':2.}]}]})
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join()
        self.folder.cleanup()

    def request(self, path, body=None, origin='http://127.0.0.1:8765'):
        conn = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)
        headers = {'Host':'127.0.0.1:8765', 'Origin':origin}
        if body is not None:
            headers['Content-Type'] = 'application/json'
        conn.request('POST' if body is not None else 'GET', path,
                     json.dumps(body).encode() if body is not None else None, headers)
        response = conn.getresponse(); value = json.loads(response.read()); status = response.status
        conn.close(); return status, value

    def test_import_edit_confirm_list_and_production_blocker(self):
        status, prep = self.request('/api/preparations', {'paths':[str(self.source)]})
        self.assertEqual(status,202)
        self.assertEqual(self.request('/api/projects')[1], [])
        self.server.worker.run_once()
        prep = self.request('/api/preparations')[1][0]
        card = prep['candidates'][0]
        base = f"/api/preparations/{prep['id']}/candidates/{card['id']}"
        self.assertEqual(self.request(base+'/confirm', {})[0],400)
        edit = dict(revision=card['revision'], edit_version=0, title='人工核对标题', keep_ids=[w['id'] for w in card['words']])
        status, saved = self.request(base+'/review',edit)
        self.assertEqual(status,200)
        self.assertEqual(self.request('/api/projects')[1], [])
        confirm = dict(edit, acknowledged=True, review_token=saved['review_token'])
        status, project = self.request(base+'/confirm', confirm)
        self.assertEqual(status,201)
        self.assertEqual(self.request(base+'/confirm',confirm)[1]['id'], project['id'])
        self.server.worker.run_once()
        projects = self.request('/api/projects')[1]
        self.assertEqual(len(projects),1)
        self.assertEqual(projects[0]['status'],'needs_review')
        self.assertEqual(projects[0]['outputs'],[])
        self.assertFalse((self.root/'outputs').exists())

    def test_progress_poll_is_compact_persisted_and_read_only(self):
        _,prep=self.request('/api/preparations', {'paths':[str(self.source)]})
        sid=prep['sources'][0]['id'];pid=prep['id']
        queued=self.request('/api/task-list')[1][0]
        self.assertTrue(queued['processing']['waiting'])
        self.assertNotIn('candidates',queued)
        self.assertNotIn('path',queued['sources'][0])
        self.server.workflow.update_progress(pid,sid,'高光筛选',processing=dict(phase='screen',completed=2,total=4))
        before=self.server.workflow.get_preparation(pid)
        one=self.request('/api/task-list')[1][0]
        two=self.request('/api/task-list')[1][0]
        self.assertEqual(one['processing']['percent'],79)
        self.assertEqual(two['processing']['percent'],79)
        self.assertEqual(self.server.workflow.get_preparation(pid),before)
        self.assertIn('candidates',self.request('/api/preparations')[1][0])

    def test_task_delete_restore_and_stale_page_are_protected(self):
        from unittest.mock import patch
        from review_engine.tasks import TaskEditor
        with patch.object(TaskEditor,'_template',return_value='__FIXTURE__'):
            self.server.review=TaskEditor(self.server.workflow,threading.RLock())
        self.addCleanup(self.server.review.close)
        _,prep=self.request('/api/preparations', {'paths':[str(self.source)]})
        base='/api/preparations/'+prep['id']
        self.assertEqual(self.request(base+'/trash',{})[0],400)
        self.assertEqual(self.request(base+'/trash',{'confirmed':True},origin='https://example.com')[0],403)
        self.assertEqual(self.request(base+'/trash',{'confirmed':True})[0],200)
        self.assertEqual(self.request('/api/task-list')[1],[])
        trash=self.request('/api/task-trash')[1]
        self.assertEqual(trash[0]['id'],prep['id'])
        self.assertNotIn('path',trash[0]['sources'][0])
        self.assertEqual(self.request('/task/'+prep['id']+'/state')[0],410)
        self.assertEqual(self.request('/task/'+prep['id']+'/state',{'rev':0,'state':{}})[0],410)
        self.assertEqual(self.request(base+'/trash',{'confirmed':True})[0],200)
        self.assertEqual(self.request(base+'/restore',{'confirmed':True})[0],200)
        self.assertEqual(len(self.request('/api/task-list')[1]),1)
        self.assertEqual(self.request('/api/task-trash')[1],[])
        self.assertTrue(self.source.exists())

    def test_invalid_import_and_cross_origin_are_rejected(self):
        self.assertEqual(self.request('/api/preparations',{'paths':[]})[0],400)
        self.assertEqual(self.request('/api/preparations',{'paths':[str(self.source)]},origin='https://example.com')[0],403)
        self.assertEqual(self.request('/api/preparations')[1],[])

    def test_landscape_preflight_and_missing_choice_do_not_queue_work(self):
        from unittest.mock import patch
        from pipeline.media_inputs import source_key
        from pipeline.workflow import fingerprint
        report=dict(key=source_key(fingerprint(self.source)),name=self.source.name,
                    orientation='landscape',width=1920,height=1080)
        self.server.workflow.inspect_source=lambda _:report
        with patch('pipeline.media_inputs.inspect_paths',return_value=[report]):
            self.assertEqual(self.request('/api/inspect-sources',{'paths':[str(self.source)]})[1]['sources'],[report])
        status,error=self.request('/api/preparations',{'paths':[str(self.source)]})
        self.assertEqual(status,409);self.assertEqual(error['code'],'framing_required')
        self.assertEqual(self.request('/api/preparations')[1],[])
        status,prep=self.request('/api/preparations',dict(paths=[str(self.source)],mediaChoices={report['key']:'landscape'}))
        self.assertEqual(status,202)
        self.assertEqual(prep['sources'][0]['media']['framing'],'landscape')


if __name__ == '__main__':
    unittest.main()
