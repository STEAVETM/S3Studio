"""Per-user, cross-project media index. No project database or multimedia imports."""
import hashlib
import json
import math
import os
import sqlite3
import stat
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
import disk_guard
import environment

# Mirror sequence's extension sets without starting the analysis engine on a query.
KINDS = {ext: kind for kind, extensions in {
    'video': '.mp4 .m4v .mov .webm .mkv .ts .flv',
    'image': '.png .jpg .jpeg .webp .bmp',
    'audio': '.mp3 .flac .wav .m4a .ogg .opus',
}.items() for ext in extensions.split()}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS roots(id TEXT PRIMARY KEY, path TEXT NOT NULL, generation TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS files(
 id TEXT PRIMARY KEY, root TEXT NOT NULL REFERENCES roots(id), path TEXT NOT NULL,
 kind TEXT NOT NULL, stamp TEXT NOT NULL, modified REAL NOT NULL, bytes INTEGER NOT NULL,
 missing INTEGER NOT NULL, generation TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS root_files ON files(root);
CREATE TABLE IF NOT EXISTS items(
 id TEXT PRIMARY KEY, source TEXT NOT NULL REFERENCES files(id), name TEXT NOT NULL,
 added REAL NOT NULL, a REAL NOT NULL, z REAL, original TEXT, version TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS source_items ON items(source);
CREATE INDEX IF NOT EXISTS added_items ON items(added DESC,id);
CREATE TABLE IF NOT EXISTS labels(
 item TEXT NOT NULL REFERENCES items(id), tag TEXT NOT NULL, position INTEGER NOT NULL,
 PRIMARY KEY(item,tag));
CREATE INDEX IF NOT EXISTS tags ON labels(tag,item);
PRAGMA application_id=1395872588;
PRAGMA user_version=1;
"""

def _id():
    return uuid.uuid4().hex

def _key(path):
    return hashlib.sha256(os.fsencode(os.path.normcase(str(path)))).hexdigest()[:24]

def _link(s):
    return stat.S_ISLNK(s.st_mode) or getattr(s, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT

def _file(s):
    return stat.S_ISREG(s.st_mode) and s.st_nlink == 1 and not _link(s)

def _directory(p):
    if (not p.is_absolute() or '..' in p.parts or p.parent == p
            or os.name == 'nt' and (p.drive.startswith('\\') or ':' in str(p)[2:])):
        raise ValueError('请选择本机磁盘上的具体文件夹')
    for entry in [*reversed(p.parents), p]:
        s = entry.lstat()
        if _link(s) or not stat.S_ISDIR(s.st_mode):
            raise ValueError('素材库不支持链接或重定向目录')
    return p

def _connect(path):
    # Two processes can try to switch a fresh DB to WAL at the same time.
    # SQLite can return BUSY for this lock upgrade without using busy_timeout.
    started = time.monotonic()
    for attempt in range(7):
        conn = sqlite3.connect(path, isolation_level=None, timeout=8)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute('PRAGMA foreign_keys=ON')
            conn.execute('PRAGMA trusted_schema=OFF')
            version = conn.execute('PRAGMA user_version').fetchone()[0]
            if not version and not conn.execute('SELECT 1 FROM sqlite_master LIMIT 1').fetchone():
                conn.execute('PRAGMA journal_mode=WAL').fetchone()
                conn.executescript('BEGIN IMMEDIATE;' + _SCHEMA + 'COMMIT;')
            if (conn.execute('PRAGMA user_version').fetchone()[0] != 1 or
                    conn.execute('PRAGMA application_id').fetchone()[0] != 1395872588):
                raise ValueError('素材库索引版本不兼容')
            return conn
        except Exception as exc:
            conn.close()
            if attempt >= 6 or time.monotonic() - started >= 8 or (getattr(exc,'sqlite_errorcode',0) & 255) != sqlite3.SQLITE_BUSY:
                raise
            time.sleep(.005 * 2**attempt)

@contextmanager
def _open(*, writing=False):
    folder = environment.shared_index()
    if writing or not (folder / 'catalog.db').is_file():disk_guard.check(folder)
    ancestor = folder
    while not ancestor.exists() and ancestor != ancestor.parent:
        ancestor = ancestor.parent
    if ancestor.parent != ancestor:
        _directory(ancestor)
    folder.mkdir(parents=True, exist_ok=True)
    _directory(folder)
    path = folder / 'catalog.db'
    for suffix in ('', '-wal', '-shm', '-journal'):
        try:
            s = Path(str(path) + suffix).lstat()
        except FileNotFoundError:
            continue
        if not _file(s):
            raise ValueError('素材库索引文件无效')
    conn = None
    try:
        conn = _connect(path)
        yield conn
    except sqlite3.DatabaseError as exc:
        raise ValueError('素材库暂时不可用，请检查磁盘或稍后重试') from exc
    finally:
        if conn is not None:
            conn.close()

def _fingerprint(path):
    # Same size, mtime_ns and first-64-KiB digest as library.fingerprint.
    s = path.lstat()
    if not _file(s):
        raise ValueError('素材不支持链接或重定向')
    with path.open('rb') as f:
        data = f.read(65536)
    after = path.lstat()
    if (not _file(after) or (s.st_ino, s.st_size, s.st_mtime_ns)
            != (after.st_ino, after.st_size, after.st_mtime_ns)):
        raise ValueError('素材正在变化')
    stamp = f'{s.st_size}-{s.st_mtime_ns}-{hashlib.sha256(data).hexdigest()[:16]}'
    return stamp, s.st_mtime, s.st_size

def _walk(root):
    stack = [root]
    while stack:
        current = stack.pop()
        try:
            if _link(current.lstat()):
                continue
            with os.scandir(current) as entries:
                for ent in entries:
                    try:
                        if _link(ent.stat(follow_symlinks=False)):
                            continue
                        p = Path(ent.path)
                        if ent.is_dir(follow_symlinks=False):
                            stack.append(p)
                            continue
                        kind = KINDS.get(p.suffix.lower())
                        if kind:
                            yield _key(str(root) + '|' + str(p)), str(p), p.name, kind, *_fingerprint(p)
                    except (OSError, ValueError):
                        continue
        except OSError:
            if current == root:
                raise ValueError('无法读取素材库目录，请检查位置和访问权限') from None

def scan(folder):
    """Stage observations off the shared writer lock, then commit a diff atomically."""
    try:
        root = _directory(Path(folder)).resolve(strict=True)
    except (OSError, TypeError) as exc:
        raise ValueError('素材库目录不存在或无法读取') from exc
    ident = _key(root)
    with _open(writing=True) as c:
        start = c.execute('SELECT generation FROM roots WHERE id=?', (ident,)).fetchone()
        c.execute('CREATE TEMP TABLE seen(id TEXT PRIMARY KEY,path,name,kind,stamp,modified,bytes)')
        # Reading the directory must not hold a shared DB read transaction either.
        with c:
            c.execute('BEGIN')
            c.executemany('INSERT INTO seen VALUES(?,?,?,?,?,?,?)', _walk(root))
        _directory(root)
        disk_guard.check(environment.shared_index())
        now, batch = time.time(), _id()
        with c:
            c.execute('BEGIN IMMEDIATE')
            current = c.execute('SELECT generation FROM roots WHERE id=?', (ident,)).fetchone()
            if current != start:
                raise ValueError('另一窗口刚完成了同目录扫描，请刷新或重扫')
            c.execute('INSERT INTO roots VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET generation=excluded.generation,path=excluded.path',
                      (ident, str(root), batch))
            c.execute("""UPDATE files SET missing=1,generation=? WHERE root=? AND NOT missing
                         AND NOT EXISTS (SELECT 1 FROM seen s WHERE s.id=files.id)""", (batch, ident))
            c.execute("""UPDATE files AS f SET path=s.path,stamp=s.stamp,modified=s.modified,bytes=s.bytes,
                         missing=0,generation=? FROM seen AS s
                         WHERE f.id=s.id AND (f.missing OR f.stamp!=s.stamp OR f.path!=s.path)""", (batch,))
            updated = c.execute('SELECT changes()').fetchone()[0]
            if updated:
                c.execute("""UPDATE items AS i SET name=s.name FROM seen AS s
                             WHERE i.id=s.id AND i.name!=s.name""")
            # An overlapping registration is represented separately in each directory.
            c.execute("""INSERT INTO files SELECT s.id,?,s.path,s.kind,s.stamp,s.modified,s.bytes,0,?
                         FROM seen s WHERE NOT EXISTS (SELECT 1 FROM files f WHERE f.id=s.id)""", (ident,batch))
            added = c.execute('SELECT changes()').fetchone()[0]
            c.execute("""INSERT INTO items SELECT s.id,s.id,s.name,?,0,NULL,NULL,?
                         FROM seen s WHERE NOT EXISTS (SELECT 1 FROM items i WHERE i.id=s.id)""", (now,batch))
            missing = c.execute('SELECT count(*) FROM files WHERE root=? AND missing', (ident,)).fetchone()[0]
        return dict(root=ident, added=added, updated=updated, missing=missing)

def _scope(c, allowed):
    # Compare root paths purely lexically before any media filesystem access.
    if allowed is None:
        return 'roots'
    roots = tuple(Path(p) for p in allowed)
    c.create_function('permitted',1,lambda path: '..' not in Path(path).parts and any(Path(path).is_relative_to(p) for p in roots))
    c.execute('CREATE TEMP TABLE authorized_roots AS SELECT * FROM roots WHERE permitted(path)')
    c.execute('CREATE TEMP TABLE copies(id TEXT PRIMARY KEY, stamp TEXT)')
    if _has_archives(c):
        c.execute('''INSERT OR IGNORE INTO copies SELECT o.source,o.stamp FROM recording_origins o
                     JOIN files f ON f.id=o.source AND f.stamp=o.stamp WHERE permitted(o.path)''')
    # A trusted copy grants access to that recording, never to its neighbours.
    c.execute('''CREATE TEMP VIEW permitted_files AS SELECT f.* FROM files f
                 WHERE f.root IN (SELECT id FROM authorized_roots)
                 OR EXISTS(SELECT 1 FROM copies a WHERE a.id=f.id AND a.stamp=f.stamp)''')
    c.execute('''CREATE TEMP VIEW permitted_roots AS SELECT * FROM authorized_roots
                 UNION SELECT * FROM roots WHERE id IN (SELECT root FROM files WHERE id IN (SELECT id FROM copies))''')
    return 'permitted_roots'

def _has_archives(c):
    return bool(c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='recording_origins'").fetchone())

def file_identity(info):
    if not _file(info) or not info.st_ino:
        raise ValueError('无法确认归档文件身份')
    return f"{info.st_dev}:{info.st_ino}:{getattr(info,'st_birthtime_ns',0)}"

def register_recording(path,root,stamp,origin,original,digest,*,managed,
                       owner=None,identity=None,publishing=False):
    """Register one stable file only. Do not mark unobserved siblings as missing."""
    media=Path(path)
    actual,modified,size=_fingerprint(media)
    if actual!=stamp:raise ValueError('归档录像已变化，请重试')
    with _open(writing=True) as c,c:
        c.execute('BEGIN IMMEDIATE')
        c.execute('''CREATE TABLE IF NOT EXISTS recording_origins(
          source TEXT NOT NULL REFERENCES files(id), stamp TEXT NOT NULL, path TEXT NOT NULL,
          original TEXT NOT NULL, digest TEXT NOT NULL, PRIMARY KEY(source,path,original))''')
        c.execute('CREATE INDEX IF NOT EXISTS recording_hash ON recording_origins(digest)')
        c.execute('CREATE TABLE IF NOT EXISTS linked_recordings(source TEXT PRIMARY KEY REFERENCES files(id))')
        c.execute('''CREATE TABLE IF NOT EXISTS recording_copies(
          source TEXT PRIMARY KEY REFERENCES files(id), owner TEXT NOT NULL, identity TEXT NOT NULL,
          stamp TEXT NOT NULL, origin TEXT NOT NULL, original TEXT NOT NULL, digest TEXT NOT NULL,
          protected INTEGER NOT NULL DEFAULT 0)''')
        row=c.execute('''SELECT f.*,r.path AS base FROM files f JOIN roots r ON r.id=f.root
                    WHERE f.path=? COLLATE NOCASE ORDER BY f.missing,f.stamp=? DESC,length(r.path) DESC LIMIT 1''',
                    (str(media),stamp)).fetchone()
        if row and Path(row['path'])==media:
            root=Path(row['base'])
        else:
            row=None
        ident=_key(root)
        source=_key(str(root)+'|'+str(media))
        generation=_id()
        if not row or row['missing'] or row['stamp']!=stamp:
            c.execute('''INSERT INTO roots VALUES(?,?,?) ON CONFLICT(id)
                         DO UPDATE SET generation=excluded.generation''',(ident,str(root),generation))
            c.execute('''INSERT INTO files VALUES(?,?,?,?,?,?,?,0,?) ON CONFLICT(id)
                         DO UPDATE SET missing=0,stamp=excluded.stamp,modified=excluded.modified,
                         bytes=excluded.bytes,generation=excluded.generation''',
                      (source,ident,str(media),'video',stamp,modified,size,generation))
        cur=c.execute('INSERT OR IGNORE INTO items VALUES(?,?,?,?,0,NULL,NULL,?)',
                      (source,source,media.name,time.time(),generation))
        if cur.rowcount and not managed:
            c.execute('INSERT OR IGNORE INTO linked_recordings VALUES(?)',(source,))
        if managed:
            c.execute('INSERT OR REPLACE INTO recording_origins VALUES(?,?,?,?,?)',
                      (source,stamp,str(origin),original,digest))
        # Only a newly-created file can establish ownership. Discovery,
        # deduplication and recovery of old copies never confer deletion rights.
        if identity and file_identity(media.lstat())!=identity:
            raise ValueError('归档文件已替换，请重试')
        if identity and managed and owner and media!=Path(origin):
            c.execute('INSERT OR REPLACE INTO recording_copies VALUES(?,?,?,?,?,?,?,0)',
                      (source,owner,identity,stamp,str(origin),original,digest))
        elif not publishing:
            c.execute('''UPDATE recording_copies SET protected=1 WHERE source IN
                       (SELECT id FROM files WHERE path=? COLLATE NOCASE)
                       AND (owner!=? OR ? OR origin!=? OR original!=?)''',
                      (str(media),owner or '',media==Path(origin),str(origin),original))
        return _read(c,source,'roots')

def _tags(values):
    if not isinstance(values, list) or len(values) > 32:
        raise ValueError('一次最多使用 32 个标签')
    result = []
    for value in values:
        if not isinstance(value, str) or not 0 < len(value.strip()) <= 64 or any(ord(c)<32 for c in value):
            raise ValueError('标签需为 1 到 64 个字符')
        if value.strip() not in result:
            result.append(value.strip())
    return result

def mode_filter(query):
    mode = query.get('gameMode', '')
    if mode != '' and mode not in environment.GAME_MODES:
        raise ValueError('请选择有效的游戏模式')
    return mode

def _mode(tags):
    # Earlier catalogues may already contain one or several exact mode labels.
    # Keep every original label and show the first as the primary mode.
    return next((t for t in tags if t in environment.GAME_MODES), '')

def _with_mode(tags, current, requested, inherit):
    if requested is not None:
        if requested != '' and requested not in environment.GAME_MODES:
            raise ValueError('请选择有效的游戏模式')
        tags = [t for t in tags if t not in environment.GAME_MODES]
        if requested:
            tags.append(requested)
    elif inherit and current['gameMode'] and not _mode(tags):
        tags.append(current['gameMode'])
    for tag in tags:
        if tag in environment.GAME_MODES and tag not in current['tags']:
            environment.confirm_mode(tag)
    return _tags(tags)

def _has_names(c):
    return bool(c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='item_names'").fetchone())

def _from(c,scope):
    files='files' if scope=='roots' else 'permitted_files'
    # Keep canonical names for rescan, deduplication and republishing. The
    # optional table is created on first rename, never by a read-only search.
    items='(SELECT *, name AS baseName FROM items)'
    if _has_names(c):
        items="""(SELECT t.id,t.source,t.name AS baseName,coalesce(n.name,t.name) AS name,
                  t.added,t.a,t.z,t.original,t.version FROM items t
                  LEFT JOIN item_names n ON n.item=t.id)"""
    return f' FROM {scope} r JOIN {files} f ON f.root=r.id JOIN {items} i ON i.source=f.id '

_SELECT = """SELECT i.id,i.source,i.name,i.baseName,i.added,i.a,i.z,i.original,i.version,
             f.path,f.kind,f.root,f.stamp,f.modified,f.bytes,f.missing,f.generation,r.path AS base"""

def _item(c, row):
    result = {k: row[k] for k in ('id','source','name','added','a','z','path','kind','root','modified','bytes')}
    if row['name']!=row['baseName']:result['defaultName']=row['baseName']
    tags = [x[0] for x in c.execute('SELECT tag FROM labels WHERE item=? ORDER BY position', (row['id'],))]
    sub = row['z'] is not None
    changed = sub and row['original'] != row['stamp']
    rev = hashlib.sha256((row['id'] + row['generation'] + row['version']).encode()).hexdigest()
    result.update(tags=tags,gameMode=_mode(tags),clip=sub,changed=changed,missing=bool(row['missing'] or changed),
                  stamp=row['original'] if sub else row['stamp'],revision=rev)
    if row['id'].startswith('pick-'):
        saved = c.execute('SELECT data FROM saved_picks WHERE item=?',(row['id'],)).fetchone()
        if saved:
            result['selection'] = json.loads(saved[0])
    return result

def _read(c, ident, scope):
    row = c.execute(_SELECT + _from(c,scope) + 'WHERE i.id=?', (ident,)).fetchone()
    if not row:
        raise ValueError('未找到可用的素材')
    p, root = Path(row['path']), Path(row['base'])
    if not p.is_relative_to(root) or '..' in p.parts or _key(root) != row['root']:
        raise ValueError('素材路径无效，请重新扫描')
    return _item(c,row)

def get_many(idents, allowed=None):
    """Read one consistent catalogue selection. Probe each underlying file only once."""
    with _open() as c:
        scope = _scope(c, allowed)
        c.execute('BEGIN')
        items = [_read(c, ident, scope) for ident in idents]
    checked = {}
    for item in items:
        _verify(item, checked)
    return items

def get(ident, allowed=None):
    return get_many([ident], allowed)[0]

def _verify(item, checked):
    if item['changed']:
        raise ValueError('原视频已替换，请重新确认并创建片段')
    if item['missing']:
        raise ValueError('素材失联，请重新扫描')
    p = Path(item['path'])
    try:
        if p not in checked:
            _directory(p.parent)
            checked[p] = _fingerprint(p)[0]
        if checked[p] != item['stamp']:
            raise ValueError('素材已变化，请重新扫描')
    except OSError as exc:
        raise ValueError('无法读取素材，请重新扫描') from exc

def _recording(c,recording,scope):
    file=_read(c,recording['id'],scope)
    if file['kind']!='video' or file['clip'] or file['stamp']!=recording['stamp'] or file['path']!=recording['path']:
        raise ValueError('原录像已变化，请刷新后重试')
    _verify(file,{})
    return file

def _edit(ident, revision, tags, allowed, segment=None, game_mode=None,recording=None):
    labels = _tags(tags)
    item = get(ident, allowed)
    if item['revision'] != revision:
        raise ValueError('素材已更新，请刷新后再操作')
    labels = _with_mode(labels, item, game_mode, segment is not None)
    with _open(writing=True) as c, c:
        scope = _scope(c, allowed)
        c.execute('BEGIN IMMEDIATE')
        current = _read(c, ident, scope)
        if current['revision'] != revision:
            raise ValueError('素材已更新，请刷新后再操作')
        if segment:
            name, a, z = segment
            if current['kind'] != 'video':
                raise ValueError('只能从视频中创建片段')
            if recording:
                current=_recording(c,recording,scope)
                for source,stamp,migrate in _related(c,current,scope):
                    prior=c.execute('''SELECT id FROM items WHERE source=? AND original=? AND name=? AND a=? AND z=?
                                       AND id NOT LIKE 'game-%' AND id NOT LIKE 'pick-%' LIMIT 1''',
                                    (source,stamp,name,a,z)).fetchone()
                    if prior:
                        if migrate:
                            c.execute('UPDATE items SET source=?,original=?,version=? WHERE id=?',
                                      (current['source'],current['stamp'],_id(),prior['id']))
                        return _read(c,prior['id'],scope)
            ident = _id()
            c.execute('INSERT INTO items VALUES(?,?,?,?,?,?,?,?)',
                      (ident,current['source'],name,time.time(),a,z,current['stamp'],_id()))
        else:
            c.execute('UPDATE items SET version=? WHERE id=?', (_id(),ident))
            c.execute('DELETE FROM labels WHERE item=?', (ident,))
        c.executemany('INSERT INTO labels VALUES(?,?,?)', ((ident,t,i) for i,t in enumerate(labels)))
        return _read(c, ident, scope)

def tag(ident, revision, tags, allowed=None, *, game_mode=None):
    return _edit(ident,revision,tags,allowed,game_mode=game_mode)

def clip(ident, revision, name, a, z, tags, allowed=None, *, game_mode=None, recording=None):
    if not isinstance(name,str) or not 0 < len(name.strip()) <= 160 or any(ord(ch)<32 for ch in name):
        raise ValueError('片段名称需要 1 至 160 个字符')
    if any(type(t) not in (float,int) or not math.isfinite(t) for t in (a,z)) or not 0 <= a < z:
        raise ValueError('片段入出点无效')
    return _edit(ident, revision, tags, allowed, (name.strip(),a,z), game_mode,recording)

def _related(c,file,scope):
    """Resolve an exact source version. Never downgrade a saved copy to a link."""
    files='files' if scope=='roots' else 'permitted_files'
    yield file['source'],file['stamp'],False
    for source,stamp in c.execute(f'''SELECT f.id,o.original FROM recording_origins o JOIN {files} f
                        ON f.path=o.path COLLATE NOCASE WHERE o.source=? AND o.stamp=? AND f.id!=?''',
                     (file['source'],file['stamp'],file['source'])):
        yield source,stamp,True
    for source,stamp in c.execute(f'''SELECT o.source,o.stamp FROM recording_origins o JOIN {files} f
                      ON f.id=o.source AND f.stamp=o.stamp WHERE o.path=? COLLATE NOCASE AND o.original=?
                      AND f.id!=? AND NOT f.missing''',(file['path'],file['stamp'],file['source'])):
        yield source,stamp,False

def publish_match(match, recording, allowed=None):
    """Preserve a verified interval and any manually edited labels on repeat saves."""
    with _open(writing=True) as c, c:
        scope=_scope(c,allowed)
        c.execute('BEGIN IMMEDIATE')
        file=_recording(c,recording,scope)
        ident='game-'+hashlib.sha256(repr((file['source'],file['stamp'],match['a'],match['z'])).encode()).hexdigest()[:32]
        mode = mode_filter(match)
        for source,stamp,migrate in _related(c,file,scope):
            prior=c.execute("""SELECT id FROM items WHERE source=? AND original=? AND a=? AND z=? AND id LIKE 'game-%'""",
                            (source,stamp,match['a'],match['z'])).fetchone()
            if prior:
                if migrate:
                    c.execute('UPDATE items SET source=?,original=?,version=? WHERE id=?',
                              (file['source'],file['stamp'],_id(),prior['id']))
                break
        if prior:ident=prior['id']
        if not prior:
            c.execute('INSERT INTO items VALUES(?,?,?,?,?,?,?,?)',
                      (ident,file['source'],match['name'][:160],time.time(),match['a'],match['z'],file['stamp'],_id()))
            tags=_tags(list(dict.fromkeys(['整局']+match['tags']+([mode] if mode else []))))
            c.executemany('INSERT INTO labels VALUES(?,?,?)',((ident,t,i) for i,t in enumerate(tags)))
        elif mode:
            # Publishing a match saved before mode labels existed can fill the
            # blank. Never replace a mode or other labels edited in the library.
            previous = _read(c,ident,scope)
            if not previous['gameMode']:
                _tags([*previous['tags'], mode])
                c.execute('INSERT INTO labels VALUES(?,?,?)',(ident,mode,len(previous['tags'])))
                c.execute('UPDATE items SET version=? WHERE id=?',(_id(),ident))
        return _read(c,ident,scope)

def publish_picks(batch, *, allowed=None):
    """Commit selected intervals atomically after all recordings are available."""
    with _open(writing=True) as c, c:
        scope = _scope(c,allowed)
        c.execute('BEGIN IMMEDIATE')
        c.execute('''CREATE TABLE IF NOT EXISTS saved_picks(
            item TEXT PRIMARY KEY REFERENCES items(id), data TEXT NOT NULL)''')
        sources={}
        for pick in batch:
            record=pick['recording']
            if record['id'] not in sources:
                sources[record['id']]=_recording(c,record,scope)
            if sources[record['id']]['stamp']!=record['stamp']:
                raise ValueError('同一原片包含多个版本，请检查录像')
        result = dict(added=0,updated=0,skipped=0,items=[])
        now=time.time()
        for n,pick in enumerate(batch):
            file = sources[pick['recording']['id']]
            source,stamp = file['source'],file['stamp']
            ident='pick-'+pick['key']
            details=pick['selection']
            data=json.dumps(details,ensure_ascii=False,allow_nan=False,separators=(',',':'))
            old=c.execute('SELECT * FROM items WHERE id=?',(ident,)).fetchone()
            def defaults(info):
                return [v for v in (info['gameMode'],info['weapon']) if v]
            if old:
                moved=old['source']!=source or old['original']!=stamp
                if moved:
                    moved=next((migrate for sid,sig,migrate in _related(c,file,scope)
                                if (sid,sig)==(old['source'],old['original'])),None)
                    if moved is None:
                        raise ValueError('原片版本已变化，已保留上次保存的片段')
                    if moved:c.execute('UPDATE items SET source=?,original=? WHERE id=?',(source,stamp,ident))
                prior=_read(c,ident,scope)
                if not moved and (old['a'],old['z'],prior['selection'])==(pick['a'],pick['z'],details):
                    result['skipped']+=1
                    result['items'].append(dict(id=ident,revision=prior['revision']))
                    continue
                # Respect unrelated labels subsequently added in the library.
                labels=prior['tags'][:]
                for field in ('weapon','gameMode'):
                    previous,value=prior['selection'][field],details[field]
                    if previous!=value:
                        labels=[t for t in labels if t!=previous]
                        if value and (field!='gameMode' or not _mode(labels)):
                            labels.append(value)
                c.execute('UPDATE items SET a=?,z=?,name=?,version=? WHERE id=?',
                          (pick['a'],pick['z'],pick['name'],_id(),ident))
                c.execute('DELETE FROM labels WHERE item=?',(ident,))
                result['updated']+=1
            else:
                c.execute('INSERT INTO items VALUES(?,?,?,?,?,?,?,?)',
                          (ident,source,pick['name'],now-n*.00001,pick['a'],pick['z'],stamp,_id()))
                labels=defaults(details)
                result['added']+=1
            c.executemany('INSERT INTO labels VALUES(?,?,?)',((ident,t,i) for i,t in enumerate(_tags(labels))))
            c.execute('INSERT OR REPLACE INTO saved_picks VALUES(?,?)',(ident,data))
            item=_read(c,ident,scope)
            result['items'].append(dict(id=ident,revision=item['revision']))
        return result

def rename(ident,revision,name):
    with _open(writing=True) as c,c:
        c.execute('BEGIN IMMEDIATE')
        item=_read(c,ident,'roots')
        if item['revision']!=revision:raise ValueError('素材已变化，请刷新重试')
        default=item.get('defaultName',item['name'])
        name=environment.media_name(name,default)
        if name==item['name']:return item
        c.execute('CREATE TABLE IF NOT EXISTS item_names(item TEXT PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,name TEXT NOT NULL)')
        if name==default:c.execute('DELETE FROM item_names WHERE item=?',(ident,))
        else:c.execute('INSERT OR REPLACE INTO item_names VALUES(?,?)',(ident,name))
        c.execute('UPDATE items SET version=? WHERE id=?',(_id(),ident))
        return _read(c,ident,'roots')

def set_removed(ident,revision,removed):
    if not isinstance(removed,bool):raise ValueError('移除状态无效')
    with _open(writing=True) as c, c:
        c.execute('BEGIN IMMEDIATE')
        item=_read(c,ident,'roots')
        if item['revision']!=revision:raise ValueError('素材已变化，请刷新重试')
        c.execute('CREATE TABLE IF NOT EXISTS removed_items(item TEXT PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE)')
        if removed:c.execute('INSERT OR IGNORE INTO removed_items VALUES(?)',(ident,))
        else:c.execute('DELETE FROM removed_items WHERE item=?',(ident,))
        c.execute('UPDATE items SET version=? WHERE id=?',(_id(),ident))
        return dict(removed=removed)

def _folder_tree(c, roots):
    """Derive browsable folders solely from paths already in the local index."""
    paths = {Path(r['path']) for r in roots}
    registered = paths.copy()
    c.create_function('parent_folder',1,os.path.dirname,deterministic=True)
    for row in c.execute('SELECT DISTINCT parent_folder(path) FROM files'):
        p=Path(row[0])
        if p in paths:continue
        if '..' in p.parts or not any(parent in registered for parent in p.parents):continue
        while p not in paths:
            paths.add(p)
            p=p.parent
    folders=[]
    for p in sorted(paths,key=lambda x:str(x).casefold()):
        parent=next((a for a in p.parents if a in paths),None)
        owner=p if p in registered else next(a for a in p.parents if a in registered)
        folders.append(dict(id=_key(p),path=str(p),name=p.name or str(p),
                            parent=_key(parent) if parent else '',owner=_key(owner)))
    return folders


def search(query, allowed=None):
    """Filter the index without probing media. Bounds are Unix seconds, [since,until)."""
    if not isinstance(query,dict):
        raise ValueError('需要素材筛选参数')
    offset, limit = query.get('offset',0), query.get('limit',30)
    if type(offset) != int or type(limit) != int or not (0 <= offset < 2**63 and 1 <= limit <= 100):
        raise ValueError('分页需要非负偏移和 1 至 100 的页大小')
    dates = {'added':'i.added','modified':'f.modified'}
    order = {'added':'i.added DESC,i.name COLLATE NOCASE',
             'modified':'f.modified DESC,i.name COLLATE NOCASE','name':'fold(i.name)'}
    field, sort = query.get('dateField','added'), query.get('sort','added')
    if field not in dates or sort not in order:
        raise ValueError('不支持的日期来源或排序方式')
    where, params = [], []
    root, text, kind = query.get('root'), query.get('text'), query.get('kind')
    if root:
        where.append('r.id=?')
        params.append(root)
    if text:
        if not isinstance(text,str) or len(text) > 2048:
            raise ValueError('请缩短搜索词')
        term = text.strip().casefold()
        where.append('(instr(fold(i.name),?) OR instr(fold(f.path),?))')
        params.extend((term,term))
    if kind == 'clip':
        where.append('i.z IS NOT NULL')
    elif kind == 'savedMatch':
        where.append("i.z IS NOT NULL AND i.id LIKE 'game-%'")
    elif kind == 'savedPick':
        where.append("i.z IS NOT NULL AND i.id LIKE 'pick-%'")
    elif kind:
        if kind not in ('video','image','audio'):
            raise ValueError('未知素材类型')
        where.append('f.kind=? AND i.z IS NULL')
        params.append(kind)
    for k, op in [('since','>='),('until','<')]:
        value = query.get(k)
        if value is not None:
            if type(value) not in (int,float) or not math.isfinite(value):
                raise ValueError('请输入有效时间')
            where.append(dates[field] + op + '?')
            params.append(value)
    labels = _tags(query.get('tags',[]))
    mode = mode_filter(query)
    if mode and mode not in labels:
        labels.append(mode)
    if 'gameMode' in query and not mode:
        names = ','.join('?' for _ in environment.GAME_MODES)
        where.append(f'NOT EXISTS(SELECT 1 FROM labels l WHERE l.item=i.id AND l.tag IN ({names}))')
        params.extend(environment.GAME_MODES)
    for label in labels:
        where.append('EXISTS(SELECT 1 FROM labels l WHERE l.item=i.id AND l.tag=?)')
        params.append(label)
    with _open() as c:
        c.create_function('fold',1,str.casefold,deterministic=True)
        c.execute('BEGIN')
        scope = _scope(c,allowed)
        removed_only=allowed is None and query.get('removedOnly') is True
        if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='removed_items'").fetchone():
            where.append(('' if removed_only else 'NOT ')+'EXISTS (SELECT 1 FROM removed_items h WHERE h.item=i.id)')
        elif removed_only:where.append('0')
        if _has_archives(c):
            # Keep existing ids and labelled entries. Suppress only the unlabelled
            # whole-file alias added by analysis when auto-archiving was disabled.
            where.append("""NOT (i.z IS NULL AND i.name=i.baseName AND i.id IN (SELECT source FROM linked_recordings)
                       AND NOT EXISTS (SELECT 1 FROM labels l WHERE l.item=i.id)
                       AND EXISTS (SELECT 1 FROM recording_origins o JOIN """+
                       ('files' if allowed is None else 'permitted_files')+""" m ON m.id=o.source
                         WHERE o.path=f.path AND o.original=f.stamp AND m.id!=f.id AND m.stamp=o.stamp AND NOT m.missing))""")
        roots = [dict(id=r[0],path=r[1],name=Path(r[1]).name)
                 for r in c.execute(f'SELECT id,path FROM {scope} ORDER BY fold(path)')]
        extra={}
        if allowed is None and query.get('tree') is True:
            folders=extra['folders']=_folder_tree(c,roots)
            if query.get('folder'):
                selected=next((f for f in folders if f['id']==query['folder']),None)
                if not selected:where.append('0')
                else:
                    where.append('instr(fold(f.path),?)=1')
                    params.append(os.path.join(selected['path'],'').casefold())
            # Parent and child registrations can contain the same original.
            # Show one file, preferring a labelled entry, but retain all saved cuts.
            if any(f['parent'] and f['owner']==f['id'] for f in folders):
                named="EXISTS(SELECT 1 FROM item_names n WHERE n.item=m.id) DESC," if _has_names(c) else ''
                where.append(f"""(i.z IS NOT NULL OR i.id IN (
                    SELECT id FROM (SELECT m.id, row_number() OVER (
                        PARTITION BY fold(m.path) ORDER BY m.missing, {named}
                        EXISTS(SELECT 1 FROM labels l WHERE l.item=m.id) DESC,
                        length(d.path) DESC, m.id) AS rank
                        FROM files m JOIN roots d ON d.id=m.root) WHERE rank=1))""")
        source = _from(c,scope)
        labels = [r[0] for r in c.execute('SELECT DISTINCT l.tag' + source + ' JOIN labels l ON l.item=i.id ORDER BY l.tag')]
        filtered = source + (' WHERE ' + ' AND '.join(where) if where else '')
        total = c.execute('SELECT count(*)' + filtered, params).fetchone()[0]
        stmt = _SELECT + filtered + ' ORDER BY ' + order[sort] + ',i.id LIMIT ? OFFSET ?'
        items = [_item(c,row) for row in c.execute(stmt,[*params,limit,offset])]
        return dict(roots=roots,tags=labels,items=items,total=total,**extra,
                    nextOffset=offset+limit if offset+limit < total else None)
