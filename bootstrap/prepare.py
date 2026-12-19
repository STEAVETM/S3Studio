"""Acquire the pinned archives into a private cache. Never execute install hooks."""
import base64
import functools
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


@functools.cache
def approved():
    manifest = HERE / 'packed.sha256'
    if not manifest.is_file():
        manifest = HERE / 'runtime.sha256'
    return {line[66:]: line[:64] for line in manifest.read_text('utf8').splitlines()}


def progress(name, phase, received=0):
    print(f'@component\t{name}\t{phase}\t{received}', flush=True)


def digest(path, algorithm='sha256'):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, algorithm).hexdigest()


def download(url, part, name, size):
    try:
        with urllib.request.urlopen(url, timeout=45) as source, part.open('xb') as dest:
            if not source.url.startswith('https://'):
                raise ValueError('重定向缺少 HTTPS')
            progress(name, '下载中')
            last = 0
            while chunk := source.read(262144):
                dest.write(chunk)
                if dest.tell() > (size or 150_000_000):
                    raise ValueError('文件过大')
                if time.monotonic() - last >= .15:
                    progress(name, '下载中', dest.tell())
                    last = time.monotonic()
    except urllib.error.URLError:
        # Schannel can retrieve intermediate certificates missing from OpenSSL's store.
        # Still require trusted HTTPS, including redirects, and the same pinned digest.
        curl = Path(os.environ['SystemRoot']) / 'System32/curl.exe'
        if not curl.is_file():
            raise
        progress(name, '切换下载线路')
        process = subprocess.Popen([str(curl), '-q', '--proto', '=https', '--proto-redir', '=https',
                                  '--fail', '--silent', '--location', '--connect-timeout', '20',
                                  '--max-time', '900', '--max-filesize', str(size or 150_000_000),
                                  '--output', str(part), url], creationflags=subprocess.CREATE_NO_WINDOW)
        while process.poll() is None:
            try:
                progress(name, '下载中', part.stat().st_size)
            except FileNotFoundError:
                pass
            time.sleep(.2)
        if process.returncode:
            raise OSError(f'Windows HTTPS 下载失败，curl 退出码 {process.returncode}')


def fetch(url, expected, cache, size=None):
    if not url.startswith('https://'):
        raise ValueError('仅支持 HTTPS 下载')
    name = url.rsplit('/', 1)[1]
    if Path(name).name != name or not name:
        raise ValueError(name)
    algorithm = 'sha512' if len(expected) == 128 else 'sha256'
    cache.mkdir(parents=True, exist_ok=True)
    file = cache / name
    if file.is_file() and digest(file, algorithm) == expected:
        progress(name, '使用缓存', file.stat().st_size)
        return file
    for attempt in range(3):
        try:
            with tempfile.TemporaryDirectory(dir=cache) as temp:
                part = Path(temp) / 'download'
                progress(name, '正在连接' if attempt == 0 else f'重试 {attempt}/2')
                download(url, part, name, size)
                if size and part.stat().st_size != size:
                    raise ValueError('下载长度不符')
                progress(name, '校验中', part.stat().st_size)
                if digest(part, algorithm) != expected:
                    raise ValueError('摘要不匹配')
                part.replace(file)
                return file
        except (OSError, ValueError) as exc:
            if attempt == 2:
                raise RuntimeError(f'{name} 下载或校验失败，请重试。{exc}') from None
            time.sleep(1 + attempt)


def place(source, target):
    # Production installs extract only pinned binary/data files from each archive.
    expected = approved().get(target.relative_to(ROOT).as_posix())
    if expected is None:
        return
    if target.is_file() and digest(target) == expected:
        return
    target.parent.mkdir(exist_ok=True, parents=True)
    file = None
    try:
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as out:
            file = Path(out.name)
            shutil.copyfileobj(source, out)
        if digest(file) != expected:
            raise ValueError(f'{target.name} 解压后摘要不匹配')
        file.replace(target)
    finally:
        if file is not None:
            file.unlink(missing_ok=True)


def target_for(name):
    path = Path(name)
    if path.anchor or '..' in path.parts or ':' in name or chr(92) in name:
        raise ValueError(name)
    target = ROOT / path
    if not target.resolve().is_relative_to(ROOT):
        raise ValueError(name)
    return target


def install_wheel(wheel, file):
    with zipfile.ZipFile(file) as archive:
        for member in archive.infolist():
            if member.is_dir():
                continue
            name = member.filename
            target = 'lib/' + name
            if wheel.startswith('imageio_ffmpeg-'):
                if name != 'imageio_ffmpeg/binaries/ffmpeg-win-x86_64-v9.0.2.exe':
                    continue
                target = 'bin/ffmpeg.exe'
            elif wheel.startswith(('onnxruntime_directml-', 'packaging-')):
                if wheel.startswith('onnxruntime_directml-') and not (
                        name.startswith('onnxruntime/capi/') or
                        name.startswith('onnxruntime') and name.count('/') == 1):
                    continue
                target = 'inference/' + name
            with archive.open(member) as source:
                place(source, target_for(target))


def install_npm(folder, file):
    with tarfile.open(file, mode='r:gz') as archive:
        for member in archive:
            if not member.isfile():
                continue
            if not member.name.startswith('package/'):
                raise ValueError(member.name)
            name = member.name[8:]
            if folder == 'node_modules/onnxruntime-node' and name.startswith('bin/') and not name.startswith('bin/napi-v6/win32/x64/'):
                continue
            with archive.extractfile(member) as source:
                place(source, target_for('engine/' + folder + '/' + name))


def jobs():
    for wheel in json.loads((HERE / 'wheels.json').read_text('utf8')):
        yield 'wheel', wheel['url'], wheel['sha256'], wheel['name']
    packages = json.loads((ROOT / 'engine/package-lock.json').read_text('utf8'))['packages']
    for folder, info in packages.items():
        if not folder:
            continue
        if not folder.startswith('node_modules/') or not info['integrity'].startswith('sha512-'):
            raise ValueError(folder)
        yield 'npm', info['resolved'], base64.b64decode(info['integrity'][7:], validate=True).hex(), folder
    for model in json.loads((HERE / 'models.json').read_text('utf8')):
        yield 'model', model['url'], model['sha256'], model['path']


def members(item):
    for path, expected in approved().items():
        if any(path == root or (root.endswith(('/', '-')) and path.startswith(root))
               for root in item['roots']):
            yield target_for(path), expected


def prepare(cache):
    plan = {item['file']: item for item in json.loads((HERE / 'downloads.json').read_text('utf8'))}
    for kind, url, expected, target in jobs():
        name = url.rsplit('/', 1)[1]
        if name not in plan:  # Build-only package, already compiled into the app.
            continue
        item = plan[name]
        files = list(members(item))
        if not files:
            continue
        if all(path.is_file() and digest(path) == check for path, check in files):
            progress(name, '本机已就绪', item['size'])
            continue
        file = fetch(url, expected, cache, item['size'])
        progress(name, '安装中', item['size'])
        if kind == 'wheel':
            install_wheel(target, file)
        elif kind == 'npm':
            install_npm(target, file)
        else:
            with file.open('rb') as source:
                place(source, target_for(target))
        if any(not path.is_file() or digest(path) != check for path, check in files):
            raise ValueError(f'{name} 安装校验失败')
        progress(name, '已完成', item['size'])


if __name__ == '__main__':
    try:
        prepare(Path(sys.argv[1]))
    except Exception as error:
        print(str(error), flush=True)
        sys.exit(1)

