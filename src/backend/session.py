"""Own the database only while holding its project lock. Shared by both runtimes."""
import json, os, re, threading
from pathlib import Path
import disk_guard
from library import Library, MEDIA
from project import Project
import sequence, delivery

BUSY = ('录制中','识别中','校准中','等封装','排队')

def local_path(raw):
    p = Path(raw)
    if not p.is_absolute() or p.drive.startswith('\\') or ':' in str(p)[2:] or any(
        x.endswith((' ','.')) or Path(x).is_reserved() for x in p.parts[1:]
    ):
        raise ValueError('请选择本机绝对路径，不能使用网络路径、保留名称或特殊文件流')
    return p

def constrained(raw, roots, *, media=False):
    p = local_path(raw).resolve()
    if not any(p.is_relative_to(root) for root in roots):
        raise ValueError('超出授权目录。请在 MCP 配置中添加所需 --media-root 或使用工程内待导入目录')
    if media:
        if p.suffix.lower() not in MEDIA|sequence.IMAGE_EXT|sequence.AUDIO_EXT:
            raise ValueError('文件格式不受支持')
        if p.exists() and (not p.is_file() or p.stat().st_nlink!=1):
            raise ValueError('素材必须是常规文件，不能是硬链接')
    return p

def check_sources(db, roots):
    # Project files are local trusted data. A previously authorised desktop path
    # still requires a grant from this headless session before decoding it.
    paths = {row['path'] for row in db.query('select distinct path from files')}
    paths.update(json.loads(row['data'])['path'] for row in db.query('select data from assets'))
    for path in paths:
        try:constrained(path,roots,media=True)
        except ValueError:
            # The grant follows only this exact, fingerprinted library copy
            # of an authorised recording. It never grants the enclosing folder.
            import managed_media
            if not managed_media.trusted(path,roots):raise
    for row in db.query('select data from soundtracks'):
        m=json.loads(row['data'])
        if not re.fullmatch(r'[0-9a-f]{32}',m['id']) or m['ext'] not in sequence.AUDIO_EXT:
            raise ValueError('工程配乐索引异常')
        constrained(db.home/'音乐'/m['id']/('source'+m['ext']),[db.home],media=True)

class Session:
    def __init__(self, path, *, create=False, legacy=None, roots=None, frames=False):
        self.project = Project(path, create=create, legacy=legacy)
        self.offline = roots is not None
        self.closed = threading.Event()
        self.backup_lock = threading.Lock()
        self.db = None
        self.last_generation = -1
        try:
            self.db = db = Library(self.project.home,
                session={'agents':self.offline, 'frames':self.offline and frames,'shared':self.offline},offline=self.offline)
            db.project_id = self.project.id
            db.autopilot = self.offline
            if create and not legacy:
                import environment
                pref=environment.preferences()
                db.set_gap()
                db.setpref('mixDefaults',{k:pref[k] for k in ('musicGain','gameGain','fade')})
            if self.offline:
                check_sources(db, roots)
                db.archive_roots=tuple(roots)
            db.start()
            self.timer = threading.Thread(target=self.autosave, daemon=True)
            self.timer.start()
        except BaseException:
            if self.db:
                self.db.shutdown()
                self.db.db.close()
            self.project.close()
            raise

    def busy(self):
        with self.db.guard:
            if self.db.render and self.db.render['status']=='running':
                return '存在正在渲染的任务，请等待完成或使用 cancel_render'
            jobs = self.db.query('select id from files where status in (?,?,?,?,?) limit 1', *BUSY)
            if jobs:
                return '正在分析录像，请等待完成或使用 cancel_analysis'
            return ''

    def backup(self, force=True):
        with self.backup_lock:
            gen = self.db.generation
            if not force and self.last_generation == gen:
                return
            result = self.project.backup(self.db)
            self.last_generation = gen
            return result

    def autosave(self):
        while not self.closed.wait(180):
            try:
                self.backup(False)
            except Exception as exc:
                self.db.notice='自动备份失败 · '+str(exc)[:120]

    def close(self, *, cancel=True):
        if self.closed.is_set():
            return
        self.closed.set()
        self.timer.join()
        db=self.db
        try:
            if cancel:
                delivery.cancel(db)
            if hasattr(db,'renderWorker'):
                db.renderWorker.join()
            db.shutdown()
            try:
                self.backup(False)
            except disk_guard.DiskSpaceError:
                pass  # The committed project DB is intact. Skip the extra copy.
        finally:
            try:
                with db.guard:
                    db.db.close()
            finally:
                self.project.close()
