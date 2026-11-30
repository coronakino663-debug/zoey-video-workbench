import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pipeline.stage03 import build_plan, enqueue, versions
from pipeline.workflow import Workflow, Worker


class LiveCutTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.wf=Workflow(self.root)
        src=self.root/'test.mp4'
        src.write_bytes(b'fixture')
        p=self.wf.create_preparation(dict(paths=[str(src)]))
        worker=Worker(self.wf,lambda *args:{'segments':[{'words':[
            dict(start=1,end=2,word='仓位'),dict(start=2,end=2.5,word='嗯'),dict(start=2.5,end=4,word='止损')]}]})
        worker.run_once()
        self.prep=self.wf.get_preparation(p['id'])
        words=self.prep['candidates'][0]['words']
        pick=dict(id='02',source_id=p['sources'][0]['id'],word_ids=[w['id'] for w in words],start=1,end=4)
        (self.root/'data/zoey-selections.json').write_text(json.dumps({p['id']:[pick]}))
        self.draft=dict(confirmedAt='reviewed',title='仓位与止损',projectName='测试',
                        rows=[dict(keep=True,removed=[1],text='仓位嗯止损')],text='仓位止损',cutRanges=[[1,2],[2.5,4]])
        self.payload=dict(task=p['id'],clip='02',draft=self.draft,withAI=True,showTitle=False)

    def test_source_and_target_mapping(self):
        p=build_plan(self.root,self.prep,'02',self.draft)
        self.assertEqual(p['duration'],2500)
        self.assertEqual(p['captions'],[[0,1000,'仓位'],[1000,2500,'止损']])
        self.assertEqual(p['ranges'][1]['targetStart'],1000)
        self.draft['cutRanges']=[[1,4]]
        with self.assertRaises(ValueError):
            build_plan(self.root,self.prep,'02',self.draft)

    def test_queue_retry_and_version_isolation(self):
        vid=enqueue(self.wf,self.payload)
        self.assertEqual(enqueue(self.wf,self.payload),vid)
        with patch('pipeline.stage03.render_job', side_effect=ValueError('模型离线')):
            Worker(self.wf).run_once()
        v=versions(self.wf)[0]
        self.assertEqual((v['state'],v['error']),('failed','模型离线'))
        self.assertEqual(enqueue(self.wf,self.payload),vid)
        self.assertNotEqual(enqueue(self.wf,dict(self.payload,withAI=False)),vid)
        self.assertEqual([v['state'] for v in versions(self.wf)],['queued','queued'])

    def test_unconfirmed_rejected(self):
        self.draft['confirmedAt']=None
        with self.assertRaises(ValueError):
            enqueue(self.wf,self.payload)
