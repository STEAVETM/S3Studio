"""Read-only match subclips directly from this project's indexed recordings."""
import math
from pathlib import Path
import catalog, environment, shared_catalog

def _all(db):
    with db.guard:
        cached=getattr(db,'_match_items',None)
        if cached is not None and cached[0]==db.catalog:return cached[1:]
        items={}
        incomplete=0
        for j in catalog.contents(db)[0]:
            if j['status']!='已完成':continue
            dur=j['meta'].get('duration',0)
            try:
                size,modified,_=j['stamp'].split('-',2)
                size,modified=int(size),int(modified)*1e-9
            except (TypeError,AttributeError,ValueError):continue
            for x in j['matches']:
                a,z=x['a'],min(x['z'],dur)
                if not x['number'] or not x['closed'] or not 0<=a<z or z-a<1/30 or x['z']>dur+.25:
                    incomplete+=1
                    continue
                weapon=j['meta'].get('weapons',{}).get(str(x['b']),'')
                mode=j['meta'].get('modes',{}).get(str(x['b']),'')
                if mode not in environment.GAME_MODES:mode=''
                labels=list(dict.fromkeys(t for t in (weapon,mode) if t))
                uid='match-'+catalog.revision([db.project_id,j['id'],x['b'],a,z])[:32]
                name='第 '+str(x['number'])+' 局 · '+j['name']
                items[uid]=dict(id=uid,root='match',source='job-'+str(j['id']),path=j['path'],name=name,
                    kind='video',modified=modified,added=j['meta'].get('added',modified),bytes=size,
                    tags=labels,gameMode=mode,missing=False,changed=False,clip=True,a=a,z=z,
                    job=j['id'],match=x['number'],kills=x['kills'],stamp=j['stamp'],
                    revision=catalog.revision([uid,j['stamp'],weapon]+([mode] if mode else [])))
        db._match_items=(db.catalog,items,incomplete)
        return items,incomplete

def get(db,ident):
    from library import fingerprint
    item=_all(db)[0].get(ident)
    if not item:raise ValueError('对局标记已变更，请重新选择')
    path=Path(item['path'])
    if not path.is_file() or fingerprint(path)!=item['stamp']:raise ValueError('对局原片已变化，请重新分析')
    return dict(item)

def search(db,query):
    found,incomplete=_all(db)
    term=(query.get('text') or '').strip().casefold()
    tags=set(query.get('tags',[]))
    mode=shared_catalog.mode_filter(query)
    date=query.get('dateField','added')
    sort=query.get('sort','added')
    since=query.get('since')
    until=query.get('until')
    if date not in ('added','modified') or sort not in ('added','modified','name'):raise ValueError('不支持的排序')
    items=[x for x in found.values() if (not term or term in (x['name']+' '+' '.join(x['tags'])).casefold())
           and ('gameMode' not in query or x['gameMode']==mode)
           and (since is None or x[date]>=since) and (until is None or x[date]<until) and tags.issubset(x['tags'])]
    items.sort(key=lambda x:(x['name'].casefold() if sort=='name' else -x[sort],x['job'],x['a']))
    i=int(query.get('offset',0))
    n=int(query.get('limit',30))
    if i<0 or not 1<=n<=100:raise ValueError('无效分页')
    visible=[]
    for current in items[i:i+n]:
        item=dict(current)
        try:
            s=Path(item['path']).stat()
            item['missing']=s.st_size!=item['bytes'] or str(s.st_mtime_ns)!=item['stamp'].split('-')[1]
        except OSError:item['missing']=True
        visible.append(item)
    return dict(roots=[],tags=sorted({t for x in found.values() for t in x['tags']}),items=visible,total=len(items),
                incomplete=incomplete,nextOffset=i+n if i+n<len(items) else None)
