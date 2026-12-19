"""Derived matches and non-destructive editorial decisions."""
from contextlib import contextmanager
from pathlib import Path
import json, sqlite3, time, hashlib, math
from bisect import bisect_right
import environment, disk_guard

def assign(rows,end):
    spans=[]; current=None
    for e in rows:
        if e['k']=='session_start':
            if current:current['z']=e['t']
            current=dict(b=e['battle'],a=e['t'],z=max(e['t'],end),closed=False,kills=0,multi=0,stars=0,kept=0)
            spans.append(current)
        elif e['k']=='session_end' and current and e['battle']==current['b']:
            current.update(z=e['t'],closed=True)
            current=None
    starts=[s['a'] for s in spans]
    for e in rows:
        if e['battle'] or e['k'] not in ('star','kill'):continue
        n=bisect_right(starts,e['t'])-1
        if n>=0 and e['t']<=spans[n]['z']:e['battle']=spans[n]['b']
    return spans

def owned_events(x):
    """Only these events define the source group and are required on a trim."""
    if 'groupIds' not in x:return x['events']
    ids=set(x['groupIds'])
    return [e for e in x['events'] if e['id'] in ids]

def trim_limits(x):
    events=owned_events(x)
    return events[0]['t'],events[-1]['t']

def trim_hits(x,a,z):
    # A hit calibrated on an included neighbour belongs to this cut only.
    # Trimming it away must not block the original group or change its owner.
    if 'groupIds' not in x:return x['hits']
    ids={str(i) for i in x['groupIds']}
    if a is not None and z is not None:
        ids.update(str(e['id']) for e in x['events'] if a<=e['t']<z)
    return {k:v for k,v in x['hits'].items() if k in ids}

def index(spans,clips):
    lookup={s['b']:s for s in spans}
    for x in clips:
        s=lookup.get(x['b'])
        if s:
            s['kills']+=x['count'];s['stars']+=int(x['kind']=='star')
            s['kept']+=int(x['choice'].get('state')=='keep')
            s['multi']+=int(x['count']>1)
    n=0
    for s in spans:
        s['suspect']=s['closed'] and s['z']-s['a']<10 and s['kills']==0
        if not s['suspect']:n+=1
        s['number']=None if s['suspect'] else n
    for x in clips:x['match']=lookup.get(x['b'],{}).get('number')
    return spans

def ordered(db,clips):
    keep={x['id']:x for x in clips if x['choice'].get('state')=='keep'}
    return [keep.pop(i) for i in db.pref('sequence',[]) if i in keep]+sorted(keep.values(),key=lambda x:(x['job'],x['first']))

def contents(db):
    # Share one immutable view between inspector edits. Fine edits and render ticks
    # do not invalidate the (potentially hours-long) source annotation index.
    with db.guard:
        cached=getattr(db,'_contents',None)
        if cached is not None and cached[0]==db.catalog:return cached[1]
        jobs=db.jobs_list();clips=[]
        for j in jobs:
            j['matches'],items=db.indexed(j['id']);j['num']=len(items)
            clips.extend(items)
        result=(jobs,clips,ordered(db,clips))
        db._contents=(db.catalog,result)
        return result

@contextmanager
def atomic(db):
    with db.guard:
        db.db.execute('begin immediate')
        try:
            yield
            db.db.commit()
        except BaseException:
            db.db.rollback()
            db._contents=None
            raise

def migrate(db,path):
    old=Path(path).resolve()
    if old==db.home/'library.db' or not old.is_file():raise ValueError('请选择旧版的 data/library.db')
    disk_guard.check(db.home,old.stat().st_size)
    src=sqlite3.connect(old.as_uri()+'?mode=ro',uri=True)
    try:
        src.execute('pragma trusted_schema=off')
        src.execute('begin')
        with atomic(db):
            if db.jobs_list():raise ValueError('仅允许向空库迁移，现有记录已保留')
            for table,columns in [('files','id,path,stamp,status,progress,meta,error'),('events','id,job,k,t,raw,battle,side,evidence,pts'),('choices','id,data')]:
                fields=columns.split(',')
                if src.execute("select type from sqlite_schema where name=?",(table,)).fetchone()!=('table',):raise ValueError('旧库结构不符')
                records=src.execute(f'select {columns} from {table}')
                db.db.executemany(f"insert into {table}({columns}) values("+','.join('?' for x in fields)+')',records)
            for j in db.jobs_list():
                if not Path(j['path']).is_absolute() or j['path'].startswith('\\\\') or Path(j['path']).suffix.lower() not in ('.mp4','.mkv','.mov','.m4v','.flv','.ts','.webm'):raise ValueError('旧库中存在非本地视频')
                db.indexed(j['id'])
            db.write("update files set status='中断',error='迁移时分析未完成' where status in ('排队','识别中','录制中','校准中','等封装')")
            gap=src.execute("select value from preferences where key='gap'").fetchone()
            if gap and .5<=float(gap[0])<=12:
                db.follow_gap=float(gap[0])==4
                db.gap=float(environment.preferences()['gap'] if db.follow_gap else gap[0])
                db.setpref('gap',db.gap)
                db.setpref('followGap',db.follow_gap)
        return {'count':len(db.jobs_list())}
    finally:src.close()

def revision(clips):
    return hashlib.sha256(json.dumps(clips,sort_keys=True).encode()).hexdigest()

def pick_key(db,job,event):
    # The event keeps its identity even when the archive is split across jobs.
    origin=job['meta'].get('fragment',{})
    stamp=origin.get('sourceStamp') or job['meta'].get('archive',{}).get('sourceStamp') or job['stamp']
    return revision([getattr(db,'project_id',str(db.home)),origin.get('job',job['id']),stamp,event])[:32]

def propose(db,items,title):
    jobs,clips,seq=contents(db)
    lookup={x['id']:x for x in clips}
    ready={j['id']:j['meta'].get('duration',0) for j in jobs if j['status']=='已完成'}
    batch=[];seen=set()
    for item in items:
        x=lookup.get(item['id'])
        if not x or x['id'] in seen or x['job'] not in ready or x['choice'].get('state')=='skip':
            raise ValueError('只能提议不重复、已完成、非跳过的片段')
        a=item.get('start',x['a']);z=item.get('end',x['z'])
        first,last=trim_limits(x)
        if not (0<=a<=first<=last<z<=ready[x['job']]+.0001) or any(not a<=t<z for t in trim_hits(x,a,z).values()):
            raise ValueError('区间必须覆盖全部提示和已标命中，且位于原片内')
        batch.append(dict(id=x['id'],a=a,z=z,reason=item.get('reason',''),stamp=revision(x)))
        seen.add(x['id'])
    pending=db.pref('pending',[])
    if len(pending)>=12:raise ValueError('请先处理已有提案')
    proposal=dict(uid=str(time.time_ns()),title=title,items=batch,base=revision(seq))
    db.setpref('pending',pending+[proposal])
    return {'proposal':proposal['uid'],'count':len(batch),'status':'待用户采纳'}

def resolve(db,uid,accept):
    with atomic(db):
        pending=db.pref('pending',[])
        p=next((x for x in pending if x['uid']==uid),None)
        if not p:raise ValueError('此提案已经处理')
        if accept:
            jobs,clips,seq=contents(db);lookup={x['id']:x for x in clips}
            if p['base']!=revision(seq) or any(revision(lookup.get(y['id']))!=y['stamp'] for y in p['items']):
                raise ValueError('片段或序列已改变，请让 Agent 重新提案')
            ids=[y['id'] for y in p['items']]
            for y in p['items']:
                x=lookup[y['id']]
                db.save(y['id'],a=y['a'],z=y['z'],state='keep',reason=y['reason'],
                        hits=trim_hits(x,y['a'],y['z']) or None)
            db.setpref('sequence',ids+[x['id'] for x in seq if x['id'] not in ids])
        db.setpref('pending',[x for x in pending if x!=p])
    return {}

def reorder(db,ids):
    with db.guard:
        if sorted(ids)!=sorted(x['id'] for x in contents(db)[2]):raise ValueError('入选序列已变化，请刷新后重试')
        db.setpref('sequence',ids)
    return {}
