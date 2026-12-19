"""One local export queue per window or stdio client. No project database required."""
from pathlib import Path
import csv, os, re, threading, uuid, time
import disk_guard, shared_import
from task_eta import Estimate

_lock=threading.RLock()
_cancel=threading.Event()
_job=dict(id='',status='idle',progress=0,done=0,total=0,name='',folder='',error='')
_thread=None
_owner=None
_picking=False
_closing=False
_RUN=('running','cancelling')
_timer=None

def _status():
    if _job['status']=='running' and _timer:return dict(_job,eta=_timer.read())
    return dict(_job)

def _weight(item):
    # The catalog has exact trim ranges but may not yet know an uncut
    # video's duration. Don't open every file before starting the first.
    size=item.get('bytes') or 0
    if item.get('kind')!='video':return max(.05,size/100_000_000)
    if item.get('clip'):return max(.1,item['z']-item['a'])
    return max(.1,item.get('duration') or size/1_000_000)

def _check(stop):
    if stop.is_set():raise InterruptedError('已取消导出')

def _filename(index,item):
    path=Path(item['path'])
    name=item['name']
    if not item['clip'] and (not item.get('defaultName') or Path(name).suffix.lower() in (path.suffix.lower(),'.mp4')):
        name=Path(name).stem
    name=re.sub(r'[\x00-\x1f<>:"/\\|?*]','_',name).strip(' .')[:70] or '素材'
    suffix='.mp4' if item['kind']=='video' else path.suffix.lower()
    return f'{index+1:03d} {name}{suffix}'

def _cell(s):
    if isinstance(s,str) and s.lstrip().startswith(('=','@','-','+')):return "'"+s
    return s

def _run(job,stop,items,size,fps,root):
    try:
        import media_export
        weights=[_weight(i) for i in items]
        total=sum(weights)
        completed=0.
        _check(stop)
        directory=root/('S3素材_'+time.strftime('%Y%m%d_%H%M%S')+'_'+job['id'][:6])
        if not root.is_dir() or root.resolve()!=root:raise ValueError('导出位置已变化或无法访问')
        disk_guard.check(root)
        directory.mkdir(exist_ok=False)
        with _lock:job.update(folder=str(directory))
        with (directory/'素材清单.csv').open('x',encoding='utf-8-sig',newline='') as file:
            table=csv.writer(file)
            table.writerow(['序号','输出文件','原文件名','素材名','原片入点（秒）','原片出点（秒，不含）','模式','标签','源宽','源高','源帧率','目标规格','目标帧率'])
            file.flush()
            for n,entry in enumerate(items):
                _check(stop)
                disk_guard.check(directory)
                with _lock:job.update(name=entry['name'])
                if directory.resolve()!=directory:raise ValueError('导出目录已更改')
                item=shared_import.inspect(entry)
                _check(stop)
                target=directory/_filename(n,item)
                def update(value):
                    with _lock:
                        fraction=max(0,min(1,float(value)))
                        job['progress']=min(.99999,(completed+fraction*weights[n])/total)
                        if job is _job and _timer:_timer.advance(job['progress'])
                media_export.write(item,target,size,fps,stop,update)
                disk_guard.check(directory)
                video=item['kind']=='video'
                z=item['z'] if item['clip'] else item.get('duration','')
                table.writerow(map(_cell,[n+1,target.name,Path(item['path']).name,item['name'],
                                    item['a'],z,item.get('gameMode',''),' / '.join(item.get('tags',[])),
                                    item.get('width',''),item.get('height',''),item.get('rate',''),
                                    '原文件' if not video else ('原尺寸' if size=='source' else size+'p'),
                                    '' if not video else ('原帧率' if fps=='source' else fps)]))
                file.flush()
                completed+=weights[n]
                with _lock:job.update(done=n+1,progress=min(.99999,completed/total))
        with _lock:job.update(status='done',progress=1,name='')
    except InterruptedError:
        with _lock:job.update(status='cancelled')
    except Exception as error:
        with _lock:
            if stop.is_set():job.update(status='cancelled')
            else:job.update(status='error',error=str(error)[:380] or '导出失败')

def action(db,data,choose=None,*,allowed=None,owner=None):
    """Only a native folder picker or a validated, scoped MCP destination supplies the root."""
    global _job,_thread,_cancel,_owner,_picking,_timer
    op=data.get('action')
    with _lock:
        if op!='start':
            if owner and (_owner!=owner or not data.get('exportId')):raise ValueError('未找到本次导出任务')
            if op=='status' and not owner:return _status()
            if not _job['id'] or data.get('exportId')!=_job['id']:raise ValueError('导出任务已更新')
            if op=='cancel' and _job['status'] in _RUN:
                _cancel.set()
                _job.update(status='cancelling')
            elif op=='open' and not owner:
                p=Path(_job['folder'])
                if not _job['folder'] or not p.is_dir() or p.resolve()!=p:raise ValueError('没有可打开的导出文件夹')
                os.startfile(str(p))
            elif op not in ('status','cancel'):raise ValueError('未知导出操作')
            return _status()
        if _closing or _picking or _job['status'] in _RUN:raise ValueError('当前已有素材导出任务，请先等待完成或取消')
        _picking=True
    try:
        import media_export
        size=data.get('size','source');fps=data.get('fps','source')
        if size not in media_export.SIZES or fps not in media_export.FPS:raise ValueError('分辨率或帧率无效')
        selected=shared_import._selection(data['items'])
        if db is None and any(k.startswith('match-') for k in selected):
            raise ValueError('请先将工程内的整局存入素材库')
        items=shared_import._resolve(db,selected,allowed)
        if any(x.get('missing') or x.get('changed') for x in items):raise ValueError('所选素材已移动或改变，请刷新后重选')
        raw=choose()
        if not raw:return dict(dismissed=True)
        root=Path(raw).resolve(strict=True)
        if not root.is_dir():raise ValueError('请选择已存在的文件夹')
        disk_guard.check(root)
        # Recheck fingerprints and versions after the potentially long native dialog.
        if shared_import._resolve(db,selected,allowed)!=items:raise ValueError('所选素材已更新，请刷新后重选')
        with _lock:
            if _closing:raise ValueError('窗口正在关闭')
            _owner=owner
            _job=dict(id=uuid.uuid4().hex,status='running',progress=0,done=0,total=len(items),name=items[0]['name'],folder='',error='')
            _cancel=threading.Event()
            _timer=Estimate('批量导出')
            _thread=threading.Thread(target=_run,args=(_job,_cancel,items,size,fps,root),daemon=True,name='library-export')
            _thread.start()
            return _status()
    finally:
        with _lock:_picking=False

def revoke():
    with _lock:
        if _owner and _job['status'] in _RUN:
            _cancel.set()
            _job.update(status='cancelling')

def close():
    global _closing
    with _lock:
        _closing=True
        _cancel.set()
        thread=_thread
    if thread and thread.is_alive():thread.join()
