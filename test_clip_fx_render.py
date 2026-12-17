"""Use the packaged Python, stage directory and an isolated scratch directory."""
import copy
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch


def fx(name, value=None, enabled=True):
    item = dict(id=name, enabled=enabled)
    if value is not None:
        item['value'] = value
    return item


def points(*samples):
    return [dict(t=t, value=v) for t, v in samples]


def edge(duration, kind='dissolve', **options):
    return dict(kind=kind, duration=duration, **options)


class ClipEffects(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global av, cv2, np, effects, production, sequence, rv
        stage = Path(sys.argv[1]).resolve()
        scratch = Path(sys.argv[2]).resolve()
        scratch.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=scratch)
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.enterClassContext(patch.dict(os.environ, S3STUDIO2_HOME=str(cls.root/'config')))
        sys.path.insert(0, str(stage))
        from refine import av, cv2, np
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import effects, production, sequence, render_video as rv
        movie = cls.root/'white.mp4'
        subprocess.run([str(stage/'bin/ffmpeg.exe'), '-v', 'error', '-nostdin',
                        '-f', 'lavfi', '-i', 'color=c=white:s=320x180:r=30:d=2',
                        '-f', 'lavfi', '-i', 'sine=f=440:r=48000:d=2', '-c:v', 'libx264',
                        '-threads', '1', '-c:a', 'aac', str(movie)], check=True)
        cls.movie = sequence.probe(movie)
        cls.white = cls.image('white', np.full((180, 320, 3), 255, np.uint8))
        cls.red = cls.image('red', np.full((180, 320, 3), [255, 0, 0], np.uint8))
        cls.blue = cls.image('blue', np.full((180, 320, 3), [0, 0, 255], np.uint8))
        cls.blue_alpha = cls.image('half', np.full((36, 64, 4), [0, 0, 255, 128], np.uint8))
        y,x = np.indices((180, 320))
        cls.pattern = cls.image('pattern', np.stack(((x*3)%256, y, (x+3*y)%256), axis=2).astype('uint8'))

    @classmethod
    def image(cls, name, pixels):
        file = cls.root/(name+'.png')
        order = cv2.COLOR_RGBA2BGRA if pixels.shape[2]==4 else cv2.COLOR_RGB2BGR
        file.write_bytes(cv2.imencode('.png',cv2.cvtColor(pixels,order))[1].tobytes())
        return sequence.probe(file)

    def setUp(self):
        self.assets = {}
        self.cancel = threading.Event()

    def clip(self, asset, *stack, z=1, track='V1', **kw):
        self.assets[asset['id']] = asset
        return sequence.make(asset, track, effects=list(stack), z=z, **kw)

    def project(self, *clips):
        p = dict(clips=list(clips), assets=list(self.assets.values()), muted=[])
        return sequence.layout(p, self.assets)

    def pictures(self, *clips, fps=60, size=(320, 180), mode='off'):
        p = self.project(*clips)
        n = math.ceil((p['seconds']-1e-6)*fps)
        return list(rv.pictures(p, self.assets, size, fps, n, mode, self.cancel))

    def test_still_edges_with_animated_opacity_and_both_endpoints(self):
        tracks = dict(opacity=points((0,80), (1,40)))
        layer = self.clip(self.white, edgeIn=edge(.5), edgeOut=edge(.5), keyframes=tracks)
        frames = self.pictures(layer)
        for i, frame in enumerate(frames):
            u = i/60
            value = 255*(.8-.4*u)*min(i,59-i)/29
            self.assertAlmostEqual(float(frame[80,160,0]), value, delta=1)
        self.assertEqual(frames[0].max(), 0)
        self.assertEqual(frames[-1].max(), 0)
        short = self.clip(self.white,edgeOut=edge(.05),z=.2)
        self.assertEqual([int(f[0,0,0]) for f in self.pictures(short,fps=30)], [255]*5+[0])

    def test_isolated_overlay_edges_keep_alpha_crop_and_motion(self):
        base = self.clip(self.red)
        for source, alpha in ((self.blue, 255), (self.blue_alpha, 128)):
            top = self.clip(source, edgeIn=edge(.25), edgeOut=edge(.25),
                            keys=[dict(sequence.IDENTITY,t=0,scale=75)],cropLeft=25,
                            track='V5', at=.25, z=.5)
            frames = self.pictures(base, top)
            for i, frame in enumerate(frames):
                k = i-15
                expected = [255-alpha, 0, alpha*min(k,29-k)/14] if 0 <= k < 30 else [255,0,0]
                np.testing.assert_allclose(frame[100,160], expected, atol=1)
                np.testing.assert_array_equal(frame[100,80], [255,0,0])
                np.testing.assert_array_equal(frame[10,160], [255,0,0])

    def test_disabled_edges_and_output_clock_on_held_video_frames(self):
        tracks = {'speed': points((0,.5),(1,1.5))}
        layer = self.clip(self.movie, edgeIn=edge(.4, enabled=True),
                          edgeOut=edge(.4, enabled=False), a=.25, z=1.25, keyframes=tracks)
        frames = self.pictures(layer)
        self.assertEqual(len(frames),60)
        for i, frame in enumerate(frames):
            opacity = min(1, i/23)
            self.assertAlmostEqual(float(frame[75,120,0]),255*opacity,delta=1)
        self.assertLess(int(frames[1][50,50,0]), int(frames[2][50,50,0]))

    def test_all_edges_match_the_same_transition_against_black(self):
        original = self.pictures(self.clip(self.pattern,z=.1))[0]
        black = np.zeros_like(original)
        for name in effects.TRANSITIONS:
            if name == 'cut':
                continue
            with self.subTest(kind=name):
                clip = self.clip(self.pattern, edgeIn=edge(.2,name), edgeOut=edge(.2,name), z=.5)
                frames = self.pictures(clip, fps=30)
                for i in range(6):
                    np.testing.assert_array_equal(frames[i], rv.transition(black,original,name,i/5))
                    np.testing.assert_array_equal(frames[i+9], rv.transition(original,black,name,i/5))
                np.testing.assert_array_equal(frames[7],original)

    def test_fractional_start_and_cached_still_at_exit(self):
        base = self.clip(self.red)
        top = self.clip(self.pattern,track='V3',at=.108,z=.408,edgeIn=edge(.108),edgeOut=edge(.108))
        frames = self.pictures(base,top,fps=30)
        # Samples 4..6 are in the first window and 13..15 in the second.
        np.testing.assert_array_equal(frames[3][60,100], [255,0,0])
        self.assertFalse(frames[4].any() or frames[15].any())
        np.testing.assert_array_equal(frames[6],frames[13])
        np.testing.assert_array_equal(frames[5],frames[14])
        self.assertGreater(int(frames[13].max()),200)
        np.testing.assert_array_equal(frames[16][60,100], [255,0,0])

    def test_shake_matches_reference_motion_at_both_frame_rates(self):
        tracks = {'fx.shake.value': points((0,0),(1,100)),
                  'fx.shake.enabled': points((0,0),(.2,1)), 'y': points((0,3),(1,-5))}
        pose = dict(sequence.IDENTITY,t=0,x=4,rotate=17,scale=95)
        clip = self.clip(self.pattern, fx('shake',enabled=False), keys=[pose], keyframes=tracks)
        a,b = self.pictures(clip,fps=30),self.pictures(clip,fps=60)
        for i, frame in enumerate(a):
            np.testing.assert_array_equal(frame,b[i*2])
        for i in (0,5,6,15,22,29):
            t = i/30
            s = t if t>=.2 else 0
            w = 2*math.pi*t
            expected = dict(t=0,opacity=100,
                x=4+3*s*(.64*math.sin(w*8.3+.37)+.36*math.sin(w*13.1+1.57)),
                y=3-8*t+2.6*s*(.67*math.sin(w*10.7+1.11)+.33*math.sin(w*6.2+.45)),
                rotate=17+.8*s*math.sin(w*7.1+.3),scale=95*(1+s*.087))
            still = self.clip(self.pattern,keys=[expected],z=1/30)
            np.testing.assert_array_equal(a[i],self.pictures(still,fps=30)[0])

    def test_shake_zero_is_identity_and_enlarged_alpha_has_no_dark_edges(self):
        clean = self.pictures(self.clip(self.pattern,z=.1))
        for effect in (fx('shake',0), fx('shake',100,False)):
            frames = self.pictures(self.clip(self.pattern,effect,z=.1))
            np.testing.assert_array_equal(frames,clean)
        tracks = {'fx.shake.value': points((0,.01),(.5,100),(1,1))}
        top = self.clip(self.blue_alpha,fx('shake'),track='V2',keyframes=tracks)
        for frame in self.pictures(self.clip(self.red),top):
            self.assertEqual(tuple(cv2.mean(frame)[:3]),(127.,0.,128.))
            self.assertTrue(np.all(frame==[127,0,128]))

    def test_mask_stays_on_video_with_shake_flip_and_edge(self):
        clip = self.clip(self.movie,fx('flipH'),fx('shake',100),
                         fx('blur',30),edgeIn=edge(.1),z=.4)
        for frame in self.pictures(clip,mode='strict')[6:]:
            self.assertFalse(frame[140:165,145:205].any())
            self.assertGreater(frame[40,140,0],225)

    def test_h264_aac_with_overlay_and_unchanged_audio(self):
        def render(*clips):
            p = self.project(*clips)
            original = copy.deepcopy(p)
            with tempfile.TemporaryDirectory(dir=self.root) as folder:
                path = production.run(p,folder,'sample','off',self.cancel,lambda *_:None)
                with av.open(str(path)) as c:
                    self.assertEqual(c.streams.audio[0].duration,48000)
                    samples = np.hstack([f.to_ndarray() for f in c.decode(audio=0)])
                with av.open(str(path)) as c:
                    self.assertEqual(c.streams.video[0].frames,30)
                    colours = [f.to_ndarray(format='rgb24')[360,640].copy() for f in c.decode(video=0)]
            self.assertEqual(p,original)
            return samples,colours
        expected,_ = render(self.clip(self.movie))
        video = self.clip(self.movie,fx('shake'),edgeIn=edge(.45),edgeOut=edge(.45),
                          keyframes={'fx.shake.value':points((0,5),(1,100))})
        top = self.clip(self.blue,edgeIn=edge(.2),edgeOut=edge(.2),track='V2',at=.3,z=.4)
        samples,colours = render(video,top)
        np.testing.assert_array_equal(samples,expected)
        self.assertLess(colours[0].max(),5)
        self.assertLess(colours[-1].max(),9)
        self.assertLess(colours[9].max(),5)
        np.testing.assert_allclose(colours[15],[0,0,255],atol=7)


if __name__=='__main__':
    unittest.main(argv=[sys.argv[0]],verbosity=2)
