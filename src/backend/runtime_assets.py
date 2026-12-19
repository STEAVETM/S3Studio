"""Load packaged WebView resources and transpiled Deno entry points, or use a source checkout."""
from pathlib import Path
import functools
import urllib.parse
import zipfile

ROOT = Path(__file__).resolve().parent
PACK = ROOT/'client.pak'


@functools.lru_cache(maxsize=48)
def asset(name):
    if not PACK.is_file():
        return (ROOT/name).read_bytes()
    with zipfile.ZipFile(PACK) as archive:
        return archive.read(name)


def deno_entry(name, original):
    file = ROOT/'engine'/(name + '.bundle.gz')
    if not file.is_file():
        return [original]
    # Hand the prebuilt ESM bundle to Deno without a temporary script or taking
    # over stdin (used for live video and audio). No runtime npm or transpiler.
    loader = """import {gunzipSync} from 'node:zlib';
const payload=await Deno.readFile(Deno.args.shift());
await import('data:application/javascript;base64,'+gunzipSync(payload).toString('base64'));"""
    return ['data:application/javascript,'+urllib.parse.quote(loader, safe=''), str(file), str(file.parent if name == 'markers' else ROOT)]
