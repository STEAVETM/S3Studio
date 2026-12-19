"""Non-destructive timeline model. Commands are shared between the desktop and MCP."""
import bisect, copy, datetime, hashlib, json, math, threading, uuid, zlib
from contextlib import closing
from pathlib import Path
import disk_guard
from functools import lru_cache
import catalog, editor, effects, keyframes, captions, environment
from library import MEDIA, fingerprint
from refine import av

TRACKS=effects.TRACKS
VISUAL=effects.VISUAL_TRACKS
CUTS=effects.TRANSITIONS
IDENTITY=dict(x=0,y=0,rotate=0,scale=100,opacity=100)
MOTION=dict(t=(0,1),**keyframes.MOTION)
RANGES=dict(a=(0,1e8),z=(0,1e8),speed=keyframes.SPEED,overlap=(0,3),**keyframes.SOUND,**keyframes.COLOR,**keyframes.CROP)
DEFAULTS=dict(speed=1,reverse=False,gain=0,fadeIn=0,fadeOut=0,brightness=100,contrast=100,saturation=100,
              hue=0,transition='cut',overlap=0,keys=[dict(t=0,**IDENTITY)],effects=[],keyframes={},**dict.fromkeys(keyframes.CROP,0))
LIBRARY_FOLDER='素材库'
PUBLIC_FIELDS='id name folder kind duration a z hasAudio job music width height rate tags gameMode selection vfr alpha caption'.split()
AUDIO_EXT={'.mp3','.flac','.wav','.m4a','.ogg','.opus','.aac'}
IMAGE_EXT={'.png','.jpg','.jpeg','.webp','.bmp'}
VIDEO_EXT={'.mp4','.m4v','.mov','.webm','.mkv'}
STOCK=Path(__file__).resolve().parent/'stock'
EPS=1e-6

def init(db):
    db.mediaRevision=0
    db.db.executescript("""
    CREATE TABLE IF NOT EXISTS assets(id TEXT PRIMARY KEY, data TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS sequences(id INTEGER PRIMARY KEY, parent INTEGER, created TEXT, label TEXT, body BLOB);
    """)

def uid():return uuid.uuid4().hex[:16]

def entry(p,sig,meta,kind,**extras):
    span=float(meta['duration'])
    if not math.isfinite(span) or span<1/30:raise ValueError('素材时长无效')
    data=dict(id='f'+uid(),name=p.name,folder='导入素材',kind=kind,path=str(p),stamp=sig,a=0,
              z=4 if kind=='image' else span,duration=span,hasAudio=bool(meta.get('tracks',False)))
    data.update({k:meta[k] for k in ['width','height','rate','vfr','alpha'] if k in meta})
    data.update(extras)
    return data

def _video_info(container, stream, rate):
    # Inspect timestamps, not decoded pixels. Decode just enough packets to obtain
    # the existing first-frame check. The renderer guards later per-frame gaps.
    inspect_rate=effects.supported_rate(rate)
    pts=[];first=None
    for i,packet in enumerate(container.demux(stream)):
        if packet.pts is not None:
            pts.append(packet.pts)
        if first is None:
            frames=packet.decode()
            if frames:first=frames[0]
        if first is not None and (not inspect_rate or i>=95):
            break
    if first is None:raise ValueError('无法读取视频素材')
    # Native VP8/VP9 decoding can discard WebM alpha. Check the container flag too.
    alpha=(any(c.is_alpha for c in first.format.components) or
           any(k.lower()=='alpha_mode' and v=='1' for k,v in stream.metadata.items()))
    vfr=False
    if inspect_rate and len(pts)>1 and stream.time_base:
        # B-frames arrive in decoding order. Drop the open reorder window at the
        # sample boundary. A coarse time base can alternate floor/ceil tick counts.
        pts.sort()
        if len(pts)>=96:pts=pts[:-16]
        step=1/(float(rate)*float(stream.time_base))
        # Match the render worker's 2 ms tolerance for capture-clock jitter.
        jitter=.002/float(stream.time_base)
        lo,hi=min(math.floor(step+1e-6),step-jitter),max(math.ceil(step-1e-6),step+jitter)
        vfr=any(not lo<=b-a<=hi or b<=a for a,b in zip(pts,pts[1:]))
    return dict(alpha=alpha,vfr=vfr)

def probe(path, *, recording=False):
    p=Path(path).resolve(strict=True)
    ext=p.suffix.lower()
    supported=MEDIA if recording else AUDIO_EXT|VIDEO_EXT|IMAGE_EXT
    if not p.is_file() or ext not in supported:
        raise ValueError('请选择视频、音频或静态图片')
    sig=fingerprint(p)
    with p.open('rb') as f,av.open(f,options={'protocol_whitelist':'pipe'}) as c:
        meta={'tracks':len(c.streams.audio)}
        if ext in AUDIO_EXT:
            if not meta['tracks']:raise ValueError('所选文件不包含声音')
            kind='audio';s=c.streams.audio[0]
        else:
            if not c.streams.video:raise ValueError('所选文件没有视频画面')
            s=c.streams.video[0]
            kind='image' if ext in IMAGE_EXT else 'video'
            if not 0<s.cctx.width*s.cctx.height<=4096*4096:raise ValueError('画面尺寸无效或过大')
            rate=effects.stream_rate(s)
            meta.update(width=s.cctx.width,height=s.cctx.height)
            if rate:meta['rate']=str(rate)
            if kind=='video':meta.update(_video_info(c,s,rate))
        meta['duration']=3600 if kind=='image' else float(s.duration*s.time_base) if s.duration else (c.duration or 0)/1e6
        if kind!='video' and next(c.decode(s),None) is None:raise ValueError('无法读取素材')
    return entry(p,sig,meta,kind)

@lru_cache(maxsize=64)
def _legacy_video(path,stamp):
    # Existing recordings and assets predate vfr/alpha metadata. Probe only on
    # explicit effect attachment, never when opening a project or polling a view.
    try:current=probe(path,recording=True)
    except OSError as e:raise ValueError('无法读取原始视频，请检查素材后重试') from e
    if current['stamp']!=stamp:raise ValueError('素材已变化，请重新导入')
    return current

def register(db,data):
    if data.get('kind')=='video' and not data.get('job'):
        import managed_media
        managed_media.keep_original(Path(data['path']))
    db.write('insert or ignore into assets values(?,?)',data['id'],json.dumps(data,ensure_ascii=False),progress_only=True)
    if data['folder']=='导入素材':db.mediaRevision+=1

def import_local(db,paths,*,from_stock=False,ink=None):
    # Bundle updates may replace files (and modify their timestamps). Keep a
    # project-owned copy of each selected stock asset, never a dependency on
    # the installed version. Ordinary user-selected files stay in place.
    batch=[probe(p) for p in paths]
    if ink is not None and (not from_stock or len(batch)!=1 or not Path(batch[0]['path']).is_relative_to(STOCK)):
        raise ValueError('只有内置武器图标支持换色')
    created=[]
    with db.guard:
        try:
            with catalog.atomic(db):
                added=False
                for item in batch:
                    path=Path(item['path'])
                    if not path.is_relative_to(STOCK):
                        if from_stock:
                            item['id']='personal'+hashlib.sha256((str(path)+'|'+str(item['stamp'])).encode('utf8')).hexdigest()[:32]
                            item['folder']='内置素材'
                        register(db,item)
                        continue
                    import stock_media
                    raw=stock_media.colored(path,ink) if ink is not None else path.read_bytes()
                    info=stock_media.metadata(path)
                    if info:
                        variant=' · '+ink.upper() if ink and ink!='#000000' else ''
                        item.update(name=info['name']+variant+path.suffix,alpha=True)
                    check_file(item)
                    ident='stock'+hashlib.sha256(raw).hexdigest()[:32]
                    target=db.home/'内置素材'/(ident+path.suffix.lower())
                    item.update(id=ident,folder='内置素材',path=str(target))
                    added|=_register_file(db,item,raw,created)
                restore_media(db,[m['id'] for m in batch])
                result=view(db)
                if from_stock and batch:result['stockAsset']=batch[0]['id']
        except BaseException:
            for path in created:path.unlink(missing_ok=True)
            raise
        if added or from_stock:db.mediaRevision+=1
        return result

def import_recording(db,job):
    with catalog.atomic(db):
        j=db.job(job)
        if j['status']!='已完成':raise ValueError('请先完成录像分析')
        m=entry(Path(j['path']),j['stamp'],j['meta'],'video',job=job,id='j'+str(job))
        check_file(m);register(db,m)
        return public(m)

def public(m):
    data={k:m[k] for k in PUBLIC_FIELDS if k in m}
    if 'rate' in data:data['rate']=effects.asset_rate(m)
    # Translate old saved entries on read. IDs and timeline history are immutable.
    if data.get('folder')=='粗剪素材':data['folder']=LIBRARY_FOLDER
    if 'tags' in data:data['tags']=list(data['tags'])
    return data

def _file_issue(path,stamp):
    try:
        if not path.is_file():return '文件不存在'
        if fingerprint(path)!=stamp:return '文件已变化'
    except OSError:return '无法读取文件'
    return ''

def check_file(m):
    p=Path(m['path'])
    reason=m.get('offline') or _file_issue(p,m['stamp'])
    if reason:raise ValueError('素材缺失 · '+m['name']+'（'+reason+'）')
    return p

def refresh_media(db,force=False):
    """Check each physical file once, outside the project lock. Never decode video here."""
    with db.guard:
        revision=db.mediaRevision
        rows=db.query('select data from assets')
        songs=db.query('select data from soundtracks')
        before={} if force else getattr(db,'sourceStats',{})
    files={}
    for row in rows:
        m=json.loads(row['data'])
        files[m['id']]=(m['path'],m['stamp'])
    for row in songs:
        m=json.loads(row['data'])
        path=db.home/'音乐'/m['id']/('source'+m['ext'])
        files['m'+m['id']]=(str(path),m['stamp'])
    checked,stats={},{}
    for key in set(files.values()):
        name,stamp=key
        p=Path(name)
        try:
            s=p.stat()
            signature=(s.st_size,s.st_mtime_ns,s.st_ctime_ns,s.st_ino)
            if before.get(key)!=signature:
                issue=_file_issue(p,stamp)
                if issue:
                    checked[key]=issue
                    continue
            stats[key]=signature
        except FileNotFoundError:checked[key]='文件不存在'
        except OSError:checked[key]='无法读取文件'
    missing={ident:checked[key] for ident,key in files.items() if key in checked}
    with db.guard:
        if db.mediaRevision==revision:
            db.sourceStats=stats
            db.sourceIssues=missing
    return dict(issues=missing,mediaRevision=revision)

def relink(db,d,paths):
    """The desktop picker supplies the only allowed path. Keep the existing clip IDs."""
    if not paths:return change(db,dict(action='get'))
    if len(paths)!=1:raise ValueError('请选择一份原始素材')
    ident=d.get('asset')
    with db.guard:
        rows=db.query('select data from assets where id=?',ident)
        if not rows:raise ValueError('请将原文件恢复至原位置')
        old=json.loads(rows[0]['data'])
    if old.get('job') or old.get('caption') or not _file_issue(Path(old['path']),old['stamp']):
        raise ValueError('此素材无需重新链接，或需要恢复到原位置')
    new=probe(paths[0])
    def identity(stamp):
        size,_,tag=stamp.split('-',2)
        return size,tag
    if (new['kind']!=old['kind'] or identity(old['stamp'])!=identity(new['stamp'])
            or new['duration']+EPS<old['z']):
        raise ValueError('所选文件与原素材不匹配，请选择移动前的同一份文件')
    with catalog.atomic(db):
        if view(db)['revision']!=d.get('revision') or db.query('select data from assets where id=?',ident)!=rows:
            raise ValueError('工程已变化，请刷新后再链接')
        check_file(new)
        if old['kind']=='video':
            import managed_media
            managed_media.keep_original(Path(new['path']))
        old.update(path=new['path'],stamp=new['stamp'])
        db.write('update assets set data=? where id=?',json.dumps(old,ensure_ascii=False),ident,progress_only=True)
        db.mediaRevision+=1
    refresh_media(db)
    with db.guard:return view(db)

def _require_in_bin(db,ident):
    if ident in db.pref('hiddenBin',[]):raise ValueError('素材缺失 · 已从项目移除')

def asset_path(db,ident):
    _require_in_bin(db,ident)
    rows=db.query('select data from assets where id=?',ident)
    if rows:return check_file(json.loads(rows[0]['data']))
    if ident.startswith('m'):return editor.path_for(db,editor.music(db,ident[1:]))
    raise ValueError('素材未登记')

def bin_thumbnail(db,ident):
    _require_in_bin(db,ident)
    # Resolve the registered range here. The UI cannot submit paths or seek
    # outside a saved selection. Verify the file even when its art is cached.
    rows=db.query('select data from assets where id=?',ident)
    if not rows:raise ValueError('素材未登记')
    m=json.loads(rows[0]['data'])
    path=check_file(m)
    if m['kind']=='video':
        import public_media
        return public_media.thumb(str(path),m['stamp'],'video',m['a'],m['z']),'image/jpeg'
    if m['kind']!='image':raise ValueError('音频使用波形预览')
    return _image_thumb(str(path),m['stamp']),'image/png'

@lru_cache(maxsize=48)
def _image_thumb(path,stamp):
    from refine import cv2
    with av.open(path) as container:
        frame=next(container.decode(video=0))
        if frame.width*frame.height>4096*4096:raise ValueError('图片尺寸超过上限')
        scale=min(1,384/frame.width,216/frame.height)
        data=frame.reformat(width=max(1,round(frame.width*scale)),height=max(1,round(frame.height*scale)),format='bgra').to_ndarray()
    # The title/character layers may occupy only a small part of an otherwise
    # transparent 1080p canvas. Frame their visible content in the bin only.
    x,y,w,h=cv2.boundingRect(cv2.threshold(data[:,:,3],8,255,cv2.THRESH_BINARY)[1])
    if w and h:data=data[max(0,y-2):y+h+2,max(0,x-2):x+w+2]
    ratio=min(1,192/data.shape[1],108/data.shape[0])
    if ratio<1:data=cv2.resize(data,(max(1,round(data.shape[1]*ratio)),max(1,round(data.shape[0]*ratio))),interpolation=cv2.INTER_AREA)
    ok,raw=cv2.imencode('.png',data)
    if not ok:raise ValueError('图片缩略图生成失败')
    return raw.tobytes()

def peaks(db,ident):
    _require_in_bin(db,ident)
    rows=db.query('select data from assets where id=?',ident)
    if not rows:raise ValueError('请先登记音频')
    m=json.loads(rows[0]['data'])
    if m['kind']!='audio':raise ValueError('这里只读取纯音频波形')
    path=check_file(m)
    folder=db.home/'波形'/catalog.revision([m['id'],m['stamp']])
    target=folder/'peaks.bin'
    if not target.is_file():
        disk_guard.check(folder)
        folder.mkdir(parents=True,exist_ok=True)
        editor.analyse(path,folder)
    return target.read_bytes()

def rough(db,content=None,strict=True):
    jobs,_,seq=content or catalog.contents(db)
    by_job={j['id']:j for j in jobs}
    source=[];settings=editor.mix(db);incomplete=[]
    for i,x in enumerate(seq):
        j=by_job[x['job']]
        if j['status']!='已完成' or not x['usable']:
            if strict:raise ValueError('请先完成入选录像分析并检查入出点')
            incomplete.append(x['id'])
            continue
        tag=str(x['count'])+'K' if x['count'] else '标星'
        if x['kind']=='star' and x['count']:tag='标星 · '+tag
        title=x['choice'].get('note') or x['choice'].get('tag') or j['name']
        ident='r'+str(x['id'])+'-'+catalog.revision([x['a'],x['z'],j['stamp']])[:12]
        source.append(entry(Path(j['path']),j['stamp'],j['meta'],'video',id=ident,job=x['job'],origin=x['id'],
                            folder=LIBRARY_FOLDER,a=x['a'],z=x['z'],name=f'{i+1:02d}  {tag} · {title}',
                            gameMode=x.get('gameMode','')))
    base=catalog.revision([[a['id'] for a in source],settings,incomplete])
    return source,settings,base,len(incomplete)

def all_assets(db,source,clips):
    assets={m['id']:m for m in source}
    for rec in db.query('select data from soundtracks order by rowid desc'):
        m=json.loads(rec['data']);p=db.home/'音乐'/m['id']/('source'+m['ext'])
        a=entry(p,m['stamp'],dict(duration=m['duration'],tracks=1),'audio',id='m'+m['id'],music=m['id'],folder='配乐',name=m['name'])
        assets[a['id']]=a
    used={x['asset'] for x in clips}
    for rec in db.query("select data from assets where id not like 'r%' order by rowid desc"):
        a=json.loads(rec['data']);assets[a['id']]=a
    for missing in sorted(used-assets.keys()):
        r=db.query('select data from assets where id=?',missing)
        if not r:raise ValueError('工程中存在丢失的素材引用')
        a=json.loads(r[0]['data']);a['folder']='历史引用';assets[missing]=a
    return assets

def make(m,track='V1',at=0,ident=None,**changes):
    x=dict(id=ident or uid(),asset=m['id'],track=track,at=at,a=m['a'],z=m['z'],**copy.deepcopy(DEFAULTS))
    if changes.get('transition') in effects.CENTERED:
        changes.setdefault('overlap',effects.DEFAULT_DURATIONS[changes['transition']])
    x.update(changes);return x

def db_gain(value):
    return max(-60,20*math.log10(max(.001,value)))

def auto_item(m,mix):
    return make(m,ident='c'+m['id'],gain=db_gain(mix['gameGain']) if mix['music'] else 0)

def assemble(source,settings,base,assets):
    clips=[auto_item(m,settings) for m in source]
    if settings['music'] and clips:
        m=assets['m'+settings['music']]
        # A rough-cut music bed follows the selected footage. Once on the
        # fine timeline its out point is independent like any other clip.
        length=min(m['duration']-settings['offset'],sum(x['z']-x['a'] for x in clips))
        d=min(settings['fade'],length/2)
        clips.append(make(m,'A2',ident='bgm',a=settings['offset'],z=settings['offset']+length,gain=db_gain(settings['musicGain']),fadeIn=d,fadeOut=d))
    return dict(clips=clips,muted=['A2'] if settings['mute'] else [],locked=[],base=base,origins=[m['origin'] for m in source],dirty=False)

def value(v,limits):
    if type(v) not in (float,int) or not limits[0]<=v<=limits[1]:raise ValueError('剪辑参数越界')
    return v

def edge_duration(x,side):
    edge=x.get(side)
    return edge['duration'] if edge and edge.get('enabled',True) else 0

def validate_item(x,m):
    if not isinstance(x.setdefault('reverse',False),bool) or (x['reverse'] and m['kind']=='image'):
        raise ValueError('倒放仅适用于视频或音频')
    x.setdefault('effects',[])
    x.setdefault('keyframes',{})
    for field in keyframes.CROP:x.setdefault(field,0)
    effects.validate(x,m)
    keyframes.validate(x,m)
    for k,limits in RANGES.items():value(x[k],limits)
    value(x['at'],(0,1e8))
    if x['track'] not in TRACKS or x['track']=='A1':raise ValueError('A1 由 V1 原声联动，请使用独立音轨 A2 或 A3')
    if x['track']=='S1' and not m.get('caption'):raise ValueError('S1 仅支持字幕和文字，请使用「文字」添加')
    if x['track'] in VISUAL:
        if m['kind']=='audio':raise ValueError('纯音频请放入 A2 或 A3')
    elif any(x[field] for field in keyframes.CROP):raise ValueError('裁切仅适用于 V1 至 V5 的视频或图片')
    elif not m['hasAudio']:raise ValueError('该素材不含声音')
    if x['transition'] not in CUTS:raise ValueError('未知转场')
    if x['track']!='V1' and x['transition']!='cut':raise ValueError('入转场只用于 V1')
    duration=keyframes.duration(x)
    if x['z']>m['duration']+EPS or duration<1/30-EPS:
        raise ValueError('区间越界或片段短于 1/30 秒')
    for side in ('edgeIn','edgeOut'):
        if x.get(side) is None:
            x.pop(side,None)
            continue
        if x['track'] not in VISUAL:raise ValueError('单片转场仅适用于画面轨道')
        edge=x[side]
        if (type(edge) is not dict or edge.keys()-{'kind','duration','enabled'}
                or edge.get('kind') not in CUTS or edge['kind']=='cut' or type(edge.get('enabled',True)) is not bool):
            raise ValueError('请选择有效的单片转场')
        value(edge.get('duration'),(.05,10))
    if edge_duration(x,'edgeIn')+edge_duration(x,'edgeOut')>duration+EPS:
        raise ValueError('片头和片尾转场总时长不能超过片段长度')
    keys=x['keys']
    if not isinstance(keys,list) or not 1<=len(keys)<=100:raise ValueError('动效需要 1 至 100 个关键帧')
    last=-1
    for key in keys:
        if not isinstance(key,dict) or key.keys()!=MOTION.keys():raise ValueError('动效参数不完整')
        for k,bounds in MOTION.items():value(key[k],bounds)
        if key['t']<=last:raise ValueError('关键帧时间须递增')
        last=key['t']
    return duration

def layout(p,assets):
    # Recompute derived positions in one pass. Source timestamps are never quantized to display fps.
    master=p.setdefault('masterLimiter',effects.MASTER_DEFAULT.copy())
    if type(master) is not dict or master.keys()!={'enabled','value'} or type(master['enabled']) is not bool:
        raise ValueError('请指定总线限幅开关及阈值')
    value(master['value'],effects.VALUE_RANGES['limiter'])
    if len(p['clips'])>2000:raise ValueError('单条时间线最多 2000 个片段')
    lanes={t:[] for t in TRACKS}
    for x in p['clips']:
        m=assets.get(x['asset'])
        if not m:raise ValueError('素材已变化，请刷新素材区')
        x['duration']=validate_item(x,m)
        lanes[x['track']].append(x)
    seconds=0
    for track,items in lanes.items():
        if track!='V1':items.sort(key=lambda x:x['at'])
        prev=None;end=0
        for x in items:
            if track=='V1':
                if not prev:x['transition']='cut'
                if x['transition']=='cut':x['overlap']=0
                elif edge_duration(x,'edgeIn') or edge_duration(prev,'edgeOut'):
                    raise ValueError('同一切口不能同时添加双片转场和单片转场')
                elif (x['overlap']<.05 or effects.coverage(x)>
                      min(x['duration']-edge_duration(x,'edgeOut'),
                          prev['duration']-effects.coverage(prev)-edge_duration(prev,'edgeIn'))+EPS):
                    raise ValueError('转场至少需要 0.05 秒，且不能超出片段或与相邻转场交叉')
                x['at']=max(0,end-effects.overlap(x))
            elif x['at']<end-EPS:raise ValueError(track+' 同轨片段不能重叠，请调整位置')
            end=x['at']+x['duration'];prev=x
        seconds=max(seconds,end)
    p['clips']=[x for t in TRACKS for x in lanes[t]]
    p['seconds']=seconds
    return p

def interp(keys,t):
    hi=bisect.bisect_right([k['t'] for k in keys],t)
    a=keys[max(0,hi-1)];b=keys[min(hi,len(keys)-1)]
    f=(t-a['t'])/(b['t']-a['t']) if a!=b else 0
    return {k:a[k]+f*(b[k]-a[k]) for k in IDENTITY}

def split(x,t,outgoing=0):
    duration=keyframes.duration(x)
    d=t-x['at'];u=d/duration
    if (not 0<u<1 or d<effects.coverage(x)+edge_duration(x,'edgeIn')-EPS or
            duration-d<outgoing+edge_duration(x,'edgeOut')-EPS):
        raise ValueError('请把播放头放在片段内部，并避开转场')
    y=copy.deepcopy(x)
    y.update(id=uid(),at=t,transition='cut',overlap=0,fadeIn=0)
    offset=keyframes.source_offset(x,u)
    x['keyframes'],y['keyframes']=keyframes.split_tracks(x,u)
    # Only the outside boundaries retain fades and single-sided transitions.
    for side,audio,edge in ((x,'fadeOut','edgeOut'),(y,'fadeIn','edgeIn')):
        side['keyframes'].pop(audio,None)
        side.pop(edge,None)
    if x.get('reverse'):x['a']=y['z']=x['z']-offset
    else:x['z']=y['a']=x['a']+offset
    x['fadeOut']=0
    x['keys'],y['keys']=keyframes.split_points(x['keys'],u,interp(x['keys'],u))
    x['duration'],y['duration']=keyframes.duration(x),keyframes.duration(y)
    return y

def operate(p,assets,ops,*,text_layer=None):
    from toolkit import check,FINE_OPS
    check(ops,FINE_OPS)
    for op in ops:
        kind=op['op'];clips=p['clips']
        if kind in ('text','srt'):
            if not text_layer:raise ValueError('文字需要保存到工程')
            _text_op(p,assets,op,text_layer)
            continue
        if kind=='resetAllTransitions':
            # One command for the whole timeline, even beyond the batch
            # command limit. Check every affected track before mutating.
            targets=[c for c in clips if c['track'] in VISUAL and
                     (c['transition']!='cut' or c.get('edgeIn') or c.get('edgeOut'))]
            if not targets:raise ValueError('序列中没有转场')
            for c in targets:
                if c['track'] in p['locked'] or c['track']=='V1' and 'A1' in p['locked']:
                    raise ValueError('请先解锁 '+c['track']+' 及关联轨道')
            for c in targets:
                c.update(transition='cut',overlap=0)
                c.pop('edgeIn',None);c.pop('edgeOut',None)
            continue
        if kind=='master':
            p['masterLimiter']=op['masterLimiter'].copy()
            continue
        if kind=='track':
            track=op['track']
            if op.keys()-{'op','track','mute','lock'} or len(op)<3:raise ValueError('请指定轨道开关')
            for k,field in [('mute','muted'),('lock','locked')]:
                if k in op:
                    p[field]=[t for t in TRACKS if op.get(k) and t==track or t in p[field] and t!=track]
            continue
        changes={k:v for k,v in op.items() if k in RANGES or k in ('reverse','keys','keyframes','transition','effects','edgeIn','edgeOut')}
        if kind=='add':
            m=assets.get(op['asset'])
            if not m:raise ValueError('请从素材区选择素材')
            x=make(m,op['track'],op.get('at',0),**changes)
        else:
            x=next((v for v in clips if v['id']==op.get('id')),None)
            if not x:raise ValueError('片段不存在或已移除')
        t=x['track']
        if t in p['locked'] or t=='V1' and 'A1' in p['locked']:raise ValueError('请先解锁 '+t+' 及关联轨道')
        if kind in ('add','move'):
            if kind=='move':clips.remove(x)
            if t=='V1':
                if 'at' in op:raise ValueError('V1 采用 index 排序')
                idx=op.get('index',sum(c['track']==t for c in clips))
                if idx>sum(c['track']==t for c in clips):raise ValueError('插入位置超出主轨')
                clips.insert(idx,x)
            else:
                if 'index' in op:raise ValueError('自由轨请用 at 指定成片时间')
                x['at']=op.get('at',0);clips.append(x)
        elif kind=='beatKeys':
            layout(p,assets)
            keyframes.beat_keys(x,op)
        elif kind=='set':
            if not changes:raise ValueError('请指定要修改的参数')
            if changes.get('transition') in effects.CENTERED and changes['transition']!=x['transition']:
                changes.setdefault('overlap',effects.DEFAULT_DURATIONS[changes['transition']])
            x.update(changes)
            if 'effects' in changes and 'keyframes' not in changes:
                installed={fx['id'] for fx in x['effects']}
                x['keyframes']={k:v for k,v in x.get('keyframes',{}).items()
                                if not k.startswith('fx.') or k.split('.')[1] in installed}
        elif kind=='remove':clips.remove(x)
        elif kind=='split':
            layout(p,assets);clips=p['clips']
            index=clips.index(x)+1
            outgoing=effects.coverage(clips[index]) if index<len(clips) and clips[index]['track']=='V1' else 0
            clips.insert(index,split(x,op['time'],outgoing))
        # Validate the result before the next op, allowing grouped free-track moves to swap positions.
        if kind in ('add','set'):
            m=assets[x['asset']]
            validate_item(x,m)
            if changes.get('transition','cut')!='cut' and next(c for c in clips if c['track']=='V1') is x:
                raise ValueError('主轨第一段没有上一段，无法添加入转场')
            if changes.get('overlap',0)>0 and t!='V1':
                raise ValueError('入转场只用于 V1')
            if (any(fx['id']=='rife2x' for fx in changes.get('effects',()))
                    and ('vfr' not in m or 'alpha' not in m)):
                effects.validate(x,_legacy_video(m['path'],m['stamp']))
        if kind=='move' and not ('index' in op or 'at' in op):raise ValueError('请指定目标位置')
    p['dirty']=True
    layout(p,assets)

def head(db):return db.pref('fineHead',0)
def versions(db):
    return db.query('select id,parent,created,label from sequences order by id desc limit 80')
def read(db,i):
    rows=db.query('select parent,body from sequences where id=?',i)
    if not rows:raise ValueError('找不到这个精剪版本')
    return rows[0]['parent'],json.loads(zlib.decompress(rows[0]['body']))
def save(db,p,label):
    data=zlib.compress(json.dumps(p,ensure_ascii=False,separators=(',',':')).encode(),2)
    i=db.write('insert into sequences(parent,created,label,body) values(?,?,?,?)',head(db),datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),label[:160],data,progress_only=True)
    db.setpref('fineHead',i);db.setpref('fineRedo',[])
    return i
def token(db,version,base):
    data=[getattr(db,'project_id',''),version,base]
    epoch=db.pref('fragmentRevision',0)
    if epoch:data.append(epoch)
    return catalog.revision(data)
def restore_media(db,ids):
    hidden=set(db.pref('hiddenBin',[]))
    restored=hidden.intersection(ids)
    if restored:db.setpref('hiddenBin',sorted(hidden-restored))
    return restored

def bin_key(m):
    # Rough-cut sources get new asset IDs after a trim or fragmentation.
    # The originating event still identifies the same selection.
    if m['id'].startswith('r') and m.get('origin') is not None:return 'pick:'+str(m['origin'])
    return m['id']

def view(db,private=False,as_rough=False,content=None):
    i=0 if as_rough else head(db)
    src,mix,base,incomplete=rough(db,content,strict=not i)
    parent,p=read(db,i) if i else (0,None)
    assets=all_assets(db,src,p['clips'] if p else [])
    if not p:p=assemble(src,mix,base,assets)
    layout(p,assets)
    used={x['asset'] for x in p['clips']}
    hidden=set() if as_rough else set(db.pref('hiddenBin',[])).intersection(assets)
    names=db.pref('binNames',{}) if not as_rough else {}
    issues=getattr(db,'sourceIssues',{})
    media=[]
    for ident,m in assets.items():
        removed=ident in hidden
        if ident not in used and (private or removed):continue
        item=m.copy() if private else dict(public(m),hiddenFromBin=removed)
        name=names.get(bin_key(m))
        if name and name!=item['name']:
            if not private:item['defaultName']=item['name']
            item['name']=name
        if removed:item['offline']='已从项目移除'
        elif not private and ident in issues:item['offline']=issues[ident]
        media.append(item)
    return dict(**p,assets=media,version=i,revision=token(db,i,base),changed=p['base']!=base,incomplete=incomplete,
                hiddenCount=len(hidden),canUndo=bool(parent),canRedo=bool(db.pref('fineRedo',[])),versions=[] if private else versions(db))

def _freeze_pixels(m,x,u,mode):
    """Read the native presentation at the sampling instant, never a RIFE prediction."""
    from refine import cv2, np
    from render_video import _decode
    from render_mask import FeedMask, paint
    offset=keyframes.source_offset(x,u)
    target=max(x['a'],x['z']-offset-.0011) if x.get('reverse') else x['a']+offset
    check_file(m)
    mask=FeedMask(mode)
    chosen=None
    # The same stream clock, WebM alpha decoder and tick tolerance as export.
    # Warm up the smart mask's short history for fading notification rows.
    with closing(_decode(m,max(0,target-.12),threading.Event())) as frames:
        for t,frame,_,tol,_ in frames:
            if t>=x['z']-1e-8 or t>target+tol:break
            if not 0<frame.width*frame.height<=4096*4096:
                raise ValueError('定格画面尺寸无效或过大')
            boxes=mask.boxes(frame,t) if t>=target-.25 else ()
            chosen=t,frame,boxes
    if not chosen:raise ValueError('定格位置没有可读取的原始画面')
    t,frame,boxes=chosen
    if mode!='off' and t<target-.25:boxes=mask.boxes(frame,t)
    alpha=frame.format.name=='pal8' or any(c.is_alpha for c in frame.format.components)
    space=frame.colorspace
    if space in (0,2) and not frame.format.is_rgb:space=1 if frame.height>=720 else 5
    image=frame.reformat(format='bgra' if alpha else 'bgr24',src_colorspace=space,threads=2).to_ndarray()
    if boxes:
        image=image.copy()
        paint(image,boxes)
        if alpha:
            # Never retain glyph outlines in the original alpha channel.
            from render_mask import _rect
            for box in boxes:
                a,b,c,d=_rect(box,frame.width,frame.height)
                image[b:d,a:c,3]=255
    turns=round(frame.rotation/90)%4
    if turns:image=np.ascontiguousarray(np.rot90(image,turns))
    return t,image

def _freeze_asset(db,image,name):
    from refine import cv2
    ok,encoded=cv2.imencode('.png',image)
    if not ok:raise ValueError('定格图片编码失败')
    raw=encoded.tobytes()
    ident='fp'+hashlib.sha256(raw).hexdigest()[:32]
    path=db.home/'定格帧'/(ident+'.png')
    asset=entry(path,'',dict(duration=3600,width=image.shape[1],height=image.shape[0],alpha=image.shape[2]==4),
                'image',id=ident,name=name,folder='定格帧')
    return asset,raw

def _register_file(db,m,raw,created):
    from project import _check
    path=Path(m['path'])
    _check(db.home,directory=True)
    disk_guard.check(path.parent,0 if path.is_file() else len(raw))
    path.parent.mkdir(exist_ok=True)
    _check(path.parent,directory=True)
    row=db.query('SELECT data FROM assets WHERE id=?',m['id'])
    if row:
        existing=json.loads(row[0]['data'])
        if existing['path']!=str(path):raise ValueError('工程素材标识冲突')
        _check(path)
        check_file(existing)
        return False
    saved=_check(path,optional=True)
    if saved:
        if saved.st_size!=len(raw) or path.read_bytes()!=raw:
            raise ValueError('同名文件已存在且内容不同，请检查工程目录')
    else:
        with path.open('xb') as f:
            created.append(path)
            f.write(raw)
    m['stamp']=fingerprint(path)
    register(db,m)
    return True

def _freeze_look(x,u):
    """Keep a still editable. Evaluate motion and timed effects once, excluding sound."""
    from render_video import _animate, _CLIP_FX
    def sample(name,base):return keyframes.value(x,name,u,base)
    look={k:sample(k,x[k]) for k in (*keyframes.COLOR,*keyframes.CROP)}
    pose={k:sample(k,v) for k,v in interp(x['keys'],u).items()}
    stack=[];filters=[]
    for fx in x['effects']:
        ident=fx['id']
        if ident in effects.AUDIO_IDS or ident in ('nameMask','rife2x'):continue
        if ident in _CLIP_FX:
            stack.append(fx)
            continue
        prefix='fx.'+ident+'.'
        item=dict(fx,enabled=bool(sample(prefix+'enabled',fx['enabled'])))
        for field in ('value',*effects.PARAMETERS[ident]):
            if prefix+field in x['keyframes']:item[field]=sample(prefix+field,None)
        if prefix+'trigger' in x['keyframes']:item['value']=keyframes.strength(x,fx,u)
        filters.append(item)
    if stack:_animate(x,stack,pose,u*x['duration'],u)
    for k,(lo,hi) in keyframes.MOTION.items():pose[k]=min(hi,max(lo,pose[k]))
    return dict(**look,keys=[dict(t=0,**pose)],effects=filters)

def _freeze(db,d,agent):
    import environment, toolkit
    toolkit.validate('freeze_frame',{k:v for k,v in d.items() if k not in ('action','op','job')})
    last=d.get('last',False)
    insert=d.get('insert',True)
    duration=d.get('duration',2)
    if not last and 'time' not in d:raise ValueError('请指定定格时间，或选择片尾定格')
    def guard():
        if agent and not (db.autopilot and db.pref('agents',False)):
            raise ValueError('需要启用本次全权剪辑模式')
    with db.guard:
        guard()
        snap=view(db,private=True)
        if d['revision']!=snap['revision']:raise ValueError('版本已变化，请刷新后重新定格')
    p={k:snap[k] for k in ('clips','locked','muted','base','origins','dirty','masterLimiter')}
    clips=p['clips']
    assets={m['id']:m for m in snap['assets']}
    x=next((x for x in clips if x['id']==d['id']),None)
    if not x or x['track'] not in VISUAL or assets[x['asset']]['kind']!='video':
        raise ValueError('请选择画面轨道中的视频片段')
    track=x['track']
    if insert and (track in p['locked'] or track=='V1' and 'A1' in p['locked']):
        raise ValueError('请先解锁该画面轨道及关联原声')
    end=x['at']+x['duration']
    time=end if last else d['time']
    if time<x['at']-EPS or time>end+EPS:raise ValueError('请把播放头移到所选视频内')
    time=max(x['at'],min(end,time))
    u=1 if time==end else (time-x['at'])/x['duration']
    at=clips.index(x)
    nxt=clips[at+1] if at+1<len(clips) and clips[at+1]['track']==track else None
    preference=environment.preferences()['mask']
    mode='smart' if preference=='off' and effects.enabled(x,'nameMask') else preference
    source=assets[x['asset']]
    t,image=_freeze_pixels(source,x,u,mode)
    image_asset,raw=_freeze_asset(db,image,'定格 · '+source['name']+f' · {t:.3f}s')
    still_id=''
    if insert:
        original=copy.deepcopy(p) if not snap['version'] else None
        assets[image_asset['id']]=image_asset
        still=make(image_asset,track,time,z=duration,**_freeze_look(x,u))
        still_id=still['id']
        if u==0:
            if x['transition']!='cut':raise ValueError('请避开片头转场再插入定格')
            if track!='V1':x['at']+=duration
            clips.insert(at,still)
        elif u<1:
            right=split(x,time,effects.coverage(nxt) if nxt else 0)
            right['at']+=duration
            clips[at+1:at+1]=[still,right]
        else:
            clips.insert(at+1,still)
        p['dirty']=True
        layout(p,assets)
    # Decode outside the database lock. Check the project and authorisation again
    # before publishing either the files or the single undoable timeline change.
    created=[]
    with db.guard:
        try:
            with catalog.atomic(db):
                guard()
                src,_,base,_=rough(db,strict=not snap['version'])
                if token(db,head(db),base)!=snap['revision']:raise ValueError('定格期间版本已变化，请刷新后重试')
                check_file(source)
                if environment.preferences()['mask']!=preference:
                    raise ValueError('遮挡设置已变化，请重新定格')
                added=_register_file(db,image_asset,raw,created)
                if insert:
                    for m in src:
                        if not db.query('SELECT 1 FROM assets WHERE id=?',m['id']):register(db,m)
                    if original:save(db,original,'粗剪自动导入')
                    save(db,p,'插入定格帧')
                result=view(db)
        except BaseException:
            for path in created:path.unlink(missing_ok=True)
            raise
        if added:db.mediaRevision+=1
    return dict(result,frozenAsset=image_asset['id'],frozenClip=still_id,
                frozenTime=t,frozenMask=mode)

def _text_op(p,assets,op,text_layer):
    clips=p['clips']
    if 'id' in op:
        x=next((c for c in clips if c['id']==op['id']),None)
        if not x or not assets[x['asset']].get('caption'):raise ValueError('请选择文字或字幕片段')
        if op.keys()-{'id','op','text','format','duration'} or len(op)==2:
            raise ValueError('编辑文字时仅传 id 及文字、样式或时长')
        if x['track'] in p['locked']:raise ValueError('请先解锁 '+x['track'])
        prior=assets[x['asset']]['caption']
        fmt={**prior['format'],**op.get('format',{})}
        x['asset']=text_layer(op.get('text',prior['text']),fmt,x['track'])
        if 'duration' in op:
            x['z']=x['a']+(x['z']-x['a'])*op['duration']/keyframes.duration(x)
        validate_item(x,assets[x['asset']])
        return
    batch=op['op']=='srt'
    track='S1' if batch else op.get('track')
    if not track or not batch and 'text' not in op:raise ValueError('请指定文字内容和目标轨道')
    if track in p['locked']:raise ValueError('请先解锁 '+track)
    rows=captions.cues(op['srt']) if batch else [(0,1000*op.get('duration',3),op['text'],1)]
    if len(clips)+len(rows)>2000:raise ValueError('单条时间线最多 2000 个片段')
    for start,end,text,_ in rows:
        ident=text_layer(text,op.get('format',{}),track)
        clips.append(make(assets[ident],track,op.get('at',0)+start/1000,z=(end-start)/1000))


def _edit_captions(db,d,agent):
    """Plan the entire edit before rasterization. Publish immutable PNGs and a
    single undoable sequence only if the project and access grant still match."""
    def guard():
        if agent and not (db.autopilot and db.pref('agents',False)):
            raise ValueError('需要启用本次全权剪辑模式')
    with db.guard:
        guard()
        version=head(db)
        src,mix,base,_=rough(db,strict=not version)
        if d.get('revision')!=token(db,version,base):raise ValueError('版本已变化，请重新读取精剪和粗剪后再操作')
        p=read(db,version)[1] if version else None
        assets=all_assets(db,src,p['clips'] if p else [])
    if not version:
        p=layout(assemble(src,mix,base,assets),assets)
        original=copy.deepcopy(p)
    pending={}
    def layer(text,fmt,track):
        caption=captions.definition(text,fmt,track=='S1')
        folder='字幕' if track=='S1' else '文字'
        key=json.dumps([folder,caption],sort_keys=True,ensure_ascii=False).encode()
        ident='txt'+hashlib.sha256(key).hexdigest()[:32]
        if ident not in assets:
            path=db.home/folder/(ident+'.png')
            assets[ident]=pending[ident]=entry(path,'',dict(duration=3600,width=1920,height=1080,alpha=True),
                'image',id=ident,name=' '.join(caption['text'].split())[:80],folder=folder,caption=caption)
        elif ident not in pending:
            check_file(assets[ident])
        return ident
    operate(p,assets,d['ops'],text_layer=layer)
    used={c['asset'] for c in p['clips']}
    images={}
    total=0
    for ident,m in pending.items():
        if ident in used:
            images[ident]=captions.png(m['caption'])
            total+=len(images[ident])
            if total>192*1024*1024:raise ValueError('文字图片占用过大，请分批导入')
    created=[]
    with db.guard:
        try:
            with catalog.atomic(db):
                guard()
                src,_,current,_=rough(db,strict=not version)
                if d['revision']!=token(db,head(db),current):raise ValueError('导入期间版本已变化，请刷新后重试')
                for m in src:
                    if not db.query('SELECT 1 FROM assets WHERE id=?',m['id']):register(db,m)
                for ident,raw in images.items():_register_file(db,pending[ident],raw,created)
                if not version:save(db,original,'粗剪自动导入')
                save(db,p,d.get('title') or '编辑文字')
                result=view(db)
        except BaseException:
            for path in created:path.unlink(missing_ok=True)
            raise
        if images:db.mediaRevision+=1
    return result


def change(db,d,*,agent=False):
    action=d['action']
    if action=='captionPreview':return captions.preview(d)
    if action=='edit' and isinstance(d.get('ops'),list) and any(
            isinstance(op,dict) and op.get('op') in ('text','srt') for op in d['ops']):
        return _edit_captions(db,d,agent)
    if action=='freeze':return _freeze(db,d,agent)
    if action=='mediaStatus' and not agent:return refresh_media(db,force=d.get('force') is True)
    if action in ('open','get','binRestore'):refresh_media(db,force=d.get('rescan') is True)
    if action=='get':
        with db.guard:return view(db)
    with catalog.atomic(db):
        i=head(db);src,mix,base,incomplete=rough(db,strict=not i or action in ('reset','append'))
        if (action!='open' or 'revision' in d) and d.get('revision')!=token(db,i,base):
            raise ValueError('版本已变化，请重新读取精剪和粗剪后再操作')
        if not agent and action=='binRename':
            ident=d.get('asset')
            clips=read(db,i)[1]['clips'] if i else []
            item=all_assets(db,src,clips).get(ident)
            if not item or ident in db.pref('hiddenBin',[]):raise ValueError('未找到项目素材')
            key=bin_key(item)
            names=db.pref('binNames',{})
            default=item['name']
            if names.get(key,default)!=d.get('previous'):raise ValueError('素材名称已变化，请刷新重试')
            name=environment.media_name(d.get('name'),default)
            if name==default:names.pop(key,None)
            else:names[key]=name
            db.setpref('binNames',names)
            db.mediaRevision+=1
            return view(db)
        if not agent and action in ('binRemove','binRestore'):
            hidden=set(db.pref('hiddenBin',[]))
            if action=='binRemove':
                if not any(m['id']==d.get('asset') for m in view(db)['assets']):raise ValueError('未找到素材')
                hidden.add(d['asset'])
            elif d.get('asset'):hidden.discard(d['asset'])
            else:hidden.clear()
            db.setpref('hiddenBin',sorted(hidden))
            db.mediaRevision+=1
            return view(db)
        parent,p=read(db,i) if i else (0,None)
        for m in src:
            if not db.query('select 1 from assets where id=?',m['id']):register(db,m)
        assets=all_assets(db,src,p['clips'] if p else [])
        if action=='reset' or (action=='open' and not incomplete and (not i or not p['dirty'] and p['base']!=base)):
            p=assemble(src,mix,base,assets);layout(p,assets)
            save(db,p,'从粗剪重建' if i else '粗剪自动导入')
        elif action=='open':pass
        elif action in ('undo','redo'):
            redo=db.pref('fineRedo',[])
            if action=='undo':
                if not parent:raise ValueError('已到初始版本')
                redo.append(i);target=parent
            else:
                if not redo:raise ValueError('没有可重做的操作')
                target=redo.pop()
            db.setpref('fineHead',target);db.setpref('fineRedo',redo)
        elif action=='restore':
            _,saved=read(db,d['version']);saved['dirty']=True
            save(db,saved,'恢复精剪 #'+str(d['version']))
        else:
            if not i:
                p=assemble(src,mix,base,assets);layout(p,assets)
                save(db,p,'粗剪自动导入')
            if action=='append':
                if set(p['locked'])&{'A1','V1'}:raise ValueError('请先解锁主轨')
                added=[m for m in src if m['origin'] not in p['origins']]
                if not added:raise ValueError('没有新增片段，已保留当前精剪')
                for m in added:
                    x=auto_item(m,mix);x['id']=uid();p['clips'].append(x)
                p['base']=base;p['origins']=sorted(set(p['origins'])|{m['origin'] for m in added});p['dirty']=True
                layout(p,assets);save(db,p,'追加 '+str(len(added))+' 个新片段')
            elif action=='edit':
                operate(p,assets,d['ops']);save(db,p,d.get('title') or '精剪调整')
            else:raise ValueError('未知精剪命令')
        return view(db)
