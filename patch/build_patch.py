"""Build an x64 file patch from two public/ trees produced by build.py --stage."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
FROM, TO = "2.0.30", "2.0.31"
NAME = f"S3Studio-{TO}-Patch-from-{FROM}-Windows-x64.exe"
HOST = "S3Studio2.exe"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify_tree(root, expected):
    if not root.is_dir() or root.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f"Invalid directory {root}")
    seen = set()
    for path in root.rglob("*"):
        info = path.lstat()
        if info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError(f"Reparse point {path}")
        if path.is_dir():
            continue
        rel = path.relative_to(root).as_posix()
        if (not path.is_file() or info.st_nlink != 1 or rel.casefold() in seen or
                any(c in rel for c in "\r\n\t:") or expected.get(rel) != digest(path)):
            raise ValueError(f"Invalid file or checksum {path}")
        seen.add(rel.casefold())
    if len(seen) != len(expected):
        raise ValueError(f"Missing files under {root}")


def read_build(root, version):
    manifest = json.loads((root / "manifest.json").read_bytes())
    verify_tree(root / "stage", manifest)
    check = "(Get-Item -LiteralPath $env:PATCH_HOST).VersionInfo.ProductVersion"
    actual = subprocess.check_output(["powershell.exe", "-NoProfile", "-NonInteractive",
                                      "-Command", check], text=True,
                                     env=dict(os.environ, PATCH_HOST=str(root / "stage" / HOST)))
    if actual.strip() != version:
        raise ValueError(f"Expected S3 Studio {version} at {root}")
    packed = {}
    for row in (root / "stage/bootstrap/packed.sha256").read_text("utf8").splitlines():
        sha, rel = row.split("  ", 1)
        packed[rel] = sha
    verify_tree(root / "payload", packed)
    if manifest.keys() & packed.keys():
        raise ValueError("Unexpected overlap with offline runtime")
    return manifest, packed


def compile_patch(work, icon, exe, test=False):
    csc = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    args = [str(csc), "/nologo", "/warnaserror+", "/optimize+", "/platform:x64",
            "/target:winexe", "/codepage:65001", "/r:System.IO.Compression.dll",
            "/resource:changes.zip,changes", f"/win32icon:{icon}", f"/out:{exe}"]
    if test:
        args.append("/define:PATCH_TEST")
    subprocess.run([*args, str(HERE / "Patch.cs"), "Build.cs"], cwd=work, check=True)


def build(base, target, out, test):
    old, runtime = read_build(base, FROM)
    new, packed = read_build(target, TO)
    if runtime != packed:
        raise ValueError("Shared Lite/Full patches cannot change the offline runtime")
    if removed := old.keys() - new.keys():
        raise ValueError(f"File removals require a regular installer: {removed}")
    changed = {key: sha for key, sha in sorted(new.items()) if old.get(key) != sha}
    if HOST not in changed:
        raise ValueError("No versioned host update")
    parents = {Path(key).parent for key in old}
    for key in new.keys() - old.keys():
        if Path(key).parent not in parents:
            raise ValueError(f"New directory requires a regular installer: {key}")
    if out.is_relative_to(base) or out.is_relative_to(target):
        raise ValueError("Choose an output directory outside both staged builds")
    out.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        work = Path(tmp)
        archive = work / "changes.zip"
        # Numeric member names keep archive paths independent of destination paths.
        order = [HOST, *sorted(new.keys() - {HOST})]
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            rows = []
            for i, key in enumerate(order):
                rows.append(f"{key}\t{old.get(key, '-')}\t{changed.get(key, '-')}\n")
                if key in changed:
                    z.write(target / "stage" / key, str(i))
            z.writestr("index", "".join(rows))
        (work / "Build.cs").write_text(f'''
[assembly: System.Reflection.AssemblyVersion("{TO}.0")]
[assembly: System.Reflection.AssemblyFileVersion("{TO}.0")]
[assembly: System.Reflection.AssemblyInformationalVersion("{TO}")]
internal static partial class Patch {{
    const string Before = "{FROM}", After = "{TO}", ResourceHash = "{digest(archive)}";
}}
''', encoding="utf8")
        icon = target / "native/S3Studio2.ico"
        compile_patch(work, icon, work / NAME)
        if test:
            from test_patch import exercise
            compile_patch(work, icon, work / "test.exe", test=True)
            exercise(work, base, old, runtime, new, changed, FROM, TO)
        exe = out / NAME
        (work / NAME).replace(exe)
        sha = digest(exe)
        exe.with_suffix(".exe.sha256").write_text(f"{sha}  {NAME}\n", encoding="utf8")
        report = dict(baseline=FROM, version=TO, sha256=sha, bytes=exe.stat().st_size,
                      checked=len(old), unchanged_payload=len(runtime), changed=changed)
        (out / "patch.json").write_text(json.dumps(report, ensure_ascii=False, indent=2),
                                        encoding="utf8")
        print(exe, report["bytes"], sha, f"{len(changed)} files")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--test", action="store_true", help="test private copies before publishing output")
    args = parser.parse_args()
    build(args.baseline.resolve(), args.target.resolve(), args.out.resolve(), args.test)
