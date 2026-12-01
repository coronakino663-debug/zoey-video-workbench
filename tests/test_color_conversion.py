"""Color policy checks plus optional, real FFmpeg media regression tests."""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
from fractions import Fraction
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from pipeline import color_conversion as color


class ColorProfileTest(unittest.TestCase):
    def video(self, transfer='smpte2084'):
        return dict(color_primaries='bt2020', color_space='bt2020nc', color_transfer=transfer, color_range='tv')

    def test_pq_hlg_and_high_bit_sdr_are_different(self):
        for transfer in ('smpte2084', 'arib-std-b67'):
            self.assertIn('tonemap=', color.video_filter(color.profile(self.video(transfer))))
        sdr = dict(color_primaries='bt709', color_transfer='bt709', color_space='bt709', color_range='pc')
        self.assertNotIn('tonemap=', color.video_filter(color.profile(sdr)))
        self.assertTrue(color.needs_conversion(SimpleNamespace(bit_depth=10)))
        self.assertFalse(color.needs_conversion(SimpleNamespace(bit_depth=8)))

    def test_unknown_metadata_and_noncompatible_dolby_vision_fail_explicitly(self):
        with self.assertRaisesRegex(ValueError, '色彩标记'):
            color.profile(dict(self.video(), color_transfer=None))
        for transfer, compatibility in (('smpte2084', 1), ('arib-std-b67', 4)):
            v=dict(self.video(transfer), side_data_list=[dict(side_data_type='DOVI configuration record', dv_bl_signal_compatibility_id=compatibility)])
            self.assertTrue(color.profile(v)['hdr'])
            v['side_data_list'][0]['dv_bl_signal_compatibility_id']=0
            with self.assertRaisesRegex(ValueError, 'Dolby Vision'):
                color.profile(v)


MEDIA = all(importlib.util.find_spec(m) for m in ('imageio_ffmpeg', 'pymediainfo', 'pyJianYingDraft'))


@unittest.skipUnless(MEDIA, 'requires the media environment and FFprobe')
class ColorMediaTest(unittest.TestCase):
    def setUp(self):
        import imageio_ffmpeg
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name).resolve();self.ffmpeg=imageio_ffmpeg.get_ffmpeg_exe()

    def run_ff(self, *args):
        return subprocess.run([self.ffmpeg, '-nostdin', '-y', '-v', 'error', *map(str,args)],
                              check=True, capture_output=True, timeout=90).stdout

    def source(self, name='pq', *, rate='30', vfr=False, audio_offset=False):
        source=self.root/(name+'.mp4')
        primaries,transfer,matrix=(1,1,1) if name=='sdr' else (9,18 if name=='hlg' else 16,9)
        filters=['-vf', "select='not(eq(mod(n,4),0))'", '-fps_mode', 'vfr'] if vfr else []
        self.run_ff('-f','lavfi','-i',f'testsrc2=size=180x320:rate={rate}:duration=2',
                    *(['-itsoffset','0.2'] if audio_offset else []),
                    '-f','lavfi','-i','sine=frequency=660:sample_rate=48000:duration=2',
                    *filters,'-c:v','libx265','-preset','ultrafast','-pix_fmt','yuv420p10le',
                    '-x265-params',f'log-level=error:colorprim={primaries}:transfer={transfer}:colormatrix={matrix}',
                    '-c:a','aac',source)
        return source

    def plan(self, source):
        from pipeline.workflow import fingerprint
        return dict(source=fingerprint(source),ranges=[dict(sourceStart=200,sourceEnd=800,targetStart=0),
                    dict(sourceStart=1100,sourceEnd=1900,targetStart=600)],duration=1400,
                    captions=[[0,600,'第一句'],[600,1400,'第二句']],risk=['风险','提示'],
                    title='HDR 测试',projectName='合成技术测试',showTitle=False,effect=None,template='legacy')

    def close_frame_source(self):
        source=self.root/'hdr-close-frames.mov'
        # A valid VFR source with two distinct frames 1/30000 second apart.
        # With the old nominal encoder clock both become DTS 200200.
        self.run_ff('-f','lavfi','-i','testsrc2=size=180x320:rate=30000/1001:duration=8',
            '-itsoffset','0.2','-f','lavfi','-i','sine=sample_rate=48000:duration=8',
            '-vf',"settb=1/60000,setpts='PTS-if(eq(N,201),2000,0)'",
            '-c:v','libx264','-bf','0','-pix_fmt','yuv420p10le',
            '-enc_time_base:v','1:60000','-fps_mode','passthrough',
            '-color_primaries','bt2020','-color_trc','smpte2084','-colorspace','bt2020nc','-color_range','tv',
            '-bsf:v','h264_metadata=colour_primaries=9:transfer_characteristics=16:matrix_coefficients=9',
            '-c:a','aac',source)
        return source

    def video_clock(self,path):
        ffprobe=shutil.which('ffprobe') or next(str(p) for p in (
            Path('/opt/homebrew/bin/ffprobe'),Path('/usr/local/bin/ffprobe'),Path.home()/'.local/bin/ffprobe') if p.is_file())
        raw=subprocess.run([ffprobe,'-v','error','-select_streams','v:0','-show_packets','-show_streams',
            '-show_entries','packet=pts,dts:stream=time_base','-of','json',str(path)],capture_output=True,text=True,check=True,timeout=30)
        data=json.loads(raw.stdout);clock=Fraction(data['streams'][0]['time_base'])
        return sorted(p['pts']*clock for p in data['packets']),[p['dts']*clock for p in data['packets']]

    def test_close_vfr_frames_reproduce_old_dts_failure_then_preserve_timestamps(self):
        from pipeline import stage03_media
        source=self.close_frame_source();plan=self.plan(source);frozen=copy.deepcopy(plan)
        original_hash=hashlib.sha256(source.read_bytes()).hexdigest()
        original_clock,_=self.video_clock(source)
        self.assertEqual(min(b-a for a,b in zip(original_clock,original_clock[1:])),Fraction(1,30000))
        run=stage03_media.run
        def old_clock(args,folder):
            old=list(args);index=old.index('-enc_time_base:v');del old[index:index+2]
            return run(old,folder)
        with patch('pipeline.stage03_media.run',side_effect=old_clock):
            with self.assertRaisesRegex(ValueError,'Non-monotonic DTS; previous: 200200, current: 200200'):
                color.prepare(self.root/'cut',plan)
        self.assertNotIn('colorConversion',plan)
        self.assertFalse(list(self.root.rglob('conversion.json')))
        output=color.prepare(self.root/'cut',plan)
        pts,dts=self.video_clock(output)
        self.assertEqual(len(pts),len(original_clock))
        self.assertTrue(all(abs(a-b)<=Fraction(1,60000) for a,b in zip(pts,original_clock)))
        self.assertTrue(all(a<b for a,b in zip(dts,dts[1:])))
        self.assertEqual(self.run_ff('-i',source,'-map','0:a:0','-f','s16le','-'),
                         self.run_ff('-i',output,'-map','0:a:0','-f','s16le','-'))
        self.assertEqual({k:plan[k] for k in frozen},frozen)
        self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(),original_hash)

    def test_real_pq_hlg_sdr_conversion_preserves_audio_frames_and_original(self):
        from pipeline.workflow import fingerprint
        for kind in ('pq','hlg','sdr'):
            with self.subTest(kind=kind):
                source=self.source(kind);plan=self.plan(source);frozen=copy.deepcopy(plan)
                original=hashlib.sha256(source.read_bytes()).hexdigest()
                target=color.prepare(self.root/'cut',plan)
                out=color.probe(target);self.assertEqual(out['video']['color_transfer'],'bt709')
                self.assertEqual(out['video']['nb_frames'],'60')
                for file in (source,target):
                    audio=self.run_ff('-i',file,'-map','0:a:0','-f','s16le','-')
                    if file==source:expected=audio
                    else:self.assertEqual(audio,expected)
                self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(),original)
                self.assertEqual({k:plan[k] for k in frozen},frozen)
                with patch('pipeline.stage03_media.run',side_effect=AssertionError('cache must be reused')):
                    self.assertEqual(color.prepare(self.root/'another-cut',plan),target)
                # Corrupt/incomplete caches must regenerate, not become a successful result.
                Path(target).write_bytes(b'partial')
                self.assertEqual(color.prepare(self.root/'cut',plan),target)
                self.assertEqual(fingerprint(target)['edge_sha256'],plan['colorConversion']['source']['edge_sha256'])

    def test_rotation_vfr_and_delayed_audio_keep_source_timebase(self):
        for kwargs in (dict(vfr=True), dict(rate='30000/1001',audio_offset=True)):
            source=self.source(**kwargs);rotated=self.root/'rotated.mp4'
            self.run_ff('-display_rotation','90','-i',source,'-c','copy',rotated)
            plan=self.plan(rotated);target=color.prepare(self.root/'cut',plan)
            before,after=color.probe(rotated),color.probe(target)
            color.validate(before,after)
            self.assertEqual((after['video']['width'],after['video']['height']),(320,180))
            self.assertEqual(before['video']['nb_frames'],after['video']['nb_frames'])

    def test_conversion_failure_does_not_publish_a_partial_cache(self):
        source=self.source();plan=self.plan(source)
        with patch('pipeline.stage03_media.run',side_effect=ValueError('synthetic interruption')):
            with self.assertRaisesRegex(ValueError,'interruption'):
                color.prepare(self.root/'cut',plan)
        self.assertNotIn('colorConversion',plan)
        self.assertFalse(list(self.root.rglob('conversion.json')))
        self.assertFalse(list(self.root.rglob('source-sdr.mov')))
        self.assertTrue(Path(color.prepare(self.root/'cut',plan)).is_file())

    def test_modern_worker_adapts_before_analysis_and_keeps_original_identity(self):
        from review_engine.finishing import Finishing
        from review_engine import rea_agent
        from pipeline.draft_sources import full_digest
        source=self.source();plan=self.plan(source)
        plan.update(template='zoey-seven-v3',subtitleY=188.8,reviewNote='',
                    confirmedAt='synthetic test',agentIdentity={'engine':rea_agent.ENGINE},
                    speech=[[[0,600,'第一句']],[[600,1400,'第二句']]])
        finish=Finishing(self.root/'review.sqlite3',threading.RLock(),{})
        self.addCleanup(finish.pool.shutdown,wait=True)
        def suggestion(prepared,*args):
            self.assertEqual(prepared['source'],plan['source'])
            self.assertEqual(color.probe(color.working_source(prepared))['video']['color_transfer'],'bt709')
            return dict(nodes=[],agent=dict(model=rea_agent.MODEL),modelSeconds=0)
        with finish.db() as db:
            db.execute("INSERT INTO cuts(id,clip,ver,created,options,base,status) VALUES('hdr-test','01',1,0,?,?,'queued')",
                       (json.dumps(dict(mode='ai',showTitle=False,engine=rea_agent.ENGINE)),json.dumps(plan)))
        with patch('review_engine.rea_agent.propose',side_effect=suggestion):
            finish._render('hdr-test')
        row=finish.ready('hdr-test');rendered=json.loads(row['plan'])
        self.assertEqual(rendered['sourceSha256'],full_digest(source))
        self.assertEqual(rendered['source'],plan['source'])
        self.assertEqual(rendered['ranges'],plan['ranges'])
        finish._make_draft('hdr-test')
        self.assertEqual(finish.ready('hdr-test')['draft'],'ready')
        self.assertEqual(finish.ready('hdr-test')['plan'],row['plan'])
        document=json.loads((finish.folder/'hdr-test/draft/draft_info.json').read_text())
        self.assertEqual(document['materials']['videos'][0]['path'],color.working_source(rendered))

    def test_preview_draft_and_native_install_use_the_same_sdr_source_after_moving(self):
        from pipeline import stage03_media,stage03_draft
        from review_engine.finishing import Finishing
        source=self.source();plan=self.plan(source)
        folder=self.root/'cuts'/'test-cut';folder.mkdir(parents=True)
        stage03_media.render_preview(folder,plan)
        stage03_draft.build(folder,plan)
        document=json.loads((folder/'draft/draft_info.json').read_text())
        self.assertEqual(document['materials']['videos'][0]['path'],color.working_source(plan))
        preview=color.probe(folder/'preview.mp4')['video']
        self.assertEqual(preview['color_transfer'],'bt709')
        self.assertAlmostEqual(float(preview['duration']),plan['duration']/1000,delta=.05)
        frozen=json.dumps(plan)
        moved=self.root/'new-device'
        folder.parent.rename(moved)
        # Recreate a missing derived cache from the still matching original.
        shutil.rmtree(moved/'source-media')
        library=self.root/'native-library';library.mkdir()
        finish=Finishing.__new__(Finishing);finish.folder=moved;finish.native_lock=threading.Lock()
        finish.ready=lambda _:dict(draft='ready',clip='01',ver=1,plan=frozen)
        real=subprocess.run
        def launch_stub(args,**kwargs):
            if args[0]=='/usr/bin/open':return subprocess.CompletedProcess(args,0)
            return real(args,**kwargs)
        with patch('review_engine.finishing.JY_ROOT',library),patch('review_engine.finishing.APP',library),patch('review_engine.finishing.subprocess.run',side_effect=launch_stub):
            result=finish.install_open('test-cut')
        installed=library/result['name']
        native=json.loads((installed/'draft_info.json').read_text())
        pictures=native['materials']['videos']
        self.assertTrue(all(Path(v['path']).is_relative_to(installed) for v in pictures))
        self.assertTrue(all(color.probe(v['path'])['video']['color_transfer']=='bt709' for v in pictures))
        self.assertEqual(finish.ready('test-cut')['plan'],frozen)


if __name__=='__main__':unittest.main()
