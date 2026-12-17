"""The only filesystem namespace the agent can browse is the dedicated, flat media tray."""
import stat, threading
from pathlib import Path
import catalog, editor, sequence

loading=threading.BoundedSemaphore(1)
def allowed(db):
    if not db.autopilot or not db.pref('agents',False):raise ValueError('请先允许本次全权剪辑')

def directory(db):
    p=db.home/'待导入'
    if p.exists() and (p.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT or p.resolve().parent!=db.home.resolve()):
        raise ValueError('待导入目录不支持链接或重定向')
    return p

def entries(db):
    path=directory(db)
    if not path.is_dir():return
    for p in sorted(path.iterdir(),key=lambda x:x.name.casefold()):
        ext=p.suffix.lower()
        if ext not in sequence.AUDIO_EXT|sequence.IMAGE_EXT|sequence.VIDEO_EXT:continue
        try:
            s=p.lstat()
            if not stat.S_ISREG(s.st_mode) or s.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT or s.st_nlink!=1:continue
            if p.resolve().parent!=path.resolve():continue
            kind='audio' if ext in sequence.AUDIO_EXT else 'image' if ext in sequence.IMAGE_EXT else 'video'
            ident=catalog.revision([p.name,s.st_size,s.st_mtime_ns,s.st_ino])
            yield p,dict(id=ident,name=p.name,bytes=s.st_size,kind=kind)
        except OSError:continue

def receive(db,d):
    with loading:
        with db.guard:allowed(db)
        pick=next(((p,x) for p,x in entries(db) if x['id']==d['id']),None)
        if pick is None:raise ValueError('未找到此项，重新读取 list_inbox')
        p,x=pick
        if d['target']=='music':
            if x['kind']!='audio' or not d.get('revision'):raise ValueError('设置粗剪配乐需要纯音频和 get_sequence 的版本号')
            with p.open('rb') as f:
                return editor.receive(db,f,x['bytes'],p.name,expected=d['revision'],agent=True)
        asset=sequence.probe(p)
        with catalog.atomic(db):
            allowed(db)
            if not any(i['id']==d['id'] for _,i in entries(db)):raise ValueError('待导入素材已变化')
            sequence.register(db,asset)
        return sequence.public(asset)
