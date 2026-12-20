"""Isolated relocation tests. Run with Python 3.12 and an optional scratch root."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'backend'))
import catalog
import managed_media
import migration_refs as refs
import project
import shared_catalog as shared


class Relocation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=sys.argv[1] if len(sys.argv) > 1 else None)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.old, self.new = self.root/'Original', self.root/'迁移后'
        self.home = self.root/'profile'
        self.home.mkdir()
        self.enterContext(patch.dict(os.environ, S3STUDIO2_HOME=str(self.home)))
        self.index = self.old/'Index'
        self.media = self.old/'Media'
        self.work = self.old/'Projects'
        self.path = self.work/'nested'/'test'/'test.s3proj'
        self.lib = self.path.parent/'Library'
        self.move = {str(self.old): str(self.new)}
        self.settings(self.index)
        with closing(project.Project(self.path, create=True)) as p:
            self.uid = p.id
        self.db = self.lib/'library.db'
        with closing(sqlite3.connect(self.db)) as db:
            for table, names in {**project.CORE, **project.EXTRA}.items():
                db.execute(f'CREATE TABLE {table}({",".join(names.split())})')
        self.original = self.root/'OriginalOther'/'input.mp4'
        self.original.parent.mkdir()
        self.original.write_bytes(b'original')
        self.record = self.media/'原录像'/'test.mp4'
        self.record.parent.mkdir(parents=True)
        shutil.copy2(self.original, self.record)

    def settings(self, index):
        (self.home/'Preferences.json').write_text(json.dumps(dict(sharedIndex=str(index), diskReserveGB=0)))

    def target(self, path):
        return self.new / path.relative_to(self.old)

    def register(self):
        owner = managed_media.owner(SimpleNamespace(home=self.lib, project_id=self.uid), 1)
        stamp = project._stamp(self.record)
        return shared.register_recording(self.record, self.media, stamp, self.original,
                                         project._stamp(self.original), hashlib.sha256(self.record.read_bytes()).hexdigest(),
                                         managed=True, owner=owner, identity=shared.file_identity(self.record.lstat()))

    def test_project_history_catalogue_and_rescan(self):
        item = self.register()
        item = shared.tag(item['id'], item['revision'], ['tag'])
        item = shared.rename(item['id'], item['revision'], '新名称')
        clip = shared.clip(item['id'], item['revision'], '子片段', .1, .5, ['clip'])
        item = shared.get_many([item['id']])[0]
        def imported(m):
            return 's'+catalog.revision([self.uid, m['id'], os.path.normcase(m['path']), m['stamp'], 0, 1])[:32]
        asset = dict(id=imported(item), kind='video', path=item['path'], stamp=item['stamp'],
                     sharedId=item['id'], sharedRevision=item['revision'], a=0, z=1)
        body = dict(clips=[dict(asset=asset['id'])])
        archive = dict(path=item['path'], sourcePath=str(self.original), stamp=item['stamp'], id=item['id'])
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute('INSERT INTO files(id,path,meta,stamp) VALUES(1,?,?,?)',
                       (item['path'], json.dumps(dict(archive=archive)), item['stamp']))
            db.execute('INSERT INTO assets VALUES(?,?)', (asset['id'], json.dumps(asset)))
            for i in (1, 2):
                db.execute('INSERT INTO sequences(id,parent,body) VALUES(?,?,?)',
                           (i, i-1, zlib.compress(json.dumps(body).encode())))
            prefs = dict(fineHead=1, fineRedo=[2], hiddenBin=[asset['id']], binNames={asset['id']: item['path']},
                         directory=str(self.media), beforeOBS=dict(folder=str(self.original.parent)))
            prefs['cover.asset.'+'a'*32] = dict(path=item['path'], sha='abc')
            db.executemany('INSERT INTO preferences VALUES(?,?)', ((k, json.dumps(v)) for k, v in prefs.items()))
            db.execute("INSERT INTO preferences VALUES('cover.png',?)", (b'\x89PNG',))
        with closing(project.Project(self.path)) as p, closing(sqlite3.connect(self.db)) as db:
            backup = Path(p.backup(SimpleNamespace(home=self.lib, db=db, guard=threading.RLock()))['path'])
        delivery = self.lib/'导出'/'20261218-132456-master-aaa'
        delivery.mkdir()
        snapshot = delivery/'工程快照.json'
        snapshot.write_text(json.dumps(dict(project=dict(body, assets=[asset]))))
        receipt = delivery/'交付.json'
        receipt.write_text(json.dumps(dict(file=str(delivery/'test.mp4'), size=123)))
        (delivery/'标注.json').write_bytes(b'untouched')
        shutil.copytree(self.old, self.new)
        index = self.target(self.index)/'catalog.db'
        plan = refs.prepare(index, self.move, [(self.db, self.target(self.db))])
        self.assertGreater(refs.rewrite(index, plan), 0)
        files = list(refs.discover(self.target(self.work), 'workspace'))
        self.assertEqual(set(files), {self.target(p) for p in (self.db, backup, snapshot, receipt)})
        for path in files:
            self.assertGreater(refs.rewrite(path, plan), 0)
        self.settings(index.parent)
        self.assertEqual(shared.scan(self.target(self.media))['added'], 0)
        new_key = shared._key(str(self.target(self.media))+'|'+str(self.target(self.record)))
        moved, child = shared.get_many([new_key, clip['id']])
        self.assertEqual((moved['name'], moved['tags'], child['source']), ('新名称', ['tag'], new_key))
        with closing(sqlite3.connect(index)) as db:
            identity, owner, protected = db.execute('SELECT identity,owner,protected FROM recording_copies').fetchone()
            self.assertEqual(identity, shared.file_identity(self.target(self.record).lstat()))
            self.assertEqual(owner, managed_media.owner(SimpleNamespace(home=self.target(self.lib), project_id=self.uid), 1))
            self.assertFalse(protected)
            self.assertFalse(db.execute('PRAGMA foreign_key_check').fetchall())
        new_id = imported(moved)
        for path in (self.target(self.db), self.target(backup)):
            with closing(sqlite3.connect(path)) as db:
                media = json.loads(db.execute('SELECT data FROM assets').fetchone()[0])
                self.assertEqual((media['id'], media['sharedId'], media['sharedRevision']),
                                 (new_id, new_key, moved['revision']))
                self.assertEqual(project._stamp(Path(media['path'])), item['stamp'])
                info = json.loads(db.execute('SELECT meta FROM files').fetchone()[0])['archive']
                self.assertEqual(info, dict(archive, id=new_key, path=moved['path']))
                for (blob,) in db.execute('SELECT body FROM sequences'):
                    self.assertEqual(json.loads(zlib.decompress(blob))['clips'][0]['asset'], new_id)
                data = dict(db.execute('SELECT key,value FROM preferences'))
                self.assertEqual(data.pop('cover.png'), b'\x89PNG')
                saved = {k: json.loads(v) for k,v in data.items()}
                self.assertEqual(saved['binNames'], {new_id: item['path']})
                self.assertEqual(saved['hiddenBin'], [new_id])
                self.assertEqual(saved['fineRedo'], [2])
                self.assertEqual(saved['cover.asset.'+'a'*32]['path'], moved['path'])
                self.assertEqual(saved['beforeOBS'], prefs['beforeOBS'])
        doc = json.loads(self.target(snapshot).read_bytes())['project']
        self.assertEqual(doc['clips'][0]['asset'], doc['assets'][0]['id'])
        self.assertEqual(doc['assets'][0]['path'], moved['path'])
        self.assertEqual(self.target(receipt).stat().st_mtime_ns, receipt.stat().st_mtime_ns)
        self.assertEqual(json.loads(self.target(receipt).read_bytes())['file'], str(self.target(delivery)/'test.mp4'))
        with closing(project.Project(self.target(self.path))) as p:
            self.assertEqual(p.id, self.uid)
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute('SELECT path FROM files').fetchone()[0], item['path'])

    def test_wal_and_trigger_rejection(self):
        with closing(sqlite3.connect(self.db)) as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('PRAGMA wal_autocheckpoint=0')
            db.execute('INSERT INTO files(id,path,meta) VALUES(1,?,?)', (str(self.record), '{}'))
            db.commit()
            self.new.mkdir()
            shutil.copy2(self.db, self.new/'library.db')
            shutil.copy2(str(self.db)+'-wal', self.new/'library.db-wal')
        copy = self.new/'library.db'
        self.assertEqual(refs.rewrite(copy, self.move), 1)
        self.assertFalse((self.new/'library.db-wal').exists())
        with closing(sqlite3.connect(copy)) as db, db:
            self.assertEqual(db.execute('SELECT path FROM files').fetchone()[0], str(self.target(self.record)))
            db.execute('CREATE TRIGGER bad AFTER UPDATE ON files BEGIN DELETE FROM files; END')
        with self.assertRaises(ValueError):
            refs.rewrite(copy, {str(self.new):str(self.old)})

    def test_bad_history_rolls_back_all_path_updates(self):
        path, stamp = str(self.record), project._stamp(self.record)
        ident = 'personal' + hashlib.sha256((path + '|' + stamp).encode()).hexdigest()[:32]
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute('INSERT INTO files(id,path,meta) VALUES(1,?,?)', (path, '{}'))
            db.execute('INSERT INTO assets VALUES(?,?)', (ident, json.dumps(dict(id=ident, path=path, stamp=stamp))))
            db.execute('INSERT INTO sequences(id,body) VALUES(1,?)', (zlib.compress(b'{}')[:-1],))
        shutil.copytree(self.old, self.new)
        copy = self.target(self.db)
        with self.assertRaisesRegex(ValueError, '精剪历史'):
            refs.rewrite(copy, self.move)
        with closing(sqlite3.connect(copy)) as db:
            self.assertEqual(db.execute('SELECT path FROM files').fetchone()[0], path)
            self.assertEqual(db.execute('SELECT id FROM assets').fetchone()[0], ident)

    def test_original_identity_mismatch_keeps_protection(self):
        item = self.register()
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute('INSERT INTO files(id,path,stamp) VALUES(1,?,?)', (item['path'], item['stamp']))
        shutil.copytree(self.old, self.new)
        index = self.target(self.index)/'catalog.db'
        with closing(sqlite3.connect(index)) as db, db:
            db.execute("UPDATE recording_copies SET identity='stale'")
        plan = refs.prepare(index, self.move, [(self.db, self.target(self.db))])
        refs.rewrite(index, plan)
        with closing(sqlite3.connect(index)) as db:
            self.assertEqual(db.execute('SELECT protected FROM recording_copies').fetchone()[0], 1)

    def test_recent_projects_path_boundaries_and_protected_copy(self):
        recent = self.home/'RecentProjects.json'
        recent.write_text(json.dumps([dict(Path=str(self.path), Name=str(self.path)),
                                      dict(Path=str(self.original), Name='other')]), encoding='utf-8-sig')
        self.assertEqual(list(refs.discover(self.home, 'home')), [recent])
        self.assertEqual(refs.rewrite(recent, {**self.move, str(self.work): str(self.new/'work')}), 1)
        a, b = json.loads(recent.read_bytes())
        self.assertEqual(a['Path'], str(self.new/'work'/self.path.relative_to(self.work)))
        self.assertEqual((a['Name'], b['Path']), (str(self.path), str(self.original)))
        self.register()
        shutil.copytree(self.old, self.new)
        index = self.target(self.index)/'catalog.db'
        refs.rewrite(index, self.move)
        with closing(sqlite3.connect(index)) as db:
            self.assertEqual(db.execute('SELECT protected FROM recording_copies').fetchone()[0], 1)


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0]], verbosity=2)
