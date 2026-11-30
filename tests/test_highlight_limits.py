import json
import unittest
from unittest.mock import patch
from pipeline.highlights import select_highlights,trim_quotes,verify_context,ground_summary,contains_evidence,coverage_gaps,recover_stories
from pipeline.highlight_windows import review_choice,choices,screen,spread_choices,answer_follows

class HighlightLimits(unittest.TestCase):
    def test_find_uncovered_speech_without_counting_overlapping_nominations_twice(self):
        words = [dict(start=0,end=3),dict(start=95,end=100)]
        self.assertEqual(coverage_gaps(words,[dict(start=25,end=52),dict(start=32,end=65)],20),
                         [(0,25),(65,100)])

    def test_outcome_recovery_only_admits_a_reviewed_source_cut(self):
        texts = ['新话题实际遇到的状况','我们先调整设备位置','噪音就从录音里消失了','后面又换了场地']
        words = [dict(start=10*i,end=10*i+9,text=t) for i,t in enumerate(texts)]
        units = [[w] for w in words]
        def reply(payload,field=None,lock=None):
            if field == 'stories':
                return [dict(setup=0,payoff=2,evidence='原片里没有这个结论'),
                        dict(setup=0,payoff=2,evidence='噪音就从录音里消失了',subject='处理噪音')]
            if field == 'decisions':
                return [dict(id=0,missing='无需补充',quote='')]
            choices = json.loads(payload['messages'][1]['content'])['choices']
            return dict(choice=next(key for key,bounds in choices.items() if bounds==[0,2]))
        ids = {id(w):i for i,w in enumerate(words)}
        def review(cut,limit,lock,following):
            return cut,dict(label='设备位置与噪音',reason='实拍测试',complete=True)
        with patch('pipeline.highlights.structured_reply',side_effect=reply), patch('pipeline.highlight_windows.review_choice',side_effect=review) as judge:
            clips = recover_stories(units,words,[],None,dict(min=20,max=30),ids,lambda *_:None,[],None)
        self.assertEqual(len(clips),1)
        self.assertEqual(clips[0]['words'],words[:3])
        self.assertEqual(judge.call_count,1)

    def test_same_payoff_and_minor_lead_in_difference_yield_one_highlight(self):
        from pipeline.highlights import choose_overlaps
        words=[dict(text=t,start=i*4,end=i*4+4) for i,t in enumerate('前提条件操作获得成果')]
        full=dict(start=0,end=words[-1]['end'],words=words)
        shorter=dict(start=4,end=full['end'],words=words[1:])
        for order in ([full,shorter],[shorter,full]):
            self.assertEqual(choose_overlaps(order,[],None),[full])

    def test_wrong_line_number_does_not_hide_an_outcome_quoted_in_the_gap(self):
        from pipeline.highlights import nearby_quote_end
        texts = ['相机的收音有延迟','我们对齐两条声音','回放时对白完全同步','现在开始检查画面','第二节讲画面亮度']
        words = [dict(start=i*10,end=i*10+9,text=text) for i,text in enumerate(texts)]
        units = [[w] for w in words]
        ids = {id(w):i for i,w in enumerate(words)}
        covered = [dict(start=30,end=49)]
        def reply(payload,field=None,lock=None):
            if field == 'stories':
                return [dict(subject='双轨校准',setup=0,payoff=3,evidence=texts[2])]
            return [dict(id=0,missing='无需补充',quote='')]
        def review(cut,limit,lock,following):
            return cut,dict(label='双轨同步',reason='回放有验证结果')
        with patch('pipeline.highlights.structured_reply',side_effect=reply), \
                patch('pipeline.highlight_windows.review_choice',side_effect=review):
            rows = recover_stories(units,words,covered,None,dict(min=20,max=30),ids,lambda *_:None,[],None)
        self.assertEqual([r['words'] for r in rows], [words[:3]])
        self.assertEqual(nearby_quote_end(units,0,2,'两条声音回放时对'),(2,29))
        self.assertIsNone(nearby_quote_end([[words[2]], [words[2]]],0,1,texts[2]))

    def test_missing_story_search_uses_only_the_cuts_retained_after_overlap_review(self):
        words=[dict(text='这段操作有明确结果。',start=10*i,end=10*i+10) for i in range(9)]
        def clip(a,b):
            return dict(start=words[a]['start'],end=words[b]['end'],words=words[a:b+1],
                        theme='主题',label='案例',why='已验证',check='核听')
        first,bridge,last=clip(0,2),clip(3,6),clip(6,8)
        def recover(units,source,kept,*args):
            self.assertEqual(coverage_gaps(source,kept,20),[(30,60)])
            return []
        with patch('pipeline.highlights._local',return_value={'models':[{'name':'qwen3.5:9b'}]}), \
                patch('pipeline.highlight_windows.screen',return_value=[first,bridge,last]), \
                patch('pipeline.highlights._suggest',return_value=[]), \
                patch('pipeline.highlights.verify_context',side_effect=lambda c,*args:c), \
                patch('pipeline.highlights.choose_overlaps',return_value=[first,last]), \
                patch('pipeline.highlights.recover_stories',side_effect=recover):
            self.assertEqual(select_highlights(words,None,lambda *args,**kwargs:None,
                                               target_duration=dict(min=20,max=40)),[first,last])

    def test_recovery_accepts_grounded_setup_quote_even_when_payoff_is_next_unit(self):
        texts=['我们关掉了返听','测试时噪音消失了','然后开始下一课']
        words=[dict(text=t,start=i*10,end=i*10+9) for i,t in enumerate(texts)]
        def response(payload,field=None,lock=None):
            if field=='stories':
                return [dict(subject='录音处理',setup=0,payoff=2,evidence=texts[0])]
            return [dict(id=0,missing='无需补充',quote='')]
        def judge(cut,limit,lock,following):
            if cut[-1] is words[2]:
                return [],dict(verdict='结尾未完')
            return cut,dict(label='关掉返听消除噪音',reason='实测结果')
        ids={id(w):i for i,w in enumerate(words)}
        with patch('pipeline.highlights.structured_reply',side_effect=response),patch('pipeline.highlight_windows.review_choice',side_effect=judge):
            result=recover_stories([[w] for w in words],words,[],None,dict(min=15,max=30),ids,lambda *_:None,[],None)
        self.assertEqual([c['words'] for c in result],[words[:2]])

    def test_context_appeal_needs_both_premise_and_payoff_in_the_actual_cut(self):
        texts=['还记得我们遇到了什么吗','我们把返听关掉再录音','回放确认噪音全部消失']
        words=[dict(text=t,start=i*10,end=i*10+9) for i,t in enumerate(texts)]
        clip=dict(words=words[1:],label='设备噪音',why='复听确认')
        def check(setup):
            with patch('pipeline.highlights.structured_reply',side_effect=[
                [dict(id=0,missing='缺前提',quote=texts[0])],
                [dict(id=0,enough=True,outsideRole='提问或开场',setup=setup,payoff=texts[2])]]):
                return verify_context([clip],words,{id(w):i for i,w in enumerate(words)},lambda *_:None,[],None)
        self.assertEqual(check('当时更换了一根音频线'),[])
        self.assertEqual(check(texts[1]),[clip])

    def test_recheck_suggested_trim_when_reviewer_flags_original_ending(self):
        texts = ['录课画面过曝。','先锁曝光并复拍。','灰字就能看清了。','然后下一节']
        words = [dict(text=t,start=i*10,end=i*10+9) for i,t in enumerate(texts)]
        verdicts = iter([dict(verdict='结尾未完',complete=False,dropSuffix=texts[-1]),
                         dict(verdict='完整',complete=True)])
        reviewed = []
        def judge(text):
            reviewed.append(text)
            return next(verdicts)
        kept,_ = review_choice(words,dict(min=20,max=40),ask=judge)
        self.assertEqual(kept,words[:3])
        self.assertEqual(reviewed,[''.join(texts),''.join(texts[:3])])

    def test_adjacent_outcome_must_fit_with_its_original_premise(self):
        from pipeline.highlight_payoffs import check_payoffs
        texts = ['先介绍这次测试','我们对齐两个峰值','对着嘴形检查画面','回放时对白全都同步了','接着要换一张卡']
        words = [dict(text=t,start=i*6,end=i*6+6) for i,t in enumerate(texts)]
        pos = {id(w):i for i,w in enumerate(words)}
        row = dict(words=words[:3],start=0,end=18,label='录音',theme='调整',why='对齐对白',fillers=[],check='核听')
        def check(opening, ending):
            reply = dict(headline=texts[1],opening=opening,ending=ending)
            with patch('pipeline.highlights.structured_reply',return_value=reply), \
                    patch('pipeline.highlight_windows.review_choice',
                          return_value=(words[1:4],dict(label='对白同步',reason='回放验证'))) as judge:
                result = check_payoffs([row],words,[[w] for w in words],dict(min=12,max=18),pos,lambda *_:None,[],None)[0]
            return result['words'],judge.call_count
        self.assertEqual(check('保留必要前提','下一句才给出本例的实际结果'),(words[1:4],1))
        self.assertEqual(check('丢失必要前提','下一句才给出本例的实际结果'),(words[:3],0))
        self.assertEqual(check('保留必要前提','已讲完或下个话题'),(words[:3],0))

    def test_opposing_sides_and_numbers_in_card_copy_use_source_quotes(self):
        from pipeline.highlight_payoffs import quoted_card
        parts = ['前面有个卖单在等待，','这笔多单的成本是六，','结果赚了十八。']
        row = dict(words=[dict(text=t) for t in parts],label='在60做空盈利18',theme='买卖例子',
                   why='60做空得到18',check='核听')
        result = quoted_card(row,'这笔多单的成本是六')
        self.assertIn('这笔多单的成本是六',result['label'])
        self.assertNotIn('做空',result['why'])
        self.assertEqual(result['theme'],row['theme'])
        self.assertIs(result['words'],row['words'])

    def test_editor_keeps_next_conjunction_together_after_a_complete_phrase(self):
        from pipeline.highlight_payoffs import trim_split_connector
        group = [dict(text=t,start=i*4,end=i*4+4) for i,t in enumerate(('测试结束','对吧','要','么'))]
        row = dict(words=group[:3],start=0,end=12)
        self.assertEqual(trim_split_connector(row,group[3],None)['words'],group[:2])
        self.assertIs(trim_split_connector(row,group[3],dict(min=10,max=12)),row)
        self.assertIs(trim_split_connector(row,dict(text='我',start=12),None),row)

    def test_unbounded_screen_keeps_candidates_around_a_failed_batch(self):
        words = [dict(text=f'第{i}段独立复盘案例和结论。', start=i*12, end=i*12+.8)
                 for i in range(55)]
        calls, updates = [], []

        def local(path, payload=None, **kwargs):
            if path == '/api/tags':
                return {'models': [{'name': 'qwen3.5:9b'}]}
            if 'headline' in payload['format']['properties']:
                return {'message': {'content': json.dumps(dict(ending='已讲完或下个话题',opening='保留必要前提',headline=''))}}
            if 'decisions' in payload['format']['properties']:
                rows = json.loads(payload['messages'][1]['content'])
                return {'message': {'content': json.dumps({'decisions': [
                    dict(id=row['id'], missing='无需补充', quote='') for row in rows]})}}
            if 'verdict' in payload['format']['properties']:
                passage = payload['messages'][1]['content']
                verdict = dict(verdict='完整', lastThought=passage, label='案例', reason='说明了原因')
                return {'message': {'content': json.dumps(verdict)}}
            start = json.loads(payload['messages'][1]['content'])['transcript_units'][0]['id']
            calls.append((start, payload['options']['num_predict']))
            if start == 16:
                return {'done_reason': 'length'}
            row = dict(firstUnit=start, lastUnit=start, theme='主题', label='观点', why='完整', check='待核听')
            return {'message': {'content': json.dumps({'highlights': [row]})}}

        with patch('pipeline.highlights._local', side_effect=local):
            results = select_highlights(words, '复盘', lambda _, **kw: updates.append(kw))
        self.assertEqual([row['start'] for row in results], [0, 32*12, 48*12])
        self.assertIn((16, 2800), calls)
        self.assertTrue(updates[-1]['screening_incomplete'])
        self.assertIn('第 17–38 段', updates[-1]['screening_note'])

    def test_bounded_screen_retries_format_and_isolates_failed_semantic_review(self):
        words = [dict(text='一段完整观点。', start=i*10, end=i*10+9) for i in range(12)]
        choices = [dict(id=i, first=i*4, last=i*4+2) for i in range(2)]
        picks = [dict(choice=i, theme='主题', label='观点', why='完整', check='待核听') for i in range(2)]
        verdict = dict(verdict='完整', lastThought='一段完整观点。', label='观点', reason='完整')

        def reply(value):
            return {'message': {'content': json.dumps(value)}}

        responses = [reply({'highlights': None}), reply({'highlights': picks}),
                     reply({}), reply({}), reply(verdict)]
        updates = []
        with patch('pipeline.highlight_windows.choices', side_effect=[choices, []]), \
             patch('pipeline.highlights._local', side_effect=responses) as local:
            results = screen(words, '复盘', lambda _, **kw: updates.append(kw), {'min': 20, 'max': 40})
        self.assertEqual([row['start'] for row in results], [40])
        self.assertEqual(local.call_count, 5)
        self.assertIn('候选复核', updates[-1]['screening_note'])

    def test_candidate_sampling_covers_early_and_late_source_boundaries(self):
        for total in (23, 30, 43):
            sampled = spread_choices(list(range(total)), 22)
            self.assertEqual(len(sampled), 22)
            self.assertEqual((sampled[0], sampled[-1]), (0, total - 1))
            self.assertEqual(sampled, sorted(set(sampled)))

    def test_bounded_screen_keeps_three_independent_highlights_in_one_window(self):
        words = [dict(text='复盘观点。', start=i*10, end=i*10+9) for i in range(12)]
        options = [dict(id=i, first=i*4, last=i*4+2) for i in range(3)]
        picks = [dict(choice=i, theme=f'第{i+1}个案例', label='观点', why='完整', check='待核听')
                 for i in range(3)]
        with patch('pipeline.highlight_windows.choices', side_effect=[options, []]):
            results = screen(words, '复盘', lambda _, **kw: None, {'min': 20, 'max': 40},
                             ask=lambda rows, theme: picks, review=lambda text: {'complete': True})
        self.assertEqual([row['start'] for row in results], [0, 40, 80])
        self.assertTrue(all(20 <= row['end'] - row['start'] <= 40 for row in results))

    def test_unfinished_nomination_is_extended_then_reviewed_without_outside_context(self):
        lines = ['今天先复盘第一笔交易。', '突破以后才考虑入场。', '原先计划的目标是多少？',
                 '达到目标以后就离场。', '换个话题讲下一笔交易。']
        words = [dict(text=t, start=10*i, end=10*i+9) for i, t in enumerate(lines)]
        actual_reviews = []

        def local(path, payload=None, **kwargs):
            if path == '/api/tags':
                return {'models': [{'name': 'qwen3.5:9b'}]}
            if 'headline' in payload['format']['properties']:
                return {'message': {'content': json.dumps(dict(ending='已讲完或下个话题',opening='保留必要前提',headline=''))}}
            if 'decisions' in payload['format']['properties']:
                rows = json.loads(payload['messages'][1]['content'])
                return {'message': {'content': json.dumps({'decisions': [
                    dict(id=row['id'], missing='无需补充', quote='') for row in rows]})}}
            props = payload['format']['properties']
            material = payload['messages'][1]['content']
            if 'highlights' in props:
                result = {'highlights': [dict(firstUnit=0, lastUnit=2, theme='复盘',
                                              label='预选', why='初步判断', check='待核对')]}
            elif 'choice' in props:
                options = json.loads(material)['choices']
                result = {'choice': next(i for i, text in options.items() if text == ''.join(lines[:4]))}
            else:
                actual_reviews.append(material)
                result = dict(verdict='完整' if material.endswith(lines[3]) else '结尾未完',
                              lastThought=material[-7:], label='突破入场和离场条件', reason='交代入场条件和结果')
            return {'message': {'content': json.dumps(result)}}

        with patch('pipeline.highlight_windows.screen', return_value=[]), patch('pipeline.highlights._local', side_effect=local):
            kept = select_highlights(words, '复盘', lambda _, **kw: None, target_duration={'min':20,'max':40})
        self.assertEqual(actual_reviews, [''.join(lines[:3]), ''.join(lines[:4])])
        self.assertEqual(kept[0]['words'], words[:4])
        self.assertEqual(kept[0]['theme'], '突破入场和离场条件')

    def test_duration_path_checks_the_selected_speech_in_isolation(self):
        lines = ['我们来复盘第一单', '还记得在哪里做的吗',
                 '开盘等待突破前高', '突破以后才进场', '最后在目标位离场',
                 '第二天为什么换方向', '因为压力位没有突破', '所以选择离场观望']
        words = [dict(text=line, start=10*i, end=10*i+10) for i, line in enumerate(lines)]
        picks = [dict(firstUnit=a, lastUnit=b, theme='复盘', label='待复核', why='原话', check='待核听')
                 for a, b in [(0, 1), (2, 4), (5, 7), (0, 7)]]
        reviewed = []

        def local(path, payload=None, **kwargs):
            if path == '/api/tags':
                return {'models': [{'name': 'qwen3.5:9b'}]}
            if 'stories' in payload['format']['properties']:
                return {'message': {'content': '{"stories":[]}'}}
            if 'headline' in payload['format']['properties']:
                return {'message': {'content': json.dumps(dict(ending='已讲完或下个话题',opening='保留必要前提',headline=''))}}
            if 'decisions' in payload['format']['properties']:
                rows = json.loads(payload['messages'][1]['content'])
                return {'message': {'content': json.dumps({'decisions': [
                    dict(id=row['id'], missing='无需补充', quote='') for row in rows]})}}
            if 'choice' in payload['format']['properties']:
                return {'message': {'content': json.dumps({'choice':'skip'})}}
            if 'highlights' in payload['format']['properties']:
                self.assertIn(lines[0], payload['messages'][1]['content'])
                self.assertIn(lines[-1], payload['messages'][1]['content'])
                result = dict(highlights=picks)
            else:
                passage = payload['messages'][1]['content']
                reviewed.append(passage)
                result = dict(verdict='只有过场' if passage.endswith(lines[1]) else '完整',
                              lastThought=passage[-5:], label='案例', reason='解释了操作原因')
            return {'message': {'content': json.dumps(result)}}

        with patch('pipeline.highlight_windows.screen', return_value=[]), patch('pipeline.highlights._local', side_effect=local):
            kept = select_highlights(words, '复盘', lambda _, **kw: None, target_duration={'min': 20, 'max': 40})
        self.assertEqual(reviewed, [''.join(lines[:2]), ''.join(lines[2:5]), ''.join(lines[5:])])
        self.assertEqual([row['words'] for row in kept], [words[2:5], words[5:]])

    def test_review_card_does_not_convert_currency_to_points_or_invent_an_instrument(self):
        row = dict(theme='突破复盘', label='原油上涨18点', why='差价从160到178是18美金',
                   check='待核听', words=[dict(text='差价从160到178是18美金')])
        fixed = ground_summary(row)
        self.assertEqual(fixed['label'], '原话摘录 · 差价从160到178是18美金')
        self.assertEqual(fixed['why'], row['why'])
        self.assertIs(fixed['words'], row['words'])

    def test_elliptical_evidence_must_quote_actual_speech_in_order(self):
        cut = '这次有两个依据，第一看亮度，再看反光，最后重拍就清楚了。'
        self.assertTrue(contains_evidence(cut, '第一看亮度……最后重拍就清楚了'))
        self.assertFalse(contains_evidence(cut, '最后重拍就清楚了...第一看亮度'))
        self.assertFalse(contains_evidence(cut, '第一看亮度...完全没有反光'))

    def test_overlap_keeps_the_cut_with_the_verified_missing_result(self):
        words = [dict(text=t, start=i*5, end=i*5+5) for i, t in enumerate(
                 ('先说背景', '此前有个问题', '我试过换线', '录下来还是有杂音', '关掉返听就恢复正常'))]
        rows = [dict(words=words[:4], label='问题', why='处理经过'),
                dict(words=words[1:], label='案例', why='验证了处理结果')]
        verdicts = [dict(id=0,missing='缺操作或结果',quote=words[-1]['text']),
                    dict(id=1,missing='无需补充',quote='')]
        appeal = [dict(id=0,enough=True,payoff=words[3]['text'])]
        with patch('pipeline.highlights.structured_reply', side_effect=[verdicts,appeal]):
            kept = verify_context(rows, words, {id(w):i for i,w in enumerate(words)},
                                  lambda *_:None, [], None)
        self.assertEqual(kept, rows[1:])

    def test_context_veto_requires_missing_evidence_in_the_adjacent_source(self):
        words = [dict(text=t) for t in ('先提出问题', '试过第一种办法', '最后关掉回声', '进入下一话题')]
        clips = [dict(words=words[:2], label='做法', why='给出结果'),
                 dict(words=words[1:3], label='结果', why='解释方法')]
        replies = [dict(id=0, missing='缺操作或结果', quote='最后关掉回声'),
                   dict(id=1, missing='缺前提', quote='原片不存在的观点')]
        with patch('pipeline.highlights.structured_reply', return_value=replies):
            kept = verify_context(clips, words, {id(w): i for i, w in enumerate(words)},
                                  lambda *_: None, [], None)
        self.assertEqual(kept, clips[1:])

    def test_calculation_must_include_the_spoken_answer(self):
        self.assertTrue(answer_follows('兩批材料總共多少？', '九個加八個，十七個。'))
        self.assertTrue(answer_follows('所以是2.5加5加7', '等于多少，14.5。'))
        self.assertFalse(answer_follows('兩批材料合計十七個。', '再看第二个案例'))
        self.assertFalse(answer_follows('要多少呢？我按风险来定。', '下一段讲三个例子'))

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
