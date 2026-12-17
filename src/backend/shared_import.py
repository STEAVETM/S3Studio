"""Copy a selection of catalogue entries into the project's immutable asset list."""
import json
import math
import os
from pathlib import Path

import catalog
import disk_guard
import sequence
import shared_catalog
from library import writing


def _selection(items):
    if not isinstance(items, list) or not 1 <= len(items) <= 200:
        raise ValueError('一次请选择 1 至 200 个素材')
    selected = {}
    for pick in items:
        if (not isinstance(pick, dict) or pick.keys() != {'id', 'revision'} or
                not all(isinstance(v, str) and 1 <= len(v) <= 160 for v in pick.values())):
            raise ValueError('请选择含有效编号及版本的素材')
        ident, rev = pick['id'], pick['revision']
        if selected.setdefault(ident, rev) != rev:
            raise ValueError('同一素材包含多个版本，请刷新后重新选择')
    return selected


def _resolve(db, selected, allowed):
    public = [i for i in selected if not i.startswith('match-')]
    found = {}
    if public:
        items = shared_catalog.get_many(public, allowed=allowed)
        found.update((m['id'], m) for m in items)
    result = []
    for ident, revision in selected.items():
        if ident.startswith('match-'):
            from match_items import get
            item = get(db, ident)
        else:
            item = found.get(ident)
        if not item or item['id'] != ident or item['revision'] != revision:
            raise ValueError('素材已更新，请刷新后重新选择')
        result.append(item)
    return result


def _media(item, cache):
    if item.get('missing') or item.get('changed'):
        raise ValueError('素材已移动或改变，请重新核对')
    path = Path(item['path'])
    key = path, item['stamp']
    if key not in cache:
        try:
            if not path.is_absolute() or path.resolve(strict=True) != path or writing(path):
                raise ValueError('素材不可用或仍在写入，请重新核对')
            media = (sequence.probe(path, recording=True) if item['id'].startswith(('match-','pick-')) or path.suffix.lower() in ('.ts','.flv')
                     else sequence.probe(path))
            if media['stamp'] != item['stamp'] or Path(media['path']) != path:
                raise ValueError('素材已变化，请刷新后重新选择')
            sequence.check_file(media)
        except OSError as exc:
            raise ValueError('无法读取素材，请检查原文件') from exc
        cache[key] = media
    media = cache[key]
    if media['kind'] != item['kind']:
        raise ValueError('素材类型已变化，请重新核对')
    a, z = item['a'], item['z']
    if item['clip']:
        if (media['kind'] != 'video' or
                any(type(t) not in (float, int) or not math.isfinite(t) for t in (a, z)) or
                a < 0 or z > media['duration'] + sequence.EPS or z - a < 1/30 - sequence.EPS):
            raise ValueError('片段超出原片范围或短于 1/30 秒，请重新选择')
    elif a != 0 or z is not None:
        raise ValueError('完整素材的区间无效，请重新选择')
    return media


def inspect(item):
    """Inspect a resolved entry without replacing its source-relative bounds."""
    media = _media(item, {})
    info = {k: media[k] for k in ('duration', 'width', 'height', 'rate', 'hasAudio') if k in media}
    return dict(item, **info)


def _snapshot(db, item, media):
    # A label edit must neither duplicate an import nor rewrite its original tags.
    a, z = (item['a'], item['z']) if item['clip'] else (media['a'], media['z'])
    key = [getattr(db, 'project_id', ''), item['id'], os.path.normcase(media['path']), media['stamp'], a, z]
    asset = dict(media, id='s' + catalog.revision(key)[:32], folder=sequence.LIBRARY_FOLDER,
                 name=item['name'], tags=list(item['tags']), a=a, z=z,
                 sharedId=item['id'], sharedRevision=item['revision'])
    if item.get('gameMode'):
        asset['gameMode'] = item['gameMode']
    if 'selection' in item:
        asset['selection'] = item['selection']
    if item['id'].startswith('match-') and 'job' in item:
        asset['job'] = item['job']
    return asset


def _authorize(db, agent, epoch):
    if db.stopping.is_set():
        raise ValueError('工程正在关闭，已取消导入')
    if agent and (db.permission_epoch != epoch or not db.pref('agents', False) or
                  not db.pref('shared', False) or not db.autopilot):
        raise ValueError('添加素材需要当前工程的素材库访问权限及全权剪辑权限')


def add(db, items, allowed=None, agent=False):
    """Validate and probe without blocking the editor, then commit one project batch."""
    selected = _selection(items)
    with db.guard:
        epoch = db.permission_epoch
        _authorize(db, agent, epoch)
        disk_guard.check(db.home)
    resolved = _resolve(db, selected, allowed)
    cache, batch = {}, []
    for item in resolved:
        with db.guard:
            _authorize(db, agent, epoch)
        batch.append(_snapshot(db, item, _media(item, cache)))

    with db.guard:
        _authorize(db, agent, epoch)
        with catalog.atomic(db):
            ids = [m['id'] for m in batch]
            sql = 'SELECT id,data FROM assets WHERE id IN (' + ','.join('?' for _ in ids) + ')'
            existing = {r['id']: json.loads(r['data']) for r in db.query(sql, *ids)}
            pending = [(m['id'], json.dumps(m, ensure_ascii=False, allow_nan=False))
                       for m in batch if m['id'] not in existing]
            disk_guard.check(db.home, sum(len(data.encode('utf8')) for _, data in pending))
            import managed_media
            for m in batch:
                if m.get('kind')=='video':managed_media.keep_original(m['path'])
            db.db.executemany('INSERT INTO assets(id,data) VALUES(?,?)', pending)
            # Both catalogue readers verify the file fingerprints as well as the
            # selected revisions. Any concurrent change rolls back all new rows.
            if _resolve(db, selected, allowed) != resolved:
                raise ValueError('素材已变化，请刷新后重新选择')
            assets = [sequence.public(existing.get(m['id'], m)) for m in batch]
            restored=sequence.restore_media(db,ids)
            _authorize(db, agent, epoch)
        if pending or restored:
            db.generation += 1
            db.mediaRevision += 1
        return dict(added=len(pending)+len(restored), skipped=len(items)-len(pending)-len(restored),
                    assets=assets, mediaRevision=db.mediaRevision)
