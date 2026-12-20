"""Produce the redistributable application, with bytecode and compiled runtime assets only."""
import gzip
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import zipfile

from bootstrap import prepare as deps

SRC = Path(__file__).resolve().parent
PYTHON = 'python-3.12.10-embed-amd64.zip'
PYHASH = '4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3'
ESBUILD = 'https://registry.npmjs.org/@esbuild/win32-x64/-/win32-x64-0.25.12.tgz'
ESHASH = 'c77076b48f96323cae6257bd515e5ea96ecf38ab8f7fa34364d4fc4ae5905b74'
DEV = {'.py', '.pyi', '.js', '.ts', '.css', '.html', '.c', '.h', '.map', '.f', '.f90',
       '.pyx', '.pxd', '.pyf', '.cs', '.ps1', '.nsi', '.tsx', '.mjs', '.cjs', '.cpp'}


def tools(work, cache):
    compiler = work/'esbuild.exe'
    archive = deps.fetch(ESBUILD, ESHASH, cache)
    with tarfile.open(archive, 'r:gz') as z:
        with z.extractfile('package/esbuild.exe') as stream:
            compiler.write_bytes(stream.read())
    if deps.digest(compiler) != 'cae1bbc86f4df800b01d99e28aea0a154b02243de6797e98f48a9b88a64a7be0':
        raise ValueError('Unexpected esbuild binary')
    archive = deps.fetch('https://www.python.org/ftp/python/3.12.10/'+PYTHON, PYHASH, cache)
    raw = work/'dependencies'
    runtime = raw/'runtime'
    runtime.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as z:
        for name in z.namelist():
            if name != Path(name).name:
                raise ValueError(name)
            z.extract(name, runtime)
    (raw/'engine').mkdir(exist_ok=True)
    shutil.copyfile(SRC/'engine/package-lock.json', raw/'engine/package-lock.json')
    original = deps.ROOT
    try:
        deps.ROOT = raw
        if not all((raw/n).is_file() and deps.digest(raw/n) == h for n,h in deps.approved().items()):
            deps.prepare(cache)
    finally:
        deps.ROOT = original
    for rel, h in deps.approved().items():
        if deps.digest(raw/rel) != h:
            raise ValueError(rel)
    return compiler, raw


def web(compiler, paths, output):
    def transform(data, language):
        flags = ['--minify-whitespace', '--legal-comments=none', '--target=es2022']
        if language == 'js':
            # Preserve global names and order across classic scripts, including inline handlers.
            flags += ['--charset=utf8']
        return subprocess.run([str(compiler), '--loader='+language, *flags], input=data,
                              stdout=subprocess.PIPE, check=True).stdout.strip()
    def inline(m):
        lang = 'js' if m[2] == b'script' else 'css'
        return m[1] + (transform(m[3],lang) if m[3].strip() else b'') + m[4]
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for name, path in paths.items():
            if '/' in name or path.suffix not in ('.js', '.css', '.html') or name == 'voice_worker.js':
                continue
            data = path.read_bytes()
            if path.suffix == '.html':
                data = re.sub(rb'(<(script|style)\b[^>]*>)(.*?)(</\2>)', inline, data, flags=re.S)
                data = re.sub(rb'<!--.*?-->', b'', data, flags=re.S)
            else:
                data = transform(data, path.suffix[1:])
            # A stable timestamp keeps unchanged assets out of later delta packages.
            z.writestr(zipfile.ZipInfo(name), data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)


def engine(compiler, raw, entry, output):
    # Resolve the native ORT binding beside the installed engine. Do not embed
    # absolute build paths or invoke npm scripts at install/startup time.
    prelude = ('import{createRequire as makeRequire}from"node:module";'
               'import{pathToFileURL as asUrl}from"node:url";'
               'const homeDir=Deno.args.shift(),entryUrl=asUrl(homeDir+"/worker.mjs").href;')
    args = [str(compiler), str(entry), '--bundle', '--platform=node', '--format=esm',
            '--minify', '--legal-comments=none', '--target=es2022',
            '--define:import.meta.dirname=homeDir', '--define:import.meta.url=entryUrl']
    if entry.name == 'markers.ts':
        ort = raw/'engine/node_modules/onnxruntime-node/dist/index.js'
        args += ['--alias:onnxruntime-node='+ort.as_posix(), '--external:*.node']
        prelude += ('const loadNative=makeRequire(entryUrl),require=id=>loadNative('
                    'id.startsWith("../bin/")?"./node_modules/onnxruntime-node/"+id.slice(3):id);')
    data = subprocess.run([*args, '--banner:js='+prelude], stdout=subprocess.PIPE, check=True).stdout
    if str(SRC).encode() in data or SRC.as_posix().encode() in data:
        raise ValueError('absolute path in engine')
    output.write_bytes(gzip.compress(data, mtime=0))


def assemble(paths, work, cache, output, binaries):
    compiler, raw = tools(work, cache)
    files = {name:p for name,p in paths.items() if p.suffix not in DEV and name != 'engine/live_next/README.md'}
    for name in ('engine/markers.bundle.gz','engine/voice.bundle.gz','client.pak',
                 'bootstrap/packed.sha256','bootstrap/downloads.json'):
        (output/name).parent.mkdir(exist_ok=True, parents=True)
        files[name] = output/name
    web(compiler, paths, files['client.pak'])
    engine(compiler, raw, paths['engine/markers.ts'], files['engine/markers.bundle.gz'])
    engine(compiler, raw, paths['voice_worker.js'], files['engine/voice.bundle.gz'])
    modules = {name:p for name,p in paths.items() if p.suffix=='.py'}
    packed = {}
    for name,h in deps.approved().items():
        p=raw/name
        if name == 'runtime/python312.zip':
            # Keep only interpreter bytecode and the grammar data in both editions.
            # The upstream zip also carries documentation, CSS and helper scripts.
            dest = output/'bootstrap/python312.zip'
            dest.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(p) as original, zipfile.ZipFile(dest,'w',zipfile.ZIP_DEFLATED) as clean:
                for entry in original.namelist():
                    if entry.endswith(('.pyc','.pickle')) or entry in ('lib2to3/Grammar.txt','lib2to3/PatternGrammar.txt'):
                        info = zipfile.ZipInfo(entry)
                        info.compress_type = zipfile.ZIP_DEFLATED
                        clean.writestr(info, original.read(entry))
            files['bootstrap/python312.zip'] = dest
        elif p.suffix == '.py':
            if '/tests/' not in name and '/f2py/tests/' not in name:
                modules[name] = p
        elif p.suffix in {'.dll','.exe','.node','.pyd','.onnx','.data','.npy','.npz'} or (
                name.startswith('runtime/') or name.endswith('/ppocrv5_dict.txt')):
            if p.suffix in DEV:
                raise ValueError(name)
            packed[name] = h
            d = binaries/name
            d.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(p, d)
            if deps.digest(d)!=h:
                raise ValueError(name)
        elif 'license' in name.lower() or 'copying' in name.lower() or 'notices' in name.lower():
            if p.suffix not in DEV:
                files['licenses/runtime/'+name] = p
    files['bootstrap/packed.sha256'].write_text(''.join(h+'  '+n+'\n' for n,h in packed.items()),encoding='utf8')
    selected = []
    matched = set()
    for item in json.loads((SRC/'bootstrap/downloads.json').read_text('utf8')):
        group = {p.relative_to(SRC).as_posix() for p,_ in deps.members(item)} & packed.keys()
        if group:
            if matched & group:
                raise ValueError('ambiguous runtime entry')
            matched.update(group)
            selected.append(item)
    if matched != packed.keys():
        raise ValueError('incomplete download plan')
    files['bootstrap/downloads.json'].write_text(json.dumps(selected,ensure_ascii=False,indent=2),encoding='utf8')
    manifest=work/'compile-inputs.json'
    manifest.write_text(json.dumps({n:str(p) for n,p in modules.items()}),encoding='utf8')
    subprocess.run([str(raw/'runtime/python.exe'),'-I','-B','-X','utf8',str(SRC/'compile_modules.py'),
                    str(manifest),str(output)],check=True)
    for name in modules:
        files[name+'c']=output/(name+'c')
    if set(files).intersection(packed) or any(Path(n).suffix in DEV for n in files):
        raise ValueError('unexpected source or overlap')
    return files, packed
