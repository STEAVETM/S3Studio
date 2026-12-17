"""No external recordings. A completed scan may outlive its result stream."""
import io, json, os, subprocess, sys, tempfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
import library,refine,catalog

def track(t,x,y=998):return (t,round(t*60000),[(x,y,.95)])
a=list(refine._trajectories([track(i/60,480+66*i) for i in range(7)]))
assert len(a)==1,a
a=list(refine._trajectories([track(.1,700,975),(.133,2,[(841,939,.95),(705,998,.94)]),track(.166,846)]))
assert len(a)==2,a
assert not list(refine._trajectories([track(.1,720,998),track(.13,720,975),track(.16,720,939)]))
assert len(refine.align([1,1],[(1.9,1,.92)]))==1
assert len(refine.align([2,3],[(7,1,.92),(10,2,.94)]))==2
assert len(refine.align([2],[(12,1,.95)]))==0
assert len(refine.align([i/5 for i in range(1200)],[(i/5+.05,i,1) for i in range(1200)]))==1200
print('PASS simultaneous rows, persistent and rising row, slow network, long uninterrupted event sequence')

class Process:
    def __init__(self,done=True,code=None,t=11.9):
        self.stdout=io.BytesIO((json.dumps(dict(t=t,events=[dict(k='kill',t=6)]))+'\n'+('{"done":true}\n' if done else '')).encode())
        self.code=code
    def poll(self):return self.code
    def terminate(self):self.code=1
    def wait(self,timeout=None):
        if self.code is None:raise subprocess.TimeoutExpired('detector',timeout)
        return self.code

with tempfile.TemporaryDirectory(dir=Path(sys.argv[1]).resolve().parent) as tmp:
    root=Path(tmp)
    os.environ['S3STUDIO2_HOME']=str(root/'config')
    db=library.Library(root/'project',offline=True)
    try:
        media=root/'sample.mp4'
        media.write_bytes(b'local file for stub')
        i=db.enqueue(media)
        db.update(i,status='错误',meta=dict(duration=12,archive=dict(status='done')))
        sid=db.star(i,1)
        moved=db.event(i,'kill',3,ev='manual')
        db.write("update events set t=3.7 where id=?",moved)
        removed=db.event(i,'removed_kill',4)
        db.save(sid,state='keep',note='keep')
        copy=db.write("insert into files(path,stamp,status,progress,meta,error) select path,stamp,status,progress,meta,error from files where id=?",i)
        db.event(copy,'kill',3)
        assert [r['id'] for r in db.jobs_list()]==[i] and db.duplicate_errors(i)==[copy]
        assert db.duplicate_errors(copy)==[]
        assert db.enqueue(media,retry=True)==db.retry_analysis(copy)==i
        assert db.retry_analysis(i)==db.retry_analysis(i)==i
        assert len(db.jobs_list())==1
        for proc in (Process(done=False),Process(code=1),Process(t=0)):
            try:
                with patch.object(library.subprocess,'Popen',return_value=proc):db.scan(i,media,False)
            except RuntimeError:pass
            else:raise AssertionError('invalid detector success')
            assert proc.poll() is not None and not db.running
            db.rescans[i]=[]
        proc=Process()
        with patch.object(library.subprocess,'Popen',return_value=proc):
            assert db.scan(i,media,False)==11.9 and proc.poll() is not None
        db.rescans[i]=[('kill',v,1,'') for v in (3,4,6,6)]
        with patch.object(library,'refine',return_value=({0:(3,3,1),1:(4,4,1),3:(11,11,1)},[])):
            db.finish(i,media,db.job(i)['meta'])
        assert db.job(i)['status']=='已完成'
        assert [e['t'] for e in db.visible_events(i) if e['k']=='kill']==[3.7,11]
        assert db.query('select k from events where id=?',removed)[0]['k']=='removed_kill'
        assert db.clips(i)[-1]['a']==2 and db.clips(i)[0]['choice']['note']=='keep'
        prior=db.visible_events(i)
        assert db.retry_analysis(i)==i
        db.rescans[i]=[('kill',1,1,'')]
        db.cancel(i)
        assert db.visible_events(i)==prior and not db.rescans
        print('PASS no final ack, failed exit, teardown stall, retry, manual moves, deletions, stars, late pre-roll and cancellation')
    finally:db.db.close()
