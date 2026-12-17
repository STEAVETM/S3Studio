"""WinForms picker for embedded CPython. Respect the original Tk return types."""
import json
from pathlib import Path
import subprocess


def choose(kind, directory, shared):
    root = Path(__file__).resolve().parents[1]
    folder = shared if kind == 'shared' else directory
    initial = str(Path(folder).resolve()) if folder and Path(folder).is_dir() else ''
    if kind == 'movie':
        initial = str(directory)  # full server-generated initial filename
    result = subprocess.run([str(root / 'S3Studio2.exe'), '--picker', kind, initial],
                            cwd=root, creationflags=subprocess.CREATE_NO_WINDOW,
                            stdout=subprocess.PIPE, encoding='utf-8-sig', check=True)
    paths = json.loads(result.stdout)
    if kind in ('fine', 'file', 'cover'):
        return tuple(paths)
    return paths[0] if paths else ''
