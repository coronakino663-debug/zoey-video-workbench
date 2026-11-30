import json
import tempfile
import unittest
from pathlib import Path
from pipeline.highlight_cache import select,cache_key,valid


class HighlightCacheTest(unittest.TestCase):
    def test_filtered_asr_ordinals_preserve_adjacency_without_allowing_skipped_words(self):
        words=[dict(id=f'source-{n}',ordinal=n,text=t,start=a,end=b)
               for n,t,a,b in [(1,'观点',0,5),(3,'原因',5,10),(7,'结论',10,25)]]
        row=dict(words=words,start=0,end=25,theme='主题',label='观点',why='完整',check='待核听',fillers=[])
        self.assertTrue(valid([row],words,{'min':20,'max':40}))
        self.assertFalse(valid([dict(row,words=[words[0],words[2]])],words,{'min':20,'max':40}))
        with tempfile.TemporaryDirectory() as d:
            calls=[]
            def compute(*args,**kwargs):calls.append(1);return [row]
            for _ in range(2):self.assertEqual(select(words,'主题',lambda _,**kw:None,{'min':20,'max':40},d,compute),[row])
            self.assertEqual(calls,[1])

    def test_reuses_analysis_but_invalidates_after_words_theme_or_duration_change(self):
        words=[dict(id='source-0',ordinal=0,text='完整观点',start=0,end=25)]
        calls=[]
        def compute(w,t,p,**kwargs):
            calls.append(t)
            return [dict(words=w,start=w[0]['start'],end=w[-1]['end'],theme=t,label='观点',why='原话',check='待核听',fillers=[])]
        with tempfile.TemporaryDirectory() as d:
            run=lambda w,t,lim:select(w,t,lambda _,**kw:None,lim,d,compute)
            a=run(words,'主题',{'min':20,'max':40});b=run(words,'主题',{'min':20,'max':40})
            self.assertEqual(a,b);self.assertEqual(len(calls),1)
            run(words,'新主题',{'min':20,'max':40})
            run(words,'主题',{'min':20,'max':30})
            run([dict(words[0],text='校字后的完整观点')],'主题',{'min':20,'max':40})
            self.assertEqual(len(calls),4)

    def test_corrupted_cached_source_is_recomputed(self):
        words=[dict(id='source-0',ordinal=0,text='原话',start=0,end=25)];limit={'min':20,'max':40}
        with tempfile.TemporaryDirectory() as d:
            calls=[]
            def compute(*args,**kwargs):calls.append(1);return []
            key=cache_key(words,'主题',limit)
            Path(d,key+'.json').write_text(json.dumps(dict(key=key,highlights=[dict(words=[dict(words[0],text='改写')],theme='主题',label='x',why='x',check='x',start=0,end=25,fillers=[])])))
            self.assertEqual(select(words,'主题',lambda _,**kw:None,limit,d,compute),[])
            self.assertEqual(calls,[1])
