"""Exercise the editor with real source APIs and a temporary project."""
import json,os,shutil,sys,time,subprocess,tempfile,urllib.request
from pathlib import Path
# Use the target installation's private runtime and a separate scratch directory.
# python -I -B -X utf8 tests/ui/effects_check.py <stage-or-install> <scratch>
scripts=Path(__file__).resolve().parent
stage=Path(sys.argv.pop(1)).resolve(strict=True)
base=Path(sys.argv.pop(1)).resolve()
assert not base.is_relative_to(stage)
base.mkdir(exist_ok=True,parents=True)
sys.path.insert(0,str(stage))
import refine,app,environment,sequence
from project import Project
if '--fixture' in sys.argv:
    sys.argv.remove('--fixture')
    assert Path(os.environ['S3STUDIO2_HOME']).resolve().parent.parent==base
    if os.environ.get('S3_TEST_RENDER')=='1':
        assert Path.cwd().resolve().parent==base
        def save_test(kind,suggested):
            assert kind=='movie' and suggested.suffix=='.mp4'
            record=Path.cwd()/'suggested.txt'
            first=not record.exists()
            record.write_text(str(suggested),encoding='utf8')
            if first:return ''
            return str(Path.cwd()/'我的成片.mp4')
        app.dialog=save_test
        os.startfile=lambda path: None
    if os.environ.get('S3_TEST_COVER')=='1':
        assert Path.cwd().resolve().parent==base
        app.dialog=lambda kind: (str(Path.cwd()/'封面图.png'),) if kind=='cover' else ()
    app.main()
    sys.exit(0)
def ff(*args):
    subprocess.run([str(stage/'bin'/'ffmpeg.exe'),'-nostdin','-loglevel','error',*args],cwd=tmp,check=True,creationflags=0x08000000)
with tempfile.TemporaryDirectory(dir=base) as where:
    tmp=Path(where)
    os.environ.update(S3STUDIO2_HOME=str(tmp/'testhome'),NO_PROXY='127.0.0.1,localhost')
    project_path=tmp/'fixture'/'样片 · 帧率转换.s3proj'
    project=Project(project_path,create=True)
    db=app.Library(project.home,session={'agents':False,'frames':False,'shared':False},offline=True)
    ids=[]
    for j,(label,rate) in enumerate([('片段 01','30'),('片段 02','60'),('片段 03','30000/1001')],1):
        video=tmp/(label+'.mp4')
        feed = j==1 and '--feed' in sys.argv
        if feed:
            shutil.copyfile(stage.parent/'cross.mp4',video)
        else:
            ff('-f','lavfi','-i',f'testsrc2=size=640x360:rate={rate}:duration=3.6','-f','lavfi','-i','sine=frequency=450:duration=3.6:sample_rate=48000',
               '-c:v','libx264','-preset','ultrafast','-threads','3','-g','30','-pix_fmt','yuv420p','-c:a','aac','-shortest','-movflags','+faststart',str(video))
        meta=refine.describe(video)
        db.write('insert into files(path,stamp,status,progress,meta,error) values(?,?,?,?,?,?)',str(video),app.fingerprint(video),'已完成',meta['duration'],json.dumps(meta),'')
        start=11.85 if feed else .15
        k=db.event(j,'star',start+1.35,ev='manual')
        db.save(k,a=start,z=start+3,state='keep')
        ids.append(k)
    if '--trim-kills' in sys.argv:
        for t in (.4,1.5,2.6):
            marker=db.event(1,'kill',t,ev='slide')
            db.save(marker,split=True)
            if t==1.5:db.save(marker,a=1,z=2,state='keep')
    db.setpref('sequence',ids)
    ff('-f','lavfi','-i','sine=frequency=300:duration=6:sample_rate=48000','音效.wav')
    ff('-f','lavfi','-i','smptebars=size=360x200','-frames:v','1','插图.png')
    ff('-f','lavfi','-i','color=c=blue@0.6:size=180x100:rate=30:d=2,format=argb','-c:v','qtrle','透明.mov')
    ff('-f','lavfi','-i','testsrc=size=180x100:rate=30:duration=2','-vf',r'settb=expr=1/300,setpts=PTS+4*eq(N\,10)',
       '-c:v','libx264','-preset','ultrafast','-threads','2','-enc_time_base','1/300','-fps_mode','vfr','-pix_fmt','yuv420p','可变帧率.mp4')
    clips=[]
    for key,file,track,start,stop in [('wav','音效.wav','A2',0,6),('img','插图.png','V2',2.4,1.2),
                                      ('alpha','透明.mov','V2',4.3,1.2),('vfr','可变帧率.mp4','V2',6.4,1.2),
                                      ('film','片段 03.mp4','V2',.45,1.2)]:
        media=sequence.probe(tmp/file)
        if key in ('alpha','vfr'):assert media.get(key),media
        sequence.register(db,media)
        clips.append(dict(op='add',asset=media['id'],track=track,at=start,z=stop))
    if '--creative' in sys.argv:
        import shared_catalog
        shots=tmp/'creative'
        shots.mkdir()
        shutil.copy2(video,shots/'片段.mp4')
        albums=shots/'项目素材'
        layers=albums/'03 封面'/'可编辑分层'
        layers.mkdir(parents=True)
        shutil.copy2(tmp/'插图.png',layers/'画面.png')
        shared_catalog.scan(albums)
        shared_catalog.scan(shots)
    data=sequence.change(db,dict(action='open'))
    if '--start-audio' in sys.argv:
        clips.extend([dict(op='set',id=data['clips'][0]['id'],fadeIn=.19,
                           effects=[dict(id='highPass',enabled=True,value=120),dict(id='stereoWidth',enabled=True,value=84)]),
                      dict(op='master',masterLimiter=dict(enabled=True,value=-3))])
        clips[0].update(fadeIn=.92,gain=-8.5)
    sequence.change(db,dict(action='edit',title='设置测试素材',revision=data['revision'],ops=clips))
    db.db.close();project.close()
    ready=tmp/'ready.json'
    if '--cover' in sys.argv:
        os.environ['S3_TEST_COVER']='1'
        shutil.copyfile(tmp/'插图.png',tmp/'封面图.png')
    if '--obs' in sys.argv:
        os.environ['APPDATA']=str(tmp/'testhome'/'roaming')
    if '--prerender' in sys.argv:os.environ['S3_TEST_RENDER']='1'
    server=subprocess.Popen([sys.executable,'-I','-B','-X','utf8',str(Path(__file__).resolve()),str(stage),str(base),'--fixture','--smoke','--project',str(project_path),
        '--ready',str(ready),'--parent',str(os.getpid())],cwd=tmp,creationflags=0x08000000)
    data={}
    try:
        for _ in range(150):
            if ready.exists():break
            time.sleep(.08)
        data=json.loads(ready.read_text(encoding='utf-8'));ready.unlink()
        if data.get('error'):raise RuntimeError(data['error'])
        check='edition.cjs'
        if '--transitions' in sys.argv:check='transition_drag.cjs'
        if '--keyframes' in sys.argv:check='keyframe_interactions.cjs'
        if '--start-audio' in sys.argv:check='start_audio.cjs'
        if '--follow' in sys.argv:check='window_follow.cjs'
        if '--full-extent' in sys.argv:check='full_extent.cjs'
        if '--frames' in sys.argv:check='frame_steps.cjs'
        if '--gpu' in sys.argv:check='preview_fx.cjs'
        if '--prerender' in sys.argv:check='preview_window.cjs'
        if '--trim-kills' in sys.argv:check='trim_kills.cjs'
        if '--edition' in sys.argv:check='edition.cjs'
        if '--interpolation' in sys.argv:check='interpolation.cjs'
        if '--creative' in sys.argv:check='creative19.cjs'
        if '--accordion' in sys.argv:check='accordion.cjs'
        if '--missing-media' in sys.argv:check='missing_media.cjs'
        if '--obs' in sys.argv:check='obs_external.cjs'
        if '--weapons' in sys.argv:check='weapons.cjs'
        if '--cover' in sys.argv or '--shortcuts' in sys.argv:check='cover.cjs'
        proc=subprocess.run(['node',str(scripts/check),*sys.argv[1:]],cwd=base,
           env={**os.environ,'QA_URL':data['url'],'QA_FIXTURE':str(tmp)},creationflags=0x08000000,
           stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8')
        log=proc.stdout.replace(data['url'],'[temporary url]').replace(data['uiKey'],'[temporary key]')
        (base/'effects_check.log').write_text(log,encoding='utf-8')
        print(log,end='')
    finally:
        try:
            req=urllib.request.Request(data['shutdownUrl'],data=b'{}',headers={'X-Local-Key':data['shutdownKey']})
            urllib.request.urlopen(req,timeout=3).close();server.wait(timeout=12)
        except Exception:
            if server.poll() is None:server.terminate();server.wait(timeout=4)
    sys.exit(proc.returncode)
