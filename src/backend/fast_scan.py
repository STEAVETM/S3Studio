"""One bounded offline decoder shared by the marker engine and native PTS calibration."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import math
import os
import queue
import subprocess
import sys
import threading

import analysis_devices
from refine import av, cv2, np, ROOT, _hud, detect, Recovery

BATCH = 6


def eligible(meta):
    return (meta.get('width'), meta.get('height')) in ((1920, 1080), (1280, 720)) and (
        meta.get('codec') in ('h264', 'hevc') and meta.get('duration', 0) >= 2)


def _decoder(adapter):
    if adapter is None:
        return 'cpu', {}
    from av.codec.hwaccel import HWAccel
    ordinal = analysis_devices.cuda_ordinal(adapter)
    backend, index = ('cuda', ordinal) if ordinal is not None else ('d3d11va', adapter.index)
    return backend, dict(hwaccel=HWAccel(backend, device=str(index), allow_software_fallback=False))


def _decode(path, duration, adapter, report, native, sample, stop):
    backend, opts = _decoder(adapter)
    with av.open(str(path), **opts) as container:
        video = container.streams.video[0]
        codec = video.codec_context
        if adapter is None:
            codec.thread_count = min(6, os.cpu_count() or 2)
            codec.thread_type = 'AUTO'
        start, tb = video.start_time or 0, float(video.time_base)
        tick, last, previous = 0, -1, None
        for frame in container.decode(video):
            if stop():
                raise InterruptedError()
            if frame.pts is None:
                continue
            t = (frame.pts - start) * tb
            if t < -.00001:
                continue
            if previous is None:
                if adapter is not None and not codec.is_hwaccel:
                    raise RuntimeError('硬件解码不可用')
                report['decoder'] = backend
            if (t < last or t - max(last, 0) > 1 or t > duration + 1.5
                    or frame.interlaced_frame or frame.format.name not in ('yuv420p', 'nv12')
                    or frame.rotation):
                raise ValueError('需使用常规分析处理此视频的时间戳、像素格式或方向')
            # FFmpeg fps=10 selects the last source PTS rounded to this tick.
            while t >= (tick + .5) / 10 - .00001:
                sample(previous if previous is not None else frame)
                tick += 1
            previous, last = frame, t
            # Retaining a view would keep the entire source frame alive.
            native((t, frame.pts, _hud(frame).copy()))
        if previous is None or last < duration - .25:
            raise ValueError('视频解码提前结束')
        if (tick + .5) / 10 <= duration + .00001:
            sample(previous)


class _Crops:
    """Keep offsets, chroma rounding and scaling identical to camera.ts."""
    def __init__(self, frame):
        graph = self.graph = av.filter.Graph()
        graph.threads = 1
        self.source = graph.add_buffer(template=frame)
        scale = graph.add('scale', '1920:1080')
        self.source.link_to(scale)
        split = graph.add('split', '6')
        scale.link_to(split)
        stack = graph.add('vstack', 'inputs=6')
        for index, chain in enumerate((
            ['scale=512:288:flags=area'], ['crop=170:70:878:34'],
            ['crop=599:278:686:790'], ['crop=1120:120:400:0', 'scale=560:60'],
            ['scale=480:270'], ['crop=460:330:1460:0'],
        )):
            prev = split
            for n, desc in enumerate(chain + ['pad=600:ih:0:0:black', 'format=bgr24']):
                node = graph.add(*desc.split('=', 1))
                prev.link_to(node, index if not n else 0, 0)
                prev = node
            prev.link_to(stack, 0, index)
        self.output = graph.add('buffersink')
        stack.link_to(self.output)
        graph.configure()

    def get(self, frame):
        self.source.push(frame)
        return self.output.pull().to_ndarray()


def _tiles(stream):
    local = threading.local()

    def crop(frame):
        if frame.format.name == 'nv12':
            if not hasattr(local, 'fmt'):
                local.fmt = av.video.reformatter.VideoReformatter()
            frame = local.fmt.reformat(frame, format='yuv420p', threads=1)
        if not hasattr(local, 'graph'):
            local.graph = _Crops(frame)
        return local.graph.get(frame)

    with ThreadPoolExecutor(2) as pool:
        futures = deque()
        for frame in stream:
            futures.append(pool.submit(crop, frame))
            if len(futures) >= 6:
                yield futures.popleft().result()
        for future in futures:
            yield future.result()


def _session(engine, adapter):
    folder = str(ROOT / 'inference')
    if folder not in sys.path:
        sys.path.insert(0, folder)
    import onnxruntime as ort
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 2
    opts.inter_op_num_threads = 1
    opts.enable_mem_pattern = False
    opts.add_session_config_entry('session.intra_op.allow_spinning', '0')
    opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    opts.add_free_dimension_override_by_name('batch', BATCH)
    providers = ['CPUExecutionProvider']
    if adapter is not None:
        providers.insert(0, ('DmlExecutionProvider', {'device_id': str(adapter.index)}))
    model = ort.InferenceSession(str(engine / 'detect/models/context_mnv3s_512.onnx'),
                                 opts, providers=providers)
    if adapter is not None and model.get_providers()[0] != 'DmlExecutionProvider':
        raise RuntimeError('所选设备无法初始化 DirectML')
    model.disable_fallback()
    return model


def _pack(stream, engine, adapter):
    model = _session(engine, adapter)
    name = model.get_inputs()[0].name
    blob = np.empty((BATCH, 3, 288, 512), np.float32)
    lut = np.array([[(v / 255 - m) / s for v in range(256)]
                    for m, s in zip((.485, .456, .406), (.229, .224, .225))], np.float32)
    pending = []

    def run():
        blob[len(pending):].fill(0)
        logits, offsets = model.run(None, {name: blob})
        for i, tile in enumerate(pending):
            ismap = int(logits[i].argmax() == 1)
            header = logits[i].tobytes() + offsets[i].tobytes() + bytes((ismap,))
            if len(header) != 33 or tile.shape != (1296, 600, 3):
                raise RuntimeError('分析模型与标记引擎不匹配')
            yield header, np.ascontiguousarray(tile[288:len(tile) if ismap else 696])
        pending.clear()

    for tile in stream:
        for c in range(3):
            cv2.LUT(tile[:288, :512, 2-c], lut[c], dst=blob[len(pending), c])
        pending.append(tile)
        if len(pending) == BATCH:
            yield from run()
    if pending:
        yield from run()


@contextmanager
def _pipe():
    if os.name == 'nt':
        import _winapi
        import msvcrt
        read, write = _winapi.CreatePipe(None, 1 << 20)
        r = msvcrt.open_osfhandle(read, os.O_RDONLY | os.O_BINARY)
        w = msvcrt.open_osfhandle(write, os.O_WRONLY | os.O_BINARY)
    else:
        r, w = os.pipe()
    with os.fdopen(r, 'rb') as reader, os.fdopen(w, 'wb', buffering=0) as writer:
        yield reader, writer


def run(path, duration, adapter, engine, command, env, stop, attach, progress, reap, *, soft=False):
    """Do not expose partial detections to the database if any stage fails."""
    env = dict(env, S3SI_PACKED_DML='1' if adapter else '0',
               S3SI_PACKED_DEVICE=str(adapter.index if adapter else 0))
    args = [*command, '@packed', '0', str(duration), '10']
    failed = threading.Event()
    errors, peaks, events, hints, maps = [], [], [], [], []
    recovery = Recovery()
    report = dict(provider='DirectML' if adapter else 'CPU',
                  device=adapter.name if adapter else 'CPU')
    native, model, tiles, packets = (queue.Queue(n) for n in (64, 8, 8, 8))

    def put(q, value):
        while not failed.is_set() and not stop():
            try:
                q.put(value, timeout=.1)
                return
            except queue.Full:
                pass
        raise InterruptedError()

    def drain(q):
        while not failed.is_set() and not stop():
            try:
                item = q.get(timeout=.1)
            except queue.Empty:
                continue
            if item is None:
                return
            yield item
        raise InterruptedError()

    def relay(iterator, dest):
        for item in iterator:
            put(dest, item)
        put(dest, None)

    def decode():
        _decode(path, duration, None if soft else adapter, report, lambda v: put(native, v),
                lambda v: put(model, v), lambda: failed.is_set() or stop())
        put(native, None)
        put(model, None)

    def track():
        peaks.extend(detect(drain(native), stop, recovery=recovery))

    def send():
        with writer:
            for header, pixels in drain(packets):
                if writer.write(header) != len(header) or writer.write(pixels) != pixels.nbytes:
                    raise BrokenPipeError('帧传输不完整')

    def receive():
        now, opened = -1, None
        for line in proc.stdout:
            if stop():
                raise InterruptedError()
            if not line.startswith(b'{'):
                continue
            row = json.loads(line)
            if row.get('done') is True:
                if now <= 0 or now + 1.5 < duration:
                    raise RuntimeError('标记引擎提前结束')
                return
            t = row['t']
            if not math.isfinite(t) or t < now:
                raise ValueError('标记时间异常')
            now = t
            if row.get('hint'):
                hints.append(t)
            if row.get('inMap'):
                if opened is None:
                    opened = t
            elif opened is not None:
                maps.append((opened, t))
                opened = None
            events.extend((e['k'], e['t'], e.get('b', 0), e.get('side', ''))
                          for e in row['events'] if e['k'] != 'death')
            progress(t, row.get('fps', 0))
        raise RuntimeError('标记引擎未返回完成信号')

    def worker(fn):
        try:
            fn()
        except Exception as exc:
            errors.append((fn.__name__, exc))
            failed.set()

    with _pipe() as (reader, writer):
        proc = subprocess.Popen(args, cwd=engine, env=env, stdin=reader, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        reader.close()
        threads = []
        try:
            attach(proc)
            for fn in (receive, send, track, decode, lambda: relay(_tiles(drain(model)), tiles),
                       lambda: relay(_pack(drain(tiles), engine, adapter), packets)):
                thread = threading.Thread(target=worker, args=(fn,), daemon=True)
                thread.start()
                threads.append(thread)
            while any(t.is_alive() for t in threads):
                if failed.wait(.1) or stop():
                    break
            if stop():
                raise InterruptedError()
            if errors:
                stage, exc = errors[0]
                if stage == 'decode' and adapter and not soft:
                    raise DecoderError(str(exc)) from exc
                raise exc
            try:
                if proc.wait(timeout=2):
                    raise RuntimeError('标记引擎退出异常')
            except subprocess.TimeoutExpired:
                # The done acknowledgement already covers all frames.
                reap(proc)
        finally:
            failed.set()
            reap(proc)
            for thread in threads:
                thread.join()
            proc.stdout.close()
    return report, events, hints, maps, (peaks, recovery)


class DecoderError(RuntimeError):
    """The selected card may still support inference with software decoding."""

