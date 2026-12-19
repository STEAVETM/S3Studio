"""Offline settings interchange. Pass the compiled DiskReserveTests.exe."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src/backend'))
import environment
import analysis_devices


def run(exe):
    with tempfile.TemporaryDirectory(prefix='S3Reserve-', dir=exe.parent) as tmp, \
            patch.dict(os.environ, S3STUDIO2_HOME=tmp):
        settings = Path(tmp, 'Preferences.json')

        def check(expected, *operation):
            assert environment.preferences()['diskReserveGB'] == expected
            subprocess.run([exe, str(expected), *operation], check=True, timeout=10)

        check(8)
        assert environment.preferences()['renderResolution'] == 1080
        assert environment.preferences()['renderFps'] == 60
        cards = [analysis_devices.Adapter(i, 'Card '+str(i), 1, bytes(8)) for i in (0,1)]
        with patch.object(analysis_devices, 'adapters', return_value=tuple(cards)):
            assert environment.preferences()['analysisDevice'] == 'gpu:0'
            for raw, expected in [('cpu','cpu'), ('gpu:0','gpu:0'), ('gpu:1','gpu:1'),
                                  ('gpu:-1','cpu'), (['cpu'],'cpu'), (3,'cpu')]:
                settings.write_text(json.dumps(dict(analysisDevice=raw, autoArchive=False)), encoding='utf8')
                check(8, '8')
                saved = json.loads(settings.read_text(encoding='utf8'))
                assert saved['analysisDevice'] == expected and 'analysisDevices' not in saved
                assert not saved['autoArchive']
                assert environment.preferences()['analysisDevice'] == expected
            settings.write_text(json.dumps(dict(analysisDevice='gpu:2')), encoding='utf8')
            assert environment.preferences()['analysisDevice'] == 'cpu'
        with patch.object(analysis_devices, 'adapters', return_value=()):
            settings.write_text('{}', encoding='utf8')
            assert environment.preferences()['analysisDevice'] == 'cpu'
        for data, output in [({'profile':'sample'},(720,30)),({'profile':'master'},(1080,60)),
                             ({'renderResolution':480,'renderFps':60},(480,60)),
                             ({'renderResolution':1080,'renderFps':30},(1080,30))]:
            settings.write_text(json.dumps(data), encoding='utf8')
            check(8, '8')
            cfg = json.loads(settings.read_text(encoding='utf8'))
            assert 'profile' not in cfg and (cfg['renderResolution'],cfg['renderFps']) == output
            cfg = environment.preferences()
            assert (cfg['renderResolution'],cfg['renderFps']) == output
        for invalid in (-1, 1025, True, '3', 1.2, None):
            settings.write_text(json.dumps(dict(diskReserveGB=invalid)), encoding='utf8')
            check(8)
        settings.write_text('{"autoArchive":false,"enabledModes":["塔楼"]}', encoding='utf8')
        check(8, '1024')
        check(1024)
        if shutil.disk_usage(tmp).free < 1024**4:
            Path(tmp, 'existing.s3proj').touch()
            before = settings.read_bytes()
            check(1024, 'blocked')
            assert before == settings.read_bytes()
        check(1024, '0')
        check(0, '13')
        check(13)
        assert environment.preferences()['enabledModes'] == ['塔楼']
        assert environment.preferences()['autoArchive'] is False
        assert json.loads(settings.read_text(encoding='utf8'))['autoCheckUpdates'] is True
        print('PASS: device preferences, 8 GB default, strict values, native/Python interchange, disk guard and recovery.')


if __name__ == '__main__':
    run(Path(sys.argv[1]).resolve())
