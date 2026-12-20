"""Build the Windows x64 Lite and Full installers from this source tree.

Python 3.11+, Windows PowerShell, .NET Framework 4.6.2+ and NSIS 3.
No npm install, pip install, previous Studio installation or user profile required.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

SRC = Path(__file__).resolve().parent
ROOT = SRC.parent
# The work directory may be a junction to a separate build volume.
WORK_ROOT = (ROOT / 'work').resolve()
WORK = WORK_ROOT / 'v2033'
BUILD = WORK / 'public'
STAGE = BUILD / 'stage'
OUTPUT = ROOT / 'outputs/S3Studio-2.0.33-Lite-Windows-x64.exe'
NATIVE = {
    'Microsoft.Web.WebView2.Core.dll', 'Microsoft.Web.WebView2.WinForms.dll',
    'WebView2Loader.dll', 'WebView2.LICENSE.txt', 'WebView2.NOTICE.txt',
    'WebView2.SOURCE.txt', 'S3Studio2.exe', 'S3Studio2.exe.config'
}
HASHES = {
    'inference/rife425.onnx': 'e3eaff83fa3a7d6418d22e6612b930cd034e66d0648c4020fb56635ef191fb50',
    'rnnoise.wasm': 'b3b67c9eae8f0791aad468c708659e0850bb37b0fb9c8a8666f2d7b0b6869bc4',
}
RUNTIME_LISTS = ('bootstrap/legacy.sha256', 'bootstrap/runtime.sha256')
# The native host, MCP entry points and local HTTP server use the same flat
# application directory as previous releases. Only the source tree is grouped.
APP_FOLDERS = {
    'src/backend': {'.py'},
    'src/ui': {'.html'},
    'src/ui/scripts': {'.js'},
    'src/ui/styles': {'.css'},
    'src/assets': {'.png', '.wasm', '.txt'},
}
REQUIRED = {
    *HASHES, *RUNTIME_LISTS, 'LICENSE', 'THIRD_PARTY.md', 'rnnoise.LICENSE.txt',
    'README.md', 'CHANGELOG.md', 'docs/使用说明.md', 'docs/剪辑工作流.md', 'docs/MCP接入.md',
    'app.py', 'library_host.py', 'mcp_server.py', 'index.html', 'library.html',
    'analysis_devices.py', 'fast_scan.py', 'occlusion.py',
    'cover.py', 'cover.css', 'cover.js', 'shortcuts.js', 'preview_fx.js',
    'movie_output.py', 'output_lock.py', 'disk_guard.py', 'preview_cache.py', 'preview_load.css', 'preview_load.js', 'preview_reader.js', 'preview.js',
    'engine/markers.ts', 'engine/live_next/feed_hint.ts', 'engine/zh-hud.npy',
    'engine/live_next/packed.ts', 'engine/live_next/packed_dml.ts',
    'engine/package-lock.json', 'engine/package.json', 'engine/deno.json', 'engine/LICENSE',
    'engine/live_next/models.ts', 'engine/detect/models/context_small_calibration.json',
    'engine/models_b4/realtime.json', 'engine/temporal/models/hmm.json',
    'bootstrap/prepare.py', 'bootstrap/dialogs.py', 'bootstrap/__init__.py',
    'bootstrap/models.json', 'bootstrap/wheels.json',
    'hit-rays.png', 'ink-map.png', 'schedule-notice.png', 'disconnect-notice.png',
    'connection-error-notice.png', 'squid-spin.png', 'ink-curtain.png',
}


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def nsis(explicit):
    if explicit:
        path = explicit.resolve()
        if not path.is_file():
            raise FileNotFoundError(path)
        return path
    cached = WORK_ROOT / 'studio-dist/nsis/makensis.exe'
    if cached.is_file() and sha(cached) == 'f2b2b7726ac0d4e720dff52bfca11a5518d550fc75ed34a48dc47921527293f0':
        return cached
    for env in ('ProgramFiles(x86)', 'ProgramFiles'):
        if os.getenv(env):
            path = Path(os.environ[env]) / 'NSIS/makensis.exe'
            if path.is_file():
                return path
    system = shutil.which('makensis.exe')
    if system:
        return Path(system).resolve()
    raise FileNotFoundError('Install NSIS 3 from https://nsis.sourceforge.io/Download or pass --nsis PATH_TO_MAKENSIS.EXE')


def collect_sources():
    paths = {name: SRC / name for name in ('LICENSE', 'README.md', 'CHANGELOG.md',
                                           'THIRD_PARTY.md', 'inference/rife425.onnx')}
    reserved = {name.casefold() for name in (*paths, *NATIVE)}
    for folder, extensions in APP_FOLDERS.items():
        for file in (SRC / folder).iterdir():
            if not file.is_file() or file.suffix.lower() not in extensions:
                continue
            if folder == 'src/backend' and file.name in ('migration.py', 'migration_refs.py', 'migration_windows.py'):
                continue  # Independent relocation tool, never part of the editor or patch.
            if file.name.startswith('test_') or file.name.casefold() in reserved:
                raise ValueError('Unexpected or duplicate application file ' + str(file))
            reserved.add(file.name.casefold())
            paths[file.name] = file
    for folder, extensions in {
            'docs': {'.md'},
            'stock': {'.webm', '.png', '.json'},
            'fonts': {'.otf', '.ttf', '.json'},
            'licenses': {'.txt', '.md', '.json', ''},
            'engine': {'.ts', '.json', '.md', '.html'},
            'bootstrap': {'.py', '.json', '.md', '.sha256'}}.items():
        count = 0
        for file in (SRC / folder).rglob('*'):
            rel = file.relative_to(SRC)
            if not file.is_file() or '__pycache__' in rel.parts or 'node_modules' in rel.parts:
                continue
            if file.suffix.lower() in extensions or rel.as_posix() in REQUIRED:
                paths[rel.as_posix()] = file
                count += 1
            elif folder in {'stock', 'fonts', 'licenses'}:
                raise ValueError('Check source asset ' + str(file))
        if not count:
            raise FileNotFoundError('Missing source directory ' + folder)
    missing = REQUIRED.difference(paths)
    if missing:
        raise ValueError('Missing application files: ' + ', '.join(sorted(missing)))
    return paths


def collect():
    paths = collect_sources()
    for name in NATIVE:
        paths[name] = WORK / 'native/dist' / name
    for rel, file in paths.items():
        allowed = WORK / 'native/dist' if rel in NATIVE else SRC
        if not file.is_file() or file.is_symlink() or not file.resolve().is_relative_to(allowed):
            raise ValueError('Missing or unexpected source ' + rel)
        if rel in HASHES and sha(file) != HASHES[rel]:
            raise ValueError('Unexpected asset digest ' + rel)
    return paths


def uninstall_manifest(paths):
    # Enumerate only known installed files. Preserve unrelated files and user data.
    names = set(paths) | {'.runtime-ready', 'bootstrap.log', 'vc_redist.x64.exe',
                          'MicrosoftEdgeWebview2Setup.exe', '组件与构建.md', '剪辑工作流.md',
                          '使用说明.md', 'MCP接入.md', '精剪架构与接口.md', '架构与需求.md',
                          'build.py', 'setup.nsi'}
    for name in RUNTIME_LISTS:
        for row in paths[name].read_text(encoding='utf8').splitlines():
            digest, relative = row.split('  ', 1)
            if (len(digest) != 64 or not relative.startswith(('runtime/', 'lib/', 'inference/', 'engine/', 'bin/'))
                    or '\\' in relative or '..' in Path(relative).parts or any(c in relative for c in '"*:?\r\n')):
                raise ValueError(row)
            if relative in paths:
                raise ValueError('Private runtime file in public payload ' + relative)
            names.add(relative)
    directories = {parent for name in names for parent in Path(name).parents if parent != Path('.')}
    with (BUILD / 'remove.nsh').open('w', encoding='utf-8-sig') as f:
        for path in sorted(names):
            f.write('Delete "$INSTDIR\\' + str(Path(path)).replace('$', '$$') + '"\n')
        for path in sorted(directories, reverse=True):
            f.write('RMDir "$INSTDIR\\' + str(path).replace('$', '$$') + '"\n')


def stage(cache):
    subprocess.run([shutil.which('pwsh.exe') or 'powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'RemoteSigned', '-File',
                    str(SRC / 'native/build.ps1')], check=True)
    from release_payload import assemble, DEV
    sources = collect()
    BUILD.mkdir(exist_ok=True, parents=True)
    binaries = BUILD / 'payload'
    paths, packed = assemble(sources, WORK, cache, WORK/'compiled', binaries)
    for path in binaries.rglob('*'):
        if (path.is_symlink() or not path.resolve().is_relative_to(binaries.resolve())
                or path.is_file() and (path.stat().st_nlink != 1 or
                sha(path) != packed.get(path.relative_to(binaries).as_posix()))):
            raise ValueError('Unexpected offline payload file: '+str(path))
    # Retire previous flat app scripts on upgrades. Never touch user projects.
    with (BUILD/'retire.nsh').open('w', encoding='utf-8-sig') as f:
        for name in sorted(sources):
            if Path(name).suffix in DEV:
                f.write('Delete "$INSTDIR\\' + str(Path(name)).replace('$', '$$') + '"\n')
    STAGE.mkdir(parents=True, exist_ok=True)
    for entry in STAGE.rglob('*'):
        if entry.is_symlink() or not entry.resolve().is_relative_to(STAGE.resolve()) or (
                entry.is_file() and (entry.relative_to(STAGE).as_posix() not in paths or entry.stat().st_nlink != 1)):
            raise ValueError('Use an empty staging directory. Unexpected file ' + str(entry))
    uninstall_manifest(paths)
    manifest = {}
    for rel, file in sorted(paths.items()):
        dest = STAGE / rel
        dest.parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(file, dest)
        manifest[rel] = sha(dest)
        if manifest[rel] != sha(file):
            raise IOError('Staging failed ' + rel)
    (BUILD / 'manifest.json').write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding='utf8')
    shutil.copyfile(SRC / 'native/setup.nsi', BUILD / 'setup.nsi')
    (BUILD / 'native').mkdir(exist_ok=True)
    shutil.copyfile(WORK / 'native/S3Studio2.ico', BUILD / 'native/S3Studio2.ico')
    shutil.copyfile(WORK / 'native/SetupPaths.exe', BUILD / 'native/SetupPaths.exe')
    print(len(paths), 'files staged at', STAGE, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--nsis', type=Path, help='path to makensis.exe')
    parser.add_argument('--cache', type=Path, default=WORK/'archives')
    parser.add_argument('--edition', choices=('lite','full','both'), default='lite')
    parser.add_argument('--output', type=Path, help='filename for a single installer')
    parser.add_argument('--stage', action='store_true', help='only build staging files')
    args = parser.parse_args()
    if not args.stage:
        compiler = nsis(args.nsis)
    stage(args.cache.resolve())
    if args.stage:
        return
    if args.edition == 'both' and args.output:
        parser.error('Use --output with one edition')
    for edition in (('lite', 'full') if args.edition == 'both' else (args.edition,)):
        filename = OUTPUT.name.replace('-Lite-', '-'+edition.title()+'-')
        pack(compiler, (args.output or OUTPUT.with_name(filename)).resolve(), edition)


def pack(compiler, output, edition):
    if output.is_relative_to(BUILD) or output.suffix.lower() != '.exe':
        raise ValueError('Choose an installer .exe path outside the staging directory')
    output.parent.mkdir(exist_ok=True, parents=True)
    subprocess.run([str(compiler), '/INPUTCHARSET', 'UTF8', '/V2', '/DEDITION_'+edition.upper(),
                    '/DOUTPUT_FILE=' + str(output), 'setup.nsi'], cwd=BUILD, check=True)
    digest = sha(output)
    output.with_suffix('.exe.sha256').write_text(f'{digest}  {output.name}\n', encoding='utf8')
    print(output, output.stat().st_size, digest)


if __name__ == '__main__':
    main()

