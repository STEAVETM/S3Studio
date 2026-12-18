"""Reserve the real output name while encoding into a separate verified file."""
from contextlib import AbstractContextManager
import os
from pathlib import Path

import project

if os.name == 'nt':
    import ctypes as ct
    from ctypes import wintypes as win

    _kernel = ct.WinDLL('kernel32', use_last_error=True)
    _create = _kernel.CreateFileW
    _create.argtypes = (win.LPCWSTR, win.DWORD, win.DWORD, ct.c_void_p,
                        win.DWORD, win.DWORD, win.HANDLE)
    _create.restype = win.HANDLE
    _close = _kernel.CloseHandle
    _close.argtypes = (win.HANDLE,)
    _set = _kernel.SetFileInformationByHandle
    _set.argtypes = (win.HANDLE, ct.c_int, ct.c_void_p, win.DWORD)
    _DELETE, _WRITE = 0x10000, 0x40000000
    _SHARE_WRITE, _SHARE_DELETE = 2, 4
    _CREATE_NEW, _OPEN_EXISTING = 1, 3
    _FILE_DISPOSITION_INFO, _FILE_RENAME_INFO_EX = 4, 22

    def _open(path, access, share, disposition=_OPEN_EXISTING):
        # FILE_FLAG_OPEN_REPARSE_POINT: never follow a substituted link.
        h = _create(str(path), access, share, None, disposition, 0x00200000, None)
        if h == ct.c_void_p(-1).value:
            raise ct.WinError(ct.get_last_error())
        return h

    class _RenameInfo(ct.Structure):
        _fields_ = [('flags', win.DWORD), ('root', win.HANDLE),
                    ('length', win.DWORD), ('name', win.WCHAR * 1)]

    def _replace_locked(source, target, release_name):
        # FileRenameInfoEx, REPLACE_IF_EXISTS | POSIX_SEMANTICS. A normal
        # MoveFileEx cannot replace a destination that still has an open handle.
        name = str(target.absolute()).encode('utf-16-le')
        # Win32 also scans for the terminating WCHAR. FileNameLength is
        # measured in bytes *excluding* that terminator, including surrogate pairs.
        buffer = ct.create_string_buffer(ct.sizeof(_RenameInfo) + len(name))
        info = _RenameInfo.from_buffer(buffer)
        info.flags, info.length = 0x1 | 0x2, len(name)
        ct.memmove(ct.addressof(buffer) + _RenameInfo.name.offset, name, len(name))
        handle = _open(source, _DELETE, 0)
        try:
            release_name()
            if not _set(handle, _FILE_RENAME_INFO_EX, buffer, ct.sizeof(buffer)):
                raise ct.WinError(ct.get_last_error())
        finally:
            _close(handle)
else:
    import fcntl


class OutputLock(AbstractContextManager):
    """Acquire synchronously. Ownership can then pass to the render thread."""

    def __init__(self, path, previous=None):
        self.path = Path(path)
        self.new = previous is None
        self.mark = self.name = self.data = None
        try:
            if os.name == 'nt':
                # Together these deny reads, writes, rename and deletion. Only
                # the name handle has to close for the final atomic exchange.
                self.name = _open(self.path, _DELETE, _SHARE_WRITE,
                                  _CREATE_NEW if self.new else _OPEN_EXISTING)
                self.data = _open(self.path, _WRITE, _SHARE_DELETE)
            else:
                flags = os.O_WRONLY | os.O_NOFOLLOW
                self.data = os.open(self.path, flags | (os.O_CREAT | os.O_EXCL if self.new else 0))
                fcntl.flock(self.data, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.mark = project._file_mark(self.path)
            if not self.mark or (not self.new and previous != self.mark):
                raise ValueError('目标文件已变化，未覆盖。请重新导出。')
        except BaseException as exc:
            self.close()
            if isinstance(exc, BlockingIOError) or getattr(exc, 'winerror', 0) in (32, 33):
                raise ValueError(f'「{self.path.name}」已被占用，请关闭使用它的程序或换个文件名。') from exc
            if isinstance(exc, PermissionError):
                raise ValueError(f'无法写入「{self.path.name}」，请检查文件和目录权限或换个位置。') from exc
            raise

    def _release_name(self):
        if self.name is not None:
            _close(self.name)
            self.name = None

    def _release_data(self):
        if self.data is not None:
            if os.name == 'nt':
                _close(self.data)
            else:
                os.close(self.data)
            self.data = None

    def publish(self, source):
        if self.data is None or project._file_mark(self.path) != self.mark:
            raise ValueError('目标文件已变化，未覆盖。请重新导出。')
        if os.name == 'nt':
            try:
                _replace_locked(source, self.path, self._release_name)
            except OSError as exc:
                # Older filesystems without FileRenameInfoEx. Release only at
                # commit, and never overwrite a late arrival on a new export.
                if exc.winerror not in (1, 50, 87):
                    raise
                self._release_name()
                self._release_data()
                if project._file_mark(self.path) != self.mark:
                    raise ValueError('目标文件已变化，未覆盖。请重新导出。') from exc
                if self.new:
                    self.path.unlink()
                    self.mark = None
                    source.rename(self.path)
                else:
                    source.replace(self.path)
        else:
            source.replace(self.path)
        self.mark = None

    def close(self):
        self._release_data()
        try:
            if self.new and self.name is not None:
                # Delete our empty placeholder by handle, never by a stale path.
                flag = win.BOOL(True)
                if _set(self.name, _FILE_DISPOSITION_INFO, ct.byref(flag), ct.sizeof(flag)):
                    self.mark = None
        finally:
            self._release_name()
        if self.new and self.mark:
            try:
                unchanged = project._file_mark(self.path) == self.mark
            except ValueError:  # Never clean up a link or other substitute.
                unchanged = False
            if unchanged:
                self.path.unlink(missing_ok=True)
        self.mark = None

    def __exit__(self, *exc):
        self.close()
