"""Run after build.py --stage with the generated public directory as argument."""
import gzip
import hashlib
import json
from pathlib import Path
import sys
import unittest
import zipfile

root = Path(sys.argv[1]).resolve()
stage = root/'stage'
payload = root/'payload'


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


class Distribution(unittest.TestCase):
    def test_edition_boundary(self):
        manifest = json.loads((root/'manifest.json').read_text('utf8'))
        packed = {line[66:]:line[:64] for line in (stage/'bootstrap/packed.sha256').read_text('utf8').splitlines()}
        self.assertFalse(set(manifest) & set(packed))
        self.assertIn('app.pyc',manifest)
        self.assertIn('analysis_devices.pyc',manifest)
        self.assertIn('fast_scan.pyc',manifest)
        self.assertIn('occlusion.pyc',manifest)
        for key in ('fragment_media.pyc','fragment_fine.pyc','fragment_recording.pyc'):
            self.assertIn(key,manifest)
        self.assertIn('bootstrap/prepare.pyc',manifest)
        self.assertIn('engine/markers.bundle.gz',manifest)
        with gzip.open(stage/'engine/markers.bundle.gz', 'rb') as bundle:
            markers = bundle.read()
        self.assertIn(b'@packed', markers)
        self.assertIn(b'inMap', markers)
        self.assertIn('runtime/python.exe',packed)
        self.assertIn('bin/ffmpeg.exe',packed)
        self.assertIn('client.pak',manifest)
        deny = {'.py','.pyi','.mdx','.ts','.js','.mjs','.cjs','.cs','.ps1','.map','.html','.css',
                '.nsi','.f90','.h','.pyx','.c','.cpp','.tgz','.whl'}
        for folder, expected in [(stage,manifest),(payload,packed)]:
            files = {p.relative_to(folder).as_posix():p for p in folder.rglob('*') if p.is_file()}
            self.assertEqual(files.keys(),expected.keys())
            for name,file in files.items():
                self.assertNotIn(file.suffix.lower(),deny,name)
                self.assertEqual(digest(file),expected[name],name)
        self.assertFalse((stage/'runtime/python312.zip').exists(), 'Lite must not shadow the legacy standard library')
        with zipfile.ZipFile(stage/'bootstrap/python312.zip') as z:
            self.assertFalse(any(Path(n).suffix in deny for n in z.namelist()))
            self.assertTrue(all(n.endswith(('.pyc','.pickle','.txt')) for n in z.namelist()))
        with zipfile.ZipFile(stage/'client.pak') as z:
            self.assertFalse(any(n.endswith(('.map', '.py')) for n in z.namelist()))
            self.assertFalse(any(n.endswith('.pyc') for n in z.namelist()))
            self.assertFalse(any(n.startswith('migration') and n.endswith('.pyc') for n in manifest))
            for page in ('index.html','library.html','dock.html'):
                self.assertIn(b'__KEY__',z.read(page))

    def test_download_plan(self):
        downloads = json.loads((stage/'bootstrap/downloads.json').read_text('utf8'))
        self.assertEqual(downloads[0]['file'],'python-3.12.10-embed-amd64.zip')
        self.assertEqual(len(downloads),len({d['file'] for d in downloads}))
        self.assertTrue(all(d['size']>0 and d['label'] for d in downloads))
        for row in (stage/'bootstrap/packed.sha256').read_text('utf8').splitlines():
            rel=row[66:]
            self.assertEqual(1,sum(any(rel==r or (r.endswith(('/','-')) and rel.startswith(r))
                                       for r in d['roots']) for d in downloads),rel)


if __name__=='__main__':
    unittest.main(argv=[sys.argv[0]],verbosity=2)
