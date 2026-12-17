"""Offline editing checks using synthetic media and a fresh profile."""
from pathlib import Path
import sys, os, tempfile, subprocess, threading, hashlib, copy
stage=Path(sys.argv[1]).resolve()
sys.path.insert(0,str(stage))
cancel=threading.Event()
def test(home):
    os.environ['S3STUDIO2_HOME']=str(home)
    import app,sequence,shared_catalog,reverse_media
    import render_audio as ra, render_video as rv
    from refine import np
    footage=home/'shots'
    footage.mkdir()
    path=footage/'example.mp4'
    subprocess.run([str(stage/'bin/ffmpeg.exe'),'-loglevel','error','-nostdin','-f','lavfi','-i','testsrc2=s=160x90:r=30:d=9',
                    '-f','lavfi','-i','sine=f=523:d=9:r=48000','-c:v','libx264','-g','30','-c:a','aac',str(path)],check=True,creationflags=0x08000000)
    digest=hashlib.sha256(path.read_bytes()).digest()
    shared_catalog.scan(footage)
    def find(removed=False):
        return shared_catalog.search(dict(removedOnly=removed))['items']
    x=find()[0]
    shared_catalog.set_removed(x['id'],x['revision'],True)
    shared_catalog.scan(footage)
    assert not find()
    x=find(True)[0]
    shared_catalog.set_removed(x['id'],x['revision'],False)
    assert find() and not find(True)
    print('PASS catalogue removal and restore through rescan')
    db=app.db=app.Library(home/'Library',offline=True,session={'agents':False})
    try:
        def change(act,**kw):
            return sequence.change(db,dict(action=act,revision=sequence.view(db)['revision'],**kw))
        sequence.change(db,dict(action='open'))
        m=sequence.import_local(db,[path])['assets'][0]
        a=m['id']
        added=change('edit',title='倒放',ops=[dict(op='add',track='V1',asset=a,a=.4,z=8.8,reverse=True)])
        clip=added['clips'][0]
        assert clip['reverse']
        state=change('binRemove',asset=a)
        assert state['hiddenCount']==1 and state['assets'][0]['hiddenFromBin'] and state['clips']==added['clips']
        assert not change('binRestore')['assets'][0]['hiddenFromBin']
        assert hashlib.sha256(path.read_bytes()).digest()==digest
        print('PASS project removal preserves source and active timeline')
        proxy=reverse_media.preview(db,a,clip['id'])
        assert proxy==reverse_media.preview(db,a,clip['id'])
        test=sequence.probe(proxy)
        assert test['hasAudio'] and abs(test['duration']-8.4)<.04
        src=sequence.probe(path)
        def raw(frame):return frame.to_ndarray(format='rgb24')
        def forward(m):return [raw(r[1]) for r in rv._decode(m,0,cancel)]
        frames=forward(src)[12:264][::-1]
        back=list(rv._reverse_decode(src,.4,8.8,cancel))
        assert len(back)==252 and len(frames)==252
        for i,r in enumerate(back):
            assert abs(r[0]-(.4+i/30))<.001 and np.array_equal(raw(r[1]),frames[i])
        pv=forward(test)
        assert len(pv)==252 and np.abs(pv[0].astype(int)-frames[0]).mean()<6
        samples=np.concatenate(list(ra._source(src,.4,403200,cancel)),1)
        rev=np.concatenate(list(ra._reverse_source(src,8.8,403200,cancel)),1)
        assert rev.shape==samples.shape and np.abs(rev-samples[:,::-1]).mean()<.001
        left=copy.deepcopy(clip)
        right=sequence.split(left,2.5)
        assert abs(left['a']-6.3)<1e-6 and right['z']==left['a'] and right['reverse']
        print('PASS 252 reverse frames, 403200 stereo samples, split and preview')
        def render(m,x,n=1):
            assets={m['id']:m}
            project=sequence.layout(dict(clips=[x],muted=[],assets=list(assets.values())),assets)
            return list(rv.pictures(project,assets,(160,90),30,n,'off',cancel))
        c=sequence.make(src,a=.4,z=8.8,reverse=True)
        assert np.abs(render(src,c)[0].astype(int)-frames[0]).mean()<4
        base=render(src,sequence.make(src))[0]
        for name in ['watercolor','pencil','flipH','flipV','shapeMask']:
            x=sequence.make(src,effects=[dict(id=name,enabled=True)])
            out=render(src,x)[0]
            assert np.any(base!=out),name
            if name=='pencil':
                # A full-strength pencil drawing must remain coloured.
                assert (np.ptp(out,axis=2)>50).mean()>.25
                assert np.array_equal(render(src,x)[0],out)
                rgba=np.zeros((32,64,4),dtype=np.uint8)
                rgba[:,:32]=[103,20,42,128]
                paint=rv._illustrate(rgba,'pencil',100,5,1)
                assert np.array_equal(paint[:,:,3],rgba[:,:,3])
                assert not paint[:,32:].any()
                assert np.all(paint[:,:24,0]>paint[:,:24,1]+40)
                assert paint[:,:20,0].std()>2
                assert np.array_equal(rv._illustrate(rgba,'pencil',0,5,1),rgba)
            if name.startswith('flip'):assert np.array_equal(out,np.flip(base,axis=1 if name=='flipH' else 0))
            if name=='shapeMask':
                assert not out[5,5].any() and out[45,80].any()
                x['effects'][0].update(shape=1,inverse=1)
                out=render(src,x)[0]
                assert out[5,5].any() and not out[45,80].any()
        mirror=dict(id='flipH',enabled=True)
        mask=dict(id='shapeMask',enabled=True,centerX=24,sizeX=28)
        for stack in ([mirror,mask],[mask,mirror]):
            out=render(src,sequence.make(src,effects=stack))[0]
            assert not out[45,40].any() and out[45,120].any()
        print('PASS original frame export, illustration, mirror and mask pixels')
        audio={}
        for f in (stage/'stock/斯普拉遁 3/弹窗').glob('*.webm'):
            m=sequence.probe(f)
            assert m['alpha'] and m['hasAudio'] and m['width']==1920 and m['height']==1080
            x=sequence.make(m,'V2')
            assets={m['id']:m}
            p=sequence.layout(dict(clips=[x],muted=[],assets=[m]),assets)
            sound=np.concatenate(list(ra.mix_blocks(p,assets,800,round(p['seconds']*60),cancel)),1)
            assert np.max(abs(sound))>.03 and np.max(abs(sound[:,-4800:]))<.005
            audio[f.stem]=sound
        assert len(audio)==3 and np.array_equal(audio['连接已中断'],audio['发生连接错误'])
        print('PASS 3 transparent video overlays, shared connection cue, silent tails')
    finally:db.db.close()
with tempfile.TemporaryDirectory(dir=stage.parent) as td:test(Path(td))
