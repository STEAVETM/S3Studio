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
        print('PASS: 8 GB default, strict values, native/Python interchange, disk guard and recovery.')


if __name__ == '__main__':
    run(Path(sys.argv[1]).resolve())
