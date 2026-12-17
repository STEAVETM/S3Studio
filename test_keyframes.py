"""Run with the staged interpreter and a stage argument. No existing media or projects."""
from copy import deepcopy
from pathlib import Path
import math
import os
import random
import subprocess
import sys
import tempfile
import wave

sys.dont_write_bytecode=True
STAGE=Path(sys.argv[1]).resolve()
sys.path.insert(0,str(STAGE))
from refine import cv2, np
sys.path.insert(0,str(Path(__file__).resolve().parent))
import agent_api, effects, headless, keyframes as k, sequence


def points(*pairs):
    return [dict(t=t,value=v) for t,v in pairs]


def reject(fn,*args,**kwargs):
    try:fn(*args,**kwargs)
    except ValueError:return
    raise AssertionError('invalid edit accepted: '+repr((args,kwargs))[:200])


def schema():
    assert len(k.LIMITS)==105 and len(k.SWITCHES)==30
    assert k.LIMITS['fx.shapeMask.shape']==(0,1)
    assert k.LIMITS['fx.watercolor.detail']==k.LIMITS['fx.pencil.detail']==(1,12)
    assert {f'fx.{i}.trigger' for i in effects.TRIGGER_IDS}==set(k.TRIGGERS)
    assert all(k.LIMITS[name]==(0,100) for name in k.TRIGGERS)
    assert all(k.LIMITS['fx.chromaKey.'+channel]==(0,255) for channel in 'rgb')
    assert k.LIMITS['fx.vocalRemoval.value']==(0,100)
    for ident in ('scheduleNotice','disconnectNotice','connectionErrorNotice'):
        assert k.LIMITS[f'fx.{ident}.value']==(0,100)
        assert k.LIMITS[f'fx.{ident}.scale']==(40,180)
        assert k.LIMITS[f'fx.{ident}.offsetY']==(-50,50)
        assert f'fx.{ident}.enabled' in k.SWITCHES
    assert k.LIMITS['fx.shake.frequency']==(1,20)
    assert k.LIMITS['fx.glow.radius']==(1,60)
    assert k.LIMITS['fx.directionBlur.angle']==(0,180)
    assert k.LIMITS['fx.rgbSplit.angle']==(0,360)
    assert k.LIMITS['fx.titlePop.duration']==(.05,2)
    assert k.LIMITS['fx.highPass.value']==(20,1000)
    assert k.LIMITS['fx.lowPass.value']==(1000,20000)
    assert k.LIMITS['fx.stereoWidth.value']==(0,200)
    assert k.LIMITS['fx.limiter.value']==(-24,0)
    assert all(k.LIMITS['crop'+edge]==(0,100) for edge in ('Left','Right','Top','Bottom'))
    assert k.LIMITS['fx.shake.value']==(0,100)
    for mode in ('desktop','headless'):
        def check(curves):
            agent_api.validate(mode,'edit_fine',dict(title='关键帧',revision='1',ops=[
                dict(op='add',asset='a',track='V1',keyframes=curves),dict(op='set',id='b',keyframes=curves)]))
        check({})
        for name,(lo,hi) in k.LIMITS.items():
            check({name:points((0,lo),(1,hi))})
            for value in (lo-1,hi+1,True,None,'1',math.nan,math.inf):
                reject(check,{name:points((0,value))})
        for bad in (None,[],True,{'speed':[]},{'x':[{'t':0}]},{'y':[dict(t=1,value=0,extra=1)]},
                    {'fx.rife2x.enabled':points((0,1))},{'fx.nameMask.enabled':points((1,0))},
                    {'fx.invert.value':points((.2,10))},{'fx.invert.enabled':points((.2,.2))},
                    {'unknown':points((0,1))},{'speed':points((0,.5),(0,1))},{'x':points((1,1),(.5,1))},
                    {'hue':points((1.2,0))},{'opacity':points((False,1))},{'gain':points((-.01,-1))},
                    {'gain':points(*[(i/100,-1) for i in range(101)])}):
            reject(check,bad)
            reject(k.validate_tracks,bad)
        reject(agent_api.validate,mode,'edit_fine',dict(title='关键帧',revision='1',
                ops=[dict(op='remove',id='b',keyframes={})]))
        def validate(op):
            agent_api.validate(mode,'edit_fine',dict(title='混音',revision='1',ops=[op]))
        for v in [-24,-3.1,0]:
            validate(dict(op='master',masterLimiter=dict(enabled=True,value=v)))
        for bad in (None,{},dict(enabled=True),dict(value=-3),dict(enabled=1,value=-3),
                    dict(enabled=False,value=False),dict(enabled=True,value=-24.01),
                    dict(enabled=False,value=.01),dict(enabled=True,value=-3,extra=1)):
            reject(validate,dict(op='master',masterLimiter=bad))
        reject(validate,dict(op='master'))
        reject(validate,dict(op='master',id='b',masterLimiter=effects.MASTER_DEFAULT))
        reject(validate,dict(op='set',id='b',masterLimiter=effects.MASTER_DEFAULT))
    print(f'PASS both MCP schemas, all {len(k.LIMITS)} bounds, strict step switches, master limiter and fields')


def model():
    clip=dict(a=10,z=20,speed=1.8,duration=999,at=3,overlap=0,
              keys=[dict(sequence.IDENTITY,t=0),dict(sequence.IDENTITY,t=1,x=55,y=48)],
              keyframes={'x':points((.25,5),(.75,25)),'fx.blur.enabled':points((.2,0),(.5,1)),
                         'speed':points((0,.5),(1,2))})
    assert k.duration(clip)==8 and k.source_offset(clip,.5)==3.5
    assert k.value(clip,'x',0,0)==5 and k.value(clip,'x',1,0)==25
    assert k.value(clip,'x',.5,0)==15 and k.value(clip,'y',.5,0)==24
    assert k.value(clip,'hue',.5,12)==12
    assert k.value(clip,'fx.blur.enabled',.4999,1)==0 and k.value(clip,'fx.blur.enabled',.5,0)==1
    half=.1/(.9-.7)
    assert half<.5 and k.value(clip,'fx.blur.enabled',half,0)==1
    np.testing.assert_array_equal(k.value(clip,'fx.blur.enabled',np.array([half-1e-8,half]),0),[0,1])
    plain=dict(clip,keyframes={})
    assert math.isclose(k.duration(plain),10/1.8) and k.source_offset(plain,.4)==4
    exact=dict(clip,at=10,a=0,z=1.2,speed=1,keyframes={'fx.blur.enabled':points((0,0),(.3,1))})
    right=sequence.split(exact,10.36)
    assert right['keyframes']['fx.blur.enabled']==points((0,1))
    assert exact['keyframes']['fx.blur.enabled']==points((0,0),(1,1))
    faded=dict(clip,fadeIn=1,fadeOut=2,keyframes={
        'fadeIn':points((0,.2),(1,.4)),'fadeOut':points((0,.6),(1,.8))})
    second=sequence.split(faded,faded['at']+k.duration(faded)*.5)
    assert faded['fadeOut']==second['fadeIn']==0
    assert set(faded['keyframes'])=={'fadeIn'} and set(second['keyframes'])=={'fadeOut'}
    rand=random.Random(224)
    grid=np.linspace(0,1,121)
    frequency='fx.shake.frequency'
    assert k.integral(clip,frequency,.7,10)==7
    clip['keyframes'][frequency]=points((.25,4),(.75,16))
    # Endpoint hold: .25*4 + .5*(4+16)/2 + .25*16 = 10 cycles per second.
    assert k.integral(clip,frequency,.5,10)==2.75 and k.integral(clip,frequency,1,10)==10
    np.testing.assert_allclose(k.integral(clip,frequency,grid,10),
                               [k.integral(clip,frequency,u,10) for u in grid])
    for n in range(1,101):
        c=deepcopy(clip)
        c['keyframes']['speed']=points(*[(t,rand.uniform(.5,2)) for t in sorted(rand.random() for _ in range(n))])
        c['keyframes']['gain']=points((0,-20),(.5,-2),(.8,10))
        u=.5 if n==1 else .999999 if n==100 else rand.uniform(.01,.99)
        d=k.duration(c)
        offsets=k.source_offset(c,grid)
        assert math.isclose(offsets[-1],10) and (np.diff(offsets)>0).all()
        np.testing.assert_allclose(offsets,[k.source_offset(c,t) for t in grid],atol=1e-11)
        for name in c['keyframes']:
            np.testing.assert_allclose(k.value(c,name,grid,None),[k.value(c,name,t,None) for t in grid],atol=1e-12)
        left=deepcopy(c)
        right=sequence.split(left,c['at']+u*d)
        assert math.isclose(left['duration'],u*d,abs_tol=1e-10)
        assert math.isclose(right['duration'],(1-u)*d,abs_tol=1e-10)
        assert left['z']==right['a']
        total=sum(k.integral(side,frequency,1,10)*side['duration'] for side in (left,right))
        assert math.isclose(total,d*10)
        for item,start,end in ((left,0,u),(right,u,1)):
            k.validate_tracks(item['keyframes'])
            parent_t=start+grid*(end-start)
            np.testing.assert_allclose(item['a']+k.source_offset(item,grid),
                                       c['a']+k.source_offset(c,parent_t),atol=1e-10)
            for name in ('x','y','gain','speed'):
                np.testing.assert_allclose(k.value(item,name,grid,None),k.value(c,name,parent_t,None),atol=1e-9)
    print('PASS 100 deterministic retime/split cases, array and scalar parity, legacy motion and endpoint hold')


def exercise(root):
    os.environ['S3STUDIO2_HOME']=str(root/'settings')
    media=root/'media';media.mkdir()
    subprocess.run([str(STAGE/'bin/ffmpeg.exe'),'-nostdin','-v','error','-f','lavfi','-i',
        'testsrc2=size=96x64:rate=30:duration=4','-f','lavfi','-i','anullsrc=d=4','-threads','1',
        '-c:v','libx264','-c:a','aac',str(media/'video.mp4')],check=True,
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    (media/'still.png').write_bytes(cv2.imencode('.png',np.zeros((12,12,3),'uint8'))[1].tobytes())
    with wave.open(str(media/'audio.wav'),'wb') as f:
        f.setparams((1,2,8000,0,'NONE',''))
        f.writeframes(bytes(32000))
    client=headless.Headless(root/'workspace',[media],False)
    def call(tool,**args):
        agent_api.validate('headless',tool,args)
        return client.call(tool,args)
    def fine():return call('get_fine')
    def edit(*ops):return call('edit_fine',title='独立关键帧',revision=fine()['revision'],ops=list(ops))
    def add(name,track,**args):return dict(op='add',asset=assets[name]['id'],track=track,**args)
    try:
        info=call('create_project',name='模型测试')
        assets={p.stem:call('import_source',target='fine',path=str(p)) for p in media.iterdir()}
        curves={name:points((0,lo),(1,hi)) for name,(lo,hi) in k.LIMITS.items()}
        fx=[dict(id=ident,enabled=True) for ident in effects.IDS if ident not in ('rife2x','nameMask')]
        for f in fx:
            for name,spec in effects.PARAMETERS[f['id']].items():f[name]=spec['max']
        sound_fx=[f for f in fx if f['id'] in effects.AUDIO_IDS]
        sound_tracks={key:curve for key,curve in curves.items() if key in ('gain','speed')
                      or key.startswith('fx.') and key.split('.')[1] in effects.AUDIO_IDS}
        for name,track,param in [('still','V1','gain'),('audio','A2','opacity'),('video','A3','saturation'),
                                 ('video','V1','fx.blur.value'),('audio','A2','cropRight'),('audio','A3','fx.limiter.value')]:
            reject(edit,add(name,track,keyframes={param:curves[param]}))
        reject(edit,add('audio','A2',cropRight=10))
        reject(edit,add('video','A2',cropLeft=20))
        reject(edit,add('video','V1',effects=[dict(id='rife2x',enabled=True)],
                        keyframes={'speed':points((0,.5),(1,1.5))}))
        reject(edit,add('video','V1',a=0,z=.05,keyframes={'speed':points((0,2))}))
        assert fine()['version']==0 and fine()['masterLimiter']==dict(enabled=False,value=-3)
        project=edit(add('video','V1',effects=fx,keyframes=curves),
                     add('still','V1',transition='dip',overlap=.3,cropTop=15,cropBottom=20,
                         keyframes={'scale':curves['scale'],'cropLeft':curves['cropLeft']}),
                     add('audio','A2',effects=sound_fx,keyframes=sound_tracks))
        video,still,sound=project['items']
        assert video['duration']==3.2 and sound['duration']==1.6 and math.isclose(still['at'],2.9)
        assert still['cropTop']==15 and still['cropBottom']==20 and still['cropRight']==0
        assert sound['effects']==sound_fx and sound['keyframes']==sound_tracks
        master=dict(enabled=True,value=-4.1)
        master_op=dict(op='master',masterLimiter=master)
        reject(edit,master_op,dict(op='set',id=sound['id'],cropLeft=10))
        assert fine()['revision']==project['revision'] and fine()['masterLimiter']==effects.MASTER_DEFAULT
        limited=edit(master_op)
        assert limited['items']==project['items'] and limited['masterLimiter']==master
        assert call('fine_history',action='undo',revision=limited['revision'])['masterLimiter']==effects.MASTER_DEFAULT
        assert call('fine_history',action='redo',revision=project['revision'])['masterLimiter']==master
        set_video=lambda **kw:dict(op='set',id=video['id'],**kw)
        reject(edit,set_video(effects=[],keyframes=curves))
        reject(edit,dict(op='track',track='A1',lock=True),set_video(keyframes={}))
        reject(edit,set_video(keyframes={}),dict(op='set',id=sound['id'],keyframes={'x':curves['x']}))
        assert fine()['revision']==limited['revision']
        split=edit(dict(op='split',id=video['id'],time=1.6))
        left,right=split['items'][:2]
        assert math.isclose(left['z'],1.4) and left['z']==right['a']
        assert math.isclose(split['seconds'],project['seconds'])
        assert left['keyframes']['speed'][-1]==dict(t=1,value=1.25)
        assert right['keyframes']['speed'][0]==dict(t=0,value=1.25)
        for half,edge in ((left,'Out'),(right,'In')):
            assert half['effects']==fx
            assert set(half['keyframes'])==set(curves)-{'fade'+edge}
        assert left['keyframes']['fx.shake.value'][-1]==dict(t=1,value=50)
        assert right['keyframes']['fx.shake.value'][0]==dict(t=0,value=50)
        assert left['keyframes']['fx.limiter.value'][-1]==dict(t=1,value=-12)
        assert right['keyframes']['cropBottom'][0]==dict(t=0,value=50)
        assert left['keyframes']['fx.shake.frequency'][-1]==dict(t=1,value=10.5)
        assert right['keyframes']['fx.glow.radius'][0]==dict(t=0,value=30.5)
        for ident in ('scheduleNotice','disconnectNotice','connectionErrorNotice'):
            for name,value in [('scale',110),('offsetY',0),('value',50),('enabled',0)]:
                assert left['keyframes'][f'fx.{ident}.{name}'][-1]==dict(t=1,value=value)
                assert right['keyframes'][f'fx.{ident}.{name}'][0]==dict(t=0,value=value)
        remove_shake=edit(set_video(effects=[f for f in fx if f['id']!='shake']))
        tracks=remove_shake['items'][0]['keyframes']
        assert set(left['keyframes'])-set(tracks)=={'fx.shake.enabled','fx.shake.value','fx.shake.frequency','fx.shake.trigger'}
        assert tracks['fx.glow.radius']==left['keyframes']['fx.glow.radius']
        pruned=edit(set_video(effects=[]))
        assert set(pruned['items'][0]['keyframes'])=={k for k in curves if not k.startswith('fx.') and k!='fadeOut'}
        assert pruned['items'][1]==right
        clear=edit(set_video(keyframes={}))
        assert clear['items'][0]['keyframes']=={}
        for action,expected in [('undo',pruned),('redo',clear)]:
            assert call('fine_history',action=action,revision=fine()['revision'])['items']==expected['items']
        restored=call('restore_version',timeline='fine',revision=fine()['revision'],version=split['version'])
        assert restored['items']==split['items'] and restored['masterLimiter']==master
        call('close_project');call('open_project',path=info['project']['path'])
        assert fine()['items']==split['items'] and fine()['masterLimiter']==master
        extra=edit(add('video','V2',effects=sound_fx,keyframes=sound_tracks),
                   add('audio','A3',effects=sound_fx,keyframes=sound_tracks))
        assert {x['track'] for x in extra['items'] if x['effects']==sound_fx}=={'V2','A2','A3'}
        db=client.active.db
        legacy=sequence.read(db,fine()['version'])[1]
        legacy.pop('masterLimiter')
        for item in legacy['clips']:
            item.pop('keyframes')
            for field in k.CROP:item.pop(field)
            item['effects']=[fx for fx in item['effects'] if fx['id'] not in effects.AUDIO_IDS]
        old=sequence.save(db,legacy,'旧版')
        revision=sequence.token(db,old,legacy['base'])
        call('close_project');call('open_project',path=info['project']['path'])
        assert fine()['revision']==revision and fine()['masterLimiter']==effects.MASTER_DEFAULT
        assert all(x['keyframes']=={} and not any(x[field] for field in k.CROP) for x in fine()['items'])
        assert call('sync_fine',action='open',revision=revision)['revision']==revision
        assert sequence.read(client.active.db,old)[1]==legacy
        print('PASS project add/set/split, audio and stills, minimum length, RIFE, removal, locks, rollback, history, reopen')
    finally:client.close(eof=True)


if __name__=='__main__':
    scratch=STAGE.parent/'model-tests'
    scratch.mkdir(exist_ok=True)
    schema();model()
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:exercise(Path(tmp))
