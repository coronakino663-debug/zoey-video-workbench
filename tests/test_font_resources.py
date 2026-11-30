import copy
import json
import tempfile
import unittest
from pathlib import Path
from review_engine import font_resources as fonts
from pipeline.stage03_media import write_layers


class FontResourcesTest(unittest.TestCase):
    def test_diagram_font_uses_material_role_without_rewriting_or_matching_text(self):
        plan={'fonts':fonts.snapshot(),'nativeFontBindings':fonts.NATIVE_BINDING_REVISION}
        def material(key):
            return {'id':key,'content':json.dumps({'text':'行情会','styles':[{'font':{'id':'','path':'D:'},'size':5.97}]},ensure_ascii=False)}
        doc={'materials':{'texts':[material('diagram'),material('title')]}}
        with tempfile.TemporaryDirectory() as temp:
            result=fonts.bind_native(copy.deepcopy(doc),Path(temp),plan,{'diagram':'risk'})
            diagram,title=result['materials']['texts']
            self.assertEqual(diagram['font_name'],'Arial Unicode MS')
            body=json.loads(diagram['content'])
            self.assertEqual(body['text'],'行情会')
            self.assertEqual(body['styles'][0]['size'],5.97)
            self.assertTrue(Path(body['styles'][0]['font']['path']).is_file())
            self.assertEqual(title,doc['materials']['texts'][1])
            historical=fonts.bind_native(copy.deepcopy(doc),Path(temp),{'fonts':plan['fonts']},{'diagram':'risk'})
            self.assertEqual(historical,doc)

    def test_version_copy_survives_cache_removal_and_rejects_tampering(self):
        plan={'fonts':fonts.snapshot()}
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp)
            root=fonts.prepare(folder,plan)
            for item in plan['fonts']['roles'].values():item['path']='/missing-font-cache.ttf'
            self.assertEqual(fonts.prepare(folder,plan),root)
            target=root/plan['fonts']['roles']['caption']['file']
            target.write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError,'已变化'):fonts.prepare(folder,plan)

    def test_native_embedded_json_font_path_is_relocated(self):
        plan={'fonts':fonts.snapshot()}
        role=plan['fonts']['roles']['caption']
        material={'content':json.dumps({'text':'原话 D: 不改写','styles':[{'font':{'id':role['resourceId'],'path':'D:'}}]})}
        document={'materials':{'texts':[material],'videos':[{'path':'/old/guest.png'}]}}
        with tempfile.TemporaryDirectory() as temp:
            bound=fonts.bind_native(copy.deepcopy(document),Path(temp),plan)
            original=str((Path(temp)/'fonts'/role['file']).resolve())
            moved=fonts.relocate_resources(bound,{original:'/draft/assets/font.ttf','/old/guest.png':'/draft/assets/guest.png'})
            body=json.loads(moved['materials']['texts'][0]['content'])
            self.assertEqual(body['styles'][0]['font']['path'],'/draft/assets/font.ttf')
            self.assertEqual(body['text'],'原话 D: 不改写')
            self.assertEqual(moved['materials']['texts'][0]['font_path'],'/draft/assets/font.ttf')
            self.assertEqual(moved['materials']['texts'][0]['font_resource_id'],role['resourceId'])
            self.assertEqual(moved['materials']['videos'][0]['path'],'/draft/assets/guest.png')
            self.assertEqual(json.loads(material['content'])['styles'][0]['font']['path'],'D:')

    def test_ass_uses_actual_family_and_keeps_title_risk_and_old_versions(self):
        plan={'captions':[],'duration':1000,'risk':['个人复盘分析，不构成投资建议','理财有风险，投资需谨慎'],'showTitle':False}
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp)
            write_layers(folder,plan)
            before=(folder/'layers.ass').read_text()
            write_layers(folder,dict(plan,fonts=fonts.snapshot()))
            after=(folder/'layers.ass').read_text()
            self.assertIn('Style: Caption,SJbangkaijianti,40',after)
            self.assertIn('Style: Accent,MaoKenWangYanBoSong-B,44',after)
            for style in ('Title','Risk'):
                old=next(s for s in before.splitlines() if s.startswith('Style: '+style+','))
                self.assertIn(old,after)
            self.assertIn('Style: Caption,Heiti SC,40',before)
            self.assertIsNone(fonts.prepare(folder,plan))
