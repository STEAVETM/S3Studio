"""Native-PTS checks against the moving squid or octopus icon and its two backing edges."""
import sys, os, math
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'lib'))
import av,cv2,numpy as np
cv2.setNumThreads(1)
from feed_geometry import _hud,icon_rows
from occlusion import Recovery
def describe(path):
    with av.open(str(path)) as c:
        v=c.streams.video[0]
        from effects import stream_rate
        rate=stream_rate(v) or 60
        duration=float(v.duration*v.time_base) if v.duration else (c.duration or 0)/1e6
        return dict(rate=str(rate),tb=str(v.time_base),first=v.start_time or 0,
                    duration=duration,tracks=len(c.streams.audio),codec=v.codec_context.name,
                    width=v.width,height=v.height)
def read_frames(path,lo,hi):
    with av.open(str(path)) as c:
        v=c.streams.video[0]
        v.codec_context.thread_count=3
        v.codec_context.thread_type='AUTO'
        base=v.start_time or 0
        tb=float(v.time_base)
        c.seek(max(base,int(base+max(0,lo-.2)/tb)),stream=v,backward=True)
        for fr in c.decode(v):
            if fr.pts is None:continue
            t=(fr.pts-base)*tb
            if t<lo-.0001:continue
            if t>hi+.0001:return
            yield fr,t
# Detection and feed times have separate clocks. A late card must still have
# visual evidence of its own. Never merge notifications by a time threshold.
MAX_LAG=8.0
MAX_LEAD=2.65

def _trajectories(frames):
    active=[]
    settled=[]
    for t,pts,hits in frames:
        rows=list(hits)
        # A settled card keeps its x, even when pushed up one row. Reserve
        # those continuations before associating points with new slide-ins.
        fixed=[r for r in rows if r[0]>=716]
        rows=[r for r in rows if r[0]<716 or not any(-74<=r[1]-py<=4 and t-pt<.09 for pt,py in settled)]
        settled=[(t,r[1]) for r in fixed]
        for track in active[:]:
            start,last,x,y,score,initial,origin,emitted=track
            if t-last>.09 or t-start>.19:
                active.remove(track)
                continue
            possible=[r for r in rows if -22<=r[0]-x<=365 and -74<=r[1]-y<=5]
            if not possible:continue
            # Older rows move up. A fresh bottom row must never be consumed
            # by a track already above it, even when both share the same x.
            r=min(possible,key=lambda a:abs(a[1]-y)+abs(a[0]-x)*.05)
            rows.remove(r)
            track[1:5]=[t,r[0],r[1],max(score,r[2])]
            if not emitted and r[0]-initial>=32 and track[4]>.79:
                yield (round(start,6),origin,round(track[4],3))
                # Keep consuming the rest of this same animation. At 60 fps
                # the icon may still be far left after its first two frames.
                track[7]=True
        for x,y,score in rows:
            # New cards enter below the stack. A texture between two occupied
            # rows cannot start a new slide, even if the upper row only comes
            # into the search area on the next (wide tracking) frame.
            if x<716 and 969<=y<=1003 and not any(py>=y-4 for _,py,_ in fixed):
                active.append([t,t,x,y,score,x,pts,False])

def detect(frames,stop=lambda:False,progress=None,recovery=None):
    def candidates():
        follow=-1
        tick=sample=-1
        for t,pts,hud in frames:
            if stop():raise InterruptedError()
            if progress and t>=tick:
                progress(t)
                tick=t+.5
            if recovery is not None and t>=sample-.0001:
                recovery.observe(t,pts,hud)
                sample=(math.floor(t*10+.001)+1)/10
            tracking=t<=follow
            rows=list(icon_rows(hud,tracking=tracking,calibration=True))
            if any(x<716 and y>=969 for x,y,_ in rows):
                # On the first trigger an older card can already be above the
                # narrow strip. Include it now so its next step stays reserved.
                if not tracking:rows=list(icon_rows(hud,tracking=True,calibration=True))
                follow=t+.20
            yield t,pts,rows
    # A slide already visible in the first source frame started outside our
    # evidence. Track its tail so it cannot start again, but do not emit it.
    # This is source time, not the start of each sparse calibration window.
    return sorted(peak for peak in _trajectories(candidates()) if peak[0]>0)

def slides(path,lo,hi,stop=lambda:False,progress=None,*,recovery=None):
    frames=((t,fr.pts,_hud(fr)) for fr,t in read_frames(path,max(0,lo),hi))
    return detect(frames,stop,progress,recovery)

def align(raw,peaks,lead=MAX_LEAD,lag=MAX_LAG,offset=.1):
    # Sparse ordered assignment. A prefix trajectory and a raw observation
    # may each be used once in the entire recording, across window boundaries.
    from bisect import bisect_left,bisect_right
    times=[p[0] for p in peaks]
    tree=[(0,0,-1)]*(len(peaks)+1)
    links=[]
    def best(end):
        state=(0,0,-1)
        while end>0:
            state=max(state,tree[end])
            end-=end&-end
        return state
    for i,t in enumerate(raw):
        lo=bisect_left(times,t-lead)
        hi=bisect_right(times,t+lag)
        # Descending updates prevent reusing this raw event for a second row.
        for j in range(hi-1,lo-1,-1):
            count,score,parent=best(j)
            links.append((i,j,parent))
            state=(count+1,score-abs(t-times[j]-offset),len(links)-1)
            n=j+1
            while n<len(tree):
                tree[n]=max(tree[n],state)
                n+=n&-n
    node=best(len(peaks))[2]
    result={}
    while node>=0:
        i,j,node=links[node]
        result[i]=j
    return result

def windows(times):
    start=end=None
    for t in sorted(times):
        left=max(0,t-MAX_LEAD-.20)
        if start is None or left>end+.8:
            if start is not None:yield start,end
            start=left
        end=t+MAX_LAG+.25
    if start is not None:yield start,end

def refine(path,raw,stop=lambda:False,*,progress=None,duration=None,hints=(),
           observed=None,maps=(),recovered=None):
    peaks=[]
    recovery=Recovery() if observed is None else observed[1]
    # No OCR prerequisite. Adjacent coarse hints share a single decode pass.
    spans=[]
    candidates=list(windows(raw))+[(max(0,t-.8),t+.32) for t in hints]
    if raw:
        candidates.extend((max(0,a-.6),b+.7) for a,b in maps if 0<b-a<=4.6)
    for a,b in sorted(candidates):
        if duration:b=min(b,duration)
        if b<=a:continue
        if spans and a<=spans[-1][1]+.8:
            spans[-1]=(spans[-1][0],max(spans[-1][1],b))
        else:spans.append((a,b))
    total=sum(max(0,b-a) for a,b in spans)
    done=0
    if progress and total:progress(0)
    cursor=0
    for a,b in spans:
        if b<=a:continue
        if stop():raise InterruptedError()
        def advance(t):
            progress((done+max(0,min(t,b)-a))/total)
        if observed is None:
            peaks.extend(slides(path,a,b,stop,advance if progress else None,recovery=recovery))
        else:
            trajectory=observed[0]
            while cursor<len(trajectory) and trajectory[cursor][0]<=b+.0001:
                if trajectory[cursor][0]>=a-.0001:peaks.append(trajectory[cursor])
                cursor+=1
        done+=b-a
        if progress:progress(done/total)
    additional=recovery.recover(raw,peaks if observed is None else observed[0],maps)
    if recovered is not None:recovered.extend(additional)
    peaks=sorted(peaks+additional)
    matches=align(raw,peaks)
    used=set(matches.values())
    return {i:peaks[j] for i,j in matches.items()},[p for j,p in enumerate(peaks) if j not in used]
