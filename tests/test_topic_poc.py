"""Isolated new POC tests: synthetic words, no live model or production DB."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.test_topic_poc import (Blocked, LocalAPI, Runtime, build_corpus,
                                    demo, main, strict_json, validate, ROOT)


class ContractTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'cache.json'
        self.path.write_text(json.dumps({'source_file':'synthetic.MOV', 'segments':[{'words':[
            {'word':'不能','start':0.,'end':1.}, {'word':'删掉','start':1.,'end':2.},
            {'word':'否定词。','start':2.,'end':3.}]}]}, ensure_ascii=False))
        self.mapping, self.sources, self.manifests = build_corpus([self.path], 0, 3)
        self.good = {'topics':[{'topic_id':'t01','title':'保留否定', 'references':[
            {'source_id':s,'word_id':w} for s,w in self.mapping]}]}

    def call(self, value):
        return validate(json.dumps(value,ensure_ascii=False),self.mapping)

    def test_restores_text_time_only_from_local_whitelist(self):
        result = self.call(self.good)[0]
        self.assertEqual(result['text'],'不能删掉否定词。')
        self.assertEqual(result['duration_seconds'],3.)
        self.assertEqual(result['semantic_status'],'not_verified')
        self.assertNotIn('start', self.sources[0]['words'][0])
        self.assertNotIn('cache_file',self.sources[0])

    def test_deleted_word_is_not_bridged(self):
        value=copy.deepcopy(self.good); value['topics'][0]['references'].pop(1)
        result=self.call(value)[0]
        self.assertEqual(result['text'],'不能否定词。')
        self.assertEqual(len(result['clips']),2)
        self.assertEqual(result['duration_seconds'],2.)
        self.assertEqual(result['semantic_status'],'not_verified')

    def test_extra_generated_text_and_timestamp_rejected(self):
        for field in ['text','start','duration','reason','status']:
            value=copy.deepcopy(self.good);value['topics'][0][field]='invented'
            with self.assertRaises(ValueError):self.call(value)
        value=copy.deepcopy(self.good);value['topics'][0]['references'][0]['start']=99
        with self.assertRaises(ValueError):self.call(value)

    def test_unknown_id_and_wrong_source_pair_rejected(self):
        for source,word in [('s99','w0001'),('s01','invented')]:
            value=copy.deepcopy(self.good);value['topics'][0]['references'][0]={'source_id':source,'word_id':word}
            with self.assertRaises(ValueError):self.call(value)

    def test_duplicate_words_and_topics_rejected(self):
        value=copy.deepcopy(self.good);value['topics'][0]['references']*=2
        with self.assertRaises(ValueError):self.call(value)
        value=copy.deepcopy(self.good);value['topics']*=2
        with self.assertRaises(ValueError):self.call(value)

    def test_malformed_json_and_duplicate_keys_are_not_repaired(self):
        for raw in ['{"topics":[],"topics":[]}','{"topics":NaN}', '```json\n{}\n```','{"topics":[']:
            with self.assertRaises(ValueError):strict_json(raw)

    def test_empty_has_case_specific_meaning(self):
        self.assertEqual(validate('{"topics":[]}', self.mapping,'empty'),[])
        with self.assertRaises(ValueError):validate('{"topics":[]}',self.mapping,'single')

    def test_overlap_is_rejected_even_if_ids_differ(self):
        second=list(self.mapping)[1];self.mapping[second]['start']=.5
        with self.assertRaisesRegex(ValueError,'重叠'):self.call(self.good)

    def test_explicit_window_and_original_ordinal(self):
        mapping,_,manifest=build_corpus([self.path],1,3)
        self.assertEqual(list(mapping),[('s01','w0002'),('s01','w0003')])
        self.assertEqual(manifest[0]['window_seconds'],[1,3])
        self.assertEqual(manifest[0]['selected_words'],2)

    def test_demo_is_not_a_model_result(self):
        _,restored,checks=demo(self.mapping)
        self.assertEqual(len(checks),9)
        self.assertFalse(any(c['actual']=='UNEXPECTED_ACCEPT' for c in checks))
        self.assertIn('不是AI',restored[0]['title'])

    def test_cli_demo_writes_only_isolated_report(self):
        folder=ROOT/'outputs'/'topic-poc';folder.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder,prefix='test-') as temp:
            out=Path(temp)/'result'
            with patch('builtins.print'):
                code=main(['--mode','demo','--transcripts',str(self.path),'--output-dir',str(out)])
            self.assertEqual(code,0)
            report=json.loads((out/'summary.json').read_text())
            self.assertEqual(report['status'],'demo_only')
            self.assertEqual(report['model_quality'],'not_evaluated')
            self.assertEqual(report['runs'],[])
            self.assertFalse((out/'workbench.sqlite3').exists())


class LocalRuntimeTest(unittest.TestCase):
    def test_endpoint_allowlist(self):
        for endpoint in ['http://example.com:11434','http://192.168.1.5:11434',
                         'https://127.0.0.1:11434','http://user:pass@127.0.0.1:11434','http://127.0.0.1/x']:
            with self.assertRaises(ValueError):LocalAPI(endpoint)
        self.assertEqual(LocalAPI('http://127.0.0.1:11434').port,11434)
        self.assertEqual(LocalAPI('http://[::1]:1234').port,1234)

    def test_ollama_uses_zero_keepalive_and_no_download(self):
        class FakeAPI:
            def __init__(self):self.calls=[]
            def call(self,path,payload=None):
                self.calls.append((path,payload))
                if path=='/api/version':return {'version':'fixture'}
                if path=='/api/tags':return {'models':[{'name':'local:test'}]}
                if path=='/api/ps':return {'models':[]}
                if path=='/api/chat':return {'done':True,'done_reason':'stop','message':{'content':'{"topics":[]}'}}
                if path=='/api/generate':return {'done':True}
                raise AssertionError(path)
        api=FakeAPI();runtime=Runtime(api,'ollama','local:test')
        runtime.preflight();runtime.request([]);result=runtime.release()
        self.assertTrue(result['verified_unloaded'])
        request=next(payload for path,payload in api.calls if path=='/api/chat')
        self.assertEqual(request['keep_alive'],0)
        self.assertFalse(any(path=='/api/pull' for path,payload in api.calls))

    def test_existing_model_session_is_not_unloaded(self):
        class FakeAPI:
            def call(self,path,payload=None):
                if path=='/api/version':return {'version':'fixture'}
                if path=='/api/tags':return {'models':[{'name':'local:test'}]}
                if path=='/api/ps':return {'models':[{'name':'other:user-session'}]}
                raise AssertionError('Unexpected modification:'+path)
        runtime=Runtime(FakeAPI(),'ollama','local:test')
        with self.assertRaises(Blocked):runtime.preflight()
        self.assertIsNone(runtime.release()['verified_unloaded'])

    def test_missing_instance_id_cannot_unload_unknown_session(self):
        class FakeAPI:
            def call(self, *args):raise AssertionError('不得卸载未知实例')
        runtime=Runtime(FakeAPI(),'lmstudio','local/model')
        runtime.may_have_loaded=True
        with self.assertRaisesRegex(Blocked,'所有权'):runtime.release()

    def test_truncated_response_keeps_raw_evidence(self):
        class FakeAPI:
            def call(self,*args):return {'done':True,'done_reason':'length','message':{'content':'{"topics":['}}
        runtime=Runtime(FakeAPI(),'ollama','local:test')
        with self.assertRaises(ValueError):runtime.request([])
        self.assertEqual(runtime.last_response['done_reason'],'length')

    def test_lmstudio_unloads_only_instance_returned_by_load(self):
        class FakeAPI:
            def __init__(self):self.calls=[]
            def call(self,path,payload=None):
                self.calls.append((path,payload))
                if path=='/api/v1/models':return {'models':[{'type':'llm','key':'local/model','loaded_instances':[]}]}
                if path=='/api/v1/models/load':return {'instance_id':'own-instance'}
                if path=='/v1/chat/completions':return {'choices':[{'finish_reason':'stop','message':{'content':'{"topics":[]}'}}]}
                if path=='/api/v1/models/unload':return {'instance_id':payload['instance_id']}
                raise AssertionError(path)
        api=FakeAPI();runtime=Runtime(api,'lmstudio','local/model')
        runtime.preflight();runtime.request([]);runtime.release()
        self.assertIn(('/api/v1/models/unload',{'instance_id':'own-instance'}),api.calls)


if __name__=='__main__':unittest.main()
