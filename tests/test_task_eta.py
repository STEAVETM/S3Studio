"""Deterministic ETA clock, work-weight and phase tests. No project required."""
from pathlib import Path
from unittest.mock import patch
import sys
sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
import task_eta,library_export

with patch.object(task_eta.time,'monotonic',return_value=0) as now, patch.object(task_eta.time,'time',return_value=1000):
    t=task_eta.Estimate('识别')
    t.advance(0)
    now.return_value=1
    t.advance(.01)
    assert t.read()['remainingSeconds'] is None
    now.return_value=2
    t.advance(.02)
    assert t.read()==dict(stage='识别',progress=.02,remainingSeconds=98,finishAt=1098)
    now.return_value=4
    t.advance(.02)
    assert t.read()['remainingSeconds']==96
    now.return_value=5
    t.advance(.01)
    assert t.read()['progress']==.02
    now.return_value=15
    assert not t.read()['finishAt']
    now.return_value=20
    t.advance(.03)
    assert not t.read()['finishAt']
    now.return_value=22
    t.advance(.05)
    assert 94<=t.read()['remainingSeconds']<=96
    now.return_value=23
    t.advance(1.)
    assert not t.read()['remainingSeconds']
    assert task_eta.Estimate('校准').read()['remainingSeconds'] is None

assert library_export._weight(dict(clip=True,kind='video',a=120,z=130))==10
assert library_export._weight(dict(clip=True,kind='video',a=0,z=120))==120
assert library_export._weight(dict(clip=False,kind='video',bytes=60000000))>10
assert library_export._weight(dict(clip=False,kind='image',bytes=600))<1
print('PASS warm up, smoothed rate, duplicate samples, stalls, resume, finish, phase reset and batch work')
