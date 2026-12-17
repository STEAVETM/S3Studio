"""Offline integration checks. Pass the staged runtime directory and a scratch directory."""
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


def fx(name, value=100, **kwargs):
    return dict(id=name, enabled=True, value=value, **kwargs)


def curve(*points):
    return [dict(t=t, value=v) for t, v in points]


class CenteredRendering(unittest.TestCase):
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

        movie = cls.root/'test.mp4'
        subprocess.run([str(stage/'bin/ffmpeg.exe'), '-nostdin', '-v', 'error',
                        '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=30:d=2',
                        '-f', 'lavfi', '-i', 'sine=f=880:r=48000:d=2',
                        '-c:v', 'libx264', '-threads', '1', '-c:a', 'aac', str(movie)], check=True)
        cls.movie = sequence.probe(movie)
        y, x = np.indices((180, 320))
        cls.texture = np.stack(((5*x)%255, (5*y+x)%255, (x+2*y)%255), axis=2).astype('uint8')
        cls.pattern = cls.image('texture', cls.texture)
        cls.colors = ([180, 0, 0], [0, 180, 0], [0, 0, 180], [180, 180, 0])
        cls.solids = [cls.image(str(i), np.full((180, 320, 3), c, np.uint8))
                      for i, c in enumerate(cls.colors)]
        # Hidden RGB data must never colour the pixels behind the title.
        title = np.full((180, 320, 4), [255, 0, 255, 0], np.uint8)
        title[:90] = [255, 255, 255, 128]
        cls.title = cls.image('title', title)

    @classmethod
    def image(cls, name, rgb):
        path = cls.root / (name + '.png')
        order = cv2.COLOR_RGBA2BGRA if rgb.shape[2] == 4 else cv2.COLOR_RGB2BGR
        path.write_bytes(cv2.imencode('.png', cv2.cvtColor(rgb, order))[1].tobytes())
        return sequence.probe(path)

    def setUp(self):
        self.assets = {}
        self.cancel = threading.Event()

    def clip(self, asset, *stack, z=1, track='V1', **changes):
        self.assets[asset['id']] = asset
        return sequence.make(asset, track, z=z, effects=list(stack), **changes)

    def project(self, *clips, muted=()):
        project = dict(clips=list(clips), assets=list(self.assets.values()), muted=list(muted))
        return sequence.layout(project, self.assets)

    def pictures(self, *clips, count=1, fps=60, muted=(), mask='off'):
        project = self.project(*clips, muted=muted)
        return list(rv.pictures(project, self.assets, (320, 180), fps, count, mask, self.cancel))

    def test_v5_above_later_overlays_and_entire_composite_under_centered_cut(self):
        layers = [self.clip(self.solids[0], z=.5),
                  self.clip(self.solids[0], z=.5, transition='flashCut', overlap=.4),
                  self.clip(self.solids[1], track='V2', at=.3, cropLeft=25),
                  self.clip(self.solids[2], track='V3', at=.2, cropLeft=50),
                  self.clip(self.solids[3], track='V4', at=.1, cropLeft=75),
                  self.clip(self.title, track='V5')]
        frames = self.pictures(*layers, count=57)
        colors = np.asarray(self.colors)
        for i in (17, 18, 23, 29, 30, 39, 42, 56):
            m = max(0, 1-abs((i+.5)/60-.5)/.2)
            amount = .95*m*m*(3-2*m)
            base = colors.copy()
            if i < 18:
                base[1] = colors[0]
            for y, expected in ((40, 128+base*127/255), (140, base)):
                np.testing.assert_allclose(frames[i][y,40::80], expected*(1-amount)+255*amount, atol=1)
        muted = self.pictures(*layers, count=31, muted=['V1', 'V3', 'V5'])
        np.testing.assert_array_equal(muted[30][40,40::80], [[0,0,0], colors[1], colors[1], colors[3]])

    def test_original_ink_and_seven_sample_zoom_no_cache_mutation(self):
        original = self.texture.copy()
        path = Path(rv.__file__).with_name('ink-map.png')
        mask = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_GRAYSCALE)
        mask = cv2.resize(mask, (320, 180))/255
        for name, ink, color in (('inkWipe', mask, [87,44,229]),
                                 ('inkWipeDark', mask[:,::-1], [16,15,23])):
            for u in (.2, .49, .5, .75):
                phase = 2*u
                expected = original.copy()
                expected[(ink < phase+.055) if u < .5 else (ink > phase-1.05)] = [233,255,10]
                expected[(ink < phase-.01) if u < .5 else (ink > phase-1)] = color
                np.testing.assert_array_equal(rv.centered(self.texture, name, u), expected)
        m = .75**2*(3-2*.75)
        total = np.zeros_like(original, dtype=np.float32)
        for z in np.linspace(1+.02*m, 1+.18*m, 7):
            warp = np.float32([[z,0,160*(1-z)], [0,z,180*.54*(1-z)]])
            total += cv2.warpAffine(original, warp, (320,180), borderMode=cv2.BORDER_REPLICATE)
        expected = cv2.convertScaleAbs(total, alpha=(1+.019*m)/7)
        np.testing.assert_array_equal(rv.centered(self.texture, 'zoomPunch', .375), expected)
        np.testing.assert_array_equal(original, self.texture)
        for width in range(120, 130):
            rv._scaled_matte('ink-map.png', width, 64)
        self.assertLessEqual(rv._scaled_matte.cache_info().currsize, 4)

    def test_centered_directions_endpoints_and_solid_edge_coverage(self):
        ramp = np.tile(np.arange(240, dtype=np.uint8)[None,:,None], (135,1,3))
        for kind in effects.CENTERED:
            for u in (0, 1):
                np.testing.assert_array_equal(rv.centered(self.texture, kind, u), self.texture)
            changed = rv.centered(self.texture, kind, .375)
            self.assertFalse(np.array_equal(changed, self.texture), kind)
        for name, sign in (('whipLeft', 1), ('whipRight', -1)):
            for u, phase in ((.25, 1), (.75, -1)):
                value = rv.centered(ramp, name, u)[70,120,0]
                self.assertAlmostEqual(int(value), 120+.24*.5*240*phase*sign, delta=1)
        for u in (.01, .2, .49, .5, .9):
            solid = np.full_like(ramp, 198)
            for kind in ('whipLeft', 'whipRight', 'glitchCut', 'spinCut', 'snapBlur'):
                np.testing.assert_array_equal(rv.centered(solid, kind, u), solid)
        self.assertGreater(rv.centered(ramp, 'spinCut', .35)[110,120,0], 120)
        self.assertLess(rv.centered(ramp, 'spinCut', .65)[110,120,0], 120)
        glitch = rv.centered(ramp, 'glitchCut', .5)
        self.assertGreater(len(set(glitch[:,120,1])), 10)
        np.testing.assert_allclose(glitch[:,120,0].astype(int)-glitch[:,120,2], 7.2, atol=1)
        self.assertLess(rv.centered(self.texture, 'snapBlur', .5).std(), self.texture.std()*.85)

    def test_iris_and_split_open_remain_overlapping(self):
        for kind in ('iris', 'splitOpen'):
            project = self.project(self.clip(self.solids[0]),
                                   self.clip(self.solids[1], transition=kind, overlap=.5))
            self.assertEqual(project['seconds'], 1.5)
            left, right = np.zeros_like(self.texture), np.full_like(self.texture, 255)
            actual = rv.transition(left, right, kind, .5)
            y, x = np.indices((180, 320))
            inside = ((x>=80)&(x<240)) if kind == 'splitOpen' else (
                (x-159.5)**2+(y-89.5)**2 <= (320**2+180**2)/16)
            np.testing.assert_array_equal(actual[:,:,0], inside*255)
            self.assertFalse(left.any())

    def test_rays_strength_and_timed_switch_on_a_still(self):
        path = Path(rv.__file__).with_name('hit-rays.png')
        gray = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_GRAYSCALE)
        gray = cv2.resize(gray, (320,180), interpolation=cv2.INTER_AREA)
        streak = cv2.cvtColor(gray, cv2.COLOR_GRAY2RGB)
        tracks = {'fx.impact.value': curve((0,100),(.5,0),(1,100)),
                  'fx.impact.enabled': curve((0,1),(.75,0))}
        frames = self.pictures(self.clip(self.pattern, fx('impact'), keyframes=tracks), count=5, fps=5)
        for i, amount in enumerate((1, .6, .2, .2, 0)):
            expected = cv2.addWeighted(self.texture, 1, streak, .24*amount, 0)
            np.testing.assert_allclose(frames[i], expected, atol=1)
        self.assertGreater(int(cv2.absdiff(frames[0], frames[-1]).max()), 15)

    def test_source_alpha_flash_glow_rays_and_direction(self):
        raw = np.zeros_like(self.texture)
        raw[90,160] = 255
        def apply(image, name, **extra):
            return rv._Grade(dict(sequence.DEFAULTS, effects=[fx(name, **extra)])).filter(image)
        self.assertEqual(int(apply(raw, 'rgbSplit', angle=90)[:,:,0].argmax()), 85*320+160)
        self.assertEqual(int(apply(raw, 'rgbSplit', angle=180)[:,:,0].argmax()), 90*320+165)
        self.assertEqual(int(apply(raw, 'rgbSplit', angle=270)[:,:,2].argmax()), 85*320+160)
        for angle, axis in ((0,0),(90,1),(180,0)):
            result = apply(raw, 'directionBlur', angle=angle)
            self.assertEqual(np.any(result[:,:,0], axis=axis).sum(), 13)
            self.assertEqual(np.any(result[:,:,0], axis=1-axis).sum(), 1)
        diag = apply(raw, 'directionBlur', angle=45)
        self.assertGreater(diag[93,163,0], 5)
        self.assertEqual(diag[87,163,0], 0)
        solid = np.full_like(self.texture, 100)
        np.testing.assert_allclose(apply(solid, 'glow'), 100+.5*100*155/255, atol=1)
        np.testing.assert_allclose(apply(solid, 'flash'), 100+.9*155, atol=1)
        bars = apply(solid, 'letterbox')
        self.assertFalse(bars[:36].any() or bars[-36:].any())
        self.assertEqual(bars[36:-36].min(), 100)
        for kind in ('impact', 'glow', 'flash', 'letterbox', 'rgbSplit', 'directionBlur'):
            with self.subTest(kind=kind):
                frame = self.pictures(self.clip(self.solids[0]),
                                      self.clip(self.title, fx(kind), track='V5'))[0]
                np.testing.assert_array_equal(frame[140,160], self.colors[0])
                self.assertTrue(np.all(frame[50,160] == [218,128,128]))

    def test_secondary_parameters_invalidate_held_image_cache(self):
        for name, param, maximum in (('glow','radius',60), ('directionBlur','angle',180),
                                     ('rgbSplit','angle',360)):
            low = 1 if param == 'radius' else 0
            tracks = {'fx.'+name+'.'+param:curve((0,low),(1,maximum))}
            held = self.pictures(self.clip(self.pattern, fx(name), keyframes=tracks), count=4, fps=4)
            for i, frame in enumerate(held):
                fixed = fx(name, **{param:low+(maximum-low)*i/4})
                expected = self.pictures(self.clip(self.pattern, fixed))[0]
                np.testing.assert_array_equal(frame, expected)
            self.assertFalse(np.array_equal(held[0], held[1]), name)

    def test_motion_on_small_png_and_directional_blur_preserve_alpha(self):
        image = self.image('small', np.full((18,32,4), [0,0,255,128], np.uint8))
        for effect in (fx('beatZoom', 1), fx('titlePop', 1)):
            a = self.clip(self.solids[0])
            b = self.clip(image, effect, track='V3')
            for frame in self.pictures(a, b, count=5, fps=5):
                self.assertTrue(np.all(frame == [90,0,128]))
        left = self.clip(self.solids[0])
        right = self.clip(self.title, fx('directionBlur', angle=90), track='V4')
        frame = self.pictures(left, right)[0]
        # Even the first transparent row beneath the blurred title is clear.
        np.testing.assert_array_equal(frame[90,160], self.colors[0])
        self.assertGreater(frame[89,160,1], 0)

    def test_integrated_shake_frequency_and_title_duration_on_output_clock(self):
        tracks = {'fx.shake.frequency':curve((0,2),(1,18)),
                  'fx.titlePop.duration':curve((0,.4),(1,1.2)),
                  'fx.titlePop.value':curve((0,100),(1,20)),
                  'fx.titlePop.enabled':curve((0,1),(.75,0)),
                  'fx.beatZoom.value':curve((0,0),(1,100))}
        clip = self.clip(self.pattern, fx('titlePop'), fx('shake',50), fx('beatZoom'),
                         speed=.5, keyframes=tracks)
        frames = self.pictures(clip, fps=10, count=20)
        for i in (0, 1, 3, 7, 11, 15, 19):
            t, u = i/10, i/20
            local = t*.25/(.4+.8*u)
            zoom = (.135*max(0,1-local/.25)**3 + .045*math.exp(-((local-.16)/.075)**2) + .015*u)
            scale = 100*(1+zoom*(1-.8*u) if u < .75 else 1)*(1+.087*.5)*(1+.18*u)
            phase = 2*math.pi*2*(2*u+8*u*u)/10
            key = dict(t=0, opacity=100, scale=scale,
                       x=1.5*(.64*math.sin(8.3*phase+.37)+.36*math.sin(13.1*phase+1.57)),
                       y=1.3*(.67*math.sin(10.7*phase+1.11)+.33*math.sin(6.2*phase+.45)),
                       rotate=.4*math.sin(7.1*phase+.3))
            fixed = self.clip(self.pattern, keys=[key])
            np.testing.assert_array_equal(frames[i], self.pictures(fixed)[0])
        for name in ('titlePop','shake','beatZoom','impact','letterbox','glow','flash',
                     'directionBlur','rgbSplit'):
            np.testing.assert_array_equal(self.pictures(self.clip(self.pattern, fx(name,0)))[0],
                                          self.texture)

    def test_strict_mask_precedes_filters_on_high_video_tracks(self):
        top = self.clip(self.movie, fx('rgbSplit',angle=90), fx('glow',radius=60),
                        fx('directionBlur',angle=45), fx('impact'), fx('flash'),
                        dict(id='flipH',enabled=True), track='V5')
        frame = self.pictures(self.clip(self.pattern), top, mask='strict')[0]
        self.assertFalse(frame[132:170,120:230].any())
        self.assertGreater(frame[50,100].min(), 200)

    def test_encoded_aac_identical_to_hard_cuts_all_transitions(self):
        transitions = ('cut',)+effects.CENTERED
        frames = 12*len(transitions)
        seconds = frames/30
        samples_per_channel = frames*1600
        def render(enabled):
            clips = []
            for i, kind in enumerate(transitions):
                a = .05*i
                span = min(.4, effects.DEFAULT_DURATIONS.get(kind, 0))
                clips.append(self.clip(self.movie, a=a, z=a+.4, transition=kind if enabled else 'cut',
                                       overlap=span if enabled else 0))
            clips.extend((self.clip(self.solids[0], track='V2', z=seconds, cropLeft=25),
                          self.clip(self.solids[1], track='V3', z=seconds, cropLeft=50),
                          self.clip(self.solids[2], track='V4', z=seconds, cropLeft=75),
                          self.clip(self.title, fx('titlePop',65), track='V5', z=seconds)))
            project = self.project(*clips)
            before = copy.deepcopy(project)
            self.assertAlmostEqual(project['seconds'], seconds)
            with tempfile.TemporaryDirectory(dir=self.root) as folder:
                path = production.run(project, folder, 'sample', 'off', self.cancel, lambda *_:None)
                with av.open(str(path)) as container:
                    self.assertEqual(container.streams.audio[0].duration, samples_per_channel)
                    samples = np.hstack([f.to_ndarray() for f in container.decode(audio=0)])
                with av.open(str(path)) as container:
                    self.assertEqual(container.streams.video[0].frames, frames)
                    rgb = [f.to_ndarray(format='rgb24')[180:600:360,320:1250:320].copy()
                           for f in container.decode(video=0)]
            self.assertEqual(project, before)
            return samples, np.asarray(rgb)
        hard_audio, hard = render(False)
        fx_audio, result = render(True)
        np.testing.assert_array_equal(hard_audio, fx_audio)
        self.assertGreater(float(abs(fx_audio).max()), .03)
        index = 12*(1+effects.CENTERED.index('inkWipe'))
        self.assertGreater(np.abs(result[index].astype(int)-hard[index]).mean(), 60)
        np.testing.assert_allclose(result[index,0,-1], [87,44,229], atol=7)
        print(f'Centered cuts · {frames} frames · {samples_per_channel} samples · identical decoded stereo')


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0]], verbosity=2)
