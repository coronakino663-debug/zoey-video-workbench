import copy
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from pipeline import media_inputs as media
from pipeline.canvas_layout import Layout,configure
from pipeline.workflow import Workflow


class MediaPolicyTest(unittest.TestCase):
    def test_landscape_choice_is_required_and_saved_per_source_before_queueing(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);source=root/'wide.mp4';source.write_bytes(b'fixture')
            def inspect(s):
                return dict(key=media.source_key(s),name=s['name'],orientation='landscape',width=1920,height=1080)
            wf=Workflow(root,inspect_source=inspect)
            payload=dict(paths=[str(source)])
            with self.assertRaises(media.FramingRequired) as error:wf.create_preparation(payload)
            self.assertEqual(wf.preparations(),[])
            report=error.exception.sources[0]
            prep=wf.create_preparation(dict(payload,mediaChoices={report['key']:'landscape'}))
            self.assertEqual(prep['sources'][0]['media']['framing'],'landscape')
            restart=Workflow(root,inspect_source=inspect)
            self.assertEqual(restart.get_preparation(prep['id'])['sources'][0]['media']['framing'],'landscape')
            source.write_bytes(b'changed bytes')
            with self.assertRaises(media.FramingRequired):wf.create_preparation(dict(payload,mediaChoices={report['key']:'landscape'}))

    def test_landscape_layout_translates_without_stretching_glyphs_or_drawings(self):
        plan=dict(framing='landscape',subtitleY=188.8)
        configure(plan,1920,1080);layout=Layout(plan)
        self.assertTrue(layout.wide)
        self.assertEqual(layout.point(360,755,'caption')[1],1088)
        self.assertEqual(layout.point(360,1008,'bottom-risk')[1],1216)
        node=dict(type='diagram',cardX=390,cardY=580)
        body=r'{\pos(0,0)\p1}m 100 200 l 150 200 150 250'
        result=layout.body(body,node=node)
        self.assertIn('m 100 200 l 150 200 150 250',result)
        text=layout.body(r'{\move(360,700,360,755,0,220)\fs40}正文','caption')
        self.assertIn(r'\fs40',text)
        self.assertIn(',0,220)',text)
        self.assertEqual(Layout({}).body(body),body)


try:
    import test_color_conversion as color_tests
    MEDIA=color_tests.MEDIA
except ImportError:
    MEDIA=False
    color_tests=None


@unittest.skipUnless(MEDIA,'requires the media environment')
class MediaAdaptationTest(color_tests.ColorMediaTest if color_tests else unittest.TestCase):
    # Reuse the media fixture helpers without repeating its inherited test cases.
    for _name in dir(color_tests.ColorMediaTest if color_tests else unittest.TestCase):
        if _name.startswith('test_'):locals()[_name]=None

    def test_existing_confirmed_task_prompts_once_and_freezes_choice_per_cut(self):
        from review_engine.finishing import Finishing
        source=self.source();wide=self.root/'wide.mp4'
        self.run_ff('-display_rotation','90','-i',source,'-c','copy',wide)
        plan=self.plan(wide);plan.update(confirmedAt='isolated test',reviewNote='')
        finish=Finishing(self.root/'review.sqlite3',threading.RLock(),{})
        self.addCleanup(finish.pool.shutdown,wait=True)
        with finish.db() as db:
            db.execute('CREATE TABLE review(id INTEGER PRIMARY KEY, body TEXT)')
            db.execute("INSERT INTO review VALUES(1,'{}')")
        payload=dict(clip='01',version=1,mode='base',showTitle=False,guestStyle='mosaic')
        with patch('review_engine.finishing.frozen_plan',side_effect=lambda *_:copy.deepcopy(plan)), \
             patch('review_engine.font_resources.snapshot',return_value={}), \
             patch('review_engine.zoey_timeline.sound_refs',return_value={}), \
             patch.object(finish.pool,'submit'):
            with self.assertRaises(media.FramingRequired):finish.enqueue(payload)
            report=finish.media_options(payload)['sources'][0]
            with self.assertRaises(media.FramingRequired):finish.media_options(dict(payload,choices={}))
            finish.media_options(dict(payload,choices={report['key']:'landscape'}))
            first=finish.enqueue(payload)
            self.assertTrue(finish.enqueue(payload)['reused'])
            finish.media_options(dict(payload,choices={report['key']:'portrait-fit'}))
            second=finish.enqueue(payload)
            self.assertNotEqual(first['id'],second['id'])
            with finish.db() as db:
                rows=list(db.execute('SELECT base FROM cuts ORDER BY created'))
                self.assertEqual(json.loads(rows[0][0])['framing'],'landscape')
                self.assertEqual(json.loads(rows[1][0])['framing'],'portrait-fit')
                self.assertEqual(db.execute('SELECT body FROM review').fetchone()[0],'{}')
                self.assertEqual(finish._media_report(plan,db)['framing'],'portrait-fit')

    def test_fractional_and_variable_rates_keep_audio_samples_and_cut_mapping(self):
        from pipeline import stage03_media,stage03_draft
        for index,kwargs in enumerate((dict(rate='30000/1001',audio_offset=True),dict(rate='24000/1001'),dict(vfr=True))):
            with self.subTest(kwargs=kwargs):
                source=self.source(**kwargs);plan=self.plan(source)
                plan.update(mediaPolicy=media.REVISION,framing='source');before=copy.deepcopy(plan)
                folder=self.root/str(index);folder.mkdir()
                output=media.prepare(folder,plan)
                out=media.color.probe(output)['video']
                self.assertEqual(out['avg_frame_rate'].split('/')[1],'1')
                for path in (source,output):
                    samples=self.run_ff('-i',path,'-map','0:a:0','-f','s16le','-')
                    if path==source:expected=samples
                    else:self.assertEqual(samples,expected)
                stage03_media.render_preview(folder,plan);stage03_draft.build(folder,plan)
                doc=json.loads((folder/'draft/draft_info.json').read_text())
                self.assertEqual(doc['duration'],plan['duration']*1000)
                self.assertEqual(plan['source'],before['source']);self.assertEqual(plan['ranges'],before['ranges'])

    def test_prores_and_mkv_opus_keep_decoded_audio_samples(self):
        for index,(codec,audio,ext) in enumerate((('prores_ks','pcm_s16le','mov'),('libvpx-vp9','libopus','mkv'))):
            with self.subTest(codec=codec):
                source=self.root/f'codec-{index}.{ext}'
                self.run_ff('-f','lavfi','-i','testsrc2=size=180x320:rate=25:duration=2',
                    '-f','lavfi','-i','sine=sample_rate=48000:duration=2','-c:v',codec,'-c:a',audio,
                    '-color_primaries','bt709','-color_trc','bt709','-colorspace','bt709','-color_range','tv',source)
                plan=self.plan(source);plan.update(mediaPolicy=media.REVISION,framing='source')
                output=media.prepare(self.root/f'codec-{index}',plan)
                self.assertEqual(media.color.probe(output)['video']['codec_name'],'h264')
                self.assertEqual(self.run_ff('-i',source,'-map','0:a:0','-f','s16le','-'),
                                 self.run_ff('-i',output,'-map','0:a:0','-f','s16le','-'))

    def test_close_hdr_frames_reach_fixed_rate_preview_and_native_draft(self):
        from pipeline import stage03_media,stage03_draft
        from review_engine import zoey_media,zoey_draft
        source=self.close_frame_source();plan=self.plan(source)
        plan.update(mediaPolicy=media.REVISION,framing='source',subtitleY=188.8,nodes=[],sounds={},
                    speech=[[[0,600,'第一句']],[[600,1400,'第二句']]],
                    ranges=[dict(sourceStart=6400,sourceEnd=7000,targetStart=0),
                            dict(sourceStart=7100,sourceEnd=7900,targetStart=600)])
        frozen=copy.deepcopy(plan);folder=self.root/'cut';folder.mkdir()
        picture=media.prepare(folder,plan)
        self.assertEqual(media.color.probe(picture)['video']['avg_frame_rate'],'30/1')
        self.assertEqual(self.run_ff('-i',source,'-map','0:a:0','-f','s16le','-'),
                         self.run_ff('-i',picture,'-map','0:a:0','-f','s16le','-'))
        for render,build in ((stage03_media.render_preview,stage03_draft.build),(zoey_media.render,zoey_draft.build)):
            render(folder,plan);build(folder,plan)
            self.assertEqual(media.color.probe(folder/'preview.mp4')['video']['avg_frame_rate'],'30/1')
            doc=json.loads((folder/'draft/draft_info.json').read_text())
            self.assertEqual(doc['materials']['videos'][0]['path'],picture)
            self.assertEqual(doc['duration'],1400000)
        self.assertEqual(plan['source'],frozen['source']);self.assertEqual(plan['ranges'],frozen['ranges'])

    def test_horizontal_both_choices_reach_preview_and_editable_native_draft(self):
        from review_engine import zoey_media,zoey_draft
        from review_engine import zoey_timeline,visual_language,native_diagram,diagram_layout,scene_motion
        source=self.source();rotated=self.root/'horizontal.mp4'
        self.run_ff('-display_rotation','90','-i',source,'-c','copy',rotated)
        report=media.inspect_source(self.plan(rotated)['source'])
        self.assertEqual(report['orientation'],'landscape')
        plan=self.plan(rotated)
        plan.update(mediaPolicy=media.REVISION,subtitleY=188.8,template='zoey-seven-v3',nodes=[],
                    speech=[[[0,600,'这是第一句']],[[600,1400,'还有第二句']]],
                    captions=[[0,600,'这是第一句'],[600,1400,'还有第二句']],showTitle=True)
        plan.update(visualLanguage=visual_language.REVISION,nativeDiagram=native_diagram.REVISION,
                    diagramRevision=diagram_layout.REVISION,sceneMotion=scene_motion.REVISION,sounds={})
        plan['nodes']=zoey_timeline.node_list(plan,[dict(type='diagram',first=0,last=0,labels=['第一','句']),
                    dict(type='pop',first=1,last=1,labels=['第二','句']),dict(type='shake',first=1,last=1,labels=[])])
        with self.assertRaises(media.FramingRequired):media.prepare(self.root/'missing',copy.deepcopy(plan))
        for choice,shape in [('landscape',(320,180)),('portrait-fit',(720,1280))]:
            with self.subTest(choice=choice):
                p=copy.deepcopy(plan);p['framing']=choice;folder=self.root/choice;folder.mkdir()
                media.prepare(folder,p);zoey_media.locate(p,self.root/'landmarks-cache')
                zoey_media.render(folder,p);zoey_draft.build(folder,p)
                meta=media.color.probe(folder/'preview.mp4')['video']
                self.assertEqual((meta['width'],meta['height']),shape)
                doc=json.loads((folder/'draft/draft_info.json').read_text())
                self.assertEqual((doc['canvas_config']['width'],doc['canvas_config']['height']),shape)
                self.assertEqual(doc['duration'],1400000)
                self.assertTrue(any('图解' in t['name'] for t in doc['tracks']))
                self.assertTrue(any('词2' in t['name'] for t in doc['tracks']))
                caption=next(t for t in doc['tracks'] if t['name']=='对白字幕')['segments'][0]
                risk=next(t for t in doc['tracks'] if t['name']=='底部风险提示')['segments'][0]
                self.assertGreater(caption['clip']['transform']['y'],risk['clip']['transform']['y'])
                self.assertEqual(p['source'],plan['source'])

    def test_cache_reuse_failure_recovery_and_legacy_source_id(self):
        source=self.source(rate='30000/1001');plan=self.plan(source)
        plan['source']['id']='legacy-source-id';plan.update(mediaPolicy=media.REVISION,framing='source')
        output=media.prepare(self.root/'cut',plan)
        with patch('pipeline.stage03_media.run',side_effect=AssertionError('must reuse')):
            self.assertEqual(media.prepare(self.root/'another',plan),output)
        Path(output).write_bytes(b'incomplete')
        with patch('pipeline.stage03_media.run',side_effect=ValueError('interrupted')):
            with self.assertRaisesRegex(ValueError,'interrupted'):media.prepare(self.root/'cut',plan)
        recovered=media.prepare(self.root/'cut',plan)
        self.assertEqual(media.color.probe(recovered)['video']['avg_frame_rate'],'30/1')


if __name__=='__main__':unittest.main()
