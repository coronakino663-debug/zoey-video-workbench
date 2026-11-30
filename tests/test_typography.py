import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from review_engine import typography, font_resources


class TypographyTest(unittest.TestCase):
    def test_old_versions_retain_native_dimensions(self):
        for role in ('caption', 'accent', 'risk', None):
            self.assertEqual(typography.native_size({}, role, 10), 10)
            self.assertEqual(typography.native_size({'nativeTypography': 'unknown'}, role, 10), 10)

    def test_native_font_em_matches_preview_line_height(self):
        plan = {'nativeTypography': typography.REVISION}
        for role, em, height in [('caption',1000,1228), ('accent',1000,1120), ('risk',2048,2744)]:
            self.assertAlmostEqual(typography.native_size(plan, role, 10)*height/em, 10)

    def test_risk_local_font_is_explicit_and_relocatable(self):
        with tempfile.TemporaryDirectory() as folder:
            plan = {'risk':['风险提示'], 'fonts':{'roles':{'risk':{
                'name':'Arial Unicode MS','resourceId':'local-arial-unicode','file':'risk.ttf'}}}}
            doc={'materials':{'texts':[{'content':json.dumps({'text':'风险提示','styles':[{'size':5.22}]})}]}}
            with patch.object(font_resources, 'prepare', return_value=Path(folder)):
                doc=font_resources.bind_native(doc, folder, plan)
            mat=doc['materials']['texts'][0]
            self.assertEqual(mat['font_size'],5.22)
            self.assertEqual(mat['font_source_platform'],0)
            self.assertEqual(json.loads(mat['content'])['styles'][0]['font']['path'],mat['font_path'])
            moved=font_resources.relocate_resources(doc,{mat['font_path']:'/new/assets/risk.ttf'})
            self.assertEqual(json.loads(moved['materials']['texts'][0]['content'])['styles'][0]['font']['path'],'/new/assets/risk.ttf')


if __name__ == '__main__':
    unittest.main()
