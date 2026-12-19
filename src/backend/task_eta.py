"""Bounded in-memory timing, expressed in wall seconds only when polled."""
from math import ceil, exp, isfinite
import time


class Estimate:
    """One progress domain per phase. Ignore repeats, never persist a clock in a project."""
    def __init__(self,stage):
        self.stage=stage
        self.value=0.
        self.anchor=None
        self.rate=None
        self.interval=0.
        self.last=None

    def advance(self,value):
        if not isfinite(value):return
        value=min(1.,max(0.,value))
        if self.last is not None and value<=self.value:return
        now=time.monotonic()
        self.value=value
        if self.last is not None and now-self.last>self.timeout():
            self.anchor=self.rate=None
        self.last=now
        if self.anchor is None:
            self.anchor=(now,value)
            return
        start,previous=self.anchor
        dt=now-start
        if dt<(.6 if self.rate is not None else 1.5):return
        observed=(value-previous)/dt
        if self.rate is None:self.rate=observed
        else:self.rate+=(observed-self.rate)*(1-exp(-dt/10))
        self.interval=dt
        self.anchor=now,value

    def timeout(self):
        return max(12.,min(60.,self.interval*4))

    def read(self):
        seconds=finish=None
        if self.rate and self.value<1:
            age=max(0.,time.monotonic()-self.last)
            left=(1-self.value)/self.rate-age
            if age<self.timeout() and left>0:
                seconds=ceil(left)
                finish=ceil(time.time()+left)
        return dict(stage=self.stage,progress=self.value,remainingSeconds=seconds,finishAt=finish)


def analysis_steps(duration, *, archive_passes=0, size=0, scan=None, calibrate=True,
                   supplement=False, fps=60):
    """Initial budgets in seconds. Resolve skipped operations before estimating."""
    steps=[]
    mib=size/1048576
    if archive_passes:
        steps.append(('归档校验', max(.1, mib/450)))
        if archive_passes>1:steps.append(('归档复制', max(.1, mib/300)))
    if supplement:
        steps.append(('补扫击倒', max(.5, duration/9)))
    else:
        if scan:
            rate={'gpu':8, 'cpu':6, 'standard':4}[scan]
            steps.append(('识别', 2+duration/rate))
        if calibrate:
            # Native slides run alongside recognition on the single-pass path.
            cost=duration*.0004 if scan in ('cpu','gpu') else duration*.08*min(2,max(.5,fps/60))
            steps.append(('校准', .15+cost))
    steps.append(('写入结果', .25+duration*.0001))
    return steps


class AnalysisEstimate:
    """One monotone job clock. Video position remains independent of work progress."""
    def __init__(self,steps,history,profile):
        self.history=history
        self.profile=profile
        self.value=0.
        self.clock=None
        self.plan(steps)

    def plan(self,steps):
        # A fallback restarts the decoder, never the user's progress bar.
        self.todo=[]
        for stage,seconds in steps:
            key=(stage,self.profile if stage in ('识别','校准') else '')
            self.todo.append((stage,seconds,key,seconds*self.history.get(key,1.)))
        self._begin(0)

    def _begin(self,index):
        self.stage,self.nominal,self.key,self.budget=self.todo[index]
        self.todo=self.todo[index+1:]
        self.anchor=self.value
        self.future=sum(step[3] for step in self.todo)
        self.weight=(1-self.anchor)*self.budget/(self.budget+self.future)
        self.ramp=self.started=time.monotonic()
        self.clock=Estimate(self.stage)
        self.clock.advance(0.)

    def advance(self,stage,fraction):
        if not isfinite(fraction):return
        if self.stage=='归档复核' and stage=='归档校验':stage=self.stage
        if stage!=self.stage or fraction==0 and self.clock.value>0:
            self.learn()
            # A duplicate archive checks the existing copy instead of writing.
            lookup='归档复制' if stage=='归档校验' and stage==self.stage else stage
            index=next((n for n,row in enumerate(self.todo) if row[0]==lookup),None)
            if index is None:
                # A second archive candidate or a late change in archive policy.
                self.todo.insert(0,(stage,self.budget,(stage,''),self.budget))
                index=0
            self._begin(index)
            if lookup!=stage:self.stage='归档复核'
        if self.stage=='识别' and not self.clock.value and fraction>0:
            # The first decoded batch includes startup; measure throughput
            # between actual batches so it isn't charged once per frame.
            self.clock=Estimate(self.stage)
            self.ramp=time.monotonic()
        self.clock.advance(fraction)
        self.value=min(.999,max(self.value,self.anchor+self.weight*self.clock.value))

    def learn(self):
        # Small files are dominated by startup. Only reuse sustained speeds
        # within this process and only for a comparable device and workload.
        elapsed=time.monotonic()-self.started
        if self.clock.value>=.96 and self.nominal>=3 and elapsed>1:
            factor=max(.15,min(12.,elapsed/self.nominal))
            old=self.history.get(self.key,factor)
            self.history[self.key]=.65*old+.35*factor

    def read(self):
        current=self.clock
        age=max(0.,time.monotonic()-current.last)
        seconds=finish=None
        if age<current.timeout():
            budget=self.budget
            if current.rate and current.rate>0:
                # Do not extrapolate model initialization from a handful of frames.
                confidence=min(1.,max(current.value*6,(time.monotonic()-self.ramp-2)/6))
                budget+=confidence*(1/current.rate-budget)
            left=self.future+max(0.,(1-current.value)*budget-age)
            if left>0:
                seconds=ceil(left)
                finish=ceil(time.time()+left)
        return dict(stage=self.stage,progress=self.value,remainingSeconds=seconds,finishAt=finish)
