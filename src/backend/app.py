"""Per-project engine for the native S3 Studio 2 desktop window."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import disk_guard,preview_cache
from runtime_assets import asset as client_asset
from library import *
import integration,toolkit,filmstrip,select,editor,sequence,delivery,seekmap
from exporter import package,latest_folder
from obs_link import Link,register_hotkey
import http.server,secrets,re,urllib.parse,socket,shutil,uuid,argparse
from http.cookies import SimpleCookie
import environment,agent_api
from session import Session
from http import HTTPStatus
from concurrent.futures import ThreadPoolExecutor
from refine import read_frames,cv2

active={'录制中','识别中','校准中','等封装','排队'}
gate=threading.Lock()
thumb_lock=threading.Semaphore(2)
music_lock=threading.Semaphore(1)
cover_lock=threading.Semaphore(1)
def dialog(kind, suggested=None):
    if (kind=='movie' and (ROOT/'S3Studio2.exe').is_file()) or (Path(sys.executable).parent/'python312._pth').is_file():
        from bootstrap.dialogs import choose
        with gate:return choose(kind,suggested or getattr(db,'directory',None),environment.preferences()['sharedFolder'])
    return dialog_tk(kind,suggested)
def dialog_tk(kind,suggested=None):
    import tkinter as tk
    from tkinter import filedialog
    with gate:
        r=tk.Tk();r.withdraw();r.attributes('-topmost',True)
        try:
            if kind=='movie':
                return filedialog.asksaveasfilename(parent=r,title='导出成片',initialdir=str(suggested.parent),
                    initialfile=suggested.name,defaultextension='.mp4',filetypes=[('MP4 视频','*.mp4')],confirmoverwrite=True)
            if kind=='libraryExport':
                return filedialog.askdirectory(parent=r,title='选择导出位置（将新建独立文件夹）',mustexist=True)
            if kind=='shared':
                current=Path(environment.preferences()['sharedFolder'])
                return filedialog.askdirectory(parent=r,title='选择素材文件夹',initialdir=str(current if current.is_dir() else Path.home()))
            if kind=='cover':
                return filedialog.askopenfilenames(parent=r,title='导入封面图片',initialdir=str(db.directory),
                    filetypes=[('图片','*.png *.jpg *.jpeg *.webp *.bmp')])
            if kind=='fine':
                return filedialog.askopenfilenames(parent=r,title='导入视频、图片或音频',initialdir=str(db.directory),
                    filetypes=[('可用素材','*.mp4 *.m4v *.mov *.webm *.mkv *.png *.jpg *.jpeg *.webp *.bmp *.mp3 *.flac *.wav *.m4a *.ogg *.opus *.aac'),
                               ('画面','*.mp4 *.m4v *.mov *.webm *.mkv *.png *.jpg *.jpeg *.webp *.bmp'),('音频','*.mp3 *.flac *.wav *.m4a *.ogg *.opus *.aac')])
            if kind=='legacy':return filedialog.askopenfilename(parent=r,title='迁移可信旧库 · 请选择旧选片台的 data/library.db',filetypes=[('旧版素材库','*.db')])
            if kind=='dir':return filedialog.askdirectory(parent=r,title='选择 OBS 录像文件夹',initialdir=str(db.directory))
            return filedialog.askopenfilenames(parent=r,title='选择一份或多份录像',initialdir=str(db.directory),filetypes=[('视频','*.mp4 *.mkv *.m4v *.mov *.ts *.flv *.webm')])
        finally:r.destroy()
def num(a):
    x=float(a)
    if not math.isfinite(x) or x<0:raise ValueError('请输入有效的时间')
    return round(x,6)
def action(d):
    if d.get('op')=='preview':
        return server.preview.action(d)
    if d.get('op')=='killMarker':
        import kill_marks
        return kill_marks.edit(db,d)
    labels={'edit':'调整入选或入出点','reorder':'调整镜头顺序','resolve':'采纳提案','hit':'校对命中'}
    label=labels.get(d.get('op'))
    if d.get('op') in ('split','join','weapon','gameMode','removeStar','restoreStar'):
        with catalog.atomic(db):
            if 'revision' in d:editor.guard(db,d['revision'])
            return dispatch(d)
    if label and (d['op']!='resolve' or d.get('accept')):
        with db.guard:
            if 'revision' in d:editor.guard(db,d['revision'])
            editor.record(db,label+'前')
            result=dispatch(d)
            editor.record(db,label)
            return result
    return dispatch(d)
def dispatch(d):
    op=d['op']
    if op=='cover':
        import cover
        return cover.action(db,d,lambda:dialog('cover'))
    if op=='libraryExport':
        import library_export
        return library_export.action(db,d,lambda:dialog('libraryExport'))
    if op=='defaults':
        settings=environment.preferences()
        db.refresh_gap(settings)
        db.refresh_archives(settings)
        return settings
    if op=='effects':
        import effects
        return effects.catalogue()
    if op=='shared':
        import public_media
        if d['action']=='choose':
            p=dialog('shared')
            return public_media.scan(p) if p else dict(cancelled=True)
        return public_media.run(db,d['action'],d)
    if op=='stock':
        import stock_media
        return stock_media.manage(d.get('action','list'),lambda:dialog('fine'))
    if op=='fine':
        if d.get('action')=='import' and d.get('stock'):
            import stock_media
            result=sequence.import_local(db,[stock_media.resolve(d['stock'])],from_stock=True,ink=d.get('ink'))
        elif d.get('action')=='import':result=sequence.import_local(db,dialog('fine'))
        elif d.get('action')=='relink':result=sequence.relink(db,d,dialog('fine'))
        else:result=sequence.change(db,d)
        if isinstance(result,dict) and 'assets' in result:result['mediaRevision']=db.mediaRevision
        return result
    i=int(d.get('job') or 0);eid=int(d.get('id') or 0)
    if op=='view':
        with db.guard:return window.report(d)
    if op=='projectInfo':return dict(project=session.project.info(),missing=session.project.missing(db),instanceId=window.ident)
    if op=='backup':return session.backup()
    if op=='showProject':
        os.startfile(str(session.project.root))
        return {}
    if op=='mix':return editor.update_mix(db,d['patch'],d.get('revision'))
    if op=='history':return dict(items=editor.history(db))
    if op=='restore':return editor.restore(db,int(d['version']),d['revision'])
    if op=='render':
        return delivery.choose_output(db,d,session.project.name,lambda suggested:dialog('movie',suggested))
    if op=='stopRender':return delivery.cancel(db,d.get('renderId'))
    if op=='inbox':
        import inbox
        p=inbox.directory(db)
        if not p.is_dir():disk_guard.check(p)
        p.mkdir(exist_ok=True);os.startfile(str(p))
        return {}
    if op=='obsCompatibility':return integration.compatibility()
    if op=='provision':return integration.setup(db,d['mode'])
    if op=='restoreOBS':return integration.restore(db)
    if op=='clientConfig':return environment.config()
    if op=='access':
        with db.guard:
            enabled=d.get('agents') is True
            if enabled!=db.session['agents']:
                server.grant=secrets.token_hex(24)
                if enabled:
                    environment.write_json(server.registration,dict(instanceId=window.ident,port=server.server_port,
                                                                   pid=os.getpid(),token=server.agent))
            db.permission_epoch+=1
            db.session.update(agents=enabled,frames=enabled and d.get('frames') is True,
                              shared=enabled and d.get('shared') is True)
            db.autopilot=enabled and d.get('full') is True
            if not db.autopilot or not db.session['shared']:
                if 'library_export' in sys.modules:sys.modules['library_export'].revoke()
            if not db.autopilot:
                window.reset()
                delivery.cancel(db,agent_only=True)
            if not enabled:
                try:server.registration.unlink(missing_ok=True)
                except OSError:db.notice='协作已关闭，暂时未能移除失效的实例登记'
        return {}
    if op=='migrate':
        path=dialog('legacy')
        if not path:return {}
        result=catalog.migrate(db,path)
        db.refresh_archives(force=True)
        return result
    if op=='resolve':return catalog.resolve(db,d['uid'],d.get('accept') is True)
    if op=='reorder':return catalog.reorder(db,d['ids'])
    if op=='watch':
        with db.guard:
            db.watch=bool(d['value']);db.setpref('watch',db.watch);db.reset_watch()
    elif op=='directory':
        path=dialog('dir')
        if path:
            with db.guard:
                db.directory=Path(path);db.setpref('directory',str(path));db.reset_watch()
    elif op=='import':
        paths=dialog('file')
        if paths:return {'job':next(iter([db.enqueue(path) for path in paths]))}
    elif op=='star':
        if i and d.get('t') is not None:
            t=num(d['t']);j=db.job(i)
            end=max(j['progress'],j['meta'].get('duration',0))
            if t>end and j['status']=='录制中':
                import live_fragments
                end=max(end,live_fragments.query(i,Path(j['path']),limit=0).get('duration',0))
            if t>end:raise ValueError('标记超出当前录像')
            return {'star':db.star(i,t)}
        return {'star':db.star()}
    elif op in ('removeStar','restoreStar'):
        db.change_star(i,eid,restore=op=='restoreStar')
    elif op in ('planFragmentRecording','fragmentRecording','fragmentProgress'):
        import fragment_recording
        if op=='fragmentProgress':return fragment_recording.progress(db,i)
        scope=d.get('scope','all')
        if op=='planFragmentRecording':return fragment_recording.plan(db,i,scope)
        return fragment_recording.commit(db,i,scope,d.get('token'))
    elif op in ('planDeleteRecording','deleteRecording'):
        import recording_delete
        if op=='planDeleteRecording':return recording_delete.plan(db,i)
        return recording_delete.commit(db,i,d.get('token'))
    elif op=='renameRecording':return db.rename_recording(i,d.get('name'),d.get('previous'))
    elif op=='retry':return {'job':db.retry_analysis(i)}
    elif op=='supplement':return {'job':db.supplement(i)}
    elif op=='retryArchive':return {'job':db.retry_archive(i)}
    elif op=='cancel':db.cancel(i)
    elif op=='export':
        with db.guard:return package(db,d.get('scope','selected'),i)
    elif op=='folder':
        p=latest_folder(db,movies_only=d.get('moviesOnly') is True)
        os.startfile(str(p))
        return dict(folder=str(p))
    elif op=='gap':
        db.set_gap(None if d.get('follow') is True else num(d['value']))
    elif op=='obs':link.configure(bool(d['enabled']),int(d['port']),str(d.get('password','')),bool(d.get('chapters')))
    elif op=='shutdown':threading.Thread(target=server.shutdown,daemon=True).start()
    elif op in ('edit','split','join','weapon','gameMode','hit'):
        with db.guard:
            j=db.job(i)
            if not db.query('select id from events where id=? and job=?',eid,i):raise ValueError('无法匹配原事件')
            x=next((a for a in db.clips(i,source=op in ('split','join')) if a['id']==eid),None)
            if not x:raise ValueError('分组更新，请重选片段')
            if op=='edit':
                patch={k:str(d[k])[:160] for k in ['note','state'] if k in d}
                for k in ['a','z']:
                    if k in d:patch[k]=None if d[k] is None else num(d[k])
                a=patch.get('a',x['a']);z=patch.get('z',x['z'])
                first,last=catalog.trim_limits(x)
                hits=catalog.trim_hits(x,a,z)
                if hits!=x['hits']:patch['hits']=hits or None
                if a is not None and z is not None and (not 0<=a<=first<=last<z<=j['meta'].get('duration',1e8)+.0001 or any(not a<=t<z for t in hits.values())):
                    raise ValueError('入出点应包含本组的所有提示与手动命中，请先拆组或重置')
                if ('a' in patch or 'z' in patch) and (a is None or z is None) and hits:
                    patch['a']=max(0,min(first-(8 if x['kind']=='star' else 4),*hits.values()))
                    patch['z']=min(j['meta'].get('duration') or 1e8,max(last+2.2,max(hits.values())+.001))
                if 'state' in patch:
                    order=[v['id'] for v in catalog.contents(db)[2] if v['id']!=eid]
                    if patch['state']=='keep':order.append(eid)
                    db.setpref('sequence',order)
                db.save(eid,**patch)
            elif op=='hit':
                h=int(d['event']);hits=x['hits'].copy()
                if h not in [e['id'] for e in x['events']]:raise ValueError('找不到这条事件')
                if d.get('t') is None:hits.pop(str(h),None)
                else:
                    t=num(d['t'])
                    if not x['a']<=t<x['z']:raise ValueError('请先向前或向后扩展区间')
                    hits[str(h)]=t
                db.save(eid,hits=hits)
            elif op in ('weapon','gameMode'):
                db.label(x,op,d['value'])
            elif op=='split':
                h=int(d['event'])
                if h not in [a['id'] for a in x['events'][1:]]:raise ValueError('请选择第二条及之后的提示')
                right={str(e['id']) for e in x['events'][[e['id'] for e in x['events']].index(h):]}
                for anchor,part in [(eid,False),(h,True)]:
                    hits={k:t for k,t in x['hits'].items() if (k in right)==part}
                    db.save(anchor,**({'split':True} if part else {}),a=None,z=None,hits=hits)
            else:
                if not x['choice'].get('split'):raise ValueError('当前组没有手动拆分')
                db.save(eid,split=False)
                whole=next((g for g in db.clips(i,source=True) if any(e['id']==eid for e in g['events'])),None)
                if whole and whole['id']!=eid:
                    hits={**whole['hits'],**x['hits']}
                    start=min(whole['a'],x['a'],*hits.values())
                    stop=max(whole['z'],x['z'],*(t+.001 for t in hits.values()))
                    choice=dict(a=start,z=min(stop,j['meta'].get('duration') or stop),hits=hits)
                    if x['choice'].get('state')=='keep':choice['state']='keep'
                    db.save(whole['id'],**choice)
                    db.save(eid,a=None,z=None,hits=None,state=None)
                    db.setpref('sequence',list(dict.fromkeys(whole['id'] if n==eid else n for n in db.pref('sequence',[]))))
    else:raise ValueError('不支持的操作')
    return {}
def storage_warning(db):
    # The dashboard polls every 650 ms. Reuse messages briefly, never use this
    # cached value to permit a write.
    now=time.monotonic()
    if now>=getattr(db,'next_storage_check',0):
        cfg=environment.preferences()
        paths=[db.home,cfg['sharedFolder'],cfg['sharedIndex']]
        try:
            paths.append(preview_cache._tempdir())
            db.storage_message=disk_guard.warning(paths)
        except disk_guard.DiskSpaceError as exc:
            db.storage_message=str(exc)
        db.next_storage_check=now+2
    return db.storage_message

def state(i,known=None):
    extra=dict(diskWarning=storage_warning(db),project=session.project.info(),instanceId=window.ident,dockUrl=server.url+'/dock?access='+server.dock,shared=db.pref('shared',False),
               command=window.pending[0] if window.pending else None,autopilot=db.autopilot,fineVersion=sequence.head(db),mediaRevision=db.mediaRevision,render=delivery.status(db),
               agents=db.pref('agents',False),frames=db.pref('frames',False))
    if known==db.catalog:
        ticks=db.query("select id,progress from files where status in ('录制中','识别中','校准中','等封装','排队')")
        with db.guard:
            backfill=db.estimates.keys()-{r['id'] for r in ticks}
            if backfill:
                ticks.extend(db.query("select id,progress from files where id in ("+','.join('?' for _ in backfill)+")",*backfill))
        for row in ticks:row['eta']=db.estimate(row['id'])
        return dict(ticks=ticks,rev=db.generation,obs=db.obs,hotkey=db.hotkey,notice=db.notice,**extra)
    jobs,clips,seq=catalog.contents(db)
    return dict(jobs=jobs,clips=clips,sequence=[x['id'] for x in seq],watch=db.watch,folder=str(db.directory),gap=db.gap,followGap=db.follow_gap,
        pending=db.pref('pending',[]),**extra,
        tracks=editor.tracks(db),mix=editor.mix(db),editRevision=editor.revision(db,(jobs,clips,seq)),
        obsMode='existing' if db.pref('obsMode')=='existing' else '',canRestoreOBS=bool(db.pref('beforeOBS')),format=db.pref('format',''),
        hotkey=db.hotkey,obs=db.obs,notice=db.notice,rev=db.generation,catalog=db.catalog)

class FragmentBoundary:
    """Find complete MP4 media boxes without loading payloads. Keep one offset per live file."""
    def __init__(self):
        self.offsets={}
        self.lock=threading.Lock()
    def snapshot(self,p,i):
        size=p.stat().st_size
        if p.suffix.lower() not in ('.mp4','.m4v','.mov'):return size
        with self.lock,p.open('rb') as f:
            last=self.offsets.get(i,0)
            if last>size:last=0
            offset=last
            while offset+8<=size:
                f.seek(offset)
                h=f.read(16)
                if len(h)<8:break
                n=int.from_bytes(h[:4],'big')
                if n==1:
                    if len(h)<16:break
                    n=int.from_bytes(h[8:16],'big')
                    if n<16:break
                if n<8 or n>size-offset:break
                offset+=n
                if h[4:8]==b'mdat':last=offset
            if len(self.offsets)>=32:self.offsets.clear()
            self.offsets[i]=last
            return last
boundary=FragmentBoundary()
recent_summary=None
class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self,*a):pass
    def ok(self,code=200,content='application/json; charset=utf-8',size=0):
        self.send_response(code);self.send_header('Content-Type',content)
        self.send_header('X-Content-Type-Options','nosniff');self.send_header('Cache-Control','no-store')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'self'; frame-ancestors 'none'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval'; img-src 'self' data:; media-src 'self' blob:; object-src 'none'; base-uri 'none'")
        self.send_header('Content-Length',str(size))
    def send(self,data,code=200,typ='application/json; charset=utf-8'):
        if not isinstance(data,bytes):data=json.dumps(data,ensure_ascii=False).encode()
        self.ok(code,typ,len(data));self.end_headers();self.wfile.write(data)
    def allowed(self):
        if self.headers.get('Host')!=server.address:return False
        if self.headers.get('Origin',server.url)!=server.url:return False
        return self.headers.get('Sec-Fetch-Site','none') in ('same-origin','none')
    def do_POST(self):
        with server.drain:
            if server.closing:return self.send_error(503)
            server.inflight+=1
        try:self.post()
        finally:
            with server.drain:
                server.inflight-=1
                server.drain.notify_all()
    def post(self):
        self.connection.settimeout(30)
        u=urllib.parse.urlparse(self.path)
        key=self.headers.get('X-Local-Key')
        if server.standalone and u.path not in ('/action','/shutdown'):return self.send_error(403)
        dock=u.path=='/action' and key==server.dock
        keys={'/action':server.token,'/cover':server.token,'/agent':server.agent,'/music':server.token,'/shutdown':server.stopkey}
        if not self.allowed() or u.path not in keys or (not dock and key!=keys[u.path]):return self.send_error(403)
        if u.path=='/shutdown':
            self.send(dict(closing=True))
            threading.Thread(target=server.shutdown,daemon=True).start()
            return
        try:
            size=int(self.headers.get('Content-Length',0))
            if u.path=='/cover':
                if not 0<size<=16*1024*1024:raise ValueError('封面文件太大')
                with cover_lock:
                    d=json.loads(self.rfile.read(size))
                    if d.get('op')!='cover' or d.get('action') not in ('confirm','capture'):
                        return self.send_error(403)
                    return self.send(action(d))
            if u.path=='/music':
                with music_lock:
                    self.connection.settimeout(60)
                    query=urllib.parse.parse_qs(u.query)
                    if not query.get('revision'):raise ValueError('缺少配乐对应的粗剪版本')
                    result=editor.receive(db,self.rfile,size,query['name'][0],expected=query['revision'][0])
                return self.send(result)
            if not 0<size<=2097152:raise ValueError('请求太长')
            d=json.loads(self.rfile.read(size))
            if server.standalone:
                if d.get('op')=='libraryExport':return self.send(dispatch(d))
                if (d.get('op')!='shared' or d.get('action') not in ('search','inspect','choose','refresh','default','tag','clip','setRemoved','rename')
                        or d.get('kind')=='match' or str(d.get('id','')).startswith('match-')):
                    return self.send_error(403)
                return self.send(dispatch(d))
            if u.path=='/agent':
                with db.guard:
                    if d.get('instanceId')!=window.ident or not db.session['agents']:return self.send_error(403)
                    if d['name']=='_identify':
                        return self.send(dict(instanceId=window.ident,project=session.project.info(),grant=server.grant,
                                              full=db.autopilot,frames=db.session['frames'],shared=db.session['shared'],view=window.view))
                    if d.get('grant')!=server.grant:return self.send_error(403)
                    agent_api.validate('desktop',d['name'],d['arguments'])
                    db.request_context.epoch=db.permission_epoch
                result=agent_api.invoke(session,d['name'],d['arguments'],window)
                with db.guard:
                    if not db.pref('agents',False):return self.send_error(403)
                return self.send(result)
            if dock:
                if d.get('op') not in ('star','removeStar','restoreStar'):return self.send_error(403)
                if d['op']=='star':d={'op':'star'}
                else:
                    last=db.query("select id from files order by (status='录制中') desc,id desc limit 1")
                    if not last or d.get('job')!=last[0]['id']:return self.send_error(403)
            self.send(action(d))
        except (ConnectionAbortedError,BrokenPipeError,ConnectionResetError):return
        except Exception as e:self.send({'error':str(e)[:220]},400)
    def do_GET(self):
        if not self.allowed():return self.send_error(403)
        u=urllib.parse.urlparse(self.path)
        q=urllib.parse.parse_qs(u.query)
        try:
            if server.standalone and u.path not in ('/','/shared-media','/shared-thumb','/shared.js','/shared.css','/shared_export.css','/shared_export.js','/task_eta.js','/controls.css','/shortcuts.js'):
                return self.send_error(403)
            if u.path=='/':
                if q.get('ticket') and server.ticket and q['ticket'][0]==server.ticket:
                    with gate:
                        if q['ticket'][0]!=server.ticket:return self.send_error(403)
                        server.ticket=None
                    self.ok(303)
                    self.send_header('Set-Cookie',server.cookie+'='+server.cookievalue+'; HttpOnly; SameSite=Strict; Path=/')
                    self.send_header('Location','/')
                    self.end_headers()
                    return
                c=SimpleCookie(self.headers.get('Cookie',''))
                if server.cookie not in c or c[server.cookie].value!=server.cookievalue:return self.send_error(403)
                page='library.html' if server.standalone else 'index.html'
                return self.send(client_asset(page).decode('utf8').replace('__KEY__',server.token).encode(),typ='text/html; charset=utf-8')
            if u.path in ('/preview_load.css','/preview_load.js','/preview_reader.js','/preview.js'):
                return self.send(client_asset(u.path[1:]),typ='text/css; charset=utf-8' if u.path.endswith('css') else 'text/javascript; charset=utf-8')
            if u.path=='/preview-block':
                if q.get('key',[''])[0]!=server.token:return self.send_error(403)
                return self.send(server.preview.block(q['revision'][0],int(q['block'][0]),int(q.get('divisor',['2'])[0])),typ='application/octet-stream')
            if u.path=='/rnnoise.wasm':
                return self.send((ROOT/'rnnoise.wasm').read_bytes(),typ='application/wasm')
            if u.path in ('/voice_worklet.js','/voice_core.js'):
                return self.send(client_asset(u.path[1:]),typ='text/javascript; charset=utf-8')
            if u.path=='/dock':
                if q.get('access',[''])[0]!=server.dock:return self.send_error(403)
                return self.send(client_asset('dock.html').decode('utf8').replace('__KEY__',server.dock).encode(),typ='text/html; charset=utf-8')
            if u.path in ('/ink-map.png','/hit-rays.png','/schedule-notice.png','/disconnect-notice.png','/connection-error-notice.png',
                          '/squid-spin.png','/ink-curtain.png'):
                return self.send((ROOT/u.path[1:]).read_bytes(),typ='image/png')
            if u.path in ('/shared-media','/shared-thumb') and q.get('key',[''])[0]==server.token:
                import public_media
                if server.standalone and q['id'][0].startswith('match-'):return self.send_error(403)
                item=public_media.checked(db,dict(id=q['id'][0],revision=q['revision'][0]))
                if u.path=='/shared-media':return self.video(Path(item['path']))
                with thumb_lock:
                    image=public_media.thumb(item['path'],item['stamp'],item['kind'],item['a'],item['z'])
                return self.send(image,typ='image/jpeg')
            if u.path in ('/live.js','/shared.js','/shared.css','/shared_export.js','/task_eta.js','/shared_export.css','/preferences.js','/desktop.css','/desktop.js','/studio.css','/timeline.css','/studio.js','/timeline.js','/mix.js','/mix.css','/keyframes.js','/audio_fx.js','/audio_limiter.js','/preview_fx.js','/visual_fx.js','/fine.js','/fine.css','/controls.css'):
                return self.send(client_asset(u.path[1:]),typ='text/css; charset=utf-8' if u.path.endswith('css') else 'text/javascript; charset=utf-8')
            if u.path in ('/captions.css','/captions.js','/studio16.css','/stock.js','/cover.js','/cover.css','/shortcuts.js'):
                return self.send(client_asset(u.path[1:]),typ='text/css; charset=utf-8' if u.path.endswith('css') else 'text/javascript; charset=utf-8')
            if u.path in ('/cover-image','/cover-preview','/cover-frame','/cover-font'):
                if q.get('key',[''])[0]!=server.token:return self.send_error(403)
                if u.path=='/cover-font':
                    from captions import FONTS
                    name=FONTS.get(q.get('name',[''])[0])
                    if not name:return self.send_error(404)
                    return self.send((ROOT/'fonts'/name).read_bytes(),typ='font/'+name.rsplit('.',1)[1])
                import cover
                if u.path=='/cover-frame':
                    from render_video import poster_frame
                    with cover_lock:
                        with db.guard:
                            snap=sequence.view(db,True)
                            if q.get('revision',[''])[0]!=snap['revision']:
                                raise ValueError('精剪版本已变化，请关闭封面编辑后重试')
                        return self.send(poster_frame(snap,num(q['t'][0])),typ='image/png')
                if u.path=='/cover-preview':
                    return self.send(cover.preview(db),typ='image/png')
                with thumb_lock:
                    data,mime=cover.image(db,q['id'][0])
                return self.send(data,typ=mime)
            if u.path=='/stock-thumb' and q.get('key',[''])[0]==server.token:
                import stock_media,public_media
                path=stock_media.resolve(q['id'][0])
                if 'ink' in q:
                    return self.send(stock_media.colored(path,q['ink'][0]),typ='image/png')
                if path.suffix.lower()=='.png' and path.stat().st_size<1500000:
                    return self.send(path.read_bytes(),typ='image/png')
                with thumb_lock:
                    data=public_media.thumb(str(path),'',stock_media.kind(path),0,1)
                return self.send(data,typ='image/jpeg')
            if u.path=='/asset-thumb' and q.get('key',[''])[0]==server.token:
                with thumb_lock:
                    image,mime=sequence.bin_thumbnail(db,q['id'][0])
                return self.send(image,typ=mime)
            if u.path in ('/asset','/music','/peaks') and q.get('key',[''])[0]==server.token:
                if u.path=='/asset':
                    if 'reverse' in q:
                        import reverse_media
                        return self.video(reverse_media.preview(db,q['id'][0],q['reverse'][0]))
                    return self.video(sequence.asset_path(db,q['id'][0]))
                if u.path=='/peaks' and 'asset' in q:
                    with music_lock:peaks=sequence.peaks(db,q['asset'][0])
                    return self.send(peaks,typ='application/octet-stream')
                m=editor.music(db,q['id'][0]);p=editor.path_for(db,m)
                if u.path=='/music':return self.video(p)
                return self.send((p.parent/'peaks.bin').read_bytes(),typ='application/octet-stream')
            if u.path=='/favicon.ico':return self.send(b'',204,'image/x-icon')
            if u.path=='/live' and self.headers.get('X-Local-Key')==server.dock:
                global recent_summary
                with db.guard:
                    ids=db.query("select id from files order by (status='录制中') desc,id desc limit 1")
                    j=db.job(ids[0]['id']) if ids else None
                    if j:j=dict(id=j['id'],name=Path(j['path']).name,progress=j['progress'],status=j['status'])
                    tag=(db.catalog,j['id'] if j else None)
                    if not recent_summary or recent_summary[0]!=tag:
                        items=db.clips(j['id']) if j else []
                        recent_summary=(tag,dict(count=sum(x['count'] for x in items),groups=len(items),clips=[{k:x[k] for k in ('id','job','kind','count','first','verified','wipe','gaps')} for x in items[-25:][::-1]]))
                    data={'job':j,'watch':db.watch,'key':db.hotkey,**recent_summary[1]}
                return self.send(data)
            if u.path=='/ping':return self.send({'app':'s3studio2','version':environment.VERSION})
            if u.path=='/state' and self.headers.get('X-Local-Key')==server.token:
                with db.guard:data=state(int(q.get('job',['0'])[0]),int(q.get('known',['-1'])[0]))
                return self.send(data)
            if u.path=='/fragments' and self.headers.get('X-Local-Key')==server.token:
                import live_fragments
                j=db.job(int(q['job'][0]))
                if j['status'] not in ('录制中','等封装','识别中','校准中','已完成'):
                    return self.send(dict(supported=False))
                t=num(q['time'][0]) if 'time' in q else None
                after=int(q['after'][0]) if 'after' in q else None
                result=live_fragments.query(j['id'],Path(j['path']),time=t,after=after,limit=max(0,min(6,int(q.get('count',['3'])[0]))))
                return self.send(result)
            if u.path=='/snapshot' and self.headers.get('X-Local-Key')==server.token:
                j=db.job(int(q['job'][0]));p=Path(j['path'])
                size=boundary.snapshot(p,j['id']) if j['status']=='录制中' else p.stat().st_size
                return self.send({'limit':size})
            if u.path=='/strip' and self.headers.get('X-Local-Key')==server.token:
                j=db.job(int(q['job'][0]))
                def stale():
                    return bool(select.select([self.connection],[],[],0)[0])
                if 'live' in q and j['status']!='已完成':
                    import live_fragments
                    buf=live_fragments.thumbnails(j['id'],Path(j['path']),num(q['a'][0]),num(q['z'][0]),int(q['count'][0]),stale)
                else:
                    buf=filmstrip.render(j,num(q['a'][0]),num(q['z'][0]),int(q['count'][0]),stale)
                if buf is None:return self.send(b'',204,'image/jpeg')
                return self.send(buf,typ='image/jpeg')
            if u.path in ('/video','/thumb') and q.get('key',[''])[0]==server.token:
                j=db.job(int(q['job'][0]));p=Path(j['path'])
                if not p.is_file():return self.send_error(404)
                if u.path=='/thumb':
                    t=num(q['time'][0]);cache=db.home/'thumbs'
                    thumb=cache/f"{j['id']}-{int(t*10)}.jpg"
                    if thumb.exists():return self.send(thumb.read_bytes(),typ='image/jpeg')
                    if j['status']!='已完成':return self.send_error(409)
                    with thumb_lock:
                        frames=read_frames(p,t,t+.25)
                        try:im=next(frames)[0].reformat(width=320,height=180,format='bgr24').to_ndarray()
                        finally:frames.close()
                        ok,arr=cv2.imencode('.jpg',im,[cv2.IMWRITE_JPEG_QUALITY,84])
                        buf=arr.tobytes()
                        try:
                            disk_guard.check(cache,len(buf))
                            cache.mkdir(exist_ok=True)
                            thumb.write_bytes(buf)
                        except disk_guard.DiskSpaceError:pass
                        return self.send(buf,typ='image/jpeg')
                return self.video(p,int(q.get('limit',['0'])[0]),j['status']=='已完成')
            self.send_error(404)
        except (ConnectionAbortedError,ConnectionResetError,BrokenPipeError):pass
        except Exception as e:self.send({'error':str(e)[:180]},400)
    def video(self,p,limit=0,final=True):
        stat=p.stat()
        prefix=seekmap.header(p,stat) if final and not limit else b''
        size=stat.st_size+len(prefix)
        if limit>0:size=min(limit,size)
        m=re.fullmatch(r'bytes=(\d*)-(\d*)',self.headers.get('Range',''))
        lo=0;hi=size-1
        if m:
            if m[1]:lo=int(m[1]);hi=min(hi,int(m[2] or hi))
            elif m[2]:lo=max(0,size-int(m[2]))
        if lo>hi:return self.send_error(416)
        typ={'.webm':'video/webm','.mkv':'video/x-matroska','.mov':'video/quicktime','.mp3':'audio/mpeg',
             '.wav':'audio/wav','.flac':'audio/flac','.aac':'audio/aac','.m4a':'audio/mp4','.opus':'audio/ogg',
             '.ogg':'audio/ogg','.png':'image/png','.jpg':'image/jpeg','.jpeg':'image/jpeg','.webp':'image/webp','.bmp':'image/bmp'}.get(p.suffix.lower(),'video/mp4')
        self.ok(206 if m else 200,typ,hi-lo+1)
        self.send_header('Accept-Ranges','bytes')
        if m:self.send_header('Content-Range',f'bytes {lo}-{hi}/{size}')
        self.end_headers()
        if lo<len(prefix):
            self.wfile.write(prefix[lo:hi+1])
            lo=len(prefix)
            if lo>hi:return
        with p.open('rb') as f:
            f.seek(lo-len(prefix));left=hi-lo+1
            while left>0:
                data=f.read(min(262144,left))
                if not data:return
                self.wfile.write(data);left-=len(data)
class LocalServer(http.server.ThreadingHTTPServer):
    standalone=False
    daemon_threads=True
    allow_reuse_address=False
    request_queue_size=48
    def __init__(self,*args):
        self.drain=threading.Condition()
        self.inflight=0
        self.closing=False
        super().__init__(*args)
    def shutdown(self):
        with self.drain:
            self.closing=True
        super().shutdown()
    def finish_requests(self):
        with self.drain:
            self.closing=True
            self.drain.wait_for(lambda:not self.inflight)
        if 'library_export' in sys.modules:sys.modules['library_export'].close()

def watch_parent(pid, target):
    win=ctypes.WinDLL('kernel32',use_last_error=True)
    win.OpenProcess.restype=ctypes.c_void_p
    handle=win.OpenProcess(0x100000,False,pid)
    if handle:
        win.WaitForSingleObject(ctypes.c_void_p(handle),0xffffffff)
        win.CloseHandle(ctypes.c_void_p(handle))
    target.shutdown()

def main():
    global db,session,window,server,link
    p=argparse.ArgumentParser()
    p.add_argument('--project',type=Path,required=True)
    p.add_argument('--create',action='store_true')
    p.add_argument('--legacy',type=Path)
    p.add_argument('--parent',type=int,required=True)
    p.add_argument('--ready',type=Path,required=True)
    p.add_argument('--smoke',action='store_true')
    arg=p.parse_args()
    if arg.ready.exists():raise ValueError('临时握手文件已存在')
    try:
        environment.running()
        session=Session(arg.project,create=arg.create,legacy=arg.legacy)
        try:
            db=session.db
            link=Link(db)
            window=agent_api.WindowState(uuid.uuid4().hex)
            with LocalServer(('127.0.0.1',0),Handler) as server:
                from preview_cache import PreviewCache
                server.preview=PreviewCache(db)
                server.address='127.0.0.1:'+str(server.server_port)
                server.url='http://'+server.address
                server.token=secrets.token_hex(24)
                server.agent=secrets.token_hex(32)
                server.registration=environment.home()/'Instances'/(window.ident+'.json')
                server.dock=secrets.token_hex(24)
                server.ticket=secrets.token_hex(32)
                server.stopkey=secrets.token_hex(32)
                server.cookie='s3_'+window.ident
                server.cookievalue=secrets.token_hex(32)
                if not arg.smoke and not os.getenv('S3STUDIO2_HOME'):
                    threading.Thread(target=register_hotkey,args=(db,),daemon=True).start()
                data=dict(url=server.url+'/?ticket='+server.ticket,origin=server.url,instanceId=window.ident,
                          projectId=session.project.id,name=session.project.name,path=str(session.project.path),
                          shutdownUrl=server.url+'/shutdown',shutdownKey=server.stopkey)
                if arg.smoke:data['uiKey']=server.token
                environment.write_json(arg.ready,data)
                threading.Thread(target=watch_parent,args=(arg.parent,server),daemon=True).start()
                try:server.serve_forever(.2)
                except KeyboardInterrupt:pass
                finally:
                    server.finish_requests()
                    server.preview.close()
                    try:server.registration.unlink(missing_ok=True)
                    except OSError:pass
                    link.configure(False,4455,'',False)
        finally:
            session.close()
    except Exception as exc:
        if 'server' not in globals() or not hasattr(server,'ticket'):
            environment.write_json(arg.ready,dict(error=str(exc)[:500]))
        raise

if __name__=='__main__':main()
