"""Run with tests/test_migration_windows.py src/backend. Never touch real user registration."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else
                       Path(__file__).resolve().parents[1] / 'src/backend'))
import environment
import migration
import migration_windows as windows


class WindowsMigration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        work = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        csc = Path(os.environ['WINDIR']) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
        cls.images = {}
        for number in (30, 31, 32, 33):
            source = work / 'host.cs'
            source.write_text(f'[assembly: System.Reflection.AssemblyFileVersion("2.0.{number}.0")]\n'
                              'class Stub { static void Main() {} }', encoding='utf8')
            subprocess.run([csc, '/nologo', '/platform:x64', '/out:S3Studio2.exe', source.name],
                           cwd=work, check=True)
            cls.images[number] = (work / windows.HOST).read_bytes()

    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.old = self.tmp / '旧目录'
        self.new = self.tmp / '新目录 Studio'
        self.backup = self.tmp / 'private'
        self.version = '2.0.32'
        self.args = self.old, self.new, self.backup, self.version
        self.old.mkdir()
        (self.old / windows.HOST).write_bytes(self.images[32])
        for name in [windows.UNINSTALLER, 'user.s3proj']:
            (self.old / name).write_bytes(name.encode())
        self.marker = self.old / windows.GUARD
        self.paths = [self.tmp / folder / 'S3 Studio 2.lnk' for folder in ('desktop', 'programs')]
        for link in self.paths:
            link.parent.mkdir()
        self.registry = windows._fields(self.old)
        self.registry[windows.UNINSTALL, 'DisplayVersion'] = self.version
        self.registry[windows.UNINSTALL, 'DisplayName'] = 'S3 Studio 2'
        self.registry[r'Software\Classes\.s3proj', ''] = 'OtherDefault'
        self.before = self.registry.copy()
        self.enterContext(patch.object(windows, '_read', lambda key, name: self.registry[key, name]))
        self.enterContext(patch.object(windows, '_write', self.write))
        self.enterContext(patch.object(windows, '_notify'))
        self.enterContext(patch.object(windows, '_shortcuts', return_value=self.paths))
        # A genuine shell link in the fixture, with the other shortcut initially absent.
        windows._link(self.paths[0], self.old / windows.HOST, create=True)
        self.saved = self.paths[0].read_bytes()

    def write(self, key, name, value):
        self.registry[key, name] = value

    def copy(self):
        windows.prepare(*self.args)
        self.assertFalse(self.marker.exists())
        self.assertEqual(self.registry, self.before)
        self.assertEqual(self.paths[0].read_bytes(), self.saved)
        shutil.copytree(self.old, self.new)

    def assert_restored(self):
        windows.restore(*self.args)
        windows.restore(*self.args)
        self.assertEqual(self.registry, self.before)
        self.assertEqual(self.paths[0].read_bytes(), self.saved)
        self.assertFalse(self.paths[1].exists())
        self.assertFalse(self.marker.exists())
        self.assertEqual((self.old / 'user.s3proj').read_bytes(), b'user.s3proj')

    def test_apply_and_rollback(self):
        self.copy()
        windows.apply(*self.args)
        self.assertEqual(self.registry, {**self.before, **windows._fields(self.new)})
        for path in self.paths:
            windows._link(path, self.new / windows.HOST)
        self.assertTrue(self.marker.is_file())
        self.assertFalse((self.new / windows.GUARD).exists())
        self.assertTrue((self.old / windows.UNINSTALLER).is_file())
        self.assert_restored()

    def test_version_resource_and_registration(self):
        windows.require_version(self.old, self.version)
        for number in (31, 33):
            (self.old / windows.HOST).write_bytes(self.images[number])
            for recovering in (False, True):
                with self.assertRaises(ValueError):
                    windows.require_version(self.old, self.version, recovering=recovering)
        (self.old / windows.HOST).write_bytes(self.images[32])
        self.registry[windows.UNINSTALL, 'DisplayVersion'] = '2.0.31'
        for recovering in (False, True):
            with self.assertRaises(ValueError):
                windows.require_version(self.old, self.version, recovering=recovering)

    def test_migrate_31_without_upgrade(self):
        self.version = '2.0.31'
        self.args = self.old, self.new, self.backup, self.version
        (self.old/windows.HOST).write_bytes(self.images[31])
        self.registry[windows.UNINSTALL, 'DisplayVersion'] = self.version
        self.before = self.registry.copy()
        self.copy()
        windows.apply(*self.args)
        windows.require_version(self.new, self.version)
        self.assertEqual((self.new/windows.HOST).read_bytes(), self.images[31])
        self.assertEqual(self.registry[windows.UNINSTALL, 'DisplayVersion'], '2.0.31')
        self.assert_restored()

    def test_only_two_approved_versions_even_if_registration_matches(self):
        for number in (30, 33):
            version = f'2.0.{number}'
            (self.old/windows.HOST).write_bytes(self.images[number])
            self.registry[windows.UNINSTALL, 'DisplayVersion'] = version
            for recovery in (False, True):
                with self.assertRaises(ValueError):
                    windows.require_version(self.old, version, recovering=recovery)

    def test_standalone_request_moves_and_recovers_the_installed_version(self):
        home = self.tmp/'home'
        home.mkdir()
        self.enterContext(patch.dict(os.environ, S3STUDIO2_HOME=str(home)))
        self.enterContext(patch.object(environment, 'ROOT', self.tmp/'standalone'))
        self.enterContext(patch.object(environment, 'VERSION', '2.0.32'))
        settings = {k: str(self.tmp/k) for k in migration.KEYS if k != 'app'}
        (home/'Preferences.json').write_text(json.dumps(dict(settings, diskReserveGB=0)))
        current = dict(settings, app=str(self.old))
        target = dict(settings, app=str(self.new))
        base = dict(current=current, target=target, installed=str(self.old), version='2.0.31')

        def run(ok, **request):
            stream = io.BytesIO(json.dumps(request).encode())
            with patch.object(sys, 'stdin', SimpleNamespace(buffer=stream)), redirect_stdout(io.StringIO()) as out:
                code = migration.main()
            response = json.loads(out.getvalue().splitlines()[-1])
            self.assertEqual(code, 0 if ok else 1, response)
            return response.get('result')

        def register(number):
            (self.old/windows.HOST).write_bytes(self.images[number])
            self.registry[windows.UNINSTALL, 'DisplayVersion'] = f'2.0.{number}'

        register(31)
        self.before = self.registry.copy()
        for change in (dict(version=None), dict(version='2.0.32'), dict(installed=str(self.tmp))):
            run(False, **{**base, **change})
        # A data-only preview must also expire on a version change, even when
        # program files are not included in its inventory.
        data = dict(base, target=dict(current, workspace=str(self.tmp/'WorkspaceMoved')))
        token = run(True, **data)['token']
        register(32)
        run(False, **dict(data, version='2.0.32', token=token))
        register(31)
        preview = run(True, **base)
        result = run(True, **base, token=preview['token'])
        self.assertEqual((self.new/windows.HOST).read_bytes(), self.images[31])
        self.assertEqual(self.registry[windows.UNINSTALL, 'DisplayVersion'], '2.0.31')
        # Simulate loss of the host just before it removed the pending journal.
        journal = Path(result['backup'])/'plan.json'
        self.assertEqual(json.loads(journal.read_bytes())['version'], '2.0.31')
        pending = home/migration.PENDING
        shutil.copy2(journal, pending)
        undo = dict(installed=str(self.new), version='2.0.31', recover=True)
        run(False, **dict(undo, installed=str(self.old)))
        run(False, **dict(undo, version='2.0.32'))
        self.assertTrue(pending.exists())
        run(True, **undo)
        self.assertFalse(pending.exists())
        self.assertEqual(self.registry, self.before)
        self.assertEqual(self.paths[0].read_bytes(), self.saved)
        self.assertFalse(self.paths[1].exists())

    def test_isolated_install_not_a_migration_source(self):
        self.marker.touch()
        for recovering in (False, True):
            with self.assertRaises(ValueError):
                windows.require_version(self.old, self.version, recovering=recovering)

    def test_retired_host_only_for_internal_rollback(self):
        self.copy()
        windows.apply(*self.args)
        with self.assertRaises(ValueError):
            windows.require_version(self.old, self.version)
        windows.require_version(self.new, self.version)
        with self.assertRaises(ValueError):
            windows.require_version(self.old, self.version, recovering=True)
        windows.require_version(self.old, self.version, recovering=True, alternate=self.new)
        self.assert_restored()

    def test_partial_registry_failure(self):
        self.copy()

        def fail(key, name, value):
            if name == 'UninstallString':
                raise PermissionError('simulated')
            self.write(key, name, value)

        with patch.object(windows, '_write', fail), self.assertRaises(PermissionError):
            windows.apply(*self.args)
        self.assertNotEqual(self.registry, self.before)
        self.assert_restored()

    def test_unrelated_shortcut(self):
        windows._link(self.paths[1], self.old / windows.UNINSTALLER, create=True)
        with self.assertRaises(ValueError):
            windows.prepare(*self.args)
        windows._link(self.paths[1], self.old / windows.UNINSTALLER)
        self.assertEqual(self.registry, self.before)

    def test_unrelated_registration(self):
        self.registry[windows.UNINSTALL, 'InstallLocation'] = str(self.tmp)
        with self.assertRaises(ValueError):
            windows.prepare(*self.args)
        self.assertFalse(self.backup.exists())

    def test_changed_executable(self):
        self.copy()
        (self.new / windows.UNINSTALLER).write_bytes(b'wrong')
        with self.assertRaises(ValueError):
            windows.apply(*self.args)
        self.assert_restored()

    def test_backup_tamper(self):
        self.copy()
        (self.backup / 'windows/old0.lnk').write_bytes(b'unrelated')
        with self.assertRaises(ValueError):
            windows.apply(*self.args)
        self.assert_restored()

    def test_concurrent_edit(self):
        self.copy()
        windows.apply(*self.args)
        changed = self.paths[1].read_bytes()
        self.paths[1].write_bytes(b'edited')
        with self.assertRaises(OSError):
            windows.restore(*self.args)
        self.assertEqual(self.paths[1].read_bytes(), b'edited')
        self.assertTrue(self.marker.exists())
        self.paths[1].write_bytes(changed)
        self.assert_restored()

    def test_invalid_or_overlapping_destination(self):
        for destination in [self.old / 'nested', self.old / '..' / 'other', self.old, self.backup]:
            with self.assertRaises(ValueError):
                windows.prepare(self.old, destination, self.backup, self.version)


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0]], verbosity=2)
