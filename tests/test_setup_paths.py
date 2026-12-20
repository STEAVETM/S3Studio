"""Run on Windows with Python 3.11+. Compiles only the setup helper. No registry access."""
import configparser
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.name == 'nt', 'Windows setup helper')
class SetupPathsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        work = tempfile.TemporaryDirectory()
        cls.addClassCleanup(work.cleanup)
        cls.exe = Path(work.name, 'SetupPaths.exe')
        csc = Path(os.environ['WINDIR'], 'Microsoft.NET/Framework64/v4.0.30319/csc.exe')
        subprocess.run([csc, '/nologo', '/platform:x64', '/langversion:5', '/codepage:65001',
                        '/r:System.Web.Extensions.dll', '/target:winexe', '/out:'+str(cls.exe),
                        ROOT/'native/SetupPaths.cs'], check=True)

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.app = self.root/'应用 Program'
        self.home = self.root/'设置'
        self.file = self.home/'Preferences.json'
        self.data = [self.root/name for name in ('工程 A', '素材 B', '索引 C')]
        self.keys = ['workspace', 'sharedFolder', 'sharedIndex']
        self.tool = self.root/'SetupPaths.exe'
        shutil.copyfile(self.exe, self.tool)

    def invoke(self, action, mode='new', reject=False):
        paths = [mode, self.root/'用户', self.home, self.app, *self.data]
        (self.root/'paths.txt').write_text(''.join(str(p)+'\n' for p in paths), encoding='utf-16-le')
        rc = subprocess.run([self.tool, action], cwd=self.root, timeout=10).returncode
        self.assertEqual(rc, int(reject), (action, paths))
        if action == 'init' and mode != 'isolated' and not reject:
            ini = configparser.ConfigParser(interpolation=None)
            ini.read(self.root/'defaults.ini', encoding='utf-16')
            return ini['Paths']

    def test_new_unicode_preserve_and_lock(self):
        self.home.mkdir()
        extra = dict(autoCheckUpdates=False, custom={'名称': [1, True, '测试']})
        self.file.write_text(json.dumps(extra), encoding='utf-8-sig')
        paths = self.invoke('init')
        self.assertEqual(Path(paths['workspace']), self.root/'用户/Documents/S3 Studio Projects')
        self.assertEqual(Path(paths['sharedIndex']), self.home/'Shared')
        self.invoke('check')
        self.assertTrue(all(p.is_dir() and not any(p.iterdir()) for p in [self.app, *self.data]))
        self.invoke('save')
        expected = {**extra, **dict(zip(self.keys, map(str, self.data)))}
        self.assertEqual(json.loads(self.file.read_text('utf-8')), expected)
        (self.data[0]/'已有.s3proj').touch()
        self.assertEqual(self.invoke('init')['workspaceLocked'], '1')
        self.data[0] = self.root/'其他工程'
        self.invoke('check', reject=True)
        self.assertEqual(json.loads(self.file.read_text('utf-8')), expected)

    def test_unsafe_destinations(self):
        self.app.mkdir()
        self.invoke('check')
        (self.app/'unrelated.txt').touch()
        self.invoke('check', reject=True)
        self.app = self.root/'其他位置'
        for invalid in [self.app, self.app/'media', self.data[1], 'C:\\', 'relative',
                        'C:\\x\\..\\y', 'C:\\x\\aux.txt', 'C:\\a:b', 'C:\\x.']:
            self.data[0] = invalid
            self.invoke('check', reject=True)
        self.data[0] = self.root/'已存在'
        self.data[0].mkdir()
        (self.data[0]/'user.txt').touch()
        self.invoke('check', reject=True)
        self.assertFalse(self.file.exists())

    def test_isolation_upgrade_and_unreadable_configuration(self):
        self.home.mkdir()
        self.file.write_bytes(b'{bad')
        self.invoke('init', reject=True)
        self.invoke('check', 'isolated')
        self.invoke('save', 'isolated')
        for name in ('S3Studio2.exe', 'Uninstall.exe'):
            (self.app/name).touch()
        self.invoke('check', 'isolated', reject=True)
        self.invoke('init', 'upgrade')
        self.invoke('check', 'upgrade')
        self.invoke('save', 'upgrade')
        self.assertEqual(self.file.read_bytes(), b'{bad')
        raw = json.dumps(dict(zip(self.keys, map(str, self.data)))).encode()
        self.file.write_bytes(raw)
        paths = self.invoke('init', 'upgrade')
        for key, value in zip(self.keys, self.data):
            self.assertEqual(paths[key], str(value))
            self.assertEqual(paths[key+'Locked'], '1')
        self.invoke('check', 'upgrade')
        self.assertEqual(self.file.read_bytes(), raw)
        self.assertFalse(any(p.exists() for p in self.data))


if __name__ == '__main__':
    unittest.main(verbosity=2)
