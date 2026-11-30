import unittest
from pipeline.highlights import select_highlights,trim_quotes
from pipeline.highlight_windows import review_choice,choices

class HighlightLimits(unittest.TestCase):
    def test_quotes_preserve_words_and_reject_invented_or_ambiguous_boundaries(self):
        words=[dict(text=t,start=i,end=i+1) for i,t in enumerate(['过场','先说明条件','再解释原因','得出结论','等下'])]
        self.assertEqual([w['text'] for w in trim_quotes(words,'先说明条件','得出结论')],['先说明条件','再解释原因','得出结论'])
        self.assertEqual(trim_quotes(words,'先说明条件','保证收益'),[])

    def test_duration_is_measured_from_source_and_outside_candidates_are_rejected(self):
        words=[dict(text='完整观点。',start=i*10,end=i*10+9) for i in range(5)]
        def suggest(rows,theme):
            self.assertIn('20–40',theme)
            return [dict(first=0,last=4,theme='主题',label='过长',why='原因',check='待听'),
                    dict(first=1,last=3,theme='主题',label='完整观点',why='原因',check='待听')]
        selected=select_highlights(words,'复盘',lambda s,**kw:None,suggest,target_duration={'min':20,'max':40})
        self.assertEqual(len(selected),1);self.assertEqual(selected[0]['end']-selected[0]['start'],29)

    def test_semantic_review_cannot_rewrite_or_split_source_words(self):
        words=[dict(text=t,start=i*8,end=i*8+8) for i,t in enumerate(['过场','提出问题','解释原因','得到结论'])]
        limit={'min':20,'max':40}
        kept,_=review_choice(words,limit,lambda _:dict(complete=True,dropPrefix='过场',dropSuffix=''))
        self.assertEqual(kept,words[1:])
        for verdict in [dict(complete=False),dict(complete=True,dropPrefix='过'),dict(complete=True,dropPrefix='编造'),dict(complete=True,dropPrefix='过场提出问题')]:
            kept,_=review_choice(words,limit,lambda _,v=verdict:v)
            self.assertEqual(kept,[])

    def test_choice_boundaries_only_reference_original_words_within_duration(self):
        words=[dict(text=t,start=i*5,end=i*5+4.5) for i,t in enumerate(['所以','提出问题','解释原因','具体例子','完整结论。','下一话题','等待操作','好吧'])]
        options=choices(words,{'min':20,'max':30})
        self.assertTrue(options)
        for option in options:
            original=words[option['first']:option['last']+1]
            self.assertEqual(option['text'],''.join(w['text'] for w in original))
            self.assertTrue(20<=option['duration']<=30)

if __name__=='__main__':unittest.main()
