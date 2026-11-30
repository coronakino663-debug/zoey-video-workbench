import math
import unittest
import numpy as np
from review_engine.scene_motion import pose,native_time
from types import SimpleNamespace
from review_engine.video_audit import speech_match,band_shape


class SceneMotionTest(unittest.TestCase):
    def test_trimmed_video_keyframes_use_source_clock_and_text_stays_relative(self):
        video=SimpleNamespace(source_timerange=SimpleNamespace(start=4060000))
        self.assertEqual(native_time(video,400),4460000)
        self.assertEqual(native_time(SimpleNamespace(),400),400000)
        self.assertEqual(native_time(SimpleNamespace(source_timerange=None),400),400000)
    def test_scene_layers_keep_distance_while_rotating_about_shared_center(self):
        node=dict(start=4000,scale=.8,shakeHz=1.6,shakeDegrees=.35)
        for at in (4000,4125,4310,5500,8000):
            center=pose(node,at);subtitle=pose(node,at,360,808);sticker=pose(node,at,120,440)
            self.assertAlmostEqual(math.hypot(subtitle['x']-center['x'],subtitle['y']-center['y']),168*.8)
            self.assertAlmostEqual(math.hypot(sticker['x']-subtitle['x'],sticker['y']-subtitle['y']),math.hypot(240,368)*.8)
            self.assertLessEqual(abs(center['angle']),.35)
            self.assertLessEqual(math.hypot(center['x'],center['y']),2*.8+1e-9)

    def test_audio_alignment_detects_non_grid_delay_despite_gain_and_dc(self):
        rng=np.random.default_rng(13);speech=rng.normal(0,.1,6400)
        shifted=np.r_[np.zeros(1493),speech*.7+.03,np.zeros(907)]
        score,ms=speech_match(speech,shifted)
        self.assertGreater(score,.999);self.assertAlmostEqual(ms-150,36.625)
        score,_=speech_match(speech,rng.normal(0,.1,8800))
        self.assertLess(score,.1)
        self.assertIsNone(speech_match(np.zeros(6400),shifted))

    def test_voice_filter_measurement_ignores_gain_but_detects_reduced_bass(self):
        t=np.arange(32000)/16000
        low=np.sin(2*np.pi*220*t);mid=np.sin(2*np.pi*900*t);high=np.sin(2*np.pi*4200*t)
        original=(low+mid+high)*.1
        self.assertTrue(np.allclose(band_shape(original),band_shape(original*.4),atol=.01))
        delta=band_shape((low*.1+mid+high*.2)*.1)-band_shape(original)
        self.assertLess(delta[0],-15);self.assertLess(delta[2],-10)
        self.assertIsNone(band_shape(np.zeros(32000)))


if __name__=='__main__':unittest.main()
