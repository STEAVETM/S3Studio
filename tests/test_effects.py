"""Run with: python.exe -I -B -X utf8 test_effects.py <stage>. Only temporary media."""
from contextlib import closing
import json
import math
import os
from pathlib import Path
from unittest.mock import patch
import sqlite3
import subprocess
import sys
import tempfile
import wave
import zlib

sys.dont_write_bytecode = True
stage = Path(sys.argv[1]).resolve()
scratch = stage.parent / 'model-tests'
scratch.mkdir(parents=True,exist_ok=True)
sys.path.insert(0,str(stage))
from refine import cv2, np
import agent_api, delivery, desktop_bridge, effects, headless, sequence, toolkit

ON = [dict(id='rife2x',enabled=True)]
OFF = [dict(id='rife2x',enabled=False)]
MASK = [dict(id='nameMask',enabled=True)]
AUDIO_VALUES={'vocalRemoval':(0,90,100,1,'%'),'highPass':(20,120,1000,1,'Hz'),'lowPass':(1000,12000,20000,1,'Hz'),
              'stereoWidth':(0,100,200,1,'%'),'limiter':(-24,-3,0,.1,'dB')}
AUDIO=[dict(id=k,enabled=True,value=v[1]) for k,v in AUDIO_VALUES.items()]
NEW_FX=dict(impact=75,titlePop=75,beatZoom=60,flash=35,rgbSplit=35,glow=40,directionBlur=45,letterbox=70)
NOTICES=('scheduleNotice','disconnectNotice','connectionErrorNotice')
PAIRED={'squidSpinReveal','filmDissolve','noiseDissolve','wipeDiagonal','blinds','checker',
        'radial','diamond','boxIris','splitVertical','pushUp','pushDown'}
CENTERED=dict(zoomPunch=14/60,inkWipe=15/60,inkWipeDark=14/60,whipLeft=.24,whipRight=.24,
              snapBlur=.32,glitchCut=.18,flashCut=.16,spinCut=.30,squidSpin=1,inkCurtain=1)
PARAMS=dict(shake=('frequency',1,20,10,.1,'Hz'),glow=('radius',1,60,12,1,'px'),
            directionBlur=('angle',0,180,0,1,'°'),rgbSplit=('angle',0,360,0,1,'°'),
            titlePop=('duration',.05,2,.25,.01,'秒'))
VISUAL = [dict(id='blur',enabled=True,value=22.5),dict(id='flipH',enabled=True),
          dict(id='sharpen',enabled=False),dict(id='pixelate',enabled=True,value=1),
          dict(id='vignette',enabled=True,value=100),dict(id='sepia',enabled=False),
          dict(id='grayscale',enabled=True),dict(id='invert',enabled=True),dict(id='flipV',enabled=False),
          dict(id='shake',enabled=True,value=0)]+[dict(id=k,enabled=True) for k in NEW_FX]+[
          dict(id='scheduleNotice',enabled=True,value=65,scale=40,offsetY=-50),
          dict(id='disconnectNotice',enabled=False,value=0,scale=180,offsetY=50),
          dict(id='connectionErrorNotice',enabled=True,value=80,scale=95,offsetY=-5),
          dict(id='chromaKey',enabled=True,value=32,r=0,g=255,b=0,softness=15,spill=65),
          dict(id='shapeMask',enabled=True,inverse=1,rotation=-12,feather=5),
          dict(id='watercolor',enabled=True,detail=6),dict(id='pencil',enabled=True,detail=3)]

def reject(fn,*args,**kw):
    try:
        fn(*args,**kw)
    except ValueError as e:
        return str(e)
    raise AssertionError('invalid operation accepted: '+repr(args))

def fixtures(folder):
    def video(name,rate,*extra):
        subprocess.run([str(stage/'bin/ffmpeg.exe'),'-nostdin','-v','error',
                        '-f','lavfi','-i',f'testsrc2=size=128x72:rate={rate}:duration=4',
                        '-threads','1',*extra,str(folder/name)],check=True,
                       creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    video('30.mp4',30,'-f','lavfi','-i','sine=duration=4','-c:v','libx264','-c:a','aac')
    video('60.mp4',60)
    video('120.mp4',120)
    video('25.mp4',25)
    video('variable60.mp4',60,'-vf',"settb=1/120,setpts='2*N+between(N,15,65)*mod(N,2)'",
          '-enc_time_base','1:120','-fps_mode','vfr')
    video('ntsc.mp4','30000/1001')
    video('rounded.mkv','30000/1001')
    video('alpha.mov',30,'-vf','format=argb,colorchannelmixer=aa=.5','-c:v','qtrle')
    video('alpha.webm',30,'-vf','format=yuva420p,lutyuv=a=128','-c:v','libvpx-vp9','-cpu-used','6')
    # True 30 fps average but alternating 1/60 and 3/60 spacing in the middle.
    video('irregular.mp4',30,'-vf',"settb=1/60,setpts='2*N+between(N,15,65)*mod(N,2)'",
          '-enc_time_base','1:60','-fps_mode','vfr')
    (folder/'still.png').write_bytes(cv2.imencode('.png',np.zeros((32,32,3),'uint8'))[1].tobytes())
    for layer in range(2,6):
        pixels=np.zeros((32,32,4),'uint8')
        pixels[4*layer:4*layer+4,8:24]=[20,40*layer,150,230]
        (folder/f'layer{layer}.png').write_bytes(cv2.imencode('.png',pixels)[1].tobytes())
    with wave.open(str(folder/'audio.wav'),'wb') as f:
        f.setparams((1,2,8000,0,'NONE',''))
        f.writeframes(bytes(16000))

def schema():
    from fractions import Fraction
    from types import SimpleNamespace
    ns2=SimpleNamespace(average_rate=Fraction(13515000,449999),guessed_rate=Fraction(30))
    assert effects.stream_rate(ns2)==30
    assert effects.asset_rate(dict(rate='13515000/449999',duration=29.99993))=='30'
    assert effects.asset_rate(dict(rate='13515000/449999',duration=29.99993,vfr=True))=='13515000/449999'
    ns2.guessed_rate=Fraction(60)
    assert not effects._is_30fps(effects.stream_rate(ns2))
    for rate in (30,30.,'30p','30.0 fps','30/1','30000/1001','29.97',29.97003):
        assert effects._is_30fps(rate),rate
    for rate in (None,'0/0',29.9,25,60,'30i','30001/1001',True,'unknown',''):
        assert not effects._is_30fps(rate),rate
    for rate in (None,'', '0/0', '24000/1001', '25', '50', '60000/1001', '60', '120'):
        for vfr in (False,True):
            m=dict(kind='video',alpha=False,vfr=vfr)
            if rate is not None:m['rate']=rate
            effects.validate(dict(track='V1',effects=ON),m)
            reject(effects.validate,dict(track='V1',effects=ON,speed=1.1),m)
            reject(effects.validate,dict(track='V1',effects=ON),dict(m,alpha=True))
    assert not effects.enabled({},'rife2x')
    all_items=effects.catalogue()['items']
    by_id={item['id']:item for item in all_items}
    assert len(by_id)==len(all_items)==74
    assert {i for i,v in by_id.items() if v.get('legacy')}==set(NOTICES)|{'squidSpin','titlePop','beatKeys','grayscale'}
    assert {x['id'] for x in ON+MASK+VISUAL+AUDIO}==set(effects.IDS)
    assert set(effects.TRANSITIONS)=={'cut','dissolve','dip','dipWhite','wipe','wipeLeft','wipeUp','wipeDown',
                                      'pushLeft','pushRight','iris','splitOpen'}|set(CENTERED)|PAIRED
    assert set(effects.CENTERED)==set(CENTERED)
    assert {k:v['defaultDuration'] for k,v in by_id.items() if v.get('centered')}==CENTERED
    classic={'blur','sharpen','vignette','pixelate'}
    dynamic={'shake','shapeMask','watercolor','pencil'}|set(NEW_FX)|set(NOTICES)
    assert set(effects.ADJUSTABLE)==classic|dynamic|set(AUDIO_VALUES)|{'chromaKey'}
    assert {item['id'] for item in effects.catalogue(text='踩点特效',kind='effect')['items']}==set(effects.TRIGGER_IDS)
    assert {item['id'] for item in effects.catalogue(text='绿幕',kind='effect')['items']}=={'chromaKey'}
    assert all({'id','name','category','description','tracks','kind'}<=x.keys() for x in all_items)
    assert all(by_id[k]['kind']=='transition' and by_id[k]['tracks']==['V1'] for k in effects.TRANSITIONS)
    assert {x['id'] for x in all_items if x['kind']=='control'}=={'motion','color','sound','crop','speed','masterLimiter','beatKeys'}
    assert by_id['masterLimiter']['tracks']==[] and by_id['sound']['name']=='音频调整'
    assert set(effects.AUDIO_IDS)==set(AUDIO_VALUES)
    for k in effects.IDS:
        assert by_id[k]['kind']=='effect'
        if k in AUDIO_VALUES:
            assert by_id[k]['audioOnly'] and by_id[k]['tracks']==['V1','V2','V3','V4','V5','S1','A2','A3']
        else:
            assert by_id[k]['tracks']==['V1','V2','V3','V4','V5','S1']
    for k in effects.ADJUSTABLE:
        if k in AUDIO_VALUES:expected=AUDIO_VALUES[k]
        elif k in classic:expected=(1,35,100,1,'')
        elif k=='chromaKey':expected=(0,32,100,1,'%')
        elif k in NOTICES or k in ('shapeMask','pencil'):expected=(0,100,100,1,'%')
        elif k=='watercolor':expected=(0,80,100,1,'%')
        elif k in NEW_FX or k=='shake':expected=(0,NEW_FX.get(k,25),100,1,'')
        else:raise AssertionError(k)
        assert tuple(by_id[k][field] for field in ('min','default','max','step','unit'))==expected
        assert effects.strength(dict(id=k,enabled=True))==expected[1]
    assert effects.strength(next(f for f in VISUAL if f['id']=='shake'))==0
    assert effects.strength(VISUAL[0])==22.5 and effects.strength(VISUAL[2])==35
    by_id['blur']['tracks'].clear()
    assert len(effects.catalogue(kind='effect',track='V5')['items'])==32
    assert len(effects.catalogue(kind='transition',track='V4')['items'])==34
    assert by_id['dissolve']['name']=='交叉溶解'
    wrong=[[dict(id=id,enabled=True)] for id in ('sound','wipe','dipWhite','motion','speed','crop','masterLimiter')]
    wrong+=[[dict(id='blur',enabled=False,value=x)] for x in (None,0,-1,101,10**400,True,'35',float('nan'),float('inf'))]
    wrong+=[[dict(id='flipH',enabled=False,value=10)],ON+MASK+OFF]
    wrong+=[[dict(id=ident,enabled=True,value=v)] for ident in dynamic for v in (-1,100.1,False)]
    wrong+=[[dict(id=ident,enabled=True,value=v)] for ident,(lo,_,hi,*_) in AUDIO_VALUES.items()
            for v in (lo-.01,hi+.01,False)]
    custom=[]
    for ident in NOTICES:
        assert by_id[ident]['valueName']=='不透明度'
        assert by_id[ident]['parameters']==[
            dict(id='scale',name='缩放',min=40,max=180,step=1,default=100,unit='%'),
            dict(id='offsetY',name='垂直位置',min=-50,max=50,step=1,default=0,unit='%')]
        fx=dict(id=ident,enabled=False)
        assert effects.parameter(fx,'scale')==100 and effects.parameter(fx,'offsetY')==0
        custom.append(fx)
        for name,lo,hi in [('scale',40,180),('offsetY',-50,50)]:
            wrong.extend([[dict(fx,**{name:v})] for v in (lo-.01,hi+.01,True,'0',None,float('nan'))])
        for track,kind in [('V1','audio'),('A2','video'),('A3','audio')]:
            reject(effects.validate,dict(track=track,effects=[fx]),dict(kind=kind))
    wrong.extend([[dict(id='blur',enabled=True,scale=100)],[dict(id='shake',enabled=False,offsetY=0)]])
    for ident,expected in PARAMS.items():
        name,lo,hi,default,step,unit=expected
        param,=by_id[ident]['parameters']
        assert tuple(param[k] for k in ('id','min','max','default','step','unit'))==expected
        assert effects.parameter(dict(id=ident),name)==default
        fx=dict(id=ident,enabled=True,value=65)
        custom.append(dict(fx,**{name:hi}))
        wrong.extend([[dict(fx,**{name:v})] for v in (lo-.01,hi+.01,True,'0',None,float('nan'))])
    wrong.extend([[dict(id='blur',enabled=True,frequency=5)],[dict(id='glow',enabled=True,angle=1)]])
    for values in wrong:reject(effects.validate_values,values)
    for mode in ('desktop','headless'):
        specs = {t['name']:t for t in agent_api.tools(mode)}
        assert specs['list_effects']['annotations']['readOnlyHint']
        assert not specs['freeze_frame']['annotations']['readOnlyHint']
        for kw in [dict(last=True),dict(time=1,insert=False)]:
            agent_api.validate(mode,'freeze_frame',dict(id='a',revision='x',**kw))
        for kw in [dict(id=True),dict(last=1),dict(time=-.1),dict(preset='disconnect'),dict(duration=.01),
                   dict(insert=0),dict(path='unknown')]:
            reject(agent_api.validate,mode,'freeze_frame',dict(dict(id='a',revision='x'),**kw))
        def edge(value):
            agent_api.validate(mode,'edit_fine',dict(title='转场',revision='a',ops=[
                dict(op='add',asset='a',track='V5',edgeIn=value),dict(op='set',id='c',edgeOut=value)]))
        for kind in effects.TRANSITIONS:
            if kind!='cut':edge(dict(kind=kind,duration=.5))
        edge(None);edge(dict(kind='dissolve',duration=10,enabled=False))
        for bad in [False,{},dict(kind='cut',duration=1),dict(kind='blur',duration=1),
                    dict(kind='inkWipe',duration=10.01),dict(kind='inkWipe',duration=.049),
                    dict(kind='dissolve',duration=.5,enabled=0),dict(kind='dissolve',duration=1,value=1)]:
            reject(edge,bad)
        agent_api.validate(mode,'list_effects',{})
        agent_api.validate(mode,'list_effects',dict(kind='transition',track='V1',text='推入'))
        agent_api.validate(mode,'list_effects',dict(kind='effect',track='V5'))
        agent_api.validate(mode,'edit_fine',dict(title='转场与叠加',revision='a',ops=[
            dict(op='set',id='b',transition='squidSpin'),dict(op='set',id='c',transition='inkCurtain'),
            dict(op='add',track='V4',asset='a',effects=VISUAL),
            dict(op='track',track='V5',lock=True,mute=True)]))
        reject(agent_api.validate,mode,'list_effects',dict(track='V6'))
        reject(agent_api.validate,mode,'list_effects',dict(kind='plugin'))
        reject(agent_api.validate,mode,'list_effects',{'id':'1'})
        for values in [ON,OFF,[],ON+MASK+VISUAL+AUDIO,custom]:
            agent_api.validate(mode,'edit_fine',dict(title='效果',revision='a',ops=[
                dict(op='add',track='V1',asset='a',effects=values),dict(op='set',id='b',effects=values)]))
        for values in [None,1,{},['rife2x'],ON+ON,[{'id':'other','enabled':True}],
                       [{'id':'rife2x'}],[dict(ON[0],enabled=1)],[dict(ON[0],extra=3)]]+wrong:
            reject(agent_api.validate,mode,'edit_fine',dict(title='拒绝',revision='a',ops=[
                   dict(op='set',id='b',effects=values)]))
        reject(agent_api.validate,mode,'edit_fine',dict(title='拒绝',revision='a',ops=[
               dict(op='remove',id='b',effects=ON)]))
    reject(desktop_bridge.Desktop().call,'list_effects',{})
    print('OK strict schema both modes, empty effects, invalid keys, rate parsing, detached desktop')

def timing():
    m=dict(id='demo',kind='video',a=0,z=4,duration=4,hasAudio=True)
    def clip(end,**kw):return sequence.make(m,z=end,**kw)
    def layout(*clips):return sequence.layout(dict(clips=list(clips),locked=[],muted=[]),{'demo':m})
    for ident,duration in CENTERED.items():
        c=clip(1,transition=ident)
        assert c['overlap']==duration and effects.overlap(c)==0 and effects.coverage(c)==duration/2
        assert layout(clip(1),c)['seconds']==2 and c['at']==1
    for incoming in ('iris','inkWipe','squidSpin'):
        for outgoing in ('splitOpen','zoomPunch','inkCurtain'):
            a=.2 if incoming in CENTERED else .4
            b=.2 if outgoing in CENTERED else .4
            def build(length):
                return layout(clip(1),clip(length,transition=incoming,overlap=.4),
                              clip(1,transition=outgoing,overlap=.4))
            reject(build,a+b-.001)
            p=build(a+b)
            middle=p['clips'][1]
            assert math.isclose(p['seconds'],2+a+b-effects.overlap(middle)-effects.overlap(p['clips'][2]))
            def split(offset):
                project=build(a+b)
                item=project['clips'][1]
                sequence.operate(project,{'demo':m},[dict(op='split',id=item['id'],time=item['at']+offset)])
                return project
            reject(split,a-.001)
            reject(split,a+.001)
            result=split(a)
            assert math.isclose(result['seconds'],p['seconds']) and len(result['clips'])==4
            reject(sequence.operate,p,{'demo':m},[dict(op='set',id=middle['id'],z=a+b-.01)])
    incoming=dict(kind='dissolve',duration=.5)
    outgoing=dict(kind='squidSpin',duration=.5)
    reject(layout,clip(.9,edgeIn=incoming,edgeOut=outgoing))
    reject(layout,clip(.9,edgeIn=incoming),clip(1,transition='squidSpin'))
    reject(layout,clip(1),clip(.9,transition='wipe',overlap=.5,edgeOut=outgoing))
    reject(layout,clip(2,edgeOut=outgoing),clip(2,transition='squidSpin'))
    reject(layout,clip(2),clip(2,transition='wipe',overlap=.5,edgeIn=incoming))
    reject(layout,clip(2,track='A2',edgeOut=outgoing))
    assert layout(clip(.5,edgeIn=dict(incoming,enabled=False),edgeOut=outgoing))['seconds']==.5
    for track in effects.VISUAL_TRACKS:
        if track=='S1':
            reject(layout,clip(1,track=track))
            m.update(kind='image',hasAudio=False,caption=dict(text='测试',format={}))
        x=clip(1,track=track,edgeIn=incoming,edgeOut=outgoing)
        reject(sequence.split,x,.499)
        reject(sequence.split,x,.501)
        right=sequence.split(x,.5)
        assert x['edgeIn']==incoming and 'edgeOut' not in x
        assert right['edgeOut']==outgoing and 'edgeIn' not in right
        p=layout(x,right)
        sequence.operate(p,{'demo':m},[dict(op='set',id=x['id'],edgeIn=None)])
        assert 'edgeIn' not in x
    print('OK centered defaults, mixed and black-edge coverage, split and trim boundaries')

def freeze(client,media):
    def call(tool,**kw):
        agent_api.validate('headless',tool,kw)
        return client.call(tool,kw)
    def fine():return call('get_fine')
    def edit(*ops):return call('edit_fine',title='定格',revision=fine()['revision'],ops=list(ops))
    def undo():return call('fine_history',action='undo',revision=fine()['revision'])
    def capture(x,**kw):return call('freeze_frame',id=x['id'],revision=fine()['revision'],**kw)
    def add(file,track='V1',**kw):return dict(op='add',track=track,asset=assets[file]['id'],**kw)
    def ramp(a,b):return [dict(t=0,value=a),dict(t=1,value=b)]
    call('close_project')
    info=call('create_project',name='定格测试')
    db=client.active.db
    assets={p.name:call('import_source',target='fine',path=str(p)) for p in media.iterdir()}
    folder=db.home/'定格帧'
    curves={'scale':ramp(100,180),'cropTop':ramp(0,25),'brightness':ramp(0,100),
            'fx.blur.value':ramp(5,25),'speed':ramp(.5,1.5)}
    state=edit(add('30.mp4',a=1,z=3,effects=MASK+[dict(id='blur',enabled=True)]+AUDIO,keyframes=curves),
               add('30.mp4','A2',at=1))
    x,sound=state['items']
    reject(capture,x)
    reject(capture,sound,time=1)
    reject(capture,x,time=9)
    reject(call,'freeze_frame',id=x['id'],revision='stale',last=True)
    db.autopilot=False
    reject(capture,x,last=True)
    db.autopilot=True
    assert not folder.exists()
    with patch.object(sequence,'save',side_effect=ValueError('simulated rollback')):
        reject(capture,x,time=1)
    assert not list(folder.glob('*.png')) and state['revision']==fine()['revision']
    assert not any(m['folder']=='定格帧' for m in call('list_assets')['items'])
    decode=sequence._freeze_pixels
    def revoke(*args):
        db.autopilot=False
        return decode(*args)
    with patch.object(sequence,'_freeze_pixels',side_effect=revoke):
        reject(capture,x,time=1)
    db.autopilot=True
    assert not list(folder.glob('*.png')) and state['revision']==fine()['revision']
    def picture(result):
        return cv2.imdecode(np.fromfile(sequence.asset_path(db,result['frozenAsset']),np.uint8),cv2.IMREAD_UNCHANGED)
    with patch('environment.preferences',return_value=dict(mask='strict')):
        strict=capture(x,time=1,insert=False)
        assert strict['frozenMask']=='strict' and not picture(strict)[52:68,30:80].any()
    with patch('environment.preferences',return_value=dict(mask='off')):
        raw=capture(x,time=1,insert=False)
    assert raw['frozenMask']=='smart' and raw['frozenClip']=='' and raw['revision']==state['revision']
    assert 'assets' not in raw and 'path' not in raw and 'image' not in raw
    assert math.isclose(raw['frozenTime'],52/30) and picture(raw).shape==(72,128,3)
    snap=sequence.change(db,dict(op='fine',job=5,action='freeze',revision=state['revision'],id=x['id'],time=1))
    left,still,right,audio=snap['clips']
    assert left['z']==right['a']==1.75 and audio==sound
    assert right['at']+right['duration']==4 and snap['seconds']==audio['at']+audio['duration']==5
    assert still['id']==snap['frozenClip'] and still['asset']==raw['frozenAsset']==snap['frozenAsset']
    assert still['effects']==[dict(id='blur',enabled=True,value=15)]
    assert still['keys'][0]['scale']==140 and still['brightness']==50 and still['cropTop']==12.5
    assert still['keyframes']=={} and still['duration']==2 and still['at']==1
    material=next(m for m in snap['assets'] if m['id']==still['asset'])
    assert material['folder']=='定格帧' and material['kind']=='image' and not material['hasAudio']
    assert len(list(folder.glob('*.png')))==2
    assert undo()['items']==state['items']
    end=capture(x,last=True)
    source,tail,audio=end['items']
    assert tail['duration']==2 and 'edgeOut' not in tail and not any(f['id'] in NOTICES for f in tail['effects'])
    assert source==x and audio==sound and math.isclose(end['frozenTime'],89/30)
    assert undo()['items']==state['items']
    more=edit(add('60.mp4',z=1),add('alpha.webm','V2',z=1),add('alpha.mov','V2',at=2,z=1))
    _,next_clip,first,last,_=more['items']
    reject(capture,first,time=.5)
    reject(capture,first,preset='disconnect')
    for clip in (first,last):
        pixels=picture(capture(clip,last=True,insert=False))
        assert pixels.shape==(72,128,4) and 127<=pixels[:,:,3].min()<=pixels[:,:,3].max()<=128
    overlay=capture(first,time=.5,duration=.25)
    assert [i['at'] for i in overlay['items'] if i['track']=='V2']==[0,.5,.75,2]
    assert undo()['items']==more['items']
    edit(dict(op='track',track='A1',lock=True))
    reject(capture,x,last=True)
    assert capture(x,last=True,insert=False)['frozenAsset']==end['frozenAsset']
    undo()
    edit(dict(op='set',id=next_clip['id'],transition='inkCurtain'))
    reject(capture,x,preset='disconnect')
    undo()
    final=capture(x,last=True)
    assert final['seconds']==5 and final['items'][1]['duration']==2
    assert final['items'][2]['transition']=='cut' and final['items'][2]['overlap']==0
    assert final['items'][0]==x and final['items'][3:]==more['items'][2:]
    assert undo()['items']==more['items']
    assert call('fine_history',action='redo',revision=fine()['revision'])['items']==final['items']
    call('close_project')
    call('open_project',path=info['project']['path'])
    assert fine()['items']==final['items']
    print('OK freeze PTS, mask, alpha, retime, sampled filters, rollback, dedup, tracks, lock, plain still, history')

def exercise(client,media):
    def invoke(tool,**args):
        agent_api.validate('headless',tool,args)
        return client.call(tool,args)
    def fine():return invoke('get_fine')
    def edit(*ops):return invoke('edit_fine',title='效果编辑',revision=fine()['revision'],ops=list(ops))
    def set_fx(ident,values):return dict(op='set',id=ident,effects=values)
    def add(name,track='V1',**args):return dict(op='add',asset=assets[name]['id'],track=track,**args)
    reject(invoke,'list_effects')
    info = invoke('create_project', name='插帧测试')
    db = client.active.db
    window = agent_api.WindowState('fake')
    db.autopilot=False
    assert agent_api.invoke(client.active,'list_effects',{},window) == effects.catalogue()
    db.session['agents']=False
    reject(agent_api.invoke,client.active,'list_effects',{},window)
    db.session['agents']=True
    db.autopilot=True
    assert invoke('list_effects') == effects.catalogue()
    assert [i['id'] for i in invoke('list_effects',text='弹窗',track='V5')['items']]==list(NOTICES)
    assert [i['id'] for i in invoke('list_effects',text='发生连接错误',track='V1')['items']]==['connectionErrorNotice']
    assert not invoke('list_effects',text='弹窗',track='A2')['items']
    for name,ident in [('鱿鱼旋转（旧版）','squidSpin'),('墨水幕帘','inkCurtain')]:
        item,=invoke('list_effects',text=name,kind='transition')['items']
        assert item['id']==ident and item['centered'] and item['defaultDuration']==1
    assert [i['id'] for i in invoke('list_effects',text='推入',kind='transition')['items']]==['pushLeft','pushRight','pushUp','pushDown']
    assert {i['id'] for i in invoke('list_effects',text='BLUR',track='V2')['items']}=={'blur','directionBlur','snapBlur'}
    assert {i['id'] for i in invoke('list_effects',text='踩点',kind='effect')['items']}==set(effects.TRIGGER_IDS)
    for text in ('rife 30','AI 补帧 · 30 → 60 fps','VFR','可变帧率','插帧 29.97'):
        fx,=invoke('list_effects',text=text)['items']
        assert fx['id']=='rife2x' and fx['videoOnly'] and fx['speed']==1 and fx['outputFps']==60
        assert 'sourceRates' not in fx and 'VFR' in fx['description']
    assert {i['id'] for i in invoke('list_effects',track='A2')['items']}==set(AUDIO_VALUES)|{'speed','sound'}
    assets = {p.name:invoke('import_source',target='fine',path=str(p)) for p in media.iterdir()}
    for name in ('ntsc.mp4','rounded.mkv','30.mp4'):
        assert effects._is_30fps(assets[name]['rate']) and not assets[name]['vfr'] and not assets[name]['alpha']
    assert assets['alpha.mov']['alpha'] and assets['alpha.webm']['alpha']
    assert assets['irregular.mp4']['vfr'] and effects._is_30fps(assets['irregular.mp4']['rate'])
    assert assets['variable60.mp4']['vfr'] and assets['variable60.mp4']['rate']==assets['60.mp4']['rate']
    assert not any(assets[name]['vfr'] for name in ('25.mp4','60.mp4','120.mp4'))
    for name,track in [('still.png','V2'),('audio.wav','A3'),('30.mp4','A2'),
                       ('alpha.mov','V1'),('alpha.webm','V2')]:
        reject(edit,add(name,track,effects=ON))
    reject(edit,add('30.mp4',speed=1.2,effects=ON))
    reject(edit,add('30.mp4',transition='wipeLeft',overlap=.5))
    reject(edit,add('still.png',effects=MASK))
    reject(edit,add('still.png',effects=AUDIO))
    reject(edit,add('ntsc.mp4','V2',effects=AUDIO))
    reject(edit,add('ntsc.mp4','V2',effects=[dict(id='limiter',enabled=False)]))
    reject(edit,add('audio.wav','A2',effects=VISUAL))
    reject(edit,add('30.mp4','A3',effects=MASK))
    reject(edit,add('still.png','V2',transition='pushLeft',overlap=.5))
    reject(edit,add('still.png','V2',overlap=.5))
    assert fine()['version']==0
    p=edit(add('30.mp4',effects=ON),add('ntsc.mp4','V2',effects=OFF))
    v1,v2=p['items']
    assert effects.enabled(v1,'rife2x') and not effects.enabled(v2,'rife2x')
    reject(edit,dict(op='set',id=v1['id'],speed=2))
    reject(edit,set_fx(v1['id'],OFF),dict(op='set',id=v2['id'],speed=.75))
    assert fine()['revision']==p['revision']
    q=edit(set_fx(v1['id'],OFF),set_fx(v2['id'],ON))
    assert [x['effects'] for x in q['items']]==[OFF,ON]
    reject(invoke,'edit_fine',revision=p['revision'],title='过期写入',ops=[set_fx(v1['id'],[])])
    r=edit(set_fx(v1['id'],ON),dict(op='split',id=v1['id'],time=2))
    assert len(r['items'])==3 and all(effects.enabled(x,'rife2x') for x in r['items'])
    # The NTSC overlay runs slightly past the 4-second 30 fps main clip.
    assert v1['duration']==4 and v2['duration']>4
    assert r['seconds']==p['seconds']==v2['at']+v2['duration']
    s=edit(dict(op='set',id=v1['id'],speed=2,effects=[]))
    assert [x['effects'] for x in s['items']]==[[],ON,ON]
    for action,expected in [('undo',r),('redo',s)]:
        restored=invoke('fine_history',revision=fine()['revision'],action=action)
        assert restored['items']==expected['items']
    restored=invoke('restore_version',timeline='fine',revision=fine()['revision'],version=q['version'])
    assert restored['items']==q['items']
    private=sequence.view(db,True)
    assert private['clips']==q['items']
    backup=invoke('backup_project')
    with closing(sqlite3.connect(Path(backup['path']).as_uri()+'?mode=ro&immutable=1',uri=True)) as snap:
        body=snap.execute('SELECT body FROM sequences WHERE id=?',(restored['version'],)).fetchone()[0]
        assert json.loads(zlib.decompress(body))['clips']==q['items']
    invoke('close_project')
    invoke('open_project',path=info['project']['path'])
    assert fine()['items']==q['items']
    print('OK atomic edits, re-enable, bypass, split, remove, retiming, stale rejection, undo/redo, restore, backup, reopen')
    db=client.active.db
    # Simulate an actual pre-effects history entry and asset metadata.
    legacy=sequence.read(db,restored['version'])[1]
    for x in legacy['clips']:x.pop('effects')
    sequence.save(db,legacy,'旧版时间线')
    m=next(m for m in private['assets'] if m['id']==v1['asset'])
    del m['alpha'],m['vfr']
    db.write('UPDATE assets SET data=? WHERE id=?',json.dumps(m),m['id'])
    assert all(x['effects']==[] for x in fine()['items'])
    before=fine()['version']
    for name in ('alpha.webm','irregular.mp4'):
        ident=assets[name]['id']
        m=json.loads(db.query('SELECT data FROM assets WHERE id=?',ident)[0]['data'])
        del m['alpha'],m['vfr']
        db.write('UPDATE assets SET data=? WHERE id=?',json.dumps(m),ident)
    reject(edit,add('alpha.webm',effects=ON))
    assert fine()['version']==before
    names=('irregular.mp4','variable60.mp4','25.mp4','60.mp4','120.mp4')
    clips=edit(*(add(name,effects=ON) for name in names))['items']
    ids={assets[name]['id'] for name in names}
    added=[x for x in clips if x['asset'] in ids]
    assert len(added)==len(names) and all(x['effects']==ON for x in added)
    assert invoke('fine_history',action='undo',revision=fine()['revision'])['version']==before
    print('OK MCP attaches AI interpolation to 25/60/120 fps and VFR (legacy 30 and current 60)')
    assert edit(set_fx(v1['id'],ON))['items'][0]['effects']==ON
    assert 'effects' not in sequence.read(db,before)[1]['clips'][0]
    assert not any(x in sys.modules for x in ('onnxruntime','torch','rife'))
    print('OK old versions default empty without persisted mutation, no inference loaded')
    expanded=edit(set_fx(v1['id'],ON+MASK+VISUAL+AUDIO),set_fx(v2['id'],MASK+VISUAL),
                  add('still.png',effects=VISUAL),add('60.mp4',effects=MASK,speed=2))
    first,still,last,overlay=expanded['items']
    assert first['effects']==ON+MASK+VISUAL+AUDIO and overlay['effects']==MASK+VISUAL
    assert still['effects']==VISUAL and last['effects']==MASK
    reject(edit,set_fx(v1['id'],[]),dict(op='set',id=first['id'],transition='dipWhite',overlap=.5))
    reject(edit,dict(op='set',id=still['id'],transition='pushLeft',overlap=.025))
    assert fine()['revision']==expanded['revision']
    for transition in effects.TRANSITIONS:
        overlap=0 if transition=='cut' else .5
        updated=edit(dict(op='set',id=still['id'],transition=transition,overlap=overlap))
        assert updated['seconds']==10-(0 if transition in CENTERED else overlap)
        assert updated['items'][1]['transition']==transition
    centered=edit(dict(op='set',id=still['id'],transition='inkWipe'))
    assert centered['seconds']==10 and centered['items'][1]['at']==4 and centered['items'][1]['overlap']==.25
    split=edit(dict(op='split',id=still['id'],time=5))
    assert split['items'][1]['effects']==split['items'][2]['effects']==VISUAL
    assert split['items'][2]['transition']=='cut'
    moved=edit(dict(op='move',id=still['id'],index=0))
    assert moved['items'][0]['transition']=='cut' and not moved['items'][0]['overlap']
    restored=invoke('restore_version',timeline='fine',revision=moved['revision'],version=split['version'])
    assert restored['items']==split['items']==sequence.view(db,True)['clips']
    invoke('close_project')
    invoke('open_project',path=info['project']['path'])
    assert fine()['items']==split['items']
    assert not any(x in sys.modules for x in ('onnxruntime','torch','rife'))
    assert fine()['items'][1]['transition']=='inkWipe'
    covers=edit(*(add(f'layer{n}.png','V'+str(n),at=5,z=.75,effects=[dict(id='titlePop',enabled=True)],
                      keyframes={'scale':[dict(t=0,value=90),dict(t=1,value=120)]}) for n in range(2,6)))
    assert covers['seconds']==10 and [c['track'] for c in covers['items'] if c['at']==5 and c['track']!='V1']==['V2','V3','V4','V5']
    reject(edit,add('still.png','V5',at=5.2))
    reject(edit,add('audio.wav','V3',at=6))
    reject(edit,add('still.png','V4',at=6,transition='zoomPunch'))
    locked=edit(dict(op='track',track='V5',lock=True),
                *(dict(op='track',track='V'+str(n),mute=True) for n in range(1,5)))
    reject(edit,dict(op='remove',id=locked['items'][-1]['id']))
    assert fine()['revision']==locked['revision']
    db=client.active.db
    opts=dict(profile='sample',mask='off',timeline='fine',revision=locked['revision'])
    # Test delivery's visible-track gate without starting an encoder.
    with patch.object(delivery.threading,'Thread'):
        assert delivery.start(db,opts)['status']=='running'
    db.render=None
    silent=edit(dict(op='track',track='V5',mute=True))
    reject(delivery.start,db,dict(opts,revision=silent['revision']))
    invoke('close_project')
    invoke('open_project',path=info['project']['path'])
    assert fine()['items']==covers['items'] and fine()['locked']==['V5']
    print('OK 32 effects, 35 transitions, 7 controls, four simultaneous PNG layers, delivery visibility, locks/reopen')

if __name__=='__main__':
    with tempfile.TemporaryDirectory(dir=scratch) as directory:
        root=Path(directory)
        os.environ['S3STUDIO2_HOME']=str(root/'config')
        media=root/'media'
        media.mkdir()
        schema()
        timing()
        fixtures(media)
        client=headless.Headless(root/'workspace',[media],False)
        try:
            exercise(client,media)
            freeze(client,media)
        finally:client.close(eof=True)
