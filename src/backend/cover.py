"""Project-local cover document. Delivery reads only the committed PNG.

The existing preferences key/value table is part of the project SQLite backup.
Keep binary data in separate BLOB rows, out of timeline/catalog revisions and
ordinary reads of the design. Only the desktop file chooser grants new paths.
"""
import base64
import hashlib
import io
import json
from pathlib import Path
import disk_guard
import re
import struct
import threading
import uuid

import captions
import catalog
import project
import stock_media
from refine import av, cv2, np

SIZE = (1920, 1080)
MAX_FILE = 64 * 1024**2
MAX_PNG = 10 * 1024**2
DATA_URL = 'data:image/png;base64,'
FONTS = ('Microsoft YaHei', 'SimHei', 'SimSun', 'KaiTi', 'DengXian', 'Arial', 'Impact', 'Georgia', 'Consolas',
         *captions.FONTS)
FORMATS = {'.jpg': 'jpeg', '.jpeg': 'jpeg', '.png': 'png', '.webp': 'webp', '.bmp': 'bmp'}
_decode_lock = threading.Lock()


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _read(db, key):
    rows = db.query('SELECT value FROM preferences WHERE key=?', key)
    return rows[0]['value'] if rows else None


def _write(db, key, value):
    db.write('INSERT OR REPLACE INTO preferences VALUES(?,?)', key, value, progress_only=True)


def _drafts(db):
    # Connection-local only. Cancelled imports and captures must never enter a
    # project backup. Callers hold db.guard and commit only referenced rows.
    db.db.execute('CREATE TEMP TABLE IF NOT EXISTS cover_drafts(id TEXT PRIMARY KEY, value)')


def _stage(db, items):
    items = list(items)
    disk_guard.check(db.home, sum(len(raw) for _, raw in items))
    with catalog.atomic(db):
        _drafts(db)
        db.db.executemany('INSERT INTO temp.cover_drafts VALUES(?,?)', items)


def _head(db):
    return db.pref('cover', dict(revision=getattr(db, 'project_id', '0'), design=None, hashes={}))


def _check_revision(db, d):
    head = _head(db)
    if d.get('revision') != head['revision']:
        raise ValueError('封面已变化，请重新打开封面编辑器')
    return head


def _decode(raw, flags=cv2.IMREAD_UNCHANGED):
    try:
        result = cv2.imdecode(np.frombuffer(raw, np.uint8), flags)
    except cv2.error:
        result = None
    if result is None:
        raise ValueError('无法解码封面图片')
    return result


def _canvas(raw, capture=False):
    if (not isinstance(raw, bytes) or not 45 <= len(raw) <= MAX_PNG
            or not raw.startswith(b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR')
            or not raw.endswith(b'\0\0\0\0IEND\xae\x42\x60\x82')):
        raise ValueError('封面必须是完整的 PNG 图片（最大 10 MB）')
    w, h = struct.unpack_from('>II', raw, 16)
    if not (0 < w <= 4096 and 0 < h <= 4096 and w*h <= 4096*2160):
        raise ValueError('截取画面尺寸过大或无效')
    if not capture and (w, h) != SIZE:
        raise ValueError('封面尺寸应为 1920 × 1080')
    pixels = _decode(raw)
    if pixels.dtype != np.uint8 or pixels.shape[:2] != (h, w):
        raise ValueError('封面像素格式无效')
    if not capture and pixels.ndim == 3 and pixels.shape[2] == 4 and pixels[:, :, 3].min() != 255:
        raise ValueError('请将封面合成到不透明背景')
    return pixels


def _input_png(d, capture=False):
    url = d.get('png')
    if not isinstance(url, str) or not url.startswith(DATA_URL) or len(url) > 4*((MAX_PNG+2)//3)+len(DATA_URL):
        raise ValueError('请提供 10 MB 以内的封面 PNG')
    try:
        raw = base64.b64decode(url[len(DATA_URL):], validate=True)
    except ValueError:
        raise ValueError('封面 PNG 编码无效') from None
    _canvas(raw, capture)
    return raw


def pixels(raw, size):
    data = _canvas(raw)
    if size != SIZE:
        data = cv2.resize(data, size, interpolation=cv2.INTER_AREA)
    return cv2.cvtColor(data, cv2.COLOR_GRAY2RGB if data.ndim == 2 else cv2.COLOR_BGR2RGB)


def _file(path):
    if path.suffix.lower() not in FORMATS or not path.is_file() or not stock_media.regular(path):
        raise ValueError('请选择本地 PNG、JPEG、WebP 或 BMP 图片')
    with path.open('rb') as stream:
        raw = stream.read(MAX_FILE+1)
    if not 0 < len(raw) <= MAX_FILE:
        raise ValueError('单张图片不能超过 64 MB 或为空')
    return raw


def _external(raw, path):
    # Bound the dimensions before a full decode. Serialize large imports to
    # avoid holding dozens of decoded camera originals on concurrent GETs.
    with _decode_lock:
        fmt = FORMATS[path.suffix.lower()] + '_pipe'
        try:
            with av.open(io.BytesIO(raw), format=fmt, options={'protocol_whitelist': 'pipe',
                         'max_pixels': '50000000'}) as src:
                video = src.streams.video[0].cctx
                if not 0 < video.width * video.height <= 50000000:
                    raise ValueError('图片尺寸无效或超过 5000 万像素')
            # JPEG needs EXIF orientation. Other formats may carry transparency.
            data = _decode(raw, cv2.IMREAD_COLOR if fmt == 'jpeg_pipe' else cv2.IMREAD_UNCHANGED)
            h, w = data.shape[:2]
            scale = 4096 / max(w, h)
            if scale < 1:
                data = cv2.resize(data, (max(1, round(w*scale)), max(1, round(h*scale))),
                                  interpolation=cv2.INTER_AREA)
            ok, buf = cv2.imencode('.png', data)
            if ok:
                return buf.tobytes()
        except (cv2.error, av.error.FFmpegError, IndexError):
            pass
        raise ValueError('图片格式无效或无法解码')


def _source(db, ident):
    if not isinstance(ident, str) or len(ident) > 2048:
        raise ValueError('封面图片标识无效')
    try:
        if ident.startswith(('app/', 'user/')):
            path = stock_media.resolve(ident)
            return _file(path), path
        if re.fullmatch(r'[0-9a-f]{32}', ident):
            with db.guard:
                _drafts(db)
                row = db.db.execute('SELECT value FROM temp.cover_drafts WHERE id=?', (ident,)).fetchone()
                value = row[0] if row else _read(db, 'cover.asset.' + ident)
            if isinstance(value, bytes):
                return value, None
            if value:
                item = json.loads(value)
                path = project._local(item['path'])
                raw = _file(path)
                if _sha(raw) == item['sha']:
                    return raw, path
    except OSError:
        pass
    raise ValueError('封面图片缺失或已更改，请恢复原图或重新添加')


def image(db, ident):
    raw, path = _source(db, ident)
    if path is None:
        _canvas(raw, capture=True)
        return raw, 'image/png'
    png = _external(raw, path)
    if ident.startswith(('app/', 'user/')):
        with db.guard:
            if not hasattr(db, 'cover_stock'):
                db.cover_stock = {}
            db.cover_stock[ident] = _sha(raw)
    return png, 'image/png'


def _import(db, paths):
    if len(paths) > 60:
        raise ValueError('每次最多导入 60 张图片')
    items = []
    records = {}
    for selected in paths:
        path = project._local(Path(selected))
        raw = _file(path)
        _external(raw, path)
        ident = uuid.uuid4().hex
        records[ident] = json.dumps(dict(path=str(path), sha=_sha(raw)))
        items.append(dict(id=ident, name=path.name))
    _stage(db, records.items())
    return dict(items=items)


def _validate(design):
    def string(x, maximum, minimum=1):
        return isinstance(x, str) and minimum <= len(x) <= maximum and '\0' not in x

    def color(x):
        return isinstance(x, str) and re.fullmatch('#[0-9a-fA-F]{6}', x)

    def number(x, lo, hi):
        return type(x) in (int, float) and lo <= x <= hi

    if (not isinstance(design, dict) or type(design.get('version')) != int or design['version'] != 1
            or not color(design.get('background')) or not isinstance(design.get('layers'), list)
            or not 1 <= len(design['layers']) <= 60
            or len(json.dumps(design, ensure_ascii=False, allow_nan=False).encode()) > 512*1024):
        raise ValueError('封面格式无效，请保留 1 至 60 个图层')
    ids = set()
    sources = set()
    visible = False
    for layer in design['layers']:
        if not isinstance(layer, dict):
            raise ValueError('封面图层格式无效')
        get = layer.get
        if (get('unavailable') or not string(get('id'), 128) or get('id') in ids or not string(get('name'), 512)
                or not all(number(get(k), -100000, 100000) for k in ('x', 'y'))
                or not all(number(get(k), 0, 100000) and get(k) > 0 for k in ('width', 'height'))
                or not number(get('rotation'), -36000, 36000) or not number(get('opacity'), 0, 1)
                or type(get('hidden')) != bool):
            raise ValueError('封面图层属性无效')
        ids.add(get('id'))
        if get('type') == 'image':
            if (not string(get('source'), 2048) or type(get('chroma')) != bool
                    or not color(get('keyColor')) or not number(get('tolerance'), 0, 100)):
                raise ValueError('封面图片图层属性无效')
            sources.add(get('source'))
        elif get('type') == 'text':
            if (not string(get('text'), 500, 0) or get('font') not in FONTS
                    or not number(get('fontSize'), 1, 2048)
                    or any(type(get(k)) != bool for k in ('bold', 'italic', 'shadow'))
                    or not color(get('color')) or not color(get('strokeColor'))
                    or not number(get('strokeWidth'), 0, 40) or get('align') not in ('left', 'center', 'right')):
                raise ValueError('封面文字图层属性无效')
        else:
            raise ValueError('未知的封面图层类型')
        if not get('hidden') and get('opacity') and (get('type') == 'image' or get('text').strip()):
            visible = True
    if not visible:
        raise ValueError('封面需保留至少一个可见图层')
    return sorted(sources)


def _view(db, head):
    missing = []
    for ident, digest in head['hashes'].items():
        try:
            raw, _ = _source(db, ident)
            if _sha(raw) == digest:
                continue
        except ValueError:
            pass
        missing.append(ident)
    return dict(revision=head['revision'], design=head['design'], missing=missing, confirmed=bool(head['design']))


def action(db, d, choose):
    op = d.get('action')
    if op == 'status':
        head = _head(db)
        return dict(confirmed=bool(head['design']), revision=head['revision'])
    if op == 'get':
        return _view(db, _head(db))
    if op == 'import':
        return _import(db, list(choose() or ()))
    if op == 'capture':
        raw = _input_png(d, capture=True)
        ident = uuid.uuid4().hex
        _stage(db, [(ident, raw)])
        return dict(items=[dict(id=ident, name='截取画面')])
    if op not in ('confirm', 'clear'):
        raise ValueError('未知封面操作')
    with db.guard:
        old = _check_revision(db, d)
        _drafts(db)
        drafts = {row['id'] for row in db.query('SELECT id FROM temp.cover_drafts')}
        seen = getattr(db, 'cover_stock', {}).copy()
    head = dict(revision=uuid.uuid4().hex, design=None, hashes={})
    if op == 'confirm':
        sources = _validate(d.get('design'))
        png = _input_png(d)
        disk_guard.check(db.home, len(png))
        for ident in sources:
            raw, path = _source(db, ident)
            digest = _sha(raw)
            expected = seen.get(ident, old['hashes'].get(ident))
            if expected and digest != expected:
                raise ValueError('封面图片已更改，请重新添加素材')
            if not expected and ident.startswith(('app/', 'user/')):
                _external(raw, path)
            head['hashes'][ident] = digest
        head.update(design=d['design'], sha=_sha(png))
    # Decoding happens outside the project lock. A concurrent commit invalidates
    # this request; no partial update or orphan cleanup can change that commit.
    with catalog.atomic(db):
        _check_revision(db, d)
        _write(db, 'cover', json.dumps(head, ensure_ascii=False))
        if op == 'confirm':
            _write(db, 'cover.png', png)
        else:
            db.write("DELETE FROM preferences WHERE key='cover.png'", progress_only=True)
        for ident in drafts.intersection(head['hashes']):
            db.write('INSERT INTO preferences SELECT ?, value FROM temp.cover_drafts WHERE id=?',
                     'cover.asset.' + ident, ident, progress_only=True)
        for ident in old['hashes'].keys() - head['hashes'].keys():
            db.write('DELETE FROM preferences WHERE key=?', 'cover.asset.' + ident, progress_only=True)
        db.db.executemany('DELETE FROM temp.cover_drafts WHERE id=?', ((ident,) for ident in drafts))
    return _view(db, head)


def snapshot(db):
    """Bind metadata and bytes under the same lock without opening any sources."""
    with db.guard:
        head = _head(db)
        if not head['design']:
            return None, None
        raw = _read(db, 'cover.png')
        if not isinstance(raw, bytes) or _sha(raw) != head['sha']:
            raise ValueError('已确认的封面损坏，请恢复备份或重新确认')
        return dict(revision=head['revision'], sha=head['sha'], file='封面.png'), raw


def preview(db):
    _, raw = snapshot(db)
    if raw is None:
        raise ValueError('尚未确认封面')
    return raw
