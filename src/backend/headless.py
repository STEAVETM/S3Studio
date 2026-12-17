"""Project-bound local automation. This process never creates a web server or GUI."""
import os, json, re
from pathlib import Path
import disk_guard
import agent_api, environment, project

class Headless:
    def __init__(self,workspace,media,frames):
        self.workspace=self.root(workspace)
        self.roots=[self.workspace]+[self.root(p) for p in media]
        self.frames=frames
        self.active=None

    @staticmethod
    def root(raw):
        p=Path(raw)
        if not p.is_absolute() or p.drive.startswith('\\') or ':' in str(p)[2:]:
            raise ValueError('请配置本机绝对目录')
        p=p.resolve()
        if p.parent==p or p.drive.startswith('\\') or (p.exists() and not p.is_dir()):
            raise ValueError('请授权具体的工作目录，不可使用磁盘根')
        return p

    def require(self):
        if not self.active:raise ValueError('请先 create_project 或 open_project')
        return self.active

    def open(self,name,a):
        if self.active:raise ValueError('请先 close_project 再切换工程')
        from session import Session,constrained
        create=name=='create_project'
        if create:
            title=a['name']
            if re.search(r'[\x00-\x1f<>:"/\\|?*]',title) or title!=title.strip() or title.endswith('.') or title.lower().endswith('.s3proj') or Path(title).is_reserved():
                raise ValueError('请使用有效工程名称，不带扩展名或目录')
            p=self.workspace/title/(title+'.s3proj')
        else:
            p=Path(a['path'])
            if not p.is_absolute():p=self.workspace/p
        if p.suffix.lower()!='.s3proj' or '..' in p.parts:raise ValueError('请指定工作区内工程文件')
        target=constrained(p,[self.workspace])
        if target.parent==self.workspace or target!=p:raise ValueError('工程必须在工作区独立子目录中，不可通过链接打开')
        self.active=Session(target,create=create,roots=self.roots,frames=self.frames)
        self.active.shared_roots=self.roots[1:]
        return agent_api.context(self.active)

    def close(self, *, eof=False):
        if eof:
            import sys
            if 'library_export' in sys.modules:sys.modules['library_export'].close()
        s=self.active
        if not s:return {'closed':False}
        if not eof:
            reason=s.busy()
            if reason:raise ValueError(reason)
        self.active=None
        # Closing stdin ends the authority and worker lifetime of this process.
        s.close(cancel=True)
        return dict(closed=True,project=s.project.info())

    def sources(self,name,a):
        from session import constrained
        from library import MEDIA,writing
        import inbox,sequence,editor,catalog
        db=self.require().db
        p=Path(a.get('folder' if name=='list_sources' else 'path',''))
        if not p.is_absolute():p=inbox.directory(db)/p
        try:path=constrained(p,self.roots,media=name=='import_source')
        except ValueError:
            if name!='import_source' or a.get('target')!='analysis':raise
            import managed_media
            if not managed_media.trusted(p,self.roots):raise
            path=p
        if name=='list_sources':
            items=[]
            if path.is_dir():
                for f in path.iterdir():
                    try:
                        if f.is_symlink() or f.is_junction():continue
                        if f.is_dir():kind='folder'
                        else:
                            ext=f.suffix.lower()
                            if ext not in MEDIA|sequence.IMAGE_EXT|sequence.AUDIO_EXT:continue
                            constrained(f,self.roots,media=True)
                            kind='audio' if ext in sequence.AUDIO_EXT else 'image' if ext in sequence.IMAGE_EXT else 'video'
                        items.append(dict(name=f.name,path=str(f),kind=kind))
                    except (OSError,ValueError):continue
            items.sort(key=lambda i:i['name'].casefold())
            return dict(folder=str(path),**agent_api.page(items,a))
        if not path.is_file():raise ValueError('找不到素材')
        if writing(path):raise ValueError('文件正在写入，请在完成录制后再导入')
        if a['target']=='analysis':
            if path.suffix.lower() not in MEDIA:raise ValueError('分析需要视频文件')
            return dict(job=db.enqueue(path,retry=a.get('retry',False)))
        if a['target']=='music':
            if not a.get('revision'):raise ValueError('导入配乐需要 get_sequence 的 revision')
            with path.open('rb') as f:
                return editor.receive(db,f,path.stat().st_size,path.name,expected=a['revision'],agent=True)
        item=sequence.probe(path)
        with catalog.atomic(db):sequence.register(db,item)
        return sequence.public(item)

    def call(self,name,a):
        if name in agent_api.EXPORT_TOOLS:
            import library_export
            if self.workspace.resolve()!=self.workspace:raise ValueError('授权工作区位置已更改')
            def target():
                if not self.workspace.is_dir():disk_guard.check(self.workspace)
                self.workspace.mkdir(parents=True,exist_ok=True)
                if self.workspace.resolve()!=self.workspace:raise ValueError('授权工作区位置已更改')
                return self.workspace
            return library_export.action(self.active.db if self.active else None,
                    dict(a,action=agent_api.EXPORT_TOOLS[name]),target,allowed=self.roots[1:],owner='headless')
        if name=='search_library' and not self.active:
            if a.get('kind')=='match':raise ValueError('请先打开工程；已存入素材库的整局可按「整局」标签检索')
            import shared_catalog
            result=shared_catalog.search(a,allowed=self.roots[1:])
            for item in result['items']:item.pop('stamp',None)
            return result
        if name=='index_library':
            import public_media
            from session import constrained
            folder=constrained(a['folder'],self.roots[1:])
            return public_media.scan(folder)
        if name=='list_projects':
            found=[]
            if self.workspace.is_dir():
                for folder in self.workspace.iterdir():
                    if folder.is_symlink() or folder.is_junction() or not folder.is_dir():continue
                    for entry in folder.glob('*.s3proj'):
                        try:
                            if entry.resolve()!=entry:continue
                            found.append(project.describe(entry))
                        except (OSError,ValueError):continue
            return dict(workspace=str(self.workspace),mediaRoots=list(map(str,self.roots[1:])),frames=self.frames,
                        active=str(self.active.project.path) if self.active else None,
                        **agent_api.page(sorted(found,key=lambda i:i['name'].casefold()),a))
        if name in ('create_project','open_project'):return self.open(name,a)
        if name=='close_project':return self.close()
        if name in ('import_source','list_sources'):return self.sources(name,a)
        return agent_api.invoke(self.require(),name,a)
