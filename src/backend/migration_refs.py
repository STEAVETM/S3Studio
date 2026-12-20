"""Relocate S3 Studio references on private copies only.

Copy the DB and any WAL / rollback journal together before calling prepare.
Call rewrite on the catalogue first, then project databases and JSON receipts.
The caller verifies copied media (including SHA-256 and mtime) and publishes
the entire set together. No original database is opened by this module.
"""
from contextlib import contextmanager, closing
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
from types import SimpleNamespace
import zlib

import catalog
import managed_media
import project
import shared_catalog as shared


def _entries(root):
    # Never follow reparse points during discovery, even in external projects.
    if project._check(root, directory=True, optional=True):
        for p in root.iterdir():
            s = p.lstat()
            if not shared._link(s):
                yield p, stat.S_ISDIR(s.st_mode)


def _file(p):
    if project._check(p, optional=True):
        yield p


def discover(root: Path, kind: str):
    """Find only files owned by the app. Leave completed user exports intact."""
    root = Path(root).absolute()
    if kind == 'sharedFolder':
        return
    if kind in ('home', 'sharedIndex'):
        if project._check(root, directory=True, optional=True):
            yield from _file(root / ('RecentProjects.json' if kind == 'home' else 'catalog.db'))
        return
    if kind not in ('workspace', 'project'):
        raise ValueError('未识别的迁移目录类型')
    pending = [root]
    while pending:
        directory = pending.pop()
        entries = list(_entries(directory))
        manifests = [p for p, folder in entries if not folder and p.suffix.lower() == '.s3proj']
        library = directory / 'Library'
        if not manifests or not project._check(library, directory=True, optional=True):
            if kind == 'workspace':
                pending.extend(p for p, folder in entries if folder)
            continue
        if len(manifests) != 1:
            raise ValueError('同一目录存在多个工程清单 · ' + str(directory))
        doc = project._read(manifests[0])
        project._check(library / 'library.db')
        yield library / 'library.db'
        for p, folder in _entries(directory / 'AutoSave'):
            if not folder and re.fullmatch('studio-' + doc['id'] + r'-\d{8}-\d{6}-\d{6}-[a-f0-9]{8}\.db', p.name):
                yield from _file(p)
        for p, folder in _entries(library / '导出'):
            if folder and re.fullmatch(r'\d{8}-\d{6}-.+', p.name):
                yield from _file(p / '工程快照.json')
                yield from _file(p / '交付.json')
        if kind == 'workspace':
            pending.extend(p for p, folder in entries if folder and p.name.lower() not in ('library', 'autosave'))


class _Plan(dict):
    def __init__(self, mapping):
        super().__init__(mapping)
        roots = [(Path(a), Path(b)) for a, b in mapping.items()]
        if any(not p.is_absolute() or '..' in p.parts for pair in roots for p in pair):
            raise ValueError('迁移映射必须使用绝对路径')
        self.roots = sorted(roots, key=lambda pair: len(pair[0].parts), reverse=True)
        self.sources, self.revisions, self.owners, self.assets = {}, {}, {}, {}

    def move(self, value):
        if not value:
            return value
        p = Path(value)
        if p.is_absolute() and '..' not in p.parts:
            for old, new in self.roots:
                if p.is_relative_to(old):
                    return str(new / p.relative_to(old))
        return value


@contextmanager
def _database(path):
    project._check(path)
    for suffix in ('-journal', '-wal', '-shm'):
        project._check(Path(str(path) + suffix), optional=True)
    with closing(sqlite3.connect(path.as_uri() + '?mode=rw', uri=True)) as db:
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('PRAGMA foreign_keys=ON')
        if path.name.lower() == 'catalog.db':
            tables = set()
            for kind, name in db.execute('SELECT type,name FROM sqlite_master'):
                if kind == 'table':
                    tables.add(name)
                elif kind != 'index':
                    raise ValueError('素材库包含非标准对象')
            if (db.execute('PRAGMA application_id').fetchone()[0] != 1395872588 or
                    db.execute('PRAGMA user_version').fetchone()[0] != 1 or
                    not {'roots', 'files', 'items', 'labels'} <= tables):
                raise ValueError('素材库索引版本不兼容')
        else:
            tables = project._validate_schema(db, False)
            ids = db.execute('SELECT id FROM studio_project LIMIT 2').fetchall()
            if len(ids) != 1 or not project.ID.fullmatch(ids[0][0] or ''):
                raise ValueError('工程数据库编号无效')
            if path.name.startswith('studio-') and not path.name.startswith('studio-' + ids[0][0] + '-'):
                raise ValueError('工程备份与数据库编号不一致')
        with db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('PRAGMA defer_foreign_keys=ON')
            yield db, tables
            project._verify(db)
            if db.execute('PRAGMA foreign_key_check').fetchone():
                raise ValueError('迁移后素材库关联不完整')
        if db.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone()[0]:
            raise ValueError('无法合并数据库日志')


def prepare(catalog: Path | None, mapping: dict[str, str], projects=()):
    """projects contains (original Library/library.db path, private copy) pairs."""
    plan = _Plan(mapping)
    ownership = False
    if catalog is not None:
        with _database(Path(catalog).absolute()) as (db, tables):
            ownership = 'recording_copies' in tables
    for original, copy in projects:
        old = Path(original).parent
        new = Path(plan.move(str(old)))
        manifests = [p for p, sub in _entries(old.parent) if not sub and p.suffix.lower() == '.s3proj']
        if len(manifests) != 1:
            raise ValueError('未找到唯一的工程清单 · ' + str(old.parent))
        expected = project._read(manifests[0])['id']
        with _database(Path(copy).absolute()) as (db, tables):
            uid, = db.execute('SELECT id FROM studio_project').fetchone()
            if uid != expected:
                raise ValueError('工程清单与数据库编号不一致 · ' + str(old.parent))
            if not ownership or 'files' not in tables:
                continue
            before = SimpleNamespace(home=old, project_id=uid)
            after = SimpleNamespace(home=new, project_id=uid)
            for job, path, stamp in db.execute('SELECT id,path,stamp FROM files'):
                plan.owners[managed_media.owner(before, job)] = (managed_media.owner(after, job), path, stamp)
    return plan


def _copies(db, plan):
    rows = db.execute('''SELECT c.source,c.owner,c.identity,c.stamp,c.origin,c.protected,f.path
                         FROM recording_copies c JOIN files f ON f.id=c.source''')
    for key, owner, identity, stamp, origin, protected, path in rows:
        dest, new_origin = plan.move(path), plan.move(origin)
        candidate = plan.owners.get(owner)
        new_owner = candidate[0] if candidate and candidate[1:] == (path, stamp) else owner
        if dest == path and new_origin == origin and owner == new_owner:
            continue
        if dest != path and not protected:
            # Do not confer ownership from a matching filename or hash alone.
            src, dst = Path(path), Path(dest)
            try:
                if (not candidate or candidate[1:] != (path, stamp) or
                        src.parent.name != '原录像' or dst.parent.name != '原录像'):
                    raise ValueError
                for p in (src, dst):
                    shared._directory(p.parent)
                    if shared._fingerprint(p)[0] != stamp:
                        raise ValueError
                if shared.file_identity(src.lstat()) != identity:
                    raise ValueError
                identity = shared.file_identity(dst.lstat())
            except (OSError, ValueError):
                protected = 1
        db.execute('UPDATE recording_copies SET owner=?,identity=?,origin=?,protected=? WHERE source=?',
                   (new_owner, identity, new_origin, protected, key))


def _catalogue(db, tables, plan):
    if 'recording_copies' in tables:
        _copies(db, plan)
    if 'recording_origins' in tables:
        for row, path in db.execute('SELECT rowid,path FROM recording_origins'):
            target = plan.move(path)
            if target != path:
                db.execute('UPDATE recording_origins SET path=? WHERE rowid=?', (target, row))

    # The scanner computes both IDs from absolute names. Keep the registration
    # hierarchy and all item metadata, including subclips and hidden entries.
    roots = {}
    for key, path in db.execute('SELECT id,path FROM roots'):
        dest = plan.move(path)
        roots[key] = dest
        if path != dest:
            db.execute('UPDATE roots SET id=?,path=? WHERE id=?', (shared._key(dest), dest, key))
    for key, root, path in db.execute('SELECT id,root,path FROM files'):
        if root not in roots or '..' in Path(path).parts:
            raise ValueError('素材库登记路径无效')
        dest, base = plan.move(path), roots[root]
        if not Path(dest).is_relative_to(base):
            # A registered parent may stay behind when just one subtree moves.
            base = next((str(b) for a, b in plan.roots if Path(path).is_relative_to(a)), None)
            if not base:
                raise ValueError('素材库登记路径不在所属目录内')
            db.execute('INSERT OR IGNORE INTO roots VALUES(?,?,?)', (shared._key(base), base, shared._id()))
        if dest == path and shared._key(base) == root:
            continue
        target = shared._key(base + '|' + dest)
        plan.sources[key] = target
        db.execute('UPDATE files SET id=?,root=?,path=? WHERE id=?', (target, shared._key(base), dest, key))
    if not plan.sources:
        return
    db.execute('CREATE TEMP TABLE moved(old TEXT PRIMARY KEY,new TEXT NOT NULL UNIQUE)')
    db.executemany('INSERT INTO moved VALUES(?,?)', plan.sources.items())
    for before, after, generation, version in db.execute('''SELECT old,new,f.generation,i.version FROM moved
                    JOIN items i ON i.id=old JOIN files f ON f.id=new'''):
        extra = generation + version
        plan.revisions[hashlib.sha256((before + extra).encode()).hexdigest()] = hashlib.sha256(
            (after + extra).encode()).hexdigest()
    for column, names in [('source', ('items', 'recording_copies', 'recording_origins', 'linked_recordings')),
                          ('item', ('labels', 'item_names', 'removed_items', 'saved_picks')),
                          ('id', ('items',))]:
        for table in names:
            if table in tables:
                db.execute(f'UPDATE {table} SET {column}=new FROM moved WHERE {column}=old')


def _json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def _asset(asset, plan, project_id=None):
    # Only regenerate proven path-derived IDs. Relinked or fragmented assets
    # may intentionally carry older IDs and must remain separate.
    item = dict(asset)
    item['path'] = plan.move(asset['path'])
    if 'sharedId' in item:
        item['sharedId'] = plan.sources.get(item['sharedId'], item['sharedId'])
        if 'sharedRevision' in item:
            item['sharedRevision'] = plan.revisions.get(item['sharedRevision'], item['sharedRevision'])
    ident = asset['id']
    if item != asset:
        def key(m):
            if ident.startswith('personal'):
                return 'personal' + hashlib.sha256((m['path'] + '|' + m['stamp']).encode()).hexdigest()[:32]
            if project_id and 'sharedId' in m and ident.startswith('s'):
                return 's' + catalog.revision([project_id, m['sharedId'], os.path.normcase(m['path']),
                                               m['stamp'], m['a'], m['z']])[:32]
        if key(asset) == ident:
            item['id'] = plan.assets[ident] = key(item)
        elif project_id is None:
            item['id'] = plan.assets.get(ident, ident)
    return item


def _clips(body, changed):
    updates = 0
    for clip in body['clips']:
        if clip['asset'] in changed:
            clip['asset'] = changed[clip['asset']]
            updates += 1
    return updates


def _library(db, tables, plan):
    if 'files' not in tables:
        return
    uid, = db.execute('SELECT id FROM studio_project').fetchone()
    for key, path, meta in db.execute('SELECT id,path,meta FROM files'):
        dest = plan.move(path)
        data = json.loads(meta or '{}')
        archive = data.get('archive') or {}
        new = dict(archive)
        for field in ('path', 'sourcePath'):
            if field in archive:
                new[field] = plan.move(archive[field])
        if archive.get('id') in plan.sources:
            new['id'] = plan.sources[archive['id']]
        if new != archive:
            data['archive'] = new
        if path != dest or new != archive:
            db.execute('UPDATE files SET path=?,meta=? WHERE id=?',
                       (dest, _json(data) if new != archive else meta, key))

    changed = {}
    if 'assets' in tables:
        for key, raw in db.execute('SELECT id,data FROM assets'):
            asset = json.loads(raw)
            if key != asset['id']:
                raise ValueError('工程素材编号不一致')
            item = _asset(asset, plan, uid)
            if item != asset:
                db.execute('UPDATE assets SET id=?,data=? WHERE id=?', (item['id'], _json(item), key))
                if key != item['id']:
                    changed[key] = item['id']

    # Revisions store event choices only. Every fine-cut branch references
    # assets by ID, including undo/redo and older versions outside the UI list.
    if changed and 'sequences' in tables:
        for version, blob in db.execute('SELECT id,body FROM sequences'):
            reader = zlib.decompressobj()
            raw = reader.decompress(blob, 64 << 20)
            if not reader.eof or reader.unused_data:
                raise ValueError('精剪历史损坏或过大')
            body = json.loads(raw)
            if _clips(body, changed):
                db.execute('UPDATE sequences SET body=? WHERE id=?',
                           (zlib.compress(_json(body).encode(), 2), version))

    rows = db.execute("""SELECT key,value FROM preferences WHERE typeof(value)='text'
                      AND (key IN ('directory','beforeOBS','hiddenBin','binNames') OR key GLOB 'cover.asset.*')""")
    for key, raw in rows:
        data = json.loads(raw)
        if key == 'directory':
            updated = plan.move(data)
        elif key == 'hiddenBin':
            updated = [changed.get(a, a) for a in data]
        elif key == 'binNames':
            updated = {changed.get(a, a): name for a, name in data.items()}
        elif data:
            field = 'folder' if key == 'beforeOBS' else 'path'
            updated = {**data, field: plan.move(data[field])}
        else:
            continue
        if updated != data:
            db.execute('UPDATE preferences SET value=? WHERE key=?', (_json(updated), key))


def _document(path, plan):
    info = project._check(path)
    name = path.name.lower()
    if name not in ('recentprojects.json', '交付.json', '工程快照.json'):
        raise ValueError('未识别的迁移文件 · ' + path.name)
    data = json.loads(path.read_text(encoding='utf-8-sig'))
    updates = 0
    if name == '工程快照.json':
        body = data['project']
        changed = {}
        for n, asset in enumerate(body['assets']):
            item = _asset(asset, plan)
            if asset != item:
                body['assets'][n] = item
                if item['id'] != asset['id']:
                    changed[asset['id']] = item['id']
                updates += 1
        updates += _clips(body, changed)
    else:
        records, field = (data, 'Path') if name == 'recentprojects.json' else ([data], 'file')
        for entry in records:
            if not isinstance(entry, dict):
                continue
            value = entry.get(field)
            dest = plan.move(value)
            if dest != value:
                entry[field] = dest
                updates += 1
    if updates:
        path.write_bytes(_json(data).encode())
        # The desktop uses receipt timestamps to rank the latest delivery.
        os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
    return updates


def rewrite(path: Path, mapping: dict[str, str]) -> int:
    """Return the number of changed rows or document entries on a staged copy."""
    plan = mapping if isinstance(mapping, _Plan) else _Plan(mapping)
    path = Path(path).absolute()
    if path.suffix.lower() != '.db':
        return _document(path, plan)
    with _database(path) as (db, tables):
        if path.name.lower() == 'catalog.db':
            try:
                _catalogue(db, tables, plan)
            except sqlite3.IntegrityError as exc:
                raise ValueError('迁移后的素材库登记存在冲突，请检查重复目录或素材') from exc
            return db.total_changes - len(plan.sources)  # Exclude the temporary ID map.
        _library(db, tables, plan)
        return db.total_changes
