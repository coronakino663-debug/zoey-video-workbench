import tempfile,unittest
from pathlib import Path
from PIL import Image
from review_engine import native_diagram as native,diagram_layout

class NativeDiagramTest(unittest.TestCase):
    def test_progressive_layers_leave_risk_and_source_outside_panel_untouched(self):
        p=dict(nativeDiagram=native.REVISION,diagramRevision=diagram_layout.REVISION)
        n=dict(start=18520,end=24280,cardX=338,cardY=866,beats=[(19720,'空单'),(21160,'割掉'),(22260,'行情会往下跌')])
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);layers=native.assets(root,p,n,0,720,1280)
            self.assertEqual(layers[0]['start'],18520)
            line=next(x for x in layers if x['name']=='连接线2')
            self.assertEqual(line['start'],22260)
            self.assertTrue(all(x['end']==24280 for x in layers))
            for layer in layers:
                im=Image.open(root/layer['file']);box=im.getbbox()
                self.assertGreaterEqual(box[0],128);self.assertLessEqual(box[2],548)
                self.assertGreaterEqual(box[1],788);self.assertLess(box[3],988)
                self.assertEqual(im.getpixel((360,1008))[3],0)
            self.assertEqual(native.assets(root,{},n,1,720,1280),[])
