"""Streaming stereo mix. All edit points share one 48 kHz sample clock."""
from collections import deque
from contextlib import closing
from fractions import Fraction
from itertools import chain, repeat
import math

import effects
import keyframes
from refine import av, np

RATE = 48000
BASE = Fraction(1, RATE)
BLOCK = 4096
PREROLL = round(.34 * RATE)
LOOKAHEAD = round(.005 * RATE)
RELEASE = .080


def audio_frame(data, pts):
    f = av.AudioFrame.from_ndarray(np.ascontiguousarray(data), format='fltp', layout='stereo')
    f.sample_rate = RATE
    f.time_base = BASE
    f.pts = pts
    return f


def _silence(size):
    while size > 0:
        n = min(size, BLOCK)
        yield np.zeros((2, n), np.float32)
        size -= n


def _source(asset, start, length, cancel):
    # Pass only the already-open, read-only file to the demuxer. A nested
    # playlist must not cause additional local or network inputs to be opened.
    with open(asset['path'], 'rb') as file, av.open(file, options={'protocol_whitelist': 'pipe'}) as c:
        if not c.streams.audio:
            raise ValueError('素材的第一路声音已丢失 · ' + asset['name'])
        stream = c.streams.audio[0]
        stream.cctx.thread_count = 1
        origin = c.streams.video[0] if asset['kind'] == 'video' else stream
        # Keep A/V start offsets. Audio-only files start at the first playable
        # sample, which can be nonzero for MP3 and AAC encoder priming.
        base = (origin.start_time or 0) * origin.time_base
        begin = round((base + start) * RATE)
        # Decode a few extra packets to prime AAC overlap before anchoring
        # the sample clock. Seeking straight to the in-point changes the
        # first decoded samples, especially on short cuts.
        jitter = stream.cctx.name == 'aac' and asset['kind']=='video'
        lead = .46 if jitter else .35
        if start > lead:
            c.seek(int((base + start - lead) / stream.time_base), stream=stream, backward=True)
        resampler = av.AudioResampler(format='fltp', layout='stereo', rate=RATE)

        def converted():
            for packet in c.demux(stream):
                if cancel.is_set():
                    raise InterruptedError()
                for frame in packet.decode():
                    yield from resampler.resample(frame)
            yield from resampler.resample(None)

        # Matroska commonly uses a 1 ms time base even for 48 kHz audio.
        # Keep contiguous frames contiguous across that rounding jitter.
        tolerance = max(1, round(float(stream.time_base) * RATE))
        # Switch AAC PTS regularly alternate between ~960 and ~1440 samples
        # for 1024-sample frames. Keep the PCM clock within that jitter band.
        # Compare against accumulated sample time, not the last packet, so
        # actual gaps and accumulated drift still resynchronize.
        if jitter:
            # The initial packet at PTS zero can be followed by a partial
            # packet of extra padding. Do not insert that padding twice.
            tolerance = max(tolerance, round((.024 if start <= PREROLL/RATE else .012) * RATE))
        anchor = -min(PREROLL,round(start*RATE))
        cursor = 0
        expected = None
        for frame in converted():
            pos = expected if expected is not None else 0
            if frame.pts is not None:
                actual = round(frame.pts * frame.time_base * RATE) - begin
                if jitter and expected is None and actual+frame.samples <= anchor:
                    continue
                if jitter and expected is None and anchor == -PREROLL and anchor < actual <= anchor+tolerance:
                    actual=anchor
                if expected is None or abs(actual - expected) > tolerance:
                    pos = actual
            expected = pos + frame.samples
            if pos > cursor:
                yield from _silence(min(pos, length) - cursor)
                cursor = min(pos, length)
            if cursor == length:
                return
            if expected <= cursor:
                continue
            n = min(length, expected) - cursor
            yield frame.to_ndarray()[:, cursor - pos:cursor - pos + n]
            cursor += n
            if cursor == length:
                return
        yield from _silence(length - cursor)


def _tempo(samples, speed):
    if speed == 1:
        yield from samples
        return
    # FFmpeg atempo changes duration while preserving pitch. Flush with
    # silence rather than ever feeding the filter audio past the source out.
    graph = av.filter.Graph()
    graph.threads = 1
    source = graph.add_abuffer(sample_rate=RATE, format='fltp', layout='stereo', time_base=BASE)
    graph.link_nodes(source, graph.add('atempo', str(speed)),
                     graph.add('aformat', 'sample_fmts=fltp'), graph.add('abuffersink'))
    graph.configure()
    pts = 0
    for data in samples:
        graph.push(audio_frame(data, pts))
        pts += data.shape[1]
        while True:
            try:
                yield graph.pull().to_ndarray()
            except av.error.BlockingIOError:
                break
    graph.push(audio_frame(np.zeros((2, BLOCK), np.float32), pts))
    graph.push(None)
    while True:
        try:
            yield graph.pull().to_ndarray()
        except (av.error.BlockingIOError, av.error.EOFError):
            return


def _ramp(samples, clip, length, source_size, cancel):
    """Follow the same integrated playback clock as video, with changing pitch.

    A windowed sinc interpolator narrows its passband when speeding up. Each
    output block carries just its filter overlap and the unconsumed packet.
    """
    radius = 12
    taps = np.arange(1-radius, radius+1, dtype=np.int64)
    data = np.empty((2, 0), np.float32)
    base = 0
    for begin in range(0, length, BLOCK):
        if cancel.is_set():
            raise InterruptedError()
        u = np.arange(begin, min(length, begin+BLOCK), dtype=np.float64) / (RATE * clip['duration'])
        pos = np.clip(keyframes.source_offset(clip, u) * RATE, 0, source_size-1)
        centre = pos.astype(np.int64)
        lo = max(0, centre[0]+1-radius)
        hi = min(source_size, centre[-1]+radius+1)
        available = base + data.shape[1]
        pieces = [data[:, lo-base:]]
        while available < hi:
            chunk = next(samples, None)
            if chunk is None:
                chunk = np.zeros((2, hi-available), np.float32)
            pieces.append(chunk)
            available += chunk.shape[1]
        base = lo
        data = np.concatenate(pieces, axis=1) if len(pieces) > 1 else pieces[0]
        # Repeat the endpoint samples at both boundaries. The filter can
        # neither bring in a preceding clip nor read past this clip's out.
        index = np.clip(centre[:, None] + taps, 0, source_size-1) - base
        delta = ((pos-centre)[:, None] - taps).astype(np.float32)
        rate = keyframes.value(clip, 'speed', u, clip['speed'])
        width = np.maximum(rate, 1).astype(np.float32)[:, None]
        weights = np.sinc(delta / width) * np.sinc(delta / radius)
        weights /= weights.sum(axis=1, keepdims=True)
        yield np.einsum('cnk,nk->cn', data[:, index], weights)


def _audible(clip):
    points = clip.get('keyframes', {}).get('gain')
    return any(p['value'] > -60 for p in points) if points else clip['gain'] > -60


def _parameters(clip, fx, u):
    value = effects.strength(fx)
    if u is None:
        return fx['enabled'], value
    prefix = 'fx.' + fx['id'] + '.'
    return (keyframes.value(clip, prefix+'enabled', u, fx['enabled']),
            keyframes.value(clip, prefix+'value', u, value))


class _Biquad:
    """Two-pole Butterworth, direct form I. Retain input and output history
    across blocks, frequency changes and bypass, independently per channel.
    """
    def __init__(self, highpass):
        self.highpass = highpass
        self.state = (0.,)*8

    def apply(self, data, enabled, hz):
        angle = (math.tau / RATE) * hz
        cosine = np.cos(angle)
        inv = 1 / (1 + np.sin(angle) / math.sqrt(2))
        b0 = .5 * (1 + cosine if self.highpass else 1 - cosine) * inv
        # -a1 and -a2, normalised by a0. Q=1/sqrt(2) or -3.0103 dB.
        feedback = 2 * cosine * inv
        second = 1 - 2 * inv
        if np.isscalar(hz):
            coefficients = repeat((float(b0), float(feedback), float(second)), data.shape[1])
        else:
            coefficients = zip(b0.tolist(), feedback.tolist(), second.tolist())
        sign = -2 if self.highpass else 2
        xl1, xl2, xr1, xr2, yl1, yl2, yr1, yr2 = self.state
        left, right = data.tolist()
        for i, (b, f, g) in enumerate(coefficients):
            x, y = left[i], right[i]
            left[i] = b*(x + sign*xl1 + xl2) + f*yl1 + g*yl2
            right[i] = b*(y + sign*xr1 + xr2) + f*yr1 + g*yr2
            xl2, xl1, xr2, xr1 = xl1, x, xr1, y
            yl2, yl1, yr2, yr1 = yl1, left[i], yr1, right[i]
        self.state = xl1, xl2, xr1, xr2, yl1, yl2, yr1, yr2
        filtered = np.asarray((left, right), np.float32)
        if np.isscalar(enabled):
            return filtered if enabled else data
        return np.where(enabled, filtered, data)


def _stereo(data, enabled, width):
    if np.isscalar(width) and width == 100:
        return data
    mid = (data[0]+data[1]) * .5
    side = (data[0]-data[1]) * np.float32(width * .005)
    result = np.array([mid+side, mid-side], np.float32)
    if np.isscalar(enabled):
        return result if enabled else data
    return np.where(enabled, result, data)


class _PeakGain:
    """Stereo-linked peak control. Smooth over the lookahead window, so every
    contribution to the attack includes the actual peak when it arrives.
    """
    def __init__(self):
        self.past = None
        self.last = 0.

    def apply(self, reduction):
        future = np.lib.stride_tricks.sliding_window_view(reduction, LOOKAHEAD).max(axis=1)
        if self.past is None:
            self.past = np.maximum.accumulate(reduction[:LOOKAHEAD-1])
        both = np.concatenate((self.past, future))
        self.past = both[-(LOOKAHEAD-1):].copy()
        sums = np.cumsum(np.r_[0., both])
        attack = (sums[LOOKAHEAD:] - sums[:-LOOKAHEAD]) / LOOKAHEAD
        # Vectorised equivalent of max(attack[i], previous * exp(-dt/tau)).
        decay = np.exp(-np.arange(1, len(attack)+1)/(RATE*RELEASE))
        curve = decay * np.maximum.accumulate(np.maximum(self.last, attack / decay))
        self.last = curve[-1]
        return np.clip(1 - np.maximum(curve, reduction[:len(curve)]), 0, 1).astype(np.float32)


def _limited(blocks, fx, clip=None):
    """Peek ahead without adding silent samples or shifting a clip or the mix."""
    gain = _PeakGain()
    queued = deque()
    pending = np.empty(0, np.float64)
    cursor = 0
    for data in chain(blocks, (None,)):
        if data is None:
            pending = np.pad(pending, (0, LOOKAHEAD-1))
        else:
            n = data.shape[1]
            if not n:
                continue
            if clip is None:
                enabled, db = True, fx['value']
            else:
                u = np.arange(cursor, cursor+n, dtype=np.float64)/(RATE*clip['duration'])
                enabled, db = _parameters(clip, fx, u)
            cursor += n
            peak = np.maximum(abs(data[0]), abs(data[1])).astype(np.float64)
            ceiling = 10 ** (db/20)
            reduction = 1 - ceiling / np.maximum(peak, ceiling)
            pending = np.concatenate((pending, np.where(enabled, reduction, 0.)))
            queued.append((data, enabled))
        while queued and queued[0][0].shape[1]+LOOKAHEAD-1 <= len(pending):
            block, active = queued.popleft()
            count = block.shape[1]
            scale = gain.apply(pending[:count+LOOKAHEAD-1])
            pending = pending[count:]
            yield block * np.where(active, scale, np.float32(1.))


def _reverse_source(asset, stop, length, cancel):
    end = round(stop * RATE)
    while length:
        n = min(length, 8 * RATE)
        with closing(_source(asset, (end-n)/RATE, n, cancel)) as pieces:
            data = np.concatenate(list(pieces), axis=1)
        for i in range(0, n, BLOCK):
            if cancel.is_set():raise InterruptedError()
            yield np.ascontiguousarray(data[:, max(0,n-i-BLOCK):n-i][:, ::-1])
        end -= n
        length -= n


class _Voice:
    def __init__(self, clip, asset, seconds, outgoing, cancel):
        self.clip = clip
        self.tracks = clip.get('keyframes', {})
        self.automated = any(k in self.tracks for k in ('gain', 'fadeIn', 'fadeOut'))
        self.begin = round(clip['at'] * RATE)
        self.end = round(min(seconds, clip['at'] + clip['duration']) * RATE)
        self.gain = 10 ** (clip['gain'] / 20)
        self.fades = (clip['fadeIn'], clip['fadeOut'],
                      effects.overlap(clip) if clip['track'] == 'V1' else 0, outgoing)
        limit = round(clip['z'] * RATE) - round(clip['a'] * RATE)
        length = self.end - self.begin
        if 'speed' in self.tracks:
            u = length / (RATE * clip['duration'])
            source_size = min(limit, max(1, round(keyframes.source_offset(clip, u) * RATE)))
        else:
            source_size = min(limit, round(length * clip['speed']))
        self.source = (_reverse_source(asset,clip['z'],source_size,cancel) if clip.get('reverse')
                       else _source(asset, clip['a'], source_size, cancel))
        if 'speed' in self.tracks:
            self.data = _ramp(self.source, clip, length, source_size, cancel)
        else:
            self.data = _tempo(self.source, clip['speed'])
        self.fx = {f['id']: f for f in clip.get('effects', ()) if f['id'] in effects.AUDIO_IDS
                   and (f['enabled'] or 'fx.'+f['id']+'.enabled' in self.tracks)}
        if 'vocalRemoval' in self.fx:
            self.data = self._without_speech(self.data, self.fx['vocalRemoval'])
        self.output = self._processed() if self.fx else self.data
        if 'limiter' in self.fx:
            self.output = _limited(self.output, self.fx['limiter'], clip)
        self.pending = np.empty((2, 0), np.float32)

    def close(self):
        try:
            if self.output is not self.data:
                self.output.close()
            self.data.close()
        finally:
            self.source.close()

    def _without_speech(self, source, fx):
        from voice_remove import estimates
        position = 0
        with closing(source), closing(estimates(source)) as stream:
            for dry, speech in stream:
                n = dry.shape[1]
                u = (position + np.arange(n, dtype=np.float64)) / (RATE * self.clip['duration'])
                enabled, strength = _parameters(self.clip, fx, u)
                wet = np.asarray(np.where(enabled, strength*.01, 0), dtype=np.float32)
                yield dry - speech*wet
                position += n

    def _envelope(self, left, right):
        # The last audible sample is determined by V1, even when an A2
        # music clip continues far beyond the end of the movie.
        envelope = self.gain
        if self.automated or any(self.fades):
            times = np.arange(left, right, dtype=np.float64)
            fades = self.fades
            if self.automated:
                u = (times - self.begin) / (RATE * self.clip['duration'])
                if 'gain' in self.tracks:
                    db = keyframes.value(self.clip, 'gain', u, self.clip['gain'])
                    envelope = np.where(db <= -60, 0., 10 ** (db / 20))
                fades = (keyframes.value(self.clip, 'fadeIn', u, fades[0]),
                         keyframes.value(self.clip, 'fadeOut', u, fades[1]), *fades[2:])
            for i, duration in enumerate(fades):
                if np.isscalar(duration):
                    if duration <= 0:
                        continue
                    dist = self.end - times if i % 2 else times - self.begin
                    envelope *= np.clip(dist / (RATE * duration), 0, 1)
                else:
                    dist = self.end - times if i % 2 else times - self.begin
                    ratio = np.divide(dist, RATE * duration, out=np.ones_like(times), where=duration > 0)
                    envelope *= np.minimum(ratio, 1)
            envelope = np.float32(envelope)
        return envelope

    def _processed(self):
        filters = [(name, _Biquad(name == 'highPass')) for name in ('highPass', 'lowPass')
                   if name in self.fx]
        cursor = self.begin
        # Keep ringing and the limiter tail within this voice, including when
        # atempo or an incomplete audio stream produces a short last packet.
        for raw in chain(self.data, _silence(self.end-self.begin)):
            for start in range(0, raw.shape[1], BLOCK):
                n = min(BLOCK, raw.shape[1]-start, self.end-cursor)
                if n <= 0:
                    return
                data = raw[:, start:start+n]
                u = (np.arange(n, dtype=np.float64) + (cursor-self.begin))/(RATE*self.clip['duration'])
                for name, section in filters:
                    data = section.apply(data, *_parameters(self.clip, self.fx[name], u))
                if 'stereoWidth' in self.fx:
                    data = _stereo(data, *_parameters(self.clip, self.fx['stereoWidth'], u))
                yield data * self._envelope(cursor, cursor+n)
                cursor += n
                if cursor >= self.end:
                    return

    def add(self, mix, start):
        left = max(start, self.begin)
        right = min(start + mix.shape[1], self.end)
        if left >= right:
            return
        envelope = 1 if self.fx else self._envelope(left, right)
        cursor = left
        while cursor < right:
            if not self.pending.shape[1]:
                self.pending = next(self.output, None)
                if self.pending is None:
                    self.pending = np.zeros((2, right - cursor), np.float32)
            n = min(right - cursor, self.pending.shape[1])
            gain = envelope if np.isscalar(envelope) else envelope[cursor - left:cursor - left + n]
            mix[:, cursor - start:cursor - start + n] += self.pending[:, :n] * gain
            self.pending = self.pending[:, n:]
            cursor += n


def _mix(project, assets, block_size, frame_count, cancel):
    lanes = project['clips']
    main = [x for x in lanes if x['track'] == 'V1']
    outgoing = {a['id']: effects.overlap(b) for a, b in zip(main, main[1:])}
    queue = sorted(
        (x for x in lanes if x['at'] < project['seconds'] and _audible(x)
         and ('A1' if x['track'] == 'V1' else x['track']) not in project['muted']
         and assets[x['asset']]['hasAudio']),
        key=lambda x: x['at'], reverse=True)
    active = []
    try:
        for start in range(0, block_size * frame_count, block_size):
            if cancel.is_set():
                raise InterruptedError()
            end = start + block_size
            while queue and round(queue[-1]['at'] * RATE) < end:
                x = queue.pop()
                active.append(_Voice(x, assets[x['asset']], project['seconds'],
                                     outgoing.get(x['id'], 0), cancel))
            mix = np.zeros((2, block_size), np.float32)
            for voice in active:
                voice.add(mix, start)
                if voice.end <= end:
                    voice.close()
            active = [v for v in active if v.end > end]
            yield mix
    finally:
        for voice in active:
            voice.close()


def mix_blocks(project, assets, block_size, frame_count, cancel):
    """Limit the actual stereo sum, then yield one block per video frame."""
    master = project.get('masterLimiter')
    with closing(_mix(project, assets, block_size, frame_count, cancel)) as blocks:
        output = _limited(blocks, master) if master and master['enabled'] else blocks
        for mix in output:
            if cancel.is_set():
                raise InterruptedError()
            np.clip(mix, -1, 1, out=mix)
            yield mix
