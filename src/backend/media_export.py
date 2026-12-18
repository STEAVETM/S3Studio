"""Publish one verified library reference without modifying the source or project."""
from collections import deque
from contextlib import nullcontext
from fractions import Fraction
import math
import os
from pathlib import Path
import subprocess
import tempfile
import threading

import disk_guard
from output_lock import OutputLock
from library import FF, fingerprint
from refine import av


SIZES = ('source', '540', '720', '1080', '1440', '2160')
FPS = ('source', '24', '25', '30', '50', '60', '24000/1001', '30000/1001', '60000/1001')


def _check(cancel):
    if cancel.is_set():
        raise InterruptedError('导出已取消')


def _copy(src, dest, cancel, progress):
    with src.open('rb') as inp, dest.open('xb') as out:
        length = os.fstat(inp.fileno()).st_size
        done = 0
        while done < length:
            _check(cancel)
            block = inp.read(min(1024 * 1024, length-done))
            if not block:
                raise ValueError('复制时原素材发生变化')
            disk_guard.check(dest, len(block))
            out.write(block)
            done += len(block)
            progress(.98 * done / length)


def _guard_process(process):
    """Windows closes this private job handle even when the host kills Python."""
    if os.name != 'nt':
        return None
    import ctypes as c
    from ctypes.wintypes import DWORD, HANDLE

    class ExtendedLimit(c.Structure):
        # JOBOBJECT_EXTENDED_LIMIT_INFORMATION, including the unused I/O counters.
        _fields_ = [('time', c.c_longlong * 2), ('flags', DWORD), ('workset', c.c_size_t * 2),
                    ('processes', DWORD), ('affinity', c.c_size_t), ('classes', DWORD * 2),
                    ('io', c.c_ulonglong * 6), ('memory', c.c_size_t * 4)]

    kernel = c.WinDLL('kernel32', use_last_error=True)
    kernel.CreateJobObjectW.restype = HANDLE
    job = HANDLE(kernel.CreateJobObjectW(None, None))
    if not job:
        raise c.WinError(c.get_last_error())
    limits = ExtendedLimit(flags=0x2000)  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if (not kernel.SetInformationJobObject(job, 9, c.byref(limits), c.sizeof(limits)) or
            not kernel.AssignProcessToJobObject(job, HANDLE(process._handle))):
        error = c.get_last_error()
        kernel.CloseHandle(job)
        if process.poll() is not None:
            return None
        raise c.WinError(error)
    return lambda: kernel.CloseHandle(job)


def _execute(cmd, duration, cancel, progress):
    # Drain stdout even when the encoder is silent, stalled, or emitting
    # diagnostics. Only the latest timestamp and a bounded error tail survive.
    errors = deque(maxlen=6)
    elapsed = 0
    def read(pipe):
        nonlocal elapsed
        for line in iter(lambda: pipe.readline(4096), b''):
            if line.startswith(b'out_time_us='):
                try:
                    elapsed = max(elapsed, int(line[12:]))
                except ValueError:
                    pass
            elif not line.startswith((b'frame=', b'fps=', b'stream_', b'bitrate=', b'total_size=',
                                      b'out_time', b'dup_frames=', b'drop_frames=', b'speed=', b'progress=')):
                errors.append(line.decode('utf8', 'replace').strip())
    _check(cancel)
    dest = Path(cmd[-1])
    disk_guard.check(dest)
    with subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)) as process:
        reader = threading.Thread(target=read, args=(process.stdout,), name='MP4 export progress')
        unguard = None
        try:
            unguard = _guard_process(process)
            reader.start()
            last = 0
            while process.poll() is None:
                if cancel.wait(.05):
                    raise InterruptedError('导出已取消')
                disk_guard.check(dest)
                value = min(.98, .98 * elapsed / (duration * 1e6))
                if value > last:
                    progress(value)
                    last = value
        finally:
            try:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
            finally:
                if unguard:
                    unguard()
            if reader.ident is not None:
                reader.join()
        _check(cancel)
        disk_guard.check(dest)
        if process.returncode:
            raise ValueError('视频导出失败 · ' + (' '.join(errors)[:260] or '请检查原片和剩余磁盘空间'))


def _video(item, src, dest, size, fps, cancel, progress):
    a, end = item.get('a', 0), item.get('z')
    z = item['duration'] if end is None else end
    if (not all(type(t) in (int, float) and math.isfinite(t) for t in (a, z, item['duration'])) or
            not 0 <= a < z <= item['duration'] + 1e-6):
        raise ValueError('选段超出了视频范围')
    span = z - a
    with src.open('rb') as inp, av.open(inp, options={'protocol_whitelist': 'pipe'}) as container:
        fmt = container.format.name.split(',')[0]
        if fmt not in ('mov', 'matroska', 'mpegts', 'flv') or not container.streams.video:
            raise ValueError('不支持导出此视频格式')
        video = container.streams.video[0]
        audio_count = len(container.streams.audio)
        base = float(video.time_base)
        origin = video.start_time or 0
        start = origin * base + a
        offset = start - (container.start_time or 0)/1e6
        # A transport stream has no seek table. A byte seek can land in an
        # undecodable GOP and silently skip all frames up to the next keyframe.
        seek = 0 if fmt == 'mpegts' else max(0, offset - .5)
        w, h = video.cctx.width, video.cctx.height
        original_rate = float(video.average_rate or video.guessed_rate or 30)

    # Seek near the in point for long recordings. Decode through the preceding
    # keyframe, then use the *original* PTS for the half-open interval on every
    # stream. Reset all clocks relative to the video, not to each audio onset.
    lo = origin + math.ceil(a/base - 1e-6)
    hi = origin + math.ceil(z/base - 1e-6)
    vf = [f'trim=start_pts={lo}:end_pts={hi}', 'setpts=PTS-STARTPTS']
    target_frames = None
    if fps != 'source':
        target_frames = max(1, round(span * float(Fraction(fps))))
        vf += ['tpad=stop_mode=clone:stop_duration=0.1',
               f'fps=fps={fps}:start_time=0:round=near', f'trim=end_frame={target_frames}']
    pix_fmt = 'yuv420p'
    if size != 'source':
        h = int(size)
        w = h * 16 // 9
        vf += [f'scale={w}:{h}:flags=lanczos:force_original_aspect_ratio=decrease:force_divisible_by=2:reset_sar=1',
               f'pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black', 'setsar=1']
    elif w % 2 or h % 2:
        # A 4:2:0 chroma grid cannot represent an odd source dimension exactly.
        pix_fmt = 'yuv444p'
    samples = max(1, round(span * 48000))
    cmd = [str(FF), '-hide_banner', '-loglevel', 'error', '-xerror', '-nostdin', '-n',
           '-nostats', '-stats_period', '0.2', '-progress', 'pipe:1', '-filter_threads', '2',
           '-copyts', '-protocol_whitelist', 'file', '-f', fmt, '-threads:v', '3']
    if seek:
        cmd += ['-ss', f'{seek:.9f}']
    # Bound demuxing even if an audio track doesn't span the selected range.
    cmd += ['-t', f'{max(0, offset-seek)+span+1:.9f}', '-i', str(src),
            '-map', '0:v:0', '-map', '0:a?', '-map_chapters', '-1',
            '-map_metadata', '-1', '-vf', ','.join(vf), '-fps_mode:v', 'passthrough',
            '-enc_time_base:v', 'demux' if fps == 'source' else 'filter',
            '-c:v', 'libx264', '-preset', 'fast', '-crf', '17', '-threads:v', '6', '-pix_fmt', pix_fmt]
    if audio_count:
        af = (f'atrim=start={start:.9f}:end={start+span:.9f},asetpts=PTS-round({start:.9f}/TB),'
              f'aresample=48000:async=1:first_pts=0,apad=whole_len={samples},atrim=end_sample={samples}')
        cmd += ['-af', af, '-c:a', 'aac', '-b:a', '256k', '-ar', '48000', '-threads:a', '1']
    cmd += ['-max_interleave_delta', '1000000', '-movie_timescale', '48000',
            '-movflags', '+faststart', '-f', 'mp4', str(dest)]
    _execute(cmd, span, cancel, progress)
    _check(cancel)
    if not dest.is_file() or not dest.stat().st_size:
        raise ValueError('编码器没有生成视频文件')
    with av.open(str(dest)) as out:
        if len(out.streams.video) != 1 or len(out.streams.audio) != audio_count:
            raise ValueError('导出文件缺少视频或音轨')
        v = out.streams.video[0]
        if not v.frames or not v.duration or v.cctx.name != 'h264':
            raise ValueError('选段没有可导出的视频帧')
        if size != 'source' and (v.cctx.width, v.cctx.height) != (w, h):
            raise ValueError('导出画面尺寸与设置不符')
        if target_frames is not None:
            if v.frames != target_frames or v.average_rate != Fraction(fps):
                raise ValueError('导出帧数或帧率与设置不符')
        elif abs(float(v.duration * v.time_base) - span) > max(.12, 2/original_rate):
            raise ValueError('导出视频时长与选段不符')
        for track in out.streams.audio:
            if (track.cctx.name != 'aac' or not track.duration or
                    abs(track.duration * track.time_base * 48000 - samples) > 1):
                raise ValueError('导出音轨时长与选段不符')


def write(item, target, size, fps, cancel, progress):
    """Reserve a video's destination before encoding. Publish only verified output."""
    if size not in SIZES or fps not in FPS:
        raise ValueError('无效的导出尺寸或帧率')
    _check(cancel)
    src, target = Path(item['path']), Path(target)
    kind = item['kind']
    ext = '.mp4' if kind == 'video' else src.suffix.lower()
    if kind not in ('video', 'image', 'audio') or not ext or target.suffix.lower() != ext:
        raise ValueError('目标文件扩展名与素材格式不符')
    if os.path.lexists(target):
        raise FileExistsError('目标文件已存在，请更换文件名')
    if not src.is_file() or src.resolve(strict=True) != src or fingerprint(src) != item['stamp']:
        raise ValueError('素材已移动或改变，请刷新后再导出')
    identity = src.stat()
    disk_guard.check(target, identity.st_size if kind != 'video' else 0)
    reservation = OutputLock(target) if kind == 'video' else nullcontext()
    with reservation as output, tempfile.TemporaryDirectory(dir=target.parent, prefix='.s3-') as tmp:
        progress(0.)
        _check(cancel)
        dest = Path(tmp) / ('output' + ext)
        if kind == 'video':
            _video(item, src, dest, size, fps, cancel, progress)
        else:
            _copy(src, dest, cancel, progress)
        _check(cancel)
        progress(1.)
        _check(cancel)
        if (not src.is_file() or src.resolve(strict=True) != src or
                not os.path.samestat(identity, src.stat()) or fingerprint(src) != item['stamp']):
            raise ValueError('导出期间原素材发生变化，请刷新后重试')
        _check(cancel)
        disk_guard.check(target)
        # The last operation never replaces a file created by another window.
        if output:
            output.publish(dest)
        elif os.name == 'nt':
            dest.rename(target)
        else:
            os.link(dest, target)
