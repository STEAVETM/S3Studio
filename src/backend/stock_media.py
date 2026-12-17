"""Read-only bundled stock and a per-user stock directory shared across projects."""
import os
import shutil
import stat
import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path
import disk_guard
import environment
import sequence

def roots():
    return {'app':sequence.STOCK,'user':environment.home()/'Stock'}

def kind(path):
    ext=path.suffix.lower()
    if ext in sequence.IMAGE_EXT:return 'image'
    if ext in sequence.AUDIO_EXT:return 'audio'
    if ext in sequence.VIDEO_EXT:return 'video'

def regular(path):
    attrs=getattr(path.lstat(),'st_file_attributes',0)
    return not path.is_symlink() and not (attrs & stat.FILE_ATTRIBUTE_REPARSE_POINT)

def resolve(ident):
    prefix,_,tail=ident.partition('/')
    root=roots().get(prefix)
    parts=tail.split('/')
    if not root or any(x in ('','.','..') or ':' in x or '\\' in x for x in parts):
        raise ValueError('无效的素材路径')
    path=root
    for component in parts:
        path=path/component
        if not regular(path):raise ValueError('不支持链接文件')
    if not path.resolve().is_relative_to(root.resolve()) or not path.is_file() or not kind(path):
        raise ValueError('未找到此素材，请刷新目录')
    return path

@lru_cache(maxsize=2)
def _catalog(root):
    p=root/'graphics.json'
    if not p.is_file() or not regular(p):return {}
    return json.loads(p.read_text('utf8'))

@lru_cache(maxsize=512)
def _digest(path,stamp,size):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def metadata(path):
    if not path.is_relative_to(sequence.STOCK):return {}
    return _catalog(sequence.STOCK).get(path.relative_to(sequence.STOCK).as_posix(),{})

def colored(path,color):
    record=metadata(path)
    if (not record.get('ink') or record.get('category')!='武器图标'
            or not isinstance(color,str) or not re.fullmatch(r'#[0-9a-fA-F]{6}',color)):
        raise ValueError('请选择可换色的武器图标和有效颜色')
    return _tint(path,path.stat().st_mtime_ns,record['sha'],color.lower())

@lru_cache(maxsize=32)
def _tint(path,stamp,digest,color):
    from refine import np,cv2
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=digest:raise ValueError('图标已更改，无法换色')
    if color=='#000000':return raw
    pixels=cv2.imdecode(np.frombuffer(raw,dtype=np.uint8),cv2.IMREAD_UNCHANGED)
    if pixels is None or pixels.ndim!=3 or pixels.shape[2]!=4:raise ValueError('图标通道无效')
    # The game sprites use opaque and antialiased black ink. Fully transparent
    # black is padding. Leave it, the highlights, and all alpha values intact.
    mask=(pixels[:,:,3]>0)&(pixels[:,:,:3].max(axis=2)==0)
    pixels[mask,:3]=list(bytes.fromhex(color[1:]))[::-1]
    ok,result=cv2.imencode('.png',pixels)
    if not ok:raise ValueError('无法保存图标颜色')
    return result.tobytes()

def _files(root):
    # Windows directory entries already contain timestamps and file attributes.
    # Do not issue three separate stat requests per thumbnail.
    folders=[root]
    while folders:
        base=folders.pop()
        try:
            with os.scandir(base) as stream:entries=sorted(stream,key=lambda x:x.name)
        except OSError:continue
        children=[]
        for e in entries:
            try:
                if e.name.startswith('.') or e.is_symlink():continue
                st=e.stat(follow_symlinks=False)
                if getattr(st,'st_file_attributes',0)&stat.FILE_ATTRIBUTE_REPARSE_POINT:continue
                if stat.S_ISDIR(st.st_mode):children.append(Path(e.path))
                elif stat.S_ISREG(st.st_mode):yield base,e.name,st
            except OSError:continue
        folders.extend(reversed(children))

def listing():
    result=[]
    table=_catalog(sequence.STOCK)
    bundled=set()
    for prefix,root in roots().items():
        if not root.is_dir():continue
        for base,file,st in _files(root):
            path=base/file
            if file.startswith('.') or not kind(path):continue
            try:
                relative=path.relative_to(root)
                rel=relative.as_posix()
                if prefix=='app':bundled.add(rel)
                # A previous local collection may still be linked by a project.
                # Only hide an identical copy. Never move or modify the original.
                elif rel in bundled and rel in table and _digest(path,st.st_mtime_ns,st.st_size)==table[rel]['sha']:
                    continue
                meta=table.get(rel,{}) if prefix=='app' else {}
                result.append(dict(id=prefix+'/'+rel,name=meta.get('name',path.stem),kind=kind(path),
                    group=('随附素材' if prefix=='app' else '个人素材')+' / '+' / '.join(relative.parts[:-1] or ('未分组',)),
                    version=str(st.st_mtime_ns),
                    **{k:meta[k] for k in ('unit','weapon','family','style','stars','wins','ink','category','alias','code') if k in meta}))
            except OSError:continue
    return result

def manage(action,choose):
    folder=roots()['user']
    if not folder.is_dir():disk_guard.check(folder)
    folder.mkdir(exist_ok=True,parents=True)
    copied=0
    if action=='open':os.startfile(folder)
    elif action=='copy':
        dest=folder/'我的导入'
        disk_guard.check(dest)
        dest.mkdir(exist_ok=True)
        if not regular(dest):raise ValueError('请使用普通目录')
        for path in map(Path,choose() or ()):
            if not kind(path):raise ValueError('不支持此文件类型')
            if path.resolve().is_relative_to(folder.resolve()):continue
            disk_guard.check(dest,path.stat().st_size)
            for i in range(10000):
                target=dest/(path.name if not i else f'{path.stem} ({i+1}){path.suffix}')
                try:
                    with path.open('rb') as src,target.open('xb') as out:
                        try:disk_guard.copy(src,out,dest)
                        except Exception:
                            out.close();target.unlink(missing_ok=True);raise
                except FileExistsError:continue
                copied+=1
                break
            else:raise ValueError('同名文件过多，请整理个人素材目录')
    elif action!='list':raise ValueError('未知素材操作')
    return dict(items=listing(),copied=copied)
