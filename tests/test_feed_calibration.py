"""Geometry, team-colour, language and non-destructive recovery regression."""
import json,sys,tempfile,time,os,threading,subprocess
from pathlib import Path
from unittest.mock import patch
stage=Path(sys.argv[1]).resolve()
sys.path.insert(0,str(stage))
from refine import np,cv2,av,slides,_trajectories
from feed_geometry import _ICON,_OCTOPUS,icon_rows,_hud
import library

def make(x,ink,width,with_bar=True,with_icon=True,icon=_ICON):
    img=np.full((1080,1920,3),173,np.uint8)
    if with_bar:
        img[987:1042,x-22:x+492]=[31,28,38]
        img[999:1030,x+99:x+430:11]=225
    if with_icon:
        img[996:1034,x:x+36]=cv2.resize(20+icon*14,(36,38),interpolation=cv2.INTER_LINEAR)[:,:,None]
    img[997:1033,x+37:x+70]=ink
    if width!=1920:img=cv2.resize(img,(width,720),interpolation=cv2.INTER_AREA)
    return _hud(av.VideoFrame.from_ndarray(img,format='rgb24').reformat(format='yuv420p'))

for width in (1920,1280):
    for ink in ((255,0,120),(8,80,213),(245,236,3),(10,222,45),(0,0,0),(255,255,255)):
        def rows(x,**kw):return list(icon_rows(make(x,ink,width,**kw),True,True))
        seq=[(n/60,n,rows(x)) for n,x in enumerate((390,450,520,610,680,724,724,724))]
        hits=list(_trajectories(seq))
        assert len(hits)==1,(width,ink,hits,seq)
        assert not rows(500,with_bar=False)
        assert not rows(500,with_icon=False)
        # Rounded octopus and squid share the same bar and can both score
        # at a single location. Never emit two detections for the same row.
        for path in ((538,668,726,726),(470,606,710,726)):
            seq=[(n/30,n,rows(x,icon=_OCTOPUS)) for n,x in enumerate(path,1)]
            assert all(len(hits)==1 for _,_,hits in seq),seq
            peaks=list(_trajectories(seq))
            assert len(peaks)==1 and peaks[0][1]==1 and peaks[0][2]>=.82,peaks
        assert not rows(538,with_bar=False,icon=_OCTOPUS)
        assert not list(_trajectories((n/30,n,rows(726,icon=_OCTOPUS)) for n in range(5)))
assert not list(_trajectories([(0,0,[(724,996,.97)]),(.033,1,[(724,996,.97),(490,996,.84)]),(.067,2,[(724,996,.97)])]))
def starts(*rows):
    return [frame for _,frame,_ in _trajectories((i/30,i,hits) for i,hits in enumerate(rows))]
# A partial-width search sees only the lower card. Widening the search
# exposes an already-settled upper row, not a new incoming card.
lower,upper=(726,996,.94),(726,930,.94)
assert starts([lower,(650,970,.76)],[lower,upper])==[]
assert starts([lower,(382,970,.77)],[lower,upper,(616,970,.83)],[lower,upper])==[]
# One missed frame in the new slide while the preceding notification rises.
# The old icon must not complete that slide early and split it in two.
assert starts([lower],[(726,990,.91),(366,996,.78)],[(726,936,.91)],
              [upper,(606,996,.96)],[upper,(708,996,.96)],[upper,lower])==[1]
# A real pair arriving one frame apart has two independent trajectories.
def check_first_trigger():
    # Initial crop sees only a new icon. Older card is already at y954.
    from types import SimpleNamespace
    rows=[[lower],[(726,954,.95),(468,996,.87)],[(726,936,.95)],
          [upper,(666,996,.92)],[upper,lower]]
    def scan(i,tracking,calibration):
        return [r for r in rows[i] if tracking or r[1]>=966]
    with patch('refine.read_frames',return_value=[(SimpleNamespace(pts=i),i/30) for i in range(len(rows))]), \
         patch('refine._hud',side_effect=lambda f:f.pts),patch('refine.icon_rows',side_effect=scan):
        assert [p for t,p,s in slides('fixture',0,1)]==[1]
check_first_trigger()
# Only the first source frame is excluded. A second arrival on frame 1
# and arrivals at the beginning of later scan windows must still count.
def check_opening(offset):
    from types import SimpleNamespace
    rows=[[(536,972,.77)],[(666,936,.93),(538,996,.86)],[upper,(666,996,.97)],[upper,lower]]
    with patch('refine.read_frames',return_value=[(SimpleNamespace(pts=100+i),offset+i/30) for i in range(len(rows))]), \
         patch('refine._hud',side_effect=lambda f:f.pts-100),patch('refine.icon_rows',side_effect=lambda i,**kw:rows[i]):
        return [p for t,p,s in slides('fixture',offset,offset+1)]
assert check_opening(0)==[101]
assert check_opening(12)==[100,101]
assert starts([(536,972,.77)],[(666,936,.93),(538,996,.86)],
              [upper,(666,996,.97)],[upper,lower])==[0,1]
print('PASS occupied stack, upper-row reveal, missing frame, one-frame double')
print('PASS squid and octopus, six team inks, arbitrary glyphs, 720p/1080p, absent backing, absent icon and stationary cards',flush=True)
with tempfile.TemporaryDirectory(dir=stage.parent) as temp:
    folder=Path(temp)
    os.environ['S3STUDIO2_HOME']=str(folder/'profile')
    long=len(sys.argv)>2
    if long:
        path=folder/'sample.mp4'
        subprocess.run([stage/'bin/ffmpeg.exe','-v','error','-ss','150','-i',sys.argv[2],'-t','140','-map','0:v','-map','0:a','-c','copy',path],check=True)
    else:path=stage.parent/'cross.mp4'
    meta=library.describe(path)
    meta['archive']=dict(status='done')
    db=library.Library(folder/'proj',offline=True)
    try:
        i=db.write("insert into files(path,stamp,status,progress,meta,error) values(?,?,'已完成',?,?,'')",str(path),library.fingerprint(path),meta['duration'],json.dumps(meta))
        db.event(i,'session_start',0,1)
        db.update(i,status='已停止',progress=1)
        assert not db.jobs_list()[0]['canSupplement']
        db.event(i,'session_end',meta['duration'],1)
        raw=db.event(i,'kill',1)
        assert not db.jobs_list()[0]['canSupplement']
        db.write("delete from events where id=?",raw)
        assert db.jobs_list()[0]['canSupplement']
        db.supplement(i)
        assert db.jobs.get()==(i,'feed')
        db.jobs.task_done()
        db.cancel(i)
        assert db.job(i)['status']=='已停止' and db.job(i)['progress']==1
        star=db.star(i,1.)
        db.save(star,note='kept')
        def scan():
            t=time.monotonic()
            assert db.supplement(i)==db.supplement(i)==i
            assert db.jobs.get()==(i,'feed') and db.jobs.empty()
            db.jobs.task_done()
            db._supplement(i)
            assert db.estimate(i) is None
            return round(time.monotonic()-t,2)
        elapsed=scan()
        assert db.job(i)['status']=='已完成' and db.job(i)['progress']==meta['duration']
        peaks=db.query("select * from events where k='kill' order by t")
        times=[r['pts'] for r in peaks]
        print('First supplement',elapsed,'seconds, PTS',times,flush=True)
        # The last slide used to be counted twice while its predecessor rose.
        if long:assert times==[133333,335467,525867,621867,708267,1416000,1624000,1892267,1961067],times
        else:assert len(times)==2
        assert db.indexed(i)[0][0]['kills']==len(peaks)
        db.write("update events set k='removed_kill' where id=?",peaks[0]['id'])
        db.write("update events set t=t+.6,evidence='manual',pts=null where id=?",peaks[1]['id'])
        keep=db.query("select * from events order by id")
        scan()
        assert db.query("select * from events order by id")==keep
        assert db.query('select data from choices where id=?',star)
        db.supplement(i)
        db.cancel(i)
        assert db.job(i)['status']=='已完成' and db.query("select * from events order by id")==keep
        print('PASS retry, markers, manual delete, moved point, preserved grouping, cancellation and idempotence')
    finally:db.db.close()
