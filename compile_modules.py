"""Run under the exact embedded CPython selected for both installer editions."""
import importlib.util
import json
import marshal
from pathlib import Path
import struct
import sys


def compile_all(manifest, output):
    if sys.version_info[:3] != (3,12,10):
        raise ValueError('Expected CPython 3.12.10')
    for name, path in json.loads(manifest.read_text(encoding='utf8')).items():
        data=Path(path).read_bytes()
        if name=='lib/cv2/__init__.py':
            # OpenCV's Windows bootstrap loads config files by path. Use the
            # same compiled config files as all other Python packages.
            data=data.replace(b'os.path.join(LOADER_DIR, fname)', b'os.path.join(LOADER_DIR, fname+"c")')
        elif name=='lib/cv2/load_config_py3.py':
            data=b"""from importlib.machinery import SourcelessFileLoader
def exec_file_wrapper(fpath, g_vars, l_vars):
    exec(SourcelessFileLoader('cv_config',fpath).get_code('cv_config'),g_vars,l_vars)
"""
        code=compile(data,name,'exec',dont_inherit=True)
        header=importlib.util.MAGIC_NUMBER+struct.pack('<I',1)+importlib.util.source_hash(data)
        dest=output/(name+'c')
        dest.parent.mkdir(parents=True,exist_ok=True)
        dest.write_bytes(header+marshal.dumps(code))


if __name__=='__main__':
    compile_all(Path(sys.argv[1]),Path(sys.argv[2]))
