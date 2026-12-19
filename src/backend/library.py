"""Offline and growing-file indexing. All seconds refer to the source presentation timeline."""
import os,sys,time,threading,subprocess,sqlite3,json,ctypes,queue,math,traceback,hashlib
from pathlib import Path
import disk_guard
from fractions import Fraction
from collections import defaultdict,deque
import catalog,environment,analysis_devices,fast_scan
from runtime_assets import deno_entry
from refine import ROOT,describe,refine,slides,align,Recovery
from task_eta import Estimate,AnalysisEstimate,analysis_steps
ENGINE=ROOT/'engine'
DENO=ENGINE/'node_modules/@deno/win32-x64/deno.exe'
FF=ROOT/'bin/ffmpeg.exe'
MEDIA={'.mp4','.mkv','.mov','.m4v','.flv','.ts','.webm'}
ACTIVE=('排队','识别中','录制中','校准中','等封装')
def writing(path):
    # Exclusive of writers only, share with existing read handles. No file modifications.
    if os.name!='nt':return False
    w=ctypes.WinDLL('kernel32',use_last_error=True)
    openfile=w.CreateFileW
    openfile.restype=ctypes.c_void_p
    h=openfile(str(path),0x80000000,5,None,3,128,None)
    if h==ctypes.c_void_p(-1).value:return ctypes.get_last_error() in (32,33,5)
    w.CloseHandle(ctypes.c_void_p(h));return False
def fingerprint(p):
    s=p.stat()
    with p.open('rb') as f:h=hashlib.sha256(f.read(65536)).hexdigest()[:16]
    return f'{s.st_size}-{s.st_mtime_ns}-{h}'
def _summarize(x,kills):
    n=len(kills)
    x['count']=n
    x['gaps']=[round(b['t']-a['t'],4) for a,b in zip(kills,kills[1:])]
    streak=x.get('maxStreak',n)
    x['tight']=n>1 and streak==n and max(x['gaps'])<=1
    x['score']=5 if x['kind']=='star' else min(5,1+max(0,streak-1)*2+int(x['tight'])+int(x['wipe']))
    x['verified']=n>0 and all(e['evidence']=='slide' for e in kills)

def _clip_events(clips,rows):
    """Count [in,out) even for default cuts. A delayed slide can extend the lead-in across groups."""
    from bisect import bisect_left
    from collections import Counter
    if not clips:return
    kills=[e for e in rows if e['k']=='kill']
    times=[e['t'] for e in kills]
    wipes=[e['t'] for e in rows if e['k']=='wipeout' and e['side']=='enemy']
    owners={e['id']:x['id'] for x in clips if x['kind']=='kill' for e in x['events']}
    for x in clips:
        if not x['usable']:continue
        explicit='a' in x['choice'] or 'z' in x['choice']
        if x['kind']=='star' and not explicit:continue
        a,z=x['a'],x['z']
        lo,hi=bisect_left(times,a),bisect_left(times,z)
        if lo==hi:continue
        # A plain suggestion with no extra points keeps its original wipe
        # verdict (its scoring window can extend past the default tail).
        if not explicit and hi-lo==x['count']:continue
        points=kills[lo:hi]
        if not explicit:
            # Do not borrow kills from a different match at a replay cut.
            points=[e for e in points if e['battle']==x['b']]
            if len(points)==x['count']:continue
        end=points[-1]['t']
        w=bisect_left(wipes,end)
        wipe=w<len(wipes) and wipes[w]<z and wipes[w]-end<=2.5
        if x['kind']=='kill' and len(points)==len(x['events']) and x['wipe']==wipe:continue
        x['groupIds']=[e['id'] for e in x['events']]
        if x['kind']=='star':
            x['events']=[*x['events'],*points]
        else:
            x.update(first=points[0]['t'],last=end,events=points)
        x['wipe']=wipe
        # Crossing a manual split or the maximum gap does not create a combo.
        if owners[points[0]['id']]!=owners[points[-1]['id']]:
            x['maxStreak']=max(Counter(owners[e['id']] for e in points).values())
        _summarize(x,points)

def group(job,rows,choices,gap=5):
    items=[];last=None
    for e in sorted(rows,key=lambda r:(r['t'],r['id'])):
        t=e['t'];k=e['k']
        if k in ('session_start','session_end','pause','break'):
            last=None;continue
        if k=='wipeout':
            if last and e['side']=='enemy' and 0<=t-last['last']<=2.5:last['wipe']=True
            continue
        if k not in ('kill','star'):continue
        if k=='kill' and last and t-last['last']<=gap and last['b']==e['battle'] and not choices.get(e['id'],{}).get('split'):
            last['events'].append(e);last['last']=t;continue
        x=dict(id=e['id'],job=job['id'],b=e['battle'],kind=k,first=t,last=t,events=[e],wipe=False)
        items.append(x)
        if k=='kill':last=x
    for x in items:
        _summarize(x,x['events'] if x['kind']=='kill' else [])
        x['choice']=choices.get(x['id'],{})
        c=x['choice'];dur=job['meta'].get('duration',0)
        # Keep the action leading up to late notifications in the suggested
        # range. Never change the user's explicit in point or the source PTS.
        lead=min([x['first']]+[e['raw'] for e in x['events'] if e['evidence']=='slide' and e['t']-e['raw']>.65])
        x['a']=max(0,c.get('a',lead-(8 if x['kind']=='star' else 4)))
        x['z']=c.get('z',x['last']+2.2)
        if dur:x['z']=min(dur,x['z'])
        x['usable']=x['a']<=x['first']<=x['last']<x['z']
        x['weapon']=c.get('weapon') or job['meta'].get('weapons',{}).get(str(x['b']),'')
        # A live marker can acquire a match after the user has annotated it.
        # Explicit match changes (including a clear) then take precedence.
        x['gameMode']=job['meta'].get('modes',{}).get(str(x['b']),c.get('gameMode','')) if x['b']>0 else c.get('gameMode','')
        x['hits']=c.get('hits',{})
    return items
class Library:
    def __init__(self,home,*,session=None,offline=False):
        self.session={} if session is None else session.copy()
        self.request_context=threading.local()
        self.permission_epoch=0
        self.offline=offline
        self.workers=[]
        self.home=Path(home).resolve()
        if not (self.home/'library.db').exists():disk_guard.check(self.home)
        self.home.mkdir(exist_ok=True,parents=True)
        self.guard=threading.RLock();self.stopping=threading.Event()
        self.db=sqlite3.connect(self.home/'library.db',check_same_thread=False,isolation_level=None)
        self.db.row_factory=sqlite3.Row
        self.db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS files(id INTEGER PRIMARY KEY,path TEXT,stamp TEXT,status TEXT,progress REAL,meta TEXT,error TEXT);
        CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY,job INTEGER,k TEXT,t REAL,raw REAL,battle INTEGER,side TEXT,evidence TEXT,pts INTEGER);
        CREATE INDEX IF NOT EXISTS event_job ON events(job,t);
        CREATE TABLE IF NOT EXISTS choices(id INTEGER PRIMARY KEY,data TEXT);
        CREATE TABLE IF NOT EXISTS preferences(key TEXT PRIMARY KEY,value TEXT);
        UPDATE files SET status='中断',error='上次任务中断，可重新分析' WHERE status IN ('排队','识别中','录制中','校准中','等封装');
        """)
        self.jobs=queue.Queue();self.live_queue=queue.Queue();self.cancelled=set()
        self.archive_queue=queue.Queue()
        self.archive_pending=set()
        self.archive_roots=None
        self.auto_archive=None
        self.running={};self.metrics={};self.generation=0;self.catalog=0;self.onkill=lambda *a:None
        self.rescans={}
        self.estimates={}
        self.timing_history={}
        self.feed_hints={}
        self.map_spans={}
        self.fragment_lock=threading.Lock()
        self.fragment_index=None
        self.fragment_status=None
        self.supplements={}  # job -> state to restore on cancellation or error
        self.notice='';self.obs={};self.hotkey=False
        self.directory=Path(self.pref('directory',str(Path.home()/'Videos')))
        self.watch=not offline and self.pref('watch',False)
        saved_gap=self.pref('gap',None)
        self.follow_gap=self.pref('followGap',saved_gap in (None,4))
        self.gap=float(environment.preferences()['gap'] if self.follow_gap else saved_gap)
        self.seen={}
        if self.watch:self.reset_watch()
        import editor,sequence
        editor.init(self);sequence.init(self)
    def query(self,sql,*args):
        with self.guard:return [dict(x) for x in self.db.execute(sql,args)]
    def write(self,sql,*args,progress_only=False,finalizing=False):
        with self.guard:
            # Only terminal state updates for interrupted workers may pass
            # while storage is blocked. Do not strand a job in "running".
            if not finalizing:disk_guard.check(self.home)
            cur=self.db.execute(sql,args)
            self.generation+=1
            if not progress_only:self.catalog+=1
            return cur.lastrowid
    def pref(self,key,default=None):
        if key in ('agents','frames','shared') and getattr(self.request_context,'epoch',self.permission_epoch)!=self.permission_epoch:
            return False
        if key in self.session:return self.session[key]
        r=self.query("select value from preferences where key=?",key)
        return json.loads(r[0]['value']) if r else default
    def setpref(self,k,v):
        self.write('insert or replace into preferences values(?,?)',k,json.dumps(v),progress_only=k in ('fineHead','fineRedo'))
    def refresh_gap(self,settings):
        with self.guard:
            if self.follow_gap and self.gap!=settings['gap']:
                self.gap=float(settings['gap'])
                self.generation+=1
                self.catalog+=1
    def set_gap(self,value=None):
        follow=value is None
        gap=float(environment.preferences()['gap'] if follow else value)
        if not .5<=gap<=12:raise ValueError('间隔须在 0.5 到 12 秒内')
        with self.guard:
            with catalog.atomic(self):
                self.setpref('gap',gap)
                self.setpref('followGap',follow)
            self.gap=gap
            self.follow_gap=follow
    def estimate(self,i):
        with self.guard:
            timer=self.estimates.get(i)
            return timer.read() if timer else None
    def timing(self,i,stage,fraction):
        with self.guard:
            timer=self.estimates.get(i)
            if isinstance(timer,AnalysisEstimate):
                timer.advance(stage,fraction)
                return
            if not timer or timer.stage!=stage or fraction==0 and timer.value>0:
                timer=self.estimates[i]=Estimate(stage)
            timer.advance(fraction)
    def _plan(self,i,meta,*,archive=None,scan=None,backfill=False,supplement=False):
        passes=size=0
        settings=environment.preferences()
        if archive is not None and settings['autoArchive']:
            passes=1 if archive.is_relative_to(Path(settings['sharedFolder'])) else 2
            size=archive.stat().st_size
        try:fps=float(Fraction(meta.get('rate','60')))
        except (TypeError,ValueError,ZeroDivisionError):fps=60.
        profile=(scan,meta.get('analysisDevice'),meta.get('height'),round(fps))
        steps=analysis_steps(meta.get('duration',0),archive_passes=passes,size=size,
                             scan=scan,calibrate=not backfill,supplement=supplement,fps=fps)
        with self.guard:
            timer=self.estimates.get(i)
            if isinstance(timer,AnalysisEstimate):
                timer.profile=profile
                timer.plan(steps)
            else:self.estimates[i]=AnalysisEstimate(steps,self.timing_history,profile)
    @staticmethod
    def recording_name(job):
        meta=job['meta']
        original=meta.get('archive',{}).get('sourcePath')
        return Path(job['path'] if meta.get('fragment') else original or job['path']).name
    def rename_recording(self,i,name,previous):
        with self.guard:
            if not self.query('select id from files where id=?',i):raise ValueError('未找到对应录像')
            job=self.job(i)
            meta=job['meta']
            default=self.recording_name(job)
            if previous!=meta.get('displayName',default):raise ValueError('录像名称已变化，请刷新后重试')
            name=environment.media_name(name,default)
            if name==default:meta.pop('displayName',None)
            else:meta['displayName']=name
            self.update(i,meta=meta)
            return dict(job=i,name=name)
    def jobs_list(self):
        l=self.query("select * from files order by id desc")
        hidden=self._duplicate_failures(l)
        visible=[]
        for r in l:
            if r['id'] in hidden:continue
            r['meta']=json.loads(r['meta'])
            # Per-scan evidence is only needed when reopening the detector.
            for key in ('mapSpans','unmatchedFeed','recoveredPts'):r['meta'].pop(key,None)
            default=self.recording_name(r)
            r['name']=r['meta'].get('displayName',default)
            if r['name']!=default:r['defaultName']=default
            r['metric']=self.metrics.get(r['id'],{})
            r['eta']=self.estimate(r['id'])
            r['canSupplement']=self.can_supplement(r)
            visible.append(r)
        return visible
    def _duplicate_failures(self,rows):
        # A user may have edited the older attempt. Prefer that one over
        # a bare retry, even when the latter has a higher database ID.
        groups=defaultdict(list)
        for row in rows:
            if row['stamp']:groups[row['path'],row['stamp']].append(row)
        hidden={}
        for group in groups.values():
            if len(group)<2:continue
            bare={r['id'] for r in group if self._redundant_failure(r)}
            owner=max((r['id'] for r in group if r['id'] not in bare),default=group[0]['id'])
            hidden.update((n,owner) for n in bare if n!=owner)
        return hidden
    def _redundant_failure(self,row):
        meta=json.loads(row['meta'])
        if (row['status']!='错误' or not row['stamp'] or meta.get('weapons') or meta.get('modes')
                or meta.get('archive',{}).get('status')!='done'):return False
        return not self.query("""select e.id from events e left join choices c on c.id=e.id
            where e.job=? and (e.evidence!='s3si' or e.k in ('star','removed_kill','removed_star')
            or c.id is not null) limit 1""",row['id'])
    def _related_failures(self,i):
        job=self.job(i)
        return self._duplicate_failures(self.query("select * from files where path=? and stamp=? order by id desc",job['path'],job['stamp']))
    def duplicate_errors(self,i):
        return [n for n,owner in self._related_failures(i).items() if owner==i]
    def job(self,i):
        r=self.query("select * from files where id=?",i)[0];r['meta']=json.loads(r['meta']);return r
    def update(self,i,*,finalizing=False,**props):
        keys=','.join(k+'=?' for k in props)
        self.write("update files set "+keys+" where id=?",*[json.dumps(v) if k=='meta' else v for k,v in props.items()],i,progress_only=keys=='progress=?',finalizing=finalizing)
    def save(self,id,**patch):
        with self.guard:
            r=self.query('select data from choices where id=?',id)
            d=json.loads(r[0]['data']) if r else {}
            for k,v in patch.items():
                if v is None:d.pop(k,None)
                else:d[k]=v
            self.write('insert or replace into choices values(?,?)',id,json.dumps(d,ensure_ascii=False))
    def label(self,clip,field,value):
        import environment
        if field=='gameMode':
            key='modes';value=environment.confirm_mode(value)
        elif field=='weapon':
            key='weapons';value=environment.confirm_weapon(value)
        else:raise ValueError('未知的对局标签')
        with self.guard:
            if clip['b']<=0:
                self.save(clip['id'],**{field:value})
            else:
                meta=self.job(clip['job'])['meta']
                meta.setdefault(key,{})[str(clip['b'])]=value
                self.update(clip['job'],meta=meta)
    def clips(self,i,*,source=False):
        return self.indexed(i,source=source)[1]
    def indexed(self,i,*,source=False):
        with self.guard:
            rows=self.visible_events(i)
            job=self.job(i)
            spans=catalog.assign(rows,max(job['progress'],job['meta'].get('duration',0)))
            for span in spans:
                span['gameMode']=job['meta'].get('modes',{}).get(str(span['b']),'')
            choices={r['id']:json.loads(r['data']) for r in self.query('select choices.* from choices join events on choices.id=events.id where job=?',i)}
            clips=group(job,rows,choices,self.gap)
            catalog.index(spans,clips)
            if not source:_clip_events(clips,rows)
            # Neighbour markers can leave the range on deletion or regrouping.
            # Their local hit adjustments must never lock the cut's boundaries.
            for x in clips:
                if x['hits']:
                    ids={str(e['id']) for e in x['events']}
                    x['hits']={k:v for k,v in x['hits'].items() if k in ids}
            return spans,clips
    def visible_events(self,i):
        # Live estimates are useful while recording. A failed offline pass
        # must not publish its uncalibrated detections as confirmed kills.
        return self.query("""select * from events where job=?
            and k not in ('removed_star','removed_kill','review','rejected','retired','death')
            and not (k='kill' and evidence='s3si' and
                (select status from files where id=?) in ('错误','已停止','中断','排队','识别中','校准中'))
            order by t,id""",i,i)
    def change_star(self,i,eid,restore=False):
        # Keep the original ID and notes for undo. Never target a nearby detection by time.
        old,new=('removed_star','star') if restore else ('star','removed_star')
        with self.guard:
            if not self.query("select id from events where job=? and id=? and k=? and evidence='manual'",i,eid,old):
                raise ValueError('这条手动标星不存在或状态已改变')
            self.write("update events set k=? where job=? and id=? and k=? and evidence='manual'",new,i,eid,old)
    def event(self,i,k,t,b=0,side='',ev='s3si',pts=None):
        return self.write("""insert into events(id,job,k,t,raw,battle,side,evidence,pts)
            select max(coalesce(max(id),0),coalesce((select cast(value as integer) from preferences
            where key='deletedEventMax'),0))+1,?,?,?,?,?,?,?,? from events""",i,k,t,t,b,side,ev,pts)
    def can_supplement(self,job):
        i=job['id']
        if not job['stamp'] or not job['meta'].get('duration'):return False
        if job['meta'].get('archive',{}).get('status') in ('queued','copying','waiting'):return False
        if job['status']=='已完成':return True
        if job['status'] not in ('已停止','中断'):return False
        # Retry buffers its new events separately. A completed match beyond the
        # retry cursor proves the previous index survived. Never promote a
        # partial first pass or its uncalibrated OCR candidates to completed.
        return bool(self.query("""select 1 from events where job=? and k='session_end'
            and (t>? or ?) and not exists
            (select 1 from events where job=? and k='kill' and evidence='s3si') limit 1""",
            i,job['progress'] or 0,'checked' in job['meta'],i))
    def supplement(self,i):
        disk_guard.check(self.home)
        """Add missing personal notifications to an indexed file without replaying the match models."""
        with self.guard:
            job=self.job(i)
            if i in self.supplements:return i
            if i in self.archive_pending or not self.can_supplement(job):
                raise ValueError('需有已完成的分析或保留的对局索引，且没有正在进行的分析或归档')
            self.cancelled.discard(i)
            self.supplements[i]=job['status']
            self.update(i,status='排队',error='')
            self.jobs.put((i,'feed'))
            return i
    def _supplement(self,i):
        job=self.job(i)
        p=Path(job['path'])
        duration=job['meta']['duration']
        if writing(p) or fingerprint(p)!=job['stamp']:raise ValueError('原录像已变化，请重新导入')
        self.update(i,status='校准中')
        self._plan(i,job['meta'],supplement=True)
        raw=job['meta'].get('unmatchedFeed',[])+[r['raw'] for r in self.query(
            "select raw from events where job=? and k in ('kill','removed_kill','rejected') and evidence!='manual'",i)]
        recovery=Recovery()
        observed=slides(p,0,duration,lambda:self.stop(i),
                lambda t:self.timing(i,'补扫击倒',t/duration),recovery=recovery if raw else None)
        additions=recovery.recover(raw,observed,job['meta'].get('mapSpans',[]))
        peaks=sorted(peak for peak in observed+additions if peak[2]>=.82)
        if self.stop(i):raise InterruptedError()
        if writing(p) or fingerprint(p)!=job['stamp']:raise ValueError('补扫期间录像已改变')
        self.timing(i,'写入结果',0)
        with catalog.atomic(self):
            if self.stop(i):raise InterruptedError()
            # One-to-one matching protects edits without merging two adjacent notifications.
            old=self.query("select k,t,raw,pts,evidence from events where job=? and k in ('kill','removed_kill')",i)
            identities={r['pts'] for r in old if r['pts'] is not None}
            pts={p[1] for p in peaks}
            fresh=[p for p in peaks if p[1] not in identities]
            times=sorted(r['raw'] if r['evidence']=='manual' else r['t'] for r in old if r['pts'] not in pts)
            known=set(align(times,fresh,.35,.35,0).values())
            for n,(t,pts,_) in enumerate(fresh):
                if n not in known:self.event(i,'kill',t,ev='slide',pts=pts)
            if self.stop(i):raise InterruptedError()
            meta=self.job(i)['meta']
            meta['recoveredPts']=sorted(set(meta.get('recoveredPts',[]))|{p[1] for p in additions})
            meta['checked']=self.query("select count(*) as n from events where job=? and k='kill' and evidence='slide'",i)[0]['n']
            self.update(i,status='已完成',progress=duration,error='',meta=meta)
            self.estimates.pop(i,None)
            self.supplements.pop(i,None)
    def retry_analysis(self,i):
        disk_guard.check(self.home)
        with self.guard:
            i=self._related_failures(i).get(i,i)
            job=self.job(i)
            if job['status'] in ACTIVE:return i
            if i in self.archive_pending:raise ValueError('请等待原片入库完成后重试')
            p=Path(job['path'])
            if not p.is_file() or writing(p):raise ValueError('请检查原录像是否可读且已封装')
            stamp=fingerprint(p)
            if job['stamp'] and stamp!=job['stamp']:raise ValueError('原录像已变化，请重新导入')
            self.cancelled.discard(i)
            self.metrics.pop(i,None)
            self.estimates.pop(i,None)
            self.rescans[i]=[]
            self.update(i,status='排队',error='',progress=0,stamp=stamp)
            self.jobs.put((i,False))
            return i
    def enqueue(self,path,live=False,retry=False):
        disk_guard.check(self.home)
        p=Path(path).expanduser().resolve()
        if not p.is_file() or p.suffix.lower() not in MEDIA:raise ValueError('请选择本地录像文件')
        if not live and writing(p):live=True
        sig='' if live else fingerprint(p)
        if not retry and p.parent.name=='原录像':
            import managed_media
            managed_media.keep_original(p)
        with self.guard:
            # The job switches to the managed copy after publication. Subsequent
            # OBS notifications and manual imports still refer to the original.
            found=self.query("""select id,status,path,stamp,meta from files
                where path=? collate nocase or json_extract(meta,'$.archive.sourcePath')=? collate nocase
                order by id desc""",str(p),str(p))
            archive=dict(status='waiting' if live else 'queued',sourcePath=str(p),sourceStamp=sig)
            hidden=self._duplicate_failures(found)
            for row in found:
                if row['id'] in hidden:continue
                prior=json.loads(row['meta']).get('archive',{})
                same=Path(row['path'])==p
                previous=row['stamp'] if same else prior.get('sourceStamp')
                if row['status'] in ACTIVE and (not previous or not sig or previous==sig):
                    return row['id']
                if not sig or previous!=sig:continue
                if retry or row['status'] in ('中断','错误','已停止'):
                    if same or Path(row['path']).is_file():return self.retry_analysis(row['id'])
                if row['status']=='已完成' and not retry:
                    if prior.get('status')=='done' and not same:
                        # Re-selecting the exact original can repair a missing
                        # copy without touching a replacement or losing edits.
                        try:intact=fingerprint(Path(row['path']))==row['stamp']
                        except OSError:intact=False
                        if not intact:
                            meta=json.loads(row['meta'])
                            meta['archive']=archive
                            self.update(row['id'],path=str(p),stamp=sig,meta=meta)
                            self.retry_archive(row['id'])
                    elif prior.get('status') in (None,'error') or (
                            prior.get('status')=='linked' and environment.preferences()['autoArchive']):
                        self.retry_archive(row['id'])
                    return row['id']
                if same and prior.get('status')=='done':
                    archive=prior
                    break
            meta=dict(added=time.time(),archive=archive)
            i=self.write("""insert into files(id,path,stamp,status,progress,meta,error)
                select max(coalesce(max(id),0),coalesce((select cast(value as integer) from preferences
                where key='deletedJobMax'),0))+1,?,?,?,?,?,? from files""",str(p),sig,'排队',0,json.dumps(meta),'')
            (self.live_queue if live else self.jobs).put((i,live))
            return i
    def refresh_archives(self,settings=None,force=False):
        """Only this open project's recording rows are eligible for backfill."""
        enabled=(settings or environment.preferences())['autoArchive']
        with self.guard:
            changed=self.auto_archive!=enabled
            self.auto_archive=enabled
            if force or changed and enabled:self.archive_queue.put(None)
    def retry_archive(self,i):
        with self.guard:
            job=self.job(i)
            if i in self.archive_pending:return i
            if job['status'] in ACTIVE:raise ValueError('请等待本次分析完成后重试归档')
            if not job['stamp']:raise ValueError('录像尚未封装完成，请重新分析')
            meta=job['meta']
            if meta.get('archive',{}).get('status')=='done':return i
            meta['archive']=dict(status='queued',sourcePath=job['path'],sourceStamp=job['stamp'])
            self.update(i,meta=meta)
            self.archive_pending.add(i)
            self.archive_queue.put(i)
            return i
    def _backfill(self):
        # Errors remain visible until an explicit retry. A queued or interrupted
        # copy, including one stopped by project close, can resume next open.
        for row in self.query("""select id,meta,status from files where stamp!=''
                and status in ('已完成','中断','错误') order by id desc"""):
            if self.stopping.is_set():return
            state=json.loads(row['meta']).get('archive',{}).get('status')
            if state in (None,'queued','copying') or state=='linked' and self.auto_archive:
                self.retry_archive(row['id'])
    def archive_work(self):
        while not self.stopping.is_set():
            try:i=self.archive_queue.get(timeout=.3)
            except queue.Empty:continue
            try:
                if i is None:
                    self._backfill()
                else:
                    job=self.job(i)
                    self._archive(i,Path(job['path']),job['stamp'],backfill=True)
            except InterruptedError:pass
            except Exception as exc:
                self.notice='原片归档未完成 · '+str(exc)[:140]
                self.log(i,traceback.format_exc())
            finally:
                with self.guard:
                    self.archive_pending.discard(i)
                    if i is not None:self.estimates.pop(i,None)
                self.archive_queue.task_done()
    def _archive(self,i,p,stamp,*,backfill=False):
        """Publish the verified reference in one update. Never copy under db.guard."""
        stop=self.stopping.is_set if backfill else lambda:self.stop(i)
        if stop():raise InterruptedError()
        def store(record,**changes):
            with self.guard:
                meta=self.job(i)['meta']
                meta['archive']=record
                self.update(i,meta=meta,**changes)
        original=dict(sourcePath=str(p),sourceStamp=stamp)
        store(dict(original,status='copying'))
        try:
            import managed_media
            if backfill:self._plan(i,self.job(i)['meta'],archive=p,backfill=True)
            if (p.suffix.lower() not in MEDIA or not p.is_absolute() or p.resolve(strict=True)!=p
                    or writing(p) or fingerprint(p)!=stamp):
                raise ValueError('原录像已改变或仍在写入，请核对来源')
            if backfill:
                # Never follow an external media reference embedded in an old
                # project file. Archive only an actual, decodable recording.
                from refine import av
                with p.open('rb') as f,av.open(f,options={'protocol_whitelist':'pipe'}) as c:
                    if not c.streams.video or next(c.decode(video=0),None) is None:
                        raise ValueError('旧录像没有可读画面')
            with managed_media.analysis_owner(self,i):
                result=managed_media.archive(p,stamp=stamp,allowed=self.archive_roots,cancel=stop)
            target=Path(result['path'])
            if not target.is_file() or fingerprint(target)!=result['stamp']:
                raise ValueError('素材库中的录像无法校验')
        except Exception as exc:
            if self.stopping.is_set():raise InterruptedError() from exc
            error='原片归档未完成 · '+str(exc)[:180]
            store(dict(original,status='error',error=error))
            self.notice=error
            if stop():raise InterruptedError() from exc
            if not backfill and (not p.is_file() or writing(p) or fingerprint(p)!=stamp):
                raise ValueError('原录像已改变，已停止分析，请检查后重试') from exc
            return p
        record=dict(original,status='done' if result.get('managed',True) else 'linked',
                    path=str(target),stamp=result['stamp'],id=result['id'])
        store(record,path=str(target),stamp=result['stamp'])
        if self.notice.startswith('原片归档未完成'):self.notice=''
        return target
    def reset_watch(self):
        with self.guard:
            try:self.seen={p:p.stat().st_mtime_ns for p in self.directory.iterdir() if p.is_file() and p.suffix.lower() in MEDIA} if self.directory.is_dir() else {}
            except OSError:self.seen={};self.notice='监控目录不可访问，请更换目录'
    def watch_loop(self):
        pending={}
        while not self.stopping.wait(.65):
            if not self.watch:pending.clear();continue
            try:
                with self.guard:
                    root=self.directory
                    # Final publication precedes the shared-index transaction.
                    # The managed output directory must never feed its own queue.
                    if root==Path(environment.preferences()['sharedFolder'])/'原录像':continue
                    for p in root.iterdir():
                        if not p.is_file() or p.suffix.lower() not in MEDIA:continue
                        s=p.stat()
                        if p in self.seen and self.seen[p]==s.st_mtime_ns:continue
                        if p not in pending:pending[p]=time.monotonic()
                        if s.st_size<4096:continue
                        active=writing(p)
                        if not active and time.monotonic()-pending[p]<1.6:continue
                        old=self.query('select id,status from files where path=? order by id desc limit 1',str(p))
                        if not old or old[0]['status'] not in ('排队','录制中','识别中','校准中','等封装','已停止'):
                            self.enqueue(p,active)
                        self.seen[p]=s.st_mtime_ns;pending.pop(p,None)
                    for p in list(self.seen):
                        if p.parent!=root or not p.exists():self.seen.pop(p,None)
            except Exception as ex:self.notice='监控目录暂时不可用 · '+str(ex)[:120]
    def start(self):
        self.refresh_archives(force=True)
        targets=[lambda:self.work(self.jobs),lambda:self.work(self.live_queue),self.archive_work]
        if not self.offline:targets.append(self.watch_loop)
        for fn in targets:
            th=threading.Thread(target=fn,daemon=True)
            self.workers.append(th);th.start()
    def work(self,q):
        while not self.stopping.is_set():
            try:i,live=q.get(timeout=.3)
            except queue.Empty:continue
            try:
                if self.job(i)['status']!='排队':continue
                if self.stop(i):raise InterruptedError()
                if (live=='feed')!=(i in self.supplements):continue
                if live=='feed':self._supplement(i)
                else:self.analyse(i,live)
            except InterruptedError:
                self._interrupted(i,'中断' if self.stopping.is_set() else '已停止','可重新分析，现有标记保留')
            except Exception as e:
                self._interrupted(i,'错误',str(e)[-320:])
                self.log(i,traceback.format_exc())
            finally:
                self.running.pop(i,None);q.task_done()
    def _interrupted(self,i,status,error):
        with self.guard:
            self.feed_hints.pop(i,None)
            self.map_spans.pop(i,None)
            self.estimates.pop(i,None)
            if i in self.supplements:
                previous=self.supplements.pop(i)
                self.update(i,status=previous,error='补扫未完成，已保留原标记 · '+error,finalizing=True)
                return
            self.rescans.pop(i,None)
            job=self.job(i);meta=job['meta']
            record=meta.get('archive',{})
            if record.get('status') in ('queued','copying','waiting'):
                if not job['stamp']:meta.pop('archive',None)
                elif status=='中断':record['status']='queued'
                else:record.update(status='error',error='原片尚未归档 · '+error)
            self.update(i,status=status,error=error,meta=meta,finalizing=True)
    def stop(self,i):return i in self.cancelled or self.stopping.is_set()
    def cancel(self,i):
        self.cancelled.add(i)
        p=self.running.get(i)
        if p and p.poll() is None:p.terminate()
        if self.job(i)['status']=='排队':self._interrupted(i,'已停止','可重新分析，现有标记保留')
    def shutdown(self):
        self.stopping.set()
        for i in list(self.running):self.cancel(i)
        for worker in self.workers:worker.join()
    def log(self,i,text):
        try:disk_guard.check(self.home)
        except disk_guard.DiskSpaceError:return
        with (self.home/'errors.log').open('a',encoding='utf8') as f:f.write(str(i)+' '+text+'\n')
    def tail(self,i,p,proc):
        try:
            with p.open('rb',buffering=0) as f:
                quiet=0
                while not self.stop(i) and proc.poll() is None:
                    data=f.read(262144)
                    if data:
                        proc.stdin.write(data);quiet=0
                    else:
                        if not writing(p):
                            quiet+=1
                            if quiet>=6:break
                        else:quiet=0
                        time.sleep(.12)
        except (BrokenPipeError,OSError):pass
        finally:
            try:proc.stdin.close()
            except OSError:pass
    def _engine(self,packed=False):
        cmd=[str(DENO),'run','--no-prompt','--cached-only','--no-lock','--allow-read','--allow-env','--allow-ffi','--allow-sys']
        if not packed:cmd.append('--allow-run='+str(FF))
        cmd.extend(deno_entry('markers','markers.ts'))
        # Without Node on PATH, Deno may hard-link its executable into DENO_DIR.
        # Share only the runtime cache across scans, never put it in a project.
        cache=(environment.home()/'Cache'/'deno-2.9.9').resolve()
        if cache.is_relative_to(self.home) or cache.is_relative_to(self.home.parent/'AutoSave'):
            raise ValueError('请将分析器缓存目录设置在工程数据目录之外')
        disk_guard.check(cache)
        env=dict(os.environ,S3SI_FFMPEG=str(FF),DENO_DIR=str(cache),DENO_NO_UPDATE_CHECK='1',S3SI_ORT_THREADS='2',S3SI_CONTEXT_EP='cpu')
        return cmd,env
    def scan(self,i,p,pipe):
        duration=0 if pipe else self.job(i)['meta'].get('duration') or 0
        hints=self.feed_hints[i]=[]
        maps=self.map_spans[i]=[]
        opened=None
        cmd,env=self._engine()
        cmd.append('pipe:0' if pipe else str(p))
        proc=subprocess.Popen(cmd,cwd=ENGINE,env=env,stdin=subprocess.PIPE if pipe else subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        self.running[i]=proc
        if self.stop(i) and proc.poll() is None:proc.terminate()
        if pipe:threading.Thread(target=self.tail,args=(i,p,proc),daemon=True).start()
        done=False;now=0
        try:
            for line in proc.stdout:
                if self.stop(i):raise InterruptedError()
                if not line.startswith(b'{'):continue
                rec=json.loads(line)
                if rec.get('done') is True:done=True;break
                now=rec['t'];self.metrics[i]=dict(fps=rec.get('fps',0),stream=pipe)
                if rec.get('hint'):hints.append(now)
                if rec.get('inMap'):
                    if opened is None:opened=now
                elif opened is not None:
                    maps.append((opened,now))
                    opened=None
                if duration:self.timing(i,'识别',now/duration)
                self.update(i,progress=now)
                for e in rec['events']:
                    if e['k']=='death':continue
                    args=(e['k'],e['t'],e.get('b',0),e.get('side',''))
                    if i in self.rescans:self.rescans[i].append(args)
                    else:self.event(i,*args)
                    if pipe and e['k']=='kill':self.onkill(i,e['t'])
            # markers.ts sends done only after the decoder has returned
            # successfully and pipeline.finish() has flushed all events.
            # Some native runtime finalizers then block on Windows. Bound
            # teardown separately from decoding, including for hour-long VODs.
            try:code=proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                if self.stop(i):raise InterruptedError()
                if not done or now<=0:raise RuntimeError('识别引擎未返回完成信号，请重新分析') from None
                self._reap(proc)
                self.log(i,'识别结果已接收，已回收未及时退出的分析进程。')
                code=0
            if self.stop(i):raise InterruptedError()
            if not done or code or now<=0:raise RuntimeError('识别进程未正常读完录像，请检查封装、读取权限和识别引擎。退出码 '+str(code))
        finally:
            try:self._reap(proc)
            finally:
                self.running.pop(i,None)
                proc.stdout.close()
        return now
    @staticmethod
    def _reap(proc):
        if proc.poll() is not None:return
        proc.terminate()
        try:proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
            try:proc.wait(timeout=2)
            except subprocess.TimeoutExpired:raise RuntimeError('未能关闭识别引擎，请重新启动软件') from None
    def _analysis_update(self,i,meta,**fields):
        # Analysis can finish after either the desktop or MCP has labelled live clips.
        with self.guard:
            current=self.job(i)['meta']
            merged=dict(meta)
            merged.pop('displayName',None)
            if 'displayName' in current:merged['displayName']=current['displayName']
            for key in ('weapons','modes','archive','fragment'):
                if key in current:merged[key]=current[key]
            self.update(i,meta=merged,**fields)
    def _wait_final(self,i,p):
        # A recorder can briefly release its write handle while finalising the
        # container. Require an unchanged, closed file across several polls.
        last=None
        while not self.stop(i):
            if writing(p):
                last=None
            else:
                s=p.stat()
                current=s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns
                if current!=last:
                    last=current
                    since=time.monotonic()
                elif time.monotonic()-since>=.6:
                    return fingerprint(p)
            self.stopping.wait(.2)
        raise InterruptedError()
    def _offline(self,i,p,meta):
        duration=meta['duration']
        selected=meta.get('analysisDevice') or environment.preferences()['analysisDevice']
        meta['analysisDevice']=selected
        self.timing(i,'识别',0)
        def identify(adapter):
            label='GPU '+selected[4:] if adapter else 'CPU'
            meta['analysis']=dict(device=adapter.name if adapter else 'CPU',label=label)
            self._analysis_update(i,meta)
            return label
        if fast_scan.eligible(meta):
            cmd,env=self._engine(packed=True)
            adapter=analysis_devices.adapter_for(selected)
            def attach(proc):self.running[i]=proc
            last=-1
            def progress(t,fps):
                nonlocal last
                if t>=last+.45:
                    self.metrics[i]=dict(fps=fps,stream=False)
                    self.timing(i,'识别',t/duration)
                    self.update(i,progress=t)
                    last=t
            soft=False
            while True:
                if self.stop(i):raise InterruptedError()
                label=identify(adapter)
                try:
                    report,events,hints,maps,observed=fast_scan.run(
                        p,duration,adapter,ENGINE,cmd,env,lambda:self.stop(i),attach,progress,self._reap,soft=soft)
                except (InterruptedError,disk_guard.DiskSpaceError):raise
                except Exception as exc:
                    if self.stop(i):raise InterruptedError() from None
                    standard=adapter is None
                    if isinstance(exc,fast_scan.DecoderError) and not soft:
                        soft=True
                        reason='改用软件解码，保留所选 GPU 推理'
                    elif adapter is not None:
                        adapter=None
                        reason='改用 CPU 重新分析'
                    else:
                        reason='改用常规分析'
                    self.log(i,reason+' · '+str(exc)[:300])
                    self.update(i,progress=0,error=reason)
                    self._plan(i,meta,scan='standard' if standard else 'gpu' if adapter else 'cpu')
                    last=-1
                    if standard:break
                    continue
                finally:
                    self.running.pop(i,None)
                if self.stop(i):raise InterruptedError()
                meta['analysis']=dict(report,label=label)
                # Commit only a complete stream. Discarded GPU attempts leave no rows.
                self.rescans[i]=events
                self.feed_hints[i]=hints
                self.map_spans[i]=maps
                return observed
        identify(None)
        meta['analysis'].update(provider='CPU',decoder='ffmpeg')
        if self.scan(i,p,False)+1.5<duration:
            raise RuntimeError('读取提前结束，已保留识别到的部分。')
        return None
    def analyse(self,i,live):
        job=self.job(i)
        p=Path(job['path']);now=0
        stamp=job['stamp']
        if live and p.suffix.lower() in {'.mp4','.mov','.mkv','.flv','.ts'}:
            self.update(i,status='录制中')
            finished=threading.Event()
            def monitor_writer():
                while not finished.wait(.35) and not self.stop(i):
                    if not writing(p):
                        with self.guard:
                            if not finished.is_set() and self.job(i)['status']=='录制中':
                                self.update(i,status='识别中')
                        return
            threading.Thread(target=monitor_writer,daemon=True).start()
            try:now=self.scan(i,p,True)
            except InterruptedError:raise
            except Exception as ex:self.log(i,'流式读取失败，封装后重扫。'+str(ex))
            finally:finished.set()
        if live:
            self.update(i,status='等封装',error='' if now else '等待文件关闭后重新分析')
            stamp=self._wait_final(i,p)
        if self.stop(i):raise InterruptedError()
        if not stamp or writing(p) or fingerprint(p)!=stamp:
            raise ValueError('原录像已改变，请重新选择后分析')
        meta=describe(p);dur=meta['duration']
        meta['added']=self.job(i)['meta'].get('added',time.time())
        meta['streamed']=bool(now)
        scan=None
        if not now or now+1.5<dur:
            meta['analysisDevice']=environment.preferences()['analysisDevice']
            scan=('cpu' if meta['analysisDevice']=='cpu' else 'gpu') if fast_scan.eligible(meta) else 'standard'
        archive=job['meta'].get('archive',{}).get('status')!='done'
        self._plan(i,meta,archive=p if archive else None,scan=scan)
        self._analysis_update(i,meta,stamp=stamp,error='')
        if archive:
            p=self._archive(i,p,stamp)
        if self.stop(i):raise InterruptedError()
        observed=None
        if not now or now+1.5<dur:
            if live:
                meta['fallback']=True
                # The final pass replaces the provisional events in place.
                self.rescans[i]=[]
            self._analysis_update(i,meta,status='识别中')
            observed=self._offline(i,p,meta)
        if self.stop(i):raise InterruptedError()
        with self.guard:
            self.timing(i,'校准',0)
            self.update(i,status='校准中')
        self.finish(i,p,meta,observed)
    def _replace_scan(self,i,events):
        """Reconcile in one transaction, retaining IDs, edits and tombstones."""
        previous=self.query("select * from events where job=? order by id",i)
        index=defaultdict(deque)
        by_pts={}
        for e in previous:
            kind=e['k']
            if kind in ('star','removed_star','pause','break','retired'):continue
            if kind in ('kill','removed_kill','review','rejected'):
                kind='kill'
                if e['pts'] is not None:by_pts[e['pts']]=e
            index[kind,e['raw']].append(e)
        protected={r['id'] for r in self.query("select e.id from events e join choices c on e.id=c.id where e.job=?",i)}
        used=set()
        for k,raw,b,side,peak in events:
            # Multiple raw detections can share a timestamp. A discarded
            # observation must not take the ID of a later confirmed row.
            if k=='kill' and not peak:continue
            same=index[k,raw]
            while same and same[0]['id'] in used:same.popleft()
            prior=by_pts.get(peak[1]) if peak and peak[1] is not None else None
            if not prior or prior['id'] in used:prior=same.popleft() if same else None
            if prior:
                ident=prior['id']
                used.add(ident)
                if prior['k']=='removed_kill' or prior['evidence']=='manual':continue
            else:
                ident=self.event(i,k,raw,b,side)
            if peak:t,pts,_=peak
            else:t,pts=raw,None
            self.write("update events set k=?,raw=?,t=?,battle=?,side=?,evidence=?,pts=? where id=?",
                       k,raw,t,b,side,'slide' if peak else 's3si',pts,ident)
        for e in previous:
            if (e['id'] not in used and e['id'] not in protected and e['evidence']!='manual'
                    and e['k'] not in ('removed_kill','star','removed_star','pause','break','retired','rejected','review')):
                self.write("update events set k='retired' where id=?",e['id'])

    def finish(self,i,p,meta,observed=None):
        pending=self.rescans.get(i)
        if pending is None:
            kills=self.query("select * from events where job=? and k='kill' and evidence!='manual' order by raw,id",i)
        else:
            kills=sorted((dict(raw=row[1],id=n) for n,row in enumerate(pending) if row[0]=='kill'),key=lambda e:e['raw'])
        hints=self.feed_hints.pop(i,[])
        maps=self.map_spans.pop(i,[])
        recovered=[]
        result,extra=refine(p,[e['raw'] for e in kills],lambda:self.stop(i),hints=hints,
                            observed=observed,maps=maps,recovered=recovered,
                            progress=lambda part:self.timing(i,'校准',part),duration=meta.get('duration'))
        meta['recoveredPts']=[p[1] for p in recovered]
        meta['mapSpans']=maps
        meta['unmatchedFeed']=[row['raw'] for n,row in enumerate(kills) if n not in result]
        # Independent, high-confidence slide-ins can fill missing OCR rows.
        # Keep the PTS as identity across retries and manual edits.
        extra=[peak for peak in extra if peak[2]>=.82]
        if self.stop(i):raise InterruptedError()
        self.timing(i,'写入结果',0)
        with catalog.atomic(self):
            if self.stop(i):raise InterruptedError()
            if pending is not None:
                peaks={kills[n]['id']:peak for n,peak in result.items()}
                rows=[(*row,peaks.get(n)) for n,row in enumerate(pending)]
                rows.extend(('kill',peak[0],0,'',peak) for peak in extra)
                self._replace_scan(i,rows)
            else:
                for n,e in enumerate(kills):
                    if n in result:
                        t,pts,_=result[n]
                        self.write("update events set t=?,pts=?,evidence='slide' where id=? and k='kill' and evidence!='manual'",t,pts,e['id'])
                    else:
                        self.write("update events set k='rejected' where id=? and k='kill' and evidence!='manual'",e['id'])
                for t,pts,_ in extra:
                    if not self.query("select id from events where job=? and (pts=? or (raw=? and k='removed_kill'))",i,pts,t):
                        self.event(i,'kill',t,ev='slide',pts=pts)
            meta.pop('review',None)
            meta['checked']=self.query("select count(*) as n from events where job=? and k='kill' and evidence='slide'",i)[0]['n']
            self.rescans.pop(i,None)
            self.estimates.pop(i,None)
            self._analysis_update(i,meta,status='已完成',progress=meta['duration'],error='')
    def star(self,i=None,t=None):
        if not i:
            r=self.query("select * from files where status='录制中' order by id desc limit 1")
            if not r:raise ValueError('当前没有跟随中的录像')
            i=r[0]['id'];t=r[0]['progress']
            if self.obs.get('active') and not self.obs.get('paused') and abs(self.obs.get('elapsed',0)-t)<8:t=self.obs['elapsed']
        if not math.isfinite(t) or t<0:raise ValueError('时间无效')
        return self.event(i,'star',float(t),ev='manual')
