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
