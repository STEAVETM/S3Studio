"""Exercise real decoding, compositing and encoding with a controlled interpolation stub.

Run with the staged Python, passing the stage directory as the first argument.
"""
import copy
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch


def ffmpeg(*args):
    subprocess.run([str(STAGE / 'bin/ffmpeg.exe'), '-nostdin', '-v', 'error',
                    '-filter_threads', '1', *args], check=True)


class Midpoints(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global STAGE, av, cv2, np, production, render_video, sequence
        STAGE = Path(sys.argv[1]).resolve()
        scratch = STAGE.parent / 'fx-render'
        scratch.mkdir(exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=scratch)
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.enterClassContext(patch.dict(os.environ, S3STUDIO2_HOME=str(cls.root / 'isolated')))
        sys.path.insert(0, str(STAGE))
        from refine import av, cv2, np
        import production, render_video, sequence
        for name, rate in [('movie', '30'), ('ntsc', '30000/1001')]:
            file = cls.root / (name + '.mp4')
            ffmpeg('-f', 'lavfi', '-i', f'testsrc2=s=320x180:r={rate}:d=1.2',
                   '-f', 'lavfi', '-i', 'sine=f=440:r=48000:d=1.2',
                   '-c:v', 'libx264', '-threads', '1', '-c:a', 'aac', str(file))
            setattr(cls, name, sequence.probe(file))

    def setUp(self):
        self.cancel = threading.Event()
        self.folder = self.root / self._testMethodName
        self.folder.mkdir()
        self.opens = self.calls = self.closes = 0
        self.output = lambda a, b, f=.5: cv2.addWeighted(a, 1-f, b, f, 0)
        self.fractions = []
        self.enterContext(patch.dict(sys.modules, rife_engine=SimpleNamespace(Interpolator=self.open)))
        self.assets = {}

    def open(self):
        self.opens += 1
        engine = SimpleNamespace(backend='initial')
        def middle(a, b, fraction):
            self.calls += 1
            self.fractions.append(fraction)
            self.assertEqual(a.shape, b.shape)
            for image in (a, b):
                self.assertEqual((image.dtype, image.shape[2]), (np.uint8, 3))
                self.assertTrue(image.flags.c_contiguous)
            engine.backend = 'test'
            return self.output(a, b, fraction)
        def close():
            self.closes += 1
        engine.middle, engine.close = middle, close
        return engine

    def clip(self, asset=None, track='V1', enabled=True, **kw):
        asset = asset or self.movie
        self.assets[asset['id']] = asset
        return sequence.make(asset, track, effects=[dict(id='rife2x', enabled=enabled)], **kw)

    def project(self, *clips, muted=()):
        return sequence.layout(dict(clips=list(clips), assets=list(self.assets.values()),
                                    muted=list(muted)), self.assets)

    def pictures(self, p, *, fps=60, mask='off', size=(320, 180)):
        report = {}
        count = math.ceil((p['seconds'] - 1e-6) * fps)
        pictures = list(render_video.pictures(p, self.assets, size, fps, count,
                                              mask, self.cancel, report))
        return pictures, report

    def render(self, p, folder, profile='master', progress=lambda *_: None):
        folder.mkdir(exist_ok=True)
        return production.run(p, folder, profile, 'off', self.cancel, progress)

    def timestamps(self, rows, shape=(180, 320, 3)):
        def decode(*args, **kw):
            for t, colour, timed in rows:
                frame = av.VideoFrame.from_ndarray(np.full(shape, colour, np.uint8),
                                                   format='rgba' if shape[2] == 4 else 'rgb24')
                yield t, frame, 1, 1e-7, timed
        return patch.object(render_video, '_decode', decode)

    def test_30fps_exact_bounds_originals_and_motion(self):
        plain, off = self.pictures(self.project(self.clip(a=.3, z=.5, enabled=False)))
        self.assertFalse(off)
        frames, stats = self.pictures(self.project(self.clip(a=.3, z=.5)))
        self.assertEqual((len(frames), self.calls, self.opens, self.closes), (12, 5, 1, 1))
        self.assertEqual((stats['backend'], stats['interpolated'], stats['skippedEnds']), ('test', 5, 1))
        for i in range(0, 12, 2):
            np.testing.assert_array_equal(plain[i], plain[i+1])
            np.testing.assert_array_equal(plain[i], frames[i])
            if i < 10:
                np.testing.assert_array_equal(frames[i+1], self.output(plain[i], plain[i+2]))
                self.assertFalse(np.array_equal(frames[i+1], plain[i]))
        np.testing.assert_array_equal(frames[-2], frames[-1])

    def test_ntsc_uses_real_presentation_times(self):
        step = 1001 / 30000
        p = self.project(self.clip(self.ntsc, a=9*step, z=15*step))
        frames, stats = self.pictures(p)
        self.assertEqual((len(frames), stats['interpolated']), (13, 5))
        np.testing.assert_array_equal(frames[1], self.output(frames[0], frames[2], 1/60/step))
        self.assertAlmostEqual(self.fractions[-1], (9/60-4*step)/step)
        np.testing.assert_array_equal(frames[10], frames[12])
        # More than half an output frame of drift. A fixed odd/even choice is wrong.
        fake = dict(self.ntsc, duration=12, z=12)
        with self.timestamps([(i*step, 20+4*(i % 5), True) for i in range(301)], (18, 32, 3)):
            frames, _ = self.pictures(self.project(self.clip(fake, z=300*step)), size=(32, 18))
        for index in (560, 561):
            phase = index/60/step
            left = math.floor(phase)
            a, b = 20+4*(left%5), 20+4*((left+1)%5)
            self.assertEqual(int(frames[index][0, 0, 0]), round(a+(b-a)*(phase-left)))

    def test_cut_gap_missing_pts_and_last_frame_hold(self):
        rows = [(i/30, colour, timed) for i, colour, timed in
                [(0, 24, True), (1, 40, True), (2, 225, True), (6, 220, True),
                 (7, 206, True), (8, 190, False), (9, 160, True)]]
        with self.timestamps(rows):
            frames, stats = self.pictures(self.project(self.clip(z=10/30)))
        self.assertEqual([int(f[5, 5, 0]) for f in frames],
                         [24, 32, 40, 40] + [225]*8 + [220, 213, 206, 206, 190, 190, 160, 160])
        self.assertEqual((stats['skippedCuts'], stats['skippedTiming'], stats['skippedEnds']), (1, 3, 1))
        self.assertEqual(self.calls, 2)

    def test_adjacent_regions_do_not_cross_cut_or_non_aligned_in(self):
        p = self.project(self.clip(z=1/30), self.clip(a=.3, z=.3+1/30))
        frames, stats = self.pictures(p)
        self.assertEqual((self.opens, self.calls, stats['backend'], stats['skippedEnds']), (0, 0, '', 2))
        np.testing.assert_array_equal(frames[0], frames[1])
        np.testing.assert_array_equal(frames[2], frames[3])
        p = self.project(self.clip(a=1/60, z=.1))
        frames, stats = self.pictures(p)
        self.assertEqual((stats['interpolated'], stats['skippedEnds']), (1, 2))
        np.testing.assert_array_equal(frames[-1], frames[-2])

    def test_two_primaries_and_v2_share_one_model_before_compositing(self):
        p = self.project(self.clip(z=.2), self.clip(a=.4, z=.6, transition='dissolve', overlap=.1),
                         self.clip(track='V2', at=.1, a=.8, z=1.2,
                                   keys=[dict(sequence.IDENTITY, t=0, opacity=40),
                                         dict(sequence.IDENTITY, t=1, opacity=80)]))
        frames, stats = self.pictures(p)
        # V2 continues past V1 until .5 s. The inputs need 5 + 5 + 11 intermediate frames.
        self.assertEqual((self.opens, self.closes, stats['clips'], stats['interpolated']), (1, 1, 3, 21))
        parts = [self.pictures(self.project(self.clip(a=a, z=a+.2)))[0] for a in (0, .4, .8)]
        mix = cv2.addWeighted(parts[0][9], .5, parts[1][3], .5, 0)
        expected = cv2.addWeighted(mix, .55, parts[2][3], .45, 0)
        np.testing.assert_allclose(frames[9], expected, atol=1)

    def test_names_covered_in_both_inputs_generated_picture_and_after_grade(self):
        boxes = [(120, 120, 480, 360), (900, 420, 1200, 720)]
        def names(frame, t):
            return [boxes[0 if t < .03 else 1]]
        def solid(region):
            np.testing.assert_array_equal(region,np.broadcast_to(region[0,0],region.shape))
        def inspect(a, b, fraction):
            for frame in (a, b):
                solid(frame[20:60, 20:80])
                solid(frame[70:120, 150:200])
            np.testing.assert_array_equal(a[20:60,20:80],b[20:60,20:80])
            np.testing.assert_array_equal(a[70:120,150:200],b[70:120,150:200])
            self.assertTrue(a[:15].any())
            return np.full_like(a, 255)
        self.output = inspect
        with patch.object(render_video.FeedMask, 'boxes', side_effect=names):
            frames, _ = self.pictures(self.project(self.clip(z=2/30, contrast=50)), mask='smart')
        solid(frames[1][20:60, 20:80])
        solid(frames[1][70:120, 150:200])
        np.testing.assert_array_equal(frames[0][20:60,20:80],frames[1][20:60,20:80])
        np.testing.assert_array_equal(frames[2][70:120,150:200],frames[1][70:120,150:200])
        self.assertTrue(frames[1][:15].all())

    def test_strict_mask_moves_with_zoom_and_model_sees_whole_picture(self):
        def inspect(a, b, fraction):
            self.assertEqual(a.shape, (1080, 1920, 3))
            self.assertFalse(a[748:1056, 424:1240].any())
            self.assertTrue(a[:200].all())
            return np.full_like(a, 255)
        self.output = inspect
        p = self.project(self.clip(z=2/30, keys=[dict(sequence.IDENTITY, t=0, scale=110, y=-40)]))
        with self.timestamps([(0, 200, True), (1/30, 210, True)], (1440, 2560, 3)):
            frames, _ = self.pictures(p, mask='strict')
        for frame in frames:
            self.assertFalse(frame[65:100, 100:190].any())
            self.assertTrue(frame[:25].any())

    def test_real_smart_feed_masks_survive_interpolation(self):
        src = STAGE.parent / 'cross.mp4'
        if not src.is_file():
            self.skipTest('optional replay not present')
        target = self.folder / 'replay.mp4'
        ffmpeg('-ss', '11.7', '-i', str(src), '-an', '-vf', 'fps=30', '-t', '0.6',
               '-c:v', 'libx264', '-crf', '13', '-preset', 'veryfast', '-threads', '2', str(target))
        self.output = lambda a, b, f: np.full_like(a, 255)
        p = self.project(self.clip(sequence.probe(target), a=.3, z=.5))
        frames, report = self.pictures(p, mask='smart', size=(1920, 1080))
        self.assertEqual(report['interpolated'], 5)
        for i, frame in enumerate(frames):
            # The second line is still sliding right on the first exposure.
            # Its midpoint must cover both the incoming and settled locations.
            x0, x1 = [(810, 1030), (810, 1130)][i] if i < 2 else (950, 1110)
            top,bottom=frame[940:958, 950:1110],frame[1006:1024, x0:x1]
            self.assertTrue(12 < top.mean() < 50)
            self.assertLess(float(top.std(axis=(0,1)).max()),1)
            # A synthetic all-white RIFE frame must inherit real row colors.
            self.assertLess(int(bottom.max()),245)
            self.assertLessEqual(len(np.unique(bottom.reshape(-1,3),axis=0)),2)

    def test_no_engine_for_preview_hidden_bypassed_or_legacy_clips(self):
        self.assertFalse(self.pictures(self.project(self.clip(z=.1)), fps=30)[1])
        primary = self.clip(z=.1, enabled=False)
        self.assertFalse(self.pictures(self.project(primary, self.clip(track='V2'), muted=['V2']))[1])
        legacy = self.project(primary)
        legacy['clips'][0].pop('effects')
        self.assertFalse(self.pictures(legacy)[1])
        self.assertEqual(self.opens, 0)

    def test_runtime_alpha_rejection_for_legacy_metadata(self):
        p = self.project(self.clip(z=.1, enabled=False), self.clip(track='V2', z=.1), muted=['V1'])
        with self.timestamps([(0, 123, True), (1/30, 124, True)], (180, 320, 4)):
            with self.assertRaisesRegex(ValueError, 'V2.*透明'):
                self.pictures(p)
        self.assertEqual(self.opens, 0)

    def test_export_report_and_audio_identical_to_bypass(self):
        p = self.project(self.clip(a=.3, z=.5))
        saved = copy.deepcopy(p)
        enabled = self.render(p, self.folder / 'enabled')
        preview = self.render(p, self.folder / 'preview', 'sample')
        bypass = self.render(self.project(self.clip(a=.3, z=.5, enabled=False)), self.folder / 'bypass')
        self.assertEqual(p, saved)
        stats = json.loads((enabled.parent/'效果报告.json').read_text(encoding='utf8'))
        self.assertEqual((stats['backend'], stats['interpolated'], stats['skippedEnds']), ('test', 5, 1))
        self.assertEqual((self.opens, self.closes), (1, 1))
        audio = []
        for path, fps in ((enabled, 60), (bypass, 60), (preview, 30)):
            if path != enabled:
                self.assertFalse((path.parent/'效果报告.json').exists())
            with av.open(str(path)) as c:
                video, sound = c.streams.video[0], c.streams.audio[0]
                self.assertEqual((video.average_rate, video.frames, sound.duration), (fps, fps//5, 9600))
                audio.append([bytes(packet) for packet in c.demux(sound)])
        self.assertEqual(audio[0], audio[1])

    def test_failure_cancel_and_cleanup(self):
        p = self.project(self.clip(z=.1))
        with patch.dict(sys.modules, rife_engine=None), self.assertRaisesRegex(RuntimeError, '引擎加载失败'):
            self.render(p, self.folder)
        self.assertFalse(list(self.folder.iterdir()))
        self.output = lambda a, b, f: a[:, :4]
        with self.assertRaisesRegex(ValueError, '画面尺寸'):
            self.render(p, self.folder)
        self.assertFalse(list(self.folder.iterdir()))
        def stop(a, b, fraction):
            self.cancel.set()
            return a.copy()
        self.output = stop
        with self.assertRaises(InterruptedError):
            self.render(p, self.folder)
        self.assertEqual((self.opens, self.closes), (2, 2))
        self.assertFalse(list(self.folder.iterdir()))


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0]], verbosity=2)
