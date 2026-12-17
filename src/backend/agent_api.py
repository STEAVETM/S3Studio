"""One tool catalogue and one editorial implementation shared by the two MCP transports."""
import base64, json, os, time
from pathlib import Path
import disk_guard
import toolkit as tk
import delivery

PATH = dict(type='string',minLength=1,maxLength=2048)
NAME = dict(type='string',minLength=1,maxLength=80)
WSPACE = tk.enum('select','rough','fine')
TAG = dict(type='string',minLength=1,maxLength=64)
PICK = tk.fields(dict(id=tk.TEXT,**tk.REV),['id','revision'])
QUERY = dict(root=tk.TEXT,text=PATH,tags=tk.arr(TAG,32,0),gameMode=tk.GAME_MODE,kind=tk.enum('video','image','audio','clip','match','savedMatch','savedPick'),
             dateField=tk.enum('added','modified'),since=tk.TIME,until=tk.TIME,sort=tk.enum('added','modified','name'),**tk.PAGE)
tk.READ.add('search_library')
tk.READ.update({'get_context','list_instances','list_projects','project_health','preview_asset','list_sources'})
def tool(name, description, props=None, required=()):
    return tk.spec(name,description,props or {},required)

EXTRA = [
    tool('save_picks_to_library','全权模式并已授权素材库时，保存入选片段及事件、标签、备注。跟随首选项自动归档原录像或仅登记引用。ids 和 revision 取 get_sequence。用 search_library 的 savedPick 查询。',dict(ids=tk.arr(tk.ID,500),**tk.REV),['ids','revision']),
    tool('export_library_items','导出素材到独立文件夹，完整视频、选段和整局各生成一个 MP4，图片与音频按原文件复制。默认沿用原分辨率与帧率。后台可不打开项目，保存至工作区。桌面需素材库与全权授权，保存至当前工程导出目录。',dict(items=tk.arr(PICK,200),size=tk.enum('source','540','720','1080','1440','2160'),fps=tk.enum('source','24','25','30','50','60','24000/1001','30000/1001','60000/1001')),['items']),
    tool('library_export_status','按导出任务 id 获取进度、输出目录和错误。',dict(exportId=tk.TEXT),['exportId']),
    tool('cancel_library_export','取消此次素材导出，保留完成的独立文件。',dict(exportId=tk.TEXT),['exportId']),
    tool('search_library','搜索素材，日期为 Unix 秒，起点含、终点不含，标签取交集。gameMode 省略时不限模式，空串仅查待确认。kind=match 列出当前工程已分析的完整对局，kind=savedMatch 只查已存整局，kind=savedPick 只查已存入选片段，kind=clip 搜索素材库命名区间。',QUERY),
    tool('add_library_items','全权模式。按 search_library 的条目 id 和 revision 批量添加至当前项目「素材库」。可混选完整对局和片段。不会改变时间线。',dict(items=tk.arr(PICK,200)),['items']),
    tool('get_context','获取当前模式、工程、授权、活动任务。桌面附实时工作区、秒数、录像和上一条窗口指令回执。'),
    tool('project_health','检查已登记的失联和变更素材，分页返回。',tk.PAGE),
    tool('backup_project','全权模式。将当前数据库制作成工程内 AutoSave 快照，外部素材不复制。'),
    tool('preview_asset','在获准传帧时读取任意已登记视频或图片的一帧。asset 取 list_assets，time 为素材原片秒。',dict(asset=tk.TEXT,time=tk.TIME),['asset']),
    tool('add_marker','在已完成录像的指定原片秒添加标星，标星可以用作普通粗剪区间的锚点。',dict(job=tk.ID,time=tk.TIME),['job','time']),
    tool('set_marker_visible','删除或恢复手动标星。只接受标星对应的事件编号和 get_sequence 的 revision。',dict(job=tk.ID,id=tk.ID,visible=tk.BOOL,**tk.REV),['job','id','visible','revision']),
    tool('edit_kill_marker','全权模式。使用原片秒 time 添加或移动本人击杀点。删除或移动用 inspect_clip 返回的 events[].id 作为 event。undo 传上次操作返回的 undoToken。每次传入最新 revision。',dict(job=tk.ID,action=tk.enum('add','remove','move','undo'),event=tk.ID,time=tk.TIME,undoToken=tk.TEXT,**tk.REV),['job','action','revision']),
    tool('set_clip_weapon','全权模式。记录用户已确认的武器标签，weapon 取 list_weapon_labels 的一项，空串恢复待确认。id 为片段编号，有局号时会应用于同一局。',dict(id=tk.ID,weapon=dict(type='string',maxLength=32),**tk.REV),['id','weapon','revision']),
    tool('set_clip_mode','全权模式。记录用户确认的单个模式。gameMode 取 list_game_modes 的一项，空串恢复待确认。有局号则同步同局片段，否则仅修改 id 指向的片段。revision 取 get_sequence。',dict(id=tk.ID,gameMode=tk.GAME_MODE,**tk.REV),['id','gameMode','revision']),
    tool('cancel_analysis','停止指定未完成的录像识别，保留已有标记。',dict(job=tk.ID),['job'])
]
DESKTOP = [
    tool('list_instances','列出用户已开启 Agent 协作的工作台窗口。仅返回此刻在线的实例。'),
    tool('attach_instance','显式绑定用户指定的实例。若目标关闭或撤权，必须重新绑定。',dict(instanceId=tk.TEXT),['instanceId']),
    tool('detach_instance','释放当前绑定，保持桌面窗口打开。'),
    tool('control_window','在全权模式下控制已绑定的工作台。select 使用录像秒，rough 使用入选累计秒，fine 使用成片秒。job 仅配 select。通过 get_context 查看 seq 确认执行结果。',
         dict(workspace=WSPACE,job=tk.ID,time=tk.TIME,transport=tk.enum('play','pause')))
]
HEADLESS = [
    tool('save_match_to_library','将 search_library 的整局按原时间范围存为跨工程的素材片段。原片需在授权范围，是否复制到素材库目录由自动归档设置决定。',dict(id=tk.TEXT,**tk.REV),['id','revision']),
    tool('index_library','扫描 --media-root 已授权的素材文件夹。只登记支持的媒体，不移动文件。',dict(folder=PATH),['folder']),
    tool('tag_library_item','更新素材标签。gameMode 可指定单个模式，空串清除。标签会被同一用户的其他工程看到。',dict(id=tk.TEXT,tags=tk.arr(TAG,32,0),gameMode=tk.GAME_MODE,**tk.REV),['id','revision','tags']),
    tool('save_library_clip','将授权视频中的原片区间保存为素材片段，单位为秒。自动归档开启时复用或复制完整原片，关闭时只引用原片。gameMode 缺省继承原片模式，空串清除。',dict(id=tk.TEXT,name=tk.TEXT,a=tk.TIME,z=tk.TIME,tags=tk.arr(TAG,32,0),gameMode=tk.GAME_MODE,**tk.REV),['id','revision','name','a','z','tags']),
    tool('list_projects','列出配置工作区一级子目录中的工程，包括当前工程路径和授权的媒体根。',tk.PAGE),
    tool('create_project','在工作区新建同名文件夹与 .s3proj 并打开。仅传名称，不传路径或扩展名。',dict(name=NAME),['name']),
    tool('open_project','打开工作区内 .s3proj，path 为相对工作区路径或根内绝对路径。',dict(path=PATH),['path']),
    tool('close_project','备份并释放当前工程，随后可以打开另一个工程或交还桌面。活动任务结束后才能关闭。'),
    tool('list_sources','列出授权目录的一级媒体文件和子目录。默认是当前工程待导入目录，不递归。',dict(folder=PATH,**tk.PAGE)),
    tool('import_source','从授权目录导入单个媒体。path 为绝对路径或相对于当前工程待导入的路径。target=analysis 启动录像识别并登记原录像，默认自动归档。轮询 list_recordings 查看识别与归档状态。fine 直接引用媒体，music 复制为配乐并要求 get_sequence 的 revision。',dict(path=PATH,target=tk.enum('analysis','fine','music'),retry=tk.BOOL,**tk.REV),['path','target'])
]
def tools(mode):
    common = [t for t in tk.TOOLS if mode=='desktop' or t['name']!='propose_edit']
    if mode == 'headless':
        common = [dict(t,description=t['description'].replace('用户在界面允许后','启用 --allow-frames 后').replace('外部文件由用户通过本地文件对话框添加。','外部文件使用 import_source。')) for t in common]
    return (DESKTOP if mode=='desktop' else HEADLESS)+EXTRA+common

def validate(mode, name, args):
    spec = next((s for s in tools(mode) if s['name']==name),None)
    if not spec:
        raise ValueError('当前模式不支持此工具')
    tk.check(args,spec['inputSchema'])

def page(items,a):
    i=a.get('offset',0)
    n=a.get('limit',30)
    return dict(items=items[i:i+n],total=len(items),nextOffset=i+n if i+n<len(items) else None)

def full(db):
    if not db.autopilot or not db.pref('agents',False):
        raise ValueError('需要在目标窗口的 Agent 面板启用本次全权剪辑')

def context(session, window=None):
    db=session.db
    with db.guard:
        if not db.pref('agents',False):
            raise ValueError('窗口未授权')
        result=dict(mode='headless' if window is None else 'desktop',project=session.project.info(),
                    full=db.autopilot,frames=bool(db.pref('frames',False)),shared=bool(db.pref('shared',False)),render=delivery.status(db),
                    inbox=str(db.home/'待导入'),exports=str(db.home/'导出'))
        if window is not None:
            result.update(window.status())
        return result

EXPORT_TOOLS={'export_library_items':'start','library_export_status':'status','cancel_library_export':'cancel'}

def invoke(session,name,a,window=None):
    db=session.db
    if name in EXPORT_TOOLS:
        import library_export
        from session import constrained
        with db.guard:
            full(db)
            if not db.pref('shared',False) or getattr(db.request_context,'epoch',db.permission_epoch)!=db.permission_epoch:
                raise ValueError('请在目标窗口授权访问素材库')
            def target():
                path=constrained(db.home/'导出',[db.home])
                if not path.is_dir():disk_guard.check(path)
                path.mkdir(exist_ok=True)
                return path
            return library_export.action(db,dict(a,action=EXPORT_TOOLS[name]),target,owner='desktop')
    if name in ('list_effects','list_weapon_labels','list_game_modes'):
        return tk.call(db,name,a)
    import catalog, sequence, editor
    if name in ('search_library','add_library_items','tag_library_item','save_library_clip','save_match_to_library','save_picks_to_library'):
        import public_media
        action={'search_library':'search','add_library_items':'import','tag_library_item':'tag','save_library_clip':'clip','save_match_to_library':'publishMatch','save_picks_to_library':'publishPicks'}[name]
        result=public_media.run(db,action,a,allowed=getattr(session,'shared_roots',None),agent=True)
        if action=='search':
            for item in result['items']:
                item.pop('stamp',None)
                if window is not None:item.pop('path',None)
            if window is not None:
                for root in result['roots']:root.pop('path',None)
        return result
    with db.guard:
        if not db.pref('agents',False):
            raise ValueError('授权已失效')
        if name=='get_context':
            return context(session,window)
        if name not in tk.READ and name!='propose_edit':
            full(db)
        if name=='control_window':
            return window.enqueue(a,db)
        if name=='edit_kill_marker':
            import kill_marks
            return kill_marks.edit(db,a)
        if name=='add_marker':
            j=db.job(a['job'])
            if j['status']!='已完成' or a['time']>=j['meta']['duration']:
                raise ValueError('标星需位于已完成的录像内')
            return dict(id=db.star(a['job'],a['time']))
        if name=='set_marker_visible':
            with catalog.atomic(db):
                editor.guard(db,a['revision'])
                db.change_star(a['job'],a['id'],a['visible'])
                return dict(id=a['id'],visible=a['visible'],revision=editor.revision(db))
        if name in ('set_clip_weapon','set_clip_mode'):
            with catalog.atomic(db):
                jobs,clips,_=editor.guard(db,a['revision'])
                x=next((x for x in clips if x['id']==a['id']),None)
                if not x:raise ValueError('找不到片段')
                field='gameMode' if name=='set_clip_mode' else 'weapon'
                db.label(x,field,a[field])
                return dict(revision=editor.revision(db))
        if name=='cancel_analysis':
            from session import BUSY
            if db.job(a['job'])['status'] not in BUSY:
                raise ValueError('录像分析已结束')
            db.cancel(a['job'])
            return dict(job=a['job'],cancelled=True)
        if name=='preview_asset':
            if not db.pref('frames',False):
                raise ValueError('预览帧权限关闭')
            view=sequence.view(db)
            m=next((m for m in view['assets'] if m['id']==a['asset']),None)
            if not m or m['kind'] not in ('video','image'):raise ValueError('请选择视频或图片')
            t=a.get('time',m['a'])
            if not m['a']<=t<m['z']:raise ValueError('超出素材范围')
            if 'job' in m and m['id'].startswith('r'):
                j=db.job(m['job'])
                from library import fingerprint
                p=Path(j['path'])
                if fingerprint(p)!=j['stamp']:raise ValueError('原片已改变')
            else:p=sequence.asset_path(db,m['id'])
    if name=='project_health':
        cached=getattr(session,'health',None)
        if not a.get('offset') or not cached or time.monotonic()-cached[0]>120 or cached[1]!=db.generation:
            ver=db.generation
            cached=(time.monotonic(),ver,session.project.missing(db))
            session.health=cached
        return page(cached[2],a)
    if name=='backup_project':
        return session.backup()
    if name=='preview_asset':
        from refine import read_frames, cv2, av
        if m['kind']=='image':
            with av.open(str(p)) as c:frame=next(c.decode(video=0))
        else:
            frames=read_frames(p,t,t+.5)
            try:frame,t=next(frames)
            except StopIteration:raise ValueError('所选位置没有可解码的视频帧')
            finally:frames.close()
        w=min(frame.width,800)
        h=max(1,round(w*frame.height/frame.width))
        if h>600:w,h=max(1,round(w*600/h)),600
        im=frame.reformat(width=w,height=h,format='bgr24').to_ndarray()
        with db.guard:
            if not db.pref('frames',False):raise ValueError('预览帧权限关闭')
        return dict(time=t,pts=frame.pts,image=base64.b64encode(cv2.imencode('.jpg',im)[1]).decode())
    return tk.call(db,name,a)

class WindowState:
    """Bounded, acknowledged commands. Mutations take place under db.guard."""
    def __init__(self,ident):
        self.ident=ident
        self.view=None
        self.seq=0
        self.pending=[]
        self.ack=None
        self.last=0

    def reset(self):
        self.pending.clear()
        self.ack=None

    def status(self):
        return dict(instanceId=self.ident,view=self.view,ack=self.ack,pending=len(self.pending),
                    viewAge=round(time.monotonic()-self.last,2) if self.last else None)

    def enqueue(self,a,db):
        if not a:raise ValueError('请指定至少一项窗口操作')
        if 'job' in a:
            if a.get('workspace')!='select':raise ValueError('job 仅适用于 select')
            if not db.query('select 1 from files where id=?',a['job']):raise ValueError('找不到录像')
        if len(self.pending)>=8:raise ValueError('工作台仍在执行命令，请等待回执')
        self.seq+=1
        self.pending.append(dict(a,seq=self.seq))
        return dict(seq=self.seq,status='queued',instanceId=self.ident)

    def report(self,d):
        if d.get('workspace') not in WSPACE['enum']:raise ValueError('未知工作区')
        self.view={k:d.get(k) for k in ('workspace','job','time','playing')}
        self.last=time.monotonic()
        if self.pending and d.get('seq')==self.pending[0]['seq']:
            item=self.pending.pop(0)
            self.ack=dict(seq=item['seq'],status='error' if d.get('error') else 'done',error=str(d.get('error') or '')[:160])
        return {}
