"""Automatic full recording storage. No project lock or video decoder is required."""
from contextlib import contextmanager
from contextvars import ContextVar
import ctypes
import errno
import hashlib
import os
from pathlib import Path
import shutil
import tempfile
import threading
import time

import environment
import disk_guard
import shared_catalog as catalog


_owner=ContextVar('recording_owner',default=None)
_timing=ContextVar('archive_timing',default=None)
_publishing=ContextVar('publishing_recording',default=False)


def owner(db,i):
    # A copied project or a moved database cannot authorize deletion for its parent.
    return catalog._key(str(db.home)+'|'+str(getattr(db,'project_id',''))+'|'+str(i))


@contextmanager
def analysis_owner(db,i):
    token=_owner.set(owner(db,i))
    clock=_timing.set(lambda stage,value:db.timing(i,stage,value))
    try:yield
    finally:
        _timing.reset(clock)
        _owner.reset(token)


@contextmanager
def publication():
    # Saving a selection uses the analysis path, not a new user-selected original.
    token=_publishing.set(True)
    try:yield
    finally:_publishing.reset(token)


def keep_original(path):
    """Permanently protect a managed file selected as input in its own right."""
    path=Path(path)
    if path.parent.name!='原录像' or not (environment.shared_index()/'catalog.db').exists():return
    disk_guard.check(environment.shared_index())
    with catalog._open() as c,c:
        c.execute('BEGIN IMMEDIATE')
        if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='recording_copies'").fetchone():
            c.execute('''UPDATE recording_copies SET protected=1 WHERE source IN
                         (SELECT id FROM files WHERE path=? COLLATE NOCASE)''',(str(path),))


def _check(cancel):
    if cancel and cancel():
        raise ValueError('已取消原片归档')


def _status(path):
    info=path.lstat()
    if not catalog._file(info) or not info.st_size:
        raise ValueError('原录像不能为空、链接或重定向文件')
    return info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns


def _hash(file,cancel,output=None,destination=None):
    digest=hashlib.sha256()
    report=_timing.get()
    if report:
        total=max(1,os.fstat(file.fileno()).st_size)
        stage='归档复制' if output is not None else '归档校验'
        report(stage,0)
        done=0
    while True:
        _check(cancel)
        chunk=file.read(4*1024*1024)
        if not chunk:break
        digest.update(chunk)
        if output is not None:
            disk_guard.check(destination,len(chunk))
            output.write(chunk)
        if report:
            done+=len(chunk)
            report(stage,done/total)
    return digest.hexdigest()


def _stable(path,before,stamp):
    if _status(path)!=before or catalog._fingerprint(path)[0]!=stamp:
        raise ValueError('原录像已变化，请等待录制完成再重试')


@contextmanager
def _reader(path):
    # Keep the original open without sharing write/delete for the entire copy.
    if os.name=='nt':
        import msvcrt
        kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        kernel.CreateFileW.restype=ctypes.c_void_p
        h=kernel.CreateFileW(str(path),0x80000000,1,None,3,128,None)
        if h==ctypes.c_void_p(-1).value:
            raise ValueError('原录像仍在写入或无法读取，请检查文件')
        try:fd=msvcrt.open_osfhandle(h,os.O_RDONLY|os.O_BINARY)
        except Exception:
            kernel.CloseHandle(ctypes.c_void_p(h))
            raise
        stream=os.fdopen(fd,'rb')
    else:
        stream=path.open('rb')
    with stream:yield stream


_lock=threading.Lock()


@contextmanager
def _exclusive(digest,cancel):
    # Separate agents and desktop windows may archive the same content together.
    if os.name=='nt':
        kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        kernel.CreateMutexW.restype=ctypes.c_void_p
        handle=ctypes.c_void_p(kernel.CreateMutexW(None,False,'Local\\S3Archive-'+digest))
        if not handle:raise ctypes.WinError(ctypes.get_last_error())
        try:
            while True:
                _check(cancel)
                wait=kernel.WaitForSingleObject(handle,200)
                if wait in (0,128):break
                if wait!=258:raise ValueError('暂时无法锁定归档目录')
            try:yield
            finally:kernel.ReleaseMutex(handle)
        finally:kernel.CloseHandle(handle)
    else:
        while not _lock.acquire(timeout=.2):_check(cancel)
        try:yield
        finally:_lock.release()


def _valid_path(path):
    if (not path.is_absolute() or '..' in path.parts or path.drive.startswith('\\')
            or os.name=='nt' and (':' in str(path)[2:] or
                any(part.endswith((' ','.')) or Path(part).is_reserved() for part in path.parts[1:]))):
        raise ValueError('请选择本机磁盘上的有效文件或目录')


def _mkdir(folder):
    _valid_path(folder)
    if folder.parent==folder:raise ValueError('请勿使用磁盘根目录')
    for parent in [*reversed(folder.parents),folder]:
        if parent.parent==parent:continue
        parent.mkdir(exist_ok=True)
        catalog._directory(parent)


def trusted(path,allowed):
    """A headless media grant covers this exact archived recording only."""
    path=Path(path)
    if not allowed:return False
    try:
        _valid_path(path)
        with catalog._open() as c:
            if not catalog._has_archives(c):return False
            rows=c.execute('''SELECT f.path,f.stamp,o.path AS origin FROM recording_origins o
                   JOIN files f ON f.id=o.source AND o.stamp=f.stamp
                   WHERE f.path=? COLLATE NOCASE AND NOT f.missing''',(str(path),)).fetchall()
        for row in rows:
            origin=Path(row['origin'])
            if Path(row['path'])!=path or '..' in origin.parts:continue
            if any(origin.is_relative_to(root) for root in allowed):
                catalog._directory(path.parent)
                return catalog._fingerprint(path)[0]==row['stamp']
    except (ValueError,OSError):
        pass
    return False


def _candidates(source,digest,directory):
    for n in range(1000):
        suffix='' if not n else ' · '+digest[:12]+('' if n==1 else '-'+str(n))
        yield directory/(source.stem[:100]+suffix+source.suffix)


def _existing(folder,digest,cancel,source,size,allowed):
    with catalog._open() as c:
        matches=[]
        if catalog._has_archives(c):
            matches=c.execute('''SELECT DISTINCT f.path,f.stamp,o.path!=f.path AS copied FROM recording_origins o
                     JOIN files f ON f.id=o.source AND o.stamp=f.stamp WHERE o.digest=?''',(digest,)).fetchall()
    candidates={Path(r['path']):r['stamp'] for r in matches if r['copied'] or allowed is None
                or any(Path(r['path']).is_relative_to(root) for root in allowed)}
    # Recover complete files left by a crash between rename and SQLite commit.
    # Check only deterministic destination names; never walk the target folder.
    directory=folder/'原录像'
    try:catalog._directory(directory)
    except FileNotFoundError:pass
    else:
        for target in _candidates(source,digest,directory):
            if not target.exists():break
            candidates.setdefault(target,None)
    for candidate,expected in candidates.items():
        if not candidate.is_relative_to(folder) or '..' in candidate.parts:continue
        try:
            _valid_path(candidate)
            catalog._directory(candidate.parent)
            status=_status(candidate)
            if status[2]!=size or expected and catalog._fingerprint(candidate)[0]!=expected:continue
            with _reader(candidate) as stream:
                if _hash(stream,cancel)==digest and _status(candidate)==status:
                    return candidate
        except (OSError,ValueError):
            _check(cancel)


def _copy(source,stream,before,stamp,digest,folder,cancel):
    directory=folder/'原录像'
    disk_guard.check(directory,before[2])
    _mkdir(directory)
    if shutil.disk_usage(directory).free<before[2]:
        raise ValueError('素材库磁盘空间不足，无法归档完整原录像')
    fd,name=tempfile.mkstemp(dir=directory,prefix='.s3-',suffix='.part')
    temp=Path(name)
    try:
        with os.fdopen(fd,'wb') as output:
            stream.seek(0)
            if _hash(stream,cancel,output,temp)!=digest:raise ValueError('归档期间原录像已变化')
            output.flush()
            os.fsync(output.fileno())
        _stable(source,before,stamp)
        disk_guard.check(directory)
        if _status(temp)[2]!=before[2]:raise ValueError('录像复制不完整')
        os.utime(temp,ns=(time.time_ns(),before[3]))
        identity=catalog.file_identity(temp.lstat())
        for target in _candidates(source,digest,directory):
            _check(cancel)
            catalog._directory(directory)
            try:
                # Atomic, no overwrite. Keep partial files out of scans.
                if os.name=='nt':temp.rename(target)
                else:
                    os.link(temp,target)
                    temp.unlink()
                return target,identity
            except FileExistsError:continue
        raise ValueError('同名录像过多，请检查归档目录')
    finally:
        temp.unlink(missing_ok=True)


def archive(path,*,stamp=None,allowed=None,cancel=None):
    """Return the actual media path and stamp, which can differ after deduplication."""
    source=Path(path)
    _valid_path(source)
    if catalog.KINDS.get(source.suffix.lower())!='video':
        raise ValueError('请选择支持的录像文件')
    if allowed is not None and not any(source.is_relative_to(p) for p in allowed) and not trusted(source,allowed):
        raise ValueError('原片不在允许访问的目录内')
    settings=environment.preferences()
    managed=settings.get('autoArchive',True)
    folder=Path(settings['sharedFolder']) if managed else source.parent
    _valid_path(folder)
    _check(cancel)
    disk_guard.check(settings['sharedIndex'])
    if managed:disk_guard.check(folder)
    try:
        catalog._directory(source.parent)
        before=_status(source)
        with _reader(source) as stream:
            actual=catalog._fingerprint(source)[0]
            if stamp is not None and stamp!=actual:raise ValueError('原录像已变化，请重新确认')
            def register(target,digest,copied,identity=None):
                _check(cancel)
                _stable(source,before,actual)
                current=environment.preferences()
                if any(settings.get(k)!=current.get(k) for k in ('sharedFolder','sharedIndex','autoArchive')):
                    raise ValueError('归档设置已更改，请重试')
                disk_guard.check(current['sharedIndex'])
                result=catalog.register_recording(target,folder,catalog._fingerprint(target)[0],
                                                    source,actual,digest,managed=managed,
                                                    owner=_owner.get(),identity=identity,publishing=_publishing.get())
                return dict(path=result['path'],stamp=result['stamp'],id=result['id'],
                            revision=result['revision'],copied=copied,managed=managed)
            if not managed:
                return register(source,'',False)
            if source.is_relative_to(folder):
                with catalog._open() as c:
                    known=catalog._has_archives(c) and c.execute('''SELECT o.digest FROM recording_origins o
                        JOIN files f ON f.id=o.source WHERE f.path=? COLLATE NOCASE AND o.stamp=? LIMIT 1''',
                        (str(source),actual)).fetchone()
                return register(source,known[0] if known else _hash(stream,cancel),False)
            digest=_hash(stream,cancel)
            with _exclusive(digest,cancel):
                _stable(source,before,actual)
                target=_existing(folder,digest,cancel,source,before[2],allowed)
                if target:return register(target,digest,False)
                target,identity=_copy(source,stream,before,actual,digest,folder,cancel)
                return register(target,digest,True,identity)
    except OSError as exc:
        if exc.errno==errno.ENOSPC:raise ValueError('素材库磁盘空间不足，无法归档完整原录像') from exc
        raise ValueError('原录像失联或归档目录无法访问 · '+source.name) from exc
