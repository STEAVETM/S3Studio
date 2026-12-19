"""Windows integration test: packaged python -I -B -X utf8 test_analyzer_cache.py STAGE SCRATCH."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from contextlib import closing
from unittest.mock import patch

stage, scratch = (Path(arg).resolve() for arg in sys.argv[1:])
sys.path.insert(0, str(stage))
scratch.mkdir(parents=True, exist_ok=True)


def refused(path, file):
    try:
        with closing(project.Project(path)):
            raise AssertionError('accepted unsafe link')
    except ValueError as exc:
        assert file.name in str(exc), exc
    assert file.stat().st_nlink > 1
    file.unlink()


def run(root):
    # Never link an installed executable into a test project.
    exe = root/'deno.exe'
    shutil.copyfile(library.DENO, exe)
    clip = root/'clip.mp4'
    subprocess.run([str(library.FF), '-v', 'error', '-nostdin', '-f', 'lavfi', '-i',
                    'testsrc2=s=1920x1080:r=30:d=30', '-c:v', 'libx264', '-threads', '3',
                    '-preset', 'ultrafast', '-movflags', '+frag_keyframe+empty_moov',
                    '-pix_fmt', 'yuv420p', str(clip)], check=True)
    manifest = root/'sample'/'sample.s3proj'
    with closing(project.Project(manifest, create=True)) as p:
        home = p.home
        db = library.Library(home, offline=True)
        with closing(db.db):
            job = db.enqueue(clip)
            db.update(job, status='识别中', meta=dict(duration=30))
            db.star(job, 1)
            # Exercise the normal and growing-file paths with no system Node.
            with patch.object(library, 'DENO', exe):
                for pipe in (False, True):
                    print('Scanning', 'stream' if pipe else 'file', flush=True)
                    assert db.scan(job, clip, pipe) > 29
                    assert not (home/'deno').exists()
            db.update(job, status='已完成')
            events = db.query('SELECT * FROM events ORDER BY id')
            assert events
    assert any((root/'profile'/'Cache').rglob('node.exe'))
    assert not list(home.rglob('node.exe'))
    with closing(project.Project(manifest)):
        pass
    print('PASS offline and live scans without system Node, reopen', flush=True)

    # The persistent cache of older releases was a second name for Deno.
    old = home/'deno'/'node_compat_bin'/'node.exe'
    old.parent.mkdir(parents=True)
    os.link(exe, old)
    with closing(project.Project(manifest)):
        assert not old.exists()
        with closing(library.Library(home, offline=True).db) as con:
            assert [dict(row) for row in con.execute('SELECT * FROM events ORDER BY id')] == events
    with exe.open('rb') as f:
        assert hashlib.file_digest(f, 'sha256').hexdigest() == project._LEGACY_DENO_SHA256
    with closing(project.Project(manifest)):
        pass
    print('PASS legacy shim retired once, executable and markers preserved', flush=True)

    for wrong in (home/'node.exe', p.autosave/'deno'/'node_compat_bin'/'node.exe',
                  old.with_name('other.exe')):
        wrong.parent.mkdir(exist_ok=True, parents=True)
        os.link(exe, wrong)
        refused(manifest, wrong)
    fake = root/'unrelated.bin'
    with fake.open('wb') as f:
        f.truncate(exe.stat().st_size)
    os.link(fake, old)
    refused(manifest, old)
    assert fake.exists()
    shutil.copyfile(exe, old)
    with closing(project.Project(manifest)):
        assert old.exists() and old.stat().st_nlink == 1
    print('PASS reject impostor, wrong path, AutoSave and wrong name, keep single-link file')


with tempfile.TemporaryDirectory(dir=scratch) as temp:
    root = Path(temp)
    with patch.dict(os.environ, S3STUDIO2_HOME=str(root/'profile'),
                    PATH=str(Path(os.environ['SystemRoot'])/'System32')):
        assert not shutil.which('node.exe')
        import project, library
        run(root)
