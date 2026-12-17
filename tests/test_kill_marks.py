"""Run with the staged Python runtime and a stage directory argument."""
import csv
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
import app, agent_api, catalog, editor, exporter, library


def reject(fn, *args, **kw):
    try:
        fn(*args, **kw)
    except ValueError:
        return
    raise AssertionError('invalid edit accepted')


with tempfile.TemporaryDirectory() as temp:
    root = Path(temp)
    os.environ['S3STUDIO2_HOME'] = str(root/'profile')
    db = app.db = library.Library(root/'db',session={'agents':True},offline=True)
    # This fixture specifically checks that deleting 12 splits 10 and 15.
    assert db.follow_gap and db.gap==5
    db.set_gap(4)
    source = root/'test.mp4'
    source.write_bytes(b'metadata fixture')
    meta = dict(rate='30000/1001',duration=100, weapons={'1':'中刷'}, modes={'1':'区域'})
    for job in [1, 2]:
        db.write('insert into files values(?,?,?,?,?,?,?)',job,str(source),library.fingerprint(source),
                 '已完成',100,json.dumps(meta),'')
    db.event(1,'session_start',1,b=1)
    a,b,c=[db.event(1,'kill',t,b=1,ev='slide',pts=t*100) for t in [10,12,15]]
    d=db.event(1,'kill',23,b=1,ev='slide')
    db.event(1,'session_end',30,b=1)
    star=db.star(1,11)
    other=db.event(2,'kill',23)
    db.save(a,state='keep',a=8,z=16.5,note='test',hits={str(a):9.8,str(c):14.5})
    db.save(d,state='keep',note='second')
    db.setpref('sequence',[d,a])
    def edit(action,**fields):
        return app.action(dict(op='killMarker',action=action,job=1,revision=editor.revision(db),**fields))
    def undo(result):
        return edit('undo',undoToken=result['undoToken'])
    def seq():
        return [x['id'] for x in catalog.contents(db)[2]]
    initial=editor.revision(db)
    for wrong in (star,other,-1,None):
        reject(edit,'remove',event=wrong)
    for bad in (-1,100,None,True,10.001,float('inf')):
        reject(edit,'add',time=bad)
    assert initial==editor.revision(db)
    r=edit('remove',event=a)
    matches,xs=db.indexed(1)
    g=next(x for x in xs if x['id']==b)
    assert matches[0]['kills']==3 and g['count']==2 and g['hits']=={str(c):14.5}
    assert g['choice']['note']=='test' and g['a']==8 and g['z']==16.5 and seq()==[d,b]
    assert all(e['id']!=a for e in db.visible_events(1))
    reject(app.action,dict(op='killMarker',action='remove',job=1,event=b,revision=initial))
    undo(r)
    assert initial==editor.revision(db)
    r=edit('remove',event=b)
    assert db.indexed(1)[0][0]['multi']==0 and seq()==[d,a]
    assert next(x for x in db.clips(1) if x['id']==c)['hits']=={str(c):14.5}
    undo(r)
    assert initial==editor.revision(db)
    r=edit('add',time=7)
    g=db.clips(1)[0]
    assert g['usable'] and seq()==[d,r['event']] and g['weapon']=='中刷' and g['gameMode']=='区域'
    undo(r)
    r=edit('add',time=19)
    assert seq()==[d,a] and all(x['usable'] for x in db.clips(1))
    undo(r)
    r=edit('move',event=b,time=13.2)
    assert initial!=editor.revision(db)
    assert next(e for e in db.visible_events(1) if e['id']==b)['raw']==12
    undo(r)
    assert initial==editor.revision(db)
    r=edit('remove',event=d)
    assert seq()==[a]
    undo(r)
    assert seq()==[d,a]
    session=SimpleNamespace(db=db)
    for mode in ['desktop','headless']:
        def call(action,**fields):
            args=dict(job=1,action=action,revision=editor.revision(db),**fields)
            agent_api.validate(mode,'edit_kill_marker',args)
            return agent_api.invoke(session,'edit_kill_marker',args)
        db.autopilot=False
        reject(call,'add',time=27)
        db.autopilot=True
        r=call('add',time=27)
        call('undo',undoToken=r['undoToken'])
        assert initial==editor.revision(db)
    db.update(1,status='录制中')
    manual=edit('add',time=18)['event']
    with patch.object(library,'refine') as refine:
        def race(_, times, stop, **kwargs):
            assert 18 not in times
            edit('remove',event=b)
            edit('move',event=d,time=25)
            return {i:(t+.02,None,1) for i,t in enumerate(times)},[]
        refine.side_effect=race
        db.finish(1,source,meta)
    rows={e['id']:e for e in db.visible_events(1)}
    assert b not in rows and rows[d]['t']==25 and rows[manual]['t']==18
    out=Path(exporter.package(db,'job',1)['folder'])
    with (out/'选段.csv').open(encoding='utf-8-sig') as f:
        items=list(csv.DictReader(f))
        assert '动作标签' not in items[0] and all(None not in row for row in items)
        assert any('18' in row['击杀点秒'] for row in items)
    db.db.close()
    db=library.Library(root/'db',offline=True)
    assert rows=={e['id']:e for e in db.visible_events(1)}
    db.db.close()
    print('PASS marker validation, regrouping, trims/order/notes, undo, MCP permissions, live calibration, CSV and reopen')
