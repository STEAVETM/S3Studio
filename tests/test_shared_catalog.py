"""Standalone regression tests. Only synthetic media under the temporary test root."""
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import closing

sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'src' / 'backend'))
sys.dont_write_bytecode = True
import environment
import shared_catalog as shared

def rejected(fn, *args):
    try:
        fn(*args)
    except ValueError as e:
        return str(e)
    raise AssertionError('accepted invalid or stale operation: '+str(args))

def stamp(p):
    s = p.stat()
    return (s.st_size,s.st_mtime_ns,hashlib.sha256(p.read_bytes()).hexdigest())

def startup():
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        assert all(not page['roots'] for page in pool.map(shared.search,[{} for _ in range(6)]))
    print('OK concurrent index initialization')

def fixture(root):
    a,b = root/'素材-1',root/'素材-11'
    (a/'镜头').mkdir(parents=True)
    b.mkdir()
    video = a/'镜头'/'100%_AAA.MP4'
    image = a/'bg.jpeg'
    audio = a/'song.wav'
    secret = b/'other.mp4'
    for index, path in enumerate((video,image,audio,secret)):
        path.write_bytes(b'test media' + bytes([index]))
        os.utime(path, (1650000000,1650000000+index))
    (a/'ignored.txt').write_text('not media',encoding='utf-8')
    expected = {p:stamp(p) for p in [video,image,audio,secret]}
    first = shared.scan(a)
    assert first['added'] == 3 and not first['missing'] and not first['updated']
    assert shared.scan(b)['added'] == 1
    assert shared.search({'text':'100%_aaa'})['total'] == 1
    assert shared.search({'text':'镜头'})['total'] == 1
    src = shared.search({'root':first['root'],'kind':'video'})['items'][0]
    assert src['path'] == str(video) and src['z'] is None and not src['clip']
    src1 = shared.tag(src['id'],src['revision'],[' 测试 ','A','A'])
    assert src1['tags'] == ['测试','A']
    rejected(shared.tag,src['id'],src['revision'],[])
    rejected(shared.clip,src['id'],src['revision'],'old',0,1,[])
    sub = shared.clip(src1['id'],src1['revision'],'重点镜头',1.25,2.5,['测试','B'])
    assert sub['source'] == src1['id'] and sub['clip'] and sub['a'] == 1.25 and sub['z'] == 2.5
    assert shared.get(sub['id']) == sub
    probes = []
    original_probe = shared._fingerprint
    def probe(path):
        probes.append(path)
        return original_probe(path)
    shared._fingerprint = probe
    try:
        assert shared.get_many([src1['id'],sub['id'],src1['id']],[a]) == [src1,sub,src1]
        assert probes == [video]
    finally:
        shared._fingerprint = original_probe
    assert shared.search({'kind':'clip'})['items'] == [sub]
    assert shared.search({'tags':['测试','B']})['items'] == [sub]
    assert shared.search({'tags':['A','B']})['total'] == 0
    assert shared.search({'tags':['测试']})['total'] == 2
    for a0,z0 in ((0,0),(-1,5),(2,1),(1,float('nan'))):
        rejected(shared.clip,src1['id'],src1['revision'],'bad',a0,z0,[])
    img = shared.search({'kind':'image'})['items'][0]
    rejected(shared.clip,img['id'],img['revision'],'image',0,1,[])
    assert shared.search({'dateField':'modified','since':1650000001,'until':1650000002})['items'] == [img]
    assert shared.search({'dateField':'added','since':src1['added'],'until':sub['added']})['total'] == 4
    assert shared.search({'sort':'added'})['items'][0]['id'] == sub['id']
    assert shared.search({'sort':'modified'})['items'][0]['path'] == str(secret)
    assert shared.scan(a) == dict(root=first['root'],added=0,updated=0,missing=0)
    assert shared.get(src1['id']) == src1
    assert shared.get(sub['id']) == sub
    assert all(stamp(p)==v for p,v in expected.items())
    print('OK files untouched, labels, stale edits, clip bounds, both dates, repeat scan')
    return a,b,src1,sub

def grants(a,b,src,sub):
    hidden = shared.search({},[b])['items'][0]
    hidden = shared.tag(hidden['id'],hidden['revision'],['private-label'])
    original = Path.lstat
    def guarded(path,*args,**kwargs):
        if path.is_relative_to(b):
            raise AssertionError('unauthorised path inspected')
        return original(path,*args,**kwargs)
    Path.lstat = guarded
    try:
        visible = shared.search({},[a])
        assert len(visible['roots']) == 1 and visible['total'] == 4
        assert 'private-label' not in json.dumps(visible) and b.name not in json.dumps(visible,ensure_ascii=False)
        assert shared.search({},[]) == dict(roots=[],items=[],tags=[],total=0,nextOffset=None)
        assert shared.search({'root':hidden['root']},[a])['total'] == 0
        assert shared.search({'tags':['private-label']},[a])['total'] == 0
        rejected(shared.get,hidden['id'],[a])
        rejected(shared.get_many,[src['id'],hidden['id']],[a])
        rejected(shared.tag,hidden['id'],hidden['revision'],['new'],[a])
        rejected(shared.clip,hidden['id'],hidden['revision'],'new',1,2,[],[a])
        assert shared.get(sub['id'],[a]) == sub
        assert shared.search({},[a/'镜头'])['total'] == 0
        assert shared.scan(a/'镜头')['added'] == 1
        assert shared.search({},[a/'镜头'])['total'] == 1
        assert shared.get(src['id'],[a]) == src
    finally:
        Path.lstat = original
    print('OK grant isolation, no file access for hidden roots, parent and nested registrations')

def replace(a,src,sub):
    p = Path(src['path'])
    old = p.stat()
    p.write_bytes(b'z' * old.st_size)
    os.utime(p,ns=(old.st_atime_ns,old.st_mtime_ns))
    rejected(shared.get,sub['id'])
    rejected(shared.get_many,[src['id'],sub['id']])
    rejected(shared.get,src['id'])
    assert shared.scan(a)['updated'] == 1
    current = shared.get(src['id'])
    assert current['revision'] != src['revision'] and current['stamp'] != src['stamp']
    assert current['added'] == src['added'] and current['tags'] == src['tags']
    rejected(shared.get,sub['id'])
    expired = shared.search({'kind':'clip'})['items'][0]
    assert expired['changed'] and expired['missing']
    new = shared.clip(current['id'],current['revision'],'重选',2,5,['new'])
    assert not new['changed']
    p.rename(p.with_suffix('.offline'))
    assert shared.scan(a)['missing'] == 1
    rejected(shared.get,new['id'])
    p.with_suffix('.offline').rename(p)
    assert shared.scan(a)['missing'] == 0
    assert shared.get(new['id'])['added'] == new['added']
    print('OK same-size same-mtime replacement, expired intervals, disconnect and reconnect')

def concurrency(a,src):
    original = shared._walk
    started, release = threading.Event(),threading.Event()
    def waiting(root):
        yield from original(root)
        started.set()
        assert release.wait(10)
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        shared._walk = waiting
        try:
            pending = pool.submit(shared.scan,a)
            assert started.wait(10)
            current = shared.get(src['id'])
            def set_label(i):
                try:
                    return shared.tag(src['id'],current['revision'],[str(i)])
                except ValueError as e:
                    assert '刷新' in str(e)
                    return None
            saved = [r for r in pool.map(set_label,range(3)) if r]
            assert len(saved)==1
        finally:
            release.set()
            shared._walk = original
        assert pending.result(timeout=10)['updated']==0
        assert shared.get(src['id']) == saved[0]
    code = """import sys
sys.path.insert(0,sys.argv[1])
import shared_catalog as m
x=m.get(sys.argv[2])
m.tag(x['id'],x['revision'],['child'])
"""
    subprocess.run([sys.executable,'-I','-B','-X','utf8','-c',code,str(Path(shared.__file__).parent),src['id']],
                   check=True,timeout=15,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    assert shared.get(src['id'])['tags'] == ['child']
    print('OK concurrent metadata edit during scan, stale writers rejected, second process sees same index')

def pages(root):
    many = root/'pages'
    many.mkdir()
    for i in range(311):
        (many/f'shot_{i:04}.webm').write_bytes(b'video')
    before = time.perf_counter()
    result = shared.scan(many)
    after = time.perf_counter()
    offset,rows = 0,[]
    while offset is not None:
        query = {'root':result['root'],'sort':'name','limit':49,'offset':offset}
        part = shared.search(query,[many])
        assert part['total'] == 311
        rows.extend(part['items'])
        offset=part['nextOffset']
    assert [r['name'] for r in rows] == [f'shot_{i:04}.webm' for i in range(311)]
    rejected(shared.search,{'offset':-1})
    rejected(shared.search,{'limit':101})
    print('OK seven pages, 311 files, scan ms',round((after-before)*1000),'query ms',round((time.perf_counter()-after)*1000))

def location(root,src):
    first = environment.shared_index()
    old = environment.shared_index
    second = root/'另一索引'
    environment.shared_index = lambda: second
    try:
        assert not shared.search({})['roots']
        rejected(shared.get,src['id'])
        assert (second/'catalog.db').exists()
    finally:
        environment.shared_index = old
    assert first != second and (first/'catalog.db').exists()
    assert shared.get(src['id'])['tags'] == ['child']
    with closing(sqlite3.connect(first/'catalog.db')) as db:
        assert db.execute('PRAGMA quick_check').fetchone() == ('ok',)
    print('OK switch index location and restore, SQLite integrity')

def links(root):
    target,public=root/'other',root/'public'
    target.mkdir()
    public.mkdir()
    p=target/'video.mp4'
    p.write_bytes(b'not imported')
    os.link(p,public/'hard.mp4')
    redirect=public/'redirect'
    if os.name=='nt':
        import _winapi
        _winapi.CreateJunction(str(target),str(redirect))
    else:
        redirect.symlink_to(target,target_is_directory=True)
    try:
        assert shared.scan(public)['added']==0
        rejected(shared.scan,redirect)
    finally:
        if os.name=='nt':redirect.rmdir()
        else:redirect.unlink()
    print('OK skip hard links and directory redirects')

if __name__ == '__main__':
    base=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else None
    if base:base.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        folder=Path(tmp).resolve()
        os.environ['S3STUDIO2_HOME']=str(folder/'test-home')
        assert environment.shared_index() == folder/'test-home'/'Shared'
        startup()
        a,b,x,y=fixture(folder)
        grants(a,b,x,y)
        replace(a,x,y)
        concurrency(a,x)
        pages(folder)
        location(folder,x)
        links(folder)
