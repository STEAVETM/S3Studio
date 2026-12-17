"""Exercise analysis entry points using only isolated settings, projects and media."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch


def wait_for(test):
    until=time.monotonic()+10
    while not test():
        if time.monotonic()>until:raise AssertionError('background task timed out')
        time.sleep(.025)


class AnalysisArchive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global app, environment, library, headless, managed_media, shared_catalog
        stage=Path(sys.argv[1]).resolve()
        scratch=Path(sys.argv[2]).resolve()
        scratch.mkdir(exist_ok=True,parents=True)
        tmp=tempfile.TemporaryDirectory(dir=scratch)
        cls.addClassCleanup(tmp.cleanup)
        cls.root=Path(tmp.name)
        cls.enterClassContext(patch.dict(os.environ,S3STUDIO2_HOME=str(cls.root/'config')))
        sys.path.insert(0,str(stage))
        import refine
        sys.path.insert(0,str(Path(__file__).resolve().parent))
        import app, environment, library, headless, managed_media, shared_catalog
        cls.movie=cls.root/'sample.mp4'
        subprocess.run([str(stage/'bin/ffmpeg.exe'),'-v','error','-nostdin','-f','lavfi','-i',
                        'testsrc2=s=320x180:r=30:d=2','-c:v','libx264','-threads','1',str(cls.movie)],check=True)

    def setUp(self):
        self.case=self.root/self._testMethodName
        self.sources=self.case/'sources'
        self.sources.mkdir(parents=True)
        self.path=self.sources/'录屏.mp4'
        shutil.copyfile(self.movie,self.path)
        self.media=self.case/'media'
        self.enterContext(patch.dict(os.environ,S3STUDIO2_HOME=str(self.case/'config')))
        self.settings()
        self.scans=[]

    def settings(self,enabled=True):
        environment.write_json(environment.home()/'Preferences.json',dict(
            workspace=str(self.case/'workspace'),sharedFolder=str(self.media),
            sharedIndex=str(self.case/'index'),autoArchive=enabled))

    def scan(self,i,path,pipe):
        self.scans.append((i,Path(path),pipe))
        return 2.

    @contextmanager
    def open_db(self,*,start=True,watch=False,folder='db'):
        db=library.Library(self.case/folder,offline=not watch)
        db.scan=self.scan
        if watch:
            db.watch=True
            db.directory=self.sources
            db.reset_watch()
        try:
            with patch.object(app,'db',db,create=True):
                if start:db.start()
                yield db
        finally:
            db.shutdown()
            db.db.close()

    def done(self,db,i):
        db.jobs.join()
        db.live_queue.join()
        db.archive_queue.join()
        job=db.job(i)
        self.assertEqual(job['status'],'已完成',job)
        return job

    def test_background_import_uses_managed_file_without_any_kills(self):
        start,release=threading.Event(),threading.Event()
        real=managed_media.archive
        def stalled(*args,**kw):
            start.set()
            if not release.wait(4):raise RuntimeError('timed out holding copy')
            return real(*args,**kw)
        with self.open_db() as db, patch.object(managed_media,'archive',stalled), \
                patch.object(app,'dialog',return_value=[self.path]):
            i=app.dispatch({'op':'import'})['job']
            try:
                self.assertTrue(start.wait(3))
                self.assertEqual(db.job(i)['meta']['archive']['status'],'copying')
                self.assertEqual(db.enqueue(self.path),i)
                db.label(dict(job=i,b=2),'gameMode','三色')
            finally:release.set()
            job=self.done(db,i)
            self.assertEqual(job['meta']['modes'],{'2':'三色'})
            self.assertEqual(job['meta']['archive']['status'],'done')
            dest=Path(job['path'])
            self.assertEqual(dest.parent,self.media/'原录像')
            self.assertEqual(dest.read_bytes(),self.path.read_bytes())
            self.assertEqual(self.scans,[(i,dest,False)])
            self.assertFalse(db.clips(i))
            self.assertEqual(db.enqueue(self.path),i)
            self.assertEqual(db.enqueue(dest),i)
            self.assertEqual(len(db.jobs_list()),1)
            item=shared_catalog.search({})['items'][0]
            self.assertEqual((item['id'],item['path'],item['clip']),
                             (job['meta']['archive']['id'],str(dest),False))

    def test_obs_live_waits_for_a_stable_closed_file(self):
        with self.open_db() as db:
            db.directory=self.sources
            db.watch=True
            link=app.Link(db)
            data=self.movie.read_bytes()
            with self.path.open('wb') as f:
                f.write(data[:8192]);f.flush()
                link.handle(dict(eventType='RecordFileChanged',eventData={'newOutputPath':str(self.path)}))
                i=db.jobs_list()[0]['id']
                wait_for(lambda:db.job(i)['status']=='等封装')
                self.assertEqual(db.job(i)['meta']['archive']['status'],'waiting')
                self.assertFalse(self.media.exists())
                f.write(data[8192:]);f.flush()
            link.handle(dict(eventType='RecordStateChanged',
                             eventData={'outputPath':str(self.path),'outputActive':False}))
            job=self.done(db,i)
            self.assertEqual(Path(job['path']).read_bytes(),data)
            self.assertEqual(self.scans,[(i,self.path,True)])
            self.assertEqual(len(db.jobs_list()),1)
            self.assertTrue(job['meta']['streamed'])

    def test_watch_folder_new_files_only(self):
        with self.open_db(watch=True) as db:
            path=self.sources/'new.mp4'
            shutil.copyfile(self.movie,path)
            wait_for(lambda:len(db.jobs_list())==1)
            job=self.done(db,db.jobs_list()[0]['id'])
            self.assertEqual(job['meta']['archive']['sourcePath'],str(path))
            self.assertEqual(Path(job['path']).parent,self.media/'原录像')
            self.assertEqual(db.enqueue(path),job['id'])

    def test_failed_copy_keeps_analysis_and_retry_does_not_rescan(self):
        with self.open_db() as db:
            with patch.object(managed_media,'archive',side_effect=ValueError('磁盘空间不足')):
                i=db.enqueue(self.path)
                job=self.done(db,i)
                self.assertEqual(job['path'],str(self.path))
                self.assertEqual(job['meta']['archive']['status'],'error')
                self.assertIn('磁盘空间不足',db.notice)
            self.media=self.case/'new-storage'
            self.settings()
            self.assertEqual(app.dispatch(dict(op='retryArchive',job=i)),dict(job=i))
            job=self.done(db,i)
            self.assertEqual(job['meta']['archive']['status'],'done')
            self.assertEqual(Path(job['path']).parent,self.media/'原录像')
            self.assertEqual(self.scans,[(i,self.path,False)])

    def test_reselect_original_recovers_a_replaced_copy_without_overwriting(self):
        with self.open_db() as db:
            i=db.enqueue(self.path)
            old=Path(self.done(db,i)['path'])
            marker=db.star(i,.5)
            old.write_bytes(b'replacement')
            self.assertEqual(db.enqueue(self.path),i)
            job=self.done(db,i)
            self.assertEqual(job['meta']['archive']['status'],'done')
            self.assertNotEqual(Path(job['path']),old)
            self.assertEqual(Path(job['path']).read_bytes(),self.movie.read_bytes())
            self.assertEqual(old.read_bytes(),b'replacement')
            self.assertEqual(db.clips(i)[0]['id'],marker)
            self.assertEqual(len(self.scans),1)

    def test_disable_reenable_and_reopen_without_repeated_copies(self):
        self.settings(False)
        with self.open_db() as db:
            i=db.enqueue(self.path)
            job=self.done(db,i)
            self.assertFalse(self.media.exists())
            self.assertEqual(job['meta']['archive']['status'],'linked')
            self.assertEqual(shared_catalog.search({})['items'][0]['path'],str(self.path))
            self.settings(True)
            app.dispatch({'op':'defaults'})
            job=self.done(db,i)
            self.assertEqual(job['meta']['archive']['status'],'done')
            self.assertEqual(shared_catalog.search({})['total'],1)
            self.settings(False)
            app.dispatch({'op':'defaults'})
        with patch.object(managed_media,'archive') as archive,self.open_db() as db:
            job=self.done(db,i)
            self.assertEqual(Path(job['path']).parent,self.media/'原录像')
            archive.assert_not_called()

    def test_old_project_backfill_preserves_markers_checks_stamps_and_ignores_other_projects(self):
        other=self.sources/'unrelated.mp4'
        other.write_bytes(self.movie.read_bytes())
        with self.open_db(start=False,folder='other') as dormant:
            dormant.enqueue(other)
        stale=self.sources/'wrong.mp4'
        stale.write_bytes(self.movie.read_bytes())
        with self.open_db(start=False) as db:
            for path in (self.path,stale):
                n=db.enqueue(path)
                db.update(n,meta=dict(duration=2,modes={'1':'鱼虎'}),status='已完成',progress=2)
            star=db.star(1,1.)
            db.save(star,note='保留标记',state='keep')
        stale.write_bytes(b'changed')
        with self.open_db() as db:
            db.archive_queue.join()
            self.assertEqual(db.job(1)['meta']['archive']['status'],'done')
            self.assertEqual(db.job(2)['meta']['archive']['status'],'error')
            self.assertEqual(db.job(2)['path'],str(stale))
            self.assertEqual(db.job(1)['meta']['modes'],{'1':'鱼虎'})
            self.assertEqual(db.clips(1)[0]['choice']['note'],'保留标记')
            self.assertEqual(shared_catalog.search({})['total'],1)
            self.assertEqual(self.scans,[])
        with self.open_db(start=False,folder='other') as dormant:
            self.assertEqual(dormant.job(1)['path'],str(other))
        with patch.object(managed_media,'archive') as archive,self.open_db() as db:
            db.archive_queue.join()
            archive.assert_not_called()

    def test_close_during_copy_resumes_only_archive_on_next_open(self):
        ready=threading.Event()
        def wait(path,*,stamp,allowed,cancel):
            ready.set()
            wait_for(cancel)
            raise ValueError('已取消原片归档')
        with patch.object(managed_media,'archive',wait),self.open_db() as db:
            i=db.enqueue(self.path)
            self.assertTrue(ready.wait(3))
        with self.open_db() as db:
            db.archive_queue.join()
            job=db.job(i)
            self.assertEqual(job['status'],'中断')
            self.assertEqual(job['meta']['archive']['status'],'done')
            self.assertEqual(self.scans,[])

    def test_headless_authority_follows_one_copy_without_granting_its_neighbours(self):
        workspace=self.case/'workspace'
        client=headless.Headless(workspace,[self.sources],False)
        self.addCleanup(client.close,eof=True)
        path=client.call('create_project',{'name':'demo'})['project']['path']
        db=client.active.db
        db.scan=self.scan
        def submit(p):
            return client.call('import_source',dict(path=str(p),target='analysis'))['job']
        with patch.object(managed_media,'archive',side_effect=ValueError(str(self.media))):
            i=submit(self.path)
            self.done(db,i)
            exposed=client.call('list_recordings',{})['items'][0]['archive']
            self.assertEqual(exposed['status'],'error')
            self.assertNotIn(str(self.media),json.dumps(exposed,ensure_ascii=False))
        self.assertEqual(submit(self.path),i)
        job=self.done(db,i)
        target=Path(job['path'])
        self.assertEqual(target.parent,self.media/'原录像')
        self.assertEqual(submit(target),i)
        sibling=target.with_name('neighbour.mp4')
        shutil.copyfile(target,sibling)
        with self.assertRaises(ValueError):submit(sibling)
        with self.assertRaises(ValueError):client.call('list_sources',{'folder':str(target.parent)})
        client.call('close_project',{})
        self.path.rename(self.sources/'moved.mp4')
        client.call('open_project',{'path':path})
        self.assertEqual(client.call('project_health',{})['total'],0)
        client.call('close_project',{})
        other=headless.Headless(workspace,[],False)
        with self.assertRaises(ValueError):other.call('open_project',{'path':path})


if __name__=='__main__':
    unittest.main(argv=[sys.argv[0]],verbosity=2)
