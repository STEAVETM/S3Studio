"""Move only installer-owned HKCU paths and shortcuts. The caller coordinates rollback."""
import ctypes as ct
import hashlib
import json
from pathlib import Path
import stat
from uuid import UUID, uuid4
import winreg

UNINSTALL = r'Software\Microsoft\Windows\CurrentVersion\Uninstall\S3Studio2'
PROJECT = r'Software\Classes\S3Studio2.Project'
HOST = 'S3Studio2.exe'
UNINSTALLER = 'Uninstall.exe'
GUARD = 'isolated.test'  # NSIS 2.0.30/31 skips per-user cleanup when this exists.
MIGRATION_VERSIONS = {'2.0.31': (2, 0, 31, 0), '2.0.32': (2, 0, 32, 0)}


def _file_version(path):
    """Read VS_FIXEDFILEINFO without loading or executing the application."""
    version = ct.WinDLL('version.dll', winmode=0x800)
    size = version.GetFileVersionInfoSizeW(str(path), None)
    if not 0 < size <= 1024 * 1024:
        raise ValueError('无法读取程序文件版本。')
    data = ct.create_string_buffer(size)
    words = ct.POINTER(ct.c_uint32)()
    length = ct.c_uint()
    if (not version.GetFileVersionInfoW(str(path), 0, size, data)
            or not version.VerQueryValueW(data, '\\', ct.byref(words), ct.byref(length))
            or length.value < 52 or not words or words[0] != 0xFEEF04BD):
        raise ValueError('程序版本资源无效。')
    return words[2] >> 16, words[2] & 65535, words[3] >> 16, words[3] & 65535


def require_version(root: Path, version: str, *, recovering=False, alternate=None):
    """Check the current user's installation independently of the standalone wizard."""
    if (not isinstance(version, str) or version not in MIGRATION_VERSIONS
            or _read(UNINSTALL, 'DisplayName') != 'S3 Studio 2'
            or _read(UNINSTALL, 'DisplayVersion') != version):
        raise ValueError('迁移工具仅支持正式安装的 S3 Studio 2.0.31 和 2.0.32。')
    registered = Path(_read(UNINSTALL, 'InstallLocation'))
    # Only automatic rollback or restoration of the retired source can see
    # registration on the opposite side of this journaled transaction.
    if registered != root and not (recovering and registered == alternate):
        raise ValueError('程序目录与当前账户注册的安装位置不一致。')
    _directory(root)
    _bytes(root / HOST)
    if _file_version(root / HOST) != MIGRATION_VERSIONS[version]:
        raise ValueError('S3 Studio 程序文件版本与注册版本不一致。')
    guard = _bytes(root / GUARD, optional=True)
    if recovering:
        # The journal separately binds the running directory to either side of
        # this transaction. The old host can already carry the rollback token.
        if guard is not None and (len(guard) != 32 or any(b not in b'0123456789abcdef' for b in guard)):
            raise ValueError('无法从测试安装目录恢复迁移。')
        return
    if guard is not None:
        raise ValueError('无法迁移测试安装或已停用的程序目录。')


def _fields(root):
    exe = root / HOST
    return {
        (PROJECT + r'\DefaultIcon', ''): f'"{exe}",0',
        (PROJECT + r'\shell\open\command', ''): f'"{exe}" "%1"',
        (UNINSTALL, 'DisplayIcon'): f'{exe},0',
        (UNINSTALL, 'UninstallString'): f'"{root / UNINSTALLER}"',
        (UNINSTALL, 'InstallLocation'): str(root),
    }


def _read(key, name):
    flags = winreg.KEY_QUERY_VALUE | winreg.KEY_WOW64_64KEY
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, flags) as handle:
        value, kind = winreg.QueryValueEx(handle, name)
    if kind != winreg.REG_SZ:
        raise ValueError('安装注册信息格式不正确。')
    return value


def _write(key, name, value):
    flags = winreg.KEY_SET_VALUE | winreg.KEY_WOW64_64KEY
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, flags) as handle:
        winreg.SetValueEx(handle, name, 0, winreg.REG_SZ, value)


def _registration(root, version):
    if (_read(UNINSTALL, 'DisplayName') != 'S3 Studio 2'
            or _read(UNINSTALL, 'DisplayVersion') != version):
        raise ValueError('当前账户未注册此版本的 S3 Studio。')
    values = []
    for key, expected in _fields(root).items():
        actual = _read(*key)
        if actual.casefold() != expected.casefold():
            raise ValueError('安装目录或工程关联与当前程序不一致。')
        values.append(actual)
    return values


def _shortcuts():
    # CSIDL_DESKTOPDIRECTORY and CSIDL_PROGRAMS, matching NSIS current-user scope.
    shell = ct.WinDLL('shell32.dll', winmode=0x800)
    paths = []
    for folder in (0x10, 0x02):
        value = ct.create_unicode_buffer(260)
        if shell.SHGetFolderPathW(None, folder, None, 0, value):
            raise OSError('无法定位当前用户的快捷方式目录。')
        paths.append(Path(value.value) / 'S3 Studio 2.lnk')
    return paths


def _notify():
    ct.WinDLL('shell32.dll', winmode=0x800).SHChangeNotify(0x08000000, 0, None, None)


def _link(path, target, *, create=False):
    """IShellLinkW + IPersistFile. Never resolve, invoke or run a shortcut."""
    ole = ct.WinDLL('ole32.dll', winmode=0x800)
    ptr, text, number = ct.c_void_p, ct.c_wchar_p, ct.c_int
    link, file = ptr(), ptr()

    def call(obj, index, types=(), *args):
        table = ct.cast(obj, ct.POINTER(ct.POINTER(ptr)))[0]
        method = ct.WINFUNCTYPE(ct.c_long, ptr, *types)(table[index])
        result = method(obj, *args)
        if result < 0:
            raise OSError('无法读取或写入快捷方式 ' + str(path))

    init = ole.CoInitializeEx(None, 2)
    if init < 0 and init != -2147417850:  # RPC_E_CHANGED_MODE already initialized
        raise OSError('无法初始化 Windows 快捷方式接口。')
    try:
        clsid = UUID('00021401-0000-0000-c000-000000000046').bytes_le
        iid = UUID('000214f9-0000-0000-c000-000000000046').bytes_le
        persist = UUID('0000010b-0000-0000-c000-000000000046').bytes_le
        if ole.CoCreateInstance(clsid, None, 1, iid, ct.byref(link)) < 0:
            raise OSError('无法创建 Windows 快捷方式对象。')
        call(link, 0, (ptr, ptr), persist, ct.byref(file))
        if create:
            call(link, 20, (text,), str(target))  # SetPath
            call(link, 9, (text,), str(target.parent))  # SetWorkingDirectory
            call(file, 6, (text, number), str(path), 1)  # Save
        else:
            call(file, 5, (text, number), str(path), 0)  # Load
            value, args = ct.create_unicode_buffer(32768), ct.create_unicode_buffer(32768)
            call(link, 3, (text, number, ptr, number), value, len(value), None, 4)  # RAWPATH
            call(link, 10, (text, number), args, len(args))
            # The shell expands 8.3 aliases (including Windows' default short TEMP).
            # Only canonicalize our validated expected path, never follow an arbitrary link target.
            expected = {target}
            if '~' in str(target) and target.exists():
                _directory(target.parent)
                expected.add(target.resolve(strict=True))
            if Path(value.value) not in expected or args.value:
                raise ValueError('存在同名的其他快捷方式，请先移开它。')
    finally:
        if file:
            call(file, 2)
        if link:
            call(link, 2)
        if init >= 0:
            ole.CoUninitialize()


def _directory(path, *, missing=False):
    if (not path.is_absolute() or len(path.drive) != 2 or path == Path(path.anchor)
            or any(part in ('.', '..') or part.endswith(('.', ' ')) or ':' in part
                   for part in path.parts[1:])
            or ct.WinDLL('kernel32.dll', winmode=0x800).GetDriveTypeW(path.anchor) not in (2, 3, 6)):
        raise ValueError('请选择本地磁盘上的独立文件夹。')
    for part in (*reversed(path.parents), path):
        try:
            info = part.lstat()
        except FileNotFoundError:
            if missing:
                return
            raise
        if not stat.S_ISDIR(info.st_mode) or info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError('目录包含链接或重解析点 ' + str(part))


def _bytes(path, *, optional=False):
    _directory(path.parent)
    try:
        info = path.lstat()
    except FileNotFoundError:
        if optional:
            return None
        raise
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT or info.st_size > 16 << 20):
        raise ValueError('文件异常或含有链接 ' + str(path))
    return path.read_bytes()


def _executables(root):
    return [hashlib.sha256(_bytes(root / name)).hexdigest() for name in (HOST, UNINSTALLER)]


def _paths(old, new, backup, *, recovering=False):
    for root in (old, new, backup):
        # Recovery only compares destination strings. A detached destination drive
        # must not prevent us restoring the original install and its shortcuts.
        if not recovering or root != new:
            _directory(root, missing=root != old)
        for other in (old, new, backup):
            if root != other and root.is_relative_to(other):
                raise ValueError('程序、目标和备份目录不能互相包含。')
    if len({old, new, backup}) != 3:
        raise ValueError('请选择不同的程序、目标和备份目录。')
    return backup / 'windows'


def prepare(old: Path, new: Path, backup: Path, version: str):
    """Verify registration before copying. Save exact strings and shortcut bytes."""
    folder = _paths(old, new, backup)
    require_version(old, version)
    before = _registration(old, version)
    links = _shortcuts()
    data = dict(old=str(old), new=str(new), version=version, registration=before, files=_executables(old),
                links=list(map(str, links)), token=uuid4().hex, hashes=[])
    folder.mkdir(parents=True)
    for index, path in enumerate(links):
        content = _bytes(path, optional=True)
        if content is not None:
            _link(path, old / HOST)
            (folder / f'old{index}.lnk').write_bytes(content)
        data['hashes'].append(hashlib.sha256(content).hexdigest() if content is not None else None)
    with (folder / 'state.json').open('x', encoding='utf8') as stream:
        json.dump(data, stream, ensure_ascii=False)


def _load(old, new, folder, version):
    data = json.loads(_bytes(folder / 'state.json'))
    if (data.get('version') != version or data['old'] != str(old) or data['new'] != str(new)
            or data['links'] != list(map(str, _shortcuts())) or data['files'] != _executables(old)
            or len(data['registration']) != len(_fields(old)) or len(data['hashes']) != 2
            or UUID(data['token']).hex != data['token']):
        raise ValueError('安装备份与当前迁移不匹配。')
    for actual, expected in zip(data['registration'], _fields(old).values()):
        if actual.casefold() != expected.casefold():
            raise ValueError('注册表备份与原安装位置不符。')
    return data


def _original(folder, index, data, old):
    checksum = data['hashes'][index]
    if checksum is None:
        return None
    path = folder / f'old{index}.lnk'
    content = _bytes(path)
    if hashlib.sha256(content).hexdigest() != checksum:
        raise ValueError('快捷方式备份校验失败。')
    _link(path, old / HOST)
    return content


def _replace(path, expected, content):
    if _bytes(path, optional=True) != expected:
        raise ValueError('快捷方式已被其他程序修改。')
    if content is None:
        path.unlink()
        return
    temp = path.with_name(f'.{uuid4().hex}.tmp')
    stream = temp.open('xb')
    try:
        with stream:
            stream.write(content)
        if expected is None:
            temp.rename(path)
        else:
            temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def apply(old: Path, new: Path, backup: Path, version: str):
    """Switch after copying. The caller must call restore on failure."""
    folder = _paths(old, new, backup)
    require_version(old, version)
    data = _load(old, new, folder, version)
    if (_registration(old, version) != data['registration'] or _executables(new) != data['files']
            or _bytes(new / GUARD, optional=True) is not None):
        raise ValueError('复制后的程序或原安装注册信息校验失败。')
    changes = []
    for index, path in enumerate(_shortcuts()):
        before = _original(folder, index, data, old)
        if _bytes(path, optional=True) != before:
            raise ValueError('快捷方式在复制期间已更改。')
        staged = folder / f'new{index}.lnk'
        if _bytes(staged, optional=True) is not None:
            raise ValueError('快捷方式暂存文件已存在。')
        _link(staged, new / HOST, create=True)
        _link(staged, new / HOST)
        changes.append((path, before, _bytes(staged)))
    # Prevent the retained NSIS uninstaller from deregistering the new installation.
    _replace(old / GUARD, None, data['token'].encode('ascii'))
    for path, before, after in changes:
        _replace(path, before, after)
    for (key, value), before in zip(_fields(new).items(), data['registration']):
        if _read(*key) != before:
            raise ValueError('安装注册信息在迁移期间发生变化。')
        _write(*key, value)
    _registration(new, version)
    _notify()


def restore(old: Path, new: Path, backup: Path, version: str):
    """Undo only values and files written by this transaction, including partial apply."""
    folder = _paths(old, new, backup, recovering=True)
    require_version(old, version, recovering=True, alternate=new)
    marker = old / GUARD
    guard = _bytes(marker, optional=True)
    if guard is None:
        return
    data = _load(old, new, folder, version)
    if guard != data['token'].encode('ascii'):
        raise ValueError('原程序停用标记不属于本次迁移。')
    errors = []
    for (key, after), before in reversed(list(zip(_fields(new).items(), data['registration']))):
        try:
            current = _read(*key)
            if current == after:
                _write(*key, before)
            elif current != before:
                raise ValueError('安装注册信息已由其他程序修改。')
        except (ValueError, OSError) as exc:
            errors.append(str(exc))
    for index, path in enumerate(_shortcuts()):
        try:
            before = _original(folder, index, data, old)
            if _bytes(path, optional=True) != before:
                _replace(path, _bytes(folder / f'new{index}.lnk'), before)
        except (ValueError, OSError) as exc:
            errors.append(str(exc))
    _notify()
    if errors:
        raise OSError('\n'.join(errors))
    _registration(old, version)
    marker.unlink()
