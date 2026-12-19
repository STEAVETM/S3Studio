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

with patch.object(task_eta.time,'monotonic',return_value=0) as now, patch.object(task_eta.time,'time',return_value=1000):
    steps=task_eta.analysis_steps(3600,archive_passes=2,size=4*1024**3,scan='standard')
    history={}
    total=task_eta.AnalysisEstimate(steps,history,'standard')
    assert total.read()['remainingSeconds']>1200
    values=[]
    for stage in ['归档校验','归档复制','识别','校准','写入结果']:
        for fraction in (0,.1,.4,.8,1):
            now.return_value+=1
            total.advance(stage,fraction)
            current=total.read()
            assert current['stage']==stage
            if stage!='写入结果':assert current['finishAt']>1000
            if stage=='识别' and fraction==1:
                assert current['remainingSeconds']>=288 and current['progress']<.85
            values.append(current['progress'])
    assert values==sorted(values) and max(values)<1 and history
    # A re-used archive verifies its destination. It has no copy phase.
    total=task_eta.AnalysisEstimate(steps,{},'gpu')
    for f in (0,.5,1,0,.5,1):total.advance('归档校验',f)
    assert total.stage=='归档复核'
    total.advance('识别',0)
    total.advance('识别',.6)
    before=total.read()
    total.plan(task_eta.analysis_steps(3600,scan='cpu'))
    assert total.value==before['progress'] and total.read()['remainingSeconds']>=600
    total.advance('识别',.5)
    assert total.value>before['progress']
    now.return_value+=90
    assert total.read()['finishAt'] is None
    total=task_eta.AnalysisEstimate(steps,{},'cpu')
    total.advance('识别',.3)
    assert 0<total.value<.3
    assert [row[0] for row in task_eta.analysis_steps(30,supplement=True)]==['补扫击倒','写入结果']
    assert [row[0] for row in task_eta.analysis_steps(30,calibrate=False,archive_passes=1)]==['归档校验','写入结果']
print('PASS full-job ETA, duplicate archive, skipped work, fallback, no regression, stale clock')
