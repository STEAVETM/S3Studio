"""Run against a staged payload. All media, projects and settings are synthetic."""
import base64
import contextlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
from fractions import Fraction
from unittest.mock import patch

stage = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(stage))
import cover, delivery, editor, project, render_video, sequence, stock_media
from library import Library
from refine import av, cv2, np


def denied(fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except ValueError:
        return
    raise AssertionError('Unexpected success: ' + fn.__name__)


def png(w, h, color):
    pixels = np.full((h, w, len(color)), color, np.uint8)
    return cv2.imencode('.png', pixels)[1].tobytes()


def url(raw):
    return cover.DATA_URL + base64.b64encode(raw).decode('ascii')


def design(*sources):
    base = dict(x=960, y=540, width=500, height=250, rotation=10, opacity=.8, hidden=False)
    layers = [dict(base, type='image', id=str(i), source=source, name='素材', chroma=True,
                   tolerance=30, keyColor='#00ff00') for i, source in enumerate(sources)]
    layers.append(dict(base, type='text', id='title', text='文字', name='标题', font='Splatoon1', fontSize=90,
                       bold=True, italic=False, color='#ffffff', strokeColor='#000000', strokeWidth=6,
                       shadow=True, align='center'))
    return dict(version=1, background='#ff0000', layers=layers)


def call(db, op, choose=None, **kw):
    return cover.action(db, dict(action=op, **kw), choose)


@contextlib.contextmanager
def opened(path, create=False):
    doc = project.Project(path, create=create)
    try:
        db = Library(doc.home, offline=True)
        db.project_id = doc.id
        try:
            yield doc, db
        finally:
            db.db.close()
    finally:
        doc.close()


def fixture(db, source):
    subprocess.run([str(stage/'bin/ffmpeg.exe'), '-nostdin', '-loglevel', 'error',
                    '-f', 'lavfi', '-i', 'color=blue:s=160x90:r=60:d=0.2',
                    '-f', 'lavfi', '-i', 'sine=f=440:r=48000:d=0.2',
                    '-c:v', 'libx264', '-c:a', 'aac', str(source)],
                   check=True, creationflags=0x08000000)
    job = db.enqueue(source)
    db.update(job, status='已完成', progress=.2, meta=dict(duration=.2, rate='60', first=0,
              width=160, height=90, tracks=1))
    db.save(db.event(job, 'star', .1), state='keep')
    sequence.change(db, dict(action='open'))


def check_capture(db, root):
    source = root/'chart.mp4'
    subprocess.run([str(stage/'bin/ffmpeg.exe'), '-nostdin', '-loglevel', 'error',
                    '-f', 'lavfi', '-i', 'testsrc2=s=160x90:r=30:d=1.2',
                    '-c:v', 'libx264', '-g', '5', str(source)], check=True, creationflags=0x08000000)
    asset = sequence.probe(source)
    snap = sequence.view(db, True)
    clip = next(c for c in snap['clips'] if c['track']=='V1')
    snap.update(clips=[clip], assets=[asset], seconds=1)
    clip.update(asset=asset['id'], at=.1, a=.1, z=1, duration=.9)
    denied(render_video.poster_frame, snap, 0)
    for clip['reverse'] in (False, True):
        frames = render_video.pictures(snap, {asset['id']:asset}, (1920,1080), 60, 60, 'smart', threading.Event())
        for i, expected in enumerate(frames):
            if i not in (6, 19, 41, 59):
                continue
            png = render_video.poster_frame(snap, i/60)
            rgb = cv2.cvtColor(cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB)
            assert np.array_equal(rgb, expected), (i, clip['reverse'])
    print('PASS captured frames match forward and reverse timeline renders, gaps rejected')


def render(db, timeline, profile, raw, on_start=None):
    revision = editor.revision(db) if timeline == 'rough' else sequence.view(db)['revision']
    delivery.start(db, dict(timeline=timeline, profile=profile, mask='off', revision=revision))
    if on_start:
        on_start()
    db.renderWorker.join(60)
    result = delivery.status(db)
    assert result['status'] == 'done', result
    folder = Path(result['folder'])
    snapshot = json.loads((folder/'工程快照.json').read_text('utf8'))['project']
    if raw:
        assert Path(result['cover']) == folder/'封面.png'
        assert (folder/'封面.png').read_bytes() == raw
        assert snapshot['cover']['file'] == '封面.png'
    else:
        assert not (folder/'封面.png').exists() and 'cover' not in snapshot
    fps = 30 if profile == 'sample' else 60
    with av.open(result['output']) as movie:
        video = movie.streams.video[0]
        assert video.frames == fps//5 and video.duration * video.time_base == Fraction(1, 5)
        for i, frame in enumerate(movie.decode(video)):
            assert frame.pts * frame.time_base == Fraction(i, fps)
            pixel = frame.to_ndarray(format='rgb24')[100, 100]
            if raw and not i:
                assert pixel[0] > 220 and pixel[2] < 30, pixel
            else:
                assert pixel[2] > 220 and pixel[0] < 30, pixel
    with av.open(result['output']) as movie:
        audio = movie.streams.audio[0]
        assert audio.duration * audio.time_base == Fraction(1, 5)
        return [(p.pts, p.duration, bytes(p)) for p in movie.demux(audio) if p.size]


def test(root):
    os.environ['S3STUDIO2_HOME'] = str(root)
    path = root/'工程'/'封面.s3proj'
    imported = root/'本地.png'
    original = png(5000, 400, (10, 20, 30, 99))
    imported.write_bytes(original)
    stock = stock_media.roots()['user']/'icon.png'
    stock.parent.mkdir(parents=True, exist_ok=True)
    frame = png(120, 90, (100, 90, 80))
    stock.write_bytes(frame)
    still = png(1920, 1080, (0, 0, 255, 255))
    red = url(still)
    stock_id = 'user/icon.png'
    with opened(path, create=True) as (doc, db):
        fixture(db, root/'video.mp4')
        check_capture(db, root)
        initial = call(db, 'get')
        assert not initial['confirmed'] and initial['design'] is None
        baseline = render(db, 'rough', 'sample', None)
        assert baseline
        revisions = editor.revision(db), sequence.view(db)['revision']
        denied(cover.image, db, str(imported))
        denied(cover.image, db, 'user/../本地.png')
        local = call(db, 'import', lambda: [imported])['items'][0]['id']
        capture = call(db, 'capture', png=url(frame))['items'][0]['id']
        assert not db.query("SELECT key FROM preferences WHERE key GLOB 'cover.*'")
        reduced, mime = cover.image(db, local)
        data = cv2.imdecode(np.frombuffer(reduced, np.uint8), cv2.IMREAD_UNCHANGED)
        assert mime == 'image/png' and data.shape[1] == 4096 and np.all(data[:, :, 3] == 99)
        cover.image(db, stock_id)
        layers = design(local, stock_id, capture)
        current = call(db, 'confirm', revision=initial['revision'], design=layers, png=red)
        assert current['confirmed'] and not current['missing'] and cover.preview(db) == still
        assert revisions == (editor.revision(db), sequence.view(db)['revision'])
        revision = current['revision']
        denied(call, db, 'clear', revision=initial['revision'])
        denied(call, db, 'confirm', revision=initial['revision'], design=design(), png=red)
        for bad in (url(frame), 'data:image/png;base64,!', url(still[:-2]), url(b'x'*60)):
            denied(call, db, 'confirm', revision=revision, design=layers, png=bad)
        for bad in (design(str(imported)), design('app/../x.png'), design('abcd'), dict(layers, layers=[])):
            denied(call, db, 'confirm', revision=revision, design=bad, png=red)
        # Abort the second SQL statement *after* the new document is written.
        write = cover._write
        def fail_png(db, key, value):
            if key == 'cover.png':
                assert call(db, 'get')['design'] == design()
                raise ValueError('simulate write failure')
            write(db, key, value)
        with patch.object(cover, '_write', fail_png):
            denied(call, db, 'confirm', revision=revision, design=design(), png=red)
        assert call(db, 'get') == current and cover.preview(db) == still
        previous = imported.stat()
        imported.write_bytes(original[:-1]+b'x')
        os.utime(imported, ns=(previous.st_atime_ns, previous.st_mtime_ns))
        assert call(db, 'get')['missing'] == [local]
        denied(cover.image, db, local)
        imported.write_bytes(original)
        stock.write_bytes(png(120, 90, (90, 90, 80)))
        assert call(db, 'get')['missing'] == [stock_id]
        denied(call, db, 'confirm', revision=revision, design=layers, png=red)
        abandoned = call(db, 'capture', png=url(frame))['items'][0]['id']
        assert cover.image(db, abandoned)[0] == frame
        backup = doc.backup(db)
        with contextlib.closing(sqlite3.connect(backup['path'])) as conn:
            assert conn.execute("SELECT value FROM preferences WHERE key='cover.png'").fetchone()[0] == still
            assert conn.execute("SELECT value FROM preferences WHERE key=?", ('cover.asset.'+capture,)).fetchone()[0] == frame
            assert conn.execute("SELECT value FROM preferences WHERE key=?", ('cover.asset.'+abandoned,)).fetchone() is None
        print('PASS source access, alpha, revision and backup integrity')
    imported.unlink()
    stock.unlink()
    with opened(path) as (doc, db):
        denied(cover.image, db, abandoned)
        with patch.object(cover, '_source', side_effect=AssertionError('status opened source')):
            assert call(db, 'status') == dict(confirmed=True, revision=revision)
        assert doc.missing(db) == []
        reopened = call(db, 'get')
        assert reopened['design'] == layers and set(reopened['missing']) == {stock_id, local}
        assert cover.preview(db) == still and cover.image(db, capture)[0] == frame
        denied(call, db, 'confirm', revision=revision, design=layers, png=red)
        with patch.object(cover, '_source', side_effect=AssertionError('export opened source')):
            assert render(db, 'rough', 'sample', still) == baseline
            render(db, 'fine', 'master', still, lambda: call(db, 'clear', revision=revision))
        assert not call(db, 'get')['confirmed']
        denied(cover.preview, db)
        denied(cover.image, db, capture)
        print('PASS restart with offline sources, detached 30/60 fps frame zero, unchanged audio and clear')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp:
        test(Path(tmp))
