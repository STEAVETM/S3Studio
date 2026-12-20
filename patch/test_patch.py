"""Integration checks invoked by build_patch.py --test, always in a private fixture."""
import ctypes
import hashlib
import os
import shutil
import subprocess


def verify(root, manifest):
    for rel, expected in manifest.items():
        with (root / rel).open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                raise AssertionError(f"Wrong contents after patch test: {rel}")


def exercise(work, test_binary, base, old, runtime, new, changed, before, after, baselines):
    exe = shutil.copyfile(test_binary, work / "test.exe")
    root = work / "自选目录 Studio"
    registration = work / "version"
    items = set(new) - set(old)

    def run(case, code, *args):
        command = [exe, *(args or ["/S"])]
        proc = subprocess.run(command, cwd=work, timeout=120)
        if proc.returncode != code:
            raise AssertionError(f"{case} returned {proc.returncode}, expected {code}")
        if list(root.glob(".patch-*")):
            raise AssertionError(f"{case} left temporary files")
        print("PASS", case, flush=True)

    registration.write_text(before)
    run("no installation", 2)
    shutil.copytree(base / "stage", root)
    for rel in [".runtime-ready", "Library/项目.s3proj", "settings.json", "Uninstall.exe"]:
        dest = root / rel
        dest.parent.mkdir(exist_ok=True)
        dest.write_bytes(b"preserve")
    user = {name: hashlib.sha256(b"preserve").hexdigest()
            for name in [".runtime-ready", "Library/项目.s3proj", "settings.json", "Uninstall.exe"]}
    run("no directory override", 1, "/S", "/D=other")
    marker = root / "isolated.test"
    marker.touch()
    run("reject retired directory", 2)
    marker.unlink()
    initial = {rel: (root / rel).stat().st_ino for rel in old}
    for version in ("2.0.29", "2.0.34", before + "-beta", "", *baselines):
        if version == before:
            continue
        registration.write_text(version)
        run(f"reject {version!r} registration over {before}", 4 if version in baselines else 2)
        if registration.read_text() != version:
            raise AssertionError("Rejected version changed registration")
    verify(root, {**old, **user})
    if any((root / rel).stat().st_ino != index for rel, index in initial.items()):
        raise AssertionError("Rejected version replaced installed files")
    registration.write_text(before)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
    handle = kernel.CreateMutexW(None, False, r"Local\S3Studio2PatchTestRunning")
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        run("application open", 3)
    finally:
        kernel.CloseHandle(ctypes.c_void_p(handle))

    original = root / "client.pak"
    good = original.read_bytes()
    original.write_bytes(b"modified")
    run("modified client", 4)
    if original.read_bytes() != b"modified":
        raise AssertionError("modified client overwritten")
    original.write_bytes(good)
    link = work / "other-link"
    os.link(original, link)
    try:
        run("linked original", 4)
    finally:
        link.unlink()

    docs = root / "docs"
    other = work / "other"
    docs.rename(other)
    subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                    "$ErrorActionPreference='Stop'; New-Item -ItemType Junction "
                    "-Path $env:FIXTURE_JOIN -Target $env:FIXTURE_DIR | Out-Null"],
                   env=dict(os.environ, FIXTURE_JOIN=str(docs), FIXTURE_DIR=str(other)), check=True)
    try:
        run("junction in installed tree", 4)
    finally:
        docs.rmdir()
        other.rename(docs)

    if items:
        extra = root / sorted(items)[0]
        extra.write_bytes(b"user-file")
        run("new file already exists", 4)
        if extra.read_bytes() != b"user-file":
            raise AssertionError("local file overwritten")
        extra.unlink()

    identity = {rel: (root / rel).stat().st_ino for rel in old}
    # Deny the registration write after the last non-launcher file has been installed.
    registration.chmod(0o444)
    try:
        run("rollback after registration failure", 5)
    finally:
        registration.chmod(0o666)
    def rolled_back():
        verify(root, {**old, **user})
        if (registration.read_text() != before or any((root / rel).exists() for rel in items)
                or any((root / rel).stat().st_ino != index for rel, index in identity.items())):
            raise AssertionError("Incomplete rollback")
    rolled_back()
    fault = registration.with_suffix(".fault")
    fault.touch()
    run("rollback after successful registration and failed launcher install", 5)
    if fault.exists():
        raise AssertionError("Did not reach final commit")
    rolled_back()
    run("Lite upgrade", 0)
    run("already updated", 2)
    verify(root, {**new, **user})
    if (registration.read_text() != after or any((root / rel).exists() for rel in runtime)
            or any((root / rel).stat().st_ino != index for rel, index in identity.items() if rel not in changed)):
        raise AssertionError("Unexpected Lite change")

    # Restore only changed app files and add the offline payload for the Full case.
    for rel in changed:
        if rel in items:
            (root / rel).unlink()
        else:
            shutil.copyfile(base / "stage" / rel, root / rel)
    shutil.copytree(base / "payload", root, dirs_exist_ok=True)
    registration.write_text(before)
    run("Full upgrade", 0)
    verify(root, {**new, **runtime, **user})
    if registration.read_text() != after:
        raise AssertionError("Full version not updated")
    print("PASS all installed hashes, unchanged runtime and user data", flush=True)
