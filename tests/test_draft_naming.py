import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from pipeline import jianying_names as names
from review_engine.finishing import Finishing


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

    def test_launch_reply_uses_title_without_reinstalling_edited_draft(self):
        key='ab5319bc1601f68374d8047e'
        target=self.draft('工作台-高光05-V2-ab5319bc','旧技术名字',key)
        finish=Finishing.__new__(Finishing);finish.native_lock=threading.Lock()
        finish.ready=lambda _:dict(draft='ready',clip='05',ver=2,plan=json.dumps(dict(title=self.title,projectName='旧工作名')))
        before=(target/'draft_info.json').read_bytes()
        with patch('review_engine.finishing.JY_ROOT',self.root),patch('review_engine.finishing.APP',self.root),patch('review_engine.finishing.subprocess.run') as launch:
            self.assertEqual(finish.install_open(key)['name'],self.title)
            self.assertEqual(finish.install_open(key)['name'],self.title)
            self.assertEqual(launch.call_count,2)
        self.assertEqual((target/'draft_info.json').read_bytes(),before)


if __name__=='__main__':unittest.main()
