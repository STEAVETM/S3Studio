"""Speech estimates for constant-memory stereo rendering, with delay compensated."""
from pathlib import Path
import os, subprocess
from refine import np
from runtime_assets import deno_entry

ROOT = Path(__file__).resolve().parent
BLOCK = 8 * 480
DELAY = 2 * 480

def _blocks(source):
    dry = np.empty((2, BLOCK), np.float32)
    used = 0
    for data in source:
        cursor = 0
        while cursor < data.shape[1]:
            n = min(BLOCK-used, data.shape[1]-cursor)
            dry[:, used:used+n] = data[:, cursor:cursor+n]
            cursor += n
            used += n
            if used == BLOCK:
                yield dry, used
                used = 0
    dry[:, used:] = 0
    yield dry, used
    if used > BLOCK-DELAY:
        yield np.zeros_like(dry), 0

def estimates(source):
    # One state per active clip. No media paths, filesystem writes or network
    # access granted to the child. The first two frames belong to pre-roll.
    exe = ROOT / 'engine/node_modules/@deno/win32-x64/deno.exe'
    entry = deno_entry('voice', str(ROOT/'voice_worker.js'))
    reads = [str(ROOT/'rnnoise.wasm')] + entry[1:2]
    args = [str(exe), 'run', '--quiet', '--no-prompt', '--no-config', '--no-lock', '--cached-only',
            '--allow-read='+','.join(p.replace(',',',,') for p in reads), *entry]
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),
                          env=dict(os.environ, DENO_NO_UPDATE_CHECK='1')) as child:
        try:
            tail = None
            for dry, valid in _blocks(source):
                mid = (dry[0]+dry[1]) * np.float32(.5)
                child.stdin.write(mid.tobytes())
                child.stdin.flush()
                raw = child.stdout.read(mid.nbytes)
                if len(raw) != mid.nbytes:
                    raise RuntimeError('人声消除处理器异常退出')
                speech = np.frombuffer(raw,dtype='<f4')
                if tail is not None:
                    yield tail, speech[:tail.shape[1]]
                n = min(valid, BLOCK-DELAY)
                if n:
                    yield dry[:, :n], speech[DELAY:DELAY+n]
                tail = dry[:, n:valid].copy() if valid > n else None
        finally:
            child.stdin.close()
            try:child.wait(timeout=2)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
