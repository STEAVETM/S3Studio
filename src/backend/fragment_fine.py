"""Move the project's fine-edit bin and its entire undo tree to retained media.

The caller holds db.guard throughout each operation and owns the SQLite
transaction, physical files and archive checks. Never open media under the lock.
"""
from bisect import bisect_right
from collections import defaultdict
import hashlib
import json
import math
import os
from pathlib import Path
import zlib

import catalog

EPS = 1e-6


def _time(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def _bounds(item, duration):
    a, z = item.get('a'), item.get('z')
    if not (_time(a) and _time(z) and a < z <= duration + EPS):
        raise ValueError('精剪素材或历史片段的入出点超出原录像，无法安全切分')
    return a, z


def _path(value):
    return os.path.normcase(os.path.normpath(value))


def _assets(db, job):
    target = _path(job['path'])
    archive = job['meta'].get('archive', {})
    assets, registered = {}, set()
    for row in db.query('SELECT id,data FROM assets ORDER BY id'):
        ident = row['id']
        registered.add(ident)
        try:
            m = json.loads(row['data'])
            path = _path(m['path'])
        except (ValueError, KeyError, TypeError) as error:
            raise ValueError('精剪素材登记损坏，无法确认原录像引用') from error
        owner = m.get('job')
        if path != target:
            if owner != job['id'] and ident != 'j'+str(job['id']):
                continue
            # A reference created before automatic archiving can still point to
            # the input file. Require the archive's original fingerprint too.
            if not archive.get('sourcePath') or path != _path(archive['sourcePath']):
                raise ValueError('精剪素材路径与录像登记不一致，请核对原录像')
            stamp = archive.get('sourceStamp')
        else:
            stamp = job['stamp']
        if (m.get('id') != ident or m.get('kind') != 'video' or owner not in (None, job['id'])
                or not stamp or m.get('stamp') != stamp):
            raise ValueError('精剪素材与录像指纹或归属不一致，请核对原录像')
        _bounds(m, job['meta']['duration'])
        assets[ident] = m
    return assets, registered


def _read(body):
    try:
        p = json.loads(zlib.decompress(body))
        if not isinstance(p['clips'], list) or any(
                not isinstance(x, dict) or not isinstance(x.get('asset'), str) for x in p['clips']):
            raise ValueError
        return p
    except (KeyError, ValueError, TypeError, zlib.error) as error:
        raise ValueError('精剪历史版本损坏，无法确认原录像引用') from error


def _scan(db, job):
    assets, registered = _assets(db, job)
    whole = 'j'+str(job['id'])
    used = {ident: set() for ident in assets}
    versions = []
    digest = hashlib.sha256()
    hidden = sorted(set(db.pref('hiddenBin', [])) & assets.keys())
    digest.update(catalog.revision([job['id'], job['path'], job['stamp'], assets, hidden]).encode())
    # Read one version at a time, including redo branches and versions not
    # listed in the UI. Other recordings may migrate in the same transaction.
    for version, body in db.db.execute('SELECT id,body FROM sequences ORDER BY id'):
        matched = False
        for index, x in enumerate(_read(body)['clips']):
            ident = x['asset']
            if ident not in assets:
                # Music beds come from soundtracks. All other source entries
                # are registered when a version is created, even rough ones.
                if ident not in registered and not ident.startswith('m'):
                    raise ValueError('精剪历史中缺少素材登记，无法核对原录像引用')
                continue
            used[ident].add(_bounds(x, job['meta']['duration']))
            digest.update(catalog.revision([version, index, x]).encode())
            matched = True
        if matched:
            versions.append(version)
    # Rough selections are registered automatically. They are regenerated
    # from the current rough cut, so an unused row alone protects no footage.
    # Explicit shared-bin imports, even hidden ones, retain their saved range.
    for ident, m in assets.items():
        if ident != whole and not ident.startswith('r'):
            used[ident].add((m['a'], m['z']))
    ranges = sorted({span for spans in used.values() for span in spans})
    info = dict(ranges=ranges, token=digest.hexdigest(), assets=len(assets), versions=len(versions))
    return info, assets, used, versions


def inspect(db, job):
    return _scan(db, job)[0]


def _part(parts, starts, span):
    a, z = span
    index = bisect_right(starts, a + EPS) - 1
    if index >= 0:
        part = parts[index]
        if part['z'] + EPS >= z and part['meta']['duration'] + EPS >= z - part['a']:
            return part
    raise ValueError(f'没有单个分片完整覆盖精剪引用的 {a:.3f} 至 {z:.3f} 秒，已停止切分')


def _shift(part, a, z):
    return max(0, a - part['a']), min(part['meta']['duration'], z - part['a'])


def _copy(m, part, span, whole):
    meta = part['meta']
    a, z = _shift(part, *span)
    if z <= a or m.get('hasAudio') and 'tracks' in meta and not meta['tracks']:
        raise ValueError('分片时长或音轨不符合精剪素材要求')
    if whole:
        ident = 'j'+str(part['job'])
    else:
        # Keep automatic entries in the history-only namespace. Use fresh
        # IDs so a browser cannot reuse old footage for the new time origin.
        prefix = 'r' if m['id'].startswith('r') else 'f'
        ident = prefix + catalog.revision([m['id'], part['job'], part['stamp']])[:32]
    new = dict(m, id=ident, job=part['job'], path=str(part['path']), stamp=part['stamp'],
               duration=meta['duration'], a=a, z=z)
    if whole:
        new['name'] = Path(part['path']).name
    for key in ('width', 'height', 'rate', 'vfr', 'alpha'):
        if key in meta:
            new[key] = meta[key]
    if 'tracks' in meta:
        new['hasAudio'] = bool(meta['tracks'])
    return new


def _plan(job, assets, used, parts):
    by_job, paths = {}, {_path(job['path'])}
    for part in parts:
        duration = part['meta'].get('duration')
        if (not _time(duration) or not duration or not _time(part['a']) or not _time(part['z'])
                or part['a'] >= part['z'] or not part['stamp'] or not Path(part['path']).is_absolute()
                or type(part['job']) is not int or part['job'] <= 0 or part['job'] == job['id']
                or part['job'] in by_job or _path(part['path']) in paths):
            raise ValueError('分片的录像编号、路径或时长无效')
        by_job[part['job']] = part
        paths.add(_path(part['path']))
    if not parts:
        raise ValueError('未生成可替换精剪素材的分片')
    parts = sorted(parts, key=lambda part: part['a'])
    starts = [part['a'] for part in parts]
    if any(left['z'] > right['a']+EPS for left, right in zip(parts, parts[1:])):
        raise ValueError('分片的原录像时间范围重叠，无法确认精剪素材归属')
    copies, moves = defaultdict(list), {}
    for ident, m in assets.items():
        whole = ident == 'j'+str(job['id'])
        groups = defaultdict(list)
        for span in sorted(used[ident]):
            groups[_part(parts, starts, span)['job']].append(span)
        if whole and not groups:
            groups.update((part['job'], []) for part in parts)
        for number, spans in groups.items():
            part = by_job[number]
            if whole:
                default = (part['a'], part['a'] + part['meta']['duration'])
            elif (m['a'], m['z']) in spans:
                default = (m['a'], m['z'])
            else:
                default = (min(a for a, z in spans), max(z for a, z in spans))
            new = _copy(m, part, default, whole)
            copies[ident].append(new)
            for span in spans:
                moves[ident, span] = (new['id'], *_shift(part, *span))
    return copies, moves


def commit(db, job, info, parts):
    if not db.db.in_transaction:
        raise ValueError('精剪引用迁移必须在录像切分事务内执行')
    current, assets, used, versions = _scan(db, job)
    if current['token'] != info.get('token'):
        raise ValueError('精剪素材或历史版本已变化，请重新预览切分范围')
    if not assets:
        return
    copies, moves = _plan(job, assets, used, parts)
    rows = [(m['id'], json.dumps(m, ensure_ascii=False, allow_nan=False))
            for group in copies.values() for m in group]
    if any(db.query('SELECT 1 FROM assets WHERE id=?', key) for key, _ in rows):
        raise ValueError('分片与已有精剪素材编号冲突，已停止切分')
    db.db.executemany('INSERT INTO assets(id,data) VALUES(?,?)', rows)
    for version in versions:
        p = _read(db.query('SELECT body FROM sequences WHERE id=?', version)[0]['body'])
        for x in p['clips']:
            if x['asset'] in assets:
                x['asset'], x['a'], x['z'] = moves[x['asset'], (x['a'], x['z'])]
        body = json.dumps(p, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()
        db.db.execute('UPDATE sequences SET body=? WHERE id=?', (zlib.compress(body, 2), version))
    db.db.executemany('DELETE FROM assets WHERE id=?', ((ident,) for ident in assets))
    hidden = set(db.pref('hiddenBin', []))
    if hidden.intersection(assets):
        updated = (hidden - assets.keys()) | {m['id'] for key in hidden for m in copies.get(key, ())}
        db.setpref('hiddenBin', sorted(updated))
    names = db.pref('binNames', {})
    if names.keys() & assets.keys():
        for ident in names.keys() & assets.keys():
            name = names.pop(ident)
            group = copies.get(ident, ())
            for number, item in enumerate(group, 1):
                suffix = f' · 分片 {number:03}' if len(group)>1 else ''
                names[item['id']] = name[:160-len(suffix)] + suffix
        db.setpref('binNames', names)
    db.setpref('fragmentRevision', db.pref('fragmentRevision', 0) + 1)
    db.mediaRevision += 1
    db.sourceStats = {}
    db.sourceIssues = {k:v for k,v in getattr(db, 'sourceIssues', {}).items() if k not in assets}
    db._contents = None
