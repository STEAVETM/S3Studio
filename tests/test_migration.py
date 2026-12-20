"""Run with Python 3.12 on Windows. Optional argument is a short scratch folder.

Exercise real files, the installer-independent relocation plan and the wizard
protocol. Windows registration/shortcut calls are always mocked.
"""
from contextlib import closing, redirect_stdout
import io
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'backend'))
import environment
import migration
import project
import shared_catalog


class Migration(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=sys.argv[1] if len(sys.argv) > 1 else None)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root/'Home'
        self.sources = dict(app=self.root/'App', workspace=self.root/'Projects',
                            sharedFolder=self.root/'Media', sharedIndex=self.home/'Shared')
        self.enterContext(patch.dict(os.environ, S3STUDIO2_HOME=str(self.home)))
        self.version = '2.0.31'
        self.enterContext(patch.object(environment, 'ROOT', self.root/'Standalone'))
        self.enterContext(patch.object(environment, 'VERSION', '2.0.32'))
        self.win = self.enterContext(patch.object(migration, 'windows', autospec=True))
        self.progress = []
        for folder in self.sources.values():
            folder.mkdir(parents=True)
        self.prefs = self.home/'Preferences.json'
        self.recent = self.home/'RecentProjects.json'
        self.pending = self.home/migration.PENDING
        self.old = dict(diskReserveGB=0, mask='strict', custom=['保留'],
                        **{k:str(p) for k,p in self.sources.items() if k != 'app'})
        self.prefs.write_text(json.dumps(self.old), encoding='utf-8-sig')
        self.host = self.sources['app']/'S3Studio2.exe'
        self.host.write_bytes(b'simulated host')
        self.movie = self.sources['sharedFolder']/'测试 1.mp4'
        self.movie.write_bytes(b'synthetic fixture')
        self.stamp = project._stamp(self.movie)
        self.index = self.sources['sharedIndex']/'catalog.db'
        shared_catalog.scan(self.movie.parent)
        self.path = self.sources['workspace']/'Project'/'P.s3proj'
        with closing(project.Project(self.path, create=True)) as p:
            self.uid = p.id
            self.db = p.home/'library.db'
            self.local = p.home/'定格帧'/'图.png'
            self.local.parent.mkdir()
            self.local.write_bytes(b'local media')
        self.external = self.root/'Other'/'E.s3proj'
        with closing(project.Project(self.external, create=True)) as p:
            self.outside_db = p.home/'library.db'
        self.recent.write_text(json.dumps([dict(Name=p.stem, Path=str(p)) for p in (self.path, self.external)]))
        for database in (self.db, self.outside_db):
            with closing(sqlite3.connect(database)) as conn, conn:
                for table, names in {**project.CORE, **project.EXTRA}.items():
                    conn.execute(f'CREATE TABLE {table}({",".join(names.split())})')
                conn.execute("INSERT INTO files(id,path,stamp,meta) VALUES(1,?,?,'{}')", (str(self.movie), self.stamp))
                media = dict(id='a', path=str(self.local), stamp=project._stamp(self.local))
                conn.execute("INSERT INTO assets VALUES('a',?)", (json.dumps(media),))
        self.watch = (self.prefs, self.recent, self.db, self.index, self.movie, self.local, self.host, self.outside_db)
        self.before = self.state()

    def state(self):
        return {p: (p.stat().st_mtime_ns, migration._digest(p)) for p in self.watch}

    def target(self, *keys):
        return {k: str(self.root/'新位置'/k if k in keys else path) for k,path in self.sources.items()}

    def plan(self, target, progress=None):
        return migration.Plan(target, progress or (lambda n,msg: self.progress.append(n)),
                              installed=self.sources['app'], version=self.version, home=self.home, roots=self.sources)

    def wizard(self, **request):
        request.setdefault('installed', str(self.sources['app']))
        request.setdefault('version', self.version)
        data = io.BytesIO(json.dumps(request).encode())
        with patch.object(sys, 'stdin', SimpleNamespace(buffer=data)), redirect_stdout(io.StringIO()) as out:
            status = migration.main()
        return status, json.loads(out.getvalue().splitlines()[-1])

    def check_data(self, targets):
        prefs = json.loads(self.prefs.read_bytes())
        self.assertEqual(prefs, {**self.old, **{k:v for k,v in targets.items() if k != 'app'}})
        path = Path(targets['workspace'])/self.path.relative_to(self.sources['workspace'])
        movie = Path(targets['sharedFolder'])/self.movie.name
        self.assertEqual(project._stamp(movie), self.stamp)
        with closing(project.Project(path)) as p, closing(sqlite3.connect(p.home/'library.db')) as db:
            self.assertEqual(p.id, self.uid)
            self.assertEqual(db.execute('SELECT path,stamp FROM files').fetchone(), (str(movie), self.stamp))
            asset = json.loads(db.execute('SELECT data FROM assets').fetchone()[0])
            self.assertEqual(asset['path'], str(p.home/self.local.relative_to(self.db.parent)))
            self.assertEqual(asset['stamp'], project._stamp(Path(asset['path'])))
        self.assertEqual(environment.shared_index(), Path(targets['sharedIndex']))
        self.assertEqual(shared_catalog.scan(movie.parent)['added'], 0)
        ident = shared_catalog._key(str(movie.parent)+'|'+str(movie))
        self.assertEqual(shared_catalog.get_many([ident])[0]['path'], str(movie))
        recent = json.loads(self.recent.read_bytes())
        self.assertEqual([r['Path'] for r in recent], [str(path), str(self.external)])
        self.assertEqual(self.before[self.outside_db], self.state()[self.outside_db])
        self.assertFalse(self.pending.exists())

    def test_all_data_and_no_program(self):
        targets = self.target('workspace', 'sharedFolder', 'sharedIndex')
        plan = self.plan(targets)
        self.assertEqual(plan.info()['projects'], 1)
        self.assertEqual(plan.info()['token'], self.plan(targets).info()['token'])
        self.assertEqual(self.before, self.state())
        result = plan.run()
        self.assertFalse(result['changedApp'])
        self.assertTrue((Path(result['backup'])/'plan.json').is_file())
        self.assertEqual(self.progress[-1], 100)
        self.win.prepare.assert_not_called()
        self.win.apply.assert_not_called()
        self.win.restore.assert_not_called()
        self.check_data(targets)
        current = self.state()
        for p in self.watch[2:]:
            self.assertEqual(current[p], self.before[p])

    def test_media_only_updates_unmoved_databases(self):
        targets = self.target('sharedFolder')
        result = self.plan(targets).run()
        self.check_data(targets)
        self.win.prepare.assert_not_called()
        self.win.apply.assert_not_called()
        self.win.restore.assert_not_called()
        backup = Path(result['backup'])/'original'
        for p in (self.prefs, self.db, self.index):
            self.assertEqual([migration._digest(f) for f in backup.rglob(p.name)], [self.before[p][1]])

    def test_program_only_with_mock_registration(self):
        targets = self.target('app')
        result = self.plan(targets).run()
        self.assertTrue(result['changedApp'])
        dest = Path(targets['app'])
        args = self.sources['app'], dest, Path(result['backup']), self.version
        self.win.prepare.assert_called_once_with(*args)
        self.win.apply.assert_called_once_with(*args)
        self.win.restore.assert_not_called()
        self.assertEqual((dest/self.host.name).read_bytes(), self.host.read_bytes())
        self.assertEqual(self.state(), self.before)

    def test_index_only_keeps_other_roots_and_files(self):
        target = self.target('sharedIndex')
        result = self.plan(target).run()
        self.assertFalse(result['changedApp'])
        self.check_data(target)
        current = self.state()
        for path in self.watch:
            if path != self.prefs:
                self.assertEqual(current[path], self.before[path])

    def test_version_check_blocks_even_media_only_preview_and_execution(self):
        target = self.target('sharedFolder')
        self.win.require_version.side_effect = ValueError('unsupported version')
        status, response = self.wizard(target=target)
        self.assertEqual((status, response.get('error')), (1, 'unsupported version'))
        self.win.require_version.assert_called_with(self.sources['app'], self.version)
        self.assertFalse(Path(target['sharedFolder']).exists())
        self.assertEqual(self.state(), self.before)

        # The version can also change while the wizard copies a long recording.
        self.win.require_version.side_effect = None
        def switch(n, msg):
            if n == 83:
                self.win.require_version.side_effect = ValueError('unsupported version')
        plan = self.plan(target, switch)
        with self.assertRaisesRegex(ValueError, 'unsupported version'):
            plan.run()
        self.assertEqual(self.state(), self.before)
        self.assertFalse(self.pending.exists())
        self.win.apply.assert_not_called()

    def test_changed_media_target_before_switch(self):
        target = self.target('sharedFolder')
        def replace_media(n, msg):
            if n == 83:
                (Path(target['sharedFolder'])/self.movie.name).write_bytes(b'altered destination')
        with self.assertRaises(ValueError):
            self.plan(target, replace_media).run()
        self.assertFalse(self.pending.exists())
        self.assertEqual(self.state(), self.before)

    def test_changed_app_target_after_switch_rolls_back_data(self):
        target = self.target('app', 'sharedFolder')
        def replace_host(n, msg):
            if n == 98:
                self.assertNotEqual(self.state()[self.prefs], self.before[self.prefs])
                (Path(target['app'])/self.host.name).write_bytes(b'altered host')
        with self.assertRaises(ValueError):
            self.plan(target, replace_host).run()
        self.win.apply.assert_not_called()
        self.assertFalse(self.pending.exists())
        self.assertEqual(self.state(), self.before)

    def test_failure_after_settings_switch_restores_everything(self):
        def fail(old, new, backup, version):
            self.assertTrue(self.pending.exists())
            self.assertNotEqual(self.state()[self.prefs], self.before[self.prefs])
            raise OSError('simulated shortcut failure')
        self.win.apply.side_effect = fail
        with self.assertRaisesRegex(OSError, 'shortcut failure'):
            self.plan(self.target('app', 'sharedFolder')).run()
        self.win.restore.assert_called_once()
        self.assertEqual(self.state(), self.before)
        self.assertFalse(self.pending.exists())

    def test_first_use_rollback_restores_absence_of_preferences(self):
        # This profile never persisted defaults before the migration.
        self.prefs.unlink()
        self.win.apply.side_effect = OSError('first run failure')
        with self.assertRaisesRegex(OSError, 'first run failure'):
            self.plan(self.target('app', 'sharedFolder')).run()
        self.assertFalse(self.prefs.exists())
        self.assertFalse(self.pending.exists())
        self.assertEqual(migration._digest(self.index), self.before[self.index][1])
        self.assertEqual(migration._digest(self.db), self.before[self.db][1])

    def test_recovery_refuses_later_user_changes_then_restores(self):
        self.win.apply.side_effect = OSError('interrupted')
        self.win.restore.side_effect = OSError('retry later')
        target = self.target('app', 'sharedFolder')
        with self.assertRaisesRegex(OSError, 'retry later'):
            self.plan(target).run()
        with self.assertRaises(ValueError):
            self.plan(target)
        expected = self.prefs.read_bytes()
        self.prefs.write_text('{"changed":true}')
        self.win.restore.side_effect = None
        with self.assertRaises(ValueError):
            migration.recover(self.home, self.sources['app'], self.version)
        self.assertTrue(json.loads(self.prefs.read_bytes())['changed'])
        self.assertTrue(self.pending.exists())
        self.prefs.write_bytes(expected)
        migration.recover(self.home, self.sources['app'], self.version)
        self.assertFalse(self.pending.exists())
        self.assertEqual(self.before, self.state())

    def test_stale_preview_and_concurrent_source_edit(self):
        targets = self.target('sharedFolder')
        status, preview = self.wizard(target=targets)
        self.assertEqual(status, 0)
        self.movie.write_bytes(b'changed between preview and run')
        status, result = self.wizard(target=targets, token=preview['result']['token'])
        self.assertEqual(status, 1)
        self.assertIn('error', result)
        self.assertFalse(Path(targets['sharedFolder']).exists())
        def concurrent(n, msg):
            if n == 83:
                self.movie.write_bytes(b'changed again')
        with self.assertRaises(ValueError):
            self.plan(targets, concurrent).run()
        self.assertEqual(self.movie.read_bytes(), b'changed again')
        current = self.state()
        for path in self.watch:
            if path != self.movie:
                self.assertEqual(current[path], self.before[path])
        self.assertFalse(self.pending.exists())

    def test_mismatched_project_manifest_is_not_published(self):
        manifest = json.loads(self.path.read_bytes())
        manifest['id'] = 'a'*32 if self.uid != 'a'*32 else 'b'*32
        self.path.write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ValueError, '编号不一致'):
            self.plan(self.target('workspace')).run()
        self.assertFalse(self.pending.exists())
        self.assertEqual(self.state(), self.before)

    def test_preferences_edited_during_journal_creation(self):
        save = migration._save
        def edit_after_backup(path, data):
            save(path, data)
            if path == self.pending:
                self.prefs.write_bytes(b'{"edited":true}')
        with patch.object(migration, '_save', side_effect=edit_after_backup):
            with self.assertRaises(ValueError):
                self.plan(self.target('sharedFolder')).run()
        self.assertFalse(self.pending.exists())
        self.assertEqual(json.loads(self.prefs.read_bytes()), {'edited': True})
        current = self.state()
        for path in self.watch:
            if path != self.prefs:
                self.assertEqual(current[path], self.before[path])

    def test_corrupt_index_and_forbidden_paths(self):
        valid = self.target('sharedFolder')
        for invalid in ('relative', str(self.home/'Nested'), str(self.movie.parent/'nested'),
                        str(self.movie), str(self.sources['workspace']), str(self.root/'..'/'sibling')):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.plan(dict(valid, sharedFolder=invalid))
        with self.assertRaises(ValueError):
            self.plan(dict(valid, workspace=valid['sharedFolder']))
        self.index.write_bytes(b'corrupt')
        current = self.state()
        with self.assertRaises((ValueError, sqlite3.DatabaseError)):
            self.plan(valid).run()
        self.assertEqual(current, self.state())
        self.assertFalse(self.pending.exists())


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0]], verbosity=2)
