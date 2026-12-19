"""Keyframe-aligned MP4 archives. The source is opened read-only throughout."""
from array import array
from bisect import bisect_left, bisect_right
from hashlib import sha256
from math import isfinite
from pathlib import Path
from typing import NamedTuple

from refine import av, describe


class _Index(NamedTuple):
    stamp: tuple
    duration: float
    cuts: tuple
    sizes: tuple


def _stamp(path):
    s = path.stat()
    return (str(path.resolve()), s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns)


def _check(ok, reason='无法验证分片时间戳，请保留原录像'):
    if not ok:
        raise ValueError(reason)


def _cancel(stop):
    if stop():
        raise InterruptedError()


def _open(file):
    return av.open(file, options={'protocol_whitelist': 'pipe'})


def _video(c):
    _check(c.format.name.split(',')[0] in ('mov', 'matroska') and
           len(c.streams.video) == 1 and len(c.streams) == 1 + len(c.streams.audio),
           '仅支持单视频轨、无附加流的 MP4 或 MKV 录像')
    v = c.streams.video[0]
    _check(v.codec_context.name in ('h264', 'hevc') and v.time_base and
           all(s.codec_context.name == 'aac' and s.time_base for s in c.streams.audio),
           '无损分片仅支持 H.264 或 HEVC 画面及 AAC 音轨')
    return v


def index(path, duration, stop=lambda: False):
    """Read compressed packet headers once. Store only one entry per safe GOP."""
    path = Path(path)
    _cancel(stop)
    _check(isfinite(duration) and duration > 0)
    stamp = _stamp(path)
    cuts, sizes = [], []
    total = 0
    with path.open('rb') as src, _open(src) as c:
        v = _video(c)
        base, tb = v.start_time or 0, float(v.time_base)
        latest = end = -1
        for n, p in enumerate(c.demux()):
            if n % 512 == 0:
                _cancel(stop)
            if not p.size:
                continue
            _check(not p.is_corrupt and p.pts is not None, '原录像损坏或时间戳不完整')
            if p.stream == v:
                tick = p.pts - base
                # Stream-copied MP4 edits can start inside a GOP. Never expose
                # discarded pre-roll. Later independent GOPs remain usable.
                if tick < 0:
                    _check(p.is_discard and not cuts, '录像开头的时间戳异常，请保留原归档')
                    continue
                # A leading B picture after a random-access packet belongs
                # to the preceding display interval. Do not split there.
                if cuts and tick*tb < cuts[-1]:
                    cuts.pop()
                    sizes.pop()
                if p.is_keyframe and tick > latest:
                    cuts.append(tick*tb)
                    sizes.append(total if tick else 0)
                latest = max(latest, tick)
                end = max(end, tick + (p.duration or 0))
            total += p.size + (24 if p.stream == v else 12)
        _check(cuts and end > latest, '未找到可独立解码的完整关键帧区间')
        # An MKV container may finish with a partial AAC packet.
        length = end * tb
        _check(abs(length-duration) <= .05, '视频流时长与录像信息不一致，请重新分析')
        cuts.append(length)
        sizes.append(total)
    _cancel(stop)
    _check(stamp == _stamp(path), '建立索引期间原录像已改变')
    return _Index(stamp, duration, tuple(cuts), tuple(sizes))


_build_index = index


def plan(path, ranges, duration, stop=lambda: False, index=None):
    """Expand [start, end) to whole GOPs, then coalesce touching intervals."""
    _cancel(stop)
    if not ranges:
        return []
    table = index if index is not None else _build_index(path, duration, stop)
    _check(table.stamp == _stamp(Path(path)) and table.duration == duration,
           '原录像已变化，请重新估算')
    cuts, sizes = table.cuts, table.sizes
    spans = []
    for start, end in sorted(ranges):
        _cancel(stop)
        _check(0 <= start < end <= duration + 1e-6 and start < cuts[-1],
               '片段范围超出原录像')
        left = bisect_right(cuts, start+1e-9)-1
        _check(left >= 0, '所选区间早于首个可独立解码的关键帧，请调整保留范围')
        right = bisect_left(cuts, min(cuts[-1], end)-1e-9)
        _check(0 <= left < right < len(cuts))
        if spans and left <= spans[-1][1]:
            spans[-1][1] = max(right, spans[-1][1])
        else:
            spans.append([left, right])
    return [dict(a=cuts[i], z=cuts[j], bytes=sizes[j]-sizes[i]+4096) for i, j in spans]


def _signature(stream):
    codec = stream.codec_context
    if stream.type == 'video':
        return codec.name, codec.width, codec.height
    return codec.name, codec.sample_rate, codec.channels


class _Track:
    """Ordered payload digest plus presentation timestamps in microseconds."""
    def __init__(self, stream):
        self.signature = _signature(stream)
        self.digest = sha256()
        self.pts = array('q')

    def add(self, p):
        self.digest.update(p.size.to_bytes(8, 'big'))
        self.digest.update(p)
        self.pts.append(round(p.pts*float(p.time_base)*1e6))


def _packets(c, v, stop):
    # MKV may omit one or more initial decode timestamps for B frames.
    # Count the actual missing DTS values and extrapolate only this prefix
    # from the first known DTS. Preserve all presentation timestamps.
    pending = []
    known = False
    for n, p in enumerate(c.demux()):
        if n % 128 == 0:
            _cancel(stop)
        if not p.size:
            continue
        if p.stream == v:
            if p.dts is None:
                _check(not known and len(pending) < 16)
                pending.append(p)
                continue
            known = True
            if pending:
                rate = v.average_rate or v.guessed_rate
                _check(rate)
                for i, q in enumerate(pending):
                    q.dts = p.dts - round((len(pending)-i)/rate/v.time_base)
                    yield q
                pending.clear()
        yield p
    _check(not pending)


def _copy(c, out, a, z, stop, progress):
    v = _video(c)
    base, tb = v.start_time or 0, v.time_base
    start = base + round(a/tb)
    end = base + round(z/tb)
    _check(abs((start-base)*tb-a) < 1e-6 and abs((end-base)*tb-z) < 1e-6)
    streams = {}
    tracks = {}
    for stream in c.streams:
        dest = out.add_stream_from_template(stream)
        dest.metadata.update(stream.metadata)
        dest.disposition = stream.disposition
        streams[stream.index] = dest
        tracks[dest.index] = _Track(stream)
    out.start_encoding()
    if a > .5:
        c.seek(base + int((a-.5)/tb), stream=v, backward=True)
    started = False
    finished = set()
    last = -1
    for n, p in enumerate(_packets(c, v, stop)):
        src = p.stream
        _check(p.pts is not None and not p.is_corrupt)
        if src.index in finished:
            continue
        if src == v:
            if p.pts < start:
                _check(not started)
                continue
            if p.pts >= end:
                _check(p.is_keyframe and p.pts == end)
                finished.add(src.index)
            else:
                if not started:
                    _check(p.is_keyframe and p.pts == start)
                    started = True
                last = max(last, p.pts + (p.duration or 0))
                p.pts -= start
                p.dts -= start
                if n % 32 == 0:
                    progress(.6 * min(1, (last-start)/(end-start)))
        else:
            # Keep the overlapping AAC packet and one packet of pre-roll.
            # An MP4 edit list trims the leading negative timestamps.
            shift = round(start*tb/src.time_base)
            if p.pts < shift - 2*(p.duration or 0):
                continue
            audio_end = round(end*tb/src.time_base)
            if p.pts >= audio_end:
                finished.add(src.index)
            else:
                _check(p.dts is not None)
                # Trim only the final sample's MP4 duration. The complete
                # compressed AAC packet stays unchanged for decoding.
                if p.duration:
                    p.duration = min(p.duration, audio_end-p.pts)
                p.pts -= shift
                p.dts -= shift
        if len(finished) == len(streams):
            break
        if src.index in finished:
            continue
        p.stream = streams[src.index]
        tracks[p.stream.index].add(p)
        out.mux(p)
    _check(started and (last == end or tb.denominator == 1000 and abs(last-end) <= 1))
    return tracks


def _verify(output, expected, length, stop, progress):
    with output.open('rb') as file, _open(file) as c:
        v = _video(c)
        _check(len(c.streams) == len(expected) and v.start_time == 0 and
               c.duration and abs(c.duration/1e6-length) <= .0011)
        actual = {s.index: _Track(s) for s in c.streams}
        for s in c.streams:
            s.codec_context.thread_count = 5 if s == v else 1
            if s == v:
                s.codec_context.thread_type = 'AUTO'
            s.codec_context.options = {'err_detect': 'explode'}
        count = 0
        previous = -1
        for n, p in enumerate(c.demux()):
            if n % 64 == 0:
                _cancel(stop)
            if p.size:
                _check(p.pts is not None and p.dts is not None and not p.is_corrupt)
                actual[p.stream.index].add(p)
            for f in p.decode():
                if p.stream == v:
                    _check(f.pts is not None and f.pts > previous and
                           (count or f.key_frame and f.pts == 0))
                    previous = f.pts
                    count += 1
                    if count % 60 == 0:
                        progress(.6 + .4*min(1, float(f.pts*v.time_base)/length))
        _check(count == len(expected[v.index].pts))
        for i, track in actual.items():
            orig = expected[i]
            _check(track.signature == orig.signature and track.pts and
                   len(track.pts) == len(orig.pts) and
                   orig.digest.digest() == track.digest.digest(), '分片音视频数据校验失败')
            tol = 1 if i == v.index else 1001
            _check(all(abs(x-y) <= tol for x, y in zip(track.pts, orig.pts)))
    meta = describe(output)
    _check(abs(meta['duration']-length) <= .0011)
    return meta


def write(path, part, output, ff, stop=lambda: False, progress=lambda f: None):
    """Remux using bundled PyAV. Never replace a pre-existing destination."""
    path, output = Path(path), Path(output)
    _cancel(stop)
    a, z = part['a'], part['z']
    _check(0 <= a < z and isfinite(z))
    stamp = _stamp(path)
    target = output.open('xb')
    try:
        with target, path.open('rb') as src, _open(src) as c, av.open(
                target, 'w', format='mp4', options={'movie_timescale': '1000000'}) as out:
            tracks = _copy(c, out, a, z, stop, progress)
        _cancel(stop)
        progress(.6)
        meta = _verify(output, tracks, z-a, stop, progress)
        _cancel(stop)
        _check(stamp == _stamp(path), '写入分片期间原录像已变化')
        progress(1.)
        return meta
    except BaseException:
        output.unlink(missing_ok=True)
        raise
