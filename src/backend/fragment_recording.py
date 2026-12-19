"""Desktop-only fragmentation of a proven, project-owned recording copy."""
from bisect import bisect_right
from contextlib import ExitStack
from fractions import Fraction
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import shutil
import time

import catalog
import disk_guard
import environment
import fragment_fine
import fragment_media
import managed_media
import recording_delete
import shared_catalog as shared

_SECRET = secrets.token_bytes(32)
_CHANGED = '录像、保留范围或引用已变化，请重新估算并确认'
_SCOPES = ('all', 'keep', 'exceptSkipped')


def _merged(intervals):
    result = []
    for a, z in sorted(intervals):
        if result and a <= result[-1][1]:
            result[-1] = (result[-1][0], max(result[-1][1], z))
        else:
            result.append((a, z))
    return result


def _locate(parts, a, z):
    for part in parts:
        if part['a'] <= a + 1e-7 and z <= part['z'] + .0011:
            return part
    raise ValueError('保留区间与分片不匹配，已停止拆分')


def _scope(clips, scope):
    if scope not in _SCOPES:
        raise ValueError('请选择保留范围')
    return [x for x in clips if scope == 'all' or
            (x['choice'].get('state') == 'keep' if scope == 'keep' else x['choice'].get('state') != 'skip')]


def _snapshot(db, i, scope, locked=False):
    if type(i) is not int or not db.query('SELECT id FROM files WHERE id=?', i):
        raise ValueError('未找到对应录像')
    job = db.job(i)
    meta = job['meta']
    if (job['status'] != '已完成' or i in db.archive_pending or i in db.running
            or i in db.rescans or i in db.supplements or meta.get('fragment')):
        raise ValueError('仅支持已完成分析、尚未拆分的完整录像')
    if db.duplicate_errors(i):
        raise ValueError('存在重复的录像记录，请先处理后重试')
    if db.pref('pending', []):
        raise ValueError('请先处理待采纳的粗剪提案，避免拆分后提案失效')
    archive = meta.get('archive', {})
    source = archive.get('id')
    if not source or archive.get('status') != 'done':
        raise ValueError('请先完成原录像归档。原位引用不支持碎片化。')
    settings = environment.preferences()
    items = db.query('SELECT * FROM lib.items WHERE source=? AND id!=? ORDER BY id', source, source)
    proof, reason = recording_delete._archive(db, job, [i], items, settings, locked, remap_assets=True)
    if not proof:
        raise ValueError('不能拆分。' + reason)
    if not db.query('SELECT 1 FROM lib.roots WHERE id=? AND path=?', proof['root'], settings['sharedFolder']):
        raise ValueError('归档目录已更改，请先检查首选项')
    if any(r['original'] != job['stamp'] or r['z'] is None for r in items):
        raise ValueError('素材库有旧版或失联的选段，请先核实原录像')
    fine = fragment_fine.inspect(db, job)
    events = db.query('''SELECT e.*,c.data FROM events e LEFT JOIN choices c ON c.id=e.id
                         WHERE job=? ORDER BY e.t,e.id''', i)
    matches, clips = db.indexed(i, source=True)
    keep = _scope(clips, scope)
    if not keep:
        raise ValueError('此范围没有可保留的候选片段，请切换保留范围')
    if any(not x['usable'] for x in keep):
        raise ValueError('请先修正超出标记范围的剪辑点')
    windows = _merged((x['a'], x['z']) for x in keep)
    def extra(a, z):
        return not any(lo <= a and z <= hi for lo, hi in windows)
    saved = [(x['a'], x['z']) for x in items if extra(x['a'], x['z'])]
    protected = [tuple(pair) for pair in fine['ranges'] if extra(*pair)]
    ranges = _merged(windows + saved + protected)
    duration = meta['duration']
    if any(not (0 <= a < z <= duration + .0001) for a, z in ranges):
        raise ValueError('选段或剪辑引用超出录像范围，请先检查入出点')
    stats = dict(name=Path(archive['sourcePath']).name, duration=duration,
                 originalBytes=int(job['stamp'].split('-', 1)[0]), clips=len(keep),
                 total=len(clips), saved=len(saved), protected=len(set(protected)))
    state = [str(db.home), getattr(db, 'project_id', ''), scope, db.gap, job, events, proof,
             items, fine, ranges, db.pref('sequence', []), db.pref('fineHead', 0),
             settings['sharedFolder'], settings['sharedIndex']]
    return dict(job=job, events=events, proof=proof, items=items, fine=fine, keep=keep,
                matches=matches, ranges=ranges, stats=stats, revision=catalog.revision(state))


def _signed(snapshot, parts):
    revision = catalog.revision([snapshot['revision'], parts])
    return hmac.new(_SECRET, revision.encode(), 'sha256').hexdigest()


def _plan(db, i, scope):
    with recording_delete._transaction(db):
        snap = _snapshot(db, i, scope)
    job, stats = snap['job'], snap['stats']
    path = Path(job['path'])
    duration = stats['duration']
    key = (i, str(path), job['stamp'], snap['proof']['identity'], duration)
    cached = db.fragment_index
    if not cached or cached[0] != key:
        index = fragment_media.index(path, duration, db.stopping.is_set)
        db.fragment_index = key, index
    else:
        index = cached[1]
    parts = fragment_media.plan(path, snap['ranges'], duration, db.stopping.is_set, index=index)
    size = sum(p['bytes'] for p in parts)
    length = sum(p['z']-p['a'] for p in parts)
    can_save = bool(parts and size < stats['originalBytes'] and length < duration-.0011)
    stats.update(parts=len(parts), keptDuration=length, estimatedBytes=size,
                 savedBytes=stats['originalBytes']-size if can_save else 0,
                 token=_signed(snap, parts) if can_save else '')
    return snap, parts


def plan(db, i, scope='all'):
    with db.fragment_lock:
        snap, _ = _plan(db, i, scope)
        return snap['stats']


def progress(db, i):
    item = db.fragment_status
    if item and item[0] == i:
        return dict(active=True, progress=item[1], stage=item[2])
    return dict(active=False)


def _point(value, part):
    return round(max(0., min(part['meta']['duration'], value-part['a'])), 6)


def _pts(value, old, part):
    if value is None:
        return None
    new = part['meta']
    relative = (value-old['first'])*Fraction(old['tb']) - Fraction(str(part['a']))
    return new['first'] + round(relative/Fraction(new['tb']))


def _adjust(values, part, kept):
    for key in ('a', 'z'):
        if key in values:
            values[key] = _point(values[key], part)
    if 'hits' in values:
        values['hits'] = {k: _point(t, part) for k, t in values['hits'].items()
                          if int(k) in kept and part['a'] <= t < part['z']}


def _move_project(db, snap, parts):
    old, events = snap['job'], snap['events']
    job, meta = old['id'], old['meta']
    selected = {}
    for x in snap['keep']:
        part = _locate(parts, x['a'], x['z'])
        for e in catalog.owned_events(x):
            selected[e['id']] = part
    starts = [p['a'] for p in parts]
    original_ids = {e['id'] for e in events}
    drop = original_ids - set(selected)
    db.setpref('deletedJobMax', max(job, db.pref('deletedJobMax', 0)))
    db.setpref('deletedEventMax', max({db.pref('deletedEventMax', 0)} | original_ids))
    db.setpref('sequence', [v for v in snap['order'] if v not in drop])
    for e in events:
        ident, t, k = e['id'], e['t'], e['k']
        part = selected.get(ident)
        if not part:
            n = bisect_right(starts, t) - 1
            if n < 0 or t >= parts[n]['z'] or k in ('session_start', 'session_end'):
                continue
            part = parts[n]
            # A skipped marker can be inside another cut or a GOP margin.
            # Keep tombstones so a later supplement cannot bring it back.
            if k in ('kill', 'star'):
                k = 'removed_' + k
        db.write('UPDATE events SET job=?,t=?,raw=?,pts=?,k=? WHERE id=?',
                 part['job'], _point(t, part), _point(e['raw'], part),
                 _pts(e['pts'], meta, part), k, ident)
        if e['data'] and ident in selected:
            values = json.loads(e['data'])
            _adjust(values, part, selected)
            db.write('UPDATE choices SET data=? WHERE id=?', json.dumps(values), ident)
        elif e['data']:
            db.write('DELETE FROM choices WHERE id=?', ident)
    for p in parts:
        for match in snap['matches']:
            if p['a'] <= match['a'] and match['z'] <= p['z']+.000001 and match['closed']:
                db.event(p['job'], 'session_start', _point(match['a'], p), match['b'])
                db.event(p['job'], 'session_end', _point(match['z'], p), match['b'])
        # Never advertise a truncated match as a whole game.
    db.write('DELETE FROM choices WHERE id IN (SELECT id FROM events WHERE job=?)', job)
    db.write('DELETE FROM events WHERE job=?', job)
    for row in db.query('SELECT id,body FROM revisions'):
        body = json.loads(row['body'])
        cuts = []
        for cut in body['cuts']:
            if cut['job'] == job:
                part = selected.get(cut['id'])
                if not part or any(selected.get(k) is not part for k in cut['ids']):
                    continue
                cut['job'] = part['job']
                _adjust(cut['values'], part, selected)
            cuts.append(cut)
        body['cuts'] = cuts
        body['order'] = [ident for ident in body['order'] if ident not in drop]
        db.write('UPDATE revisions SET body=? WHERE id=?', json.dumps(body), row['id'])
    db.write('DELETE FROM files WHERE id=?', job)


def _register(db, snap, parts):
    old, proof = snap['job'], snap['proof']
    meta, source, root = old['meta'], proof['source'], proof['root']
    archive = meta['archive']
    version = shared._id()
    library_name = None
    if db.query("SELECT 1 FROM lib.sqlite_master WHERE type='table' AND name='item_names'"):
        names = db.query('SELECT name FROM lib.item_names WHERE item=?',source)
        if names:library_name = names[0]['name']
    labels = db.query('SELECT tag,position FROM lib.labels WHERE item=? ORDER BY position', source)
    db.write('UPDATE lib.roots SET generation=? WHERE id=?', version, root)
    # Allocate new job IDs before retiring the old job. Keep chronological order
    # in the recording rail, which sorts by descending job number.
    for number,part in reversed(list(enumerate(parts,1))):
        path = Path(part['path'])
        stamp, modified, size = shared._fingerprint(path)
        if stamp != part['stamp'] or shared.file_identity(path.lstat()) != part['identity']:
            raise ValueError('分片文件被更改，请重试')
        ident = part['source'] = shared._key(str(path.parent.parent)+'|'+str(path))
        db.write('INSERT INTO lib.files VALUES(?,?,?,?,?,?,?,0,?)',
                 ident, root, str(path), 'video', stamp, modified, size, version)
        db.write('INSERT INTO lib.items VALUES(?,?,?,?,0,NULL,NULL,?)',
                 ident, ident, path.name, time.time(), version)
        suffix = f' · 分片 {number:03}'
        if library_name:
            db.write('INSERT INTO lib.item_names VALUES(?,?)',ident,library_name[:160-len(suffix)]+suffix)
        for label in labels:
            db.write('INSERT INTO lib.labels VALUES(?,?,?)', ident, label['tag'], label['position'])
        info = part['meta']
        if meta.get('displayName'):info['displayName']=meta['displayName'][:160-len(suffix)]+suffix
        origin = 'fragment-' + part['digest']
        info.update(fragment=dict(job=old['id'], sourceStamp=archive['sourceStamp'],
                                  a=part['a'], z=part['z']),
                    added=meta.get('added', time.time()),
                    archive=dict(status='done', path=str(path), stamp=stamp, id=ident,
                                 sourcePath=archive['sourcePath'], sourceStamp=origin))
        for k in ('weapons', 'modes', 'analysis', 'analysisDevice'):
            if k in meta:
                info[k] = meta[k]
        info['mapSpans'] = [[_point(a, part), _point(z, part)] for a,z in meta.get('mapSpans', [])
                            if part['a'] <= a < z <= part['z']]
        info['unmatchedFeed'] = [_point(t, part) for t in meta.get('unmatchedFeed', [])
                                 if part['a'] <= t < part['z']]
        info['recoveredPts'] = [_pts(v, meta, part) for v in meta.get('recoveredPts', [])
                                if part['a'] <= (v-meta['first'])*float(Fraction(meta['tb'])) < part['z']]
        info['checked'] = sum(1 for x in snap['keep'] for e in catalog.owned_events(x)
                              if e['k']=='kill' and e['evidence']=='slide' and part['a'] <= e['t'] < part['z'])
        part['job'] = db.write('''INSERT INTO files(id,path,stamp,status,progress,meta,error)
            SELECT max(coalesce(max(id),0),?)+1,?,?,'已完成',?,?,''
            FROM files''', db.pref('deletedJobMax', 0), str(path), stamp, info['duration'], json.dumps(info))
        db.write('INSERT INTO lib.recording_origins VALUES(?,?,?,?,?)',
                 ident, stamp, archive['sourcePath'], origin, part['digest'])
        db.write('INSERT INTO lib.recording_copies VALUES(?,?,?,?,?,?,?,0)',
                 ident, managed_media.owner(db, part['job']), part['identity'],
                 stamp, archive['sourcePath'], origin, part['digest'])
    for item in snap['items']:
        part = _locate(parts, item['a'], item['z'])
        db.write('UPDATE lib.items SET source=?,original=?,a=?,z=?,version=? WHERE id=?',
                 part['source'], part['stamp'], _point(item['a'], part),
                 _point(item['z'], part), version, item['id'])
        if item['id'].startswith('pick-'):
            row = db.query('SELECT data FROM lib.saved_picks WHERE item=?', item['id'])
            if row:
                data = json.loads(row[0]['data'])
                for event in data.get('events', []):
                    for k in ('t', 'raw', 'hit'):
                        if event.get(k) is not None:
                            event[k] = _point(event[k], part)
                    if 'pts' in event:
                        event['pts'] = _pts(event['pts'], meta, part)
                db.write('UPDATE lib.saved_picks SET data=? WHERE item=?', json.dumps(data), item['id'])
    db.write('DELETE FROM lib.labels WHERE item=?', source)
    db.write('DELETE FROM lib.items WHERE id=?', source)
    for name in ('recording_copies', 'recording_origins'):
        db.write('DELETE FROM lib.'+name+' WHERE source=?', source)
    db.write('DELETE FROM lib.files WHERE id=?', source)


def _write_parts(db, snap, spans, created):
    from library import FF
    path = Path(snap['job']['path'])
    i = snap['job']['id']
    planned = snap['stats']['estimatedBytes']
    directory = shared._directory(path.parent)
    disk_guard.check(directory, planned)
    if shutil.disk_usage(directory).free <= planned:
        raise ValueError('需要先写完并校验所有分片，当前临时空间不足')
    prefix = secrets.token_hex(6)
    result = []
    done = 0
    for n, span in enumerate(spans, 1):
        if db.stopping.is_set():
            raise InterruptedError('已取消拆分，保留完整录像')
        shared._directory(directory)
        disk_guard.check(directory, span['bytes'])
        target = directory / f'{path.stem[:70]} · 分片 {n:03} · {prefix}.mp4'
        temp = directory / f'.s3-{prefix}-{n}.partial'
        def advance(fraction):
            amount = (done + fraction*span['bytes'])/planned
            db.fragment_status = (i, .9*amount, f'写入并校验分片 {n} / {len(spans)}')
        advance(0)
        meta = fragment_media.write(path, span, temp, FF, db.stopping.is_set, advance)
        identity = shared.file_identity(temp.lstat())
        created[temp] = identity
        with temp.open('r+b') as file:
            os.fsync(file.fileno())
            digest = managed_media._hash(file, db.stopping.is_set)
        stamp, _, size = shared._fingerprint(temp)
        result.append(dict(span, path=str(target), temp=temp, identity=identity,
                           meta=meta, stamp=stamp, size=size, digest=digest))
        done += span['bytes']
    return result


def _publish(db, snap, parts, scope, created):
    i = snap['job']['id']
    source = Path(snap['job']['path'])
    saved = snap['stats']['originalBytes'] - sum(p['size'] for p in parts)
    if saved <= 0:
        raise ValueError('实际分片没有节省空间，已保留原归档')
    db.fragment_status = (i, .91, '核对完整归档与复制凭证')
    # Hash the archive via an exclusive handle outside either writer lock.
    # Release or delete only that handle, never a path supplied by the UI.
    with recording_delete._verified_file(snap['proof'], source) as dispose, db.guard, ExitStack() as stack:
        db.fragment_status = (i, .97, '更新工程与素材库引用')
        with recording_delete._transaction(db):
            current = _snapshot(db, i, scope, locked=True)
            if current['revision'] != snap['revision']:
                raise ValueError(_CHANGED)
            disk_guard.check(environment.shared_index())
            for part in parts:
                temp, target = part['temp'], Path(part['path'])
                shared._directory(target.parent)
                if shared.file_identity(temp.lstat()) != created[temp]:
                    raise ValueError('临时分片已变化，已停止拆分')
                # Windows rename is atomic and never replaces an existing name.
                temp.rename(target)
                created[target] = created.pop(temp)
                stack.enter_context(managed_media._reader(target))
            snap['order'] = [x['id'] for x in catalog.contents(db)[2]]
            _register(db, snap, parts)
            fragment_fine.commit(db, snap['job'], snap['fine'], parts)
            _move_project(db, snap, parts)
            kept = {x['id'] for x in snap['keep']}
            after = {x['id'] for p in parts for x in db.clips(p['job'], source=True)}
            if after != kept:
                raise ValueError('分片后的分组与保留范围不一致，已保留原归档')
            if db.stopping.is_set():
                raise InterruptedError('工程正在关闭，已取消拆分')
        # Both sets of references are committed. Never roll back the validated
        # output files on an error disposing of the previous standalone copy.
        created.clear()
        db.fragment_index = db._contents = None
        db.metrics.pop(i, None)
        db.estimates.pop(i, None)
        db.cancelled.discard(i)
        db.catalog += 1
        db.generation += 1
        result = dict(removed=[i], jobs=[p['job'] for p in parts], parts=len(parts), savedBytes=saved)
        try:
            dispose()
        except (ValueError, OSError):
            db.notice = '已保存分片并更新引用，但完整归档仍在磁盘上，尚未释放空间。'
            result.update(savedBytes=0, warning=db.notice)
        return result


def commit(db, i, scope, token):
    if not isinstance(token, str) or not token.isascii() or len(token) != 64:
        raise ValueError('请先查看空间估算并确认拆分')
    if not db.fragment_lock.acquire(blocking=False):
        raise ValueError('正在计算或执行另一项拆分，请稍后重试')
    created = {}
    db.fragment_status = (i, 0., '核对保留范围')
    try:
        snap, spans = _plan(db, i, scope)
        if not hmac.compare_digest(token, snap['stats']['token']):
            raise ValueError(_CHANGED)
        parts = _write_parts(db, snap, spans, created)
        return _publish(db, snap, parts, scope, created)
    finally:
        for path, identity in created.items():
            try:
                shared._directory(path.parent)
                if shared.file_identity(path.lstat()) == identity:
                    path.unlink()
            except FileNotFoundError:
                pass
            except (OSError, ValueError):
                db.notice = '临时分片正在使用或已变化，未能清除。完整归档已保留。'
        db.fragment_status = None
        db.fragment_lock.release()

