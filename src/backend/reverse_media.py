"""Preview-only reverse proxies. Export always decodes the original media."""
from contextlib import closing
from fractions import Fraction
from pathlib import Path
import hashlib
import subprocess
import tempfile
import threading
import wave
import disk_guard
import sequence
from refine import np
from render_audio import RATE, _reverse_source
from render_video import _reverse_decode

_lock = threading.Lock()
_folder = None


def _check_encoder(proc, tmp, cancel):
    try:
        if cancel.is_set():
            raise InterruptedError()
        disk_guard.check(tmp)
    except (disk_guard.DiskSpaceError, InterruptedError):
        if proc.poll() is None:
            proc.kill()
        raise


def _audio(path, asset, a, z, cancel):
    disk_guard.check(path, 44 + 4*(round(z*RATE)-round(a*RATE)))
    with wave.open(str(path), 'wb') as out:
        out.setparams((2, 2, RATE, 0, 'NONE', ''))
        for block in _reverse_source(asset, z, round(z*RATE)-round(a*RATE), cancel):
            disk_guard.check(path, 2*block.size)
            out.writeframesraw((block.T.clip(-1,1)*32767).round().astype('<i2').tobytes())


def _encode(dst, asset, a, z, cancel):
    disk_guard.check(dst)
    with tempfile.TemporaryDirectory(dir=dst.parent) as temp:
        audio = Path(temp)/'sound.wav'
        if asset['hasAudio']:
            _audio(audio, asset, a, z, cancel)
            if asset['kind']=='audio':
                disk_guard.check(dst)
                audio.replace(dst)
                return
        rate = min(Fraction(60), Fraction(asset.get('rate') or '30'))
        if asset.get('vfr') or rate <= 0:rate=Fraction(60)
        count = max(1, round(float(rate)*(z-a)))
        with closing(_reverse_decode(asset,a,z,cancel)) as frames:
            first = next(frames,None)
            if first is None:raise ValueError('该区间没有可倒放的画面')
            frame = first[1]
            scale = min(1,1280/frame.width,720/frame.height)
            w,h = [max(2,2*round(n*scale/2)) for n in (frame.width,frame.height)]
            turns=round(frame.rotation/90)%4
            size=(h,w) if turns%2 else (w,h)
            alpha = dst.suffix=='.webm'
            fmt = 'bgra' if alpha else 'bgr24'
            tmp = Path(temp)/dst.name
            cmd = [str(Path(__file__).resolve().parent/'bin'/'ffmpeg.exe'),'-nostdin','-loglevel','error',
                   '-f','rawvideo','-pix_fmt',fmt,'-s',f'{size[0]}x{size[1]}','-r',str(rate),'-i','pipe:0']
            if audio.exists():
                cmd += ['-i',str(audio),'-c:a','libopus' if alpha else 'aac','-b:a','160k']
            if alpha:
                cmd += ['-c:v','libvpx-vp9','-auto-alt-ref','0','-cpu-used','6','-b:v','0','-crf','16','-pix_fmt','yuva420p']
            else:
                cmd += ['-c:v','libx264','-preset','ultrafast','-crf','15','-pix_fmt','yuv420p','-movflags','+faststart']
            cmd += ['-g','12','-threads','3',str(tmp)]
            disk_guard.check(tmp)
            with subprocess.Popen(cmd,stdin=subprocess.PIPE,creationflags=0x08000000) as proc:
                n = 0
                current = first
                while n<count:
                    following = next(frames,None)
                    end = (following[0]-a-following[3]) if following else z-a+1
                    if n/float(rate)<end:
                        pixels=current[1].reformat(width=w,height=h,format=fmt).to_ndarray()
                        data=(np.rot90(pixels,turns) if turns else pixels).tobytes()
                        while n<count and n/float(rate)<end:
                            _check_encoder(proc, tmp, cancel)
                            proc.stdin.write(data)
                            n += 1
                    current=following
                proc.stdin.close()
                while proc.poll() is None:
                    _check_encoder(proc, tmp, cancel)
                    try:proc.wait(timeout=.1)
                    except subprocess.TimeoutExpired:continue
                if proc.returncode:raise ValueError('倒放预览生成失败')
            disk_guard.check(tmp)
            tmp.replace(dst)


def preview(db,ident,clip_id):
    global _folder
    with db.guard:
        state = sequence.view(db,private=True)
        clip = next((x for x in state['clips'] if x['id']==clip_id and x['asset']==ident and x.get('reverse')),None)
        if not clip:raise ValueError('倒放片段已变更')
        asset=next(m for m in state['assets'] if m['id']==ident)
        sequence.check_file(asset)
        a,z=clip['a'],clip['z']
        key=hashlib.sha256(repr((asset['path'],asset['stamp'],a,z)).encode()).hexdigest()
    with _lock:
        if db.stopping.is_set():raise InterruptedError()
        if _folder is None:
            disk_guard.check(tempfile.gettempdir())
            _folder=tempfile.TemporaryDirectory(prefix='S3Reverse-',ignore_cleanup_errors=True)
        root=Path(_folder.name)
        dst=root/(key+('.wav' if asset['kind']=='audio' else '.webm' if asset.get('alpha') else '.mp4'))
        if not dst.exists():_encode(dst,asset,a,z,db.stopping)
        dst.touch()
        size=dst.stat().st_size
        for i,p in enumerate(sorted((p for p in root.iterdir() if p.is_file() and p!=dst),key=lambda x:-x.stat().st_mtime)):
            size+=p.stat().st_size
            if i>=11 or size>2**30:
                try:p.unlink()
                except OSError:pass
        return dst
