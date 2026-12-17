"""Desktop-only movie destinations. Keep edit data in the project."""
from datetime import datetime
import json
import os
from pathlib import Path
import re

import disk_guard
import project


def _receipts(db):
    root = db.home/'导出'
    if not root.is_dir() or root.resolve() != root:
        return
    for directory in root.iterdir():
        if not re.fullmatch(r'\d{8}-\d{6}-.+', directory.name):
            continue
        try:
            if not directory.is_dir() or directory.resolve(strict=True) != directory:
                continue
            record = directory/'交付.json'
            info = project._check(record, optional=True)
            if not info or info.st_size > 32768:
                continue
            data = json.loads(record.read_text(encoding='utf8'))
            dest = project._local(data['file'])
            if dest.suffix.lower() == '.mp4' and dest.parent.is_dir():
                yield info.st_mtime_ns, dest, data['size']
        except (ValueError, OSError, RuntimeError, KeyError, TypeError):
            continue


def recent(db, *, require_file):
    for timestamp, dest, size in sorted(_receipts(db), reverse=True):
        if require_file:
            try:
                info = project._check(dest, optional=True)
                if not info or not info.st_size or info.st_size != size:
                    continue
            except (ValueError, OSError):
                continue
        return timestamp, dest.parent
    return -1, None


def suggest(db, name, options, now=None):
    import production
    profile = production.output_profile(options)
    folder = recent(db, require_file=False)[1] or db.home.parent
    stamp = (now or datetime.now()).strftime('%Y%m%d-%H%M%S')
    name = re.sub(r'[<>:"/\\|?*]', '_', name).strip()
    return folder/f'{name}_{stamp}_{profile}.mp4'


def selection(db, filename):
    dest = project._local(filename)
    if dest.suffix.lower() != '.mp4':
        raise ValueError('请选择 .mp4 视频文件名')
    if dest.is_relative_to(db.home) and not dest.is_relative_to(db.home/'导出'):
        raise ValueError('请将成片保存到工程素材目录之外或「导出」目录')
    project._check(dest.parent, directory=True)
    disk_guard.check(dest.parent)
    previous = project._file_mark(dest)
    if previous:
        sources = [json.loads(row['data']).get('path') for row in db.query('SELECT data FROM assets')]
        for row in db.query('SELECT path,meta FROM files'):
            sources.append(row['path'])
            sources.append((json.loads(row['meta'] or '{}').get('archive') or {}).get('sourcePath'))
        for source in filter(None, sources):
            if Path(source) == dest or (Path(source).is_file() and Path(source).samefile(dest)):
                raise ValueError('不能覆盖工程使用的原始素材，请换一个文件名')
    return dest, previous


def recheck(db, selected):
    if selection(db, selected[0]) != selected:
        raise ValueError('目标文件已变化，未覆盖。请重新导出。')


def publish(db, selected, archive, movie, cancel):
    """Never transcode to the chosen name. Only replace after verification."""
    dest, previous = selected
    report = movie.parent/'效果报告.json'
    if report.is_file():
        disk_guard.check(archive, report.stat().st_size)
        with report.open('rb') as src, (archive/report.name).open('xb') as dst:
            disk_guard.copy(src, dst, archive)
    size = movie.stat().st_size
    receipt = json.dumps(dict(file=str(dest), size=size), ensure_ascii=False).encode('utf8')
    disk_guard.check(archive, len(receipt))
    still = movie.parent/'封面.png'
    cover = None
    try:
        if still.is_file():
            disk_guard.check(dest.parent)
            # The MP4 overwrite prompt never gives permission to replace a PNG.
            for i in range(1, 10001):
                suffix = '' if i == 1 else f' ({i})'
                candidate = dest.with_name(dest.stem+'-封面'+suffix+'.png')
                try:
                    _new(still, candidate)
                except FileExistsError:
                    continue
                cover = candidate
                break
            if not cover:
                raise ValueError('未找到可用的封面文件名')
        (archive/'交付.json').write_bytes(receipt)
        recheck(db, selected)
        if cancel.is_set():
            raise InterruptedError()
        if previous:
            movie.replace(dest)
        else:
            _new(movie, dest)
    except BaseException:
        if cover:
            cover.unlink(missing_ok=True)
        raise
    return dest, cover


def _new(src, dst):
    if os.name == 'nt':
        src.rename(dst)  # Win32 refuses an existing destination.
    else:
        os.link(src, dst)  # Keep no-clobber semantics on POSIX as well.
