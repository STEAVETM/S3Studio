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
    return {line[66:]: line[:64] for line in (HERE / 'runtime.sha256').read_text('utf8').splitlines()}


def digest(path, algorithm='sha256'):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, algorithm).hexdigest()


def download(url, part, name, size):
    try:
        with urllib.request.urlopen(url, timeout=45) as source, part.open('xb') as dest:
            if not source.url.startswith('https://'):
                raise ValueError('重定向缺少 HTTPS')
            total = size or int(source.getheader('Content-Length', '0'))
            last = 0
            while chunk := source.read(262144):
                dest.write(chunk)
                if dest.tell() > (size or 150_000_000):
                    raise ValueError('文件过大')
                if time.monotonic() - last > 2:
                    print(f'{name}    {dest.tell()/1048576:.1f} / {total/1048576:.1f} MB', flush=True)
                    last = time.monotonic()
    except urllib.error.URLError:
        # Schannel can retrieve intermediate certificates missing from OpenSSL's store.
        # Still require trusted HTTPS, including redirects, and the same pinned digest.
        curl = Path(os.environ['SystemRoot']) / 'System32/curl.exe'
        if not curl.is_file():
            raise
        print(f'{name}    正在使用 Windows 的 HTTPS 连接重试', flush=True)
        process = subprocess.run([str(curl), '-q', '--proto', '=https', '--proto-redir', '=https',
                                  '--fail', '--silent', '--location', '--connect-timeout', '20',
                                  '--max-time', '900', '--max-filesize', str(size or 150_000_000),
                                  '--output', str(part), url], creationflags=subprocess.CREATE_NO_WINDOW)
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
        return file
    for attempt in range(3):
        try:
            with tempfile.TemporaryDirectory(dir=cache) as temp:
                part = Path(temp) / 'download'
                download(url, part, name, size)
                if digest(part, algorithm) != expected:
                    raise ValueError('摘要不匹配')
                part.replace(file)
                return file
        except (OSError, ValueError) as exc:
            if attempt == 2:
                raise RuntimeError(f'{name} 下载或校验失败，请重试。{exc}') from None
            time.sleep(1 + attempt)


def place(source, target):
    expected = approved()[target.relative_to(ROOT).as_posix()]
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


def prepare(cache):
    wheels = json.loads((HERE / 'wheels.json').read_text('utf8'))
    models = json.loads((HERE / 'models.json').read_text('utf8'))
    packages = json.loads((ROOT / 'engine/package-lock.json').read_text('utf8'))['packages']
    for index, wheel in enumerate(wheels, 1):
        print(f'Python {index}/{len(wheels)}    {wheel["name"]}', flush=True)
        install_wheel(wheel['name'], fetch(wheel['url'], wheel['sha256'], cache, wheel['size']))
    for index, (folder, info) in enumerate(packages.items()):
        if not folder:
            continue
        if not folder.startswith('node_modules/') or not info['integrity'].startswith('sha512-'):
            raise ValueError(folder)
        print(f'npm {index}/{len(packages)-1}    {folder}', flush=True)
        expected = base64.b64decode(info['integrity'][7:], validate=True).hex()
        install_npm(folder, fetch(info['resolved'], expected, cache))
    for index, model in enumerate(models, 1):
        print(f'识别模型 {index}/{len(models)}    {model["name"]}', flush=True)
        file = fetch(model['url'], model['sha256'], cache, model['size'])
        with file.open('rb') as source:
            place(source, target_for(model['path']))


if __name__ == '__main__':
    try:
        prepare(Path(sys.argv[1]))
    except Exception as error:
        print(str(error), flush=True)
        sys.exit(1)

