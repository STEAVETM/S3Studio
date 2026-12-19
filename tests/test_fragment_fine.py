"""Run with an installed or staged runtime. All files and databases are temporary."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


class FineFragments(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global catalog, fragment_fine, library, sequence
        stage = Path(sys.argv[1]).resolve()
        sys.path.insert(0, str(stage))
        import library, catalog
        # Also support a source checkout and a pre-existing runtime.
        if not (stage/'fragment_fine.pyc').exists():
            sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'src/backend'))
        import fragment_fine, sequence

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=sys.argv[2] if len(sys.argv)>2 else None)
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.enterContext(patch.dict(os.environ, S3STUDIO2_HOME=str(self.home)))
        (self.home/'Preferences.json').write_text('{"diskReserveGB":0}', encoding='utf8')
        self.db = library.Library(self.home/'project', offline=True)
        self.addCleanup(self.db.db.close)
        self.job = dict(id=1, **self.file(1, 0, 100))
        self.parts = [self.file(2, 10, 20), self.file(3, 70, 90)]
        self.media = {}

    def file(self, job, a, z):
        p = self.home/f'{job}.mp4'
        p.write_bytes(bytes([job])*65537)
        meta = dict(duration=z-a, rate='60', width=1920, height=1080, tracks=1)
        stamp = library.fingerprint(p)
        self.db.write("insert into files values(?,?,?,'已完成',1,?,'')",job,str(p),stamp,json.dumps(meta))
        return dict(a=a, z=z, job=job, path=str(p), stamp=stamp, meta=meta)

    def register(self, ident, a=0, z=100, **extra):
        m = sequence.entry(Path(self.job['path']), self.job['stamp'], self.job['meta'], 'video',
                           id=ident, job=1, a=a, z=z, **extra)
        self.media[ident] = m
        sequence.register(self.db, m)
        return m

    def save(self, *clips):
        p = dict(clips=list(clips), locked=[], muted=[], origins=[7], base='old', dirty=True)
        sequence.layout(p, self.media)
        return sequence.save(self.db, p, '测试')

    def inspect(self):
        with self.db.guard:
            return fragment_fine.inspect(self.db, self.job)

    def commit(self, info=None, parts=None):
        with catalog.atomic(self.db):
            fragment_fine.commit(self.db, self.job, json.loads(json.dumps(info or self.inspect())),
                                 self.parts if parts is None else parts)
            self.assertTrue(self.db.db.in_transaction)

    def assets(self):
        return {r['id']:json.loads(r['data']) for r in self.db.query('SELECT * FROM assets')}

    def test_undo_redo_and_multiple_timeline_ranges(self):
        m = self.register('j1')
        first = self.save(sequence.make(m, a=11.5, z=17.75, reverse=True, speed=1.25))
        second = self.save(sequence.make(m, a=74, z=79, keyframes={'gain':[dict(t=0,value=-9)]}),
                           sequence.make(m, 'A2', at=1.5, a=15, z=18))
        before = [sequence.read(self.db, i)[1] for i in (first,second)]
        self.db.setpref('fineHead',first)
        self.db.setpref('fineRedo',[second])
        self.db.sourceStats = {(m['path'],m['stamp']): (1,)}
        self.db.sourceIssues = {'j1':'旧路径', 'other':'无关'}
        revision = self.db.mediaRevision
        info = self.inspect()
        self.assertEqual(info['ranges'], [(11.5,17.75),(15,18),(74,79)])
        self.commit(info)
        self.assertEqual(set(self.assets()), {'j2','j3'})
        self.assertEqual((self.db.sourceStats,self.db.sourceIssues), ({},{'other':'无关'}))
        self.assertEqual(self.db.mediaRevision,revision+1)
        self.assertEqual(self.db.pref('fragmentRevision'),1)
        self.assertEqual((sequence.head(self.db),self.db.pref('fineRedo')), (first,[second]))
        for i,p in zip((first,second),before):
            parent, actual = sequence.read(self.db,i)
            self.assertEqual(parent, 0 if i==first else first)
            for x in p['clips']:
                part = self.parts[int(x['a']>20)]
                x.update(asset='j'+str(part['job']), a=x['a']-part['a'], z=x['z']-part['a'])
            self.assertEqual(actual,p)
            sequence.layout(actual,self.assets())
        state=sequence.view(self.db)
        for action,expected in [('redo',second),('undo',first)]:
            state=sequence.change(self.db,dict(action=action,revision=state['revision']))
            self.assertEqual(state['version'], expected)
        for asset in self.assets().values():
            self.assertEqual(sequence.check_file(asset), Path(asset['path']))

    def test_automatically_registered_and_hidden(self):
        self.register('r7-unused', 0, 100, origin=7)
        m = self.register('r8-used', 21, 39, origin=8)
        self.save(sequence.make(m, a=11, z=15), sequence.make(m, a=74, z=76))
        self.db.setpref('hiddenBin',['r7-unused','r8-used','unrelated'])
        self.assertEqual(self.inspect()['ranges'], [(11,15),(74,76)])
        self.commit()
        assets = self.assets()
        self.assertEqual(len(assets),2)
        self.assertEqual(set(self.db.pref('hiddenBin')), set(assets)|{'unrelated'})
        self.assertEqual({m['origin'] for m in assets.values()}, {8})
        self.assertEqual({(m['a'],m['z']) for m in assets.values()}, {(1,5),(4,6)})
        self.assertTrue(all(m['offline'] for m in sequence.view(self.db)['assets']))

    def test_unused_whole_and_explicit_shared_import(self):
        self.register('j1')
        m=self.register('shared',12,16,tags=['收藏'],sharedId='pick-1')
        m.pop('job')
        self.db.write("UPDATE assets SET data=? WHERE id='shared'", json.dumps(m))
        self.assertEqual(self.inspect()['ranges'],[(12,16)])
        self.commit()
        assets=self.assets()
        self.assertEqual({k for k in assets if k.startswith('j')},{'j2','j3'})
        shared,=[m for m in assets.values() if m.get('sharedId')]
        self.assertEqual((shared['a'],shared['z'],shared['tags']), (2,6,['收藏']))
        self.assertEqual((assets['j2']['z'],assets['j3']['z']), (10,20))

    def test_stale_history_or_missing_coverage_rolls_back(self):
        m=self.register('j1')
        self.save(sequence.make(m, a=10, z=20))
        old=self.inspect()
        self.save(sequence.make(m, a=19, z=72))
        before=self.assets(),self.db.query('SELECT * FROM sequences')
        with self.assertRaisesRegex(ValueError,'已变化'):
            self.commit(old)
        with self.assertRaisesRegex(ValueError,'完整覆盖'):
            self.commit()
        self.assertEqual((self.assets(),self.db.query('SELECT * FROM sequences')), before)
        with self.assertRaisesRegex(ValueError,'事务'):
            fragment_fine.commit(self.db,self.job,old,self.parts)

    def test_outer_rollback_and_corrupt_version(self):
        m=self.register('j1')
        version=self.save(sequence.make(m, a=15, z=18))
        old=self.inspect()
        with self.assertRaisesRegex(RuntimeError,'取消'):
            with catalog.atomic(self.db):
                fragment_fine.commit(self.db,self.job,old,self.parts)
                raise RuntimeError('取消')
        self.assertEqual(self.inspect(),old)
        self.assertIsNone(self.db.pref('fragmentRevision'))
        self.db.write('UPDATE sequences SET body=? WHERE id=?', b'broken',version)
        with self.assertRaisesRegex(ValueError,'历史版本损坏'):
            self.inspect()

    def test_wrong_fingerprint(self):
        m=self.register('j1')
        self.db.write('UPDATE assets SET data=?', json.dumps(dict(m,stamp='changed')))
        with self.assertRaisesRegex(ValueError,'指纹'):
            self.inspect()

    def test_archive_backfill_keeps_independent_imports_separate(self):
        m = self.register('j1')
        self.save(sequence.make(m,a=12,z=15))
        original = self.home/'before-archive.mp4'
        original.write_bytes(Path(m['path']).read_bytes())
        stamp = library.fingerprint(original)
        self.job['meta']['archive'] = dict(sourcePath=str(original),sourceStamp=stamp)
        m.update(path=str(original),stamp=stamp)
        self.db.write('UPDATE assets SET data=?',json.dumps(m))
        independent = dict(m,id='local')
        independent.pop('job')
        self.db.write('INSERT INTO assets VALUES(?,?)','local',json.dumps(independent))
        self.assertEqual(self.inspect()['ranges'],[(12,15)])
        self.commit()
        self.assertEqual(self.assets()['local'], independent)
        self.assertEqual(set(self.assets()), {'local','j2'})

    def test_no_audio_loss_or_dangling_reference(self):
        m=self.register('j1')
        self.save(sequence.make(m,'A2',a=10,z=14))
        self.parts[0]['meta']['tracks']=0
        with self.assertRaisesRegex(ValueError,'音轨'):
            self.commit()
        self.db.write('DELETE FROM assets')
        with self.assertRaisesRegex(ValueError,'缺少素材登记'):
            self.inspect()

    def test_two_jobs_in_one_transaction_and_stale_editor(self):
        first = self.register('j1')
        other = dict(id=4, **self.file(4,0,100))
        second = sequence.entry(Path(other['path']),other['stamp'],other['meta'],'video',id='j4',job=4)
        self.media['j4'] = second
        sequence.register(self.db,second)
        version = self.save(sequence.make(first,a=11,z=16),sequence.make(second,a=57,z=60))
        old = sequence.view(self.db)['revision']
        target = self.file(5,55,65)
        with catalog.atomic(self.db):
            left, right = self.inspect(), fragment_fine.inspect(self.db,other)
            fragment_fine.commit(self.db,self.job,left,self.parts)
            fragment_fine.commit(self.db,other,right,[target])
        p = sequence.read(self.db,version)[1]
        self.assertEqual([(x['asset'],x['a'],x['z']) for x in p['clips']], [('j2',1,6),('j5',2,5)])
        self.assertEqual(self.db.pref('fragmentRevision'),2)
        self.assertNotEqual(sequence.view(self.db)['revision'],old)
        with self.assertRaisesRegex(ValueError,'版本已变化'):
            sequence.change(self.db,dict(action='edit',revision=old,ops=[]))

    def test_decoded_video_frames_match_after_remux(self):
        import fragment_media, refine
        path = self.home/'test.mp4'
        subprocess.run([str(library.FF),'-nostdin','-v','error','-f','lavfi','-i',
                        'testsrc2=size=160x90:rate=30:duration=6','-c:v','libx264',
                        '-g','30','-bf','0','-sc_threshold','0','-n',str(path)],check=True,
                       creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        self.job.update(path=str(path),stamp=library.fingerprint(path),meta=refine.describe(path))
        self.db.update(1,path=self.job['path'],stamp=self.job['stamp'],meta=self.job['meta'])
        m=self.register('j1',0,6)
        version=self.save(sequence.make(m,a=.4,z=1.5),sequence.make(m,a=4.1,z=5.3,reverse=True))
        info=self.inspect()
        parts=fragment_media.plan(path,info['ranges'],6)
        self.assertEqual(len(parts),2)
        for number,part in enumerate(parts,2):
            output=self.home/f'remux-{number}.mp4'
            meta=fragment_media.write(path,part,output,library.FF)
            part.update(job=number,path=str(output),stamp=library.fingerprint(output),meta=meta)
            self.db.update(number,path=part['path'],stamp=part['stamp'],meta=meta)
        def pixels(source, clip):
            with refine.av.open(str(source)) as c:
                return [f.to_ndarray(format='rgb24').tobytes() for f in c.decode(video=0)
                        if clip['a']-1e-6 <= float(f.pts*f.time_base) < clip['z']-1e-6]
        before=[pixels(path,x) for x in sequence.read(self.db,version)[1]['clips']]
        self.commit(info,parts)
        after=[pixels(sequence.check_file(self.assets()[x['asset']]),x)
               for x in sequence.read(self.db,version)[1]['clips']]
        self.assertEqual([len(v) for v in before],[33,36])
        self.assertTrue(after==before)


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0]],verbosity=2)
