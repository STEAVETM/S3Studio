"""Run against the staged/installed payload. Does not open the user's active database."""
import sys, tempfile, os, csv, json, xml.etree.ElementTree as ET
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(sys.argv[1]).resolve() if len(sys.argv)>1 else Path(__file__).parent))
from app import Library, catalog, toolkit, integration, package

def denied(f,*args):
    try:f(*args)
    except ValueError:return
    raise AssertionError('Expected a validation error')

with tempfile.TemporaryDirectory() as root:
    root=Path(root)
    old=Library(root/'legacy')
    ids=[]
    for n in (1,2):
        path=root/f'录屏 {n}.mp4'
        path.write_bytes(bytes([n])*200)
        i=old.enqueue(path)
        old.update(i,status='已完成',meta=dict(duration=70,rate='60',first=0,width=1920,height=1080),progress=70)
        for k,t,b in [('session_start',1,1),('session_end',3,1),('session_start',10,2),('kill',15,2),('kill',15.5,2),('death',16,2),('kill',17,2),('session_end',37,2),('session_start',45,3)]:
            old.event(i,k,t,b,ev='slide')
        old.star(i,14);old.star(i,43)
        # Legacy death records are invisible. Explicit splits remain independent.
        assert [c['count'] for c in old.clips(i) if c['kind']=='kill']==[3]
        assert not any(e['k']=='death' for e in old.visible_events(i))
        old.event(i,'break',16.5,2)
        spans,clips=old.indexed(i)
        assert [m['number'] for m in spans]==[None,1,2]
        assert [x['match'] for x in clips]==[1,1,1,None]
        assert spans[1]['stars']==1 and spans[1]['kills']==3 and spans[1]['multi']==1
        assert spans[2]['closed']==False
        ids.extend(x['id'] for x in clips if x['kind']=='kill')
    old.db.close()
    file=root/'legacy/library.db';original=file.read_bytes()
    db=Library(root/'new')
    catalog.migrate(db,file);denied(catalog.migrate,db,file)
    assert not db.watch and not db.pref('agents',False)
    denied(toolkit.call,db,'list_recordings',{})
    db.setpref('agents',True)
    denied(toolkit.call,db,'preview_frame',{'id':ids[0]})
    denied(toolkit.call,db,'find_clips',{'limit':99999})
    denied(toolkit.call,db,'propose_edit',{'title':'x','items':[{'id':ids[0],'end':14}]})
    proposed=[ids[0],ids[2],ids[1]]
    def proposal():
        return toolkit.call(db,'propose_edit',{'title':'高潮','items':[{'id':i} for i in proposed]})['proposal']
    uid=proposal();db.save(ids[0],note='保留伏击')
    denied(catalog.resolve,db,uid,True);catalog.resolve(db,uid,False)
    uid=proposal();catalog.resolve(db,uid,True)
    denied(catalog.reorder,db,[ids[1]])
    proposed.reverse()
    catalog.reorder(db,proposed)
    db.db.close()
    db=Library(root/'new')
    r=package(db)
    assert r['xml'] and r['count']==3
    folder=Path(r['folder'])
    a=json.loads((folder/'标注.json').read_text('utf8'))
    assert a['sequence']==proposed and file.read_bytes()==original
    with (folder/'选段.csv').open(encoding='utf-8-sig') as inp:rows=list(csv.reader(inp))
    assert [r[1] for r in rows[1:]]==['录屏 1.mp4','录屏 2.mp4','录屏 1.mp4']
    xml=ET.parse(folder/'选段时间线_仅画面.xml')
    assert [int(c.findtext('in')) for c in xml.findall('.//clipitem')]==[780,660,660]
    assert (folder/'录像1_章节.ffmeta').read_text('utf8').count('[CHAPTER]')==2
    path.write_bytes(b'changed')
    denied(package,db)
    os.environ['APPDATA']=str(root/'roaming')
    config=Path(os.environ['APPDATA'])/'obs-studio'
    prof=config/'basic/profiles/test'
    assert integration.compatibility()['support']=='unknown'
    denied(integration.setup,db,'portable')
    assert not hasattr(integration,'launch') and not hasattr(integration,'portable')
    prof.mkdir(parents=True)
    (config/'user.ini').write_text('[Basic]\nProfileDir=test\n',encoding='utf8')
    for mode in ('Simple','Advanced'):
        rec=prof/'basic.ini'
        text=f'[Output]\nMode={mode}\n[SimpleOutput]\nFilePath={root.as_posix()}\nRecFormat2=mkv\n[AdvOut]\nRecFilePath={root.as_posix()}\nRecFormat2=fragmented_mp4\n'
        rec.write_text(text,encoding='utf8')
        assert integration.compatibility()['support']==('after' if mode=='Simple' else 'live')
        assert integration.setup(db,'existing')['format']==('mkv' if mode=='Simple' else 'fragmented_mp4')
        integration.restore(db)
        assert not db.watch and rec.read_text('utf8')==text
    db.db.close()
    print('2 files • matches, partial, outside star, migration, stale draft, restart, cross-file order, CSV, XML, chapters, fingerprint, Simple/Advanced OBS: OK')
