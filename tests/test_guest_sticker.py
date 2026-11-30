import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from review_engine import guest_sticker as sticker


class GuestStickerTest(unittest.TestCase):
    def test_no_sticker_on_uncertain_frames_or_across_cuts(self):
        samples=[[i,i==12,[[.1,.2,.08,.1]] if i!=6 else []] for i in range(18)]
        samples=[row+[row[2]] for row in samples]
        rows=sticker.tracks(samples,20,544,960)
        self.assertEqual([(t['start'],t['end']) for t in rows],[(0,300),(350,600),(600,900)])
        self.assertEqual(rows[0]['points'][0][1:],[.14,.25])

    def test_short_false_positive_and_two_people(self):
        samples=[[i,False,[[.1,.2,.08,.1],[.7,.4,.08,.1]] if i<4 else [[.7,.4,.08,.1]]] for i in range(10)]
        samples=[row+[row[2]] for row in samples]
        rows=sticker.tracks(samples,20,544,960)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['end'],500)
        self.assertEqual(rows[0]['points'][0][1:],[.74,.45])

    def test_detector_hold_does_not_count_as_confident_evidence(self):
        box=[.1,.2,.08,.1]
        samples=[[i,False,[box],[box] if i==0 else []] for i in range(13)]
        self.assertEqual(sticker.tracks(samples,20,544,960),[])
        self.assertEqual(sticker.tracks([[i,False,[box]] for i in range(20)],20,544,960),[])

    def test_source_hash_and_mosaic_fallback(self):
        with tempfile.TemporaryDirectory() as folder,patch.object(sticker,'ROOT',Path(folder)):
            self.assertIsNone(sticker.resource('mosaic'))
            self.assertIsNone(sticker.resource('auto'))
            with self.assertRaisesRegex(ValueError,'缺失'):sticker.resource('sticker')
            p=Path(folder)/sticker.RESOURCE;p.mkdir();(p/'singleImage.png').write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError,'变化'):sticker.resource('sticker')

    def test_transparent_independent_layer_preserves_source_and_timing(self):
        samples=[[i,False,[[.1,.2,.08,.1]]] for i in range(10)]
        samples=[row+[row[2]] for row in samples]
        plan=dict(guestSticker=sticker.resource('sticker'),duration=1700,ranges=[{'sourceStart':3200,'sourceEnd':4900,'targetStart':0}],faceReview=[dict(part=0,fps=20,targetStart=1200,guestSamples=samples)])
        before=copy.deepcopy(plan)
        with tempfile.TemporaryDirectory() as folder:
            rows=sticker.prepare(Path(folder),plan,544,960)
            self.assertEqual((rows[0]['start'],rows[0]['end']),(1200,1700))
            self.assertEqual(rows[0]['points'][0][0],1200)
            with Image.open(Path(folder)/rows[0]['file']) as layer:
                self.assertEqual(layer.size,(544,960))
                self.assertEqual(layer.getpixel((0,0))[3],0)
                self.assertGreater(layer.getpixel((272,480))[3],0)
        self.assertEqual(before['ranges'],plan['ranges'])
        self.assertEqual(before['faceReview'],plan['faceReview'])
        plan['guestSticker']['sha256']='changed'
        with self.assertRaisesRegex(ValueError,'不一致'):sticker.prepare(Path('.'),plan,544,960)


if __name__=='__main__':unittest.main()
