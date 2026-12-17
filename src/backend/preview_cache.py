"""One preemptible, project-local worker for the 60 Hz fine preview."""
from bisect import bisect_right
from collections import OrderedDict, defaultdict
from contextlib import closing
import hashlib
import json
import math
import os
import sqlite3
import struct
import threading
import zlib

import disk_guard
import effects
import keyframes
import render_video
import sequence
from refine import cv2

FPS = 60
BLOCK = 30
DIVISORS = (1, 2, 4, 8)
LIMIT = 2 * 1024**3
SPACE_ERROR = '预览缓存空间不足，请缩小时间线可见范围或释放临时磁盘空间'
SKIP = ('nameMask', 'rife2x', *effects.AUDIO_IDS)
SCHEMA = ('CREATE TABLE frames(n INTEGER PRIMARY KEY, sig BLOB, size INTEGER, crc INTEGER, jpeg BLOB)',
          'CREATE INDEX ready ON frames(sig,size)')


def _hash(value):
    return hashlib.blake2b(json.dumps(value, sort_keys=True, separators=(',', ':')).encode(), digest_size=16).digest()


def _plan(project):
    """Sweep active layers once. A signature applies up to the next change.

    Absolute frame numbers are the other half of the cache key. A source's
    mapping, transforms and curves stay local to its visible interval. Audio
    mix changes, clip IDs and unrelated material never enter the signature.
    """
    assets = {m['id']: m for m in project['assets']}
    events = defaultdict(list)
    events[0] = []
    stamps = {}

    def add(a, b, item):
        if b <= a:
            return
        key = _hash(item)
        events[max(0, a)].append((key, 1))
        events[b].append((key, -1))

    def frame(t):
        return math.ceil((t - 1e-8)*FPS)

    for x in project['clips']:
        if x['track'] not in effects.VISUAL_TRACKS or x['track'] in project['muted']:
            continue
        m = assets[x['asset']]
        if m['id'] not in stamps:
            try:
                sequence.check_file(m)
                stamps[m['id']] = (m['kind'], m['stamp'], m['path'])
            except (ValueError, OSError):
                stamps[m['id']] = None
        t, span = x['at'], x['duration']
        a, b = frame(t), frame(t+span)
        item = {k: v for k, v in x.items() if k not in ('id', 'asset', 'transition', 'overlap',
                'edgeIn', 'edgeOut', 'keyframes', 'effects', *keyframes.SOUND)}
        item['effects'] = [fx for fx in x.get('effects', ()) if fx['id'] not in SKIP]
        curves = {}
        for name, points in x.get('keyframes', {}).items():
            if name in keyframes.SOUND or (name.startswith('fx.') and name.split('.')[1] in SKIP):
                continue
            if name in keyframes.TRIGGERS:
                # A hit is silent outside its release; the existence of a
                # trigger track also distinguishes armed from constant FX.
                curves[name] = []
                for point in points:
                    first = math.ceil((t + (point['t']-1e-12)*span)*FPS)
                    add(max(a, first), min(b, first+effects.TRIGGER_FRAMES+1),
                        (x['track'], t, span, name, point))
            elif len(points) > 1 and name not in ('speed', 'scale'):
                # Only adjacent points control an interpolated segment. Keep
                # speed and scale clip-wide: they affect source sampling and
                # the decoder's maximum-resolution choice respectively.
                curves[name] = []
                for i, point in enumerate(points):
                    prev = points[i-1] if i else None
                    lo = a if not prev else math.floor((t+prev['t']*span)*FPS)
                    hi = math.ceil((t+point['t']*span)*FPS)+1
                    add(max(lo, a), min(hi, b), (x['track'], t, span, name, prev, point))
                add(max(a, hi), b, (x['track'], t, span, name, points[-1]))
            else:
                curves[name] = points
        add(a, b, (stamps[m['id']], item, curves))
        for side in ('edgeIn', 'edgeOut'):
            edge = x.get(side)
            if edge and edge.get('enabled', True):
                lo = t if side == 'edgeIn' else t+span-edge['duration']
                add(math.ceil(lo*FPS-1e-8), math.ceil((lo+edge['duration'])*FPS-1e-8),
                    (x['track'], side, lo, edge))
        if x['track'] == 'V1' and x['transition'] != 'cut':
            width = x['overlap']
            if x['transition'] in effects.CENTERED:
                # Centered transitions modify the outgoing frames before t.
                add(math.floor((t-width/2)*FPS), math.ceil((t+width/2)*FPS), (t, width, x['transition']))
            else:
                add(a, frame(t+width), (t, width, x['transition']))
    active, signatures = {}, []
    changes = sorted(events)
    for index in changes:
        for key, delta in events[index]:
            active[key] = active.get(key, 0) + delta
            if not active[key]:
                del active[key]
        signatures.append(hashlib.blake2b(b''.join(k*active[k] for k in sorted(active)), digest_size=16).digest())
    return (lambda n: signatures[bisect_right(changes, n)-1]), None in stamps.values()


def _open_cache():
    # The empty filename gives this connection a private, delete-on-close
    # temporary file. Never write to the project or include cache in backups.
    conn = sqlite3.connect('', isolation_level=None, check_same_thread=False)
    try:
        conn.executescript('PRAGMA page_size=1024; PRAGMA journal_mode=MEMORY; PRAGMA synchronous=OFF;'
                           'PRAGMA cache_size=-8192; PRAGMA max_page_count=2097152;')
        for statement in SCHEMA:
            conn.execute(statement)
        return conn
    except BaseException:
        conn.close()
        raise


def _tempdir():
    # SQLite's Win32 VFS uses the OS temp path. Python's tempfile can choose
    # a different drive when TMP and TEMP are both configured.
    if os.name == 'nt':
        import ctypes
        buf = ctypes.create_unicode_buffer(32768)
        count = ctypes.WinDLL('kernel32').GetTempPathW(len(buf), buf)
        if not 0 < count < len(buf):
            raise disk_guard.DiskSpaceError('无法确定预览缓存目录，请检查系统临时目录设置。')
        return buf.value
    import tempfile
    return tempfile.gettempdir()


def _cost(size):
    # Include overflow pages, row headers and the covering index.
    return ((size+1019)//1020 + 2)*1024


def _divisor(value):
    if type(value) != int or value not in DIVISORS:
        raise ValueError('预览分辨率档位无效')
    return value


def _low_priority():
    if os.name == 'nt':
        import ctypes
        kernel = ctypes.WinDLL('kernel32')
        kernel.GetCurrentThread.restype = ctypes.c_void_p
        kernel.SetThreadPriority.argtypes = (ctypes.c_void_p, ctypes.c_int)
        kernel.SetThreadPriority(kernel.GetCurrentThread(), -1)  # THREAD_PRIORITY_BELOW_NORMAL


def _gaps(ready, start, end):
    for a, b in ready:
        if a >= end:
            break
        if a > start:
            yield start, a
        start = max(start, b)
    if start < end:
        yield start, end


def _empty(revision, divisor=2):
    return dict(revision=revision, divisor=divisor, running=False, auto=False, start=0, end=0, done=0, error='')


class PreviewCache:
    def __init__(self, db):
        self.db = db
        self.lock = threading.Condition()
        self.requests = threading.Lock()
        self.closed = False
        self.worker = self.pending = self.store = None
        self.stop = threading.Event()
        self.state = _empty('')
        self.blocks = OrderedDict()
        self.used = 0
        self.media = None
        self.missing = False
        self.expired = {}

    def _reset(self):
        if self.store is not None:
            self.store.close()
            self.store = None
        self.blocks.clear()
        self.expired.clear()
        self.used = 0
        self.signature = None
        self.media = None

    def _restore(self, project, media, divisor):
        self._cancel()
        self.state = _empty(project['revision'], divisor)
        # Each resolution occupies a distinct range of row IDs. The four
        # resolutions and obsolete edits all share a single eviction budget.
        self.offset = divisor << 32
        self.media = media
        self.blocks.clear()
        self.expired.clear()
        self.used = 0
        self.signature, self.missing = _plan(project)
        count = math.ceil(project['seconds'] * FPS - 1e-6)
        if self.store is None:
            return
        # The covering index is small even when the JPEGs occupy gigabytes.
        # Reclaim obsolete rows on demand, so undo can reuse untouched frames.
        for key, sig, size in self.store.execute('SELECT n,sig,size FROM frames INDEXED BY ready'):
            n = key - self.offset
            if type(size) != int or not 0 < size < 4*1024**2:
                raise ValueError('预览缓存索引损坏')
            self.used += _cost(size)
            if 0 <= n < count and sig == self.signature(n):
                self.blocks.setdefault(n//BLOCK*BLOCK, {})[n] = size
            else:
                self.expired[key] = _cost(size)

    def _ranges(self):
        result = []
        for key in sorted(self.blocks):
            block = self.blocks[key]
            if len(block) == BLOCK:
                spans = ((key, key + BLOCK),)
            else:
                spans = ((n, n+1) for n in sorted(block))
            for a, b in spans:
                if result and a == result[-1][1]:
                    result[-1][1] = b
                else:
                    result.append([a, b])
        return result

    def _status(self):
        return dict(self.state, ranges=self._ranges())

    def _cancel(self):
        self.stop.set()
        self.pending = None
        self.state['running'] = False

    def action(self, d):
        op, rev = d.get('action'), d.get('revision')
        divisor = _divisor(d.get('divisor', 2))
        if not isinstance(rev, str) or not rev:
            raise ValueError('缺少精剪版本')
        media = self.db.mediaRevision, getattr(self.db, 'sourceIssues', {})
        if op in ('status', 'cancel'):
            with self.lock:
                if op == 'cancel':
                    if rev != self.state['revision'] or divisor != self.state['divisor']:
                        return dict(_empty(rev, divisor), ranges=[])
                    self._cancel()
                    return self._status()
                if rev == self.state['revision'] and divisor == self.state['divisor'] and media == self.media:
                    return self._status()
        start, end, auto = d.get('start'), d.get('end'), d.get('auto')
        if op != 'status' and (op != 'start' or type(start) != int or type(end) != int
                               or type(auto) != bool or not 0 <= start < end <= 2**32):
            raise ValueError('预渲染帧范围无效')
        # Serialize snapshot publication without holding the project lock
        # through source fingerprint reads or a potentially large index scan.
        with self.requests:
            with self.db.guard:
                project = sequence.view(self.db, private=True)
            if project['revision'] != rev:
                if op == 'status':
                    return dict(_empty(rev, divisor), ranges=[])
                raise ValueError('精剪版本已变化，请重新读取时间线')
            if op == 'start':
                end = min(end, math.ceil(project['seconds'] * FPS - 1e-6))
                if start >= end:
                    raise ValueError('所选范围超出时间线')
            with self.lock:
                if self.closed:
                    raise ValueError('预览缓存已关闭')
                if (rev != self.state['revision'] or divisor != self.state['divisor']
                        or media != self.media
                        or (self.missing and op == 'start' and not self.state['running'])):
                    previous = self.state
                    try:
                        self._restore(project, media, divisor)
                        if self.missing and rev == previous['revision']:
                            self.state['error'] = previous['error']
                    except (OSError, sqlite3.Error, ValueError) as exc:
                        self._reset()
                        self.state['error'] = str(exc) if isinstance(exc, ValueError) else SPACE_ERROR
                        return self._status()
                if op == 'status':
                    return self._status()
                old = self.state
                if rev == old['revision'] and old['running']:
                    if ((auto and not old['auto']) or
                            (auto == old['auto'] and start == old['start'] and end == old['end'])):
                        return self._status()
                self._cancel()
                self.stop = threading.Event()
                gaps = list(_gaps(self._ranges(), start, end))
                self.state = dict(revision=rev, divisor=divisor, start=start, end=end, auto=auto, running=True,
                                  done=end-start-sum(b-a for a, b in gaps), error='')
                self.pending = project, self.state, self.stop, gaps
                if self.worker is None:
                    self.worker = threading.Thread(target=self._run, name='Fine preview', daemon=True)
                    self.worker.start()
                self.lock.notify()
                return self._status()

    def _save(self, n, jpeg, state):
        key = self.offset + n
        cost = _cost(len(jpeg))
        if self.store is None:
            self.store = _open_cache()
        while self.used + cost - self.expired.get(key, 0) > LIMIT:
            if self.expired:
                victim = next(iter(self.expired))
                self.store.execute('DELETE FROM frames WHERE n=?', (victim,))
                self.used -= self.expired.pop(victim)
                continue
            # Never evict frames needed for the current window, including
            # already cached runs skipped by the decoder.
            victim = next((k for k in self.blocks if k+BLOCK <= state['start'] or k >= state['end']), None)
            if victim is None:
                raise ValueError(SPACE_ERROR)
            self.store.executemany('DELETE FROM frames WHERE n=?',
                                   ((self.offset+i,) for i in self.blocks[victim]))
            self.used -= sum(map(_cost, self.blocks.pop(victim).values()))
        self.store.execute('INSERT OR REPLACE INTO frames VALUES(?,?,?,?,?)',
                           (key, self.signature(n), len(jpeg), zlib.crc32(jpeg), jpeg))
        self.blocks.setdefault(n//BLOCK*BLOCK, {})[n] = len(jpeg)
        self.used += cost - self.expired.pop(key, 0)
        state['done'] += 1

    def block(self, revision, block, divisor=2):
        _divisor(divisor)
        if type(block) != int or not 0 <= block < 2**32 or block % BLOCK:
            raise ValueError('预览帧块需按 30 帧对齐')
        with self.lock:
            if revision != self.state['revision'] or divisor != self.state['divisor'] or block not in self.blocks:
                return b''
            self.blocks.move_to_end(block)
            try:
                rows = self.store.execute('SELECT n-?,crc,jpeg FROM frames WHERE n>=? AND n<? ORDER BY n',
                                          (self.offset, self.offset+block, self.offset+block+BLOCK))
                ready = self.blocks[block]
                valid = {n: data for n, crc, data in rows if n in ready and isinstance(data, bytes)
                         and len(data) == ready[n] and zlib.crc32(data) == crc}
                for n in ready.keys()-valid.keys():
                    # Flag the slot for replacement, keeping reads free of
                    # writes even if the temp volume is already below reserve.
                    self.expired[self.offset+n] = _cost(ready.pop(n))
                if not ready:
                    del self.blocks[block]
                return b''.join(struct.pack('<II', n, len(jpeg)) + jpeg for n, jpeg in valid.items())
            except sqlite3.Error:
                self._cancel()
                self._reset()
                self.state.update(done=0, error=SPACE_ERROR)
                return b''

    def _render(self, project, state, stop, gaps):
        start, end = state['start'], state['end']
        size = (1920//state['divisor'], 1080//state['divisor'])
        if gaps:
            temp = _tempdir()
            disk_guard.check(temp)
        assets = {m['id']: m for m in project['assets']}
        checked = set()
        for x in project['clips']:
            if stop.is_set():
                return
            if (x['track'] not in effects.VISUAL_TRACKS or x['track'] in project['muted']
                    or x['at'] > (end-1)/FPS + 1e-8 or x['at'] + x['duration'] <= start/FPS + 1e-8):
                continue
            if x['asset'] not in checked:
                try:
                    sequence.check_file(assets[x['asset']])
                except ValueError as exc:
                    with self.lock:
                        if not stop.is_set():
                            self.media = None
                            state.update(error=str(exc), running=False)
                    raise
                checked.add(x['asset'])
            # mode='off' alone still honors a clip's explicit name mask.
            x['effects'] = [fx for fx in x.get('effects', ()) if fx['id'] not in ('nameMask', 'rife2x')]
        for a, b in gaps:
            with closing(render_video.pictures(project, assets, size, FPS, b, 'off', stop, still_index=a)) as stream:
                for n in range(a, b):
                    rgb = next(stream)
                    ok, buf = cv2.imencode('.jpg', cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR),
                                           [cv2.IMWRITE_JPEG_QUALITY, 86])
                    if not ok:
                        raise ValueError('无法编码预览画面')
                    jpeg = buf.tobytes()
                    # Check before both allocation and eviction. Existing
                    # blocks remain playable when a running job hits the limit.
                    disk_guard.check(temp, _cost(len(jpeg)) + 16384)
                    with self.lock:
                        if stop.is_set():
                            return
                        self._save(n, jpeg, state)

    def _run(self):
        _low_priority()
        while True:
            with self.lock:
                self.lock.wait_for(lambda: self.closed or self.pending)
                if self.closed:
                    return
                project, state, stop, gaps = self.pending
                self.pending = None
            error = ''
            try:
                self._render(project, state, stop, gaps)
            except InterruptedError:
                pass
            except (sqlite3.Error, MemoryError):
                error = SPACE_ERROR
            except Exception as exc:
                error = str(exc)[:240] or '预渲染失败，请检查素材'
            finally:
                del project
                with self.lock:
                    if not stop.is_set():
                        state.update(running=False, error=error)

    def close(self):
        with self.lock:
            self.closed = True
            self._cancel()
            self.lock.notify()
        if self.worker is not None:
            self.worker.join()
        with self.lock:
            self._reset()
