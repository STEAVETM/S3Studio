"""Run with the packaged runtime and a staging directory. Temporary media only."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch


class DeleteRecording(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global library, managed_media, shared_catalog, deletion, environment, public_media, editor, catalog
        stage=Path(sys.argv[1]).resolve()
        cls.tmp=tempfile.TemporaryDirectory(dir=stage.parent)
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.home=Path(cls.tmp.name)
        cls.enterClassContext(patch.dict(os.environ,S3STUDIO2_HOME=str(cls.home/'empty')))
        sys.path.insert(0,str(stage))
        import refine
        sys.path.insert(0,str(Path(__file__).resolve().parent))
        import library, managed_media, shared_catalog, recording_delete as deletion
        import environment, public_media, editor, catalog

    def setUp(self):
        self.root=self.home/self._testMethodName
        self.root.mkdir()
        self.enterContext(patch.dict(os.environ,S3STUDIO2_HOME=str(self.root/'profile')))
        self.media=Path(environment.preferences()['sharedFolder'])/'原录像'
        self.original=self.root/'录屏.mp4'
        self.data=b'x'*65536+b'y'
        self.original.write_bytes(self.data)
        self.db=self.library('project')

    def library(self,name):
        db=library.Library(self.root/name,offline=True)
        self.addCleanup(db.db.close)
        db.project_id=name
        return db

    def import_file(self,db=None,path=None):
        db=db or self.db
        path=path or self.original
        i=db.enqueue(path)
        db.jobs.get_nowait()
        db.jobs.task_done()
        dest=db._archive(i,path,library.fingerprint(path))
        meta=db.job(i)['meta']
        meta['duration']=30
        db.update(i,status='已完成',meta=meta)
        return i,dest

    def delete(self,i,physical):
        preview=deletion.plan(self.db,i)
        self.assertEqual(preview['archive'],physical,preview)
        self.assertEqual(bool(preview['reason']),not physical)
        result=deletion.commit(self.db,i,preview['token'])
        self.assertEqual(result['archive'],physical)
        self.assertEqual(self.original.read_bytes(),self.data)
        self.assertFalse(self.db.query('SELECT * FROM files WHERE id=?',i))
        return result

    def test_owned_copy_and_selections(self):
        i,path=self.import_file()
        event=self.db.event(i,'star',3,ev='manual')
        self.db.save(event,state='keep',note='入选')
        self.db.setpref('sequence',[event])
        editor.record(self.db,'剪辑')
        public_media.run(self.db,'publishPicks',dict(ids=[event],revision=editor.revision(self.db)))
        preview=deletion.plan(self.db,i)
        self.assertEqual((preview['saved'],preview['clips']),(1,1))
        self.assertEqual(self.delete(i,True)['removed'],[i])
        self.assertFalse(path.exists())
        self.assertEqual(shared_catalog.search({})['total'],0)
        self.assertEqual(self.db.pref('sequence'),[])
        for table in ('choices','events'):
            self.assertFalse(self.db.query('SELECT * FROM '+table))
        body=json.loads(self.db.query('SELECT body FROM revisions')[0]['body'])
        self.assertEqual((body['cuts'],body['order']),([],[]))
        j,_=self.import_file()
        self.assertGreater(j,i)
        self.assertGreater(self.db.event(j,'star',1),event)

    def test_direct_import(self):
        self.media.mkdir(parents=True)
        path=self.media/'用户原件.mp4'
        path.write_bytes(b'direct')
        i,target=self.import_file(path=path)
        self.assertEqual(path,target)
        self.delete(i,False)
        self.assertEqual(path.read_bytes(),b'direct')

    def test_autoarchive_disabled(self):
        environment.write_json(environment.home()/'Preferences.json',dict(autoArchive=False))
        i,path=self.import_file()
        self.assertEqual(path,self.original)
        self.delete(i,False)

    def test_reselected_managed_original(self):
        i,path=self.import_file()
        self.assertEqual(i,self.db.enqueue(path))
        self.delete(i,False)
        self.assertEqual(path.read_bytes(),self.data)

    def test_existing_identical_file(self):
        self.media.mkdir(parents=True)
        path=self.media/self.original.name
        shutil.copy2(self.original,path)
        i,target=self.import_file()
        self.assertEqual(target,path)
        self.delete(i,False)
        self.assertEqual(path.read_bytes(),self.data)

    def test_legacy_database_has_no_ownership_evidence(self):
        i,path=self.import_file()
        with shared_catalog._open() as conn:
            conn.execute('DROP TABLE recording_copies')
        self.delete(i,False)
        self.assertEqual(path.read_bytes(),self.data)

    def test_hidden_failed_attempt_only(self):
        i,path=self.import_file()
        self.db.update(i,status='错误')
        self.db.event(i,'kill',3)
        row=self.db.job(i)
        j=self.db.write("INSERT INTO files(path,stamp,status,progress,meta,error) VALUES(?,?,'已完成',30,?,'')",
                        str(path),row['stamp'],json.dumps(row['meta']))
        self.assertEqual(deletion.plan(self.db,j)['duplicates'],1)
        self.assertEqual(self.delete(j,True)['removed'],[j,i])
        self.assertFalse(path.exists())
        self.assertEqual(self.db.jobs_list(),[])

    def test_failed_recording_with_user_annotations_stays(self):
        i,path=self.import_file()
        self.db.update(i,status='错误')
        self.db.event(i,'star',3,ev='manual')
        row=self.db.job(i)
        j=self.db.write("INSERT INTO files(path,stamp,status,progress,meta,error) VALUES(?,?,'已完成',30,?,'')",
                        str(path),row['stamp'],json.dumps(row['meta']))
        self.assertEqual(deletion.plan(self.db,j)['duplicates'],0)
        self.assertEqual(self.delete(j,False)['removed'],[j])
        self.assertTrue(path.exists())
        self.assertEqual(len(self.db.clips(i)),1)

    def test_same_content_replacement(self):
        i,path=self.import_file()
        preview=deletion.plan(self.db,i)
        other=self.root/'replacement.mp4'
        shutil.copy2(path,other)
        other.replace(path)
        with self.assertRaises(ValueError):deletion.commit(self.db,i,preview['token'])
        self.delete(i,False)
        self.assertEqual(path.read_bytes(),self.data)

    def test_full_digest_change(self):
        i,path=self.import_file()
        preview=deletion.plan(self.db,i)
        before=path.stat()
        path.write_bytes(self.data[:-1]+b'!')
        os.utime(path,ns=(before.st_atime_ns,before.st_mtime_ns))
        self.assertEqual(library.fingerprint(path),self.db.job(i)['stamp'])
        with self.assertRaises(ValueError):deletion.commit(self.db,i,preview['token'])
        self.assertEqual(path.read_bytes()[-1:],b'!')
        self.assertEqual(self.db.job(i)['status'],'已完成')

    def test_link(self):
        i,path=self.import_file()
        path.unlink()
        try:path.symlink_to(self.original)
        except OSError:os.link(self.original,path)
        self.delete(i,False)
        self.assertTrue(path.samefile(self.original))

    def test_foreign_project(self):
        i,path=self.import_file()
        _,other=self.import_file(self.library('other'))
        self.assertEqual(path,other)
        self.delete(i,False)
        self.assertEqual(path.read_bytes(),self.data)

    def test_other_library_item(self):
        i,path=self.import_file()
        item=shared_catalog.search({})['items'][0]
        clip=shared_catalog.clip(item['id'],item['revision'],'手动片段',0,5,['保留'])
        self.delete(i,False)
        self.assertEqual(shared_catalog.get(clip['id'])['tags'],['保留'])
        self.assertTrue(path.exists())

    def test_fine_reference(self):
        i,path=self.import_file()
        self.db.write('INSERT INTO assets VALUES(?,?)','asset',json.dumps(dict(path=str(path),job=i)))
        self.delete(i,False)
        self.assertTrue(path.exists())
        self.assertTrue(self.db.query('SELECT * FROM assets'))

    def test_stale_confirmation(self):
        i,path=self.import_file()
        token=deletion.plan(self.db,i)['token']
        self.db.event(i,'star',2,ev='manual')
        for bad in (token,None,'',False,'x'):
            with self.assertRaises(ValueError):deletion.commit(self.db,i,bad)
        self.assertEqual(len(self.db.clips(i)),1)
        self.assertTrue(path.exists())

    def test_concurrent_edit_and_lock(self):
        i,path=self.import_file()
        token=deletion.plan(self.db,i)['token']
        with path.open('rb'),self.assertRaises(ValueError):deletion.commit(self.db,i,token)
        original=managed_media._hash
        def edit(*args):
            self.db.event(i,'star',3,ev='manual')
            return original(*args)
        with patch.object(managed_media,'_hash',edit),self.assertRaises(ValueError):
            deletion.commit(self.db,i,token)
        self.assertTrue(path.exists())
        self.assertEqual(len(self.db.clips(i)),1)

    def test_active(self):
        i,path=self.import_file()
        self.db.archive_pending.add(i)
        with self.assertRaises(ValueError):deletion.plan(self.db,i)
        self.db.archive_pending.clear()
        self.db.update(i,status='识别中')
        with self.assertRaises(ValueError):deletion.plan(self.db,i)
        self.assertTrue(path.exists())

    def test_commit_failure_rolls_back_both_databases_and_file(self):
        i,path=self.import_file()
        token=deletion.plan(self.db,i)['token']
        real=catalog.atomic
        @contextmanager
        def failure(db):
            with real(db):
                yield
                if not db.query('SELECT * FROM files'):raise ValueError('simulated commit failure')
        with patch.object(catalog,'atomic',failure),self.assertRaisesRegex(ValueError,'simulated'):
            deletion.commit(self.db,i,token)
        self.assertEqual(self.db.job(i)['status'],'已完成')
        self.assertEqual(shared_catalog.search({})['total'],1)
        self.assertEqual(path.read_bytes(),self.data)
        self.delete(i,True)


if __name__=='__main__':
    unittest.main(argv=[sys.argv[0]],verbosity=2)
