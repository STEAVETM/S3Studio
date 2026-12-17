"""Free-space checks for project, media, export and temporary writes."""
import math
import os
from pathlib import Path
import shutil
import stat
import threading
import time

GB = 1024**3
_lock = threading.Lock()
_cached = None


class DiskSpaceError(ValueError):
    """A user-visible reason to decline a write without removing existing files."""


def _reserve():
    # Settings may change in a different window/process during a long write.
    # Cache only the preference, never the amount of available space.
    import environment
    global _cached
    profile = os.environ.get('S3STUDIO2_HOME')
    now = time.monotonic()
    with _lock:
        if _cached is None or _cached[0] != profile or now >= _cached[1]:
            value = environment.preferences().get('diskReserveGB', 8)
            if type(value) != int or not 0 <= value <= 1024:
                value = 8
            _cached = profile, now+.4, value
        return _cached[2]


def _target(path):
    # Resolve links before climbing. A junction or mounted directory can put
    # the actual write on a different volume from the supplied drive letter.
    target = Path(path).resolve()
    while True:
        try:
            info = target.stat()
        except (FileNotFoundError, NotADirectoryError):
            if target == target.parent:
                raise
            target = target.parent
            continue
        if not stat.S_ISDIR(info.st_mode):
            target = target.parent
        return target, info.st_dev or target.anchor


def _amount(size):
    for unit, label in ((GB, 'GB'), (1024**2, 'MB'), (1024, 'KB')):
        if size >= unit:
            return f'{(size*100//unit)/100:.2f} {label}'
    return f'{size} 字节'


def _risk(path, reserve, required, seen):
    try:
        directory, device = _target(path)
        if device in seen:
            return ''
        seen.add(device)
        free = shutil.disk_usage(directory).free
    except (OSError, RuntimeError, ValueError):
        return f'无法检查磁盘可用空间 · {path}，请确认磁盘已连接且目录可访问。'
    if free-required >= reserve*GB:
        return ''
    drive = directory.drive or str(directory)
    reason = f'预计写入 {_amount(required)} 后将低于' if required else '已低于'
    return (f'磁盘空间不足 · {drive} 当前可用 {_amount(free)}，{reason}预留的 {reserve} GB。'
            '请先释放空间，或在首选项中调整磁盘预留空间。')


def check(path, required=0):
    """Raise before a write that would cross the reserve, measured in bytes."""
    if type(required) not in (int, float) or required < 0 or not math.isfinite(required):
        raise ValueError('预计写入字节数无效')
    reserve = _reserve()
    if reserve:
        message = _risk(path, reserve, math.ceil(required), set())
        if message:
            raise DiskSpaceError(message)


def copy(src, dst, path):
    """Recheck long imports even when another app is filling the same volume."""
    while data := src.read(1024**2):
        check(path, len(data))
        dst.write(data)


def warning(paths):
    """One warning per affected volume, with no filesystem modifications."""
    reserve = _reserve()
    if not reserve:
        return ''
    if isinstance(paths, (str, os.PathLike)):
        paths = (paths,)
    seen = set()
    messages = (_risk(path, reserve, 0, seen) for path in paths if path)
    return '\n'.join(message for message in messages if message)
