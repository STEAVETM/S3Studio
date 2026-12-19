"""Desktop-only, two-step deletion of one recording and its source-relative edits."""
from contextlib import contextmanager
import ctypes
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets

import catalog
import environment
import managed_media
import shared_catalog as shared

_SECRET=secrets.token_bytes(32)
_CHANGED='录像、剪辑或归档状态已变化，请刷新后重新确认删除'


@contextmanager
def _transaction(db):
    # Keep the same writer lock across the final comparison and both SQL edits.
    # Validate the shared DB and its sidecars before attaching it to this project.
    with db.guard:
        if db.stopping.is_set() or db.db.in_transaction:
            raise ValueError('工程正在关闭或编辑中，请稍后重试')
        if (db.render or {}).get('status')=='running':
            raise ValueError('请等待导出结束再删除录像')
        with shared._open() as index:
            path=index.execute('PRAGMA database_list').fetchone()[2]
            trusted=db.db.execute('PRAGMA trusted_schema').fetchone()[0]
            foreign=db.db.execute('PRAGMA foreign_keys').fetchone()[0]
            db.db.execute('ATTACH DATABASE ? AS lib',(path,))
            try:
                db.db.execute('PRAGMA trusted_schema=OFF')
                db.db.execute('PRAGMA foreign_keys=ON')
                with catalog.atomic(db):
                    if Path(path)!=environment.shared_index()/'catalog.db':
                        raise ValueError(_CHANGED)
                    if db.query("SELECT 1 FROM lib.sqlite_master WHERE type='trigger'"):
                        raise ValueError('素材库包含非标准操作，已停止删除')
                    yield
            finally:
                db.db.execute('DETACH DATABASE lib')
                if trusted:db.db.execute('PRAGMA trusted_schema=ON')
                if not foreign:db.db.execute('PRAGMA foreign_keys=OFF')


def _picks(db,job,events):
    # The ID formula is shared with public_media.save_picks. Never infer ownership
    # from a clip's title, temporal overlap or a shared media path.
    if not db.query("SELECT 1 FROM lib.sqlite_master WHERE name='saved_picks'"):return []
    keys=['pick-'+catalog.pick_key(db,job,e['id']) for e in events]
    result=[]
    for n in range(0,len(keys),400):
        part=keys[n:n+400]
        result.extend(db.query('''SELECT i.*,p.data FROM lib.items i JOIN lib.saved_picks p
            ON p.item=i.id WHERE i.id IN ('''+','.join('?'*len(part))+') ORDER BY i.id',*part))
    if job['meta'].get('fragment'):
        result=[p for p in result if p['source']==job['meta'].get('archive',{}).get('id')
                and p['original']==job['stamp']]
    return result


def _archive(db,job,removed,picks,settings,locked,*,remap_assets=False):
    a=job['meta'].get('archive',{})
    path=Path(job['path'])
    if a.get('status')!='done' or not a.get('sourcePath') or Path(a['sourcePath'])==path:
        return None,'录像直接引用原文件或尚未归档，保留磁盘文件。'
    if (path.parent!=Path(settings['sharedFolder'])/'原录像' or str(path)!=a.get('path')
            or shared.KINDS.get(path.suffix.lower())!='video' or a.get('stamp')!=job['stamp']
            or not db.query("SELECT 1 FROM lib.sqlite_master WHERE name='recording_copies'")):
        return None,'无法确认这是由当前工程创建的归档副本，保留磁盘文件。'
    source=a.get('id')
    owners={managed_media.owner(db,n) for n in removed}
    rows=db.query('''SELECT c.*,f.root,f.generation,i.version FROM lib.recording_copies c
        JOIN lib.files f ON c.source=f.id AND f.stamp=c.stamp
        JOIN lib.items i ON i.id=f.id AND i.source=f.id
        JOIN lib.recording_origins o ON o.source=c.source AND o.stamp=c.stamp
          AND o.path=c.origin AND o.original=c.original AND o.digest=c.digest
        WHERE c.source=? AND f.path=? AND f.kind='video' AND NOT f.missing
          AND c.origin=? AND c.original=? AND c.stamp=?''',
        source,str(path),a['sourcePath'],a.get('sourceStamp'),job['stamp'])
    if len(rows)!=1 or rows[0]['owner'] not in owners:
        return None,'归档副本不属于此录像或缺少复制凭证，保留磁盘文件。'
    proof=rows[0]
    if proof['protected'] or db.query('SELECT 1 FROM lib.linked_recordings WHERE source=?',source):
        return None,'该文件也被用作导入原件或供其他工程使用，保留磁盘文件。'
    if db.query('SELECT 1 FROM lib.files WHERE path=? COLLATE NOCASE AND id!=?',str(path),source):
        return None,'其他素材目录也登记了这份录像，保留归档文件。'
    if db.query('''SELECT 1 FROM lib.recording_origins WHERE
            (source=? AND path NOT IN (?,?)) OR (source!=? AND path=? COLLATE NOCASE)''',
            source,a['sourcePath'],str(path),source,str(path)):
        return None,'其他录像也引用这份归档，保留归档文件。'
    ids={r['id'] for r in picks}
    if any(r['id'] not in ids for r in db.query('SELECT id FROM lib.items WHERE source=? AND id!=?',source,source)):
        return None,'素材库还有其他片段或整局引用这份录像，保留归档文件。'
    for other in db.query('SELECT id,path,meta FROM files'):
        if other['id'] in removed:continue
        origin=json.loads(other['meta']).get('archive',{}).get('sourcePath')
        if Path(other['path'])==path or origin and Path(origin)==path:
            return None,'工程中有其他录像使用这份归档，保留归档文件。'
    if not remap_assets and any(Path(json.loads(r['data'])['path'])==path for r in db.query('SELECT data FROM assets')):
        return None,'精剪素材或历史版本引用这份归档，保留归档文件。'
    if os.name!='nt':
        return None,'系统无法按文件身份安全删除，保留归档文件。'
    try:
        managed_media._valid_path(path)
        shared._directory(path.parent)
        if not locked and (shared.file_identity(path.lstat())!=proof['identity']
                           or shared._fingerprint(path)[0]!=job['stamp']):
            raise ValueError
    except (OSError,ValueError):
        return None,'归档文件已变化、失联或无法安全校验，保留磁盘文件。'
    return proof,''


def _inspect(db,i,token=None,locked=False):
    if type(i)!=int or not db.query('SELECT 1 FROM files WHERE id=?',i):
        raise ValueError('录像不存在，请刷新列表')
    removed=[i,*db.duplicate_errors(i)]
    jobs=[db.job(n) for n in removed]
    for queue in (db.jobs,db.live_queue):
        with queue.mutex:
            if any(n in removed for n,live in queue.queue):
                raise ValueError('请等待分析队列处理完成')
    for j in jobs:
        if (j['status'] not in ('已完成','错误','中断','已停止') or j['id'] in db.archive_pending
                or j['id'] in db.running or j['id'] in db.rescans
                or j['meta'].get('archive',{}).get('status')=='copying'):
            raise ValueError('请先停止录像分析并等待归档任务结束')
    job=jobs[0]
    events=db.query('''SELECT e.*,c.data FROM events e LEFT JOIN choices c ON e.id=c.id
                       WHERE e.job IN ('''+','.join('?'*len(removed))+') ORDER BY e.id',*removed)
    picks=_picks(db,job,[e for e in events if e['job']==i])
    settings=environment.preferences()
    proof,reason=_archive(db,job,removed,picks,settings,locked)
    name=Path(job['meta'].get('archive',{}).get('sourcePath') or job['path']).name
    if job['meta'].get('fragment'):name=Path(job['path']).name
    summary=dict(name=name,clips=len(db.clips(i)),saved=len(picks),duplicates=len(removed)-1,
                 archive=bool(proof),reason=reason)
    state=[str(db.home),getattr(db,'project_id',None),jobs,events,picks,proof,summary,db.gap,
           db.pref('sequence',[]),db.pref('pending',[]),db.pref('fineHead',0),
           [settings[k] for k in ('sharedIndex','sharedFolder','autoArchive')]]
    summary['token']=hmac.new(_SECRET,catalog.revision(state).encode(),'sha256').hexdigest()
    if token is not None and (not isinstance(token,str) or not token.isascii()
                              or not hmac.compare_digest(token,summary['token'])):
        raise ValueError(_CHANGED)
    return summary,removed,events,picks,proof,Path(job['path'])


def plan(db,i):
    with _transaction(db):
        return _inspect(db,i)[0]


@contextmanager
def _verified_file(proof,path):
    """Open exclusively, verify the whole copy and dispose *that handle* only.
    Never unlink any filename supplied by a project or passed by the browser.
    """
    if not proof:
        yield lambda:None
        return
    import msvcrt
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.CreateFileW.restype=ctypes.c_void_p
    # GENERIC_READ | DELETE, no sharing, OPEN_EXISTING, OPEN_REPARSE_POINT.
    handle=kernel.CreateFileW(str(path),0x80010000,0,None,3,0x00200000,None)
    if handle==ctypes.c_void_p(-1).value:
        raise ValueError('无法独占归档副本，请停止播放并关闭正在使用该录像的程序后重试')
    try:fd=msvcrt.open_osfhandle(handle,os.O_RDONLY|os.O_BINARY)
    except BaseException:
        kernel.CloseHandle(ctypes.c_void_p(handle))
        raise
    with os.fdopen(fd,'rb') as stream:
        info=os.fstat(fd)
        if (shared.file_identity(info)!=proof['identity'] or
                not proof['stamp'].startswith(f'{info.st_size}-{info.st_mtime_ns}-') or
                managed_media._hash(stream,None)!=proof['digest']):
            raise ValueError(_CHANGED)
        marked=False
        def dispose(flag=True):
            nonlocal marked
            value=ctypes.c_ubyte(flag)
            if not kernel.SetFileInformationByHandle(ctypes.c_void_p(handle),4,ctypes.byref(value),1):
                raise ValueError('无法更改归档文件的删除状态，请检查权限')
            marked=flag
        try:yield dispose
        except BaseException:
            if marked:dispose(False)
            raise


def _remove(db,removed,events,picks,proof):
    conn=db.db
    ids={e['id'] for e in events}
    db.setpref('deletedJobMax',max(db.pref('deletedJobMax',0),*removed))
    if ids:
        db.setpref('deletedEventMax',max(db.pref('deletedEventMax',0),max(ids)))
        db.setpref('sequence',[x for x in db.pref('sequence',[]) if x not in ids])
        pending=[]
        for proposal in db.pref('pending',[]):
            proposal['items']=[x for x in proposal['items'] if x['id'] not in ids]
            if proposal['items']:pending.append(proposal)
        db.setpref('pending',pending)
        # Old rough revisions should remain usable for all surviving shots.
        for row in db.query('SELECT id,body FROM revisions'):
            body=json.loads(row['body'])
            cuts=[x for x in body['cuts'] if x['job'] not in removed]
            order=[x for x in body['order'] if x not in ids]
            if cuts!=body['cuts'] or order!=body['order']:
                body.update(cuts=cuts,order=order)
                conn.execute('UPDATE revisions SET body=? WHERE id=?',(json.dumps(body),row['id']))
    for n in removed:
        conn.execute('DELETE FROM choices WHERE id IN (SELECT id FROM events WHERE job=?)',(n,))
        conn.execute('DELETE FROM events WHERE job=?',(n,))
        conn.execute('DELETE FROM files WHERE id=?',(n,))
    for item in picks:
        conn.execute('DELETE FROM lib.saved_picks WHERE item=?',(item['id'],))
        conn.execute('DELETE FROM lib.labels WHERE item=?',(item['id'],))
        conn.execute('DELETE FROM lib.items WHERE id=?',(item['id'],))
    if proof:
        source=proof['source']
        conn.execute('DELETE FROM lib.labels WHERE item=?',(source,))
        conn.execute('DELETE FROM lib.items WHERE id=?',(source,))
        conn.execute('DELETE FROM lib.recording_origins WHERE source=?',(source,))
        conn.execute('DELETE FROM lib.recording_copies WHERE source=?',(source,))
        conn.execute('DELETE FROM lib.files WHERE id=?',(source,))
        # Invalidate scans that saw the file before this transaction began.
        conn.execute('UPDATE lib.roots SET generation=? WHERE id=?',(shared._id(),proof['root']))


def commit(db,i,token):
    if not token:raise ValueError('请先确认删除录像')
    with _transaction(db):
        summary,removed,events,picks,proof,path=_inspect(db,i,token)
    # A large file hash must not hold either SQLite writer or the editor mutex.
    with _verified_file(proof,path) as dispose,db.guard:
        with _transaction(db):
            _inspect(db,i,token,locked=bool(proof))
            _remove(db,removed,events,picks,proof)
            dispose()
        for n in removed:
            db.metrics.pop(n,None)
            db.estimates.pop(n,None)
            db.feed_hints.pop(n,None)
            db.supplements.pop(n,None)
            db.cancelled.discard(n)
        db._contents=None
        db.catalog+=1
        db.generation+=1
    return dict(removed=removed,archive=summary['archive'],saved=summary['saved'])
