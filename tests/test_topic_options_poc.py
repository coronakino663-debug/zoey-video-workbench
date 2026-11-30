"""Contract tests for experimental complete-window generation, synthetic only."""
import json
import io
import time
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from scripts.test_topic_poc import build_corpus, validate, LocalAPI, Blocked
from scripts.test_topic_options_poc import options_for, prompt_and_schema


class OptionsTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'cache.json'
        segments=[dict(words=[dict(word='条件',start=0,end=3),dict(word='不能',start=3,end=6)]),
                  dict(words=[dict(word='删除',start=7,end=10),dict(word='结论',start=10,end=13)])]
        self.path.write_text(json.dumps(dict(source_file='synthetic.mov',segments=segments)))

    def test_enum_contains_complete_ordered_word_arrays(self):
        mapping,_,_=build_corpus([self.path],0,13)
        options=options_for(mapping,[self.path])
        prompt,schema=prompt_and_schema(options,'single','')
        refs=schema['properties']['topics']['items']['properties']['references']['enum'][0]
        self.assertEqual(len(refs),4)
        restored=validate(json.dumps(dict(topics=[dict(topic_id='t01',title='保留条件',references=refs)])),mapping)[0]
        self.assertEqual(restored['text'],'条件不能删除结论')
        self.assertNotIn('start',json.dumps(prompt))

    def test_window_never_reintroduces_excluded_words(self):
        mapping,_,_=build_corpus([self.path],7,13)
        options=options_for(mapping,[self.path])
        self.assertEqual([r['word_id'] for r in options[0]['references']],['w0003','w0004'])
        self.assertEqual(options[0]['text'],'删除结论')

    def test_long_window_policy_is_explicit_and_keeps_all_words(self):
        segments=[dict(words=[dict(word='原话',start=i*8,end=(i+1)*8)]) for i in range(10)]
        self.path.write_text(json.dumps(dict(segments=segments)))
        mapping,_,_=build_corpus([self.path],0,80)
        options=options_for(mapping,[self.path],42.)
        for option in options:
            refs=option['references']
            a=mapping[(refs[0]['source_id'],refs[0]['word_id'])]['start']
            b=mapping[(refs[-1]['source_id'],refs[-1]['word_id'])]['end']
            self.assertGreaterEqual(b-a,42.)
            self.assertLessEqual(b-a,56.)
            self.assertEqual(len(refs),6)

    def test_runtime_topic_limit_is_checked_independently(self):
        mapping,_,_=build_corpus([self.path],0,13)
        refs=[dict(source_id=s,word_id=w) for s,w in mapping]
        raw=json.dumps(dict(topics=[dict(topic_id='t01',title='甲',references=refs[:2]),
                                    dict(topic_id='t02',title='乙',references=refs[2:])]))
        self.assertEqual(len(validate(raw,mapping,max_topics=2)),2)
        with self.assertRaises(ValueError):validate(raw,mapping,max_topics=1)

    def test_no_selected_words_is_not_success(self):
        with self.assertRaises(ValueError):options_for({},[self.path])

class StreamTest(unittest.TestCase):
    def test_accumulates_final_text_and_preserves_partial_on_eof(self):
        api=LocalAPI('http://127.0.0.1:11434')
        rows=[dict(done=False,message=dict(content='{"topics":')),dict(done=True,message=dict(content='[]}'),eval_count=7)]
        response=io.BytesIO(b'\n'.join(json.dumps(r).encode() for r in rows)+b'\n')
        got=api.read_chat_stream(response,time.monotonic()+1)
        self.assertEqual(got['message']['content'],'{"topics":[]}')
        self.assertFalse(got['incomplete'])
        self.assertEqual(got['eval_count'],7)
        response=io.BytesIO(json.dumps(rows[0]).encode()+b'\n')
        with self.assertRaises(ValueError):api.read_chat_stream(response,time.monotonic()+1)
        self.assertTrue(api.last_partial['incomplete'])
        self.assertEqual(api.last_partial['message']['content'],'{"topics":')

    def test_new_request_does_not_reuse_previous_partial(self):
        api=LocalAPI('http://127.0.0.1:11434')
        api.last_partial={'old':True}
        with patch.object(api.opener,'open',return_value=io.BytesIO()):
            with self.assertRaises(ValueError):api.call('/api/chat',{'stream':True})
        self.assertIsNone(api.last_partial)

    def test_expired_stream_is_never_accepted(self):
        api=LocalAPI('http://127.0.0.1:11434')
        with self.assertRaises(Blocked):api.read_chat_stream(io.BytesIO(),time.monotonic()-1)


if __name__=='__main__':unittest.main()
