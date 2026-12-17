"""Isolated fine-preview tests. Pass the staged application directory."""
import os
from pathlib import Path
import struct
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

STAGE = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(STAGE))
import preview_cache as pc
from library import Library
from refine import cv2, np
import sequence


def unpack(raw):
    frames = {}
    at = 0
    while at < len(raw):
        frame, size = struct.unpack_from('<II', raw, at)
        at += 8
        image = raw[at:at+size]
        assert len(image) == size and frame not in frames
        frames[frame] = image
        at += size
    return frames


class PreviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        self.enterContext(patch.dict(os.environ, S3STUDIO2_HOME=tmp.name))
        self.source = home/'video.mp4'
        subprocess.run([str(STAGE/'bin/ffmpeg.exe'), '-nostdin', '-loglevel', 'error',
                        '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=30:d=2',
                        '-c:v', 'libx264', '-threads', '1', str(self.source)],
                       check=True, creationflags=0x08000000)
        self.db = db = Library(home/'Library', offline=True)
        self.addCleanup(db.db.close)
        sequence.change(db, dict(action='open'))
        media = sequence.import_local(db, [self.source])
        item = dict(op='add', track='V1', asset=media['assets'][0]['id'], a=0, z=2,
                    effects=[dict(id=x, enabled=True) for x in ('nameMask', 'rife2x')])
        edit = sequence.change(db, dict(action='edit', title='测试', ops=[item], revision=media['revision']))
        self.rev = edit['revision']
        self.cache = pc.PreviewCache(db)
        self.addCleanup(self.cache.close)

    def call(self, action='status', **args):
        return self.cache.action(dict(action=action, revision=self.rev, **args))

    def start(self, a, b, auto=False):
        return self.call('start', start=a, end=b, auto=auto)

    def wait(self, divisor=2):
        deadline = time.monotonic()+15
        while time.monotonic() < deadline:
            state = self.call(divisor=divisor)
            if not state['running']:
                return state
            time.sleep(.005)
        self.fail('preview worker timed out')

    def edit(self, op):
        result = sequence.change(self.db, dict(action='edit', title='测试', ops=[op], revision=self.rev))
        self.rev = result['revision']
        return result['clips']

    def reopen(self):
        self.cache.close()
        home = self.db.home
        self.db.db.close()
        self.db = Library(home, offline=True)
        self.addCleanup(self.db.db.close)
        self.cache = pc.PreviewCache(self.db)
        self.addCleanup(self.cache.close)
        self.rev = sequence.view(self.db)['revision']

    def test_audio_only_local_changes_and_centered_transition(self):
        first = sequence.view(self.db)['clips'][0]['id']
        second = self.edit(dict(op='split', id=first, time=1))[1]['id']
        self.start(37, 83)
        self.assertEqual(self.wait()['ranges'], [[37, 83]])
        saved = self.cache.block(self.rev, 30)
        sequence.change(self.db, dict(action='open'))
        self.assertEqual(self.call()['ranges'], [[37, 83]])
        self.assertEqual(self.cache.block(self.rev, 30), saved)
        self.edit(dict(op='set', id=first, gain=-12, fadeIn=.2))
        self.assertEqual(self.call()['ranges'], [[37, 83]])
        self.edit(dict(op='set', id=second, transition='zoomPunch', overlap=.2))
        self.assertEqual(self.call()['ranges'], [[37, 54], [66, 83]])
        self.edit(dict(op='set', id=second, transition='cut'))
        self.assertEqual(self.call()['ranges'], [[37, 83]])
        self.edit(dict(op='set', id=second, keyframes={'opacity': [dict(t=.25, value=50)]}))
        self.assertEqual(self.call()['ranges'], [[37, 60]])
        self.assertFalse(self.cache.block(self.rev, 60))
        self.assertEqual(self.cache.block(self.rev, 30), saved)
        self.start(37, 83)
        self.assertEqual(self.wait()['done'], 46)
        sequence.change(self.db, dict(action='get'))
        self.assertEqual(self.call()['ranges'], [[37, 83]])
        self.source.write_bytes(b'changed media')
        sequence.refresh_media(self.db, force=True)
        self.assertEqual(self.call()['ranges'], [])

    def test_overlay_and_pulse_locality(self):
        first = sequence.view(self.db)['clips'][0]
        channel = 'fx.flash.trigger'
        self.edit(dict(op='set', id=first['id'], effects=[dict(id='flash', enabled=True, value=80)],
                       keyframes={channel: []}))
        self.start(15, 60)
        self.assertEqual(self.wait()['ranges'], [[15, 60]])
        self.edit(dict(op='set', id=first['id'], keyframes={channel: [dict(t=.25, value=100)]}))
        ranges = self.call()['ranges']
        self.assertEqual(ranges[0], [15, 30])
        self.assertGreaterEqual(ranges[1][0], 40)
        self.assertLessEqual(ranges[1][0], 41)
        self.edit(dict(op='add', track='V2', asset=first['asset'], a=0, z=.1, at=.8))
        self.assertEqual(self.call()['ranges'], [[15, 30], [ranges[1][0], 48], [54, 60]])

    def test_local_key_changes_preserve_distant_curves(self):
        first = sequence.view(self.db)['clips'][0]
        points = [dict(t=t, value=80) for t in (0, .25, .5, .75, 1)]
        self.edit(dict(op='set', id=first['id'], keyframes={'opacity': points}))
        self.start(20, 100)
        self.assertFalse(self.wait()['error'])
        points[2]['value'] = 40
        self.edit(dict(op='set', id=first['id'], keyframes={'opacity': points}))
        self.assertEqual(self.call()['ranges'], [[20, 30], [91, 100]])

    def test_frame_checksum_and_session_lifetime(self):
        before = set(self.db.home.rglob('*'))
        self.start(21, 26)
        self.assertEqual(self.wait()['ranges'], [[21, 26]])
        store = self.cache.store
        self.assertEqual(store.execute('PRAGMA database_list').fetchone()[2], '')
        store.execute("UPDATE frames SET jpeg=x'0001' WHERE n=?", (self.cache.offset+23,))
        self.assertEqual(list(unpack(self.cache.block(self.rev, 0))), [21, 22, 24, 25])
        self.assertEqual(self.call()['ranges'], [[21, 23], [24, 26]])
        self.assertEqual(set(self.db.home.rglob('*')), before)
        self.reopen()
        with self.assertRaises(sqlite3.ProgrammingError):
            store.execute('SELECT 1')
        self.assertEqual(self.call()['ranges'], [])
        self.start(21, 26)
        self.assertEqual(self.wait()['ranges'], [[21, 26]])

    def test_resolution_switch_shares_capacity_but_never_pixels(self):
        for invalid in (True, 2.0, '2', 0, 3):
            with self.assertRaises(ValueError):
                self.call(divisor=invalid)
            with self.assertRaises(ValueError):
                self.cache.block(self.rev, 0, invalid)
        for divisor in (2, 1, 4, 8):
            self.assertEqual(self.call(divisor=divisor)['ranges'], [])
            self.call('start', start=2, end=5, auto=False, divisor=divisor)
            self.assertEqual(self.wait(divisor)['ranges'], [[2, 5]])
            self.assertFalse(self.cache.block(self.rev, 0, 1 if divisor == 2 else 2))
            jpeg = unpack(self.cache.block(self.rev, 0, divisor))[2]
            bgr = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
            self.assertEqual(bgr.shape, (1080//divisor, 1920//divisor, 3))
        self.assertEqual(self.call()['ranges'], [[2, 5]])
        self.assertEqual(self.call()['divisor'], 2)
        self.assertTrue(self.cache.block(self.rev, 0))
        with patch.object(pc, 'LIMIT', self.cache.used):
            self.start(5, 8)
            self.assertEqual(self.wait()['ranges'], [[2, 8]])
            self.assertLessEqual(self.cache.used, pc.LIMIT)

    def test_real_seek_jpeg_ranges_reuse_and_isolation(self):
        before = self.db.db.total_changes
        render = pc.render_video.pictures
        calls = []
        def inspect(p, assets, size, fps, end, mode, cancel, *, still_index):
            self.assertFalse(p['clips'][0]['effects'])
            self.assertEqual((size, fps, mode), ((960, 540), 60, 'off'))
            calls.append((still_index, end))
            return render(p, assets, size, fps, end, mode, cancel, still_index=still_index)
        with patch.object(pc.render_video, 'pictures', inspect):
            self.start(27, 37)
            state = self.wait()
            self.assertEqual((state['error'], state['done'], state['ranges']), ('', 10, [[27, 37]]))
            left = unpack(self.cache.block(self.rev, 0))
            right = unpack(self.cache.block(self.rev, 30))
            self.assertEqual(list(left), [27, 28, 29])
            self.assertEqual(list(right), list(range(30, 37)))
            self.assertEqual(right[30], right[31])  # no AI interpolation of the 30 Hz source
            self.assertNotEqual(right[30], right[36])
            bgr = cv2.imdecode(np.frombuffer(right[30], np.uint8), cv2.IMREAD_COLOR)
            self.assertEqual(bgr.shape, (540, 960, 3))
            self.start(24, 42)
            self.assertEqual(self.wait()['done'], 18)
            self.start(26, 35)
            self.assertEqual(self.wait()['ranges'], [[24, 42]])
            self.assertEqual(calls, [(27, 37), (24, 27), (37, 42)])
        self.assertEqual(self.db.db.total_changes, before)
        self.assertEqual(len(sequence.view(self.db)['clips'][0]['effects']), 2)
        previous = self.rev
        self.rev = sequence.change(self.db, dict(action='edit', revision=previous, title='测试2',
            ops=[dict(op='track', track='V1', mute=True)]))['revision']
        self.assertEqual(self.call()['ranges'], [])
        self.assertFalse(self.cache.block(self.rev, 30))
        self.start(118, 999)
        self.assertEqual(self.wait()['ranges'], [[118, 120]])
        self.assertFalse(self.cache.block(previous, 30))
        with self.assertRaises(ValueError):
            self.cache.action(dict(action='start', revision=previous, start=0, end=1, auto=False))

    def test_manual_preempts_auto_and_cancel_keeps_ready_frames(self):
        first, second = threading.Event(), threading.Event()
        def controlled(p, assets, size, fps, end, mode, cancel, *, still_index):
            yield np.zeros((540, 960, 3), np.uint8)
            (first if still_index == 0 else second).set()
            cancel.wait(10)
            yield np.zeros((540, 960, 3), np.uint8)
        with patch.object(pc.render_video, 'pictures', controlled):
            self.start(0, 24, True)
            self.assertTrue(first.wait(5))
            self.start(40, 80)
            self.assertTrue(second.wait(5))
            self.assertFalse(self.start(80, 90, True)['auto'])
            self.assertEqual(self.call('cancel')['ranges'], [[0, 1], [40, 41]])
            self.cache.close()
            self.assertFalse(self.cache.worker.is_alive())
            self.assertFalse(self.cache.block(self.rev, 0))

    def test_bad_requests_missing_media_and_space(self):
        for a, b in ((True, 30), (-1, 30), (1, 1), (1, 1.5), (120, 121)):
            with self.assertRaises(ValueError):
                self.start(a, b)
        with self.assertRaises(ValueError):
            self.cache.block(self.rev, 1)
        def still(*args, **kwargs):
            while True:
                yield np.zeros((540, 960, 3), np.uint8)
        with patch.object(pc.render_video, 'pictures', still):
            self.start(0, 1)
            self.assertFalse(self.wait()['error'])
            self.enterContext(patch.object(pc, 'LIMIT', self.cache.used))
            self.start(30, 32)
            state = self.wait()
            self.assertEqual(state['error'], pc.SPACE_ERROR)
            self.assertEqual(state['ranges'], [[30, 31]])
        self.source.unlink()
        self.start(55, 70, True)
        self.assertIn('素材缺失', self.wait()['error'])


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0]], verbosity=2)
