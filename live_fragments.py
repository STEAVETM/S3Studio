"""Incremental, read-only OBS fragmented MP4 index for Media Source Extensions.

Keep a compact list of completed fragment boundaries, not media payloads. OBS
normally writes absolute tfhd offsets and several AAC tracks. MSE receives a
relative moof plus a single unmodified byte range for AVC and the primary AAC.
"""
import base64
import bisect
from collections import OrderedDict, namedtuple
import hashlib
import math
import os
from pathlib import Path
import struct
import threading
import uuid


_MAX_BOX = 1024 * 1024
_MAX_SEGMENTS = 32768
_MAX_JOBS = 3
_Entry = namedtuple('_Entry', 'seq offset moof mdat size start end keyOffset keySize')
_indices = OrderedDict()
_gate = threading.Lock()
_decode_slot = threading.BoundedSemaphore(1)
_tiles = OrderedDict()


class _Unsupported(ValueError):
    pass


def _require(ok):
    if not ok:
        raise _Unsupported('录屏的分片结构不支持连续追加，请使用原片播放')


def _word(n):
    return struct.pack('>I', n)


def _u32(b, offset=0):
    return struct.unpack_from('>I', b, offset)[0]


def _box(kind, body):
    return _word(8 + len(body)) + kind + body


def _b64(b):
    return base64.b64encode(b).decode('ascii')


def _children(b):
    i = 0
    while i < len(b):
        n = _u32(b, i)
        _require(8 <= n <= len(b) - i)
        yield b[i+4:i+8], b[i+8:i+n]
        i += n


def _one(b, kind, optional=False):
    result = None
    for k, data in _children(b):
        if k == kind:
            _require(result is None)
            result = data
    _require(optional or result is not None)
    return result


def _read(f, offset, length):
    f.seek(offset)
    data = f.read(length)
    if len(data) != length:
        raise OSError('录制文件刚被截短')
    return data


def _header(f, offset, size):
    """Read only box headers until the writer has finished the advertised size."""
    if size - offset < 8:
        return None
    n, tag = struct.unpack('>I4s', _read(f, offset, 8))
    length = 8
    if n == 1:
        if size - offset < 16:
            return None
        n = struct.unpack('>Q', _read(f, offset+8, 8))[0]
        length = 16
    if not n or n > size - offset:
        return None
    _require(n >= length)
    return tag, n, length


def _descriptor(data, offset, expected):
    _require(data[offset] == expected)
    n = 0
    for i in range(offset+1, offset+5):
        n = (n << 7) | (data[i] & 127)
        if not data[i] & 128:
            _require(i + 1 + n <= len(data))
            return data[i+1:i+1+n]
    raise _Unsupported('无法识别音频编码描述')


def _track(data):
    tk = _one(data, b'tkhd')
    ident = _u32(tk, 20 if tk[0] else 12)
    mdia = _one(data, b'mdia')
    md = _one(mdia, b'mdhd')
    scale = _u32(md, 20 if md[0] else 12)
    handler = _one(mdia, b'hdlr')[8:12]
    _require(ident and scale and handler in (b'vide', b'soun'))
    stbl = _one(_one(mdia, b'minf'), b'stbl')
    desc = _one(stbl, b'stsd')
    _require(_u32(desc, 4) == 1 and _u32(_one(stbl, b'stsz'), 8) == 0)
    name = _one(_one(data, b'udta', True) or b'', b'name', True) or b''
    info = dict(id=ident, kind='video' if handler == b'vide' else 'audio',
                enabled=bool(_u32(tk) & 1), timescale=scale,
                name=name[:128].decode('utf8', 'replace').rstrip('\0'))
    tag, entry = next(_children(desc[8:]))
    if handler == b'vide':
        _require(tag in (b'avc1', b'avc3'))
        cfg = _one(entry[78:], b'avcC')
        _require(len(cfg) >= 4 and cfg[0] == 1)
        w, h = struct.unpack_from('>HH', entry, 24)
        info.update(codec=tag.decode() + '.' + cfg[1:4].hex().upper(), width=w, height=h)
    else:
        _require(tag == b'mp4a')
        es = _descriptor(_one(entry[28:], b'esds'), 4, 3)
        _require(not es[2] & 0xe0)
        dec = _descriptor(es, 3, 4)
        _require(dec[0] == 0x40 and _descriptor(dec, 13, 5)[0] >> 3 == 2)
        info.update(codec='mp4a.40.2', channels=struct.unpack_from('>H', entry, 16)[0],
                    rate=_u32(entry, 24) >> 16)
    edit = _one(data, b'edts', True)
    shift = 0
    if edit:
        elst = _one(edit, b'elst')
        _require(_u32(elst, 4) == 1 and elst[0] in (0, 1))
        shift = struct.unpack_from('>q', elst, 16)[0] if elst[0] else struct.unpack_from('>i', elst, 12)[0]
        _require(0 <= shift < scale and _u32(elst, len(elst)-4) == 65536)
    return info, shift, cfg if handler == b'vide' else None


def _initialization(brand, moov):
    tracks, raw, shifts, defaults = [], {}, {}, {}
    mvex = _one(moov, b'mvex')
    for tag, data in _children(moov):
        if tag != b'trak':
            continue
        info, shift, cfg = _track(data)
        if cfg is not None:
            video_config = cfg
        ident = info['id']
        _require(ident not in raw and len(tracks) < 9)
        raw[ident], shifts[ident] = data, shift
        tracks.append(info)
    video = [t for t in tracks if t['kind'] == 'video']
    audio = [t for t in tracks if t['kind'] == 'audio']
    _require(len(video) == 1)
    audio.sort(key=lambda t: not t['enabled'])
    chosen = video + audio[:1]
    selected = {t['id'] for t in chosen}
    for info in tracks:
        info['selected'] = info['id'] in selected
    trex = []
    for tag, data in _children(mvex):
        if tag == b'trex' and _u32(data, 4) in selected:
            ident = _u32(data, 4)
            _require(ident not in defaults)
            defaults[ident] = struct.unpack_from('>III', data, 12)
            trex.append(_box(tag, data))
    _require(defaults.keys() == selected)
    body = _box(b'mvhd', _one(moov, b'mvhd'))
    body += b''.join(_box(b'trak', raw[t['id']]) for t in chosen)
    body += _box(b'mvex', b''.join(trex))
    return tracks, chosen, shifts, defaults, video_config, _b64(brand + _box(b'moov', body))


def _run(traf, pos, lo, hi, defaults, shift, video):
    """Validate a single unencrypted run and preserve its decode/CTS tables."""
    _require(all(k in (b'tfhd', b'tfdt', b'trun') for k, _ in _children(traf)))
    hdr = _one(traf, b'tfhd')
    flags = _u32(hdr)
    _require(not flags & ~0x2003b)
    base = pos
    cursor = 8
    if flags & 1:
        base = struct.unpack_from('>Q', hdr, cursor)[0]
        cursor += 8
    relative = _word((flags & ~1) | 0x20000) + hdr[4:8] + hdr[cursor:]
    if flags & 2:
        _require(_u32(hdr, cursor) == 1)
        cursor += 4
    values = list(defaults)
    for j, mask in enumerate((8, 16, 32)):
        if flags & mask:
            values[j] = _u32(hdr, cursor)
            cursor += 4
    _require(cursor == len(hdr))
    duration, size, default_flags = values
    dt = _one(traf, b'tfdt')
    _require(dt[0] in (0, 1) and len(dt) == 8 + dt[0] * 4)
    decode = int.from_bytes(dt[4:], 'big')
    run = _one(traf, b'trun')
    flags, count, delta = struct.unpack_from('>IIi', run)
    _require(not flags & ~0x1000f05 and flags & 1 and 0 < count <= 100000)
    start = base + delta
    first = _u32(run, 12) if flags & 4 else default_flags
    cursor = 16 if flags & 4 else 12
    has_duration, has_size = bool(flags & 256), bool(flags & 512)
    has_flags, has_cts = bool(flags & 1024), bool(flags & 2048)
    index = int(has_duration) + int(has_size)
    first_size = _u32(run, cursor + int(has_duration)*4) if has_size else size
    if has_flags:
        _require(not flags & 4)
        first = _u32(run, cursor + index * 4)
    if video:
        _require(not first & 0x10000 and (first >> 24) & 3 != 1)
    columns = index + int(has_flags) + int(has_cts)
    _require(len(run) == cursor + count * 4 * columns)
    _require((duration or has_duration) and (size or has_size))
    pts, end, total = decode - shift, decode + count * duration - shift, count * size
    if has_cts or has_duration or has_size:
        fmt = '>' + 'I' * (columns - int(has_cts))
        if has_cts:
            fmt += 'i' if run[0] else 'I'
        pts, end, total = None, None, 0
        for row in struct.iter_unpack(fmt, memoryview(run)[cursor:]):
            step = row[0] if has_duration else duration
            length = row[int(has_duration)] if has_size else size
            _require(step and length)
            t = decode - shift + (row[-1] if has_cts else 0)
            if pts is None or t < pts:
                pts = t
            if end is None or t + step > end:
                end = t + step
            decode += step
            total += length
    _require(lo <= start < start + total <= hi)
    def build(offset):
        body = _box(b'tfhd', relative) + _box(b'tfdt', dt)
        body += _box(b'trun', run[:8] + _word(offset) + run[12:])
        return _box(b'traf', body)
    return start, start + total, pts, end, build, first_size


class _Index:
    def __init__(self):
        self.lock = threading.Lock()
        self.reset()

    def reset(self):
        self.epoch = uuid.uuid4().hex
        self.identity = self.stamp = self.error = self.anchor = None
        self.init = self.prefix = None
        self.hybrid = False
        self.limit = self.offset = self.size = 0
        self.complete = False
        self.entries = []
        self.recent = OrderedDict()

    def fragment(self, buf, pos, moof, mdat, size):
        mfhd = _one(buf, b'mfhd')
        seq = _u32(mfhd, 4)
        _require(seq > 0)
        selected = {}
        for k, data in _children(buf):
            if k == b'traf':
                ident = _u32(_one(data, b'tfhd'), 4)
                if ident in self.defaults:
                    _require(ident not in selected)
                    selected[ident] = data
        runs = []
        for track in self.chosen:
            ident = track['id']
            runs.append(_run(selected[ident], pos, pos+moof+mdat, pos+size,
                             self.defaults[ident], self.shifts[ident], track['kind'] == 'video'))
        scale = self.chosen[0]['timescale']
        start, end = runs[0][2] / scale, runs[0][3] / scale
        _require(0 <= start < end)
        entry = _Entry(seq, pos, moof, mdat, size, start, end, runs[0][0], runs[0][5])
        data_start = min(r[0] for r in runs)
        data_end = max(r[1] for r in runs)
        _require(data_end - data_start < 256 * 1024**2)
        def build():
            common = _box(b'mfhd', mfhd)
            delta = 16 + len(common) + sum(len(r[4](0)) for r in runs)
            head = _box(b'moof', common + b''.join(r[4](delta+r[0]-data_start) for r in runs))
            head += _word(8 + data_end - data_start) + b'mdat'
            return dict(seq=seq, offset=pos, size=size, start=start, end=end,
                        moofSize=moof, mdatOffset=pos+moof, mdatSize=size-moof,
                        header=_b64(head), dataOffset=data_start, dataSize=data_end-data_start)
        return entry, build

    def remember(self, seq, item):
        self.recent[seq] = item
        while len(self.recent) > 8 or sum(len(x['header']) for x in self.recent.values()) > 2*_MAX_BOX:
            self.recent.popitem(last=False)

    def get(self, f, entry):
        if entry.seq not in self.recent:
            buf = _read(f, entry.offset+8, entry.moof-8)
            current, build = self.fragment(buf, entry.offset, entry.moof, entry.mdat, entry.size)
            if current != entry:
                raise OSError('录像分片已被替换')
            self.remember(entry.seq, build())
        self.recent.move_to_end(entry.seq)
        return self.recent[entry.seq].copy()

    def scan(self, f, size):
        if not self.init:
            head = _header(f, 0, size)
            if head is None:
                return
            kind, brand_size, _ = head
            _require(kind == b'ftyp' and brand_size <= 4096)
            brand = _read(f, 0, brand_size)
            self.hybrid = b'obs1' in brand
            header = _header(f, brand_size, size)
            if header is None:
                return
            pos = brand_size
            if self.hybrid and header[0] == b'mdat':
                self.complete = True
                raise _Unsupported('OBS 混合 MP4 已完成封装，请切换到原片')
            if header[0] == b'free':
                pos += header[1]
                header = _header(f, pos, size)
                if header is None:
                    return
            kind, n, length = header
            _require(kind == b'moov' and n <= _MAX_BOX)
            moov = _read(f, pos+length, n-length)
            self.tracks, self.chosen, self.shifts, self.defaults, self.config, header = _initialization(brand, moov)
            self.prefix = _read(f, 0, brand_size + 8)
            self.offset = pos + n
            self.init = dict(offset=0, size=self.offset, header=header)
        while self.offset < size:
            pos = self.offset
            head = _header(f, pos, size)
            if head is None:
                return
            kind, n, length = head
            if kind == b'mfra':
                self.complete = True
                self.offset += n
                return
            if kind in (b'free', b'styp', b'sidx', b'prft'):
                self.offset += n
                continue
            _require(kind == b'moof' and length == 8 and n <= _MAX_BOX)
            media = _header(f, pos+n, size)
            if media is None:
                return
            kind, m, length = media
            _require(kind == b'mdat' and m > length)
            buf = _read(f, pos+8, n-8)
            entry, build = self.fragment(buf, pos, n, length, n+m)
            if self.entries:
                last = self.entries[-1]
                _require(entry.seq > last.seq and abs(entry.start - last.end) <= .002)
            self.entries.append(entry)
            if len(self.entries) > _MAX_SEGMENTS:
                del self.entries[:max(1, _MAX_SEGMENTS//8)]
            self.anchor = hashlib.blake2s(buf).digest()
            self.offset = self.limit = pos + n + m
            # Usually one new fragment per live poll. Skip constructing the
            # remapped headers for older history on an initial long-file scan.
            if size - self.offset < 1024*1024:
                self.remember(entry.seq, build())

    def update(self, f):
        stat = os.fstat(f.fileno())
        identity = (stat.st_dev, stat.st_ino)
        size, stamp = stat.st_size, stat.st_mtime_ns
        if self.identity is not None:
            if identity != self.identity or size < self.size:
                self.reset()
            elif self.prefix and self.hybrid and _read(f, 0, len(self.prefix)) != self.prefix:
                self.reset()
            elif (self.size, self.stamp) == (size, stamp):
                return
            elif self.entries:
                last = self.entries[-1]
                buf = _read(f, last.offset+8, last.moof-8)
                if hashlib.blake2s(buf).digest() != self.anchor:
                    self.reset()
            elif self.error:
                self.reset()
        self.identity, self.size, self.stamp = identity, size, stamp
        if not self.complete and not self.error:
            try:
                self.scan(f, size)
            except (_Unsupported, IndexError, KeyError, StopIteration, struct.error, OverflowError) as exc:
                self.error = str(exc) if isinstance(exc, _Unsupported) else '无法解析录屏分片'

    def result(self, f, time, after, limit):
        items = self.entries
        data = dict(supported=bool(self.init) and not self.error, epoch=self.epoch,
                    first=items[0].seq if items else 0, last=items[-1].seq if items else 0,
                    duration=items[-1].end if items else 0, complete=self.complete, limit=self.limit)
        if self.error or not self.init:
            return dict(data, pending=not self.error, reason=self.error or '等待录屏初始化')
        if not limit:
            return data
        if after is not None:
            index = bisect.bisect_right(items, after, key=lambda x: x.seq)
            if items and after < items[0].seq - 1:
                data['expired'] = True
        elif time is not None:
            index = max(0, bisect.bisect_right(items, time, key=lambda x: x.start) - min(2, limit))
            if items and items[0].seq > 1 and time < items[0].start:
                data['expired'] = True
        else:
            index = max(0, len(items) - limit)
        codecs = [t['codec'] for t in self.chosen]
        mime = 'video/mp4; codecs="' + ', '.join(codecs) + '"'
        return dict(data, mime=mime, codecs=codecs, tracks=[t.copy() for t in self.tracks],
                    init=self.init.copy(), segments=[self.get(f, s) for s in items[index:index+limit]])


def _index_for(job, path):
    key = (job, os.path.normcase(os.path.abspath(path)))
    with _gate:
        if key not in _indices:
            _indices[key] = _Index()
        index = _indices[key]
        _indices.move_to_end(key)
        while len(_indices) > _MAX_JOBS:
            _indices.popitem(last=False)
        return index


def query(job, path, time=None, after=None, limit=4):
    """Index only the supplied trusted job path. A zero limit is a cheap poll.

    after is exclusive. A time query includes one leading keyframe fragment
    when space permits. A query with neither starts at the live tail.
    """
    if type(limit) is not int or not 0 <= limit <= 8:
        raise ValueError('分片数量应为 0 至 8')
    if time is not None and (type(time) not in (int, float) or not math.isfinite(time) or time < 0):
        raise ValueError('无效的回看时间')
    if after is not None and (type(after) is not int or after < 0):
        raise ValueError('无效的分片序号')
    path = Path(path)
    if path.suffix.lower() not in ('.mp4', '.mov', '.m4v', '.bin'):
        return dict(supported=False, pending=False, reason='不是 MP4 录屏')
    index = _index_for(job, path)
    with index.lock:
        try:
            with path.open('rb', buffering=0) as f:
                index.update(f)
                return index.result(f, time, after, limit)
        except (OSError, _Unsupported, struct.error, KeyError, IndexError):
            index.reset()
            return dict(supported=False, pending=True, reason='录屏暂时不可读', epoch=index.epoch)


def _nearest(items, t):
    i = bisect.bisect_left(items, t, key=lambda x: x.start)
    if i == len(items) or i and t-items[i-1].start <= items[i].start-t:
        return items[i-1]
    return items[i]


def thumbnails(job, path, a, z, count, stale):
    """Decode one validated IDR sample per distinct tile, never a growing tail."""
    if (type(count) is not int or not 4 <= count <= 36 or not 0 <= a < z or
            not math.isfinite(z)):
        raise ValueError('预览范围超出录像')
    if stale():
        return None
    from refine import av, cv2, np
    path = Path(path)
    index = _index_for(job, path)
    while not _decode_slot.acquire(timeout=.05):
        if stale():
            return None
    try:
        with path.open('rb', buffering=0) as f:
            with index.lock:
                index.update(f)
                if index.error or not index.entries or a >= index.entries[-1].end:
                    return None
                step = (min(z, index.entries[-1].end) - a) / count
                items = [_nearest(index.entries, a + (i+.5)*step) for i in range(count)]
                epoch, config = index.epoch, index.config
                video = index.chosen[0]
                if not 0 < video['width'] * video['height'] <= 4096**2:
                    return None
            # Hold neither the index lock nor a shared decoder during playback.
            # The semaphore protects a 192-tile (~5 MiB) LRU across all jobs.
            tiles = []
            decoder = None
            for item in items:
                if stale() or epoch != index.epoch:
                    return None
                key = epoch, item.seq
                if key not in _tiles:
                    if not 0 < item.keySize <= 8*1024**2:
                        return None
                    if decoder is None:
                        decoder = av.CodecContext.create('h264', 'r')
                        decoder.extradata = config
                        decoder.thread_count = 2
                        decoder.thread_type = 'SLICE'
                        decoder.options = {'skip_loop_filter':'all'}
                    else:
                        decoder.flush_buffers()
                    packet = av.Packet(_read(f, item.keyOffset, item.keySize))
                    frames = decoder.decode(packet) or decoder.decode(None)
                    if not frames:
                        return None
                    tile = frames[0].reformat(width=128, height=72, format='bgr24',
                                              interpolation='FAST_BILINEAR')
                    _tiles[key] = tile.to_ndarray().copy()
                    if len(_tiles) > 192:
                        _tiles.popitem(last=False)
                _tiles.move_to_end(key)
                tiles.append(_tiles[key])
            if stale() or epoch != index.epoch:
                return None
            ok, data = cv2.imencode('.jpg', np.hstack(tiles), [cv2.IMWRITE_JPEG_QUALITY, 82])
            return data.tobytes() if ok else None
    except (OSError, av.error.FFmpegError):
        return None
    finally:
        _decode_slot.release()
