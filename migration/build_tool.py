"""Build the offline x64 migration executable using a verified public/ staging tree."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
NAME = 'S3Studio-Migrate-2.0.31-2.0.32-Windows-x64.exe'
RUNTIME = (
    'python.exe', 'python312._pth', 'python312.dll', 'python3.dll',
    'vcruntime140.dll', 'vcruntime140_1.dll', '_sqlite3.pyd', 'sqlite3.dll',
    '_ctypes.pyd', 'libffi-8.dll', '_uuid.pyd', 'LICENSE.txt',
)
MODULES = ('environment', 'analysis_devices', 'catalog', 'managed_media',
           'project', 'shared_catalog', 'disk_guard')
SOURCES = ('migration.py', 'migration_refs.py', 'migration_windows.py')


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def regular(path):
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or
            info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT or path.resolve() != path):
        raise ValueError(f'Unsafe input: {path}')
    return path


def copy_checked(root, manifest, name, dest):
    data = regular(root / name).read_bytes()
    if hashlib.sha256(data).hexdigest() != manifest[name]:
        raise ValueError(f'Checksum mismatch: {name}')
    with dest.open('xb') as f:
        f.write(data)


def package(public, work):
    """Compile with the very same embedded interpreter and stdlib we distribute."""
    stage = public / 'stage'
    checks = json.loads(regular(public / 'manifest.json').read_bytes())
    files = work / 'files'
    files.mkdir()
    packed = work / 'packed.sha256'
    copy_checked(stage, checks, 'bootstrap/packed.sha256', packed)
    runtime = {line[66:]: line[:64] for line in packed.read_text('utf8').splitlines()}
    for name in RUNTIME:
        copy_checked(public / 'payload', runtime, 'runtime/' + name, files / name)
    copy_checked(stage, checks, 'bootstrap/python312.zip', files / 'python312.zip')
    copy_checked(stage, checks, 'LICENSE', files / 'S3Studio-LICENSE.txt')
    copy_checked(stage, checks, 'THIRD_PARTY.md', files / 'THIRD_PARTY.md')
    for module in MODULES:
        name = module + '.pyc'
        copy_checked(stage, checks, name, files / name)
    sources = {name: str(regular(REPO / 'src/backend' / name)) for name in SOURCES}
    inputs = work / 'compile.json'
    inputs.write_text(json.dumps(sources), encoding='utf8')
    subprocess.run([files / 'python.exe', '-I', '-B', '-X', 'utf8', REPO / 'compile_modules.py',
                    inputs, files], cwd=files, check=True)
    names = sorted(p.name for p in files.iterdir())
    expected = {*RUNTIME, 'python312.zip', 'S3Studio-LICENSE.txt', 'THIRD_PARTY.md',
                *(m + '.pyc' for m in MODULES), *(s + 'c' for s in SOURCES)}
    if set(names) != expected:
        raise ValueError('Unexpected migration payload')
    archive = work / 'worker.zip'
    with zipfile.ZipFile(archive, 'x', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for name in names:
            z.write(regular(files / name), name)
        z.writestr('sha256', ''.join(sha(files / name) + '  ' + name + '\n' for name in names))
    (work / 'Payload.cs').write_text(
        'namespace S3Studio { internal static class Payload { internal const string SHA256 = "'
        + sha(archive) + '"; } }\n', encoding='ascii')
    return archive


def compile_program(public, work, output, entry, sources, target='winexe'):
    csc = Path(os.environ['WINDIR']) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    args = [csc, '/nologo', '/codepage:65001', '/platform:x64', '/optimize+', '/target:' + target,
            '/main:' + entry, '/out:' + str(output),
            '/r:System.Drawing.dll', '/r:System.Windows.Forms.dll', '/r:System.Web.Extensions.dll',
            '/r:System.IO.Compression.dll', '/resource:worker.zip,S3Studio.Worker',
            '/win32icon:' + str(regular(public / 'native/S3Studio2.ico')),
            '/win32manifest:' + str(REPO / 'native/app.manifest'),
            HERE / 'Worker.cs', work / 'Payload.cs', *sources]
    subprocess.run(args, cwd=work, check=True)


def build(public, out):
    if out.is_relative_to(public):
        raise ValueError('Use an output directory outside the staging tree')
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        work = Path(tmp)
        package(public, work)
        compile_program(public, work, work / NAME, 'S3Studio.Launcher',
                        [HERE / 'MigrationWindow.cs', HERE / 'Launcher.cs'])
        exe = out / NAME
        (work / NAME).replace(exe)
        digest = sha(exe)
        exe.with_suffix('.exe.sha256').write_text(f'{digest}  {NAME}\n', encoding='ascii')
        print(exe, exe.stat().st_size, digest)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('public', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    options = parser.parse_args()
    build(options.public.resolve(), options.out.resolve())
