"""Run on a staged payload. Uses only a temporary copy of a previously analysed recording."""
import sys, tempfile, shutil, os, json, hashlib, time
from pathlib import Path
sys.dont_write_bytecode=True
stage=Path(sys.argv[1]).resolve()
base=stage.parent
sys.path.insert(0,str(stage))
from app import Library, catalog, toolkit, editor, sequence, delivery, cv2
import app
from refine import np
def denied(fn,*a):
    try:fn(*a)
    except ValueError:return
    raise AssertionError(str(a)[:240])
def digest(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
with tempfile.TemporaryDirectory() as tmp:
    home=Path(tmp)
    shutil.copyfile(base/'DemoSession/pristine.db',home/'library.db')
    db=Library(home)
    db.setpref('agents',True)
    call=lambda name,**a:toolkit.call(db,name,a)
    seq=lambda:call('get_sequence')
    fine=lambda:call('get_fine')
    def update(ops):
        return call('edit_fine',revision=fine()['revision'],title='调整',ops=ops)
    def check_error(name,**args):denied(toolkit.call,db,name,args)
    assert not db.autopilot
    start=seq()
    for name,action in [('auto_edit',dict(revision=start['revision'],title='剪辑')),('sync_fine',dict(revision=fine()['revision'],action='open')),('import_recording',dict(job=1))]:
        check_error(name,**action)
    db.autopilot=True
    import subprocess
    path=home/'clock.mp3'
    subprocess.run([str(stage/'bin/ffmpeg.exe'),'-nostdin','-v','error','-f','lavfi','-i',
        r'aevalsrc=0.45*sin(2*PI*330*t)*exp(-40*mod(t\,0.5)):s=48000:d=180','-c:a','libmp3lame','-n',str(path)],
        check=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    beat=path.read_bytes()
    with path.open('rb') as f:music=editor.receive(db,f,path.stat().st_size,path.name)
    print('music',music['duration'],music['bpm'])
    assert music['duration']>150 and music['bpm']>60
    m=call('list_music')['items'][0]
    assert not {'path','stamp','ext'}.intersection(m)
    check_error('auto_edit',title='过期',revision=start['revision'])
    assert seq()['revision']!=start['revision']
    first=call('auto_edit',title='三个片段',revision=seq()['revision'],maxClips=3,weapon='中刷',seconds=26,snap=True,mix=dict(offset=43))
    print('rough',[(x['id'],x['a'],x['z']) for x in first['cuts']])
    assert len(first['cuts'])==3
    assert 13 in [x['id'] for x in first['cuts']]
    check_error('set_mix',revision=first['revision'],patch=dict(music='../../x'))
    check_error('apply_edit',title='入出点',revision=first['revision'],items=[dict(id=13,start=299)])
    check_error('apply_edit',title='重复',revision=first['revision'],items=[dict(id=13),dict(id=13)])
    assert seq()['revision']==first['revision']
    assert call('export_sequence',revision=first['revision'])['count']==3
    p=call('sync_fine',revision=fine()['revision'],action='open')
    assert len(p['items'])==4 and [x['track'] for x in p['items']]==['V1','V1','V1','A2']
    assert abs(p['seconds']-first['seconds'])<.0001 and p['items'][-1]['a']==43
    assets=call('list_assets')['items']
    assert len([x for x in assets if x['folder']=='素材库'])==3
    assert all(not {'path','stamp'}.intersection(x) for x in assets)
    x,y,z,bgm=p['items'];c=x['id']
    def bad(*ops):
        before=fine()
        denied(update,list(ops))
        assert fine()==before
    bad(dict(op='remove',id=y['id']),dict(op='set',id=c,a=1e6))
    bad(dict(op='add',track='V1',asset=bgm['asset']))
    bad(dict(op='set',id=c,gain=24))
    bad(dict(op='set',id=c,path='test'))
    bad(dict(op='track',track='V1',lock=True),dict(op='remove',id=c))
    bad(dict(op='set',id=c,keys=[]))
    bad(dict(op='add',track='V1',asset='../../x'))
    bad(dict(op='move',id=c,at=0))
    bad(dict(op='set',id=c,a=True))
    bad(dict(op='track',track='A1',lock=True),dict(op='set',id=c,gain=6))
    bad(dict(op='split',id=c,time=.001))
    bad(dict(op='add',track='A2',asset=bgm['asset'],at=.5))
    bad(dict(op='set',id=c,speed=float('nan')))
    bad(dict(op='set',id=y['id'],transition='dip',overlap=.01))
    bad(dict(op='split',id='zzz',time=1))
    assert fine()['revision']==p['revision']
    updated=update([dict(op='set',id=y['id'],transition='dissolve',overlap=.4,speed=1.1),
                    dict(op='set',id=c,keys=[dict(sequence.IDENTITY,t=0),dict(sequence.IDENTITY,t=1,x=20,scale=110)],contrast=118,gain=-10,fadeIn=.1),
                    dict(op='split',id=c,time=x['duration']/2)])
    assert updated['dirty'] and updated['total']==5 and updated['canUndo']
    assert abs(updated['items'][1]['keys'][0]['x']-10)<.00001
    assert abs(updated['items'][2]['at']-x['duration']+.4)<.0001
    check_error('edit_fine',revision=p['revision'],title='冲突',ops=[dict(op='remove',id=c)])
    undo=call('fine_history',action='undo',revision=updated['revision'])
    assert undo['items']==p['items'] and undo['canRedo']
    redo=call('fine_history',action='redo',revision=undo['revision'])
    assert redo['items']==updated['items']
    new=call('auto_edit',title='加一个',revision=first['revision'],maxClips=4,weapon='中刷')
    changed=fine()
    assert changed['changed'] and changed['items']==updated['items']
    assert sequence.change(db,dict(action='open'))['clips']==changed['items']
    check_error('sync_fine',action='reset',revision=updated['revision'])
    expanded=call('sync_fine',action='append',revision=changed['revision'])
    assert expanded['total']==6
    reset=call('sync_fine',action='reset',revision=expanded['revision'])
    assert reset['total']==5 and not reset['dirty']
    restored=call('restore_version',timeline='fine',revision=reset['revision'],version=updated['version'])
    assert restored['items']==updated['items']
    call('restore_version',timeline='rough',revision=new['revision'],version=first['version'])
    assert seq()['revision']==first['revision']
    assert fine()['items']==restored['items']
    track=call('import_recording',job=1)
    assert track['kind']=='video' and 'path' not in track
    img=home/'透明叠加.png'
    img.write_bytes(cv2.imencode('.png',np.full((90,160,4),127,dtype='uint8'))[1].tobytes())
    h=digest(img)
    locals=sequence.import_local(db,[img,base/'cross.mp4',path])
    imports={x['kind']:x['id'] for x in locals['assets'] if x['folder']=='导入素材'}
    assert len(imports)==3 and digest(img)==h
    assert len(sequence.peaks(db,imports['audio']))>10000
    final=update([dict(op='add',asset=imports['image'],track='V2',at=.2,z=1),dict(op='add',asset=imports['audio'],track='A3',a=12,z=14,at=.5),
                  dict(op='track',track='A3',mute=True)])
    assert final['total']==7 and 'A3' in final['muted']
    assert digest(img)==h
    assert sequence.asset_path(db,imports['image']).samefile(img)
    img.write_bytes(b'changed')
    denied(sequence.asset_path,db,imports['image'])
    db.db.close();db=Library(home)
    assert not db.autopilot and fine()['items']==final['items']
    denied(update,[dict(op='remove',id=c)])
    db.db.close()
    print('PASS authorization, BPM, selection, rollback, stale versions, mixed tracks, transitions, keyframes, locks, split, undo/redo, rough changes, media, persistence')
with tempfile.TemporaryDirectory() as tmp:
    home=Path(tmp)
    shutil.copyfile(base/'DemoSession/pristine.db',home/'library.db')
    app.db=db=Library(home)
    db.setpref('agents',True)
    db.autopilot=True
    items=[dict(id=9,start=226,end=228),dict(id=13)]
    r=call('apply_edit',title='两段',items=items,revision=seq()['revision'])
    op={'op':'reorder','ids':[13,9],'revision':r['revision']}
    app.action(op)
    denied(app.action,op)
    x=call('inspect_clip',id=13)['clip']
    h=x['events'][1]['id']
    baseop=dict(job=1,id=13,event=h)
    app.action(dict(baseop,op='hit',t=x['last']+.2))
    denied(app.action,dict(baseop,op='edit',z=x['last']+.1))
    app.action(dict(baseop,op='split'))
    assert not call('inspect_clip',id=13)['clip']['hits']
    assert call('inspect_clip',id=h)['clip']['hits'][str(h)]==x['last']+.2
    app.action(dict(baseop,op='join',id=h))
    assert call('inspect_clip',id=13)['clip']['hits'][str(h)]==x['last']+.2
    call('apply_edit',title='单段',items=items[:1],revision=seq()['revision'])
    path=home/'clock.mp3'
    path.write_bytes(beat)
    with path.open('rb') as f:editor.receive(db,f,path.stat().st_size,path.name)
    editor.update_mix(db,{'fade':5})
    p=sequence.change(db,dict(action='open'))
    assert p['clips'][1]['fadeIn']==p['clips'][1]['fadeOut']==1
    update([dict(op='set',id=p['clips'][0]['id'],contrast=103)])
    call('apply_edit',title='替换',items=items[1:],revision=seq()['revision'])
    appended=call('sync_fine',action='append',revision=fine()['revision'])
    call('apply_edit',title='恢复',items=items,revision=seq()['revision'])
    check_error('sync_fine',action='append',revision=fine()['revision'])
    assert len(fine()['items'])==appended['total']==3
    db.save(13,z=291)
    assert sequence.view(db,True)['incomplete']==1
    assert fine()['changed']
    update([dict(op='set',id=p['clips'][0]['id'],contrast=112)])
    denied(sequence.view,db,True,True)
    db.db.close()
    print('PASS stale manual reorder, split and join hits, short fades, append deduplication, independent timelines')
