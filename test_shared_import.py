"""Run with the staged Python and the stage directory as the first argument."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import wave
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from pathlib import Path
from unittest.mock import patch


def pick(item):
    return {k: item[k] for k in ('id', 'revision')}


class SharedImports(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Use the payload's native libraries, then prefer sources next to this test.
        global library, sequence, shared_catalog, shared_import
        stage = Path(sys.argv[1]).resolve()
        scratch = stage.parent / 'shared-import'
        scratch.mkdir(exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=scratch)
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.enterClassContext(patch.dict(os.environ, S3STUDIO2_HOME=str(cls.root / 'config')))
        sys.path.insert(0, str(stage))
        from refine import cv2, np
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import library, sequence, shared_catalog, shared_import

        cls.template = cls.root / 'synthetic'
        cls.template.mkdir()
        subprocess.run([str(stage/'bin/ffmpeg.exe'), '-nostdin', '-v', 'error',
                        '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=30:d=2',
                        '-f', 'lavfi', '-i', 'sine=duration=2',
                        '-c:v', 'libx264', '-preset', 'ultrafast', '-threads', '1',
                        '-c:a', 'aac', str(cls.template / '原片.mp4')], check=True)
        (cls.template/'照片.png').write_bytes(cv2.imencode('.png', np.zeros((20, 30, 3), 'uint8'))[1].tobytes())
        with wave.open(str(cls.template/'声音.wav'), 'wb') as wav:
            wav.setparams((1, 2, 8000, 0, 'NONE', ''))
            wav.writeframes(bytes(16000))

    def setUp(self):
        self.case = self.root / self._testMethodName
        self.enterContext(patch.dict(os.environ, S3STUDIO2_HOME=str(self.case / 'config')))
        self.media = self.case / '素材库目录'
        shutil.copytree(self.template, self.media)
        self.path = self.media / '原片.mp4'
        self.allowed = [self.media]
        shared_catalog.scan(self.media)
        items = shared_catalog.search({}, self.allowed)['items']
        by_kind = {m['kind']: m for m in items}
        self.full, self.image, self.audio = (by_kind[k] for k in ('video', 'image', 'audio'))
        self.clip = shared_catalog.clip(self.full['id'], self.full['revision'], name='精彩片段', a=.25, z=1.75,
                                        tags=['反击', '守点'], allowed=self.allowed)
        self.db = self.project('甲')

    def project(self, name):
        db = library.Library(self.case / name, session=dict(agents=True, shared=True), offline=True)
        self.addCleanup(db.db.close)
        db.project_id = name
        db.autopilot = True
        return db

    def state(self):
        db = self.db
        return db.generation, db.mediaRevision, db.query('select * from assets'), sequence.view(db)

    def test_mixed_batch_metadata_bounds_and_retry(self):
        stamp = library.fingerprint(self.path)
        before = sequence.view(self.db)
        details = shared_import.inspect(self.clip)
        self.assertEqual((details['a'], details['z'], details['duration']), (.25, 1.75, 2))
        self.assertEqual((details['width'], details['height'], Fraction(details['rate']), details['hasAudio']),
                         (320, 180, 30, True))
        self.assertIsNone(shared_import.inspect(self.full)['z'])
        items = list(map(pick, (self.clip, self.full, self.audio, self.image, self.clip)))
        original = sequence.probe
        def unlocked(*args, **kwargs):
            self.assertFalse(self.db.guard._is_owned())
            return original(*args, **kwargs)
        with patch.object(sequence, 'probe', side_effect=unlocked) as probe:
            output = shared_import.add(self.db, items, self.allowed, agent=True)
            self.assertEqual(probe.call_count, 3)
        self.assertEqual((output['added'], output['skipped'], output['mediaRevision']), (4, 1, 1))
        clip, full, audio, image = output['assets']
        for m in output['assets']:
            self.assertFalse({'path', 'stamp', 'sharedId', 'sharedRevision', 'source'} & m.keys())
            self.assertEqual(m['folder'], '素材库')
        self.assertEqual(clip['tags'], ['反击', '守点'])
        self.assertEqual(clip['name'], '精彩片段')
        self.assertEqual((clip['a'], clip['z'], clip['duration']), (.25, 1.75, 2))
        self.assertEqual((full['a'], full['z'], audio['z'], image['z']), (0, 2, 1, 4))
        self.assertEqual(sequence.asset_path(self.db, clip['id']), self.path)
        after = sequence.view(self.db)
        self.assertEqual(after['clips'], [])
        self.assertEqual(after['revision'], before['revision'])
        saved = self.state()
        retry = shared_import.add(self.db, items)
        self.assertEqual((retry['added'], retry['skipped'], retry['assets']), (0, 5, output['assets']))
        self.assertEqual(self.state(), saved)
        self.assertEqual(library.fingerprint(self.path), stamp)
        edited = sequence.change(self.db, dict(action='edit', revision=after['revision'],
                                  ops=[dict(op='add', track='V1', asset=clip['id'])]))
        self.assertEqual((edited['clips'][0]['a'], edited['clips'][0]['z'], edited['seconds']), (.25, 1.75, 1.5))

    def test_project_snapshot_independent_of_labels_and_reopen(self):
        old = shared_import.add(self.db, [pick(self.clip)])['assets'][0]
        old['tags'].clear()
        changed = shared_catalog.tag(self.clip['id'], self.clip['revision'], ['新标签'])
        with self.assertRaises(ValueError):
            shared_import.add(self.db, [pick(self.clip)])
        retry = shared_import.add(self.db, [pick(changed)])
        self.assertEqual((retry['added'], retry['assets'][0]['tags']), (0, ['反击', '守点']))
        self.db.db.close()
        self.db = self.project('甲')
        again = shared_import.add(self.db, [pick(changed)])
        self.assertEqual((again['added'], again['assets'][0]['id']), (0, old['id']))
        other = self.project('乙')
        second = shared_import.add(other, [pick(changed)])
        self.assertEqual((second['added'], second['assets'][0]['tags']), (1, ['新标签']))
        self.assertEqual(sequence.view(self.db)['assets'][0]['tags'], ['反击', '守点'])

    def test_rough_sync_legacy_id_history_and_local_import(self):
        db = self.db
        job = db.write('insert into files(path,stamp,status,progress,meta,error) values(?,?,?,?,?,?)',
                       str(self.path), library.fingerprint(self.path), '已完成', 2,
                       json.dumps(dict(duration=2, tracks=1)), '')
        marker = db.event(job, 'star', 1, ev='manual')
        db.save(marker, state='keep', a=.3, z=1.7)
        first = sequence.change(db, dict(action='open'))
        self.assertEqual(first['assets'][0]['folder'], '素材库')
        original = first['clips'][0]
        legacy = json.loads(db.query('select data from assets')[0]['data'])
        legacy['folder'] = '粗剪素材'
        db.write('update assets set data=? where id=?', json.dumps(legacy), legacy['id'])
        self.assertEqual(sequence.public(legacy)['folder'], '素材库')
        self.assertEqual(sequence.change(db, dict(action='open'))['clips'], [original])
        edited = sequence.change(db, dict(action='edit', revision=first['revision'],
                                 ops=[dict(op='set', id=original['id'], gain=-4)]))
        shared_import.add(db, [pick(self.clip)])
        after = sequence.change(db, dict(action='open'))
        for key in ('clips', 'version', 'revision', 'versions', 'dirty', 'changed', 'origins'):
            self.assertEqual(after[key], edited[key])
        self.assertEqual(json.loads(db.query('select data from assets where id=?', legacy['id'])[0]['data']), legacy)
        db.save(marker, state='skip')
        kept = sequence.change(db, dict(action='open'))
        self.assertTrue(kept['changed'])
        self.assertEqual(kept['clips'], edited['clips'])
        folders = {m['id']: m['folder'] for m in kept['assets']}
        self.assertEqual(folders[original['asset']], '历史引用')
        undo = sequence.change(db, dict(action='undo', revision=kept['revision']))
        self.assertEqual(undo['clips'], [original])
        local = sequence.import_local(db, [self.path])
        self.assertEqual({m['folder'] for m in local['assets']}, {'素材库', '历史引用', '导入素材'})

    def test_rollback_after_concurrent_catalogue_edit(self):
        saved = self.state()
        resolve = shared_catalog.get_many
        def conflict(*a, **kw):
            if self.db.db.in_transaction:
                self.assertEqual(len(self.db.query('select id from assets')), 2)
                with patch.object(shared_catalog, 'get_many', resolve):
                    shared_catalog.tag(self.clip['id'], self.clip['revision'], ['新标签'])
            return resolve(*a, **kw)
        with patch.object(shared_catalog, 'get_many', side_effect=conflict), self.assertRaises(ValueError):
            shared_import.add(self.db, [pick(self.full), pick(self.clip)])
        self.assertEqual(self.state(), saved)

    def test_replaced_media_rejected_and_old_reference_stays_stale(self):
        old = shared_import.add(self.db, [pick(self.full)])['assets'][0]
        saved = self.state()
        resolve = shared_catalog.get_many
        def replace(*a, **kw):
            if self.db.db.in_transaction:
                with self.path.open('ab') as f:
                    f.write(b'\0' * 16)
            return resolve(*a, **kw)
        with patch.object(shared_catalog, 'get_many', side_effect=replace), self.assertRaises(ValueError):
            shared_import.add(self.db, [pick(self.clip), pick(self.image)])
        self.assertEqual(self.state(), saved)
        shared_catalog.scan(self.media)
        for item in (self.full, self.clip):
            with self.assertRaises(ValueError):
                shared_import.add(self.db, [pick(item)])
        with self.assertRaises(ValueError):
            sequence.asset_path(self.db, old['id'])
        updated = shared_catalog.get(self.full['id'])
        new = shared_import.add(self.db, [pick(updated)])['assets'][0]
        self.assertNotEqual(old['id'], new['id'])

    def test_agent_scope_and_revocation(self):
        db = self.db
        saved = self.state()
        items = [pick(self.full)]
        with patch.object(sequence, 'probe', side_effect=AssertionError('unexpected media access')):
            for roots in ([], [self.case/'other']):
                with self.assertRaises(ValueError):
                    shared_import.add(db, items, roots, agent=True)
            for key in ('shared', 'agents'):
                with patch.dict(db.session, {key:False}), self.assertRaises(ValueError):
                    shared_import.add(db, items, agent=True)
            with patch.object(db, 'autopilot', False), self.assertRaises(ValueError):
                shared_import.add(db, items, agent=True)
        original = sequence.probe
        def revoke(*a, **kw):
            db.permission_epoch += 1
            return original(*a, **kw)
        with patch.object(sequence, 'probe', side_effect=revoke), self.assertRaises(ValueError):
            shared_import.add(db, items, self.allowed, agent=True)
        self.assertEqual(self.state(), saved)
        with patch.dict(db.session, agents=False, shared=False):
            self.assertEqual(shared_import.add(db, items)['added'], 1)

    def test_invalid_selections_and_ranges(self):
        valid = pick(self.full)
        saved = self.state()
        for entries in (None, [], 'x', [{}], [dict(valid, path=str(self.path))], [dict(valid, id=1)],
                        [valid, dict(valid, revision='stale')], [valid]*201):
            with self.assertRaises(ValueError):
                shared_import.add(self.db, entries)
        for change in (dict(a=-1), dict(z=2.1), dict(z=.26), dict(z=float('nan')),
                       dict(changed=True), dict(missing=True), dict(stamp='wrong')):
            with self.assertRaises(ValueError):
                shared_import.inspect(dict(self.clip, **change))
        self.assertEqual(self.state(), saved)
        added = shared_import.add(self.db, [valid]*200)
        self.assertEqual((added['added'], added['skipped']), (1, 199))

    def test_concurrent_retry_keeps_one_asset(self):
        original = sequence.probe
        barrier = threading.Barrier(2, timeout=10)
        def synchronize(*args, **kw):
            barrier.wait()
            return original(*args, **kw)
        with patch.object(sequence, 'probe', side_effect=synchronize), ThreadPoolExecutor(2) as pool:
            tasks = [pool.submit(shared_import.add, self.db, [pick(self.clip)]) for _ in range(2)]
            results = [job.result(timeout=20) for job in tasks]
        self.assertEqual(sorted(m['added'] for m in results), [0, 1])
        self.assertEqual(results[0]['assets'], results[1]['assets'])
        self.assertEqual(len(self.db.query('select id from assets')), 1)
        self.assertEqual(self.db.mediaRevision, 1)

    def test_full_batch_of_distinct_clips_on_one_source(self):
        clips = [shared_catalog.clip(self.full['id'], self.full['revision'], f'片段 {i}',
                                     i/200, 1 + i/200, ['同一原片'], self.allowed)
                 for i in range(200)]
        picks = [pick(item) for item in clips]
        with patch.object(sequence, 'probe', wraps=sequence.probe) as probe:
            result = shared_import.add(self.db, picks, self.allowed, agent=True)
            self.assertEqual(probe.call_count, 1)
        self.assertEqual((result['added'], result['skipped']), (200, 0))
        self.assertEqual([(m['name'], m['a'], m['z']) for m in result['assets']],
                         [(m['name'], m['a'], m['z']) for m in clips])
        again = shared_import.add(self.db, list(reversed(picks)), self.allowed, agent=True)
        self.assertEqual((again['added'], again['skipped']), (0, 200))
        self.assertEqual(again['assets'], list(reversed(result['assets'])))

    def test_public_modes_filter_legacy_tags_subclip_and_clear(self):
        import environment, public_media
        def run(action, **args):
            return public_media.run(self.db, action, args, allowed=self.allowed)
        result = run('search')
        self.assertEqual(result['gameModes'], ['塔楼', '鱼虎', '区域', '蛤蜊', '占地', '祭典', '三色'])
        old = run('tag', **pick(self.full), tags=['守点', '区域', '占地'])
        self.assertEqual(old['gameMode'], '区域')
        self.assertEqual(run('search', gameMode='占地', tags=['守点'])['items'], [old])
        self.assertEqual(run('search', gameMode='区域', tags=['其他'])['total'], 0)
        self.assertEqual(run('search', gameMode='')['total'], result['total']-1)
        self.assertEqual(shared_catalog.get(old['id'])['tags'], ['守点', '区域', '占地'])
        self.assertEqual(shared_catalog.search({'gameMode':'区域'}, [])['total'], 0)
        parent = run('tag', **pick(old), tags=old['tags'], gameMode='蛤蜊')
        self.assertEqual(parent['tags'], ['守点', '蛤蜊'])
        with self.assertRaises(ValueError):
            run('search', gameMode='自定义模式')
        with self.assertRaises(ValueError):
            run('tag', **pick(parent), tags=[], gameMode='自定义模式')
        settings = dict(environment.preferences(), enabledModes=['塔楼'])
        with patch.object(environment, 'preferences', return_value=settings):
            with self.assertRaises(ValueError):
                run('tag', **pick(parent), tags=[], gameMode='鱼虎')
            self.assertEqual(run('search', gameMode='蛤蜊')['items'], [parent])
            child = run('clip', **pick(parent), name='继承模式', a=.2, z=1.8, tags=['片段'])
            self.assertEqual(child['tags'], ['片段', '蛤蜊'])
            cleared = run('clip', **pick(child), name='清空模式', a=.4, z=1.6,
                          tags=child['tags'], gameMode='')
            self.assertEqual((cleared['gameMode'], cleared['tags']), ('', ['片段']))
        self.assertEqual(run('tag', **pick(parent), tags=parent['tags'], gameMode='')['tags'], ['守点'])

    def test_match_publish_and_cross_project_mode_snapshots(self):
        import public_media
        db = self.db
        job = db.write('insert into files(path,stamp,status,progress,meta,error) values(?,?,?,?,?,?)',
                       str(self.path), library.fingerprint(self.path), '已完成', 2,
                       json.dumps(dict(duration=2, tracks=1, weapons={'9':'中刷'})), '')
        db.event(job, 'session_start', .1, b=9)
        db.event(job, 'kill', 1, b=9)
        db.event(job, 'session_end', 1.9, b=9)
        def run(action, **args):
            return public_media.run(db, action, args, allowed=self.allowed, agent=True)
        before = run('search', kind='match', gameMode='')['items'][0]
        legacy = run('publishMatch', **pick(before))
        run('tag', **pick(legacy), tags=legacy['tags'] + ['个人标签'])
        db.label(db.clips(job)[0], 'gameMode', '三色')
        current = run('search', kind='match', gameMode='三色', tags=['中刷'])['items'][0]
        self.assertEqual(run('search', kind='match', gameMode='')['total'], 0)
        self.assertEqual((current['id'], current['gameMode']), (before['id'], '三色'))
        self.assertNotEqual(before['revision'], current['revision'])
        with self.assertRaises(ValueError):
            run('import', items=[pick(before)])
        direct = run('import', items=[pick(current)])['assets'][0]
        self.assertEqual((direct['gameMode'], direct['tags']), ('三色', ['中刷', '三色']))
        shared = run('publishMatch', **pick(current))
        self.assertEqual(shared['id'], legacy['id'])
        self.assertEqual(shared['tags'], ['整局', '中刷', '个人标签', '三色'])
        self.assertEqual(run('publishMatch', **pick(current)), shared)
        self.assertEqual(run('search', gameMode='三色', tags=['整局'])['items'], [shared])
        other = self.project('乙')
        copied = shared_import.add(other, [pick(shared)], self.allowed, agent=True)['assets'][0]
        self.assertEqual((copied['gameMode'], copied['a'], copied['z']), ('三色', .1, 1.9))
        manual = run('tag', **pick(shared), tags=shared['tags'], gameMode='祭典')
        self.assertEqual(run('publishMatch', **pick(current)), manual)
        self.assertEqual(sequence.view(other)['assets'][0]['gameMode'], '三色')


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0]], verbosity=2)
