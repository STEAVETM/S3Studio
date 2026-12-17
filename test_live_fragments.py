"""Run with the staged Python and the stage directory as the first argument."""
import base64
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


class LiveMP4(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global live, av, cv2, np
        stage = Path(sys.argv[1]).resolve()
        sys.path.insert(0, str(stage))
        from refine import av, cv2, np
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import live_fragments as live
        scratch = stage.parents[1] / 'live-frags'
        scratch.mkdir(exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=scratch)
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        cls.pilot = scratch.parent / 'live-session/pilot/hyb1'
        cls.file = cls.root / 'fragmented.mp4'
        subprocess.run([str(stage/'bin/ffmpeg.exe'), '-nostdin', '-v', 'error', '-f', 'lavfi',
                        '-i', 'testsrc2=s=320x180:r=30:d=3', '-f', 'lavfi', '-i', 'sine=r=48000:d=3',
                        '-map', '0:v', '-map', '1:a', '-map', '1:a', '-c:v', 'libx264', '-c:a', 'aac',
                        '-g', '15', '-sc_threshold', '0', '-movflags', '+frag_keyframe+delay_moov',
                        '-threads', '1', str(cls.file)], check=True)
        cls.raw = cls.file.read_bytes()

    def setUp(self):
        live._indices.clear()
        live._tiles.clear()
        self.out = self.root / (self._testMethodName + '.mp4')

    def test_remap_audio_and_pts(self):
        q = live.query(1, self.file, limit=8)
        self.assertTrue(q['complete'])
        self.assertEqual((q['first'], q['last'], q['duration']), (1, 6, 3))
        self.assertEqual([t['selected'] for t in q['tracks']], [True, True, False])
        stream = io.BytesIO()
        stream.write(base64.b64decode(q['init']['header']))
        for s in q['segments']:
            self.assertEqual(s['offset'] + s['size'], s['mdatOffset'] + s['mdatSize'])
            self.assertLessEqual(s['dataOffset'] + s['dataSize'], s['offset'] + s['size'])
            header = base64.b64decode(s['header'])
            self.assertEqual(header[-4:], b'mdat')
            self.assertEqual(live._u32(header, header.index(b'tfhd') + 4) & 0x20001, 0x20000)
            stream.write(header)
            stream.write(self.raw[s['dataOffset']:s['dataOffset']+s['dataSize']])
        stream.seek(0)
        with av.open(stream) as c:
            self.assertEqual((len(c.streams.video), len(c.streams.audio)), (1, 1))
            timestamps = [f.time for f in c.decode(video=0)]
            self.assertEqual(len(timestamps), 90)
            np.testing.assert_allclose(timestamps, np.arange(90)/30)

    def test_partial_append_no_rescan_poll_and_seek(self):
        q = live.query(1, self.file, limit=8)
        stops = [s['offset'] + s['size'] for s in q['segments']]
        self.out.write_bytes(self.raw[:18])
        self.assertTrue(live.query(2, self.out)['pending'])
        def grow(n):
            previous = self.out.stat().st_size
            with self.out.open('ab') as f:
                f.write(self.raw[previous:n])
            return live.query(2, self.out, limit=0)
        a = grow(stops[1]-1)
        self.assertEqual((a['last'], a['limit']), (1, stops[0]))
        self.assertNotIn('init', a)
        self.assertNotIn('segments', a)
        with patch.object(live, '_read', side_effect=AssertionError('rescanned')):
            self.assertEqual(live.query(2, self.out, limit=0), a)
        b = grow(stops[1])
        self.assertEqual((b['last'], b['epoch']), (2, a['epoch']))
        self.assertFalse(grow(stops[-1])['complete'])
        self.assertTrue(grow(len(self.raw))['complete'])
        seq = lambda **kw: [s['seq'] for s in live.query(2, self.out, **kw)['segments']]
        self.assertEqual(seq(limit=2), [5, 6])
        self.assertEqual(seq(time=1.6, limit=2), [3, 4])
        self.assertEqual(seq(time=1.6, limit=1), [4])
        self.assertEqual(seq(time=0, after=4), [5, 6])
        self.assertEqual(seq(after=6), [])

    def test_replacement_truncation_retention_and_limits(self):
        self.out.write_bytes(self.raw)
        first = live.query(1, self.out)
        self.out.write_bytes(self.raw[:first['init']['size']])
        second = live.query(1, self.out)
        self.assertNotEqual(first['epoch'], second['epoch'])
        self.assertEqual(second['segments'], [])
        with patch.object(live, '_MAX_SEGMENTS', 4):
            third = live.query(2, self.file, after=0)
            self.assertTrue(third['expired'])
            self.assertEqual(third['first'], 3)
        for i in range(10):
            live.query(i, self.file, limit=0)
        self.assertLessEqual(len(live._indices), live._MAX_JOBS)
        for kw in (dict(time=-1), dict(after=-1), dict(time=float('inf')), dict(limit=999)):
            with self.assertRaises(ValueError):
                live.query(1, self.file, **kw)

    def test_thumbnail_cache_stale_and_partial_tail(self):
        stop = live.query(1, self.file, time=0)['segments'][1]['offset']
        self.out.write_bytes(self.raw[:stop+12])
        with patch.object(live, '_read', wraps=live._read) as read:
            strip = live.thumbnails(2, self.out, 0, 3, 10, lambda:False)
            self.assertTrue(all(pos + n <= stop + 8 for (_, pos, n), _ in read.call_args_list))
        self.assertEqual(len(live._tiles), 1)
        image = cv2.imdecode(np.frombuffer(strip, dtype=np.uint8), 1)
        self.assertEqual(image.shape, (72, 1280, 3))
        with patch.object(live, '_read', side_effect=AssertionError('tile re-read')):
            self.assertEqual(live.thumbnails(2, self.out, 0, 3, 10, lambda:False), strip)
        self.assertIsNone(live.thumbnails(2, self.out, 0, 3, 10, lambda:True))
        self.assertIsNone(live.thumbnails(2, self.out, 1, 2, 10, lambda:False))

    def test_optional_obs_hybrid_rewritten_in_place(self):
        raw, final = self.pilot/'recording.bin', next(self.pilot.glob('*.mp4'), None)
        if not raw.is_file() or not final:
            self.skipTest('no local Hybrid MP4 fixture')
        self.out.write_bytes(raw.read_bytes())
        live_view = live.query(1, self.out)
        self.assertTrue(live_view['supported'])
        self.assertGreater(live_view['last'], 0)
        self.assertTrue(live.thumbnails(1, self.out, 0, 1, 5, lambda:False))
        self.out.write_bytes(final.read_bytes())
        closed = live.query(1, self.out)
        self.assertTrue(closed['complete'])
        self.assertFalse(closed['supported'])
        self.assertNotEqual(live_view['epoch'], closed['epoch'])


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0]], verbosity=2)
