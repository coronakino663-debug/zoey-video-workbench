import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from pipeline import jianying_names as names


class DraftNamingTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.title='持仓僵局：空单或割肉推升行情'

    def draft(self,folder,name,key='key'):
        path=self.root/folder;path.mkdir()
        (path/'draft_meta_info.json').write_text(json.dumps(dict(draft_name=name,draft_id=folder,draft_fold_path=str(path),other='保留')))
        (path/'.workbench-version').write_text(key)
        (path/'draft_info.json').write_text('native human-edited timeline — do not replace')
        return path

    def test_video_title_is_used_instead_of_internal_project_name(self):
        plan=dict(title=self.title,projectName='持仓结构下多空套牢盘对行情的影响分析')
        self.assertEqual(names.video_title(plan),self.title)
        self.assertEqual(names.display_name(self.root,self.root/'internal-id',plan),self.title)
        self.assertEqual(names.video_title(dict(title='行情/策略：示例')), '行情/策略：示例')

    def test_same_title_gets_short_stable_suffix(self):
        self.draft('first',self.title,'first')
        second=self.draft('second',self.title+'（2）','second')
        plan=dict(title=self.title)
        self.assertEqual(names.display_name(self.root,second,plan),self.title+'（2）')
        self.assertEqual(names.display_name(self.root,self.root/'third',plan),self.title+'（3）')

    def test_rename_preserves_timeline_identity_and_other_native_projects(self):
        target=self.draft('old-folder','工作台-高光05-V2-abc')
        index=dict(all_draft_store=[dict(draft_fold_path=str(target),draft_name='old',other='保留'),dict(draft_fold_path='/other',draft_name='人工工程')],draft_ids=['same-id'])
        (self.root/'root_meta_info.json').write_text(json.dumps(index))
        before=(target/'draft_info.json').read_bytes()
        names.sync_name(self.root,target,'key',self.title)
        meta=json.loads((target/'draft_meta_info.json').read_text())
        self.assertEqual(meta['draft_name'],self.title);self.assertEqual(meta['draft_id'],'old-folder')
        after=json.loads((self.root/'root_meta_info.json').read_text())
        self.assertEqual(after['all_draft_store'][0]['draft_name'],self.title)
        self.assertEqual(after['all_draft_store'][1],index['all_draft_store'][1])
        self.assertEqual(after['draft_ids'],index['draft_ids'])
        self.assertEqual((target/'draft_info.json').read_bytes(),before)
        stamp=(target/'draft_meta_info.json').stat().st_mtime_ns
        names.sync_name(self.root,target,'key',self.title)
        self.assertEqual((target/'draft_meta_info.json').stat().st_mtime_ns,stamp)
        with self.assertRaises(ValueError):names.sync_name(self.root,target,'unrelated','bad')

    def test_native_renamed_folder_is_reused_by_identity(self):
        target=self.draft('用户移动后的目录',self.title)
        self.assertEqual(names.installed_target(self.root,'key','original-folder'),target)

    def test_open_preserves_name_and_native_edits(self):
        from review_engine.finishing import Finishing
        key='ab5319bc1601f68374d8047e'
        target=self.draft('工作台-高光05-V2-ab5319bc','旧技术名字',key)
        finish=Finishing.__new__(Finishing);finish.native_lock=threading.Lock();finish.folder=self.root
        (target/'draft_meta_info.json').write_bytes(b'opaque native metadata')
        finish.ready=lambda _:dict(draft='ready',clip='05',ver=2,plan='')  # Reopen by marker alone.
        native = '在剪映改过的名字'
        (self.root/'root_meta_info.json').write_text(json.dumps(dict(all_draft_store=[
            dict(draft_fold_path=str(target), draft_name=native)])))
        before = {p: p.read_bytes() for p in (target/'draft_info.json', target/'draft_meta_info.json', self.root/'root_meta_info.json')}
        with patch('review_engine.finishing.JY_ROOT',self.root),patch('review_engine.finishing.APP',self.root),patch('review_engine.finishing.subprocess.run') as launch:
            self.assertEqual(finish.install_open(key)['name'],native)
            self.assertEqual(finish.install_open(key)['name'],native)
            self.assertEqual(launch.call_count,2)
            self.draft('重复标记', '另一份', key)
            with self.assertRaisesRegex(ValueError, '多个'):
                finish.install_open(key)
            self.assertEqual(launch.call_count,2)
        for path, original in before.items():
            self.assertEqual(path.read_bytes(), original)

    def test_opaque_metadata_skips_name_sync_and_preserves_index(self):
        target = self.draft('native-folder', '索引中的名字')
        index = self.root/'root_meta_info.json'
        index.write_text(json.dumps({'all_draft_store': [{'draft_fold_path': str(target), 'draft_name': '索引中的名字'}]}))
        for opaque in (b'not plain JSON', bytes([255, 254, 99]), b'', b'[]'):
            with self.subTest(opaque=opaque):
                meta = target/'draft_meta_info.json'
                meta.write_bytes(opaque)
                before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in (index, meta, target/'draft_info.json')}
                names.sync_name(self.root, target, 'key', self.title)
                self.assertEqual(names.native_name(target, names.library_index(self.root)), '索引中的名字')
                for path, signature in before.items():
                    self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), signature)
        index.unlink()
        self.assertEqual(names.native_name(target, names.library_index(self.root)), target.name)
        self.draft('duplicate', '另一个工程')
        with self.assertRaisesRegex(ValueError, '多个'):
            names.sync_name(self.root, target, 'key', self.title)

    def test_safe_folder_collision_with_native_opaque_draft(self):
        first = self.root/'复盘／周三'
        first.mkdir()
        (first/'draft_meta_info.json').write_bytes(b'opaque')
        title = '复盘/周三'
        self.assertEqual(names.display_name(self.root,self.root/'unused',dict(title=title)), '复盘／周三（2）')
        self.assertLess(len(names.file_stem('复盘'*200).encode()), 200)
        self.assertNotIn(names.file_stem('..'), ('','.', '..'))

    def test_primary_labels_follow_timeline_order_and_skip_auxiliary_tracks(self):
        paths = [self.root/f for f in ['protected-1.mp4','protected-0.mp4','反应.mp4']]
        videos = [dict(id=str(i),path=str(p),material_name=p.name) for i,p in enumerate(paths)]
        def track(name,*ids):
            return dict(name=name,type='video',segments=[dict(material_id=id) for id in ids])
        document = dict(materials=dict(videos=videos), tracks=[track('实拍画面','1','0','1'),track('反应画中画','2')])
        files = names.label_main_media(document,self.title,paths)
        self.assertEqual(files[paths[1].resolve()], self.title+' · 片段 01.mp4')
        self.assertEqual(videos[0]['material_name'], self.title+' · 片段 02.mp4')
        self.assertEqual(videos[2]['material_name'], '反应.mp4')

    def test_legacy_opaque_timeline_reports_only_installed_main_filenames(self):
        target=self.draft('历史工程','人工名')
        assets=target/'assets';assets.mkdir()
        (assets/'protected-0.mp4').write_bytes(b'safe frames')
        original=self.root/'export';original.mkdir()
        videos=[dict(id='main',path='/source/protected-0.mp4'),dict(id='reaction',path='/source/reaction.mp4')]
        tracks=[dict(name='实拍画面',type='video',segments=[dict(material_id='main')])]
        (original/'draft_info.json').write_text(json.dumps(dict(materials=dict(videos=videos),tracks=tracks)))
        self.assertEqual(names.installed_filenames(target,original),['protected-0.mp4'])

    def test_first_install_renames_primary_file_and_recovers_cached_draft(self):
        from pipeline.workflow import fingerprint
        from review_engine.finishing import Finishing
        key='e3f4a567abcd000000000001'
        library=self.root/'library'; library.mkdir()
        work=self.root/'outputs'/key; draft=work/'draft'; draft.mkdir(parents=True)
        source=self.root/'source.mp4'; source.write_bytes(b'original')
        primary=work/'draft-protected-0.mp4'; primary.write_bytes(b'protected frames')
        voice=work/'voice-0.wav';voice.write_bytes(b'voice')
        (library/self.title).mkdir()
        old = self.root/'previous-device'/key
        document=dict(tracks=[dict(type='video', name='实拍画面',segments=[dict(material_id='main')])],
                      materials=dict(videos=[dict(id='main', path=str(old/primary.name),material_name=primary.name)],
                                     audios=[dict(path=str(old/voice.name))]))
        (draft/'draft_info.json').write_text(json.dumps(document))
        (draft/'draft_meta_info.json').write_text(json.dumps(dict(draft_id='unique', draft_fold_path=str(old/'draft'))))
        finish=Finishing.__new__(Finishing);finish.folder=work.parent;finish.native_lock=threading.Lock()
        plan=dict(title=self.title,projectName='内部名',source=fingerprint(source),subject=dict(mode='auto'))
        finish.ready=lambda _:dict(draft='ready',clip='01',ver=1,plan=json.dumps(plan))
        installed=self.title+'（2）'
        import subprocess
        run=subprocess.run
        def open_stub(args,**kwargs):
            if args[0]=='/usr/bin/open':
                return subprocess.CompletedProcess(args,0)
            return run(args,**kwargs)
        with patch('review_engine.finishing.JY_ROOT',library), patch('review_engine.finishing.APP',library), patch('review_engine.finishing.subprocess.run',side_effect=open_stub):
            # A protected cut carries its own picture and audio; it can be installed
            # after the raw recording moves, only if every referenced asset is present.
            source.rename(self.root/'moved.mp4')
            voice.rename(work/'missing.wav')
            with self.assertRaisesRegex(ValueError,'画面或音频缺失'):
                finish.install_open(key)
            self.assertFalse((library/installed).exists())
            (work/'missing.wav').rename(voice)
            self.assertEqual(finish.install_open(key)['name'], installed)
            self.assertEqual(finish.install_open(key)['name'], installed)
        target=library/installed
        info=json.loads((target/'draft_info.json').read_text())
        main=info['materials']['videos'][0]
        self.assertEqual(names.installed_filenames(target,draft), [installed+'.mp4'])
        self.assertEqual(main['material_name'],installed+'.mp4')
        self.assertEqual(Path(main['path']),target/'assets'/(installed+'.mp4'))
        self.assertEqual(Path(main['path']).read_bytes(),primary.read_bytes())
        self.assertEqual(Path(info['materials']['audios'][0]['path']).read_bytes(),voice.read_bytes())
        self.assertFalse((target/'assets'/source.name).exists())
        self.assertEqual(json.loads((draft/'draft_info.json').read_text()),document)



if __name__=='__main__':unittest.main()
