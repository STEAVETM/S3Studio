"""Edit source-time kill markers without deleting the detector's original rows."""
from fractions import Fraction
from pathlib import Path
import json
import math
import secrets

import catalog
import editor


def _time(job, value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError('请指定有效的原片时间')
    end = job['meta'].get('duration') or job['progress']
    if job['status'] == '录制中' and value >= end:
        import live_fragments
        end = max(end, live_fragments.query(job['id'], Path(job['path']), limit=0).get('duration', 0))
    if not 0 <= value < end:
        raise ValueError('击杀点须位于可播放的录像内')
    return value


def _groups(db, job):
    return [x for x in db.clips(job) if x['kind'] == 'kill']


def _events(group):
    return [e['id'] for e in group['events']]


def _choices(db, job):
    return {r['id']: r['data'] for r in db.query(
        'select c.* from choices c join events e on e.id=c.id where e.job=?', job)}


def _store(db, ident, data):
    if data is None:
        db.write('delete from choices where id=?', ident)
    else:
        db.write('insert or replace into choices values(?,?)', ident, data)


def _reconcile(db, job, before, order, target):
    # A candidate's key is its first event. Carry hand edits to the surviving
    # group, including when the insertion precedes its old first event.
    groups = _groups(db, job)
    remaining = {i for g in groups for i in _events(g)}
    # A moved event must not take the slot or notes from its former siblings.
    surviving = {x['id']: [i for i in _events(x) if i in remaining] for x in before}
    roots = {}
    for x in before:
        ids = surviving[x['id']]
        if ids:
            anchor = next((i for i in ids if i != target), ids[0])
            roots[anchor] = x
    # Do not collapse independently curated cuts if a new point bridges them.
    split = set()
    for group in groups:
        curated = False
        for i in _events(group):
            old = roots.get(i)
            if not old or not old['choice']:
                continue
            if i != group['id'] and (curated or old['choice'].get('split')):
                split.add(i)
            curated = True
    for i in split:
        db.save(i, split=True)
    if split:
        groups = _groups(db, job)
    after = {i: g for g in groups for i in _events(g)}
    anchors = {old: None for old, ids in surviving.items() if not ids}
    writes = {}
    duration = db.job(job)['meta'].get('duration')
    for first, x in roots.items():
        new = after[first]
        if _events(x) == _events(new) and target not in _events(x):
            continue
        old, dest = x['id'], new['id']
        anchors[old] = dest
        if not x['choice']:
            continue
        saved = x['choice'].copy()
        if old != dest:
            db.save(old, **{key: None for key in saved})
        if 'hits' in saved:
            saved['hits'] = {key: v for key, v in x['hits'].items() if int(key) in _events(new)} or None
        # Preserve explicit trims and the duration of already accepted footage.
        if 'a' in saved or saved.get('state') == 'keep':
            saved['a'] = max(0, new['first']-4) if new['first'] < x['a'] else x['a']
        if 'z' in saved or saved.get('state') == 'keep':
            saved['z'] = x['z'] if new['last'] < x['z'] else new['last']+2.2
            if duration:
                saved['z'] = min(saved['z'], duration)
        writes[dest] = saved
    for dest, saved in writes.items():
        db.save(dest, **saved)
    # Split-off candidates retain their own hit corrections. A removed kill
    # must never donate its hit or notes to a neighbouring unrelated event.
    sources = {i: x for x in before for i in _events(x)}
    for group in groups:
        ident = group['id']
        old_hits = {str(i): x['hits'][str(i)] for i in _events(group)
                    for x in [sources.get(i)] if x and str(i) in x['hits']}
        if old_hits and old_hits != writes.get(ident,group['choice']).get('hits',{}):
            start = writes.get(ident,{}).get('a',group['a'])
            stop = writes.get(ident,{}).get('z',group['z'])
            db.save(ident, hits=old_hits, a=min(start, *old_hits.values()),
                    z=max(stop, max(old_hits.values())+.000001))
    updated = list(dict.fromkeys(anchors.get(i,i) for i in order if anchors.get(i,i) is not None))
    if updated != order:
        db.setpref('sequence', updated)
    return anchors


def edit(db, data):
    job, op = data.get('job'), data.get('action')
    if type(job) is not int or op not in ('add', 'remove', 'move', 'undo'):
        raise ValueError('请指定录像和击杀点操作')
    with catalog.atomic(db):
        jobs, clips, _ = editor.guard(db, data.get('revision'))
        j = next((item for item in jobs if item['id'] == job), None)
        if not j:
            raise ValueError('录像不存在')
        history = getattr(db, '_kill_undo', {})
        if op == 'undo':
            token = data.get('undoToken')
            record = history.get(token)
            if not record or record['job'] != job:
                raise ValueError('该击杀点已撤销或当前窗口没有撤销记录')
            if data['revision'] != record['revision'] or _stamp(db,job) != record['stamp']:
                raise ValueError('标记或剪辑已更改，无法直接撤销。请重新校对击杀点。')
            ident = record['event']
            e = record['previous']
            if e is None:
                db.write("update events set k='removed_kill' where job=? and id=?",job,ident)
            else:
                db.write('update events set k=?,t=?,battle=?,evidence=?,pts=? where job=? and id=?',
                         e['k'],e['t'],e['battle'],e['evidence'],e['pts'],job,ident)
            for key, value in record['choices'].items():
                _store(db,key,value)
            if record['order'] is not None:
                db.setpref('sequence',record['order'])
            result = dict(event=ident, revision=editor.revision(db))
            history.pop(token)
            return result

        before = [x for x in clips if x['job'] == job and x['kind'] == 'kill']
        order, choices = db.pref('sequence', []), _choices(db, job)
        ident, previous = data.get('event'), None
        if op != 'add':
            if type(ident) is not int:
                raise ValueError('请指定击杀事件编号')
            rows = db.query("select * from events where job=? and id=? and k='kill'",job,ident)
            if not rows:
                raise ValueError('这条击杀点已变化，请重新选择')
            previous = rows[0]
        if op == 'remove':
            db.write("update events set k='removed_kill' where job=? and id=?",job,ident)
        else:
            t = _time(j, data.get('time'))
            rate = float(Fraction(str(j['meta'].get('rate') or '60')))
            tolerance = .5 / max(1,rate)
            if any(abs(e['t']-t) <= tolerance for x in before for e in x['events']):
                raise ValueError('该位置已有击杀点')
            if op == 'add':
                ident = db.event(job,'kill',t,ev='manual')
            else:
                db.write("update events set t=?,battle=0,evidence='manual',pts=null where job=? and id=?",
                         t,job,ident)
        anchors = _reconcile(db, job, before, order, ident)
        revision = editor.revision(db)
        current = _choices(db,job)
        delta = {i: choices.get(i) for i in choices.keys() | current.keys() if choices.get(i) != current.get(i)}
        token = secrets.token_hex(12)
        # Window-scoped undo keeps only deltas, never video buffers or entire catalogs.
        history[token] = dict(job=job,event=ident,previous=previous,choices=delta,revision=revision,
                              stamp=_stamp(db,job),order=order if db.pref('sequence',[])!=order else None)
        while len(history)>64:
            history.pop(next(iter(history)))
        db._kill_undo = history
        return dict(event=ident, revision=revision, undoToken=token, anchors=anchors)


def _stamp(db, job):
    return catalog.revision(db.query("select id,t,evidence from events where job=? and k='kill' order by id",job))
