"""Check the repository and installer file map without building the native host."""
import json
from pathlib import Path
import posixpath
import re
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import build


class LayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = build.collect_sources()

    def test_separate_build_root(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder).resolve()
            dist = work / 'native/dist'
            dist.mkdir(parents=True)
            for name in build.NATIVE:
                (dist / name).touch()
            with patch.object(build, 'WORK', work), patch.object(build, 'collect_sources',
                    return_value={'README.md': ROOT / 'README.md'}):
                self.assertEqual(build.collect()['S3Studio2.exe'], dist / 'S3Studio2.exe')
                with patch.object(build, 'collect_sources', return_value={'README.md': dist / 'S3Studio2.exe'}):
                    with self.assertRaisesRegex(ValueError, 'unexpected source'):
                        build.collect()

    def test_entry_points(self):
        self.assertTrue((ROOT / 'native/setup.nsi').is_file())
        for name in ('app.py', 'library_host.py', 'mcp_server.py', 'connect_codex.py',
                     'index.html', 'library.html', 'dock.html', 'voice_worker.js'):
            self.assertTrue(self.files[name].is_file(), name)
        for name, file in self.files.items():
            self.assertTrue(file.is_file(), name)
            self.assertFalse(name.startswith(('tests/', 'src/', 'test_')), name)

    def test_version(self):
        version = json.loads(self.files['licenses/sources.json'].read_text('utf8'))['version']
        self.assertIn(f"VERSION = '{version}'", self.files['environment.py'].read_text('utf8'))
        self.assertEqual(build.OUTPUT.name, f'S3Studio-{version}-Lite-Windows-x64.exe')
        self.assertEqual(build.WORK.name, 'v' + version.replace('.', ''))
        host = (ROOT/'native/Program.cs').read_text('utf8')
        for key in ('AssemblyVersion', 'AssemblyFileVersion'):
            self.assertIn(f'{key}("{version}.0")', host)
        self.assertIn(f'AssemblyInformationalVersion("{version}")', host)
        self.assertIn(f'version="{version}.0"', (ROOT/'native/app.manifest').read_text('utf8'))
        setup = (ROOT/'native/setup.nsi').read_text('utf8')
        self.assertIn(f'VIProductVersion "{version}.0"', setup)
        self.assertIn(f'"FileVersion" "{version}"', setup)
        self.assertIn(f'"DisplayVersion" "{version}"', setup)
        self.assertTrue(self.files['CHANGELOG.md'].read_text('utf8').startswith('# ' + version + ' '))

    def test_document_links(self):
        for name, file in self.files.items():
            if not name.endswith('.md'):
                continue
            for raw in re.findall(r'\]\(([^)]+)\)', file.read_text('utf-8-sig')):
                link = urlsplit(raw)
                if link.scheme or link.netloc or not link.path:
                    continue
                target = unquote(link.path)
                installed = posixpath.normpath(posixpath.join(posixpath.dirname(name), target))
                with self.subTest(page=name, target=target):
                    self.assertIn(installed, self.files)
                    self.assertEqual((file.parent / target).resolve(), self.files[installed].resolve())

    def test_web_assets(self):
        for name in ('index.html', 'library.html', 'dock.html'):
            html = self.files[name].read_text('utf8')
            for asset in re.findall(r'''(?:href|src)=["']/([\w.-]+\.(?:js|css|png))["']''', html):
                self.assertIn(asset, self.files, name)

    def test_asset_hashes(self):
        manifest = json.loads(self.files['licenses/sources.json'].read_text('utf8'))
        for group in ('assets', 'changes', 'notices', 'fonts'):
            for row in manifest[group]:
                name = row['file']
                with self.subTest(file=name):
                    self.assertEqual(build.sha(self.files[name]), row['sha256'])
        for name, digest in build.HASHES.items():
            self.assertEqual(build.sha(self.files[name]), digest, name)


if __name__ == '__main__':
    unittest.main(verbosity=2)
