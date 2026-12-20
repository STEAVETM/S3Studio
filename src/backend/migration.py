"""Offline relocation coordinator. Only the explicit desktop migration wizard invokes this."""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import time
import uuid

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import environment
import migration_refs as refs
import migration_windows as windows

KEYS = ('app', 'workspace', 'sharedFolder', 'sharedIndex')
LABEL = dict(zip(KEYS, ('应用程序', '项目目录', '素材库', '素材索引')))
SIDE = ('-wal', '-journal', '-shm')
CHUNK = 4 << 20
PENDING = 'MigrationPending.json'


def _digest(file):
    with file.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def _inside(a, b):
    return a == b or b in a.parents


def _linked(st):
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _regular(path):
    st = path.lstat()
    if _linked(st) or not stat.S_ISREG(st.st_mode):
        raise ValueError('不支持链接或特殊文件，请检查 ' + str(path))
    return st.st_size, st.st_mtime_ns, st.st_dev, st.st_ino


def _folder(path):
    for parent in (*reversed(path.parents), path):
        try:
            st = parent.lstat()
        except FileNotFoundError:
            if parent == Path(path.anchor):
                raise ValueError('找不到磁盘，请先连接原磁盘。' + str(parent))
            break
        if _linked(st) or not stat.S_ISDIR(st.st_mode):
            raise ValueError('请选择实际文件夹，不能使用链接或普通文件。' + str(parent))
    return path


def _path(value):
    if not isinstance(value, str) or not re.match(r'^[A-Za-z]:[\\/]', value):
        raise ValueError('请填写本机磁盘上的绝对路径。')
    value = value.replace('/', '\\').rstrip('\\')
    path = Path(value)
    if (not path.name or len(value) > 220 or any(p in ('.', '..') or not p or
            p.endswith(('.', ' ')) or Path(p).is_reserved() or re.search(r'[<>:"|?*\x00-\x1f]', p)
            for p in value[3:].split('\\'))):
        raise ValueError('请选择有效文件夹，不可使用磁盘根目录或过长路径。' + value)
    if os.name == 'nt' and ctypes.windll.kernel32.GetDriveTypeW(str(path.anchor)) not in (2, 3, 6):
        raise ValueError('请选择可用的本地磁盘。' + str(path.anchor))
    return _folder(path)


def _scan(root):
    if not root.exists():
        return
    stack = [root]
    while stack:
        parent = stack.pop()
        for child in sorted(parent.iterdir()):
            st = child.lstat()
            if _linked(st):
                raise ValueError('目录包含链接，未开始复制。' + str(child))
            if stat.S_ISDIR(st.st_mode):
                stack.append(child)
                yield child, None
            else:
                yield child, _regular(child)


def _settings(home):
    p = home/'Preferences.json'
    if not p.exists():
        return {}
    if _regular(p)[0] > 262144:
        raise ValueError('首选项文件过大，未更改设置。')
    fields = json.loads(p.read_text('utf-8-sig'))
    if not isinstance(fields, dict):
        raise ValueError('无法读取首选项，已停止迁移。')
    return fields


def _check_capacity(needs, reserve):
    devices = {}
    for folder, count in needs.items():
        ancestor = next(p for p in (folder, *folder.parents) if p.is_dir())
        bucket = devices.setdefault(ancestor.stat().st_dev, [ancestor, 0])
        bucket[1] += count
    for folder, count in devices.values():
        free = shutil.disk_usage(folder).free
        if free < count + reserve * (1 << 30):
            raise ValueError(f'{folder.anchor} 可用 {free/(1<<30):.2f} GB，需复制及暂存 '
                             f'{count/(1<<30):.2f} GB，并保留 {reserve} GB。')


def _copy(source, dest, signature, update=lambda n: None):
    if _regular(source) != signature:
        raise ValueError('源文件已变化，请重新检查。' + str(source))
    dest.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    with source.open('rb') as f, dest.open('xb') as g:
        while block := f.read(CHUNK):
            g.write(block)
            digest.update(block)
            update(len(block))
        g.flush()
        os.fsync(g.fileno())
    os.utime(dest, ns=(source.stat().st_atime_ns, signature[1]))
    if (_regular(source) != signature or _regular(dest)[:2] != signature[:2] or
            _digest(dest) != digest.hexdigest()):
        raise IOError('副本校验失败，请检查文件和目标磁盘。' + str(source))
    return digest.hexdigest()


def _install_file(source, dest):
    # Keep the original until its verified replacement is ready on the same volume.
    _folder(dest.parent)
    temp = dest.with_name('.s3-' + uuid.uuid4().hex + '.tmp')
    try:
        _copy(source, temp, _regular(source))
        os.replace(temp, dest)
    finally:
        temp.unlink(missing_ok=True)


def _sidecars(path):
    if path.suffix.lower() == '.db':
        for suffix in SIDE:
            yield Path(str(path) + suffix)


def _save(path, obj):
    temp = path.with_name('.s3-' + uuid.uuid4().hex + '.tmp')
    try:
        with temp.open('x', encoding='utf8') as f:
            json.dump(obj, f, ensure_ascii=False, allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def _ref_files(roots, home):
    for kind in (*KEYS[1:], 'home'):
        root = home if kind == 'home' else roots[kind]
        if root.is_dir():
            for path in refs.discover(root, kind):
                if not _inside(path, root) or '..' in path.parts:
                    raise ValueError('意外的文件位置。')
                _folder(path.parent)
                yield path


class Plan:
    def __init__(self, target, progress, *, installed, version, home=None, roots=None):
        windows.require_version(installed, version)
        self.installed, self.version = installed, version
        self.home = home or environment.home()
        _folder(self.home)
        if (self.home/PENDING).exists():
            raise ValueError('检测到尚未完成的迁移，请先恢复。')
        self.saved = _settings(self.home)
        if roots is None:
            config = environment.preferences()
            roots = {k: _path(self.saved.get(k, config[k])) for k in KEYS[1:]}
            roots['app'] = installed
        if roots['app'] != installed:
            raise ValueError('程序位置与本机安装目录不一致。')
        self.roots = roots
        self.target = {k: _path(target[k]) for k in KEYS}
        self.moves = {k: new for k, new in self.target.items() if roots[k] != new}
        if not self.moves:
            raise ValueError('请至少更改一个目标位置。')
        self.mapping = {str(roots[k]): str(v) for k, v in self.moves.items()}
        self.progress = progress
        self.entries = {}
        self.records = {}
        self.count = self.size = 0
        self.summary = {}
        self.reserve = self.saved.get('diskReserveGB', 8)
        if type(self.reserve) is not int or not 0 <= self.reserve <= 1024:
            self.reserve = 8
        self.fingerprint = hashlib.sha256()
        self.track((version, roots, self.target, self.saved))
        for key, dest in self.moves.items():
            src = roots[key]
            if dest.exists() and any(dest.iterdir()):
                raise ValueError('目标文件夹已有内容，请选择空文件夹。' + str(dest))
            if key == 'app' and len(str(dest)) > 150:
                raise ValueError('程序目录过长，请选择更短的路径。')
            for item in [self.home, *roots.values(), *(v for k,v in self.moves.items() if k != key)]:
                if _inside(dest, item) or _inside(item, dest):
                    raise ValueError('各目标位置必须独立，不能与现有目录重叠。' + str(dest))
            if _inside(self.home, src) or any(
                    _inside(src, p) or _inside(p, src) for k,p in roots.items() if k != key):
                raise ValueError('原目录互相嵌套，无法安全拆分。' + str(src))
            self.track((key, dest.exists(), src.exists()))
        progress(0, '正在核对工程和文件数量…')
        self.refs = list(dict.fromkeys(_ref_files(roots, self.home)))
        self.projects = sum(1 for f in self.refs if f.name == 'library.db')
        needs = {}
        for key, dest in self.moves.items():
            data = self.entries[key] = {}
            subtotal = 0
            for path, sig in _scan(roots[key]):
                relative = path.relative_to(roots[key])
                if path.name == 'isolated.test' and key == 'app':
                    raise ValueError('请从已注册的正式安装位置迁移应用程序。')
                if len(str(dest/relative)) >= 259:
                    raise ValueError('目标路径过长，请缩短目录名。' + str(relative))
                if path.name.endswith('.db-shm'):
                    continue
                data[relative] = sig
                self.track((relative, sig))
                if sig is not None:
                    subtotal += sig[0]
                    self.count += 1
            needs[dest] = subtotal
            self.size += subtotal
            self.summary[key] = subtotal
        for path in self.refs + [self.home/'Preferences.json']:
            if self.moved(path) != path:
                continue
            self.records[path] = {}
            for file in (path, *_sidecars(path)):
                sig = _regular(file) if file.exists() else None
                self.records[path][file] = sig
                self.track((file, sig))
                if sig:
                    needs[self.home] = needs.get(self.home, 0) + 2*sig[0]
                    needs[file.parent] = max(needs.get(file.parent, 0), sig[0])
        _check_capacity(needs, self.reserve)

    def moved(self, path):
        for k, dest in self.moves.items():
            if _inside(path, self.roots[k]):
                return dest/path.relative_to(self.roots[k])
        return path

    def track(self, value):
        self.fingerprint.update((repr(value)+'\n').encode('utf8'))

    def info(self):
        return dict(size=self.size, files=self.count, projects=self.projects,
                    sizes=self.summary, token=self.fingerprint.hexdigest())

    def run(self):
        windows.require_version(self.installed, self.version)
        stamp = time.strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex
        backup = self.home/'Migrations'/stamp
        _folder(backup)
        backup.mkdir(parents=True)
        app = 'app' in self.moves
        if app:
            windows.prepare(self.installed, self.moves['app'], backup, self.version)
        done = 0
        tick = 0
        copies = {}

        def advance(n):
            nonlocal done, tick
            done += n
            if time.monotonic() - tick >= .25:
                tick = time.monotonic()
                self.progress(min(82, int(done * 82 / max(self.size, 1))), '正在复制并校验 · ' + LABEL[key])

        for key, dest in self.moves.items():
            src = self.roots[key]
            _folder(dest)
            # Only create new files, never merge with an existing tree. Keep originals
            # intact even if power is lost during the copy or the destination detaches.
            dest.mkdir(parents=True, exist_ok=True)
            if any(dest.iterdir()):
                raise ValueError('目标已被占用。' + str(dest))
            for relative, sig in self.entries[key].items():
                path = dest/relative
                if sig is None:
                    path.mkdir()
                else:
                    _copy(src/relative, path, sig, advance)
                    copies[path] = _regular(path)

        def verify_targets():
            for folder in self.moves.values():
                _folder(folder)
                for file, sig in _scan(folder):
                    if sig is not None and sig != copies.get(file):
                        raise ValueError('目标副本已被更改。' + str(file))
            for file, sig in copies.items():
                if _regular(file) != sig:
                    raise ValueError('目标文件已变化。' + str(file))

        self.progress(83, '正在备份工程与素材库索引…')
        working = {}
        for index, (source, group) in enumerate(self.records.items()):
            for file, sig in group.items():
                dest = backup/'working'/str(index)/file.name
                if file == source:
                    working[source] = dest
                if sig and not file.name.endswith('.db-shm'):
                    _copy(file, dest, sig)
        verify_targets()
        staged = {f: working.get(f, self.moved(f)) for f in self.refs}
        catalog = self.roots['sharedIndex']/'catalog.db'
        projects = [(src, dst) for src, dst in staged.items() if src.name == 'library.db']
        plan = refs.prepare(staged.get(catalog), self.mapping, projects)
        changes = []
        updates = 0
        for i, file in enumerate(sorted(staged, key=lambda p: (p != catalog, p.suffix.lower() != '.db'))):
            self.progress(84 + i*9//max(1, len(staged)), '正在校验数据库与更新引用…')
            count = refs.rewrite(staged[file], plan)
            updates += count
            if file not in working:
                copies[staged[file]] = _regular(staged[file])
                for aux in _sidecars(staged[file]):
                    if aux.exists():
                        if _regular(aux)[0] != 0:
                            raise ValueError('索引日志尚未合并。')
                        copies[aux] = _regular(aux)
                    else:
                        copies.pop(aux, None)
            if count and file in working:
                changes.append(file)
        prefs = self.home/'Preferences.json'
        if any(k != 'app' for k in self.moves):
            changed = dict(self.saved)
            changed.update({k: str(p) for k,p in self.moves.items() if k != 'app'})
            working[prefs].parent.mkdir(parents=True, exist_ok=True)
            _save(working[prefs], changed)
            changes.append(prefs)

        # Reject concurrent edits, including new or replaced files and WAL changes.
        for key in self.moves:
            current = {path.relative_to(self.roots[key]): sig for path, sig in _scan(self.roots[key])
                       if not path.name.endswith('.db-shm')}
            if current != self.entries[key]:
                raise ValueError('复制期间原目录发生变化，未切换设置。' + str(self.roots[key]))
        if set(self.refs) != set(_ref_files(self.roots, self.home)):
            raise ValueError('工程或索引列表已变化，请重新检查。')
        for group in self.records.values():
            for path, sig in group.items():
                if (_regular(path) if path.exists() else None) != sig:
                    raise ValueError('复制期间文件已变化，未切换设置。' + str(path))

        self.progress(94, '正在核对配置并保存恢复记录…')
        journal = dict(stamp=stamp, version=self.version, host=str(self.installed),
                       app=[str(self.installed), str(self.moves['app'])] if app else [],
                       files=[])
        for i, source in enumerate(changes):
            for file, sig in self.records[source].items():
                if file != source and not sig:
                    continue
                orig = backup/'original'/str(i)/file.name
                before = _copy(file, orig, sig) if sig else None
                after = _digest(working[source]) if file == source else None
                journal['files'].append(dict(path=str(file), index=i, before=before, after=after))
        pending = self.home/PENDING
        _save(backup/'plan.json', journal)
        windows.require_version(self.installed, self.version)
        verify_targets()
        _save(pending, journal)
        # No live files have changed yet. If an external process wrote between
        # backup and journal creation, abandon the switch without restoring stale data.
        try:
            for group in self.records.values():
                for file, sig in group.items():
                    if (_regular(file) if file.exists() else None) != sig:
                        raise ValueError('准备切换时原文件已变化。' + str(file))
        except BaseException:
            pending.unlink()
            raise
        try:
            for file in changes:
                for member, sig in self.records[file].items():
                    if (_regular(member) if member.exists() else None) != sig:
                        raise ValueError('原文件已在其他窗口中变更。' + str(member))
                for aux in _sidecars(file):
                    if self.records[file][aux]:
                        aux.unlink()
                _install_file(working[file], file)
            if app:
                self.progress(98, '正在更新应用入口和快捷方式…')
                verify_targets()
                windows.require_version(self.installed, self.version)
                windows.apply(self.installed, self.moves['app'], backup, self.version)
            pending.unlink()
        except BaseException:
            recover(self.home, self.installed, self.version, automatic=True)
            raise
        self.progress(100, '迁移完成')
        return dict(backup=str(backup), updates=updates, changedApp=app)


def recover(home, installed, version, *, automatic=False):
    """Undo an incomplete switch. Do not overwrite files changed after migration."""
    pending = home/PENDING
    _regular(pending)
    journal = json.loads(pending.read_bytes())
    host = Path(journal['host'])
    app = list(map(Path, journal['app']))
    if (journal.get('version') != version or (app and (len(app) != 2 or app[0] != host))
            or installed not in (app or [host])):
        raise ValueError('请使用与迁移记录对应的正式版本和安装目录进行恢复。')
    windows.require_version(installed, version, recovering=bool(app),
                            alternate=app[1] if automatic and app else None)
    if not re.fullmatch(r'[0-9]{8}-[0-9]{6}-[0-9a-f]{32}', journal['stamp']):
        raise ValueError('迁移记录无效。')
    backup = _folder(home/'Migrations'/journal['stamp'])
    if (backup/'plan.json').read_bytes() != pending.read_bytes():
        raise ValueError('恢复记录不一致，请保留备份。')
    changes = []
    for row in journal['files']:
        target = Path(row['path'])
        index = row['index']
        if (not target.is_absolute() or '..' in target.parts or type(index) is not int or index < 0
                or not re.fullmatch(r'Preferences\.json|RecentProjects\.json|交付\.json|工程快照\.json|'
                                    r'(?:library|studio-[^\\/]+|catalog)\.db(?:-wal|-shm|-journal)?', target.name, re.I)):
            raise ValueError('无法识别恢复记录，已保留备份。')
        _folder(target.parent)
        current = _digest(target) if target.exists() and _regular(target) else None
        if current == row['before']:
            continue
        if current != row['after']:
            raise ValueError('文件已由其他程序更改，无法回退。' + str(target))
        original = backup/'original'/str(index)/target.name
        if row['before'] and (_digest(original) != row['before'] or not _regular(original)):
            raise ValueError('原配置备份校验失败。' + str(original))
        changes.append((target, original if row['before'] else None))
    if app:
        windows.restore(*app, backup, version)
    for target, original in changes:
        if original:
            _install_file(original, target)
        elif target == home/'Preferences.json':
            target.unlink()
        else:
            raise ValueError('不允许清除已有文件。')
    pending.unlink()
    return dict(backup=str(backup))


def main():
    def send(**fields):
        print(json.dumps(fields), flush=True)

    try:
        if os.name == 'nt' and __name__ == '__main__':
            # Keep both lifetime guards if the parent is interrupted mid-copy.
            create = ctypes.WinDLL('kernel32', use_last_error=True).CreateMutexW
            create.restype = ctypes.c_void_p
            for name in (r'Local\S3Studio2Migrating', r'Local\S3Studio2Running'):
                if not create(None, False, name):
                    raise ctypes.WinError(ctypes.get_last_error())
                if ctypes.get_last_error() != 183:
                    raise ValueError('请使用独立迁移工具启动。')
        request = json.loads(sys.stdin.buffer.readline(16384).decode('utf8'))
        installed = _path(request.get('installed'))
        version = request.get('version')
        if request.get('recover') is True:
            result = recover(environment.home(), installed, version)
        else:
            plan = Plan(request['target'], lambda n, msg: send(progress=n, message=msg),
                        installed=installed, version=version)
            if request.get('current') and any(
                    Path(request['current'][k]) != plan.roots[k] for k in KEYS):
                raise ValueError('当前配置与显示的位置不一致，请重新打开迁移工具核对。')
            if request.get('token'):
                if request['token'] != plan.info()['token']:
                    raise ValueError('文件或设置已变化，请重新检查迁移计划。')
                result = plan.run()
            else:
                result = plan.info()
        send(result=result)
    except Exception as ex:
        send(error=str(ex) or '迁移未完成，请检查存储位置。')
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
