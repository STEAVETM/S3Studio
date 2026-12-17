"""Exercise the same beat commands exposed to headless, desktop and local editing."""
from pathlib import Path
import sys, os, tempfile, subprocess, math
sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_effects import stage, scratch, effects, agent_api, headless, reject
import keyframes

def exercise(client,video):
    def call(tool,**args):
        agent_api.validate('headless',tool,args)
        return client.call(tool,args)
    def fine():return call('get_fine')
    def edit(*ops):return call('edit_fine',title='鼓点',revision=fine()['revision'],ops=list(ops))
    def history(act):return call('fine_history',action=act,revision=fine()['revision'])
    call('create_project',name='Beat')
    item,=call('list_effects',text='踩点关键帧组')['items']
    assert item['styles']==list(effects.BEAT_STYLES)
    asset=call('import_source',target='fine',path=str(video))['id']
    base=edit(dict(op='add',track='V2',at=2,asset=asset,speed=1.5),
              dict(op='add',track='A3',at=2,asset=asset))
    v,a=base['items']
    assert v['track']=='V2' and v['duration']==2
    def beat(t=3.001,**kw):return dict(op='beatKeys',id=v['id'],time=t,**kw)
    state=edit(beat())
    x=state['items'][0]
    assert x['at']==2 and x['duration']==2 and len(x['effects'])==3
    for k,peak in [('beatZoom',60),('shake',24),('flash',30)]:
        points=x['keyframes']['fx.'+k+'.value']
        assert [p['value'] for p in points]==[0,peak,0]
        assert [round(60*(p['t']*2+2)) for p in points]==[177,180,190]
    assert history('undo')['items']==base['items']
    assert history('redo')['items']==state['items']
    y=edit(beat(strength=50))['items'][0]
    assert [p['value'] for p in y['keyframes']['fx.flash.value']]==[0,15,0]
    keyframes.beat_keys(y,beat(strength=50))
    assert fine()['items'][0]==y
    for op in (beat(1),beat(4.1),beat(style='blur'),beat(strength=0),beat(attack=1.2),
               beat(release=121),dict(beat(),id=a['id'])):
        reject(edit,op)
    assert fine()['items'][0]==y
    start,end=beat(2,style='glow'),beat(4,style='glow',strength=75)
    glow=edit(start,end)['items'][0]['keyframes']['fx.glow.value']
    assert [(round(p['t']*120),p['value']) for p in glow]==[(0,100),(10,0),(116,0),(119,75),(120,0)]
    manual=[dict(t=0,value=2),dict(t=.25,value=10),dict(t=1,value=30)]
    fx=[dict(id='shake',enabled=True,value=8,frequency=7)]
    change=dict(op='set',id=v['id'],effects=fx,keyframes={'fx.shake.value':manual})
    x=edit(change,beat(style='shake',attack=12,release=12,strength=88))['items'][0]
    assert x['effects']==fx
    pts=x['keyframes']['fx.shake.value']
    assert pts[:2]==manual[:2] and pts[-1]==manual[-1]
    assert [round(p['value'],4) for p in pts[2:5]]==[14,88,19.3333]
    old=fine()
    reject(edit,dict(change,effects=[dict(fx[0],enabled=False)]),beat())
    reject(edit,dict(op='track',track='V2',lock=True),beat())
    many=[dict(t=i/99,value=i) for i in range(100)]
    reject(edit,dict(change,keyframes={'fx.shake.value':many}),beat())
    assert fine()['revision']==old['revision']
    print('PASS beatKeys MCP, retime, all nine keys, undo/redo, preserved curves, duplicate peaks, edges, locks and rollback')

if __name__=='__main__':
    with tempfile.TemporaryDirectory(dir=scratch) as td:
        root=Path(td)
        os.environ['S3STUDIO2_HOME']=str(root/'profile')
        media=root/'media'
        media.mkdir()
        video=media/'source.mp4'
        subprocess.run([str(stage/'bin/ffmpeg.exe'),'-nostdin','-v','error','-f','lavfi','-i',
            'testsrc2=size=160x90:rate=30:duration=3','-f','lavfi','-i','sine=duration=3',
            '-c:v','libx264','-c:a','aac',str(video)],check=True)
        client=headless.Headless(root/'workspace',[media],False)
        try:exercise(client,video)
        finally:client.close(eof=True)
