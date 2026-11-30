import copy
import tempfile
import unittest
from pathlib import Path
from review_engine import zoey_timeline as timeline,zoey_media,visual_language as visual
from review_engine import source_words,rea_agent,visual_motion

class VisualLanguageTest(unittest.TestCase):
    def test_plain_emphasis_has_no_outline_but_sticker_and_title_keep_theirs(self):
        p=self.plan();p['emphasisStyle']=visual_motion.EMPHASIS_REVISION
        n=dict(type='cross',start=0,end=2000,beats=[(0,'不能')],face=[360,500])
        body=zoey_media.graphical(p,n)
        word=next(row for row in body.splitlines() if row.endswith('不能'))
        sticker=next(row for row in body.splitlines() if row.endswith('×'))
        self.assertIn(r'\bord0\shad2',word)
        self.assertIn(r'\bord3',sticker)
        title=visual_motion.titles(p,zoey_media.event,zoey_media.tag)
        self.assertIn(r'\bord3',title)
        callout=zoey_media.graphical(p,dict(n,type='callout'))
        self.assertIn(r'\bord0\shad2',callout)
        self.assertNotIn(r'\bord2',callout)
        p.pop('emphasisStyle')
        old=zoey_media.graphical(p,n)
        self.assertIn(r'\bord2\shad1.5',next(row for row in old.splitlines() if row.endswith('不能')))
        self.assertIn(r'\bord2\shad2',zoey_media.graphical(p,dict(n,type='callout')))

    def plan(self):
        return dict(visualLanguage=visual.REVISION,subtitleY=202,title='如何先算败？再决定仓位',titleStyle='question-answer',showTitle=True,duration=6000,
            captions=[[0,2000,'最多亏50美金'],[2000,4000,'你们怕了什么'],[4000,6000,'天道酬勤大数法则']],
            speech=[[(0,400,'最多'),(400,700,'亏'),(700,1400,'50'),(1400,2000,'美金'),(2000,2500,'你们'),(2500,3000,'怕了'),(3000,4000,'什么'),(4000,5000,'天道酬勤'),(5000,6000,'大数法则')]],
            risk=['个人复盘分析，不构成投资建议','理财有风险，投资需谨慎'],sounds={},nodes=[])
    def node(self,kind,first,last,labels):return dict(type=kind,first=first,last=last,labels=labels,role='amount',reason='验证来源映射',intensity='medium')
    def test_amount_requires_exact_source_and_word_time(self):
        p=self.plan()
        with self.assertRaises(ValueError):timeline.node_list(p,[self.node('money',0,0,['500美金'])])
        n=timeline.node_list(p,[self.node('money',0,0,['50美金'])])[0]
        self.assertEqual(timeline.beats(p,n),[(700,'50美金')])
    def test_model_cannot_rewrite_amount_or_select_outside_approved_cue(self):
        p=self.plan();row=dict(type='money',first=0,last=0,wordSpans=[[2,3]],role='金额强调',intensity='medium',evidence='原话最多亏50美金')
        n=rea_agent.validate_nodes(p,[row])[0]
        self.assertEqual(n['labels'],['50美金'])
        with self.assertRaises(ValueError):rea_agent.validate_nodes(p,[dict(row,labels=['500美金'])])
        with self.assertRaises(ValueError):rea_agent.validate_nodes(p,[dict(row,wordSpans=[[4,5]])])
    def test_second_occurrence_keeps_its_actual_word_time_and_first_subtitle(self):
        p=self.plan();p.update(captions=[[0,2000,'50美金50美金']],speech=[[(0,500,'50'),(500,1000,'美金'),(1000,1500,'50'),(1500,2000,'美金')]])
        row=source_words.resolve(p,dict(type='money',first=0,last=0,wordSpans=[[2,3]],role='amount'))
        p['nodes']=timeline.node_list(p,[row]);self.assertEqual(timeline.beats(p,p['nodes'][0]),[(1000,'50美金')])
        self.assertEqual(list(timeline.dialogue(p)),[(0,1000,'50美金',False)])
    def test_three_long_phrases_stack_above_tracked_presenter_without_collision(self):
        p=self.plan();p['nodes']=[dict(type='pop',enabled=True,start=0,end=6000,face=[360,422],position='auto',labels=['不会算仓位','不会设止损','不会设止盈'])]
        p['faceReview']=[dict(part=0,presenterSamples=[[3000,.4,.45,.12,.12]])]
        zoey_media.fit_text_groups(p);node=p['nodes'][0];boxes=node['textLayouts']
        self.assertEqual(node['face'],[331,653]);self.assertEqual(len({b['x'] for b in boxes}),1)
        self.assertTrue(all(boxes[i+1]['y']-boxes[i]['y']>boxes[i]['size'] for i in range(2)))
        self.assertLess(boxes[-1]['y']+boxes[-1]['size']/2,node['face'][1]-70)
    def test_only_replaced_words_leave_dialogue(self):
        p=self.plan();p['nodes']=timeline.node_list(p,[self.node('money',0,0,['50美金'])])
        rows=list(timeline.dialogue(p));self.assertEqual(''.join(t for _,_,t,_ in rows),'最多亏你们怕了什么天道酬勤大数法则')
        self.assertTrue(all(a<b for a,b,_,_ in rows))
    def test_dense_question_can_layer_with_opening_but_two_text_designs_cannot_collide(self):
        p=self.plan();timeline.node_list(p,[self.node('opening',0,0,[]),self.node('question',0,0,[])])
        with self.assertRaises(ValueError):timeline.node_list(p,[self.node('money',0,0,['50美金']),self.node('glow',0,0,['50美金'])])
    def test_shrink_automatic_has_all_linked_parts_and_old_plan_is_unchanged(self):
        p=self.plan();n=timeline.node_list(p,[self.node('shake',0,0,[])],ai=True)[0]
        self.assertEqual((n['scale'],n['shakeHz'],n['voiceEffect'],n['restoreAt']),(.8,1.6,'megaphone',2000))
        old=copy.deepcopy(p);old.pop('visualLanguage');legacy=timeline.node_list(old,[self.node('shrink',0,0,[])])[0]
        self.assertNotIn('shakeHz',legacy)
    def test_one_sound_for_parallel_group_and_no_double_knock(self):
        p=self.plan();p['nodes']=timeline.node_list(p,[self.node('question',1,1,[]),self.node('focus',1,1,[]),self.node('parallel',2,2,['天道酬勤','大数法则'])])
        for n in p['nodes']:n['beats']=timeline.beats(p,n)
        events=visual.sound_events(p)
        self.assertEqual([(n['kind'],n['start']) for n in events],[('focus',2000),('whoosh',4000)])
    def test_outer_risk_and_full_title_are_separate_from_scaled_scene(self):
        p=self.plan();p['nodes']=timeline.node_list(p,[self.node('money',0,0,['50美金'])])
        for n in p['nodes']:n.update(beats=timeline.beats(p,n),face=[360,500],points=[[360,400]],cardX=360,cardY=850)
        with tempfile.TemporaryDirectory() as folder:
            d=Path(folder);zoey_media.layers(d,p)
            body=(d/'layers.ass').read_text();risk=(d/'risk.ass').read_text();title=(d/'title.ass').read_text()
            self.assertNotIn('理财有风险',body);self.assertIn('理财有风险',risk)
            self.assertIn('如何先算败？',title);self.assertIn('再决定仓位',title)
            self.assertIn('50美金',body);self.assertNotIn('500美金',body)

    def test_graphic_hold_preserves_voice_and_yields_to_next_effect(self):
        p=self.plan();p['nodes']=timeline.node_list(p,[self.node('pop',0,0,['50美金'])])
        n=p['nodes'][0];n['beats']=[(1900,'50美金')]
        original=(n['start'],n['end'],n['quote'],copy.deepcopy(p['speech']),list(timeline.dialogue(p)))
        visual.reading_holds(p)
        self.assertEqual(n['displayEnd'],2850)
        self.assertEqual(original,(n['start'],n['end'],n['quote'],p['speech'],list(timeline.dialogue(p))))
        p['nodes'].append(dict(type='diagram',enabled=True,start=2400,end=3500))
        visual.reading_holds(p);self.assertEqual(n['displayEnd'],2400)
        p['duration']=2200;visual.reading_holds(p);self.assertEqual(n['displayEnd'],2200)
        n.pop('displayEnd');p['visualLanguage']='zoey-visual-20261124-v1';visual.reading_holds(p)
        self.assertNotIn('displayEnd',n)
if __name__=='__main__':unittest.main()
