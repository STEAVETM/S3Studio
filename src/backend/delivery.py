"""Isolated, single-worker delivery. The renderer receives a detached timeline snapshot."""
import datetime, json, threading, uuid
from pathlib import Path
import catalog, cover, editor, sequence
from task_eta import Estimate

def status(db):
    with db.guard:
        job=db.render
        if not job or job['status']!='running' or db.renderCancel.is_set():return job
        return dict(job,eta=db.renderEta.read())

def start(db,d,agent=False):
    with db.guard:
        if db.render and db.render['status']=='running':raise ValueError('已有渲染在进行中')
        profile,mask,timeline=d['profile'],d['mask'],d['timeline']
        if profile not in ('sample','master') or mask not in ('smart','strict','off') or timeline not in ('rough','fine'):
            raise ValueError('请选择有效的渲染预设和遮挡模式')
        if timeline=='rough':
            content=editor.guard(db,d['revision'])
            p=sequence.view(db,True,True,content)
            p['revision']=d['revision']
            p['version']=editor.record(db,'导出粗剪',content)
            p['mix']=editor.mix(db)
        else:
            p=sequence.view(db,True)
            if d['revision']!=p['revision']:raise ValueError('精剪已变化，请重新读取后再导出')
            missing=next((m for m in p['assets'] if m.get('offline')),None)
            if missing:raise ValueError('素材缺失 · '+missing['name']+'，请先恢复素材或移除时间轴上的引用')
        if p['seconds']<1/30-1e-6:raise ValueError('请先在时间线上添加素材')
        if p['seconds']>7200:raise ValueError('单次成片最长两小时，请拆分输出')
        if not any(x['track'] not in p['muted'] for x in p['clips']):
            raise ValueError('所有素材轨道均已关闭，请至少开启一条轨道')
        meta,cover_png=cover.snapshot(db)
        if meta:p['cover']=meta
        ident=uuid.uuid4().hex[:12]
        dest=db.home/'导出'/(datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+profile+'-'+ident)
        job=dict(id=ident,status='running',progress=0,message='正在检查素材',folder=str(dest),
                 profile=profile,mask=mask,timeline=timeline,version=p['version'],revision=p['revision'],agent=agent)
        cancel=threading.Event()
        db.render=job;db.renderCancel=cancel
        db.renderEta=Estimate('成片导出')
        db.renderWorker=threading.Thread(target=_work,args=(db,p,dest,job,cancel,cover_png),daemon=False,name='Video delivery')
        db.renderWorker.start()
        return status(db)

def _work(db,p,dest,job,cancel,cover_png=None):
    def update(**changes):
        with db.guard:
            if db.render['id']==job['id']:db.render={**db.render,**changes}
    def progress(val,msg):
        if cancel.is_set():raise InterruptedError()
        with db.guard:
            if db.render['id']!=job['id']:return
            if val>=.975:db.renderEta=Estimate('封装与检查')
            elif val>0:db.renderEta.advance((val-.01)/.96)
            update(progress=max(0,min(.9999,float(val))),message=str(msg))
    try:
        import production
        checked=set()
        for m in p['assets']:
            if cancel.is_set():raise InterruptedError()
            cache_key=(m['path'],m['stamp'])
            if cache_key not in checked:sequence.check_file(m);checked.add(cache_key)
        dest.mkdir(parents=True,exist_ok=False)
        data=dict(schema=1,timeline=job['timeline'],profile=job['profile'],mask=job['mask'],project=p)
        (dest/'工程快照.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8')
        out=Path(production.run(p,dest,job['profile'],job['mask'],cancel,progress,cover_png))
        if not out.is_file() or not out.stat().st_size:raise ValueError('未生成有效的输出文件')
        report=dest/'效果报告.json'
        details={'effectReport':json.loads(report.read_text(encoding='utf8'))} if report.is_file() else {}
        if cover_png:details['cover']=str(dest/'封面.png')
        update(status='done',progress=1,message='渲染完成',output=str(out),bytes=out.stat().st_size,**details)
    except InterruptedError:update(status='cancelled',message='渲染已取消')
    except Exception as err:update(status='error',message=str(err)[:300] or '渲染失败')

def cancel(db,ident=None,agent_only=False):
    with db.guard:
        job=db.render
        if ident and (not job or job['id']!=ident):raise ValueError('渲染任务 ID 不匹配')
        if job and job['status']=='running' and (not agent_only or job['agent']):
            db.renderCancel.set()
            db.render=dict(job,message='正在停止…')
        return dict(render=db.render)
