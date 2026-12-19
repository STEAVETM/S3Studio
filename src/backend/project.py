"""S3 Studio 2 project storage. No engine imports, observers, global settings or worker startup."""
from __future__ import annotations
import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import tempfile
import threading
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import disk_guard

SCHEMA = 2
BACKUP_LIMIT = 5
LOCK = '.s3studio.lock'
FOLDERS = ('音乐', '待导入', '导出', 'thumbs', '波形')
AUDIO = {'.mp3', '.wav', '.flac', '.m4a', '.aac', '.ogg', '.opus'}
ID = re.compile('[a-f0-9]{32}')
CORE = {
    'files': 'id path stamp status progress meta error',
    'events': 'id job k t raw battle side evidence pts',
    'choices': 'id data',
    'preferences': 'key value',
}
EXTRA = {
    'soundtracks': 'id data',
    'revisions': 'id created label body',
    'assets': 'id data',
    'sequences': 'id parent created label body',
}

def _now():
    return datetime.now(timezone.utc).isoformat(timespec='microseconds')

def _check_stat(path, s, directory=False):
    if stat.S_ISLNK(s.st_mode) or getattr(s, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f'工程不支持链接或重定向 · {path.name}')
    if directory:
        if not stat.S_ISDIR(s.st_mode):
            raise ValueError(f'需要文件夹 · {path.name}')
    elif not stat.S_ISREG(s.st_mode) or s.st_nlink != 1:
        raise ValueError(f'需要独立普通文件 · {path.name}')
    return s

def _check(path, directory=False, optional=False):
    try:
        s = path.lstat()
    except FileNotFoundError:
        if optional:
            return None
        raise ValueError(f'缺少工程文件或目录 · {path.name}') from None
    return _check_stat(path, s, directory)

def _local(path):
    # Check lexical components before resolving: Win32 normalizes trailing dots, device
    # names and alternate streams differently from pathlib.
    try:
        p = Path(path)
    except TypeError:
        raise ValueError('请提供有效的本机文件路径') from None
    if not p.is_absolute() or (os.name == 'nt' and not re.fullmatch('[A-Za-z]:', p.drive)):
        raise ValueError('请使用本机磁盘的绝对路径')
    for name in p.parts[1:]:
        if (name in ('.', '..') or name.endswith(('.', ' ')) or name != name.strip()
                or any(ord(c) < 32 or c in r'<>:"/\|?*' for c in name)
                or re.fullmatch(r'CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:LPT|COM)[0-9¹²³]', name.split('.')[0].rstrip(), re.I)):
            raise ValueError('路径包含保留名称或无效字符')
    for parent in reversed(p.parents):
        _check(parent, directory=True, optional=True)
    return p

def _path(path):
    p = _local(path)
    if (p.suffix.lower() != '.s3proj' or not p.stem.strip(' .') or len(p.stem) > 160
            or p.stem.endswith((' ', '.'))):
        raise ValueError('请选择有效的 .s3proj 工程文件')
    return p

def _object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError('工程清单存在重复字段')
    return obj

def _read(p):
    if _check(p).st_size > 8192:
        raise ValueError('工程清单过大')
    try:
        with p.open('rb') as f:
            obj = json.loads(f.read(8193).decode('utf-8-sig'), object_pairs_hook=_object)
        if (not isinstance(obj, dict) or set(obj) != {'schema', 'id', 'name', 'created'}
                or type(obj['schema']) != int or obj['schema'] != SCHEMA
                or not ID.fullmatch(obj['id']) or not isinstance(obj['name'], str)
                or not 0 < len(obj['name'].strip()) <= 160 or len(obj['name']) > 160
                or any(ord(c) < 32 or c in '/\\:' for c in obj['name'])
                or datetime.fromisoformat(obj['created']).tzinfo is None):
            raise ValueError
        obj['name'].encode('utf-8')
        return obj
    except (TypeError, ValueError, RecursionError, OverflowError):
        raise ValueError('工程清单格式无效或版本不兼容') from None

def _info(p, doc):
    return dict(doc, path=str(p), home=str(p.parent / 'Library'))

def describe(path):
    """Read the manifest only, even while the project is open elsewhere."""
    try:
        p = _path(path)
        return _info(p, _read(p))
    except OSError as e:
        raise ValueError(f'无法读取工程清单 · {e.strerror}') from e

def _lock(path, new):
    # Windows CRT byte-range locks extend beyond EOF, so the file stays empty.
    # The kernel releases the lock if the host is terminated.
    flags = os.O_RDWR | os.O_CREAT | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0)
    _check(path, optional=True)
    try:
        fd = os.open(path, flags | (os.O_EXCL if new else 0), 0o600)
    except FileExistsError:
        raise ValueError('工程目录已被使用，请另选空目录') from None
    try:
        _check_stat(path, os.fstat(fd))
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fd
    except Exception as e:
        os.close(fd)
        if isinstance(e, OSError):
            raise ValueError('工程已被占用，请先关闭其他窗口或后台工程') from e
        raise

# Pinned Windows runtime shipped through 2.0.27. This must not follow future
# runtime upgrades: the old hard link can outlive its original installation.
_LEGACY_DENO_SHA256 = '0c4af03c7512cd49fb3133539a75d4df13359ea4dc60fbf0029c8303ec061b88'

def _retire_deno_link(home):
    """Drop only the verified, disposable old node shim under the project lock."""
    if os.name != 'nt':
        return
    folder = home
    for name in ('deno', 'node_compat_bin'):
        folder = folder / name
        if _check(folder, directory=True, optional=True) is None:
            return
    shim = folder / 'node.exe'
    try:
        s = shim.lstat()
    except FileNotFoundError:
        return
    if (not stat.S_ISREG(s.st_mode) or s.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or s.st_nlink < 2 or s.st_size != 101419296):
        return
    with shim.open('rb') as f:
        if (not os.path.samestat(s, os.fstat(f.fileno()))
                or hashlib.file_digest(f, 'sha256').hexdigest() != _LEGACY_DENO_SHA256):
            return
    current = shim.lstat()
    if os.path.samestat(s, current) and current.st_nlink > 1:
        shim.unlink()

def _tree(root):
    """Reject existing redirections, including SQLite sidecars and cached outputs."""
    _check(root, directory=True)
    pending = [root]
    while pending:
        with os.scandir(pending.pop()) as entries:
            for ent in entries:
                # On Windows DirEntry.stat has no link count. Use lstat for hard links.
                s = os.lstat(ent.path)
                sub = stat.S_ISDIR(s.st_mode)
                _check_stat(Path(ent.path), s, sub)
                if sub:
                    pending.append(ent.path)

def _file_mark(p):
    s = _check(p, optional=True)
    return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns) if s else None

def _stamp(p):
    s = p.stat()
    with p.open('rb') as f:
        tag = hashlib.sha256(f.read(65536)).hexdigest()[:16]
    return f'{s.st_size}-{s.st_mtime_ns}-{tag}'

def _song(m, uid):
    if (not isinstance(uid, str) or not ID.fullmatch(uid) or not isinstance(m, dict)
            or m.get('id') != uid or m.get('ext') not in AUDIO or not isinstance(m.get('stamp'), str)):
        raise ValueError('配乐登记信息无效')
    return Path('音乐') / uid / ('source' + m['ext'])

def _copy_media(source, target, stamp=None):
    _local(source)
    _check(source)
    if stamp and _stamp(source) != stamp:
        raise ValueError(f'旧工程素材已变化 · {source.name}')
    disk_guard.check(target, source.stat().st_size)
    target.parent.mkdir(parents=True, exist_ok=True)
    with source.open('rb') as src, target.open('xb') as dst:
        disk_guard.copy(src, dst, target)
    shutil.copystat(source, target)
    if stamp and _stamp(target) != stamp:
        raise ValueError(f'无法验证迁移素材 · {source.name}')

def _validate_schema(conn, legacy):
    tables = set()
    for kind, name in conn.execute('SELECT type,name FROM sqlite_master'):
        if kind == 'table':
            tables.add(name)
        elif kind != 'index':
            raise ValueError('数据库包含非标准对象')
    required = CORE if legacy else {'studio_project': 'id'}
    allowed = {**CORE, **EXTRA, **required}
    if not tables.issuperset(required) or not tables.issubset(allowed):
        raise ValueError('请选择可信的 S3 Studio 1.1 数据库' if legacy else '工程数据库结构不兼容')
    if not legacy and len(tables) > 1 and not tables.issuperset(CORE):
        raise ValueError('工程数据库不完整')
    for table in tables:
        if [r[1] for r in conn.execute(f'PRAGMA table_info("{table}")')] != allowed[table].split():
            raise ValueError(f'数据库字段不兼容 · {table}')
    return tables

def _verify(conn):
    if conn.execute('PRAGMA quick_check(1)').fetchone()[0] != 'ok':
        raise ValueError('数据库完整性检查失败，请检查备份')

def _snapshot(source, target):
    # Let SQLite reconcile WAL on a private copy. Even a SQLite mode=ro opener
    # can create a shared-memory sidecar in the source directory.
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        paths = [source, Path(str(source) + '-wal'), Path(str(source) + '-journal')]
        before = [_file_mark(p) for p in paths]
        if not before[0] or not before[0][2]:
            raise ValueError('旧版数据库不存在或为空')
        for p, stamp in zip(paths, before):
            if stamp:
                disk_guard.check(tmp, p.stat().st_size)
                with p.open('rb') as src, (Path(tmp) / p.name).open('xb') as dst:
                    disk_guard.copy(src, dst, tmp)
        if before != [_file_mark(p) for p in paths]:
            raise ValueError('复制期间旧库发生变化，请关闭旧版后重试')
        with closing(sqlite3.connect(Path(tmp) / source.name)) as src, closing(sqlite3.connect(target)) as dst:
            src.execute('PRAGMA trusted_schema=OFF')
            _validate_schema(src, True)
            _backup(src, dst, target)
            dst.execute('PRAGMA journal_mode=DELETE')
            _verify(dst)

    return paths, before

def _migrate(old, home):
    source = _local(old)
    if source.suffix.lower() != '.db':
        raise ValueError('请选择可信的旧版 .db 文件')
    target = home / 'library.db'
    paths, before = _snapshot(source, target)
    with closing(sqlite3.connect(target)) as conn, conn:
        conn.execute('PRAGMA trusted_schema=OFF')
        tables = _validate_schema(conn, True)
        # Copy edit decisions and proposals, never capabilities, observer state or OBS settings.
        conn.execute("DELETE FROM preferences WHERE key NOT IN ('sequence','fineHead','fineRedo','mix','gap','pending')")
        conn.execute("UPDATE files SET status='中断',error='旧库任务未迁移，可重新分析' WHERE status IN ('录制中','识别中','等封装','排队','校准中')")
        if 'soundtracks' in tables:
            for uid, data in conn.execute('SELECT id,data FROM soundtracks'):
                m = json.loads(data)
                rel = _song(m, uid)
                _copy_media(source.parent / rel, home / rel, m['stamp'])
                peak = rel.with_name('peaks.bin')
                if _check(source.parent / peak, optional=True):
                    _copy_media(source.parent / peak, home / peak)

    # All ordinary imported media, including old inbox items, remain references.
    if before != [_file_mark(p) for p in paths]:
        raise ValueError('迁移期间旧库发生变化，请关闭旧版后重试')

def _backup(src, dst, target):
    size = src.execute('PRAGMA page_size').fetchone()[0]
    disk_guard.check(target, size * src.execute('PRAGMA page_count').fetchone()[0])
    src.backup(dst, pages=256, progress=lambda status, left, total: disk_guard.check(target, left * size))

class Project:
    def __init__(self, path, create=False, legacy=None):
        self._fd = None
        self._guard = threading.RLock()
        try:
            self.path = _path(path)
            self.root = self.path.parent
            self.home = self.root / 'Library'
            self.autosave = self.root / 'AutoSave'
            if legacy is not None and not create:
                raise ValueError('仅新建工程时可以迁移旧库')
            if create:
                disk_guard.check(self.root)
                self.root.mkdir(parents=True, exist_ok=True)
                _check(self.root, directory=True)
                if any(self.root.iterdir()):
                    raise ValueError('新工程需要独立的空文件夹，不会覆盖已有内容')
            else:
                # Do not leave lock files beside a non-project JSON file.
                _read(self.path)
                _check(self.home, directory=True)
                _check(self.home / 'library.db')
            lock = self.root / LOCK
            self._fd = _lock(lock, create)
            if create:
                try:
                    self._create(legacy)
                except Exception:
                    self.close()
                    lock.unlink(missing_ok=True)
                    raise
            else:
                self._open()
            self.id = self._doc['id']
            self.name = self._doc['name']
        except Exception as e:
            self.close()
            if isinstance(e, ValueError) and not isinstance(e, json.JSONDecodeError):
                raise
            if isinstance(e, sqlite3.Error):
                raise ValueError('工程数据库无法读取，请检查版本、可用空间及文件完整性') from e
            if isinstance(e, OSError):
                raise ValueError(f'无法打开工程，请检查目录权限和可用空间 · {e.strerror}') from e
            raise ValueError('工程元数据损坏或不兼容') from e

    def _create(self, legacy):
        if any(p.name != LOCK for p in self.root.iterdir()):
            raise ValueError('目录已有文件，请另选空目录')
        self._doc = dict(schema=SCHEMA, id=uuid.uuid4().hex, name=self.path.stem, created=_now())
        # Publish the manifest last. A failed copy never leaves a visible partial project.
        with tempfile.TemporaryDirectory(dir=self.root, prefix='.create-') as directory:
            tmp = Path(directory)
            home = tmp / 'Library'
            home.mkdir()
            for folder in FOLDERS:
                (home / folder).mkdir()
            if legacy is not None:
                _migrate(legacy, home)
            with closing(sqlite3.connect(home / 'library.db')) as conn, conn:
                conn.execute('CREATE TABLE studio_project(id TEXT PRIMARY KEY)')
                conn.execute('INSERT INTO studio_project VALUES(?)', (self._doc['id'],))
            manifest = tmp / self.path.name
            with manifest.open('x', encoding='utf-8') as out:
                json.dump(self._doc, out, ensure_ascii=False, indent=2)
                out.flush()
                os.fsync(out.fileno())
            self.autosave.mkdir()
            try:
                home.rename(self.home)
                try:
                    manifest.rename(self.path)
                except Exception:
                    self.home.rename(home)
                    raise
            except Exception:
                self.autosave.rmdir()
                raise

    def _open(self):
        self._doc = _read(self.path)
        if sum(p.suffix.lower() == '.s3proj' for p in self.root.iterdir()) != 1:
            raise ValueError('同一目录只能包含一个工程清单')
        _retire_deno_link(self.home)
        _tree(self.home)
        if _check(self.autosave, directory=True, optional=True):
            _tree(self.autosave)
        for folder in FOLDERS:
            _check(self.home / folder, directory=True, optional=True)
        path = self.home / 'library.db'
        _check(path)
        with closing(sqlite3.connect(path.as_uri() + '?mode=rw', uri=True)) as conn:
            conn.execute('PRAGMA trusted_schema=OFF')
            tables = _validate_schema(conn, False)
            if conn.execute('SELECT id FROM studio_project LIMIT 2').fetchall() != [(self._doc['id'],)]:
                raise ValueError('工程清单与数据库不匹配')
            if 'soundtracks' in tables:
                for uid, data in conn.execute('SELECT id,data FROM soundtracks'):
                    _song(json.loads(data), uid)
        self.autosave.mkdir(exist_ok=True)
        _check(self.autosave, directory=True)

    def info(self):
        return _info(self.path, self._doc)

    def _bound(self, db):
        if self._fd is None:
            raise ValueError('工程已关闭')
        if Path(db.home) != self.home:
            raise ValueError('操作目标不是当前工程')

    def missing(self, db):
        """Return disconnected or changed sources, de-duplicating repeated shot references."""
        with db.guard, self._guard:
            self._bound(db)
            files = db.query('SELECT id,path,stamp FROM files')
            assets = db.query('SELECT id,data FROM assets')
            songs = db.query('SELECT id,data FROM soundtracks')
        missing = []
        seen = set()

        def check(path, uid, kind, name, stamp):
            key = (path, stamp)
            if key in seen:
                return
            seen.add(key)
            try:
                if not path.is_absolute() or not path.is_file():
                    reason = '文件不存在'
                elif stamp and stamp != _stamp(path):
                    reason = '文件已变化'
                else:
                    return
            except OSError:
                reason = '无法读取'
            missing.append(dict(id=uid, kind=kind, name=name, path=str(path), reason=reason))

        for row in files:
            p = Path(row['path'])
            check(p, row['id'], 'recording', p.name, row['stamp'])
        for row in assets:
            m = json.loads(row['data'])
            check(Path(m['path']), row['id'], m['kind'], m['name'], m['stamp'])
        for row in songs:
            m = json.loads(row['data'])
            check(self.home / _song(m, row['id']), row['id'], 'music', m['name'], m['stamp'])
        return missing

    def backup(self, db):
        """A standalone SQLite snapshot of edit decisions. External media and music stay in place."""
        with db.guard, self._guard:
            self._bound(db)
            _local(self.autosave)
            _tree(self.autosave)
            if db.db.in_transaction:
                raise ValueError('有编辑尚未提交，请稍后备份')
            prefix = 'studio-' + self.id + '-'
            created = _now()
            suffix = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S-%f') + '-' + uuid.uuid4().hex[:8]
            target = self.autosave / (prefix + suffix + '.db')
            disk_guard.check(self.autosave)
            try:
                with tempfile.TemporaryDirectory(dir=self.autosave, prefix='.backup-') as directory:
                    tmp = Path(directory) / 'snapshot.db'
                    with closing(sqlite3.connect(tmp)) as dst:
                        _backup(db.db, dst, self.autosave)
                        dst.execute('PRAGMA journal_mode=DELETE')
                        _verify(dst)
                    tmp.rename(target)
                pattern = re.compile(prefix + r'[0-9]{8}-[0-9]{6}-[0-9]{6}-[a-f0-9]{8}\.db')
                old = sorted((p for p in self.autosave.iterdir() if p != target and pattern.fullmatch(p.name)), reverse=True)
                for previous in old[BACKUP_LIMIT - 1:]:
                    _check(previous)
                    previous.unlink()
                return dict(path=str(target), created=created, bytes=target.stat().st_size,
                            retained=min(1 + len(old), BACKUP_LIMIT), limit=BACKUP_LIMIT)
            except (OSError, sqlite3.Error) as e:
                raise ValueError('工程备份失败，请检查磁盘空间和目录权限') from e

    def close(self):
        with self._guard:
            if self._fd is not None:
                fd, self._fd = self._fd, None
                os.close(fd)
