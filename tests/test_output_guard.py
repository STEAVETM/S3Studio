"""Exercise the actual 6-way MP4 encoder and disk cutoff with isolated local files.

Run using the packaged Python, passing the stage directory as argument 1.
"""
from fractions import Fraction
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch


class Delivery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global av, cv2, np, delivery, production, media_export, managed_media, reverse_media
        global library, sequence, disk_guard, cover
        stage = Path(sys.argv[1]).resolve()
        cls.root = Path(cls.enterClassContext(tempfile.TemporaryDirectory())).resolve()
        cls.enterClassContext(patch.dict(os.environ, S3STUDIO2_HOME=str(cls.root/'config')))
        sys.path.insert(0, str(stage))
        from refine import av, cv2, np
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'src'/'backend'))
        import delivery, production, media_export, managed_media, reverse_media
        import library, sequence, disk_guard, cover
        cls.image = cls.root/'input.png'
        cls.image.write_bytes(cv2.imencode('.png', np.full((90,160,3), 45, np.uint8))[1].tobytes())
        asset = sequence.probe(cls.image)
        cls.snap = dict(clips=[sequence.make(asset, 'V1', z=.2)], assets=[asset], muted=[],
                        seconds=.2, version=1, revision='fixture')
        cls.png = cv2.imencode('.png', np.full((1080,1920,3), (0,0,255), np.uint8))[1].tobytes()

    def setUp(self):
        self.home = self.root/self._testMethodName
        self.db = library.Library(self.home, offline=True)
        self.addCleanup(self.db.db.close)
        self.enterContext(patch.object(sequence, 'view', return_value=self.snap))
        self.enterContext(patch.object(cover, 'snapshot', return_value=(None, self.png)))

    def start(self, **args):
        delivery.start(self.db, dict(timeline='fine', mask='off', revision='fixture', **args))
        self.db.renderWorker.join(60)
        return delivery.status(self.db)

    def test_profiles(self):
        for height, width in ((480,854), (720,1280), (1080,1920)):
            for fps in (30,60):
                with self.subTest(height=height, fps=fps):
                    result = self.start(resolution=height, fps=fps)
                    self.assertEqual(result['status'], 'done', result)
                    meta = json.loads((Path(result['folder'])/'工程快照.json').read_text('utf8'))
                    self.assertEqual((meta['resolution'],meta['fps']), (height,fps))
                    self.assertEqual(Path(result['cover']).read_bytes(), self.png)
                    with av.open(result['output']) as movie:
                        video, audio = movie.streams.video[0], movie.streams.audio[0]
                        self.assertEqual((video.cctx.width,video.cctx.height), (width,height))
                        self.assertEqual((video.average_rate,video.frames), (fps,fps//5))
                        for stream in (video,audio):
                            self.assertEqual(stream.duration*stream.time_base, Fraction(1,5))
                        first = next(movie.decode(video)).to_ndarray(format='rgb24')
                        self.assertGreater(first[100,100,0],220)
        for bad in (dict(resolution=1080), dict(resolution=360, fps=30),
                    dict(resolution=480,fps=29.97), dict(resolution=720,fps='30')):
            with self.assertRaises(ValueError):
                self.start(**bad)

    def test_desktop_save_as(self):
        import movie_output, exporter, toolkit
        from datetime import datetime
        options=dict(timeline='fine',revision='fixture',mask='off',resolution=720,fps=60)
        now=datetime(2026,12,18,0,44,28)
        proposed=movie_output.suggest(self.db,'测试项目',options,now)
        self.assertEqual(proposed,self.home.parent/'测试项目_20261218-004428_720p60.mp4')
        for h in (480,720,1080):
            for fps in (30,60):
                toolkit.validate('render_video',dict(options,resolution=h,fps=fps))
        with self.assertRaises(ValueError):
            toolkit.validate('render_video',dict(options,fps=50))
        self.assertEqual(delivery.choose_output(self.db,options,'测试项目',lambda p:''),dict(dismissed=True))
        self.assertFalse((self.home/'导出').exists())
        folder=self.root/'单独保存'
        folder.mkdir()
        out=folder/'自选 名字.mp4'
        out.write_bytes(b'old movie')
        png=folder/'自选 名字-封面.png'
        png.write_bytes(b'old image')
        def export():
            delivery.choose_output(self.db,options,'测试项目',lambda p:str(out))
            self.db.renderWorker.join(30)
            return delivery.status(self.db)
        with patch.object(production,'run',side_effect=ValueError('failure')):
            self.assertEqual(export()['status'],'error')
        self.assertEqual(out.read_bytes(),b'old movie')
        self.assertEqual(movie_output.suggest(self.db,'测试项目',options,now),proposed)
        result=export()
        self.assertEqual(result['status'],'done',result)
        self.assertGreater(out.stat().st_size,1000)
        self.assertEqual(Path(result['output']),out)
        self.assertEqual(png.read_bytes(),b'old image')
        self.assertEqual(Path(result['cover']).read_bytes(),self.png)
        self.assertTrue((Path(result['archive'])/'工程快照.json').exists())
        self.assertEqual(sorted(p.suffix for p in folder.iterdir()),['.mp4','.png','.png'])
        self.assertEqual(exporter.latest_folder(self.db,True),folder)
        self.assertEqual(movie_output.suggest(self.db,'测试项目',options,now).parent,folder)
        out.unlink()
        self.assertEqual(movie_output.suggest(self.db,'测试项目',options,now).parent,folder)
        self.assertEqual(exporter.latest_folder(self.db,True),self.home/'导出')
        legacy=self.home/'导出'/'20261218-004428-sample-36904c55aa85'
        legacy.mkdir()
        (legacy/'成片.mp4').write_bytes(b'complete')
        pending=self.home/'导出'/'20261218-005028-480p30-cancelled'
        pending.mkdir()
        (pending/'unfinished.part.mp4').write_bytes(b'incomplete')
        self.assertEqual(exporter.latest_folder(self.db),legacy)
        self.assertEqual(exporter.latest_folder(self.db,True),legacy)

    def test_save_destination_races_and_protection(self):
        import movie_output
        folder=self.root/'target'
        folder.mkdir()
        video=folder/'existing.mp4'
        chosen=movie_output.selection(self.db,video)
        video.write_bytes(b'new file')
        with self.assertRaises(ValueError):movie_output.recheck(self.db,chosen)
        existing=movie_output.selection(self.db,video)
        video.write_bytes(b'unrelated file modified during the encode')
        with self.assertRaises(ValueError):movie_output.recheck(self.db,existing)
        self.db.write('INSERT INTO assets VALUES(?,?)','protected',json.dumps(dict(path=str(video))))
        with self.assertRaisesRegex(ValueError,'原始素材'):movie_output.selection(self.db,video)
        with self.assertRaises(ValueError):movie_output.selection(self.db,folder/'wrong.mov')
        with self.assertRaises(ValueError):movie_output.selection(self.db,self.home/'blocked.mp4')

    def export_to(self, path):
        options = dict(timeline='fine', revision='fixture', mask='off', resolution=480, fps=30)
        return delivery.choose_output(self.db, options, '测试项目', lambda _:str(path))

    @unittest.skipUnless(os.name == 'nt', 'Windows sharing modes')
    def test_busy_before_render(self):
        target = self.root/'播放中的视频.mp4'
        target.write_bytes(b'original')
        with target.open('rb'), patch.object(production, 'run') as render:
            with self.assertRaisesRegex(ValueError, '占用'):
                self.export_to(target)
            render.assert_not_called()
        self.assertIsNone(delivery.status(self.db))
        self.assertFalse((self.home/'导出').exists())
        self.assertEqual(target.read_bytes(), b'original')

    @unittest.skipUnless(os.name == 'nt', 'Windows sharing modes')
    def test_lock_until_cancel(self):
        # Pause real worker threads at the encoder boundary. A separate process
        # must be unable to play, modify, rename or delete either destination.
        probe = """
import sys
from pathlib import Path
p = Path(sys.argv[1])
for op in (p.read_bytes, lambda:p.open('ab'), lambda:p.rename(p.with_suffix('.bak')), p.unlink):
    try: op()
    except PermissionError: continue
    raise SystemExit('unexpected access: ' + str(op))
"""
        target = self.root/'剪辑 🎬.mp4'
        for existing in (False, True):
            if existing:
                target.write_bytes(b'old')
            started, resume = threading.Event(), threading.Event()
            def encoder(*args):
                started.set()
                resume.wait(15)
                args[5](.5, 'test')
                raise AssertionError('missed cancellation')
            with patch.object(production, 'run', encoder):
                job = self.export_to(target)
                try:
                    self.assertEqual(target.stat().st_size, 3 if existing else 0)
                    self.assertTrue(started.wait(5))
                    subprocess.run([sys.executable, '-I', '-B', '-c', probe, str(target)],
                                   check=True, timeout=5, creationflags=subprocess.CREATE_NO_WINDOW)
                finally:
                    delivery.cancel(self.db, job['id'])
                    resume.set()
                    self.db.renderWorker.join(10)
            self.assertEqual(delivery.status(self.db)['status'], 'cancelled')
            self.assertFalse(Path(job['archive']).exists())
            if existing:
                self.assertEqual(target.read_bytes(), b'old')
            else:
                self.assertFalse(target.exists())

    def test_startup_failure_and_retry(self):
        target = self.root/'未启动 🎬.mp4'
        with patch.object(threading.Thread, 'start', side_effect=RuntimeError('worker')):
            with self.assertRaisesRegex(RuntimeError, 'worker'):
                self.export_to(target)
        self.assertIsNone(delivery.status(self.db))
        self.assertFalse(target.exists())
        self.export_to(target)
        self.db.renderWorker.join(30)
        result = delivery.status(self.db)
        self.assertEqual(result['status'], 'done', result)
        self.assertGreater(target.stat().st_size, 1000)
        target.unlink()

    @unittest.skipUnless(os.name == 'nt', 'Windows sharing modes')
    def test_publish_with_readers_blocked_and_legacy_fallback(self):
        import ctypes
        import output_lock
        import project
        native_set = output_lock._set
        target = self.root/'替换 🎬.mp4'
        source = self.root/'staged.mp4'
        for legacy in (False, True):
            for existing in (False, True):
                if existing:
                    target.write_bytes(b'original')
                source.write_bytes(b'verified')
                def on_commit(handle, kind, data, length):
                    if kind == output_lock._FILE_RENAME_INFO_EX:
                        with self.assertRaises(PermissionError):
                            target.read_bytes()
                        if legacy:
                            ctypes.set_last_error(50)  # ERROR_NOT_SUPPORTED
                            return 0
                    return native_set(handle, kind, data, length)
                with patch.object(output_lock, '_set', on_commit):
                    with output_lock.OutputLock(target, project._file_mark(target)) as output:
                        output.publish(source)
                self.assertFalse(source.exists())
                self.assertEqual(target.read_bytes(), b'verified')
                target.unlink()

    def test_failed_publish_preserves_files(self):
        import output_lock
        target = self.root/'交付失败.mp4'
        publish = output_lock.OutputLock.publish
        def fail_selected(output, source):
            if output.path == target:
                raise OSError('publish failed')
            return publish(output, source)
        for existing in (False, True):
            if existing:
                target.write_bytes(b'original')
            with patch.object(output_lock.OutputLock, 'publish', fail_selected):
                job = self.export_to(target)
                self.db.renderWorker.join(30)
            result = delivery.status(self.db)
            self.assertEqual((result['status'], result['message']), ('error', 'publish failed'))
            self.assertFalse(Path(job['archive']).exists())
            self.assertFalse(target.with_name('交付失败-封面.png').exists())
            if existing:
                self.assertEqual(target.read_bytes(), b'original')
            else:
                self.assertFalse(target.exists())

    def test_project_reserve(self):
        import editor, project
        from io import BytesIO
        self.db.setpref('example','before')
        target=self.root/'not-created'/'new.s3proj'
        with patch.object(disk_guard,'check',side_effect=disk_guard.DiskSpaceError('low')):
            with self.assertRaises(disk_guard.DiskSpaceError):project.Project(target,create=True)
            self.assertFalse(target.parent.exists())
            with self.assertRaises(disk_guard.DiskSpaceError):self.db.setpref('example','after')
            self.assertEqual(self.db.pref('example'),'before')
            with self.assertRaises(disk_guard.DiskSpaceError):editor.receive(self.db,BytesIO(b'123'),3,'song.wav')
            self.assertFalse((self.home/'音乐').exists())
        self.db.setpref('example','after')
        self.assertEqual(self.db.pref('example'),'after')

    def test_export_cutoff(self):
        with patch.object(disk_guard, 'check', side_effect=disk_guard.DiskSpaceError('low')):
            with self.assertRaises(disk_guard.DiskSpaceError):
                self.start(resolution=480, fps=30)
        self.assertFalse((self.home/'导出').exists())
        packets = []
        def cutoff(path, required=0):
            if str(path).endswith('.part.mp4') and required:
                packets.append(required)
                if len(packets)==5:
                    raise disk_guard.DiskSpaceError('full during encoding')
        with patch.object(disk_guard, 'check', side_effect=cutoff):
            result = self.start(resolution=480, fps=60)
        self.assertEqual((result['status'], result['message']), ('error','full during encoding'))
        self.assertFalse(Path(result['folder']).exists())
        self.assertTrue(self.image.exists())

    def test_external_encoder_cutoff(self):
        # No progress events: free space must still be monitored and the process reaped.
        part = self.home/'encoder.tmp'
        command = [sys.executable, '-I', '-B', '-c',
                   'import sys,time; f=open(sys.argv[1],"xb"); f.write(b"data"); f.flush(); time.sleep(5)',
                   str(part)]
        def cutoff(path, required=0):
            if Path(path).exists():
                raise disk_guard.DiskSpaceError('encoder stopped')
        with patch.object(disk_guard, 'check', side_effect=cutoff):
            with self.assertRaisesRegex(disk_guard.DiskSpaceError, 'encoder stopped'):
                media_export._execute(command, 1, threading.Event(), lambda x:None)
        part.unlink()

    def test_copy_cutoff(self):
        source = self.home/'record.mp4'
        data = b'x'*(5*1024*1024)
        source.write_bytes(data)
        target = self.home/'out'
        target.mkdir()
        def cutoff(path, required=0):
            if required and Path(path).is_file() and Path(path).stat().st_size:
                raise disk_guard.DiskSpaceError('stopped')
        with patch.object(disk_guard, 'check', side_effect=cutoff):
            with self.assertRaisesRegex(disk_guard.DiskSpaceError, 'stopped'):
                managed_media.archive(source)
            self.assertFalse(list(self.root.rglob('*.part')))
            wav = self.home/'track.wav'
            wav.write_bytes(data)
            item = dict(path=str(wav), kind='audio', stamp=library.fingerprint(wav))
            with self.assertRaisesRegex(disk_guard.DiskSpaceError, 'stopped'):
                media_export.write(item, target/'track.wav', 'source', 'source', threading.Event(), lambda x:None)
            blocks = (np.zeros((2,4096), np.float32) for _ in range(4))
            with patch.object(reverse_media, '_reverse_source', return_value=blocks):
                with self.assertRaisesRegex(disk_guard.DiskSpaceError, 'stopped'):
                    reverse_media._encode(target/'reverse.wav', dict(hasAudio=True,kind='audio'), 0,1, threading.Event())
        self.assertEqual(source.read_bytes(),data)
        self.assertEqual(wav.read_bytes(),data)
        self.assertEqual(list(target.iterdir()),[])


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0]],verbosity=2)
