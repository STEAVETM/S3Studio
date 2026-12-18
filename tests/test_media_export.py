"""Run using the packaged Python with the stage directory as argument 1."""
from fractions import Fraction
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import wave


def inspect(path, a=0, z=None):
    return shared_import.inspect(dict(sequence.probe(path), clip=z is not None, a=a, z=z))


class MediaExport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global av, np, media_export, sequence, shared_import
        stage = Path(sys.argv[1]).resolve()
        scratch = stage.parent / 'media-export'
        scratch.mkdir(exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=scratch)
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.enterClassContext(patch.dict(os.environ, S3STUDIO2_HOME=str(cls.root / 'config')))
        sys.path.insert(0, str(stage))
        from refine import av, cv2, np
        import media_export, sequence, shared_import

        cls.video = cls.root / '原始视频 4比3.mp4'
        cls.vfr = cls.root / '变帧率.mp4'
        cls.image = cls.root / '透明图.png'
        cls.audio = cls.root / '独立音轨.wav'
        ff = [str(media_export.FF), '-nostdin', '-v', 'error', '-f', 'lavfi',
              '-i', 'testsrc2=s=320x240:r=30:d=3']
        codec = ['-c:v', 'libx264', '-g', '90', '-sc_threshold', '0', '-threads', '1']
        subprocess.run(ff + ['-f', 'lavfi', '-i', 'sine=f=440:r=48000:d=3',
                             '-itsoffset', '0.25', '-f', 'lavfi', '-i', 'sine=f=880:r=44100:d=2.6',
                             '-map', '0:v', '-map', '1:a', '-map', '2:a', '-c:a', 'aac'] +
                       codec + [str(cls.video)], check=True)
        subprocess.run(ff + ['-vf', r'select=not(between(n\,10\,19))', '-fps_mode', 'vfr'] +
                       codec + [str(cls.vfr)], check=True)
        cls.image.write_bytes(cv2.imencode('.png', np.zeros((24, 32, 4), 'uint8'))[1].tobytes())
        with wave.open(str(cls.audio), 'wb') as audio:
            audio.setparams((1, 2, 48000, 0, 'NONE', ''))
            audio.writeframes(bytes(2304000))
        cls.clip = inspect(cls.video, 23/30, 59/30)

    def setUp(self):
        self.directory = self.root / self._testMethodName
        self.directory.mkdir()
        self.target = self.directory / '成品视频.mp4'
        self.cancel = threading.Event()

    def write(self, item, size='source', fps='source', target=None):
        seen = []
        media_export.write(item, target or self.target, size, fps, self.cancel, seen.append)
        self.assertEqual((seen[0], seen[-1]), (0., 1.))
        self.assertEqual(seen, sorted(seen))

    @staticmethod
    def sound(path, track):
        with av.open(str(path)) as c:
            return np.concatenate([f.to_ndarray()[0] for f in c.decode(audio=track)])

    def test_non_keyframe_clip_and_two_audio_tracks(self):
        self.write(self.clip)
        with av.open(str(self.video)) as c:
            ref = [f for i, f in enumerate(c.decode(video=0)) if i in (23, 58)]
            self.assertFalse(ref[0].key_frame)
        with av.open(str(self.target)) as c:
            v = c.streams.video[0]
            self.assertEqual((v.cctx.width, v.cctx.height, v.frames, v.average_rate), (320, 240, 36, 30))
            self.assertEqual(v.duration * v.time_base, Fraction(6, 5))
            self.assertEqual(len(c.streams.audio), 2)
            for a in c.streams.audio:
                self.assertEqual((a.cctx.name, a.duration * a.time_base), ('aac', Fraction(6, 5)))
            frames = list(c.decode(video=0))
            for src, dst in zip(ref, (frames[0], frames[-1])):
                diff = src.to_ndarray(format='rgb24').astype(float) - dst.to_ndarray(format='rgb24')
                self.assertLess(np.abs(diff).mean(), 3)
        for i, hz in enumerate((440, 880)):
            samples = self.sound(self.target, i)[:48000]
            self.assertLessEqual(abs(np.argmax(abs(np.fft.rfft(samples))) - hz), 1)

    def test_letterbox_and_double_rate(self):
        self.write(self.clip, '540', '60')
        with av.open(str(self.target)) as c:
            v = c.streams.video[0]
            self.assertEqual((v.cctx.width, v.cctx.height, v.frames, v.average_rate), (960, 540, 72, 60))
            rgb = next(c.decode(video=0)).to_ndarray(format='rgb24')
            for strip in (rgb[:, :118], rgb[:, -118:]):
                self.assertLess(strip.mean(), 1)
            for col in (122, 838):
                self.assertGreater(rgb[:, col].mean(), 15)

    def test_fractional_rate_and_delayed_audio(self):
        self.write(inspect(self.video), fps='24000/1001')
        with av.open(str(self.target)) as c:
            v = c.streams.video[0]
            self.assertEqual((v.frames, v.average_rate), (72, Fraction(24000, 1001)))
            for a in c.streams.audio:
                self.assertEqual(a.duration * a.time_base, 3)
        delayed = self.sound(self.target, 1)
        self.assertLess(abs(delayed[:11000]).max(), .002)
        self.assertGreater(abs(delayed[13000:14000]).max(), .08)
        self.assertLess(abs(delayed[140000:]).max(), .002)

    def test_source_vfr_full_length_silent(self):
        self.write(inspect(self.vfr))
        def pts(path):
            with av.open(str(path)) as c:
                self.assertEqual(len(c.streams.audio), 0)
                return [f.pts * f.time_base for f in c.decode(video=0)]
        original = pts(self.vfr)
        self.assertEqual(len(original), 80)
        self.assertEqual(pts(self.target), original)

    def test_ends_before_delayed_audio(self):
        self.write(inspect(self.video, .015, .14))
        with av.open(str(self.target)) as c:
            self.assertEqual(c.streams.video[0].frames, 4)
            self.assertEqual(len(c.streams.audio), 2)
        self.assertGreater(abs(self.sound(self.target, 0)).max(), .08)
        self.assertLess(abs(self.sound(self.target, 1)).max(), .002)

    def test_match_transport_stream_nonzero_origin(self):
        path = self.directory / '录制.ts'
        subprocess.run([str(media_export.FF), '-nostdin', '-v', 'error', '-i', str(self.video),
                        '-map', '0', '-c', 'copy', str(path)], check=True)
        item = dict(sequence.probe(path, recording=True), id='match-123', clip=True, a=1.25, z=2.5)
        self.write(shared_import.inspect(item))
        with av.open(str(self.target)) as c:
            v = c.streams.video[0]
            self.assertEqual((v.start_time, v.frames), (0, 37))
            self.assertEqual(len(c.streams.audio), 2)
            for a in c.streams.audio:
                self.assertEqual(a.duration * a.time_base, Fraction(5, 4))

    def test_lossless_copy(self):
        for path in (self.audio, self.image):
            target = self.directory / path.name
            self.write(inspect(path), '2160', '60', target)
            self.assertEqual(target.read_bytes(), path.read_bytes())

    def test_cancel_during_encode_and_copy(self):
        children = []
        popen = subprocess.Popen
        def launch(*args, **kw):
            children.append(popen(*args, **kw))
            self.cancel.set()
            return children[-1]
        with patch.object(subprocess, 'Popen', launch), self.assertRaises(InterruptedError):
            self.write(self.clip, '2160', '60')
        self.assertEqual(len(children), 1)
        self.assertIsNotNone(children[0].poll())
        self.assertFalse(any(t.name == 'MP4 export progress' for t in threading.enumerate()))
        self.cancel.clear()
        with self.assertRaises(InterruptedError):
            media_export.write(inspect(self.audio), self.directory / '复制.wav', 'source', 'source',
                               self.cancel, lambda x: x > 0 and self.cancel.set())
        self.assertFalse(list(self.directory.iterdir()))

    def test_video_reserved_before_progress(self):
        def check_target(value):
            self.assertTrue(self.target.is_file())
            self.assertEqual(self.target.stat().st_size, 0)
            if os.name == 'nt':
                with self.assertRaises(PermissionError):
                    self.target.read_bytes()
        media_export.write(self.clip, self.target, 'source', 'source', self.cancel, check_target)
        self.assertGreater(self.target.stat().st_size, 0)

    @unittest.skipUnless(os.name == 'nt', 'Windows process guard')
    def test_host_handle_closure_stops_worker(self):
        with subprocess.Popen([sys.executable, '-I', '-B', '-c',
                               'import time; print("ready", flush=True); time.sleep(15)'],
                              stdout=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW) as process:
            try:
                self.assertEqual(process.stdout.readline().strip(), b'ready')
                release = media_export._guard_process(process)
                self.assertIsNone(process.poll())
                release()
                process.wait(timeout=3)  # Closing a Windows job can report exit code 0.
            finally:
                if process.poll() is None:
                    process.terminate()

    def test_no_overwrite_even_if_destination_appears_late(self):
        item = inspect(self.image)
        target = self.directory / self.image.name
        def race(x):
            if x == 1:
                target.write_bytes(b'other export')
        with self.assertRaises(FileExistsError):
            media_export.write(item, target, 'source', 'source', self.cancel, race)
        with self.assertRaises(FileExistsError):
            self.write(item, target=target)
        with self.assertRaises(FileExistsError):
            self.write(item, target=self.image)
        self.assertEqual(list(self.directory.iterdir()), [target])
        self.assertEqual(target.read_bytes(), b'other export')

    def test_preflight_and_encoder_failure(self):
        with self.assertRaises(ValueError):
            self.write(dict(self.clip, stamp='stale'))
        with self.assertRaises(ValueError):
            self.write(dict(self.clip, z=12))
        with self.assertRaises(ValueError):
            self.write(self.clip, fps='120')
        with patch.object(media_export, 'FF', sys.executable), self.assertRaises(ValueError):
            self.write(self.clip)
        self.assertFalse(list(self.directory.iterdir()))

    def test_reference_changed_during_copy(self):
        original = self.directory / '原件.png'
        original.write_bytes(self.image.read_bytes())
        def replace(x):
            if x == 1:
                original.write_bytes(b'replaced')
        with self.assertRaisesRegex(ValueError, '原素材发生变化'):
            media_export.write(inspect(original), self.directory / '另存.png', 'source', 'source',
                               self.cancel, replace)
        self.assertEqual(list(self.directory.iterdir()), [original])
        self.assertEqual(original.read_bytes(), b'replaced')


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0]], verbosity=2)
