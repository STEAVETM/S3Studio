"""Disk reserve checks using only synthetic space readings and a private profile."""
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
import disk_guard as guard
import environment


class ReserveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.dict(os.environ, S3STUDIO2_HOME=tmp.name))
        self.enterContext(patch.object(guard, '_cached', None))
        self.settings = {}
        self.pref = self.enterContext(patch.object(environment, 'preferences', return_value=self.settings))
        self.usage = self.enterContext(patch.object(guard.shutil, 'disk_usage'))
        self.free(8*guard.GB)

    def free(self, size):
        self.usage.return_value = SimpleNamespace(free=size)

    def test_threshold_at_equality_and_estimated_writes(self):
        path = self.root/'pending'/'nested'/'movie.mp4'
        self.assertIsNone(guard.check(path))
        self.usage.assert_called_with(self.root.resolve())
        self.assertFalse(path.parent.exists())
        self.assertEqual(guard.warning([path]), '')
        with self.assertRaisesRegex(guard.DiskSpaceError, '预计写入 1 字节.*8 GB'):
            guard.check(path, 1)
        self.free(8*guard.GB+900)
        guard.check(path, required=900)
        with self.assertRaises(guard.DiskSpaceError):
            guard.check(path, 900.1)
        for invalid in (-1, True, float('nan'), float('inf')):
            with self.assertRaises(ValueError):
                guard.check(path, invalid)

    def test_real_destination_and_warning_deduplication(self):
        file = self.root/'source.mp4'
        file.write_bytes(b'fixture')
        self.free(guard.GB)
        msg = guard.warning([file, self.root, self.root/'missing', None])
        self.assertIn('磁盘空间不足', msg)
        self.assertEqual(msg.count('8 GB'), 1)
        self.usage.assert_called_once_with(self.root.resolve())
        # A redirected parent must be resolved before walking up to an
        # existing directory. Simulate a junction without creating one.
        other = self.root/'actual'
        other.mkdir()
        with patch.object(Path, 'resolve', return_value=other/'new'/'project.db'):
            with self.assertRaises(guard.DiskSpaceError):
                guard.check(self.root/'mount'/'new'/'project.db')
        self.usage.assert_called_with(other)
        self.assertFalse((other/'new').exists())
        self.assertEqual(file.read_bytes(), b'fixture')

    def test_changes_while_running_and_disabled_setting(self):
        with patch.object(guard.time, 'monotonic', return_value=100) as clock:
            self.free(guard.GB)
            self.assertIn('8 GB', guard.warning(self.root))
            self.settings.update(diskReserveGB=0)
            self.assertTrue(guard.warning(self.root))
            self.assertEqual(self.pref.call_count, 1)
            clock.return_value += 1
            self.usage.reset_mock()
            self.assertEqual(guard.warning(self.root), '')
            guard.check(self.root, required=999*guard.GB)
            self.usage.assert_not_called()
            for raw, expected in ((1024, 1024), (-1, 8), (1025, 8), (True, 8), ('0', 8), (3, 3)):
                self.settings.update(diskReserveGB=raw)
                clock.return_value += 1
                self.assertIn(f'预留的 {expected} GB', guard.warning(self.root))

    def test_unavailable_volume_and_multiple_drives(self):
        self.usage.side_effect = OSError('offline')
        with self.assertRaisesRegex(guard.DiskSpaceError, '无法检查'):
            guard.check(self.root)
        self.assertIn('无法检查', guard.warning([self.root]))
        self.usage.side_effect = None
        self.free(123)
        with patch.object(guard, '_target', side_effect=lambda p: (self.root, p)):
            msg = guard.warning(['volume-a', 'volume-b', 'volume-a'])
            self.assertEqual(len(msg.splitlines()), 2)

    def test_preview_stops_mid_write_preserving_cached_frames(self):
        import preview_cache as pc
        db = SimpleNamespace(guard=threading.RLock(), mediaRevision=0)
        cache = pc.PreviewCache(db)
        self.addCleanup(cache.close)
        snap = dict(revision='a', seconds=1, assets=[], clips=[], muted=[])
        self.enterContext(patch.object(pc.sequence, 'view', return_value=snap))
        temp = self.root/'different-temp-volume'
        temp.mkdir()
        self.enterContext(patch.object(pc, '_tempdir', return_value=str(temp)))
        self.usage.side_effect = [SimpleNamespace(free=9*guard.GB), SimpleNamespace(free=9*guard.GB),
                                  SimpleNamespace(free=8*guard.GB)]
        base = dict(revision='a', divisor=8)
        def run(end):
            cache.action(dict(base, action='start', start=0, end=end, auto=True))
            until = time.monotonic()+10
            while time.monotonic() < until:
                state = cache.action(dict(base, action='status'))
                if not state['running']:
                    return state
                time.sleep(.005)
            self.fail('cache did not finish')
        state = run(5)
        self.assertEqual(state['ranges'], [[0, 1]])
        self.assertIn('磁盘空间不足', state['error'])
        self.assertEqual(self.usage.call_count, 3)
        for call in self.usage.call_args_list:
            self.assertEqual(call.args[0], temp.resolve())
        original = cache.block('a', 0, 8)
        self.assertTrue(original)
        self.usage.side_effect = None
        self.free(1)
        self.assertFalse(run(1)['error'])
        self.assertEqual(cache.block('a', 0, 8), original)
        self.free(9*guard.GB)
        self.assertEqual(run(5)['ranges'], [[0, 5]])
        self.assertTrue(cache.block('a', 0, 8).startswith(original))


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0]], verbosity=2)
