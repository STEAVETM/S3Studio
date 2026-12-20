"""Run with the staged Python and stage path, as for test_interpolation.py."""
from collections import OrderedDict
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch


class VariableTiming(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global rv, engine, sequence, np, av, cv2
        stage = Path(sys.argv[1]).resolve()
        sys.path.insert(0, str(stage))
        tmp = tempfile.TemporaryDirectory(dir=stage.parent)
        cls.addClassCleanup(tmp.cleanup)
        cls.enterClassContext(patch.dict(os.environ, S3STUDIO2_HOME=tmp.name))
        import render_video as rv, rife_engine as engine, sequence
        from refine import np, av, cv2
        # Real H.264, including reordering, bursts faster than 60 Hz and a
        # 1/15 s exposure. Only the first 24 ticks are in the edit.
        movie = Path(tmp.name) / 'vfr.mp4'
        subprocess.run([str(stage/'bin/ffmpeg.exe'), '-nostdin', '-v', 'error',
                        '-f', 'lavfi', '-i', 'testsrc2=s=160x90:r=120:d=0.3',
                        '-vf', "select='eq(n,0)+eq(n,1)+eq(n,3)+eq(n,11)+eq(n,14)+eq(n,15)+eq(n,16)+gte(n,23)'",
                        '-fps_mode', 'vfr', '-c:v', 'libx264', '-threads', '1', str(movie)], check=True)
        cls.asset = sequence.probe(movie)

    def setUp(self):
        self.times = []
        self.cancel = threading.Event()

    def render(self, reverse=False, mask='off'):
        asset = self.asset
        assets = {asset['id']: asset}
        clip = sequence.make(asset, z=.2, reverse=reverse, effects=[dict(id='rife2x', enabled=True)])
        project = sequence.layout(dict(clips=[clip], muted=[], assets=[asset]), assets)
        stats = {}
        def middle(a, b, fraction):
            self.times.append(fraction)
            return cv2.addWeighted(a, 1-fraction, b, fraction, 0)
        stub = SimpleNamespace(backend='stub', middle=middle, close=lambda: None)
        with patch.object(engine, 'Interpolator', return_value=stub):
            frames = list(rv.pictures(project, assets, (160, 90), 60, 12, mask, self.cancel, stats))
        self.assertEqual(stats['interpolated'], len(self.times))
        return frames, stats

    def timestamps(self, rows):
        def decode(*args, **kwargs):
            for t, color in rows:
                rgb = np.full((90, 160, 3), color, np.uint8)
                yield t, av.VideoFrame.from_ndarray(rgb, format='rgb24'), 1, 1e-7, True
        return patch.object(rv, '_decode', decode)

    def test_real_vfr_bursts_long_exposure_and_reverse(self):
        self.assertTrue(self.asset['vfr'])
        for reverse, expected in (
                (False, [.5, 1/8, 3/8, 5/8, 7/8, 1/3, 2/7, 4/7, 6/7]),
                (True, [1/7, 3/7, 5/7, 2/3, 1/8, 3/8, 5/8, 7/8, .5])):
            with self.subTest(reverse=reverse):
                self.times.clear()
                frames, stats = self.render(reverse)
                np.testing.assert_allclose(self.times, expected, atol=1e-10)
                self.assertEqual(len(frames), 12)
                self.assertEqual(stats['skippedTiming'], 0)

    def test_aligned_jitter_and_unaligned_60_hz(self):
        self.asset = dict(self.asset, rate='60')
        with self.timestamps([(i/60 + (-1)**i*.001, i) for i in range(12)]):
            frames, _ = self.render()
        self.assertEqual(self.times, [])
        self.assertEqual([f[0, 0, 0] for f in frames], list(range(12)))
        with self.timestamps([(0, 10), (.0005, 20), (1/60, 30)]):
            frames, _ = self.render()
        self.assertEqual([f[0, 0, 0] for f in frames[:2]], [10, 30])
        self.assertEqual(self.times, [])
        with self.timestamps([(0, 32), (.05, 56), (.10, 80), (.20, 104)]):
            frames, stats = self.render(mask='strict')
        np.testing.assert_allclose(self.times, [1/3, 2/3]*2)
        self.assertEqual([f[0, 0, 0] for f in frames], [32, 40, 48, 56, 64, 72]+[80]*6)
        self.assertTrue(all(not f[70, 60].any() for f in frames))
        self.assertEqual(stats['skippedEnds'], 1)

    def test_timing_recovery_and_gap_boundary(self):
        with self.timestamps([(0, 20), (0, 21), (-.01, 22), (.05, 24), (.175, 42)]):
            frames, stats = self.render()
        self.assertEqual([f[0, 0, 0] for f in frames[:4]], [20, 20, 20, 24])
        self.assertEqual(stats['skippedTiming'], 1)
        np.testing.assert_allclose(self.times, [i/7.5 for i in range(1, 8)])
        self.times.clear()
        with self.timestamps([(0, 20), (.126, 40), (.19, 240)]):
            frames, stats = self.render()
        self.assertEqual(self.times, [])
        self.assertEqual([f[0, 0, 0] for f in frames], [20]*8 + [40]*4)
        self.assertEqual((stats['skippedTiming'], stats['skippedCuts']), (1, 1))

    def test_model_time_plane_and_directml_retry(self):
        # No hardware or weights required. Check the actual tensors reused by
        # ONNX Runtime, including a failed GPU run retried on a fresh session.
        model = engine.Interpolator.__new__(engine.Interpolator)
        model.runners = OrderedDict()
        model.gpu = True
        def run(_, inputs):
            t = inputs['time']
            self.assertEqual((t.shape, t.dtype), ((1, 1, 64, 64), np.float16))
            self.assertTrue((t == t.flat[0]).all())
            self.times.append(float(t.flat[0]))
            if model.gpu:
                raise RuntimeError('simulated device loss')
            return [inputs['pair'][:1].copy()]
        def session(w, h):
            return SimpleNamespace(run=run), dict(time=np.empty((1, 1, h, w), np.float16),
                                                  pair=np.empty((2, 3, h, w), np.float16))
        model._session = session
        rgb = np.zeros((24, 32, 3), np.uint8)
        for fraction in (.25, .75, .5):
            model.middle(rgb, rgb, fraction)
        self.assertEqual(self.times, [.25, .25, .75, .5])
        self.assertFalse(model.gpu)


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0]], verbosity=2)
