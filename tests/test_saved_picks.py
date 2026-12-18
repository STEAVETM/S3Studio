"""Round-trip real source-relative clip metadata through a private test library."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
import refine
import agent_api, catalog, editor, library, public_media, refine, shared_catalog, shared_import


def reject(fn, *args):
    try:
        fn(*args)
    except ValueError:
        return
    raise AssertionError('unexpected write')


with tempfile.TemporaryDirectory(dir=Path(sys.argv[1]).resolve().parent) as temp, ExitStack() as stack:
    root = Path(temp).resolve()
    os.environ['S3STUDIO2_HOME'] = str(root/'profile')
    (root/'profile').mkdir()
    (root/'profile'/'Preferences.json').write_text(json.dumps(dict(sharedFolder=str(root/'managed'))))
    source = root/'source'/'test.mp4'
    source.parent.mkdir()
    shutil.copy2(Path(sys.argv[2]), source)
    (source.parent/'ignore.mp4').write_bytes(b'no implicit scan')
    db = library.Library(root/'from', session={'agents':True,'shared':True}, offline=True)
    stack.callback(db.db.close)
    db.project_id = 'p1'
    db.autopilot = True
    session = SimpleNamespace(db=db, shared_roots=[source.parent])
    meta = dict(refine.describe(source), weapons={'1':'中刷'}, modes={'1':'区域'})
    db.write('insert into files values(?,?,?,?,?,?,?)',1,str(source),library.fingerprint(source),
             '已完成',meta['duration'],json.dumps(meta),'')
    db.event(1,'session_start',1,b=1)
    eid = db.event(1,'kill',10,b=1,ev='slide')
    # The first save includes the next group. Trimming exactly to the
    # marker must drop it on the next save and after cross-project import.
    split_marker = db.event(1,'kill',12.75,b=1,ev='slide')
    db.save(split_marker,split=True)
    db.event(1,'session_end',15,b=1)
    db.save(eid,state='keep',a=8,z=13,note='预判',hits={str(eid):9.9})
    db.setpref('sequence',[eid])
    args = dict(ids=[eid],revision=editor.revision(db))
    save = 'save_picks_to_library'
    for mode in ('desktop','headless'):
        agent_api.validate(mode,save,args)
        agent_api.validate(mode,'search_library',{'kind':'savedPick'})
    session.shared_roots=[]
    reject(agent_api.invoke,session,save,args)
    session.shared_roots=[source.parent]
    reject(public_media.run,db,'publishPicks',dict(args,ids=[eid,999]))
    assert not shared_catalog.search({})['items']
    first = public_media.run(db,'publishPicks',args)
    assert first['added']==1 and first['copied']==first['managed']==1 and first['linked']==0
    assert len(shared_catalog.search({})['items'])==2
    original=shared_catalog.search({'kind':'video'})['items'][0]
    assert Path(original['path']).is_relative_to(root/'managed') and source.is_file()
    assert agent_api.invoke(session,save,args)['skipped']==1
    old = shared_catalog.search({'kind':'savedPick'})['items'][0]
    assert old['path']==original['path'] and old['source']==original['id']
    assert old['a']==8 and old['z']==13 and set(old['tags'])=={'中刷','区域'}
    assert old['selection']['count']==2
    assert [e['t'] for e in old['selection']['events']]==[10,12.75]
    shared_catalog.tag(old['id'],old['revision'],old['tags']+['精选'])
    db.save(eid,note='预判冰壶',z=12.75)
    reject(public_media.run,db,'publishPicks',args)
    args['revision'] = editor.revision(db)
    db.autopilot = False
    reject(agent_api.invoke,session,save,args)
    db.autopilot = True
    session.shared_roots = [root/'elsewhere']
    reject(agent_api.invoke,session,save,args)
    session.shared_roots = [source.parent]
    updated = agent_api.invoke(session,save,args)
    assert updated['updated']==1
    assert len(shared_catalog.search({'kind':'savedPick','tags':['精选']})['items'])==1
    sid=db.star(1,3)
    db.save(sid,state='keep',a=2,z=5,note='手工标星')
    db.setpref('sequence',[eid,sid])
    args=dict(ids=[eid,sid],revision=editor.revision(db))
    archive=public_media.managed_media.archive
    def unlocked(*args,**kw):
        assert not db.guard._is_owned()
        return archive(*args,**kw)
    with patch.object(public_media.managed_media,'archive',side_effect=unlocked) as called:
        batch=agent_api.invoke(session,save,args)
        assert called.call_count==1 and batch['added']==1 and batch['skipped']==1
        assert batch['copied']==0 and batch['managed']==1
    star=shared_catalog.get(batch['items'][1]['id'])
    assert star['selection']['kind']=='star' and star['selection']['note']=='手工标星'
    assert star['source']==old['source'] and star['a']==2 and star['z']==5
    source.unlink()
    db.db.close()
    other = library.Library(root/'to', offline=True)
    stack.callback(other.db.close)
    other.project_id = 'p2'
    reject(shared_import.add,other,first['items'])
    result = shared_import.add(other,updated['items'])
    assert result['added']==1 and not catalog.contents(other)[2]
    asset = result['assets'][0]
    info = asset['selection']
    assert info['weapon']=='中刷' and info['gameMode']=='区域' and info['note']=='预判冰壶'
    assert info['events'][0]['hit']==9.9 and info['count']==1 and info['order']==1
    assert asset['a']==8 and asset['z']==12.75 and '精选' in asset['tags']
    assert shared_import.add(other,updated['items'])['skipped']==1
    other.db.close()
    print('PASS saved selections, scope, revisions, tags, cross-project import and deduplication')
