"""Isolated local smoke test. Pass a staged desktop application directory."""
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import urllib.request


def check(stage):
    root = (Path(__file__).resolve().parents[2] / 'work').resolve() / 'v2032' / 'native'
    root.mkdir(parents=True, exist_ok=True)
    test = Path(tempfile.mkdtemp(prefix='原生 ', dir=root))
    exe = stage / 'S3Studio2.exe'
    home = test / '配置'
    env = dict(os.environ, S3STUDIO2_HOME=str(home))
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = subprocess.SW_HIDE
    setup = dict(env=env, cwd=stage, startupinfo=startup)
    subprocess.run([exe, '--check-runtime'], check=True, timeout=15, **setup)
    print('Runtime probe passed', flush=True)
    clients = []
    http = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def start(manifest, create=False, occupied=False):
        report = test / f'handshake-{time.time_ns()}.json'
        args = [exe, '--smoke', manifest, report]
        if create:
            args.append('--create')
        started = time.monotonic()
        process = subprocess.Popen(args, **setup)
        clients.append((process, report))
        while not report.is_file() and process.poll() is None and time.monotonic()-started < 80:
            time.sleep(.1)
        if not report.is_file():
            raise RuntimeError(f'No desktop response, exit code {process.poll()}')
        data = json.loads(report.read_text(encoding='utf-8-sig'))
        if occupied:
            assert not data['ok'] and process.wait(timeout=15) == 1, 'duplicate open accepted'
            assert '占用' in data['error'] or '打开' in data['error'], data['error']
            print('Duplicate open refused', flush=True)
            return
        assert data['ok'], data.get('error')
        assert data['pid'] == process.pid and process.poll() is None and data['desktopReady']
        assert data['uiKey'] and data['shutdownKey'] and data['origin'].startswith('http://127.0.0.1:')
        assert data['shutdownUrl'] == data['origin'] + '/shutdown'
        assert Path(data['path']) == manifest
        assert all(data[k] not in manifest.read_text(encoding='utf-8') for k in ('uiKey', 'shutdownKey'))
        print('DOM ready', data['runtime'], round(time.monotonic() - started, 2), 's',
              'clipboard-write:', data['clipboardWrite'], flush=True)
        assert data['clipboardWrite'] in ('granted', 'prompt')
        return process, data

    def stop(process, data):
        if process.poll() is None:
            request = urllib.request.Request(data['shutdownUrl'], data=b'{}',
                headers={'Origin': data['origin'], 'X-Local-Key': data['shutdownKey']})
            with http.open(request, timeout=6) as response:
                assert response.status == 200
            assert process.wait(timeout=15) == 0

    def close_window(process):
        # Send WM_CLOSE directly to this test process. No desktop, keyboard,
        # mouse, focus or clipboard state is captured or changed.
        user = ctypes.WinDLL('user32', use_last_error=True)
        targets = []

        @ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
        def inspect(hwnd, _):
            owner = ctypes.c_ulong()
            handle = ctypes.c_void_p(hwnd)
            user.GetWindowThreadProcessId(handle, ctypes.byref(owner))
            if owner.value == process.pid:
                title = ctypes.create_unicode_buffer(128)
                user.GetWindowTextW(handle, title, len(title))
                if title.value.endswith('S3 Studio 2'):
                    targets.append(handle)
            return 1

        user.EnumWindows(inspect, 0)
        assert len(targets) == 1
        assert user.PostMessageW(targets[0], 0x0010, 0, 0)
        assert process.wait(timeout=20) == 0

    try:
        first = test / '第一份' / '联调 工程' / '联调 工程.s3proj'
        second = test / '第二份' / '联调 工程' / '联调 工程.s3proj'
        first.parent.parent.mkdir()
        second.parent.parent.mkdir()
        process, data = start(first, True)
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.OpenMutexW.restype = ctypes.c_void_p
        mutex = kernel.OpenMutexW(0x100000, False, r'Local\S3Studio2Running')
        assert mutex
        kernel.CloseHandle(ctypes.c_void_p(mutex))
        other, alt = start(second, True)
        assert data['projectId'] != alt['projectId'] and data['instanceId'] != alt['instanceId']
        assert data['origin'] != alt['origin'] and data['uiKey'] != alt['uiKey']
        start(first, occupied=True)
        assert process.poll() is None and other.poll() is None
        stop(process, data)
        assert other.poll() is None
        reopened, next_data = start(first)
        assert data['projectId'] == next_data['projectId'] and data['instanceId'] != next_data['instanceId']
        close_window(reopened)
        stop(other, alt)
        assert not list((home/'Run').glob('*.json'))
        assert not list((home/'Instances').glob('*.json'))
        print('Isolation, shutdown, release and reopen passed', flush=True)
    finally:
        for child, report in clients:
            try:
                if child.poll() is None and report.is_file():
                    stop(child, json.loads(report.read_text(encoding='utf-8-sig')))
            finally:
                if child.poll() is None:
                    child.terminate()
                    child.wait(timeout=10)
                report.unlink(missing_ok=True)


if __name__ == '__main__':
    check(Path(sys.argv[1]).resolve())
