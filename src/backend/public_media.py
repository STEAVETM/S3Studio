"""Project-side public library operations, including archive-on-save."""
import functools, threading
from pathlib import Path
import disk_guard
import environment, managed_media, match_items, shared_catalog, shared_import

def _check(db,agent,epoch):
    if db is None:return
    with db.guard:
        if db.stopping.is_set():raise ValueError('工程正在关闭，已取消入库')
        if agent and (epoch!=db.permission_epoch or not db.autopilot
                      or not db.pref('agents') or not db.pref('shared')):
            raise ValueError('素材库授权已失效')

def _archive(db,item,allowed,agent,epoch):
    def cancel():
        _check(db,agent,epoch)
        return False
    with managed_media.publication():
        return managed_media.archive(item['path'],stamp=item['stamp'],allowed=allowed,cancel=cancel)

def checked(db,a,allowed=None):
    ident=a['id']
    if ident.startswith('match-'):item=match_items.get(db,ident)
    else:item=shared_catalog.get(ident,allowed=allowed)
    if item['revision']!=a['revision']:raise ValueError('素材已变化，请刷新后重新选择')
    return item

def save_picks(db,a,allowed,agent):
    import catalog,editor
    ids=a.get('ids')
    if not isinstance(ids,list) or not ids or any(type(i) is not int for i in ids) or len(set(ids))!=len(ids):
        raise ValueError('请勾选入选序列中的片段')
    with db.guard:
        epoch=db.permission_epoch
        _check(db,agent,epoch)
        jobs,_,ordered=editor.guard(db,a.get('revision'))
        recordings={j['id']:j for j in jobs}
        selected=set(ids)
        batch=[]
        for number,x in enumerate(ordered,1):
            if x['id'] not in selected:
                continue
            j=recordings[x['job']]
            if j['status']!='已完成':
                raise ValueError('请等待录像完成分析 · '+j['name'])
            if not x['usable'] or x['z']-x['a']<1/30-1e-6 or x['z']>j['meta']['duration']+.000001:
                raise ValueError('请先校对片段入出点 · '+j['name'])
            kind=('标星' + (' · '+str(x['count'])+'K' if x['count'] else '')) if x['kind']=='star' else str(x['count'])+'K'
            key=catalog.pick_key(db,j,x['id'])
            events=[dict(t=e['t'],raw=e['raw'],evidence=e['evidence'],pts=e['pts'],
                         hit=x['hits'].get(str(e['id']))) for e in x['events']]
            if x['kind']=='star' and x['count']:
                for ev,source in zip(events,x['events']):ev['k']=source['k']
            info=dict(order=number,kind=x['kind'],count=x['count'],match=x['match'],wipe=x['wipe'],
                      weapon=x['weapon'],gameMode=x['gameMode'],note=x['choice'].get('note',''),events=events)
            title=j['meta'].get('displayName') or Path(j['name']).stem
            name=f"{number:02d} · {kind} · {title}"[:160]
            batch.append(dict(key=key,path=j['path'],stamp=j['stamp'],name=name,a=x['a'],z=x['z'],selection=info))
        if len(batch)!=len(ids):
            raise ValueError('入选序列已变化，请重新勾选')
    # Large recordings must never be copied while the project is locked.
    recordings={}
    for pick in batch:
        key=Path(pick['path']),pick['stamp']
        if key not in recordings:
            recordings[key]=_archive(db,pick,allowed,agent,epoch)
        pick['recording']=recordings[key]
    with db.guard:
        _check(db,agent,epoch)
        editor.guard(db,a.get('revision'))
        result=shared_catalog.publish_picks(batch,allowed=allowed)
    managed=sum(r['managed'] for r in recordings.values())
    result.update(copied=sum(r['copied'] for r in recordings.values()),managed=managed,linked=len(recordings)-managed)
    return result

def run(db,action,a,*,allowed=None,agent=False):
    epoch=db.permission_epoch if agent else None
    if agent:
        with db.guard:
            if not db.pref('agents',False) or not db.pref('shared',False):
                raise ValueError('请先在目标窗口的 Agent 面板授权访问素材库')
            if action!='search' and not db.autopilot:raise ValueError('需要本次全权剪辑权限')
    if action=='publishPicks':
        return save_picks(db,a,allowed,agent)
    if action=='search':
        if a.get('kind')=='match':result=match_items.search(db,a)
        else:result=shared_catalog.search(a,allowed=allowed)
        if not agent:
            prefs=environment.preferences()
            path=prefs['sharedFolder']
            result.update(gameModes=list(environment.GAME_MODES),enabledModes=prefs['enabledModes'],autoArchive=prefs['autoArchive'],
                          defaultFolder=path,defaultRoot=next((r['id'] for r in result['roots'] if Path(r['path'])==Path(path)),''))
        return result
    if action=='rename' and not agent and allowed is None:
        return shared_catalog.rename(a['id'],a['revision'],a.get('name'))
    if action=='setRemoved' and not agent and allowed is None:
        return shared_catalog.set_removed(a['id'],a['revision'],a['removed'])
    if action=='import':
        return shared_import.add(db,a['items'],allowed=allowed,agent=agent)
    if action=='inspect':
        return shared_import.inspect(checked(db,a,allowed))
    if action=='publishMatch':
        if not a['id'].startswith('match-'):raise ValueError('请在整局列表选择对局')
        item=shared_import.inspect(checked(db,a,allowed))
        recording=_archive(db,item,allowed,agent,epoch)
        with db.guard:
            _check(db,agent,epoch)
            checked(db,a,allowed)
            return shared_catalog.publish_match(item,recording,allowed=allowed)
    if action=='tag':
        return shared_catalog.tag(a['id'],a['revision'],a['tags'],allowed=allowed,game_mode=a.get('gameMode'))
    if action=='clip':
        item=shared_import.inspect(checked(db,a,allowed))
        if item['kind']!='video' or not item['a']<=a['a']<a['z']<=(item['z'] or item['duration'])+.000001 or a['z']-a['a']<1/30-.000001:
            raise ValueError('入出点超出了当前素材区间')
        recording=_archive(db,item,allowed,agent,epoch)
        _check(db,agent,epoch)
        return shared_catalog.clip(a['id'],a['revision'],a['name'],a['a'],a['z'],a['tags'],
                                   allowed=allowed,game_mode=a.get('gameMode'),recording=recording)
    if action=='refresh' and not agent:
        roots=shared_catalog.search({'limit':1})['roots']
        root=next((r for r in roots if r['id']==a.get('root')),None)
        if not root:raise ValueError('请选择一个素材文件夹')
        return scan(root['path'])
    if action=='default' and not agent:
        p=Path(environment.preferences()['sharedFolder'])
        if not p.is_dir():
            disk_guard.check(p)
            p.mkdir(exist_ok=True,parents=True)
        return scan(p)
    raise ValueError('未知素材库操作')

_scanning=threading.Lock()
def scan(folder):
    if not _scanning.acquire(False):raise ValueError('正在扫描素材，请稍后重试')
    try:return shared_catalog.scan(folder)
    finally:_scanning.release()

@functools.lru_cache(maxsize=48)
def thumb(path,stamp,kind,a,z):
    from refine import av,cv2,read_frames
    if kind=='audio':raise ValueError('音频没有缩略图')
    if kind=='image':
        with av.open(path) as c:frame=next(c.decode(video=0))
    else:
        t=a+min(.35,(z-a)/3) if z and z-a>.1 else a
        # Very short selections and tails can fall between source PTSs. Never
        # show the next clip's first frame in place of the requested range.
        for start in dict.fromkeys((t,a,max(0,a-.25))):
            frames=read_frames(path,start,min(z-1e-6,t+.6) if z else t+.6)
            frame=None
            try:
                for fr,pts in frames:
                    if z and pts>=z:break
                    frame=fr
                    if pts>=a-1e-6:break
            finally:frames.close()
            if frame is not None:break
        if frame is None:raise ValueError('没有可用缩略图')
    ratio=min(320/frame.width,180/frame.height)
    image=frame.reformat(width=max(1,round(frame.width*ratio)),height=max(1,round(frame.height*ratio)),format='bgr24').to_ndarray()
    return cv2.imencode('.jpg',image,[cv2.IMWRITE_JPEG_QUALITY,78])[1].tobytes()
