import copy
import unittest
import io
import json
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch
from review_engine import semantic_director as director


class SemanticDirectorTests(unittest.TestCase):
    def setUp(self):
        words=['我','以为','能','做好','但是','没','做好','1','不会','算仓位','2','不会','设止损','数字','5','倍']
        self.plan={'speech':[[[i*200,(i+1)*200,w] for i,w in enumerate(words)]],
                   'captions':[[0,1400,''.join(words[:7])],[1400,2600,''.join(words[7:13])],[2600,3200,''.join(words[13:])]]}

    def test_source_is_never_rewritten_when_parallel_quote_omits_numbers(self):
        before=copy.deepcopy(self.plan)
        raw=[dict(role='并列要点',quote='不会算仓位不会设止损',phrases=['不会算仓位','不会设止损'])]
        moments,skipped=director.ground(self.plan,raw)
        self.assertFalse(skipped)
        self.assertEqual(moments[0]['quote'],'不会算仓位2不会设止损')
        self.assertTrue(moments[0]['scopeRecovered'])
        self.assertEqual(before,self.plan)

    def test_negation_or_number_rewrites_do_not_ground(self):
        for quote in ['但是做好','数字6倍']:
            moments,skipped=director.ground(self.plan,[dict(role='强调原则',quote=quote,phrases=[])])
            self.assertFalse(moments);self.assertTrue(skipped)

    def test_duplicate_and_partial_words_need_explicit_context(self):
        for quote in ['做好','仓位']:
            with self.assertRaises(ValueError):director.exact_span(self.plan,quote)

    def test_whitespace_is_not_a_number_change(self):
        self.assertEqual(director.exact_span(self.plan,'数字 5 倍'),(13,15))

    def test_contrast_requires_two_ordered_literal_sides(self):
        m=director.ground(self.plan,[dict(role='模拟困境',quote='我以为能做好但是没做好',phrases=[])])[0][0]
        self.assertTrue(director.contrast_allowed(self.plan,m,dict(category='预期落空',expected='我以为能做好',actual='但是没做好')))
        self.assertFalse(director.contrast_allowed(self.plan,m,dict(category='客观对照')))
        with self.assertRaises(ValueError):director.contrast_allowed(self.plan,m,dict(category='预期落空',expected='但是没做好',actual='我以为能做好'))
        with self.assertRaises(ValueError):director.contrast_allowed(self.plan,m,dict(category='预期落空',expected='我本来能做好',actual='但是没做好'))

    def test_similar_hints_only_offer_literal_source_options(self):
        m=director.ground(self.plan,[dict(role='强调原则',quote='数字5倍',phrases=['数字6倍'])])[0][0]
        opts=director.label_options(self.plan,m)
        self.assertTrue(opts)
        self.assertTrue(all('6' not in p['text'] for p in opts))
        self.assertTrue(any(p['text']=='数字5倍' for p in opts))

    def test_renderer_uses_selected_ids_and_retains_order(self):
        m=director.ground(self.plan,[dict(role='并列要点',quote='不会算仓位2不会设止损',phrases=['不会算仓位','不会设止损'])])[0][0]
        opts=director.label_options(self.plan,m)
        row=director.row_from_choice(self.plan,m,dict(kind='parallel',labels=['不会算仓位','不会设止损'],reason='并列问题'),opts)
        self.assertEqual(row['labels'],['不会算仓位','不会设止损'])
        self.assertEqual(row['wordSpans'],[[8,9],[11,12]])
        with self.assertRaises(ValueError):director.row_from_choice(self.plan,m,dict(kind='parallel',labels=['不会设止损','不会算仓位'],reason='bad'),opts)
        with self.assertRaises(ValueError):director.row_from_choice(self.plan,m,dict(kind='parallel',labels=['w99-99'],reason='bad'),opts)

    def test_scene_does_not_duplicate_caption_as_flower_text(self):
        m=director.ground(self.plan,[dict(role='强调原则',quote='数字5倍',phrases=['数字5倍'])])[0][0]
        opts=director.label_options(self.plan,m)
        with self.assertRaises(ValueError):director.row_from_choice(self.plan,m,dict(kind='focus',labels=['数字5倍'],reason='bad'),opts)

    def test_unheard_ratio_is_not_a_money_assertion(self):
        m=director.ground(self.plan,[dict(role='金额强调',quote='数字5倍',phrases=['5倍'])])[0][0]
        opts=director.label_options(self.plan,m)
        with self.assertRaisesRegex(ValueError,'货币'):
            director.row_from_choice(self.plan,m,dict(kind='money',labels=['5倍'],reason='bad'),opts)
        self.plan['reviewNote']='挂单倍数未经核验，需要核听。'
        with self.assertRaisesRegex(ValueError,'待核听'):
            director.row_from_choice(self.plan,m,dict(kind='pop',labels=['5倍'],reason='bad'),opts)
        self.assertFalse(any('5' in p['text'] for p in director.label_options(self.plan,m)))

    def test_discourse_particle_cannot_be_diagram_result(self):
        self.plan={'speech':[[[0,200,'空单'],[200,400,'割掉'],[400,600,'对吧']]],'captions':[[0,600,'空单割掉对吧']]}
        m=director.ground(self.plan,[dict(role='机制演示',quote='空单割掉对吧',phrases=['空单','割掉','对吧'])])[0][0]
        opts=[dict(id=f'w{i}-{i}',choice=t,text=t,span=[i,i]) for i,t in enumerate(['空单','割掉','对吧'])]
        with self.assertRaisesRegex(ValueError,'因果步骤'):
            director.row_from_choice(self.plan,m,dict(kind='diagram',steps=dict(subject='空单',action='割掉',result='对吧'),reason='bad'),opts)

    def test_diagram_options_include_split_word_outcome(self):
        words=['空单','割掉','行','情','往','上','串','对吧','要么','多单']
        self.plan={'speech':[[[i*200,(i+1)*200,w] for i,w in enumerate(words)]],
                   'captions':[[0,400,'空单割掉'],[400,1600,'行情往上串对吧'],[1600,2000,'要么多单']]}
        m=director.ground(self.plan,[dict(role='机制演示',quote='空单割掉',phrases=['割掉']),dict(role='对照关系',quote='要么多单',phrases=['多单'])])[0][0]
        options=director.label_options(self.plan,m)
        self.assertTrue(any(p['choice']=='往上串' for p in options))
        self.assertFalse(any('多单' in p['text'] for p in options))
        row=director.row_from_choice(self.plan,m,dict(kind='diagram',steps=dict(subject='空单',action='割掉',result='往上串'),reason='完整因果'),options)
        self.assertEqual(row['wordSpans'],[[0,0],[1,1],[4,6]])

    def test_character_asr_cannot_truncate_chinese_words(self):
        text='空单割掉行情会往上串一大截一步所有事情全搞定'
        p=dict(speech=[[[i*200,(i+1)*200,w] for i,w in enumerate(text)]],captions=[[0,len(text)*200,text]])
        m=director.ground(p,[dict(role='机制演示',quote=text,phrases=[])])[0][0]
        choices={o['text'] for o in director.label_options(p,m)}
        self.assertIn('行情会往上串一大截',choices)
        self.assertIn('一步所有事情全搞定',choices)
        self.assertNotIn('行情会往上串一大',choices)
        self.assertNotIn('一步所有事情全搞',choices)

    def test_caption_wrapping_does_not_split_click_into_two_lines(self):
        from pipeline.stage03 import wrap_tokens
        text='金额定挂单价格点击一下呢点这个按钮一步所有事情全搞定'
        tokens=[[i*180,(i+1)*180,word] for i,word in enumerate(text)];before=copy.deepcopy(tokens)
        lines=wrap_tokens(director.caption_tokens(tokens))
        self.assertEqual(''.join(c[2] for c in lines),text)
        self.assertTrue(any('点击' in c[2] for c in lines))
        self.assertTrue(all(len(c[2])<=13 for c in lines))
        self.assertEqual(before,tokens)

    def test_long_sparse_diagram_keeps_normal_speech_instead(self):
        p=dict(speech=[[[0,500,'软件'],[600,1000,'定止损'],[6500,7500,'全搞定']]],captions=[[0,1000,'软件定止损'],[6500,7500,'全搞定']])
        m=director.ground(p,[dict(role='机制演示',quote='软件定止损全搞定',phrases=[])])[0][0]
        with self.assertRaisesRegex(ValueError,'间隔'):
            director.row_from_choice(p,m,dict(kind='diagram',steps=dict(subject='软件',action='定止损',result='全搞定'),reason='test'),director.label_options(p,m))

    def test_confirmed_word_review_takes_precedence_over_old_card_note(self):
        p=dict(reviewNote='倍数未经核验',transcriptReview=dict(schema=1,version=2,numbers=[dict(text='5',heard=True)]))
        self.assertFalse(director.numbers_pending(p))
        p['transcriptReview']['numbers'][0]['heard']=False
        self.assertTrue(director.numbers_pending(p))

    def test_concept_choices_exclude_dangling_position_and_operation(self):
        for text in ('空单','多单','下方的空单','挂单价格','前高'):
            self.assertTrue(director.concept_phrase(text),text)
        for text in ('上方','下方','软件定止损','上方这个被套了'):
            self.assertFalse(director.concept_phrase(text),text)

    def test_unknown_term_is_not_highlighted_or_silently_corrected(self):
        p=dict(speech=[[[0,500,'移顺'],[500,1000,'金额']]],captions=[[0,1000,'移顺金额']])
        before=copy.deepcopy(p)
        m=director.ground(p,[dict(role='机制演示',quote='移顺金额',phrases=['移顺金额'])])[0][0]
        self.assertIn('移顺',director.uncertain_terms(p))
        self.assertFalse(any('移顺' in o['text'] for o in director.label_options(p,m)))
        self.assertEqual(p,before)
        p['transcriptReview']=dict(terms=[dict(text='移顺',heard=True)])
        self.assertNotIn('移顺',director.uncertain_terms(p))
        p['transcriptReview']=dict(terms=[dict(text='移',heard=True,sourceStart=0,sourceEnd=250),dict(text='顺',heard=True,sourceStart=250,sourceEnd=500)])
        self.assertNotIn('移顺',director.uncertain_terms(p))
        p['transcriptReview']['terms'][1]['sourceStart']=1000
        self.assertIn('移顺',director.uncertain_terms(p))

    def test_bad_diagram_is_repaired_once_without_changing_speech(self):
        from review_engine import rea_agent as agent, visual_language
        plan=dict(agentIdentity={},reviewNote='',visualLanguage=visual_language.REVISION,
                  speech=[[[0,500,'软件'],[600,1000,'定止损'],[6500,7500,'全搞定']]],
                  captions=[[0,1000,'软件定止损'],[6500,7500,'全搞定']])
        original=copy.deepcopy(plan)
        responses=[dict(moments=[dict(role='机制演示',quote='软件定止损全搞定',phrases=['软件','定止损','全搞定'])]),
                   dict(m0=dict(kind='diagram',steps=dict(subject='软件',action='定止损',result='全搞定'),reason='因果')),
                   dict(m0=dict(kind='pop',labels=['全搞定'],reason='局部结果'))]
        streams=[io.BytesIO(json.dumps(dict(message=dict(content=json.dumps(r)),done_reason='stop')).encode()) for r in responses]
        context=dict(revision='test',handbookSHA256='test',referenceSHA256={},references=[])
        with tempfile.TemporaryDirectory() as root:
            folder=Path(root);picture=folder/'frame.jpg';picture.write_bytes(b'test-image')
            with patch.object(agent,'identity',return_value={}),patch.object(agent,'analysis_source',return_value=picture),patch.object(agent,'run_cli'),patch.object(agent,'frame_at',return_value=(picture,dict(highConfidenceFaces=0))),patch.object(agent.OPENER,'open',side_effect=streams),patch.object(director.edit_guidance,'load',return_value=context),patch.object(director.edit_guidance,'model_context',return_value={}):
                result=director.propose(plan,folder,lambda _:None,threading.RLock())
        self.assertEqual(plan,original)
        self.assertEqual([(n['type'],n['labels']) for n in result['nodes']],[('pop',['全搞定'])])
        self.assertFalse(result['agent']['skippedNodes'])
        self.assertEqual(result['agent']['analysisCalls'],3)
        self.assertEqual(len(result['agent']['repairs']),1)


if __name__=='__main__':unittest.main()
