"""Regression for source identities vs. kills visible inside a trimmed clip."""
import json, os, sys, tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
import agent_api, app, catalog, editor, exporter, library, sequence

with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp)
    os.environ['S3STUDIO2_HOME']=str(root/'config')
    def load():
        db=app.db=library.Library(root/'db',session={'agents':True},offline=True)
        db.autopilot=True
        return db
    db=load()
    media=root/'sample.mp4'
    media.write_bytes(b'fixture')
    meta=dict(rate='60',height=1080,width=1920,duration=60,tracks=1)
    for job in (1,2):
        db.write('insert into files values(?,?,?,?,?,?,?)',job,str(media),library.fingerprint(media),
                 '已完成',60,json.dumps(meta),'')
    db.event(1,'session_start',0,b=1)
    left,mid,right=[db.event(1,'kill',t,b=1,ev='slide',pts=t*100) for t in (8,19,30)]
    db.event(1,'removed_kill',10,b=1)
    db.event(1,'rejected',12,b=1)
    db.event(2,'kill',15,ev='slide')
    star=db.star(1,17)
    db.event(1,'session_end',59,b=1)
    db.save(left,note='left')
    db.save(mid,note='middle',state='keep')
    db.setpref('sequence',[mid])
    def action(op='edit',ident=mid,**kw):
        return app.action(dict(op=op,id=ident,job=1,revision=editor.revision(db),**kw))
    def check(ids):
        j,xs,seq=catalog.contents(db)
        x=seq[0]
        assert [item['id'] for item in seq]==[mid] and x['choice']['note']=='middle'
        assert [e['id'] for e in x['events']]==ids and x['count']==len(ids),x
        assert x['verified'] and x['first']==x['events'][0]['t'] and x['last']==x['events'][-1]['t']
        assert [e['id'] for e in catalog.owned_events(x)]==[mid]
        assert next(c for c in xs if c['id']==left)['choice']['note']=='left'
        return x
    try:
        check([mid])
        action(a=8)
        check([left,mid])
        action(z=30)
        check([left,mid])
        action(z=31)
        x=check([left,mid,right])
        assert x['gaps']==[11,11] and x['maxStreak']==1 and not x['tight']
        assert db.indexed(1)[0][0]['kills']==3 and db.indexed(1)[0][0]['multi']==0
        assert '3K' in sequence.rough(db)[0][0]['name']
        for mode in ('headless','desktop'):
            s=agent_api.invoke(SimpleNamespace(db=db),'inspect_clip',{'id':mid})
            assert s['clip']['count']==3
        out=Path(exporter.package(db)['folder'])
        exported=json.loads((out/'标注.json').read_text(encoding='utf8'))
        assert [e['id'] for e in exported['files'][0]['clips'][0]['events']]==[left,mid,right]
        version=editor.record(db,'three')
        action('hit',event=right,t=29.9)
        action(z=30)
        assert not check([left,mid])['hits']
        action(a=8.01)
        check([mid])
        editor.restore(db,version)
        check([left,mid,right])
        db.db.close()
        db=load()
        check([left,mid,right])
        deleted=action('killMarker',event=right,action='remove')
        check([left,mid])
        action('killMarker',action='undo',undoToken=deleted['undoToken'])
        check([left,mid,right])
        action('edit',star,a=8,z=20)
        s=next(x for x in db.clips(1) if x['id']==star)
        assert s['kind']=='star' and s['count']==2 and [e['id'] for e in s['events']]==[star,left,mid]
        try:action('split',event=right)
        except ValueError:pass
        else:raise AssertionError('neighbour changed source split')
        action(a=None,z=None)
        check([mid])
        editor.apply(db,dict(title='expand',revision=editor.revision(db),items=[dict(id=mid,start=8,end=31)]))
        check([left,mid,right])
        editor.apply(db,dict(title='trim',revision=editor.revision(db),items=[dict(id=mid,start=18,end=20)]))
        check([mid])
        print('PASS trims, start inclusive, end exclusive, overlaps, undo, editor, restore, MCP, reopen and export')
        # Three delayed hints extend automatic lead-ins into the previous group.
        # Include a manual point even if its own suggestion has been skipped.
        db.write('insert into files values(?,?,?,?,?,?,?)',3,str(media),library.fingerprint(media),
                 '已完成',60,json.dumps(meta),'')
        db.event(3,'session_start',0,b=1)
        manual=db.event(3,'kill',5.95,ev='manual')
        db.save(manual,state='skip')
        ids=[manual]
        for raw,t in [(7.7,14.633333),(15.9,21.8),(25,27)]:
            eid=db.event(3,'kill',t,b=1,ev='slide')
            db.write('update events set raw=? where id=?',raw,eid)
            ids.append(eid)
        for eid in ids[1:3]:db.save(eid,state='keep')
        spans,clips=db.indexed(3)
        assert spans[0]['kills']==4 and spans[0]['multi']==0 and spans[0]['kept']==2
        assert [c['count'] for c in db.clips(3,source=True)]==[1,1,1,1]
        assert [round(c['z']-c['a'],1) for c in clips[1:]]==[13.1,12.1,8.2]
        for n,c in enumerate(clips[1:]):
            assert c['count']==2 and c['maxStreak']==1 and not c['tight']
            assert [e['id'] for e in c['events']]==ids[n:n+2]
            assert [e['id'] for e in catalog.owned_events(c)]==[ids[n+1]]
        db.save(ids[1],a=6)
        assert db.clips(3)[1]['count']==1
        db.save(ids[1],a=None)
        assert db.clips(3)[1]['count']==2
        print('PASS delayed automatic ranges, skipped neighbour, correct source counts and trim reset')
    finally:db.db.close()
