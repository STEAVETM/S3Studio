"""Offline H.264/AAC delivery from a detached S3 Studio timeline."""
import json
import math
import time
import uuid
from contextlib import closing
from fractions import Fraction
from pathlib import Path

import disk_guard
from output_lock import OutputLock
from refine import av
from render_audio import RATE, audio_frame, mix_blocks
from render_video import pictures
from sequence import check_file, layout

WIDTHS = {480: 854, 720: 1280, 1080: 1920}
PROFILES = {f'{h}p{fps}': ((w, h), fps, 'fast', '17', 256000)
            for h, w in WIDTHS.items() for fps in (30, 60)}
for alias, name in (('sample', '720p30'), ('master', '1080p60')):
    PROFILES[alias] = PROFILES[name]


def output_profile(data):
    if 'resolution' not in data and 'fps' not in data:
        profile = data.get('profile')
        if isinstance(profile, str) and profile in PROFILES:
            return profile
    else:
        height, fps = data.get('resolution'), data.get('fps')
        if type(height) is int and height in WIDTHS and type(fps) is int and fps in (30, 60):
            return f'{height}p{fps}'
    raise ValueError('请选择 480P、720P 或 1080P 和 30 或 60 帧/秒')


def _check_inputs(assets, cancel):
    checked = set()
    for asset in assets.values():
        if cancel.is_set():
            raise InterruptedError()
        key = asset['path'], asset['stamp']
        if key not in checked:
            check_file(asset)
            checked.add(key)


def _encode(path, project, assets, profile, mask, count, cancel, progress, cover_png=None):
    size, fps, preset, crf, audio_rate = PROFILES[profile]
    samples = RATE // fps
    clock = Fraction(1, fps)
    convert = av.video.reformatter.VideoReformatter()
    opts = {'movflags': '+faststart', 'movie_timescale': str(RATE)}
    with av.open(str(path), 'w', format='mp4', options=opts) as out:
        video = out.add_stream('libx264', rate=fps)
        video.cctx.width, video.cctx.height = size
        video.cctx.pix_fmt = 'yuv420p'
        video.cctx.thread_count = 6
        video.cctx.gop_size = fps * 2
        video.cctx.colorspace = video.cctx.color_primaries = video.cctx.color_trc = 1
        video.cctx.color_range = 1
        video.cctx.options = {'preset': preset, 'crf': crf}
        sound = out.add_stream('aac', rate=RATE)
        sound.cctx.layout = 'stereo'
        sound.cctx.bit_rate = audio_rate
        report = {}
        events = pictures(project, assets, size, fps, count, mask, cancel, report)
        blocks = mix_blocks(project, assets, samples, count, cancel)
        next_update = 0
        with closing(events), closing(blocks):
            for i in range(count):
                pixels = next(events)
                if i == 0 and cover_png is not None:
                    # Consume the original frame to keep motion and audio at t=0.
                    import cover
                    pixels = cover.pixels(cover_png, size)
                frame = av.VideoFrame.from_numpy_buffer(pixels, format='rgb24')
                yuv = convert.reformat(frame, format='yuv420p', dst_colorspace='ITU709',
                                       src_color_range='JPEG', dst_color_range='MPEG',
                                       dst_color_primaries=1, dst_color_trc=1, threads=2)
                yuv.pts = i
                yuv.time_base = clock
                for packet in video.encode(yuv):
                    disk_guard.check(path, packet.size)
                    out.mux(packet)
                for packet in sound.encode(audio_frame(next(blocks), i * samples)):
                    disk_guard.check(path, packet.size)
                    out.mux(packet)
                now = time.monotonic()
                if now >= next_update:
                    suffix = f' · AI 补帧 {report["interpolated"]} 帧' if report else ''
                    progress(.01 + .96 * (i + 1) / count,
                             f'正在合成 {size[1]}p{fps} · {i+1} / {count} 帧' + suffix)
                    next_update = now + .2
        progress(.975, '正在封装画面和声音')
        for stream in (video, sound):
            for packet in stream.encode(None):
                if cancel.is_set():
                    raise InterruptedError()
                disk_guard.check(path, packet.size)
                out.mux(packet)
        disk_guard.check(path)
    return report


def _verify(path, profile, count):
    size, fps = PROFILES[profile][:2]
    with av.open(str(path)) as c:
        if len(c.streams.video) != 1 or len(c.streams.audio) != 1:
            raise ValueError('导出的 MP4 缺少画面或声音')
        v, a = c.streams.video[0], c.streams.audio[0]
        if ((v.cctx.width, v.cctx.height) != size or v.frames != count or v.average_rate != fps
                or a.cctx.sample_rate != RATE or a.cctx.channels != 2
                or abs(a.duration * a.time_base - Fraction(count, fps)) > Fraction(1, RATE)):
            raise ValueError('导出的 MP4 帧数、尺寸或音画时长与预设不符')


def run(project, folder, profile, mask, cancel, progress, cover_png=None):
    """Render to a private file, then publish a verified movie by atomic rename."""
    if profile not in PROFILES or mask not in ('off', 'smart', 'strict'):
        raise ValueError('不支持的输出预设或遮挡方式')
    folder = Path(folder)
    final = folder / '成片.mp4'
    if final.exists():
        raise FileExistsError('输出目录已有成片')
    temp = folder / (uuid.uuid4().hex + '.part.mp4')
    stats = folder / '效果报告.json'
    stats_temp = temp.with_suffix('.json')
    still = folder / '封面.png'
    still_temp = temp.with_suffix('.png')
    if cover_png is not None and still.exists():
        raise FileExistsError('输出目录已有封面')
    assets = {a['id']: a for a in project['assets']}
    # Rebuild magnetic positions on a private copy. Keep the saved snapshot
    # and its unquantized source times unchanged.
    timeline = dict(clips=[dict(x) for x in project['clips']], muted=project.get('muted', []))
    if 'masterLimiter' in project:
        timeline['masterLimiter'] = project['masterLimiter']
    timeline = layout(timeline, assets)
    if not 0 < timeline['seconds'] <= 7200:
        raise ValueError('时间线为空或超过两小时')
    count = max(1, math.ceil((timeline['seconds'] - 1e-6) * PROFILES[profile][1]))
    disk_guard.check(folder, len(cover_png or b''))
    output = OutputLock(final)
    try:
        _check_inputs(assets, cancel)
        progress(0, '正在准备编码器')
        report = _encode(temp, timeline, assets, profile, mask, count, cancel, progress, cover_png)
        progress(.99, '正在检查文件和音画时长')
        _verify(temp, profile, count)
        _check_inputs(assets, cancel)
        sidecars = []
        if report:
            if stats.exists():
                raise FileExistsError('输出目录已有效果报告')
            data = json.dumps(report, ensure_ascii=False, indent=2).encode('utf8')
            disk_guard.check(stats_temp, len(data))
            stats_temp.write_bytes(data)
            sidecars.append((stats_temp, stats))
        if cover_png is not None:
            disk_guard.check(still_temp, len(cover_png))
            still_temp.write_bytes(cover_png)
            sidecars.append((still_temp, still))
        progress(1, '成片已通过检查')
        if cancel.is_set():
            raise InterruptedError()
        disk_guard.check(folder)
        published = []
        try:
            for source, target in sidecars:
                source.rename(target)
                published.append(target)
            output.publish(temp)
        except BaseException:
            for target in published:
                target.unlink(missing_ok=True)
            raise
        return final
    finally:
        output.close()
        temp.unlink(missing_ok=True)
        stats_temp.unlink(missing_ok=True)
        still_temp.unlink(missing_ok=True)
