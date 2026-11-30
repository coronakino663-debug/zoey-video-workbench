import copy
import json
import tempfile
import unittest
from pathlib import Path
from review_engine import native_title
from review_engine.font_resources import relocate_resources


class NativeTitleTests(unittest.TestCase):
    def test_opt_in_resource_is_frozen_and_installed_paths_relocate(self):
        item=native_title.snapshot()
        plan={'showTitle':True,'nativeTitle':item}
        doc={'materials':{'texts':[{'content':json.dumps({'text':'已选标题不改','styles':[{'effectStyle':{'id':item['resourceId'],'path':'C:'}}]})}],
                          'effects':[{'type':'text_effect','effect_id':item['resourceId']}]}}
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            result=native_title.bind(copy.deepcopy(doc),root,plan)
            path=root/'native-title'/item['resourceId']
            moved=relocate_resources(result,{str(path.resolve()):'/native/assets/title'})
            body=json.loads(moved['materials']['texts'][0]['content'])
            self.assertEqual(body['text'],'已选标题不改')
            self.assertEqual(body['styles'][0]['effectStyle']['path'],'/native/assets/title')
            self.assertEqual(moved['materials']['effects'][0]['path'],'/native/assets/title')
            (path/'config.json').write_text('changed')
            with self.assertRaisesRegex(ValueError,'缺失或变化'):native_title.prepare(root,plan)

    def test_title_hidden_or_legacy_plan_never_adds_a_resource(self):
        with tempfile.TemporaryDirectory() as temp:
            for plan in ({'showTitle':False,'nativeTitle':native_title.snapshot()},{'showTitle':True}):
                document={'materials':{}}
                self.assertIs(native_title.bind(document,Path(temp),plan),document)
                self.assertEqual(list(Path(temp).iterdir()),[])
