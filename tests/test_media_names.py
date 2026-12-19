"""Run with staged Python, the new stage and optionally a previous installation."""
from pathlib import Path
import hashlib, json, os, subprocess, sys, tempfile

stage=Path(sys.argv[1]).resolve()
legacy=Path(sys.argv[2]).resolve() if len(sys.argv)>2 else stage
sys.path.insert(0,str(stage))
import app, library, sequence, shared_catalog as shared, public_media

old_read=r"""
import sys, json
from pathlib import Path
stage,root,mode=map(Path,sys.argv[1:])
sys.path.insert(0,str(stage))
import library,shared_catalog as shared,sequence
db=library.Library(root/'project',offline=True)
db.project_id='name-test'
try:
    if str(mode)=='create':
        movie=root/'footage'/'old.mp4'
        shared.scan(movie.parent)
        job=db.enqueue(movie)
        db.update(job,status='已完成',progress=8,meta=dict(duration=8,tracks=0))
        e=db.star(job,3)
        db.save(e,state='keep',a=1,z=6)
        p=sequence.change(db,dict(action='open'))
        (root/'before.json').write_text(json.dumps(p['clips']))
    assert db.jobs_list()[0]['name']=='old.mp4'
    assert any(i['name']=='old.mp4' for i in shared.search({})['items'])
    assert sequence.view(db)['clips']==json.loads((root/'before.json').read_text())
    assert db.db.execute('pragma integrity_check').fetchone()[0]=='ok'
    with shared._open() as c:assert c.execute('pragma integrity_check').fetchone()[0]=='ok'
finally:db.db.close()
"""

def old(root,mode):
    subprocess.run([legacy/'runtime/python.exe','-I','-B','-X','utf8','-c',old_read,
                    str(legacy),str(root),mode],check=True)

def rejects(fn):
    try:fn()
    except ValueError:return
    raise AssertionError('accepted invalid or stale rename')

with tempfile.TemporaryDirectory(dir=stage.parent) as temp:
    root=Path(temp)
    home=root/'profile';home.mkdir()
    os.environ['S3STUDIO2_HOME']=str(home)
    (home/'Preferences.json').write_text(json.dumps(dict(sharedFolder=str(root/'footage'),diskReserveGB=0)))
    movie=root/'footage'/'old.mp4';movie.parent.mkdir()
    subprocess.run([stage/'bin/ffmpeg.exe','-nostdin','-loglevel','error','-f','lavfi','-i',
                    'color=c=blue:s=320x180:r=30:d=8','-c:v','libx264','-threads','2',movie],check=True)
    digest=hashlib.sha256(movie.read_bytes()).digest()
    old(root,'create')
    db=app.db=library.Library(root/'project',offline=True)
    db.project_id='name-test'
    try:
        job=db.jobs_list()[0]
        initial=sequence.view(db)
        asset=initial['assets'][0]
        def record(previous,name):
            return app.action(dict(op='renameRecording',job=job['id'],previous=previous,name=name))
        def edit(previous,name):
            return app.action(dict(op='fine',action='binRename',asset=asset['id'],
                                   previous=previous,name=name,revision=initial['revision']))
        def rename(item,name):
            return public_media.run(db,'rename',dict(id=item['id'],revision=item['revision'],name=name))
        file=shared.search({})['items'][0]
        for invalid in ('  ','bad\nname','x'*161,None):
            rejects(lambda:record('old.mp4',invalid))
            rejects(lambda:edit(asset['name'],invalid))
            rejects(lambda:rename(file,invalid))
        record('old.mp4',' 录像 A ')
        db._analysis_update(job['id'],job['meta'])
        assert db.jobs_list()[0]['name']=='录像 A'
        rejects(lambda:record('old.mp4','不应提交'))
        current=sequence.view(db)['assets'][0]
        changed=edit(current['name'],'项目 A')
        assert changed['clips']==initial['clips'] and changed['version']==initial['version']
        assert changed['assets'][0]['name']=='项目 A'
        rejects(lambda:edit(current['name'],'已过期'))
        saved=rename(file,'素材 A.1')
        rejects(lambda:rename(file,'已过期'))
        segment=shared.clip(saved['id'],saved['revision'],'摘录',1,4,['片段'])
        sub=rename(segment,'片段 B')
        assert (sub['a'],sub['z'],sub['tags'])==(1,4,['片段'])
        shared.scan(movie.parent)
        assert [i['name'] for i in shared.search(dict(text='素材 A',tree=True,sort='name'))['items']]==['素材 A.1']
        assert shared.get(sub['id'])['name']=='片段 B'
        assert rename(sub,sub['defaultName'])['name']=='摘录'
        assert db.jobs_list()[0]['name']=='录像 A' and sequence.view(db)['assets'][0]['name']=='项目 A'
        print('PASS separate names, bounds, refresh, stale changes, search, timeline and original media')
    finally:db.db.close()
    if legacy!=stage:
        old(root,'read')
        print('PASS previous client opened renamed recording, project and catalogue')
    db=app.db=library.Library(root/'project',offline=True)
    db.project_id='name-test'
    try:
        j=db.jobs_list()[0]
        assert j['name']=='录像 A'
        record(j['name'],j['defaultName'])
        m=sequence.view(db)['assets'][0]
        assert m['name']=='项目 A'
        edit(m['name'],m['defaultName'])
        original=shared.get(file['id'])
        assert original['name']=='素材 A.1'
        rename(original,original['defaultName'])
        assert db.jobs_list()[0]['name']==shared.get(file['id'])['name']=='old.mp4'
        assert sequence.view(db)['assets'][0]['name']==asset['name']
        assert movie.exists() and hashlib.sha256(movie.read_bytes()).digest()==digest
        print('PASS reopened and restored all original names without changing original file')
    finally:db.db.close()
