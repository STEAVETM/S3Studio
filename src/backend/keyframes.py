"""Per-parameter tracks on normalized output time, shared by edits and rendering."""
from bisect import bisect_right
from functools import lru_cache
from operator import itemgetter
import math

import effects

MOTION = dict(x=(-200,200), y=(-200,200), rotate=(-360,360), scale=(1,500), opacity=(0,100))
COLOR = dict(brightness=(0,200), contrast=(0,200), saturation=(0,200), hue=(-180,180))
CROP = dict.fromkeys(('cropLeft','cropRight','cropTop','cropBottom'),(0,100))
SOUND = dict(gain=(-60,12), fadeIn=(0,7200), fadeOut=(0,7200))
SPEED = (.5,2)
SWITCHES = tuple('fx.'+i+'.enabled' for i in effects.IDS if i not in ('rife2x','nameMask'))
LIMITS = dict(**MOTION, **COLOR, **CROP, **SOUND, speed=SPEED)
LIMITS.update(('fx.'+i+'.value',bounds) for i,bounds in effects.VALUE_RANGES.items())
LIMITS.update((f'fx.{i}.{name}',(spec['min'],spec['max']))
              for i,params in effects.PARAMETERS.items() for name,spec in params.items())
LIMITS.update((name,(0,1)) for name in SWITCHES)
TRIGGERS = tuple('fx.'+i+'.trigger' for i in effects.TRIGGER_IDS)
LIMITS.update((name,(0,100)) for name in TRIGGERS)
_time = itemgetter('t')
_STEP_EPS = 1e-12  # Timeline subtraction can put an exact switch just after the sample.


def validate_tracks(tracks):
    if type(tracks) is not dict or tracks.keys()-LIMITS.keys():
        raise ValueError('关键帧参数名称无效')
    for name,points in tracks.items():
        if name in TRIGGERS and type(points) is list and not points:
            continue  # Armed but silent, e.g. after splitting before the first event.
        if type(points) is not list or not 1<=len(points)<=100:
            raise ValueError(name+' 需要 1 至 100 个关键帧')
        low,high=LIMITS[name]
        previous=-1
        for point in points:
            if type(point) is not dict or point.keys()!={'t','value'}:
                raise ValueError(name+' 关键帧须包含 t 和 value')
            t,v=point['t'],point['value']
            if type(t) not in (int,float) or not 0<=t<=1 or t<=previous:
                raise ValueError(name+' 关键帧时间须在 0 至 1 之间并严格递增')
            if type(v) not in (int,float) or not low<=v<=high or name in SWITCHES and v not in (0,1):
                raise ValueError(name+' 关键帧数值无效')
            previous=t


def validate(clip,asset):
    tracks=clip.get('keyframes',{})
    validate_tracks(tracks)
    for name in tracks:
        if name=='speed':continue
        effect=name.split('.')[1] if name.startswith('fx.') else None
        if effect and not any(fx['id']==effect for fx in clip.get('effects',())):
            raise ValueError('请先添加对应效果，再设置关键帧')
        if name in SOUND or effect in effects.AUDIO_IDS:
            if not asset.get('hasAudio',asset['kind']=='audio') or asset['kind']=='image':
                raise ValueError('声音关键帧需要有声素材')
            continue
        if clip['track'] not in effects.VISUAL_TRACKS or asset['kind']=='audio':
            raise ValueError('画面关键帧只用于 V1 至 V5 的视频和图片，或 S1 上的字幕')


def value(clip,name,u,default):
    """Sample one time or a NumPy array. Legacy linked motion supplies missing channels."""
    points=clip.get('keyframes',{}).get(name)
    if name in TRIGGERS and points is not None:
        return _pulse(points,u,clip['duration'])
    field='value'
    if not points and name in MOTION:
        points=clip.get('keys')
        field=name
    if not points:return default
    stepped=name in SWITCHES
    if stepped:u=u+_STEP_EPS
    if getattr(u,'ndim',0):
        import numpy as np
        times=[p['t'] for p in points]
        values=[p[field] for p in points]
        if stepped:
            return np.asarray(values)[np.maximum(np.searchsorted(times,u,side='right')-1,0)]
        return np.interp(u,times,values)
    i=bisect_right(points,u,key=_time)
    if i==0:return points[0][field]
    a=points[i-1]
    if i==len(points) or stepped:return a[field]
    b=points[i]
    return a[field]+(b[field]-a[field])*((u-a['t'])/(b['t']-a['t']))


def _pulse(points,u,span):
    """A hit restarts the release. No interpolation or hold before the first hit."""
    rate=60*span/effects.TRIGGER_FRAMES
    if getattr(u,'ndim',0):
        import numpy as np
        if not points:return np.zeros_like(u,dtype=float)
        times=np.array([p['t'] for p in points])
        i=np.searchsorted(times,u+_STEP_EPS,side='right')-1
        level=np.clip(1-(u-times[i])*rate,0,1)
        return np.where(i>=0,np.array([p['value'] for p in points])[i]*level**2,0)
    i=bisect_right(points,u+_STEP_EPS,key=_time)
    if not i:return 0.
    point=points[i-1]
    return point['value']*min(1,max(0,1-(u-point['t'])*rate))**2


def strength(clip,fx,u):
    prefix='fx.'+fx['id']+'.'
    amount=value(clip,prefix+'value',u,effects.strength(fx))
    if prefix+'trigger' in clip.get('keyframes',{}):
        amount*=value(clip,prefix+'trigger',u,0)/100
    return amount


def beat_keys(clip,op):
    """Bake an editable one-shot into ordinary value curves in sequence time."""
    if clip['track'] not in effects.VISUAL_TRACKS:
        raise ValueError('请选中一个视频或图片片段')
    at,span=clip['at'],clip['duration']
    t=op['time']
    if not at-1e-6<=t<=at+span+1e-6:
        raise ValueError('请先将播放头移到选中片段内')
    # The out point is exclusive. Include its last displayed frame instead.
    first=math.ceil(at*60-1e-7)
    last=math.ceil((at+span)*60-1e-7)-1
    frame=min(last,max(first,math.floor(t*60+.5)))
    u=min(1.,max(0.,(frame/60-at)/span))
    left=max(0.,u-op.get('attack',3)/(60*span))
    right=min(1.,u+op.get('release',10)/(60*span))
    style=op.get('style','punch')
    weights={'beatZoom':.60,'shake':.24,'flash':.30} if style=='punch' else {style:1.}
    stack=list(clip.get('effects',[]))
    curves=dict(clip.get('keyframes',{}))
    for ident,weight in weights.items():
        fx=next((f for f in stack if f['id']==ident),None)
        if fx is None:
            fx=dict(id=ident,enabled=True,value=0)
            stack.append(fx)
        if not value(clip,'fx.'+ident+'.enabled',u,fx['enabled']):
            raise ValueError('踩点涉及的效果在此处已停用，请先启用该效果')
        name='fx.'+ident+'.value'
        old=curves.get(name,[])
        # Interpolate the unmodified value at the boundaries. Preserve all
        # surrounding keys and update only an existing peak at this frame.
        eps=min(1e-6,.01/(60*span))
        points=[p for p in old if abs(p['t']-u)>eps]
        for edge in (left,right):
            if abs(edge-u)<=eps or any(abs(p['t']-edge)<=eps for p in points):continue
            points.append(dict(t=edge,value=value(clip,name,edge,effects.strength(fx))))
        points.append(dict(t=u,value=round(weight*op.get('strength',100),4)))
        if len(points)>100:raise ValueError('这条强度曲线会超过 100 个关键帧，请先拆分片段')
        curves[name]=sorted(points,key=_time)
    validate_tracks(curves)
    clip.update(effects=stack,keyframes=curves)


@lru_cache(maxsize=128)
def _profile(knots):
    """Cumulative trapezoid areas at the knots. The last area is mean speed."""
    if knots[0][0]>0:knots=((0,knots[0][1]),)+knots
    if knots[-1][0]<1:knots+=((1,knots[-1][1]),)
    times,rates=zip(*knots)
    area=[0.]
    for i in range(1,len(times)):
        area.append(area[-1]+(times[i]-times[i-1])*(rates[i-1]+rates[i])*.5)
    return times,rates,tuple(area)


def _curve(clip,name):
    points=clip.get('keyframes',{}).get(name)
    if points:return _profile(tuple((p['t'],p['value']) for p in points))
    return None


def duration(clip):
    profile=_curve(clip,'speed')
    average=profile[2][-1] if profile else clip.get('speed',1)
    return (clip['z']-clip['a'])/average


def _integrate(profile,u,default):
    if getattr(u,'ndim',0):
        import numpy as np
        u=np.clip(np.asarray(u,dtype=np.float64),0,1)
        if not profile:return default*u
        times,rates,area=map(np.asarray,profile)
        i=np.clip(np.searchsorted(times,u,side='right')-1,0,len(times)-2)
    else:
        if u<=0:return 0.
        if u>=1:return profile[2][-1] if profile else default
        if not profile:return default*u
        times,rates,area=profile
        i=bisect_right(times,u)-1
    delta=u-times[i]
    frac=delta/(times[i+1]-times[i])
    return area[i]+delta*(rates[i]+.5*frac*(rates[i+1]-rates[i]))


def integral(clip,name,u,default):
    """Area under a continuous track from 0 to u, in normalized output time."""
    return _integrate(_curve(clip,name),u,default)


def source_offset(clip,u):
    """Source seconds since a, adjusted for the integrated speed curve."""
    span=clip['z']-clip['a']
    profile=_curve(clip,'speed')
    if not profile:return _integrate(None,u,span)
    return span*(_integrate(profile,u,1)/profile[2][-1])


def split_points(points,u,boundary):
    """Preserve both sides of the cut. Full tracks already hold outside their last knot."""
    left=[dict(p,t=p['t']/u) for p in points if p['t']<u]
    right=[dict(p,t=(p['t']-u)/(1-u)) for p in points if p['t']>u]
    if len(left)<100:left.append(dict(boundary,t=1))
    if len(right)<100:right.insert(0,dict(boundary,t=0))
    return left,right


def split_tracks(clip,u):
    left,right={},{}
    for name,points in clip.get('keyframes',{}).items():
        if name in TRIGGERS:
            # Events belong to one half only. A synthesized curve boundary
            # here would create an extra hit on both sides of the cut.
            left[name]=[dict(p,t=p['t']/u) for p in points if p['t']<u-_STEP_EPS]
            right[name]=[dict(p,t=max(0.,(p['t']-u)/(1-u))) for p in points if p['t']>=u-_STEP_EPS]
            continue
        cut=u
        if name in SWITCHES:
            i=bisect_right(points,u+_STEP_EPS,key=_time)
            if i and 0<points[i-1]['t']<1 and points[i-1]['t']>=u-_STEP_EPS:
                cut=points[i-1]['t']
        boundary={'value':value(clip,name,u,None)}
        left[name],right[name]=split_points(points,cut,boundary)
    return left,right
