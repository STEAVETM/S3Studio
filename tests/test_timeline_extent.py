"""Integration: source-relative clips, all-track duration and actual muxed output."""
from pathlib import Path
import math, os, subprocess, sys, tempfile, threading
root=Path(sys.argv[1]).resolve()
sys.path.insert(0,str(root))
from refine import av,np
from sequence import probe,make,layout
import production

def ff(*args):
    subprocess.run([str(root/'bin/ffmpeg.exe'),'-nostdin','-v','error',*args],check=True,
                   creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))

with tempfile.TemporaryDirectory(dir=root.parent) as tmp:
    base=Path(tmp)
    os.environ['S3STUDIO2_HOME']=str(base/'user')
    ff('-f','lavfi','-i','color=c=red:size=320x180:r=30:d=1','-c:v','libx264',str(base/'red.mp4'))
    ff('-f','lavfi','-i','color=c=blue:size=320x180:r=30:d=1','-c:v','libx264',str(base/'blue.mp4'))
    ff('-f','lavfi','-i','sine=frequency=660:duration=1:sample_rate=48000',str(base/'tone.wav'))
    main,overlay,tone=assets=[probe(base/f) for f in ('red.mp4','blue.mp4','tone.wav')]
    m=make(main,'V1',z=.5)
    o=make(overlay,'V5',at=.75,z=.5)
    a=make(tone,'A3',at=1.25,z=.5)
    mapping={x['id']:x for x in assets}
    for clips,duration in [([m],.5),([a],1.75),([o],1.25),([m,o],1.25),([m,o,a],1.75)]:
        p=layout(dict(clips=clips,muted=[]),mapping)
        assert math.isclose(p['seconds'],duration)
    p['assets']=assets
    movie=production.run(p,base,'master','off',threading.Event(),lambda *_:None)
    with av.open(str(movie)) as f:
        video=f.streams.video[0]
        assert video.frames==105,video.frames
        frames={n:frame.to_ndarray(format='rgb24').mean(axis=(0,1)) for n,frame in enumerate(f.decode(video=0)) if n in (29,30,44,45,74,75,104)}
        assert frames[29][0]>210 and frames[45][2]>210 and frames[74][2]>210
        assert max(frames[i].max() for i in (30,44,75,104))<5,frames
    with av.open(str(movie)) as f:
        audio=np.concatenate([s.to_ndarray()[0] for s in f.decode(audio=0)])
        assert abs(audio[65000:78000]).max()>.025 and abs(audio[1000:54000]).max()<.001
    print('PASS 105 frames at 60 fps, V1 end, black gap, V5 tail, audible A3 over final black, last sample')
