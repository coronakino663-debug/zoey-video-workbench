import json
import tempfile
import unittest
import threading
from unittest.mock import patch
from pathlib import Path
from review_engine import edit_guidance as guidance,rea_agent,visual_language,source_words,zoey_timeline


class EditGuidanceTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.book=self.root/'rules.md';self.book.write_text('# 用户偏好\n## 3 字幕\n单行淡黄。\n## 4 搭配\n缩小与扩音器同步。\n## 5 画面语言\n因果关系逐步展开。\n## 6 案例\n案例台词不应复制。')
        profiles={k:dict(name=k,suits='教学',recipe='先观点后例子') for k in ['lesson','banter']}
        events={k:dict(events=[dict(name='重点弹入',type='重点词',start=20,last=40,note='原词随口播出现。',supports=['pop'])]) for k in profiles}
        (self.root/'reference-profiles.json').write_text(json.dumps(profiles));(self.root/'reference-events.json').write_text(json.dumps(events))

    def test_request_context_contains_actual_rules_and_scoped_observations(self):
        result=guidance.load(dict(profile='lesson'),self.book,self.root)
        self.assertIn('缩小与扩音器同步。',''.join(result['rules']))
        self.assertEqual([r['id'] for r in result['references']],['lesson'])
        self.assertEqual(result['references'][0]['techniques'][0]['observation'],'原词随口播出现。')
        self.assertNotIn('案例台词不应复制。',''.join(result['rules']))
        self.assertEqual(len(guidance.load({},self.book,self.root)['references']),2)
        compact=guidance.model_context(result)
        self.assertNotIn('单行淡黄。',''.join(compact['rules']))
        self.assertIn('缩小与扩音器同步。',''.join(compact['rules']))

    def test_rule_and_reference_edits_invalidate_the_recorded_basis(self):
        old=guidance.load({},self.book,self.root)
        self.book.write_text(self.book.read_text().replace('单行淡黄','始终单行淡黄'))
        self.assertNotEqual(old['handbookSHA256'],guidance.load({},self.book,self.root)['handbookSHA256'])
        path=self.root/'reference-events.json';path.write_text(path.read_text()+'\n')
        self.assertNotEqual(old['referenceSHA256'],guidance.fingerprints(self.root))
        self.book.write_text('缺少正式章节')
        with self.assertRaises(ValueError):guidance.load({},self.book,self.root)

    def test_reference_provenance_survives_time_sorting_and_rejects_unknown_id(self):
        refs=guidance.reference_index(guidance.load({},self.book,self.root))
        plan=dict(captions=[[0,1000,'注意仓位'],[1000,2000,'少亏钱']],speech=[[(0,1000,'注意仓位'),(1000,2000,'少亏钱')]],visualLanguage=visual_language.REVISION)
        late=dict(type='pop',first=1,last=1,wordSpans=[[1,1]],reason='强调结论',evidence='原词少亏钱',role='结论',referenceId='lesson:1')
        early=dict(type='opening',first=0,last=0,wordSpans=[],reason='开头',evidence='开头原画',role='开头',referenceId='zoey-rules')
        nodes=rea_agent.validate_nodes(plan,[late,early],refs)
        self.assertEqual([n['reference']['id'] for n in nodes],['zoey-rules','lesson:1'])
        self.assertEqual(nodes[1]['labels'],['少亏钱'])
        with self.assertRaises(ValueError):rea_agent.validate_nodes(plan,[dict(late,referenceId='fabricated')],refs)

    def test_pending_listening_cannot_be_replaced_with_ai_clearance(self):
        plan=dict(reviewNote='术语异写请回听核对')
        with self.assertRaises(ValueError):rea_agent.review_notes(plan,'已核对术语与按钮表达，无需要修改处。')
        self.assertIn(plan['reviewNote'],rea_agent.review_notes(plan,'建议保留关键否定词'))

    def test_focus_needs_a_corresponding_frame_with_location_evidence(self):
        nodes=[dict(type='focus',first=4)]
        with self.assertRaises(ValueError):rea_agent.validate_visual_nodes(nodes,{})
        with self.assertRaises(ValueError):rea_agent.validate_visual_nodes(nodes,{4:dict(highConfidenceFaces=0)})
        rea_agent.validate_visual_nodes(nodes,{4:dict(highConfidenceFaces=1)})
        rea_agent.validate_visual_nodes([dict(type='opening',first=0)],{0:dict(highConfidenceFaces=0)})

    def test_generation_schema_constrains_phrase_count_and_word_bounds(self):
        plan=dict(captions=[[0,1000,'少亏钱']],speech=[[(0,1000,'少亏钱')]])
        variants=rea_agent.node_schema(plan,{'zoey-rules':{}})['anyOf'];by_kind={v['properties']['type']['const']:v['properties'] for v in variants}
        self.assertEqual(by_kind['typewriter']['phrases']['maxItems'],1)
        self.assertEqual(by_kind['parallel']['phrases']['minItems'],2)
        self.assertEqual(by_kind['diagram']['phrases']['items']['minLength'],2)
        self.assertEqual(by_kind['shrink']['phrases']['maxItems'],0)
        self.assertNotIn('plain',by_kind)
        self.assertNotIn('cross',by_kind)
        self.assertNotIn('wordSpans',by_kind['pop'])

    def test_screen_only_opening_cannot_claim_to_focus_a_presenters_shoulders(self):
        frame={0:dict(highConfidenceFaces=0)}
        with self.assertRaisesRegex(ValueError,'不能声称'):
            rea_agent.validate_visual_nodes([dict(type='opening',first=0,reason='聚焦讲者头肩')],frame)
        rea_agent.validate_visual_nodes([dict(type='opening',first=0,reason='轻微推近图表引入主题')],frame)

    def test_public_summary_uses_validated_effects_and_literal_labels(self):
        nodes=[dict(type='parallel',labels=['不会算仓位','不会设止损'])]
        self.assertIn('不会算仓位 / 不会设止损',rea_agent.rendered_summary(nodes))
        self.assertNotIn('叮',rea_agent.rendered_summary(nodes))

    def test_parallel_emphasis_keeps_full_cue_instead_of_stranded_number(self):
        plan=dict(captions=[[0,1000,'我不会算仓位2'],[1000,2000,'我不会设止损3']],speech=[[(0,100,'我'),(100,800,'不会算仓位'),(800,1000,'2'),(1000,1100,'我'),(1100,1800,'不会设止损'),(1800,2000,'3')]],visualLanguage=visual_language.REVISION)
        row=dict(type='parallel',first=0,last=1,phrases=['不会算仓位','不会设止损'],reason='并列',evidence='原词',role='问题')
        plan['nodes']=rea_agent.validate_nodes(plan,[row]);old=list(zoey_timeline.dialogue(plan))
        self.assertEqual(''.join(t for _,_,t,_ in old),'我2我3')
        plan['dialogueRevision']='zoey-caption-residual-20261125-v1'
        self.assertEqual(list(zoey_timeline.dialogue(plan)),[(0,1000,'我不会算仓位2',False),(1000,2000,'我不会设止损3',False)])
        plan['captions'][1][2]='我不会设止损好了'
        plan['speech'][0][-1]=(1800,2000,'好了')
        self.assertEqual(list(zoey_timeline.dialogue(plan))[-1],(1000,2000,'我不会设止损好了',False))

    def test_plain_statement_cannot_be_invented_as_a_question(self):
        plan=dict(captions=[[0,1000,'你单子肯定下不进去']],speech=[[(0,1000,'你单子肯定下不进去')]],visualLanguage=visual_language.REVISION)
        row=dict(type='question',first=0,last=0,wordSpans=[],reason='误判反问',evidence='原话',role='疑问')
        with self.assertRaisesRegex(ValueError,'没有实际问句依据'):rea_agent.validate_nodes(plan,[row])

    def test_separate_keyword_group_does_not_fragment_the_lower_sentence(self):
        plan=dict(captions=[[0,2000,'金额定挂单价格'],[2000,3000,'点这个按钮']],speech=[[(0,400,'金额'),(400,1200,'定挂单'),(1200,2000,'价格'),(2000,3000,'点这个按钮')]],visualLanguage=visual_language.REVISION)
        row=dict(type='pop',first=0,last=1,phrases=['定挂单','点这个按钮'],reason='操作重点',evidence='原话',role='重点')
        plan['nodes']=rea_agent.validate_nodes(plan,[row])
        before=list(zoey_timeline.dialogue(plan))
        self.assertEqual(before,[(0,400,'金额',False),(1200,2000,'价格',False)])
        plan['dialogueRevision']='zoey-caption-residual-20261125-v2'
        self.assertEqual(list(zoey_timeline.dialogue(plan)),[(0,2000,'金额定挂单价格',False)])
        self.assertEqual(plan['captions'][0][2],'金额定挂单价格')

    def test_collision_error_identifies_both_cue_ranges(self):
        plan=dict(captions=[[0,1000,'仓位'],[1000,2000,'止损']],speech=[[(0,1000,'仓位'),(1000,2000,'止损')]],visualLanguage=visual_language.REVISION)
        row=dict(type='pop',first=0,last=1,wordSpans=[[0,0]],reason='强调',evidence='原话',role='重点')
        with self.assertRaisesRegex(ValueError,'节点 0 pop 的字幕 0–1 与节点 1 pop 的字幕 1–1 重叠'):
            rea_agent.validate_nodes(plan,[row,dict(row,first=1,wordSpans=[[1,1]])])

    def test_literal_conclusion_is_mapped_to_its_actual_words_not_an_earlier_term(self):
        plan=dict(captions=[[0,1000,'定止损'],[1000,2000,'一步全部搞定']],speech=[[(0,400,'定'),(400,1000,'止损'),(1000,1300,'一步'),(1300,1600,'全部'),(1600,2000,'搞定')]],visualLanguage=visual_language.REVISION)
        row=dict(type='typewriter',first=0,last=1,phrases=['一步全部搞定'],reason='结尾回扣',evidence='原话',role='回扣')
        node=rea_agent.validate_nodes(plan,[row])[0]
        self.assertEqual((node['first'],node['last'],node['start'],node['labels'],node['wordSpans']),(1,1,1000,['一步全部搞定'],[[2,4]]))

    def test_literal_matching_rejects_modified_amount_and_negation(self):
        plan=dict(captions=[[0,2000,'最多亏50美金不会设止损']],speech=[[(0,400,'最多'),(400,700,'亏'),(700,1000,'50美金'),(1000,1400,'不会'),(1400,2000,'设止损')]])
        for phrase in ['最多亏500美金','会设止损','不会设置止损']:
            with self.assertRaises(ValueError):source_words.resolve_phrases(plan,dict(type='pop',first=0,last=0,phrases=[phrase]))

    def test_repeated_phrase_needs_a_specific_cue_range(self):
        plan=dict(captions=[[0,1000,'50美金'],[1000,2000,'50美金']],speech=[[(0,1000,'50美金'),(1000,2000,'50美金')]])
        row=dict(type='money',first=0,last=1,phrases=['50美金'])
        with self.assertRaisesRegex(ValueError,'重复'):source_words.resolve_phrases(plan,row)
        self.assertEqual(source_words.resolve_phrases(plan,dict(row,first=1))['wordSpans'],[[1,1]])

    def test_plain_decision_cannot_become_an_opening_effect(self):
        plan=dict(captions=[[0,1000,'普通说明']],speech=[[(0,1000,'普通说明')]],visualLanguage=visual_language.REVISION)
        row=dict(type='plain',first=0,last=0,phrases=[],reason='保留原画',evidence='图表原画',role='留白')
        self.assertEqual(rea_agent.validate_nodes(plan,[row]),[])
        with self.assertRaisesRegex(ValueError,'保留原画范围'):
            rea_agent.validate_nodes(plan,[row,dict(row,type='opening')])

    def test_retry_reports_range_collision_alongside_an_invalid_effect(self):
        plan=dict(captions=[[0,1000,'普通说明']],speech=[[(0,1000,'普通说明')]],visualLanguage=visual_language.REVISION)
        row=dict(type='plain',first=0,last=0,phrases=[],reason='留白',evidence='原话',role='说明')
        with self.assertRaises(ValueError) as caught:
            rea_agent.validate_nodes(plan,[row,dict(row,type='opening'),dict(row,type='pop',phrases=['不存在'])])
        self.assertIn('摘选',str(caught.exception))
        self.assertIn('保留原画范围',str(caught.exception))

    def test_diagram_collision_repair_preserves_cause_action_and_result(self):
        plan=dict(captions=[[0,1000,'空单'],[1000,2000,'割掉'],[2000,3000,'往上']],speech=[[(0,1000,'空单'),(1000,2000,'割掉'),(2000,3000,'往上')]],visualLanguage=visual_language.REVISION)
        row=dict(type='diagram',first=0,last=2,phrases=['空单','割掉','往上'],reason='因果',evidence='原话',role='机制')
        with self.assertRaisesRegex(ValueError,'不要删掉因果步骤'):
            rea_agent.validate_nodes(plan,[row,dict(row,type='pop',first=1,last=1,phrases=['割掉'])])

    def test_diagram_rejects_fragmented_verbs_without_changing_source_words(self):
        plan=dict(captions=[[0,1000,'挂那么多的突破多'],[1000,2000,'一触发就起来了']],speech=[[(0,200,'挂'),(200,500,'那么多的'),(500,1000,'突破多'),(1000,1100,'一'),(1100,1400,'触发'),(1400,1500,'就'),(1500,2000,'起来了')]],visualLanguage=visual_language.REVISION)
        row=dict(type='diagram',first=0,last=1,phrases=['挂','突破多','触发'],reason='机制',evidence='原话',role='因果')
        with self.assertRaisesRegex(ValueError,'完整意思'):rea_agent.validate_nodes(plan,[row])
        nodes=rea_agent.validate_nodes(plan,[dict(row,phrases=['突破多','触发','起来了'])])
        self.assertEqual(nodes[0]['labels'],['突破多','触发','起来了'])
        self.assertFalse(any(n['type']=='diagram' for n in zoey_timeline.content_pairs(plan['captions'])))

    def test_safe_subset_keeps_valid_ai_choice_and_reports_invented_text(self):
        plan=dict(captions=[[0,1000,'前高前低'],[1000,2000,'触发痛就起来了']],speech=[[(0,500,'前高'),(500,1000,'前低'),(1000,1200,'触发'),(1200,1400,'痛'),(1400,1600,'就'),(1600,2000,'起来了')]],visualLanguage=visual_language.REVISION)
        row=dict(type='link',first=0,last=0,phrases=['前高','前低'],reason='对照',evidence='原词',role='对照',referenceId='zoey-rules')
        bad=dict(row,type='diagram',first=1,last=1,phrases=['触发就起来了','起来了'])
        before=json.dumps(plan)
        nodes,kept,skipped=rea_agent.validated_subset(plan,[row,bad],{'zoey-rules':{'id':'zoey-rules'}},{})
        self.assertEqual([n['type'] for n in nodes],['link']);self.assertEqual(kept,[row]);self.assertEqual(skipped[0]['index'],1)
        self.assertIn('不是所选字幕中的完整原词',skipped[0]['reason']);self.assertEqual(json.dumps(plan),before)

    def test_safe_subset_cannot_bypass_visual_evidence_or_collision(self):
        plan=dict(captions=[[0,1000,'注意风险']],speech=[[(0,1000,'注意风险')]],visualLanguage=visual_language.REVISION)
        row=dict(type='pop',first=0,last=0,phrases=['注意风险'],reason='重点',evidence='原词',role='重点',referenceId='zoey-rules')
        nodes,kept,skipped=rea_agent.validated_subset(plan,[row,dict(row),dict(row,type='focus',phrases=[])],{'zoey-rules':{'id':'zoey-rules'}},{})
        self.assertEqual(len(nodes),1);self.assertEqual(len(skipped),2)

    def test_repeated_invalid_proposal_stops_after_two_calls_and_retains_review_warning(self):
        plan=dict(agentIdentity={'test':1},title='回归',showTitle=False,reviewNote='数字待核听',captions=[[0,1000,'少亏钱']],speech=[[(0,1000,'少亏钱')]],visualLanguage=visual_language.REVISION)
        folder=self.root/'run';(folder/'analysis').mkdir(parents=True)
        (folder/'analysis/breakdown.json').write_text(json.dumps(dict(source={},shots=[])))
        photo=folder/'frame.jpg';photo.write_bytes(b'test-frame')
        row=dict(type='pop',first=0,last=0,phrases=['少亏钱'],reason='重点',evidence='原话',role='重点',referenceId='zoey-rules')
        args=dict(summary='方案',nodes=[row,dict(row,phrases=['多赚钱'])])
        reply=dict(role='assistant',content='',tool_calls=[dict(function=dict(name='submit_edit_plan',arguments=args))])
        with patch.multiple(rea_agent,ROOT=self.root,RULES=self.book),patch.object(rea_agent,'identity',return_value=plan['agentIdentity']),patch.object(rea_agent,'analysis_source',return_value=folder/'source.mp4'),patch.object(rea_agent,'run_cli'),patch.object(rea_agent,'frame_at',return_value=(photo,dict(cue=0,highConfidenceFaces=1))),patch.object(rea_agent,'chat',return_value=reply) as chat:
            result=rea_agent._legacy_propose(plan,folder,lambda _:None,threading.RLock())
        self.assertEqual(chat.call_count,2)
        self.assertEqual([n['labels'] for n in result['nodes']],[['少亏钱']])
        self.assertEqual(len(result['agent']['skippedNodes']),1)
        self.assertIn('数字待核听',result['agent']['review']);self.assertIn('部分效果未通过校验',result['agent']['review'])

    def test_unique_ai_quote_can_recover_wrong_cue_hint_without_rewriting_text(self):
        plan=dict(captions=[[0,1000,'先讲背景'],[1000,2000,'不会设止损'],[2000,3000,'最后总结']],speech=[[(0,1000,'先讲背景'),(1000,2000,'不会设止损'),(2000,3000,'最后总结')]],visualLanguage=visual_language.REVISION)
        row=dict(type='pop',first=2,last=2,phrases=['不会设止损'],reason='强调能力缺口',evidence='原词',role='重点',referenceId='zoey-rules')
        refs={'zoey-rules':{'id':'zoey-rules'}};before=json.dumps(plan)
        node=rea_agent.validate_nodes(plan,[row],refs)[0]
        self.assertEqual((node['first'],node['last'],node['start'],node['labels']),(1,1,1000,['不会设止损']))
        self.assertEqual(node['timingSource'],'unique-source-quote');self.assertEqual(json.dumps(plan),before)
        for phrase in ['不设止损','不会设置止损']:
            with self.assertRaises(ValueError):rea_agent.validate_nodes(plan,[dict(row,phrases=[phrase])],refs)
        with self.assertRaises(ValueError):rea_agent.validate_nodes(plan,[row]) # Human cue bounds remain authoritative.
        plan['captions'][0][2]='不会设止损';plan['speech'][0][0]=(0,1000,'不会设止损')
        with self.assertRaises(ValueError):rea_agent.validate_nodes(plan,[row],refs) # Repeated words need an actual cue.


if __name__=='__main__':unittest.main()
