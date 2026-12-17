"""Offline keyframe checks. Run with the staged Python and stage as argument 1."""
import copy
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import wave


def points(*pairs):
    return [{'t': t, 'value': v} for t, v in pairs]


def ramp(a, b):
    return points((0, a), (1, b))


def sound(path, data):
    with wave.open(str(path), 'wb') as f:
        f.setparams((2, 2, 48000, 0, 'NONE', ''))
        f.writeframes(np.asarray(data, '<i2').tobytes())


class KeyframeRendering(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global av, cv2, np, effects, production, sequence, ra, rv
        stage = Path(sys.argv[1]).resolve()
        scratch = stage.parent / 'render-tests'
        scratch.mkdir(exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=scratch)
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.enterClassContext(patch.dict(os.environ, S3STUDIO2_HOME=str(cls.root / 'config')))
        sys.path.insert(0, str(stage))
        from refine import av, cv2, np
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import effects, production, sequence, render_audio as ra, render_video as rv

        # An audio burst and the first white frame share the same source PTS.
        t = np.arange(96000) / 48000
        pulse = np.sin(2*np.pi*900*t) * np.exp(-((t-.65)/.006)**2)
        pulse[t >= 1.47] = .9  # Outside the selected interval.
        sound(cls.root/'pulse.wav', np.column_stack((pulse, -pulse))*22000)
        movie = cls.root/'sync.mov'
        subprocess.run([str(stage/'bin/ffmpeg.exe'), '-nostdin', '-v', 'error',
                        '-f', 'lavfi', '-i',
                        r'color=c=black:s=320x180:r=60:d=2,drawbox=c=white:t=fill:enable=gte(n\,39)',
                        '-i', str(cls.root/'pulse.wav'), '-c:v', 'libx264', '-threads', '1',
                        '-c:a', 'pcm_s16le', str(movie)], check=True)
        cls.movie = sequence.probe(movie)
        sound(cls.root/'steady.wav', np.tile([8192, -4096], (96000, 1)))
        cls.steady = sequence.probe(cls.root / 'steady.wav')
        y, x = np.indices((180, 320))
        pattern = np.stack(((3*x+y) % 230, (5*y) % 213, 190*(x % 7 == 0)), axis=2).astype(np.uint8)
        cls.pattern = cls.image('texture', pattern)
        cls.alpha = cls.image('overlay', np.dstack((pattern, 170*(x >= 80))).astype(np.uint8))

    @classmethod
    def image(cls, name, image):
        file = cls.root / (name + '.png')
        file.write_bytes(cv2.imencode('.png', image)[1].tobytes())
        return sequence.probe(file)

    def setUp(self):
        self.assets = {}
        self.cancel = threading.Event()

    def clip(self, asset, track='V1', z=1, **kw):
        self.assets[asset['id']] = asset
        return sequence.make(asset, track, z=z, **kw)

    def project(self, *clips):
        p = dict(clips=list(clips), assets=list(self.assets.values()), muted=[])
        return sequence.layout(p, self.assets)

    def pictures(self, *clips, count=1, fps=4, mode='off', size=(320, 180)):
        p = self.project(*clips)
        return list(rv.pictures(p, self.assets, size, fps, count, mode, self.cancel))

    def test_independent_pose_and_grade_on_held_transparent_image(self):
        background = self.clip(self.pattern)
        legacy = [dict(sequence.IDENTITY, t=0, x=50, y=-8), dict(sequence.IDENTITY, t=1, x=80, y=8)]
        tracks = dict(x=ramp(-10, 20), scale=ramp(70, 130), rotate=ramp(-35, 15), opacity=ramp(90, 50),
                      brightness=ramp(50, 150), contrast=ramp(60, 130),
                      saturation=ramp(20, 170), hue=ramp(-80, 90))
        layer = self.clip(self.alpha, 'V2', keyframes=tracks, keys=legacy)
        actual = self.pictures(background, layer, count=4)
        for i, pixels in enumerate(actual):
            u = i / 4
            pose = dict(t=0, x=-10+30*u, y=-8+16*u, scale=70+60*u, rotate=-35+50*u, opacity=90-40*u)
            fixed = self.clip(self.alpha, 'V2', keys=[pose], brightness=50+100*u, contrast=60+70*u,
                              saturation=20+150*u, hue=-80+170*u)
            np.testing.assert_array_equal(pixels, self.pictures(background, fixed)[0])

    def test_dynamic_effect_strength_and_switch_cache(self):
        for effect in effects.IDS:
            # The clip-time effects have no equivalent static reference at
            # frame zero. Their clock and ranges are tested in test_clip_fx_render.
            if effect in effects.AUDIO_IDS or effect in ('rife2x', 'nameMask', 'shake', 'titlePop'):
                continue
            with self.subTest(effect=effect):
                prefix = f'fx.{effect}.'
                tracks = {prefix+'enabled': points((0, 0), (.25, 1), (.75, 0))}
                if effect in effects.ADJUSTABLE:
                    tracks[prefix+'value'] = ramp(10, 90)
                layer = self.clip(self.pattern, effects=[dict(id=effect, enabled=False)], keyframes=tracks)
                pictures = self.pictures(layer, count=4, size=(640, 360))
                self.assertFalse(np.array_equal(pictures[0], pictures[1]))
                for i, pixels in enumerate(pictures):
                    spec = dict(id=effect, enabled=i in (1, 2))
                    if effect in effects.ADJUSTABLE:
                        spec['value'] = 10+20*i
                    fixed = self.clip(self.pattern, effects=[spec])
                    np.testing.assert_array_equal(pixels, self.pictures(fixed, size=(640, 360))[0])

    def test_strict_mask_survives_changing_tone_and_flips(self):
        clip = self.clip(self.movie, a=.75, z=1, effects=[dict(id='flipH', enabled=False)],
                         keyframes={'fx.flipH.enabled': points((0,0), (.5,1)), 'brightness': ramp(45, 90)})
        before, after = self.pictures(clip, count=2, fps=8, mode='strict')
        self.assertFalse(before[140:166, 80:200].any())
        self.assertFalse(after[140:166, 120:240].any())
        self.assertGreater(before[160, 235, 0], 80)
        self.assertGreater(after[160, 85, 0], 120)

    def test_switch_at_exact_frame_after_decimal_trim(self):
        # The mathematical midpoint .1 / (.9-.7) rounds just below 0.5.
        layer = self.clip(self.movie, a=.7, z=.9, effects=[dict(id='invert', enabled=False)],
                          keyframes={'fx.invert.enabled': points((0,0), (.5,1))})
        before, after = self.pictures(layer, count=2, fps=10)
        self.assertGreater(before.mean(), 230)
        self.assertLess(after.mean(), 25)

    def test_gain_and_fade_curves_through_v1_end_to_audio_tail(self):
        base = self.clip(self.pattern, z=.8)
        tracks = dict(gain=points((0,-60), (.125,-60), (.25,0), (.5,-6)),
                      fadeIn=ramp(.15, .65), fadeOut=ramp(0, .8))
        voice = self.clip(self.steady, 'A2', at=.1, z=2, gain=-60, keyframes=tracks)
        p = self.project(base, voice)
        # The independent soundtrack extends the sequence beyond the last V1 frame.
        self.assertAlmostEqual(p['seconds'],2.1)
        result = np.hstack(list(ra.mix_blocks(p, self.assets, 2100, 48, self.cancel)))
        self.assertFalse(result[:, :4800].any())
        t = np.arange(96000, dtype=float)/48000
        db = np.interp(t/2, [0, .125, .25, .5], [-60, -60, 0, -6])
        ref = np.where(db <= -60, 0, 10**(db/20))
        ref *= np.minimum(1, t / (.15 + .25*t))
        ref *= np.minimum(1, (2-t)/np.maximum(.4*t, 1e-10))
        np.testing.assert_allclose(result[:, 4800:], [[.25], [-.125]] * ref, atol=2e-7)

    def test_variable_resampling_across_packet_and_block_edges(self):
        clip = self.clip(self.steady, 'A2', z=1.25, keyframes=dict(speed=points((0,.5), (.5,2), (1,.5))))
        self.project(clip)
        source = np.tile(np.linspace(-.8, .8, 60000, dtype=np.float32), (2,1))
        packets = (source[:, n:n+137] for n in range(0, 60000, 137))
        result = np.hstack(list(ra._ramp(packets, clip, 48000, 60000, self.cancel)))
        self.assertEqual(result.shape, (2, 48000))
        u = np.arange(48000)/48000
        area = np.where(u < .5, .5*u + 1.5*u*u, .625 + 2*(u-.5) - 1.5*(u-.5)**2)
        expected = -.8 + 1.6 * np.minimum(59999, area * 48000) / 59999
        np.testing.assert_allclose(result[0], expected, atol=1e-5)
        np.testing.assert_array_equal(result[0], result[1])

    def test_bounded_ramp_and_early_cancellation(self):
        clip = dict(a=0, z=9000, speed=1, duration=7200, keyframes=dict(speed=ramp(2, .5)))
        pulls = 0
        def noise():
            nonlocal pulls
            while True:
                pulls += 1
                if pulls > 34:
                    raise AssertionError('read ahead past the first block')
                yield np.zeros((2, 256), np.float32)
        gen = ra._ramp(noise(), clip, 7200*48000, 9000*48000, self.cancel)
        self.assertEqual(next(gen).shape, (2, 4096))
        self.cancel.set()
        with self.assertRaises(InterruptedError):
            next(gen)

    def test_speed_track_shifts_pitch_and_attenuates_aliasing(self):
        clip = dict(a=0, z=2, speed=1, duration=1, keyframes=dict(speed=points((0,2))))
        t = np.arange(96000)/48000
        tones = np.sin(2*np.pi*np.array([[440], [18000]])*t).astype('float32')
        packets = (tones[:, i:i+1024] for i in range(0, 96000, 1024))
        low, high = np.hstack(list(ra._ramp(packets, clip, 48000, 96000, self.cancel)))
        self.assertEqual(np.argmax(abs(np.fft.rfft(low))), 880)
        self.assertGreater(abs(low).max(), .98)
        self.assertLess(abs(high[15:-15]).max(), .005)

    def test_old_static_tempo_and_grade_keep_fast_path(self):
        old = self.clip(self.movie, a=.3, z=.9, speed=.75, fadeIn=.1, fadeOut=.1)
        old.pop('keyframes', None)
        with patch.object(ra, '_ramp', side_effect=AssertionError), patch.object(rv, '_Grade', wraps=rv._Grade) as g:
            p = self.project(old)
            self.assertEqual(len(self.pictures(old, count=8, fps=10)), 8)
            self.assertEqual(g.call_count, 1)
            audio = np.hstack(list(ra.mix_blocks(p, self.assets, 1600, 24, self.cancel)))
            self.assertGreater(float(np.abs(audio).max()), .1)

    def test_real_encoded_av_sync_both_profiles(self):
        # 0.5*u + 0.75*u^2 = 0.4375s at u=.5, reaching the marker at 0.65s.
        tracks = dict(speed=ramp(.5, 2), brightness=ramp(70, 100), gain=ramp(-6, 0))
        clip = self.clip(self.movie, a=.2125, z=1.4625, keyframes=tracks)
        p = self.project(clip)
        saved = copy.deepcopy(p)
        self.assertAlmostEqual(p['seconds'], 1)
        for profile, fps in [('sample', 30), ('master', 60)]:
            with self.subTest(profile=profile), tempfile.TemporaryDirectory(dir=self.root) as folder:
                path = production.run(p, folder, profile, 'off', self.cancel, lambda *_: None)
                self.assertEqual(p, saved)
                with av.open(str(path)) as c:
                    self.assertEqual(c.streams.audio[0].duration, 48000)
                    levels = [float(f.to_ndarray()[0, 0]) for f in c.decode(video=0)]
                    self.assertEqual(len(levels), fps)
                    self.assertEqual(next(i for i,v in enumerate(levels) if v > 100), fps//2)
                with av.open(str(path)) as c:
                    samples = np.hstack([f.to_ndarray() for f in c.decode(audio=0)])
                    peak = np.argmax(np.abs(samples[0]))
                    self.assertLess(abs(peak-24000), 96)
                    self.assertGreater(abs(samples[0,peak]), .2)
                    self.assertLess(abs(samples[:, 38000:]).max(), .005)
                    print(f'{profile} · {fps} frames · audio peak {peak-24000:+d} samples from flash')


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0]], verbosity=2)
