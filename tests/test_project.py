"""Storage regressions. Run with embedded python.exe -I -B -X utf8 test_project.py TEMP_ROOT."""
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
from contextlib import closing

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'backend'))
import project
from project import Project, describe

class Database:
    """No Library construction, media decoders, observers, or background analysis."""
    def __init__(self, home):
        self.home = home
        self.db = sqlite3.connect(home / 'library.db', isolation_level=None, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.guard = threading.RLock()

    def query(self, sql):
        with self.guard:
            return [dict(r) for r in self.db.execute(sql)]

    def close(self):
        self.db.close()

def denied(f, *args, **kw):
    try:
        f(*args, **kw)
    except ValueError as e:
        return str(e)
    raise AssertionError('accepted invalid request: ' + str(args))

def contents(folder):
    return {p.relative_to(folder): (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).digest())
            for p in folder.rglob('*') if p.is_file() and p.name!=project.LOCK}

def legacy_db(old):
    old.mkdir()
    db = Database(old)
    c = db.db
    c.executescript("""
        PRAGMA journal_mode=WAL;
        PRAGMA wal_autocheckpoint=0;
        CREATE TABLE files(id INTEGER PRIMARY KEY,path TEXT,stamp TEXT,status TEXT,progress REAL,meta TEXT,error TEXT);
        CREATE TABLE events(id INTEGER PRIMARY KEY,job INTEGER,k TEXT,t REAL,raw REAL,battle INTEGER,side TEXT,evidence TEXT,pts INTEGER);
        CREATE TABLE choices(id INTEGER PRIMARY KEY,data TEXT);
        CREATE TABLE preferences(key TEXT PRIMARY KEY,value TEXT);
        CREATE TABLE revisions(id INTEGER PRIMARY KEY,created TEXT,label TEXT,body TEXT);
        CREATE TABLE soundtracks(id TEXT PRIMARY KEY,data TEXT);
        CREATE TABLE assets(id TEXT PRIMARY KEY,data TEXT);
        CREATE TABLE sequences(id INTEGER PRIMARY KEY,parent INTEGER,created TEXT,label TEXT,body BLOB);
        INSERT INTO events VALUES(1,1,'star',1,1,0,'','manual',0);
        INSERT INTO choices VALUES(1,'{"state":"keep"}');
        INSERT INTO revisions VALUES(7,'now','rough','{}');
        INSERT INTO sequences VALUES(8,0,'now','fine',x'4567');
    """)
    uid = 'b' * 32
    for k, v in dict(sequence=[1],fineHead=8,fineRedo=[],mix={'music':uid},gap=3.5,
                     agents=True,frames=True,watch=True,directory='ignored',obsMode='portable').items():
        c.execute('INSERT INTO preferences VALUES(?,?)', (k,json.dumps(v)))
    original = old / 'example.mp4'
    original.write_bytes(b'demo')
    c.execute("INSERT INTO files VALUES(1,?,?,'识别中',5,'{}','')", (str(original),project._stamp(original)))
    imported = old / '待导入' / 'sample.jpg'
    imported.parent.mkdir()
    imported.write_bytes(b'image')
    asset = dict(id='a',name=imported.name,stamp=project._stamp(imported),path=str(imported),kind='image')
    c.execute("INSERT INTO assets VALUES('a',?)",(json.dumps(asset),))
    song = old / '音乐' / uid / 'source.wav'
    song.parent.mkdir(parents=True)
    song.write_bytes(b'music')
    song.with_name('peaks.bin').write_bytes(b'peaks')
    track = dict(id=uid,stamp=project._stamp(song),name='配乐',ext='.wav')
    c.execute('INSERT INTO soundtracks VALUES(?,?)', (uid,json.dumps(track)))
    assert (old / 'library.db-wal').stat().st_size > 0
    return db

def migration(tmp):
    old = tmp / 'old'
    with closing(legacy_db(old)) as source:
        manifest = tmp / '新工程' / '甲.s3proj'
        assert source.query('SELECT status FROM files') == [{'status':'识别中'}]
        # Even SELECT on the old connection may change WAL reader marks in -shm.
        rows = {t:source.query('SELECT * FROM '+t) for t in ['events','choices','revisions','sequences','assets','soundtracks']}
        hashes = contents(old)
        with closing(Project(manifest, True, old/'library.db')) as p, closing(Database(p.home)) as db:
            assert p.info() == describe(manifest)
            assert contents(old) == hashes, 'migration touched the old WAL, database or media'
            assert db.query('SELECT status FROM files') == [{'status':'中断'}]
            prefs = {r['key']:json.loads(r['value']) for r in db.query('SELECT * FROM preferences')}
            assert prefs.keys() == {'gap','mix','fineHead','fineRedo','sequence'}
            for table, expected in rows.items():
                assert expected == db.query('SELECT * FROM '+table)
            assert not list((p.home / '待导入').iterdir())
            assert p.missing(db) == []
            song = p.home / '音乐' / prefs['mix']['music'] / 'source.wav'
            assert song.read_bytes() == b'music' and song.with_name('peaks.bin').read_bytes() == b'peaks'
            song.write_bytes(b'changed')
            assert [m['kind'] for m in p.missing(db)] == ['music']
            assert contents(old) == hashes
            # Mutations below affect only the synthetic test source.
            (old / 'example.mp4').unlink()
            (old / '待导入' / 'sample.jpg').unlink()
            assert {m['kind'] for m in p.missing(db)} == {'image','music','recording'}
        # Force a concurrent old-version commit between snapshot copy and publication.
        original_copy = project.disk_guard.copy
        def racing_copy(src, dst, path):
            result = original_copy(src,dst,path)
            if Path(src.name).name == 'library.db-wal':
                source.db.execute("INSERT INTO choices VALUES(2,'{}')")
            return result
        project.disk_guard.copy = racing_copy
        bad = tmp / 'bad' / 'bad.s3proj'
        try:
            assert '旧版' in denied(Project, bad, True, old/'library.db')
        finally:
            project.disk_guard.copy = original_copy
        assert not list(bad.parent.iterdir())
        source.db.execute("UPDATE soundtracks SET data='{}'")
        denied(Project, bad, True, old/'library.db')
        assert not list(bad.parent.iterdir())
    with closing(Project(manifest)) as p:
        assert p.name == '甲'
    print('OK migration: committed WAL, immutable old bytes/mtime, history, settings, copied music, external references, mutation rollback')

def locks(tmp):
    a = tmp / 'A' / '同名.s3proj'
    b = tmp / 'B' / '同名.s3proj'
    b.parent.mkdir()
    with closing(Project(a,True)) as first, closing(Project(b,True)) as second:
        assert first.id != second.id
        before = contents(a.parent)
        assert '占用' in denied(Project, a)
        code = """import sys
sys.path.insert(0,sys.argv[1])
from project import Project
try:
    p = Project(sys.argv[2])
except ValueError as exc:
    if '占用' in str(exc):sys.exit(0)
    raise
sys.exit(1)
"""
        result = subprocess.run([sys.executable,'-I','-B','-X','utf8','-c',code,str(Path(project.__file__).parent),str(a)],
                                timeout=15,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        assert result.returncode == 0
        assert before == contents(a.parent)
        denied(Project, a, True)
        assert describe(a) == first.info()
    with closing(Project(a)) as p:
        assert first.info() == p.info()
    # Skip Python cleanup completely. Only the OS is able to release this lock.
    code = """import os,sys
sys.path.insert(0,sys.argv[1])
from project import Project
p=Project(sys.argv[2])
os._exit(23)
"""
    result = subprocess.run([sys.executable,'-I','-B','-X','utf8','-c',code,str(Path(project.__file__).parent),str(a)],
                            timeout=15,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    assert result.returncode == 23
    with closing(Project(a)) as p:
        assert first.id == p.id
    print('OK locks: different projects concurrently, same process and subprocess denied, release and reopen after abnormal exit')

def snapshots(tmp):
    with closing(Project(tmp / 'backup' / '快照.s3proj', True)) as p, closing(Database(p.home)) as db:
        conn = db.db
        conn.execute('PRAGMA journal_mode=WAL')
        conn.execute('CREATE TABLE preferences(key TEXT PRIMARY KEY,value TEXT)')
        conn.execute("INSERT INTO preferences VALUES('n','0')")
        conn.execute('BEGIN IMMEDIATE')
        denied(p.backup, db)
        conn.execute('ROLLBACK')
        preserved = p.autosave / 'user.db'
        preserved.write_bytes(b'keep')
        def task(n):
            with db.guard:
                conn.execute("UPDATE preferences SET value=? WHERE key='n'",(str(n),))
            return p.backup(db)
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            saved = list(pool.map(task, range(10)))
        assert len(set(x['path'] for x in saved)) == 10
        assert len(list(p.autosave.glob('studio-*.db'))) == project.BACKUP_LIMIT
        assert preserved.read_bytes() == b'keep'
        for f in p.autosave.glob('studio-*.db'):
            with closing(sqlite3.connect(f.as_uri()+'?mode=ro&immutable=1',uri=True)) as c:
                assert c.execute('PRAGMA quick_check').fetchone() == ('ok',)
                assert c.execute('SELECT id FROM studio_project').fetchone() == (p.id,)
                assert c.execute('SELECT value FROM preferences').fetchone()
        json.dumps(saved)
        assert not list(p.autosave.glob('*.db-*'))
    print('OK backups: concurrent calls, ten standalone snapshots, five retained, transaction guard, unrelated files preserved')

def boundaries(tmp):
    a = tmp / 'C' / 'test.s3proj'
    for bad in ('relative.s3proj',tmp / '..' / 'x.s3proj',tmp / 'CON.s3proj',tmp / 'bad:.s3proj',tmp / 'x.db',None):
        denied(Project,bad,True)
    with closing(Project(a,True)) as p:
        home = p.home
    doc = a.read_bytes()
    for invalid in (b'{}',doc[:-1]+b',"schema":2}',b'[]',doc[:-1]+b',"home":"../../"}',b'a'*8200):
        a.write_bytes(invalid)
        denied(Project,a)
        denied(describe,a)
    a.write_text(json.dumps(dict(json.loads(doc),id='f'*32)),encoding='utf-8')
    denied(Project,a)
    a.write_bytes(doc)
    alias = a.with_name('other.s3proj')
    alias.write_bytes(doc)
    denied(Project,a)
    alias.unlink()
    path = home / 'library.db'
    link = tmp / 'alias.db'
    os.link(path,link)
    denied(Project,a)
    link.unlink()
    path.rename(home/'missing.db')
    denied(Project,a)
    assert not path.exists()
    (home/'missing.db').rename(path)
    dest = tmp / 'outside'
    dest.mkdir()
    j = home / '音乐' / 'redirected'
    if os.name == 'nt':
        import _winapi
        _winapi.CreateJunction(str(dest),str(j))
    else:
        j.symlink_to(dest,target_is_directory=True)
    try:
        denied(Project,a)
        denied(Project,j/'escaped.s3proj',True)
        assert not list(dest.iterdir())
    finally:
        if os.name == 'nt':j.rmdir()
        else:j.unlink()
    p.autosave.rmdir()
    with closing(Project(a)) as q:
        assert q.autosave.is_dir()
    print('OK boundaries: filenames, schema, ID, duplicates, missing DB, hard links, directory redirection')

if __name__ == '__main__':
    base = Path(sys.argv[1]).resolve() if len(sys.argv)>1 else None
    if base:base.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base) as root:
        for test in (locks,boundaries,migration,snapshots):
            test(Path(root))
