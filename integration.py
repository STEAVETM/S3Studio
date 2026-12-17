"""Read an installed OBS Studio profile without changing its files."""
import os, configparser, threading
from pathlib import Path

lock=threading.Lock()

def _root():
    root=os.getenv('APPDATA')
    if not root:raise ValueError('无法定位 OBS 配置，请在录制设置中手动选择录像目录。')
    return Path(root)/'obs-studio'

def _output(root):
    def read(path):
        cfg=configparser.ConfigParser(interpolation=None,strict=False)
        cfg.read(path,encoding='utf-8-sig')
        return cfg
    for ini in ['user.ini','global.ini']:
        name=read(root/ini).get('Basic','ProfileDir',fallback='')
        if name and Path(name).name==name and name not in ('.','..'):break
    else:raise ValueError('未找到 OBS 配置。请自行安装并启动一次 OBS Studio，保存录制设置后重试，或手动选择录像目录。')
    p=read(root/'basic'/'profiles'/name/'basic.ini')
    adv=p.get('Output','Mode',fallback='Simple').lower()=='advanced'
    section='AdvOut' if adv else 'SimpleOutput'
    if adv and p.get(section,'RecType',fallback='Standard')!='Standard':raise ValueError('自定义 FFmpeg 输出请手动指定目录')
    return p,section,adv

def _format(p,section):
    return p.get(section,'RecFormat2',fallback='') or p.get(section,'RecFormat',fallback='未知')

def compatibility():
    """Read only the active profile. Never send its path or other profile values to the UI."""
    try:
        p,section,adv=_output(_root())
        fmt=_format(p,section).strip().lower()
        encoder=p.get(section,'RecEncoder',fallback='').lower()
        audio=p.get(section,'RecAudioEncoder',fallback='').lower()
        if not encoder or encoder=='none' or (not adv and p.get(section,'RecQuality',fallback='Stream')=='Stream'):
            encoder=p.get(section,'Encoder' if adv else 'StreamEncoder',fallback='').lower()
            audio=p.get(section,'AudioEncoder' if adv else 'StreamAudioEncoder',fallback=audio).lower()
    except (KeyError,OSError,UnicodeError,ValueError,configparser.Error):
        return dict(format='未检测到标准配置',support='unknown')
    names={'hybrid_mp4':'混合 MP4','fragmented_mp4':'碎片化 MP4','mp4':'普通 MP4','mkv':'MKV',
           'mov':'MOV','fragmented_mov':'碎片化 MOV','hybrid_mov':'混合 MOV','flv':'FLV',
           'mpegts':'MPEG-TS','ts':'MPEG-TS'}
    if fmt not in names:return dict(format='未识别的格式',support='unknown')
    if fmt not in ('hybrid_mp4','fragmented_mp4'):support='after'
    elif (any(x in encoder for x in ('hevc','h265','av1','x265')) or
          any(x in audio for x in ('opus','pcm','alac','flac'))):support='codec'
    else:support='live'
    return dict(format=names[fmt],support=support)

def existing():
    p,section,adv=_output(_root())
    dest=p.get(section,'RecFilePath' if adv else 'FilePath',fallback='').replace('\\\\','\\')
    if not dest or not Path(dest).is_absolute() or not Path(dest).is_dir():raise ValueError('找不到录制目录，请在设置中选择')
    return Path(dest),_format(p,section)

def setup(db,mode):
    if not lock.acquire(False):raise ValueError('正在配置，请稍候')
    try:
        if mode!='existing':raise ValueError('请先在电脑上自行安装 OBS Studio，再选择「接入本机 OBS」。')
        folder,fmt=existing()
        if not folder.is_dir() or not folder.is_absolute():raise ValueError('指定录制位置不可用')
        with db.guard:
            if db.query("select id from files where status='录制中'"):raise ValueError('正在录制，暂时不能切换目录')
            if not db.pref('beforeOBS'):db.setpref('beforeOBS',dict(folder=str(db.directory),watch=db.watch))
            for k,v in [('directory',str(folder)),('watch',True),('obsMode',mode),('format',fmt)]:db.setpref(k,v)
            db.directory=folder;db.watch=True;db.reset_watch()
        return dict(folder=str(folder),format=fmt)
    finally:lock.release()

def restore(db):
    with db.guard:
        prev=db.pref('beforeOBS')
        if not prev:raise ValueError('没有可还原的设置')
        if db.query("select id from files where status='录制中'"):raise ValueError('请在停录后再还原')
        db.directory=Path(prev['folder']);db.watch=prev['watch'];db.reset_watch()
        for k,v in [('directory',str(db.directory)),('watch',db.watch),('beforeOBS',None),('obsMode',''),('format','')]:db.setpref(k,v)
    return {}
