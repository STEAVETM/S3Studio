"""Run with the payload Python and the stage directory as the first argument."""
import copy
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch


def effect(ident, value=None, enabled=True):
    item = dict(id=ident, enabled=enabled)
    if value is not None:
        item['value'] = value
    return item


class RenderEffects(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global av, cv2, np, effects, production, sequence, rv
        stage = Path(sys.argv[1]).resolve()
        scratch = stage.parent / 'fx-render'
        scratch.mkdir(exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=scratch)
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.replay = stage.parent / 'cross.mp4'
        sys.path.insert(0, str(stage))
        from refine import av, cv2, np
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import effects, production, sequence, render_video as rv
        import voice_remove
        cls.enterClassContext(patch.object(voice_remove,'ROOT',stage))
        path = cls.root / 'source.mp4'
        subprocess.run([str(stage/'bin/ffmpeg.exe'), '-nostdin', '-v', 'error',
                        '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=30:d=1',
                        '-f', 'lavfi', '-i', 'sine=f=440:r=48000:d=1',
                        '-c:v', 'libx264', '-threads', '1', '-c:a', 'aac', str(path)], check=True)
        cls.movie = sequence.probe(path)
        cls.green = cls.image('green', np.full((180, 320, 3), [0, 255, 0], np.uint8))
        rgba = np.full((180, 320, 4), [255, 0, 0, 0], np.uint8)
        rgba[:, 160:] = [0, 0, 255, 128]
        cls.alpha = cls.image('alpha', rgba)

    @classmethod
    def image(cls, name, rgb):
        path = cls.root / (name + '.png')
        mode = cv2.COLOR_RGBA2BGRA if rgb.shape[2] == 4 else cv2.COLOR_RGB2BGR
        path.write_bytes(cv2.imencode('.png', cv2.cvtColor(rgb, mode))[1].tobytes())
        return sequence.probe(path)

    def setUp(self):
        self.assets = {}
        self.cancel = threading.Event()

    def clip(self, asset, *stack, track='V1', z=.2, **opts):
        self.assets[asset['id']] = asset
        return sequence.make(asset, track, z=z, effects=list(stack), **opts)

    def project(self, *clips):
        return sequence.layout(dict(clips=list(clips), muted=[], assets=list(self.assets.values())), self.assets)

    def frames(self, *clips, mode='off', n=1, size=(320, 180)):
        p = self.project(*clips)
        return list(rv.pictures(p, self.assets, size, 60, n, mode, self.cancel))

    def test_order_after_colour_and_disabled_effect(self):
        a = self.frames(self.clip(self.green, effect('sepia'), effect('invert'), brightness=50))[0]
        b = self.frames(self.clip(self.green, effect('invert'), effect('sepia'), brightness=50))[0]
        np.testing.assert_allclose(a[30, 30], [157, 167, 187], atol=1)
        self.assertFalse(np.array_equal(a, b))
        muted = self.frames(self.clip(self.green, effect('invert', enabled=False)))[0]
        np.testing.assert_array_equal(muted[30, 30], [0, 255, 0])
        gray = self.frames(self.clip(self.green, effect('grayscale')))[0]
        np.testing.assert_allclose(gray[30, 30], [182, 182, 182], atol=1)

    def test_transparent_inputs_and_colour_coverage(self):
        base = self.clip(self.green)
        top = self.clip(self.alpha, effect('flipH'), effect('invert'), track='V2')
        out = self.frames(base, top)[0]
        np.testing.assert_array_equal(out[70, 250], [0, 255, 0])
        np.testing.assert_allclose(out[70, 30], [128, 255, 0], atol=1)
        for kind in ('blur', 'pixelate', 'sharpen', 'vignette'):
            top = self.clip(self.alpha, effect(kind, 100), track='V2')
            out = self.frames(base, top)[0]
            self.assertEqual(out[:, :, 0].max(), 0, kind)
            np.testing.assert_array_equal(out[70, 30], [0, 255, 0])
            if kind in ('blur', 'pixelate'):
                np.testing.assert_allclose(out[70, :, 1].astype(int) + out[70, :, 2], 255, atol=1)
        white = np.full((8, 8, 4), 128, np.uint8)
        for kind in ('sepia', 'grayscale', 'invert'):
            result = rv._Grade(dict(sequence.DEFAULTS, effects=[effect(kind)])).filter(white)
            self.assertEqual(result[:, :, 3].min(), 128)
            self.assertLessEqual(result[:, :, :3].max(), 128)

    def test_adjustable_strength_and_vignette(self):
        texture = np.zeros((1080, 1920, 3), np.uint8)
        texture[:, :960] = 60
        texture[:, 960:] = 180
        def apply(kind, strength):
            grade = rv._Grade(dict(sequence.DEFAULTS, effects=[effect(kind, strength)]))
            return grade.filter(texture)
        soft = apply('blur', 100)
        self.assertGreater(soft[300, 940, 0], apply('blur', 5)[300, 940, 0])
        self.assertLess(soft[300, 1000, 0], 180)
        sharp = apply('sharpen', 80)
        self.assertLess(sharp[300, 959, 0], 60)
        self.assertGreater(sharp[300, 960, 0], 180)
        shaded = apply('vignette', 100)
        self.assertLess(shaded[0, 1919, 0], 2)
        self.assertAlmostEqual(int(shaded[540, 1919, 0]), 135, delta=1)
        self.assertEqual(shaded[540, 960, 0], 180)
        texture[:, ::2] = 0
        cells = apply('pixelate', 35)
        self.assertTrue(np.all(cells[:, 920:940] == 30))
        self.assertTrue(np.all(cells[:, 1000:1050] == 90))

    def test_all_transitions_directions_and_endpoints(self):
        a = np.tile(np.arange(8, dtype=np.uint8)[None, :, None], (4, 1, 3))
        b = a + 100
        for kind in effects.TRANSITIONS:
            np.testing.assert_array_equal(rv.transition(a, b, kind, 0), b if kind == 'cut' else a)
            np.testing.assert_array_equal(rv.transition(a, b, kind, 1), b)
        expected = dict(wipe=[100, 101, 2, 3, 4, 5, 6, 7], wipeLeft=[0, 1, 2, 3, 4, 5, 106, 107],
                        pushLeft=[2, 3, 4, 5, 6, 7, 100, 101], pushRight=[106, 107, 0, 1, 2, 3, 4, 5])
        for name, row in expected.items():
            np.testing.assert_array_equal(rv.transition(a, b, name, .25)[0, :, 0], row)
        np.testing.assert_array_equal(rv.transition(a, b, 'wipeDown', .25)[:, 0, 0], [100, 0, 0, 0])
        np.testing.assert_array_equal(rv.transition(a, b, 'wipeUp', .25)[:, 0, 0], [0, 0, 0, 100])
        self.assertEqual(rv.transition(a, b, 'dipWhite', .5).min(), 255)
        self.assertEqual(rv.transition(a, b, 'dip', .5).max(), 0)

    def test_strict_overrides_plugin_with_flip_grade_and_interpolation(self):
        class Stub:
            backend = 'test'
            def middle(self, a, b):
                return np.full_like(a, 231)
            def close(self):
                pass
        stack = [effect('invert'), effect('flipH'), effect('rife2x'), effect('pixelate'),
                 effect('flipV'), effect('blur', 100), effect('sepia')]
        with patch.dict(sys.modules, rife_engine=SimpleNamespace(Interpolator=Stub)):
            for plugin in ([], [effect('nameMask')], [effect('nameMask', enabled=False)]):
                clip = self.clip(self.movie, *stack, *plugin, contrast=50)
                frames = self.frames(clip, mode='strict', n=3)
                for frame in frames:
                    self.assertFalse(frame[5:54, 114:248].any())
                self.assertTrue(frames[1][90:110].any())
        rgb = np.full((180, 320, 3), 100, np.uint8)
        picture = rv._Picture(rgb, 1, 1, False, [rv.FeedMask('strict').boxes(None, 0)[0]])
        grade = rv._Grade(dict(sequence.DEFAULTS, effects=[effect('invert'), effect('flipH')]))
        oriented = picture.transform(grade, (180, 320), dict(sequence.IDENTITY), False, True)[0]
        self.assertFalse(oriented[115:246, 6:53].any())
        self.assertTrue(oriented[100:120, 85:110].all())

    def test_smart_plugin_without_global_mask_on_real_feed(self):
        if not self.replay.is_file():
            self.skipTest('no local replay')
        recording = sequence.probe(self.replay)
        def sample(mode, enabled):
            clip = self.clip(recording, effect('nameMask', enabled=enabled), a=12.1, z=12.3)
            return self.frames(clip, mode=mode, size=(1920, 1080))[0]
        off = sample('off', False)
        enabled = sample('off', True)
        inherited = sample('smart', False)
        np.testing.assert_array_equal(enabled, inherited)
        for top in (940, 1006):
            self.assertTrue(off[top:top+18, 950:1110].any())
            patch = enabled[top:top+18, 950:1110]
            np.testing.assert_array_equal(patch, np.broadcast_to(patch[0,0],patch.shape))
            self.assertTrue(12 < patch.mean() < 50)

    def test_mask_preserves_icon_and_covers_full_feed_row(self):
        from render_mask import FeedMask,paint,_locate,_hud
        if not self.replay.is_file():
            self.skipTest('no local replay')
        with av.open(str(self.replay)) as stream:
            video=stream.streams.video[0]
            stream.seek(int(12/video.time_base),stream=video)
            source=next(f for f in stream.decode(video) if f.time>=12.15)
            rgb=source.to_ndarray(format='rgb24')
            for width,height in [(1280,720),(1920,1080)]:
                frame=av.VideoFrame.from_ndarray(cv2.resize(rgb,(width,height)),format='rgb24')
                found=list(_locate(_hud(frame)))
                self.assertEqual(len(found),2)
                original=frame.to_ndarray(format='rgb24').copy()
                boxes=FeedMask('smart').boxes(frame,0)
                covered=original.copy()
                colors=paint(covered,boxes)
                s=width/1920
                for (x,y),color in zip(found,colors):
                    icon=np.s_[round(y*s):round((y+36)*s),round(x*s):round((x+68)*s)]
                    np.testing.assert_array_equal(original[icon],covered[icon])
                    patch=np.s_[round((y+2)*s):round((y+36)*s),round((x+76)*s):round((x+470)*s)]
                    self.assertGreater(int(original[patch].max()),200)
                    self.assertTrue((covered[patch]==color).all())
                    ref=original[round((y-4)*s):round((y-1)*s),round((x+90)*s):round((x+450)*s)]
                    np.testing.assert_allclose(np.median(ref,axis=(0,1)),color,atol=7)
        # Multiple rows can have different backing colors even at the same instant.
        image=np.zeros((1080,1920,3),np.uint8)
        image[927:973,:]=(31,28,35)
        image[993:1039,:]=(51,39,42)
        image[940:955,930:1100]=255
        image[1000:1020,930:1100]=255
        paint(image,[(924,927,1152,973),(922,993,1154,1039)])
        self.assertTupleEqual(tuple(image[945,951]),(31,28,35))
        self.assertTupleEqual(tuple(image[1010,951]),(51,39,42))

    def test_encoded_mask_with_real_feed(self):
        if not self.replay.is_file():
            self.skipTest('no local replay')
        recording = sequence.probe(self.replay)
        for profile, mode, stack in [('sample', 'smart', []), ('master', 'off', [effect('nameMask')])]:
            with self.subTest(profile=profile), tempfile.TemporaryDirectory(dir=self.root) as folder:
                clip = self.clip(recording, *stack, a=12.1, z=12.2)
                path = production.run(self.project(clip), folder, profile, mode, self.cancel, lambda *_:None)
                with av.open(str(path)) as c:
                    frames = list(c.decode(video=0))
                    self.assertEqual(len(frames), 3 if profile=='sample' else 6)
                    for frame in frames:
                        rgb = frame.to_ndarray(format='rgb24')
                        scale = frame.width / 1920
                        self.assertGreater(rgb[:frame.height//2].mean(), 10)
                        for top in (940, 1006):
                            rect = rgb[int(top*scale):int((top+18)*scale),int(820*scale):int(1180*scale)]
                            self.assertTrue(12 < float(rect.mean()) < 50)
                            self.assertLess(float(rect.std(axis=(0,1)).max()), 5)

    def test_real_h264_export_with_motion_and_effects(self):
        stack = [effect(i) for i in effects.IDS if i != 'rife2x']
        keys = [dict(sequence.IDENTITY, t=0, scale=85), dict(sequence.IDENTITY, t=1, scale=100, x=10)]
        clips = [self.clip(self.movie, *stack, keys=keys)]
        for transition in ('dipWhite', 'wipeUp', 'wipeDown', 'wipeLeft', 'pushRight', 'pushLeft'):
            clips.append(self.clip(self.movie, *stack, transition=transition, overlap=.1))
        p = self.project(*clips)
        saved = copy.deepcopy(p)
        path = production.run(p, self.root, 'sample', 'off', self.cancel, lambda *_:None)
        self.assertEqual(p, saved)
        with av.open(str(path)) as c:
            v, a = c.streams.video[0], c.streams.audio[0]
            self.assertEqual((v.frames, v.average_rate, a.duration), (24, 30, 38400))
            self.assertEqual(sum(1 for _ in c.decode(video=0)), 24)


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0]], verbosity=2)
