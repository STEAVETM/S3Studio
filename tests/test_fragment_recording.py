"""End-to-end fragmentation of disposable, automatically archived recordings."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

stage = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(stage))
import library, catalog, editor, environment, public_media, shared_catalog as shared
import fragment_recording as fragment
import recording_delete, sequence


def digest(path):
    with path.open('rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest()


class FragmentTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory(dir=stage.parent)
        cls.addClassCleanup(scratch.cleanup)
        cls.root = Path(scratch.name)
        cls.media = cls.root/'synthetic.mp4'
        subprocess.run([library.FF, '-v','error','-nostdin','-f','lavfi','-i','testsrc2=s=320x180:r=30:d=32',
                        '-f','lavfi','-i','sine=frequency=340:duration=32','-c:v','libx264','-preset','veryfast',
                        '-g','30','-sc_threshold','0','-threads','3','-c:a','aac',cls.media],check=True)
        cls.digest = digest(cls.media)

    def setUp(self):
        self.home = self.root/self._testMethodName
        self.home.mkdir()
        self.enterContext(patch.dict(os.environ, S3STUDIO2_HOME=str(self.home/'profile')))
        environment.write_json(environment.home()/'Preferences.json',dict(diskReserveGB=0))
        self.db = db = library.Library(self.home/'db', offline=True)
        self.addCleanup(db.db.close)
        db.project_id = 'temporary'
        self.i = i = db.enqueue(self.media)
        db.jobs.get_nowait()
        db.jobs.task_done()
        self.archive = db._archive(i, self.media, library.fingerprint(self.media))
        meta = db.job(i)['meta']
        meta.update(library.describe(self.archive))
        self.source = meta['archive']['id']
        db.update(i, status='已完成', meta=meta, progress=32)
        self.events = []
        for t, a, z, state in [(3,2.2,4.7,'keep'), (6,4.6,7.1,'keep'), (12,11,13,'skip'), (23,22,24,'')]:
            e = db.star(i, t)
            db.save(e, a=a, z=z, state=state, note=str(t))
            self.events.append(e)
        db.setpref('sequence', self.events[1::-1])
        editor.record(db,'before')

    def commit(self, scope):
        plan = fragment.plan(self.db, self.i, scope)
        self.assertGreater(plan['savedBytes'], 0)
        result = fragment.commit(self.db,self.i,scope,plan['token'])
        self.assertFalse(self.archive.exists())
        self.assertEqual(digest(self.media), self.digest)
        self.assertEqual(result['parts'],plan['parts'])
        self.assertGreater(result['savedBytes'],0)
        self.assertEqual(self.media.stat().st_size-result['savedBytes'],
                         sum(Path(self.db.job(i)['path']).stat().st_size for i in result['jobs']))
        self.assertFalse(fragment.progress(self.db,self.i)['active'])
        self.assertFalse(self.db.query('select * from files where id=?',self.i))
        with self.assertRaises(ValueError):shared.get(self.source)
        for i in result['jobs']:
            job = self.db.job(i)
            item = shared.get(job['meta']['archive']['id'])
            self.assertEqual(job['path'],item['path'])
            self.assertEqual(job['meta']['tracks'],1)
        self.assertFalse(self.db.query('PRAGMA foreign_key_check'))
        with shared._open() as c:self.assertFalse(c.execute('PRAGMA foreign_key_check').fetchall())
        return result['jobs']

    def test_names_survive_parts(self):
        db=self.db
        original=db.jobs_list()[0]['name']
        db.rename_recording(self.i,'对局',original)
        source=shared.get(self.source)
        shared.rename(self.source,source['revision'],'存档')
        p=sequence.change(db,dict(action='open'))
        m=p['assets'][0]
        sequence.change(db,dict(action='binRename',revision=p['revision'],asset=m['id'],
                                previous=m['name'],name='镜头'))
        ids=self.commit('keep')
        self.assertEqual(db.jobs_list()[0]['name'],'对局 · 分片 001')
        self.assertEqual(shared.get(db.job(ids[0])['meta']['archive']['id'])['name'],'存档 · 分片 001')
        self.assertIn('镜头',{a['name'] for a in sequence.view(db)['assets']})

    def test_filters_overlap_and_confirm(self):
        db = self.db
        plans = [fragment.plan(db,self.i,s) for s in ('keep','exceptSkipped','all')]
        self.assertEqual([(p['clips'],p['parts']) for p in plans],[(2,1),(3,2),(4,3)])
        for token in (None,plans[0]['token']):
            with self.assertRaises(ValueError):fragment.commit(db,self.i,'all',token)
        db.save(self.events[1],state='skip')
        with self.assertRaises(ValueError):fragment.commit(db,self.i,'keep',plans[0]['token'])
        self.assertEqual(digest(self.archive),self.digest)
        db.save(self.events[1],state='keep')
        jobs=self.commit('exceptSkipped')
        self.assertEqual([x['id'] for x in catalog.contents(db)[2]],self.events[1::-1])
        self.assertEqual([x['id'] for j in jobs for x in db.clips(j)],self.events[:2]+self.events[3:])
        self.assertAlmostEqual(db.clips(jobs[0])[0]['a'],.2)
        self.assertEqual(db.clips(jobs[0])[0]['choice']['note'],'3')
        editor.restore(db,1)
        self.assertEqual([x['id'] for x in catalog.contents(db)[2]],self.events[1::-1])
        self.assertTrue(recording_delete.plan(db,jobs[0])['archive'])
        self.assertNotIn(db.enqueue(self.media),jobs)

    def test_saved_and_fine(self):
        db = self.db
        picks = lambda: public_media.save_picks(db,dict(ids=self.events[:2],revision=editor.revision(db)),None,False)
        ids = [r['id'] for r in picks()['items']]
        item = shared.get(self.source)
        sub = shared.clip(item['id'],item['revision'],'单独保留',25,27,['评选'])
        sequence.import_recording(db,self.i)
        preview=fragment.plan(db,self.i,'keep')
        self.assertEqual(preview['saved'],1)
        self.assertEqual(preview['parts'],2)
        jobs=self.commit('keep')
        self.assertEqual(len(db.query('SELECT id FROM assets')),2)
        self.assertEqual(shared.get(sub['id'])['tags'],['评选'])
        # The earlier interval is second in the user-defined sequence.
        self.assertAlmostEqual(shared.get(ids[1])['a'],.2)
        self.assertAlmostEqual(shared.get(ids[1])['selection']['events'][0]['t'],1.)
        self.assertEqual([r['id'] for r in picks()['items']],ids)
        shared.scan(self.archive.parent.parent)
        self.assertEqual(shared.get(ids[0])['path'],db.job(jobs[0])['path'])

    def test_rollback(self):
        db=self.db
        original=fragment.fragment_media.write
        n=0
        def write(*args):
            nonlocal n
            n+=1
            if n==2:raise OSError('injected write failure')
            return original(*args)
        for where,how in ((fragment.fragment_media,dict(write=write)),
                          (fragment,dict(_move_project=unittest.mock.Mock(side_effect=ValueError('rollback'))))):
            plan=fragment.plan(db,self.i)
            with patch.multiple(where,**how), self.assertRaises((ValueError,OSError)):
                fragment.commit(db,self.i,'all',plan['token'])
            self.assertEqual(list(self.archive.parent.iterdir()),[self.archive])
            self.assertEqual(shared.get(self.source)['path'],str(self.archive))
            self.assertEqual(digest(self.archive),self.digest)
            self.assertEqual(len(db.clips(self.i)),4)
            self.assertFalse(db.db.in_transaction)
            self.assertFalse(fragment.progress(db,self.i)['active'])

    def test_no_savings_no_authorization(self):
        db = self.db
        for e in self.events:
            db.save(e,a=0,z=32)
        preview=fragment.plan(db,self.i)
        self.assertEqual((preview['parts'],preview['savedBytes'],preview['token']),(1,0,''))
        with self.assertRaises(ValueError):fragment.commit(db,self.i,'all','0'*64)
        self.assertTrue(self.archive.exists())
        for e in self.events:db.save(e,state='skip')
        with self.assertRaises(ValueError):fragment.plan(db,self.i,'exceptSkipped')
        self.assertEqual(digest(self.archive),self.digest)

    def test_change_during_write(self):
        db=self.db
        preview=fragment.plan(db,self.i,'keep')
        write=fragment.fragment_media.write
        def change(*args):
            result=write(*args)
            db.save(self.events[0],state='skip')
            return result
        with patch.object(fragment.fragment_media,'write',side_effect=change), self.assertRaises(ValueError):
            fragment.commit(db,self.i,'keep',preview['token'])
        self.assertEqual(digest(self.archive),self.digest)
        self.assertEqual(list(self.archive.parent.iterdir()),[self.archive])
        self.assertEqual(db.clips(self.i)[0]['choice']['state'],'skip')

    def test_protection(self):
        db=self.db
        plan=fragment.plan(db,self.i)
        second=library.Library(self.home/'other',offline=True)
        self.addCleanup(second.db.close)
        j=second.enqueue(self.media)
        self.assertEqual(second._archive(j,self.media,library.fingerprint(self.media)),self.archive)
        with self.assertRaises(ValueError):fragment.commit(db,self.i,'all',plan['token'])
        self.assertEqual(digest(self.archive),self.digest)
        self.assertEqual(digest(self.media),self.digest)

if __name__=='__main__':unittest.main(argv=[sys.argv[0]],verbosity=2)
