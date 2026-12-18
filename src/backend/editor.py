"""Local timeline revisions, audio assets and unattended editing. All writes are serialized."""
import os, time, json, datetime, subprocess, uuid, hashlib, math
from pathlib import Path
import disk_guard
import catalog
from library import FF, fingerprint
from refine import av, np

DEFAULTS={'music':'','offset':0,'musicGain':0.8,'gameGain':0.22,'fade':0.35,'mute':False}
def init(db):
    db.autopilot=False
    db.render=None
    db.db.executescript("""
    CREATE TABLE IF NOT EXISTS revisions(id INTEGER PRIMARY KEY,created TEXT,label TEXT,body TEXT);
    CREATE TABLE IF NOT EXISTS soundtracks(id TEXT PRIMARY KEY, data TEXT);
    """)
def music(db,uid):
    if not uid:return None
    rows=db.query('select data from soundtracks where id=?',uid)
    if not rows:raise ValueError('请先从粗剪音乐轴导入这首音乐')
    return json.loads(rows[0]['data'])
def path_for(db,m):
    p=db.home/'音乐'/m['id']/('source'+m['ext'])
    if p.resolve().parent!=(db.home/'音乐'/m['id']).resolve() or fingerprint(p)!=m['stamp']:raise ValueError('音乐文件已变化，请重新导入')
    return p
def tracks(db):
    return [{k:v for k,v in json.loads(r['data']).items() if k not in ('stamp','ext')} for r in db.query('select data from soundtracks order by rowid desc')]
def analyse(path,folder):
    # Stream mono samples in 10 ms blocks. Keep only peaks and onset strengths.
    with path.open('rb') as f,av.open(f,options={'protocol_whitelist':'pipe'}) as c:
        if not set(c.format.name.split(','))&{'mp3','wav','flac','mov','aac','ogg'}:raise ValueError('请选择单个音频文件')
        if not c.streams.audio:raise ValueError('文件不含可解码音频')
        fmt=c.format.name.split(',')[0]
        if (c.duration or 0)>7200e6:raise ValueError('单条配乐最长两小时')
    cmd=[str(FF),'-v','error','-nostdin','-protocol_whitelist','file,pipe','-f',fmt,'-i',str(path),'-vn','-ac','1','-ar','8000','-t','7201','-f','s16le','pipe:1']
    chunks=[];onsets=[];samples=0;last=np.zeros(65,dtype='f');window=np.hanning(80).astype('f')
    with subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,creationflags=0x08000000) as p:
        while block:=p.stdout.read(80*2*400):
            pcm=np.frombuffer(block,'<i2').astype('f')/32768;samples+=len(pcm)
            pcm=np.pad(pcm,(0,(-len(pcm))%80)).reshape(-1,80)
            chunks.append(np.abs(pcm).max(axis=1))
            spec=np.log1p(np.abs(np.fft.rfft(pcm*window,128,axis=1)))
            onsets.append(np.maximum(0,np.diff(spec,axis=0,prepend=last[None])).sum(axis=1))
            last=spec[-1]
        code=p.wait()
    if code or not 4000<=samples<=7200*8000:raise ValueError('请选择 0.5 秒到 2 小时的有效音频')
    peaks=np.concatenate(chunks)
    disk_guard.check(folder,peaks.size)
    (folder/'peaks.bin').write_bytes(np.rint(peaks*255).clip(0,255).astype('uint8').tobytes())
    env=np.concatenate(onsets)
    env=np.maximum(env-env.mean(),0)
    # Estimate pulse on a bounded window, then refine tempo and phase against transients.
    env=env[:18000];energy=float(env@env)
    if energy<1e-4 or len(env)<300:return samples/8000,0.,0.
    score=[(float(env[k:]@env[:-k])/energy,k) for k in range(30,81)]
    if max(score)[0]<.06:return samples/8000,0.,0.
    tempo=max(score)[1]
    spectrum=np.abs(np.fft.rfft(env-env.mean(),n=131072))
    bpm=np.fft.rfftfreq(131072,.01)*60
    band=np.flatnonzero((bpm>=6000/(tempo+1.4))&(bpm<=6000/(tempo-1.4)))
    rate=float(bpm[band[np.argmax(spectrum[band])]])
    period=6000/rate
    phase=np.bincount(np.rint(np.arange(len(env))%period).astype(int),weights=env)
    return samples/8000,round(rate,2),round(float(np.argmax(phase))*.01,3)

def receive(db,stream,size,name,expected=None,agent=False):
    ext=Path(name).suffix.lower()
    if ext not in ('.mp3','.wav','.flac','.m4a','.aac','.ogg','.opus') or not 0<size<=512*1024**2:
        raise ValueError('请选择 512 MB 以内的 MP3、WAV、FLAC、M4A、AAC、OGG 或 Opus 文件')
    disk_guard.check(db.home/'音乐',size)
    uid=uuid.uuid4().hex;folder=db.home/'音乐'/uid;folder.mkdir(parents=True)
    path=folder/('source'+ext)
    try:
        with path.open('xb') as out:
            while size:
                buf=stream.read(min(size,262144))
                if not buf:raise ValueError('导入中断')
                disk_guard.check(folder,len(buf))
                out.write(buf);size-=len(buf)
        duration,bpm,phase=analyse(path,folder)
        info=dict(id=uid,name=Path(name).name[:140],ext=ext,stamp=fingerprint(path),duration=duration,bpm=bpm,phase=phase)
        with catalog.atomic(db):
            if agent and (not db.autopilot or not db.pref('agents',False)):raise ValueError('全权剪辑已关闭')
            if expected is not None:guard(db,expected)
            db.write('insert into soundtracks values(?,?)',uid,json.dumps(info,ensure_ascii=False))
            record(db,'导入配乐前')
            db.setpref('mix',{**DEFAULTS,**db.pref('mixDefaults',{}),'music':uid})
            record(db,'导入配乐 · '+info['name'])
        return {'id':uid,'duration':duration,'bpm':bpm}
    except Exception:
        for p in (path,folder/'peaks.bin'):p.unlink(missing_ok=True)
        folder.rmdir();raise
def mix(db):
    return {**DEFAULTS,**db.pref('mixDefaults',{}),**db.pref('mix',{})}
def update_mix(db,patch,expected=None):
    with catalog.atomic(db):
        content=guard(db,expected) if expected is not None else catalog.contents(db)
        settings=validate_mix(db,patch)
        record(db,'调整配乐前',content)
        db.setpref('mix',settings)
        vid=record(db,'调整配乐',content)
        return dict(version=vid,revision=revision(db,content),mix=settings)
def validate_mix(db,patch):
    allowed=DEFAULTS.keys()
    if not isinstance(patch,dict) or set(patch)-allowed:raise ValueError('无效混音参数')
    value={**mix(db),**patch}
    if type(value['music'])!=str or type(value['mute'])!=bool:raise ValueError('无效混音设置')
    m=music(db,value['music'])
    for k,lo,hi in [('offset',0,max(0,m['duration']-.1) if m else 0),('musicGain',0,1),('gameGain',0,1),('fade',0,10)]:
        if type(value[k]) not in (float,int) or not lo<=value[k]<=hi:raise ValueError('配乐起点、音量或淡化时长越界')
    return value
def snapshot(db,content=None):
    jobs,xs,seq=content or catalog.contents(db)
    order=[x['id'] for x in seq]
    def values(x):
        return {k:x['choice'][k] for k in ('a','z','state','reason','hits') if k in x['choice']}
    changed=[(x,values(x)) for x in xs if x['choice']]
    return dict(order=order,mix=mix(db),cuts=[dict(id=x['id'],job=x['job'],ids=[e['id'] for e in catalog.owned_events(x)],values=v) for x,v in changed if v])
def revision(db,content=None):
    content=content or catalog.contents(db)
    jobs,xs,seq=content
    complete={j['id'] for j in jobs if j['status']=='已完成'}
    return catalog.revision([getattr(db,"project_id",""),snapshot(db,content),[(x['id'],x['weapon'],x.get('gameMode',''),x['choice'],x['kind'],x['first'],x['last'],x['count'],
        [(e['id'],e['t'],e['evidence']) for e in x['events']] if x['kind']=='kill' else []) for x in xs if x['job'] in complete]])
def history(db,limit=50):
    return db.query('select id,created,label from revisions order by id desc limit ?',limit)
def record(db,label,content=None):
    body=json.dumps(snapshot(db,content),ensure_ascii=False,sort_keys=True,separators=(',',':'))
    last=db.query('select id,body from revisions order by id desc limit 1')
    if last and last[0]['body']==body:return last[0]['id']
    return db.write('insert into revisions(created,label,body) values(?,?,?)',datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),label[:180],body,progress_only=True)
def guard(db,expected):
    content=catalog.contents(db)
    if expected!=revision(db,content):raise ValueError('剪辑版本已变化，请重新读取 get_sequence 后再操作')
    return content
def restore(db,version,expected=None):
    with catalog.atomic(db):
        if expected is not None:guard(db,expected)
        row=db.query('select body from revisions where id=?',version)
        if not row:raise ValueError('版本不存在')
        saved=json.loads(row[0]['body'])
        jobs,xs,seq=catalog.contents(db);lookup={x['id']:x for x in xs}
        for c in saved['cuts']:
            x=lookup.get(c['id'])
            if not x or c['job']!=x['job'] or c['ids']!=[e['id'] for e in catalog.owned_events(x)]:
                raise ValueError('标星或分组已改变，请先恢复对应标星或分组')
        target={x['id']:x['values'] for x in saved['cuts']}
        record(db,'回滚前')
        keys=('a','z','state','reason','hits')
        for x in xs:
            if x['id'] in target or any(k in x['choice'] for k in keys):
                values=target.get(x['id'],{})
                db.save(x['id'],**{k:values.get(k) for k in keys})
        db.setpref('sequence',saved['order']);db.setpref('mix',validate_mix(db,saved['mix']))
        rev=record(db,'恢复版本 #'+str(version))
        return {'version':rev,'revision':revision(db),'count':len(saved['order'])}

def plan(db,options,settings,content):
    jobs,xs,_=content
    ready={j['id']:j for j in jobs if j['status']=='已完成'}
    ids=options.get('jobs') or list(ready)
    def eligible(x):
        return (x['job'] in ready and x['job'] in ids and x['kind']=='kill' and x['usable']
            and x['choice'].get('state')!='skip' and x['count']>=options.get('minKills',1)
            and (not options.get('weapon') or x['weapon']==options['weapon'])
            and (not options.get('gameMode') or x.get('gameMode','')==options['gameMode'])
            and all(e['evidence'] in ('slide','manual') for e in x['events']))
    choices=[x for x in xs if eligible(x)]
    choices.sort(key=lambda x:(x['choice'].get('state')=='keep',x['count'],x['tight'],x['score'],-max(x['gaps'] or [0])),reverse=True)
    picks=[];budget=options.get('seconds',60)
    for x in choices:
        dur=x['z']-x['a']
        if dur>budget or any(ready[y['job']]['path']==ready[x['job']]['path'] and max(x['a'],y['a'])<min(x['z'],y['z']) for y in picks):continue
        picks.append(x);budget-=dur
        if len(picks)>=options.get('maxClips',30):break
    if not picks:raise ValueError('当前片长或武器条件下没有符合要求的已核验击倒')
    picks.sort(key=lambda x:(x['count'],x['tight'],x['first']))
    return [dict(id=x['id'],reason='本人提示已核验 · '+str(x['count'])+' 杀'+(' · 紧凑连杀' if x['tight'] else '')) for x in picks]

def apply(db,args,automatic=False):
    with catalog.atomic(db):
        content=guard(db,args['revision'])
        jobs,xs,old=content
        settings=validate_mix(db,args.get('mix',{}))
        items=plan(db,args,settings,content) if automatic else args['items']
        m=music(db,settings['music']);bpm=args.get('bpm') or (m or {}).get('bpm')
        align=args.get('snap',False)
        if align and (not m or not bpm or settings['mute']):raise ValueError('卡点需要选中配乐和有效 BPM，允许手动指定 BPM')
        by_job={j['id']:j for j in jobs if j['status']=='已完成'}
        lookup={x['id']:x for x in xs};seen=set();cuts=[];clock=0
        for item in items:
            x=lookup.get(item['id'])
            if not x or x['id'] in seen or x['job'] not in by_job or x['choice'].get('state')=='skip':
                raise ValueError('只允许不重复、已完成且未跳过的击倒或手动标星')
            j=by_job[x['job']];a=item.get('start',x['a']);z=item.get('end',x['z'])
            first,last=catalog.trim_limits(x)
            hits=dict(catalog.trim_hits(x,a,z))
            if 'hit' in item:hits[str(x['id'])]=item['hit']
            if not 0<=a<=first<=last<z<=j['meta']['duration'] or any(not a<=t<z for t in hits.values()):
                raise ValueError('入出点必须位于原片内并覆盖全部提示与手动命中')
            anchor=hits.get(str(x['id']),first)
            if align:
                phase=args.get('phase',m['phase']);period=60/bpm
                t=settings['offset']+clock+anchor-a
                shift=t-(phase+round((t-phase)/period)*period)
                if 0<=a+shift<=min([first,*hits.values()])-.18:
                    a=round(a+shift,6)
            cuts.append(dict(id=x['id'],a=a,z=z,hits=hits,reason=item.get('reason',''),anchor=round(clock+anchor-a,5)))
            seen.add(x['id']);clock+=z-a
        if automatic and clock>args.get('seconds',60)+.0001:
            raise ValueError('卡点后超过片长预算，请减少镜头数或调大片长')
        for jid in {lookup[y['id']]['job'] for y in cuts}:
            j=by_job[jid]
            if fingerprint(Path(j['path']))!=j['stamp']:raise ValueError('原片已变化，未修改序列')
        before=record(db,'Agent 编辑前',content)
        for x in old:
            if x['id'] not in seen:db.save(x['id'],state=None)
        for item in cuts:
            db.save(item['id'],state='keep',a=item['a'],z=item['z'],hits=item['hits'],reason=item['reason'])
        db.setpref('sequence',[y['id'] for y in cuts]);db.setpref('mix',settings)
        after=record(db,'Agent · '+args['title'])
        return dict(before=before,version=after,revision=revision(db),seconds=round(clock,4),cuts=cuts,beatBPM=bpm if align else None)
