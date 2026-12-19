"""Generate short multi-track fixtures with the staged FFmpeg only."""
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

stage = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(stage), str(stage/'lib')]
import fragment_media as fm
from refine import av, describe

ff = stage/'bin/ffmpeg.exe'


def encode(path, *opts):
    subprocess.run([str(ff), '-nostdin', '-n', '-v', 'error', *opts, str(path)], check=True)


def pictures(file, a=0., z=100.):
    with av.open(file) as c:
        v = c.streams.video[0]
        v.codec_context.thread_count = 1
        for f in c.decode(v):
            t = float((f.pts-(v.start_time or 0))*v.time_base)
            if a <= t < z:
                yield round(t-a, 6), sha256(f.to_ndarray().tobytes()).digest()


def audio(file, a=0., z=100.):
    """Compare interior compressed AAC packets, independently of remux checks."""
    with av.open(file) as c:
        v = c.streams.video[0]
        base = (v.start_time or 0)*v.time_base
        tracks = {s.index: [] for s in c.streams.audio}
        for p in c.demux(audio=[0,1]):
            if not p.size:
                continue
            t = float(p.pts*p.time_base-base)
            if a+.05 < t < z-.05:
                tracks[p.stream.index].append((t-a, bytes(p)))
        return list(tracks.values())


class Pieces(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory(dir=sys.argv[2] if len(sys.argv)>2 else None)
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        cls.mp4 = cls.root/'original.mp4'
        cls.mkv = cls.root/'original.mkv'
        cls.obs = cls.root/'recording.mp4'
        encode(cls.mp4, '-f','lavfi','-i','testsrc2=s=192x108:r=30:d=6.4',
               '-f','lavfi','-i','sine=f=420:r=48000:d=6.4',
               '-f','lavfi','-i','sine=f=870:r=48000:d=6.4',
               '-map','0','-map','1','-map','2','-c:v','libx264','-g','30','-bf','3',
               '-sc_threshold','0','-threads','1','-c:a','aac')
        encode(cls.mkv, '-i',str(cls.mp4),'-map','0','-c','copy')
        encode(cls.obs, '-i',str(cls.mp4),'-map','0','-c','copy','-movflags',
               '+frag_keyframe+empty_moov+default_base_moof')

    def test_union_and_cached_index(self):
        table = fm.index(self.mp4, 6.4)
        with patch.object(fm, '_open', side_effect=AssertionError):
            spans = fm.plan(self.mp4, [(5.8,6.4),(.7,1.),(.2,.8),(1.,1.1),(2.9,3.)],
                            6.4, index=table)
            self.assertEqual([(s['a'],s['z']) for s in spans], [(0,3),(5,6.4)])
            self.assertEqual(fm.plan(self.mp4, [], 6.4, index=table), [])
            with self.assertRaises(ValueError):
                fm.plan(self.mkv, [(0.,1.)], 6.4, index=table)
            for bad in [(-1.,1.), (1.,1.), (2.,6.6), (float('nan'),1.)]:
                with self.assertRaises(ValueError):
                    fm.plan(self.mp4, [bad], 6.4, index=table)

    def test_b_frames_all_audio_and_nonzero_pts(self):
        self.assertGreater(describe(self.obs)['first'], 0)
        for source in (self.mp4, self.mkv, self.obs):
            dur = describe(source)['duration']
            spans = fm.plan(source, [(.1,.3),(2.2,2.9),(5.5,dur)], dur)
            self.assertEqual(len(spans), 3)
            for i, part in enumerate(spans):
                dest = self.root/f'{source.name}-{i}.mp4'
                steps = []
                meta = fm.write(source, part, dest, ff, progress=steps.append)
                self.assertEqual(steps, sorted(steps))
                self.assertEqual(steps[-1], 1.)
                self.assertEqual((meta['first'],meta['tracks']), (0,2))
                self.assertLess(abs(part['bytes']-dest.stat().st_size), 12000)
                a, z = part['a'], part['z']
                with av.open(dest) as c:
                    self.assertAlmostEqual(c.duration/1e6, z-a, places=5)
                self.assertEqual(list(pictures(dest)), list(pictures(source,a,z)))
                for x,y in zip(audio(source,a,z),audio(dest,0,z-a)):
                    self.assertTrue(x)
                    self.assertEqual(len(x), len(y))
                    for (u,b),(v,d) in zip(x,y):
                        self.assertEqual(b, d)
                        self.assertLessEqual(abs(u-v), .0011)

    def test_hevc_closed_gop(self):
        src = self.root/'hevc.mp4'
        encode(src, '-f','lavfi','-i','testsrc2=s=160x90:r=60:d=3','-c:v','libx265',
               '-x265-params','open-gop=0:pools=1:frame-threads=1:log-level=error',
               '-g','60','-bf','3','-preset','ultrafast','-threads','1')
        part, = fm.plan(src,[(1.2,1.5)],3.)
        self.assertEqual((part['a'],part['z']), (1.,2.))
        dest = self.root/'hevc-cut.mp4'
        self.assertEqual(fm.write(src,part,dest,ff)['codec'], 'hevc')
        self.assertEqual(list(pictures(dest)), list(pictures(src,1.,2.)))

    def test_refusal_and_cleanup(self):
        bad = self.root/'pcm.mkv'
        encode(bad, '-i',str(self.mp4),'-c:v','copy','-c:a','pcm_s16le')
        with self.assertRaises(ValueError):
            fm.plan(bad, [(0,1)], 6.4)
        with self.assertRaises(InterruptedError):
            fm.index(self.mp4, 6.4, stop=lambda: True)
        part, = fm.plan(self.mp4, [(1.1,2.2)], 6.4)
        dest = self.root/'cancel.mp4'
        steps = []
        with self.assertRaises(InterruptedError):
            fm.write(self.mp4,part,dest,ff,stop=lambda: .6 in steps,progress=steps.append)
        self.assertFalse(dest.exists())
        with self.assertRaises(ValueError):
            fm.write(self.mp4,dict(part,a=1.5),dest,ff)
        self.assertFalse(dest.exists())
        dest.write_bytes(b'keep')
        with self.assertRaises(FileExistsError):
            fm.write(self.mp4,part,dest,ff)
        self.assertEqual(dest.read_bytes(), b'keep')


if __name__ == '__main__':
    unittest.main(argv=sys.argv[:1], verbosity=2)
