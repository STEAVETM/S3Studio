"""Run with a scratch directory. All media, settings and SQLite data are temporary."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'src' / 'backend'))
import environment
import managed_media as media
import shared_catalog as lib


def reject(fn,*args,**kw):
    try:fn(*args,**kw)
    except ValueError:return
    raise AssertionError('expected rejection')


def run(root):
    home=root/'config'
    os.environ['S3STUDIO2_HOME']=str(home)
    target=root/'素材库'
    source=root/'录像'
    source.mkdir()
    def configure(**kw):
        environment.write_json(home/'Preferences.json',dict(sharedFolder=str(target),**kw))
    configure()
    a=source/'同名.mp4'
    a.write_bytes(b'A'*65536+b'a')
    (source/'未选中.mp4').write_bytes(b'not selected')
    stamp=lib._fingerprint(a)[0]
    reject(media.archive,a,allowed=[target])
    reject(media.archive,a,stamp='changed')
    assert not target.exists()
    with ThreadPoolExecutor(max_workers=6) as pool:
        result=list(pool.map(media.archive,[a]*6))
    old=result[0]
    assert sum(x['copied'] for x in result)==1 and len({x['id'] for x in result})==1
    archived=Path(old['path'])
    assert archived.parent==target/'原录像' and archived.read_bytes()==a.read_bytes()
    assert lib._fingerprint(a)[0]==stamp and lib.search({})['total']==1
    assert media.trusted(archived,[source]) and not media.trusted(archived,[root/'other'])
    assert not media.archive(archived,allowed=[source])['copied']
    assert lib.get(old['id'],[source])['revision']==old['revision']
    other=root/'other'
    other.mkdir()
    b=other/a.name
    b.write_bytes(a.read_bytes()[:-1]+b'b')
    os.utime(b,ns=(a.stat().st_atime_ns,a.stat().st_mtime_ns))
    assert lib._fingerprint(b)[0]==stamp
    second=media.archive(b)
    assert second['path']!=old['path'] and Path(second['path']).read_bytes()==b.read_bytes()
    assert archived.read_bytes()==a.read_bytes()
    lib.tag(second['id'],second['revision'],['私有'])
    visible=lib.search({},[source])
    assert visible['total']==1 and visible['tags']==[]
    assert lib.search({},[])['items']==[]
    reject(lib.get,second['id'],[source])
    reject(media.archive,second['path'],allowed=[source])
    same=source/'different.mp4'
    same.write_bytes(a.read_bytes())
    assert media.archive(same)['id']==old['id']
    assert lib.search({'kind':'video'})['total']==2
    print('PASS concurrent writers, exact scope, collision, full digest dedup, no sibling scan')

    in_place=target/'direct.mp4'
    in_place.write_bytes(b'direct')
    here=media.archive(in_place)
    assert here['managed'] and not here['copied'] and Path(here['path'])==in_place
    external=source/'also.mp4'
    external.write_bytes(b'direct')
    assert media.archive(external)['id']==here['id']
    assert lib.scan(target)['added']==0
    assert lib.get(second['id'])['tags']==['私有']
    configure(autoArchive=False)
    linked=source/'link.mp4'
    linked.write_bytes(b'link')
    link=media.archive(linked)
    assert not link['managed'] and not link['copied'] and link['path']==str(linked)
    def publish(entry):
        item=dict(key='new',recording=entry,name='入选',a=1,z=3,selection=dict(weapon='中刷',gameMode='区域'))
        return lib.publish_picks([item],allowed=[source])
    saved=publish(link)['items'][0]
    prior=lib.tag(saved['id'],saved['revision'],['人工'])
    match=dict(a=1,z=5,name='整局',tags=['中刷'])
    previous=lib.publish_match(match,link,allowed=[source])
    def clip(record):
        return lib.clip(link['id'],link['revision'],'手动切选',.5,1.25,['竞技'],allowed=[source],recording=record)
    cut=clip(link)
    lib.tag(cut['id'],cut['revision'],['新标签'])
    configure(autoArchive=True)
    managed=media.archive(linked)
    assert managed['copied'] and lib.search({'text':'link.mp4','kind':'video'})['total']==1
    assert publish(managed)['updated']==1 and publish(managed)['skipped']==1
    selection=lib.get(prior['id'],allowed=[source])
    assert selection['path']==managed['path'] and selection['tags']==['人工']
    full=lib.publish_match(match,managed,allowed=[source])
    assert full['id']==previous['id'] and full['path']==managed['path']
    assert lib.publish_match(match,managed,allowed=[source])==full
    migrated=clip(managed)
    assert migrated==clip(managed) and migrated['id']==cut['id'] and migrated['path']==managed['path']
    assert migrated['tags']==['新标签'] and (migrated['a'],migrated['z'])==(.5,1.25)
    assert lib.search({'kind':'savedMatch'})['total']==1
    configure(autoArchive=False)
    reopened=media.archive(linked)
    assert publish(reopened)['skipped']==1
    assert lib.publish_match(match,reopened,allowed=[source])==full and clip(reopened)==migrated
    configure()
    print('PASS in-place, preferences, linked-to-managed migration, picks, matches and labels')

    large=source/'large.mp4'
    large.write_bytes(b'z'*(5*1024*1024))
    count=lib.search({})['total']
    with patch.object(media.shutil,'disk_usage',return_value=SimpleNamespace(free=1)):
        reject(media.archive,large)
    reject(media.archive,large,cancel=lambda:any(archived.parent.glob('*.part')))
    assert not list(archived.parent.glob('*.part')) and lib.search({})['total']==count
    assert not (archived.parent/large.name).exists()
    with patch.object(lib,'register_recording',side_effect=ValueError('locked')):
        reject(media.archive,large)
    assert not media.archive(large)['copied']
    assert len(list(archived.parent.glob('large*')))==1
    missing=source/'offline.mkv'
    reject(media.archive,missing)
    if os.name=='nt':
        with large.open('ab'):reject(media.archive,large)
    archived.write_bytes(b'replaced')
    assert not media.trusted(archived,[source])
    reject(lib.get,old['id'],[source])
    lib.scan(target)
    assert not lib.search({'text':a.name},[source])['items']
    print('PASS low space, cancelled copy, retry after index failure, missing/writing/changed files')


if __name__=='__main__':
    parent=Path(sys.argv[1]).resolve()
    parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=parent) as tmp:run(Path(tmp))
