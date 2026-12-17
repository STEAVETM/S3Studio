from library import *
import csv, datetime, disk_guard, re, tempfile
from xml.etree import ElementTree as ET
def latest_folder(db, movies_only=False):
    """Find completed results across restarts, without accepting paths from the UI."""
    root = db.home / '导出'
    if not root.is_dir():
        disk_guard.check(root)
        root.mkdir(exist_ok=True)
    if root.resolve() != root:
        raise ValueError('导出目录已重定向，请检查工程位置')
    import movie_output
    timestamp, folder = movie_output.recent(db, require_file=True)
    latest, result = (timestamp, ''), folder or root
    for p in root.iterdir():
        # Old sample/master and new resolution-based names share this prefix.
        if not re.fullmatch(r'\d{8}-\d{6}-.+', p.name):
            continue
        try:
            if not p.is_dir() or p.resolve(strict=True) != p:
                continue
            output = p/'成片.mp4'
            if not output.is_file():
                if movies_only or not (p/'选段.csv').is_file():
                    continue
                output = p/'标注.json'
            if output.resolve(strict=True) != output or not output.is_file():
                continue
            info = output.stat()
            rank = (info.st_mtime_ns, p.name)
            if info.st_size and rank > latest:
                latest, result = rank, p
        except (OSError, RuntimeError):
            continue  # A missing, locked or moved result cannot be opened.
    return result


def xml_sequence(exports,target):
    # Video-only selects, linked directly to the user's original 60 fps media.
    # Don't silently conform paths with a different timebase, geometry or origin.
    items=[(j,x) for j,clips in exports for x in clips]
    if any(Fraction(j['meta']['rate'])!=60 or j['meta'].get('first')!=0 or
           (j['meta'].get('width'),j['meta'].get('height'))!=(1920,1080)
           for j,x in items):return False
    def el(node,key,val=None,**attrs):
        child=ET.SubElement(node,key,attrs)
        if val is not None:child.text=str(val)
        return child
    def rate(node):
        r=el(node,'rate');el(r,'timebase',60);el(r,'ntsc','FALSE')
    def geometry(v):
        sc=el(v,'samplecharacteristics');rate(sc);el(sc,'width',1920);el(sc,'height',1080)
        el(sc,'anamorphic','FALSE');el(sc,'pixelaspectratio','square');el(sc,'fielddominance','none')
    root=ET.Element('xmeml',version='5');seq=el(root,'sequence',id='sequence-1')
    el(seq,'name','S3 - Selects');length=el(seq,'duration',0);rate(seq)
    video=el(el(seq,'media'),'video');geometry(el(video,'format'))
    track=el(video,'track');files=set();cursor=0
    for ix,(j,x) in enumerate(items,1):
        a=round(x['a']*60);b=round(x['z']*60);d=round(j['meta']['duration']*60)
        if not (0<=a<b<=d):return False
        clip=el(track,'clipitem',id='clipitem-'+str(ix))
        el(clip,'name',j['name']);el(clip,'enabled','TRUE');el(clip,'duration',d);rate(clip)
        el(clip,'start',cursor);el(clip,'end',cursor+b-a);el(clip,'in',a);el(clip,'out',b)
        file=el(clip,'file',id='file-'+str(j['id']))
        if j['id'] not in files:
            files.add(j['id']);el(file,'name',j['name']);el(file,'pathurl',Path(j['path']).as_uri())
            rate(file);el(file,'duration',d)
            timecode=el(file,'timecode');rate(timecode);el(timecode,'string','00:00:00:00');el(timecode,'frame',0);el(timecode,'displayformat','NDF')
            geometry(el(el(file,'media'),'video'))
        src=el(clip,'sourcetrack');el(src,'mediatype','video');el(src,'trackindex',1)
        for idx,e in enumerate(x['events'],1):
            point=x['hits'].get(str(e['id']))
            if point is None:point=e['t'];label={'kill':'提示','star':'标星'}[x['kind']]
            else:label='命中'
            if not a<=round(point*60)<b:continue
            mark=el(seq,'marker');el(mark,'name',f'{ix:02d} {label} {idx}')
            el(mark,'comment',x['choice'].get('note',''));el(mark,'in',cursor+round(point*60)-a);el(mark,'out',-1)
        cursor+=b-a
    length.text=str(cursor)
    ET.indent(root)
    raw=b'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n'+ET.tostring(root,encoding='utf8',xml_declaration=False)
    disk_guard.check(target,len(raw))
    target.write_bytes(raw)
    return True
def secs(v):
    h,rem=divmod(round(v*1000),3600000);m,rem=divmod(rem,60000)
    return f'{h:02d}:{m:02d}:{rem//1000:02d}.{rem%1000:03d}'
def safe(v):
    s=str(v)
    return "'"+s if s.lstrip().startswith(('=','+','-','@','\t','\r')) else s
def package(db,scope='selected',job=None):
    if scope not in ('selected','job'):raise ValueError('请选择导出范围')
    disk_guard.check(db.home/'导出')
    exports=[]
    for j in reversed(db.jobs_list()):
        if job and j['id']!=job:continue
        clips=[x for x in db.clips(j['id']) if scope=='job' or x['choice'].get('state')=='keep']
        if not clips:continue
        if j['status']!='已完成':raise ValueError('请等录像完成校准再导出')
        p=Path(j['path'])
        if not p.is_file() or fingerprint(p)!=j['stamp']:raise ValueError('原片已移动或改变，请重新关联文件')
        for c in clips:
            if not c['usable']:raise ValueError('入出点不再包含全部提示，请先重置该片段的入出点')
        exports.append((j,clips))
    if not exports:raise ValueError('请先选择片段')
    by_job={j['id']:j for j,x in exports}
    items=[x for j,clips in exports for x in clips]
    if scope=='selected':items=catalog.ordered(db,items)
    sequence=[(by_job[x['job']],[x]) for x in items]
    target=db.home/'导出'/datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    disk_guard.check(target)
    target.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent,prefix='.s3-') as tmp:
        staging=Path(tmp)/target.name
        staging.mkdir()
        n,xml=_write_package(db,exports,items,sequence,staging)
        disk_guard.check(staging)
        staging.rename(target)
    return {'folder':str(target),'count':n,'xml':xml}

def _write_package(db,exports,items,sequence,target):
    meta=[];n=0
    with (target/'选段.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f)
        w.writerow('顺序 源文件名 原片路径 源帧率 原片起帧 原片止帧（不含） 入点 出点 局号 类型 击倒数 原始识别秒 提示核验秒 提示PTS 手动命中秒 间隔秒 武器 复核状态 敌方团灭 备注 模式 击杀点秒'.split())
        for j,clips in exports:
            meta.append({'file':j,'clips':clips,'events':db.visible_events(j['id'])})
        for j,clips in sequence:
            disk_guard.check(target)
            rate=Fraction(j['meta']['rate'])
            # FFmetadata uses source millisecond ranges, never writes to the original.
            with (target/f"录像{j['id']}_章节.ffmeta").open('a',encoding='utf8',newline='\n') as mf:
                if not mf.tell():mf.write(';FFMETADATA1\n')
                for x in clips:
                    n+=1;c=x['choice'];events=x['events']
                    a=x['a'];z=x['z'];k=x['kind']
                    label={'star':'标星','kill':str(x['count'])+'K'}[k]
                    mf.write(f"[CHAPTER]\nTIMEBASE=1/1000\nSTART={round(a*1000)}\nEND={round(z*1000)}\ntitle={n:02d} {label}\n")
                    join=lambda vals:'|'.join(map(str,vals))
                    w.writerow(map(safe,[n,j['name'],j['path'],str(rate),round(a*rate),round(z*rate),secs(a),secs(z),x.get('match') or '',label,x['count'],
                        join(round(e['raw'],6) for e in events),join(e['t'] for e in events if e['evidence']=='slide'),
                        join(e['pts'] for e in events if e['pts'] is not None),join(x['hits'].get(str(e['id']),'') for e in events),join(x['gaps']),
                        x['weapon'],c.get('state',''),int(x['wipe']),c.get('note',''),x.get('gameMode',''),
                        join(round(e['t'],6) for e in events) if k=='kill' else '']))
    data=dict(schema=2,sequence=[x['id'] for x in items],units='source seconds, [in,out), pts use source time base',files=meta)
    raw=json.dumps(data,ensure_ascii=False,indent=2).encode('utf8')
    disk_guard.check(target,len(raw))
    (target/'标注.json').write_bytes(raw)
    xml=xml_sequence(sequence,target/'选段时间线_仅画面.xml')
    return n,xml
