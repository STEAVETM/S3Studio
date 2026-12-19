"""Run with the staged runtime, passing STAGE. No original recordings needed."""
from pathlib import Path
import os
import sys
import tempfile
from unittest.mock import patch

stage = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(stage))
import analysis_devices as devices
import environment
import fast_scan
import library

# Logical GPU ids may skip a virtual display; CUDA's order is independent.
cards = (devices.Adapter(1, 'same model', 0x10de, b'A'*8),
         devices.Adapter(3, 'same model', 0x10de, b'B'*8))
with patch.object(devices, 'adapters', return_value=()):
    assert devices.default_device() == 'cpu' and devices.selected('gpu:0') == 'cpu'
    assert devices.options() == [dict(id='cpu', name='CPU')]

with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {'S3STUDIO2_HOME': temp}), \
        patch.object(devices, 'adapters', return_value=cards):
    assert [row['id'] for row in devices.options()] == ['gpu:0', 'gpu:1', 'cpu']
    assert environment.preferences()['analysisDevice'] == 'gpu:0'
    assert devices.adapter_for(None) == cards[0]
    assert devices.adapter_for('gpu:1') == cards[1]
    assert all(devices.adapter_for(v) is None for v in ('cpu', 'gpu:3', 'gpu:-1', {}, False))
    with patch.object(devices, 'cuda_ordinal', return_value=0), \
            patch('av.codec.hwaccel.HWAccel') as hw:
        assert fast_scan._decoder(cards[1])[0] == 'cuda'
        hw.assert_called_once_with('cuda', device='0', allow_software_fallback=False)
        hw.reset_mock()
        assert fast_scan._decoder(None) == ('cpu', {})
        hw.assert_not_called()
    with patch.object(devices, 'cuda_ordinal', return_value=None), patch('av.codec.hwaccel.HWAccel') as hw:
        fast_scan._decoder(cards[1])
        hw.assert_called_once_with('d3d11va', device='3', allow_software_fallback=False)
    root = Path(temp)
    db = library.Library(root/'project', offline=True)
    try:
        fixture = root/'fake.mp4'
        fixture.write_bytes(b'stub video')
        settings = root/'Preferences.json'
        environment.write_json(settings, dict(autoArchive=False, analysisDevice='gpu:1'))
        job = db.enqueue(fixture)
        meta = dict(duration=12, height=1080, width=1920, codec='h264')
        db.update(job, status='识别中', meta=meta)
        star = db.star(job, .4)
        seen = []

        def fake(path, duration, adapter, engine, cmd, env, stop, attach, progress, reap, *, soft):
            seen.append((adapter, soft))
            progress(.6, 40)
            if adapter and not soft:
                raise fast_scan.DecoderError('hw unavailable')
            if adapter:
                raise RuntimeError('DML unavailable')
            return dict(provider='CPU', device='CPU', decoder='cpu'), [
                ('session_start', 0, 1, ''), ('kill', 1.2, 1, ''), ('session_end', 12, 1, '')
            ], [1.1], [(.3,.8)], ([(1.1, 55, .9)], fast_scan.Recovery())

        with patch.object(fast_scan, 'run', side_effect=fake):
            observed = db._offline(job, fixture, meta)
        assert seen == [(cards[1], False), (cards[1], True), (None, True)]
        assert meta['analysis']['label'] == 'CPU' and meta['analysisDevice'] == 'gpu:1'
        assert [e['id'] for e in db.visible_events(job)] == [star]
        with patch('refine.read_frames', side_effect=AssertionError('second decode')):
            db.finish(job, fixture, meta, observed)
        events = db.visible_events(job)
        assert [row['pts'] for row in events if row['k']=='kill'] == [55]
        assert db.job(job)['meta']['mapSpans'] == [[.3, .8]]
        assert not db.running and not db.map_spans and not db.feed_hints
        environment.write_json(settings, dict(autoArchive=False, analysisDevice='cpu'))
        meta.pop('analysisDevice')  # New analysis starts with a fresh description.
        seen.clear()
        with patch.object(fast_scan, 'run', side_effect=fake):
            db._offline(job, fixture, meta)
        assert seen == [(None, False)]
        with patch.object(fast_scan, 'run', side_effect=InterruptedError) as run:
            try:
                db._offline(job, fixture, meta)
                raise AssertionError('lost cancellation')
            except InterruptedError:
                assert run.call_count == 1 and db.visible_events(job) == events
        assert not db.running
    finally:
        db.db.close()
print('PASS same-model GPU choice, CPU default without hardware, device mapping, fallback, single decode, cancellation')

