"""Isolated checks. Pass the staged runtime directory as the first argument."""
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace

sys.dont_write_bytecode = True
stage = Path(sys.argv[1]).resolve()
sys.path.insert(0,str(stage))
import refine
sys.path.insert(0,str(Path(__file__).resolve().parent))
import agent_api, environment, library

def reject(call,*args,**kwargs):
    try:call(*args,**kwargs)
    except ValueError:return
    raise AssertionError(args)

def test_modes(db,session,prefs):
    import app
    expected=['塔楼','鱼虎','区域','蛤蜊','占地','祭典','三色']
    assert app.action(dict(op='defaults'))['enabledModes']==expected
    db.event(1,'session_start',2,b=1)
    db.event(1,'session_end',26,b=1)
    db.event(1,'star',34,ev='manual')
    assert all(x['gameMode']=='' for x in db.clips(1))
    for mode in ('desktop','headless'):
        def call(tool,**args):
            agent_api.validate(mode,tool,args)
            return agent_api.invoke(session,tool,args,object() if mode=='desktop' else None)
        def rev():return call('get_sequence')['revision']
        def assign(ident,value):return call('set_clip_mode',revision=rev(),id=ident,gameMode=value)
        def ids(value):return sorted(x['id'] for x in call('find_clips',gameMode=value)['items'])
        prefs()
        db.autopilot=False
        assert call('list_game_modes')==dict(items=expected)
        reject(assign,1,'区域')
        db.session['agents']=False
        reject(call,'list_game_modes')
        db.session['agents']=True
        db.autopilot=True
        for invalid in (1,True,None,['占地'],'三色 ','未知'):
            reject(assign,2,invalid)
        before=rev()
        result=assign(2,'占地')
        assert result['revision']!=before and ids('占地')==[1,2]
        assert call('list_matches',job=1)['items'][0]['gameMode']=='占地'
        reject(call,'set_clip_mode',revision=before,id=2,gameMode='区域')
        assign(3,'鱼虎')
        assert ids('鱼虎')==[3] and ids('占地')==[1,2] and len(ids(''))==1
        assert call('inspect_clip',id=3)['clip']['choice']['gameMode']=='鱼虎'
        assert call('find_clips',gameMode='占地',weapon='滚筒')['total']==2
        prefs(enabledModes=['三色','未登记','塔楼','三色'])
        assert call('list_game_modes')==dict(items=['塔楼','三色'])
        reject(assign,3,'鱼虎')
        assert ids('鱼虎')==[3]
        app.action(dict(op='gameMode',job=1,id=1,revision=rev(),value='三色'))
        db._analysis_update(1,dict(duration=45),status='已完成')
        assert ids('三色')==[1,2] and db.job(1)['meta']['weapons']['1']=='滚筒'
        prefs(enabledModes=[])
        assert call('list_game_modes')==dict(items=[])
        reject(app.action,dict(op='gameMode',job=1,id=1,revision=rev(),value='三色'))
        assign(3,'')
        app.action(dict(op='gameMode',job=1,id=1,revision=rev(),value=''))
        assert len(ids(''))==4
        agent_api.validate(mode,'search_library',dict(gameMode='区域'))
    for tool,fields in [('save_library_clip',dict(name='片段',a=2,z=3)),('tag_library_item',{})]:
        agent_api.validate('headless',tool,dict(id='1',revision='a',tags=[],gameMode='区域',**fields))
    prefs()
    n=db.event(1,'kill',15,b=1,ev='slide')
    db.event(1,'kill',31,b=0,ev='slide')
    assign(1,'塔楼')
    call('auto_edit',revision=rev(),title='模式筛选',gameMode='塔楼')
    assert [(x['id'],x['gameMode']) for x in call('get_sequence')['items']]==[(n,'塔楼')]
    print('PASS seven modes, both agents, permissions, history, per-match, single markers, live metadata, auto edit')

def test(root):
    os.environ['S3STUDIO2_HOME']=str(root/'settings')
    path=environment.home()/'Preferences.json'
    def prefs(**settings):
        environment.write_json(path,dict(mask='strict',**settings))
        assert environment.preferences()['mask']=='strict'
    prefs()
    assert environment.preferences()['enabledWeapons']==list(environment.WEAPON_PRESETS)
    assert all(x in environment.WEAPON_PRESETS for x in ['中刷','其他','刮水刀','滚筒','笔刷','射击枪'])
    prefs(customWeapons=['自定义','待确认','其他','自定义',None,'A'*33,'\n'],
          enabledWeapons=['自定义','滚筒','未登记'])
    assert environment.preferences()['customWeapons']==['自定义']
    db=library.Library(root/'Library',session={'agents':True},offline=True)
    try:
        sample=root/'test.mp4'
        sample.write_bytes(b'fixture for metadata-only edits')
        db.write('INSERT INTO files VALUES(1,?,?,?,?,?,?)',str(sample),library.fingerprint(sample),'已完成',100,
                 json.dumps(dict(duration=45,weapons={'1':'旧标签'})),'')
        for n,b in [(1,1),(2,1),(3,0)]:
            db.write('INSERT INTO events VALUES(?,1,?,?,?,?,?,?,?)',n,'star',10*n,10*n,b,'','manual',n)
        session=SimpleNamespace(db=db)
        db.autopilot=False
        for mode in ('desktop','headless'):
            def call(tool,**args):
                agent_api.validate(mode,tool,args)
                return agent_api.invoke(session,tool,args,object() if mode=='desktop' else None)
            def rev():return call('get_sequence')['revision']
            def assign(n,value):
                return call('set_clip_weapon',revision=rev(),id=n,weapon=value)
            def count(value):return call('find_clips',weapon=value)['total']
            tools={x['name']:x for x in agent_api.tools(mode)}
            assert tools['list_weapon_labels']['annotations']['readOnlyHint']
            assert call('list_weapon_labels')=={'items':['滚筒','自定义']}
            reject(call,'list_weapon_labels',extra=0)
            db.session['agents']=False
            reject(call,'list_weapon_labels')
            db.session['agents']=True
            db.autopilot=False
            reject(assign,1,'滚筒')
            assert count('旧标签')==2
            db.autopilot=True
            reject(assign,1,'旧标签')
            assign(1,'滚筒')
            assign(3,'自定义')
            assert count('滚筒')==2 and count('自定义')==1
            previous=rev()
            prefs(enabledWeapons=[])
            assert call('list_weapon_labels')['items']==[]
            reject(assign,1,'滚筒')
            assert rev()==previous and count('滚筒')==2 and count('自定义')==1
            assign(1,'')
            assert count('滚筒')==0 and count('自定义')==1
            prefs(customWeapons=['自定义','旧标签'],enabledWeapons=['自定义','滚筒','旧标签'])
            assign(1,'旧标签')
            prefs(customWeapons=['自定义'],enabledWeapons=['自定义','滚筒'])
        import app
        app.db=db
        assert app.action(dict(op='defaults'))['enabledWeapons']==['滚筒','自定义']
        op=dict(op='weapon',job=1,id=2,revision=rev())
        reject(app.action,dict(op,value='其他'))
        assert count('旧标签')==2
        app.action(dict(op,value='滚筒'))
        assert count('滚筒')==2
        reject(app.action,dict(op,value='自定义'))
        test_modes(db,session,prefs)
    finally:db.db.close()
    print('PASS both modes, permissions, legacy searches, per-match and per-clip writes, all disabled, clear')

if __name__=='__main__':
    scratch=stage.parent/'weapons'
    scratch.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:test(Path(tmp))
