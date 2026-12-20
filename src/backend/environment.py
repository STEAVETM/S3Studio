"""Versioned local settings, separate from workspace data. No multimedia imports."""
import ctypes, json, os, sys, uuid
from pathlib import Path
ROOT = Path(__file__).resolve().parent
if __name__ == '__main__':
    sys.path.insert(0, str(ROOT))
import analysis_devices

VERSION = '2.0.32'
WEAPON_PRESETS = ('射击枪','爆破枪','滚筒','笔刷','蓄力狙击枪','泼桶','旋转枪','机动枪','伞','猎鱼弓','刮水刀','中刷','其他')
RESERVED_WEAPONS = ('武器待确认','待确认','全部武器')
GAME_MODES = ('塔楼','鱼虎','区域','蛤蜊','占地','祭典','三色')

def media_name(value,default):
    """Validate a display label. Never use this label as the file's path."""
    if not isinstance(value,str):raise ValueError('请输入素材名称')
    if value==default:return default
    if not 0<len(value.strip())<=160 or any(ord(c)<32 or 0xd800<=ord(c)<=0xdfff for c in value):
        raise ValueError('名称需要 1 至 160 个字符，不能包含控制字符')
    return value.strip()

def _weapon_options(saved):
    # A missing key means pre-feature defaults. An explicit [] means none.
    custom=[]
    values=saved.get('customWeapons',[])
    if isinstance(values,list):
        for name in values:
            if (isinstance(name,str) and name and name==name.strip() and name.isprintable()
                    and len(name.encode('utf-16-le',errors='surrogatepass'))<=64
                    and name not in WEAPON_PRESETS+RESERVED_WEAPONS and name not in custom):
                custom.append(name)
                if len(custom)==64:break
    selected=saved.get('enabledWeapons')
    if not isinstance(selected,list):selected=WEAPON_PRESETS
    enabled=[name for name in (*WEAPON_PRESETS,*custom) if name in selected]
    return dict(customWeapons=custom,enabledWeapons=enabled)

def confirm_weapon(value):
    if not isinstance(value,str) or (value and value not in preferences()['enabledWeapons']):
        raise ValueError('该武器标签未启用，请在首选项中勾选后重试')
    return value

def confirm_mode(value):
    if not isinstance(value,str) or (value and value not in preferences()['enabledModes']):
        raise ValueError('该模式标签未启用，请在首选项中勾选后重试')
    return value

def home():
    return Path(os.environ.get('S3STUDIO2_HOME') or Path(os.environ['LOCALAPPDATA'])/'S3Studio2').resolve()

def preferences():
    media = home()/'Media' if os.environ.get('S3STUDIO2_HOME') else Path.home()/'Videos'/'S3 Studio Media'
    default = dict(workspace=str(Path.home()/'Documents'/'S3 Studio Projects'),
                   sharedFolder=str(media),sharedIndex=str(home()/'Shared'),autoArchive=True,diskReserveGB=8,
                   analysisDevice=analysis_devices.default_device(),
                   gap=5.0,gameGain=.22,musicGain=.8,fade=.35,renderResolution=1080,renderFps=60,mask='smart',
                   enabledModes=list(GAME_MODES),**_weapon_options({}))
    path=home()/'Preferences.json'
    try:
        if path.stat().st_size>262144:return default
        saved=json.loads(path.read_text(encoding='utf-8-sig'))
        if not isinstance(saved,dict):return default
        if type(saved.get('autoArchive')) is bool:default['autoArchive']=saved['autoArchive']
        default['analysisDevice']=analysis_devices.selected(saved.get('analysisDevice'))
        reserve=saved.get('diskReserveGB')
        if type(reserve) is int and 0<=reserve<=1024:default['diskReserveGB']=reserve
        for k in ('workspace','sharedFolder','sharedIndex'):
            v=saved.get(k)
            if isinstance(v,str) and Path(v).is_absolute() and len(v)>3 and not v.startswith('\\') and '..' not in Path(v).parts:
                default[k]=v
        for k,lo,hi in [('gap',.5,12),('gameGain',0,1),('musicGain',0,1),('fade',0,10)]:
            v=saved.get(k)
            if type(v) in (int,float) and lo<=v<=hi:default[k]=v
        if saved.get('profile')=='sample':default.update(renderResolution=720,renderFps=30)
        for field, choices in [('renderResolution',(480,720,1080)),('renderFps',(30,60))]:
            if type(saved.get(field)) is int and saved[field] in choices:default[field]=saved[field]
        if saved.get('mask') in ('smart','strict','off'):default['mask']=saved['mask']
        default.update(_weapon_options(saved))
        selected=saved.get('enabledModes')
        if isinstance(selected,list):
            default['enabledModes']=[mode for mode in GAME_MODES if mode in selected]
    except (ValueError,OSError):pass
    return default

def shared_index():
    return Path(preferences()['sharedIndex'])

def running():
    if os.name == 'nt':
        create = ctypes.WinDLL('kernel32', use_last_error=True).CreateMutexW
        create.restype = ctypes.c_void_p
        if not create(None, False, r'Local\S3Studio2Running'):
            raise ctypes.WinError(ctypes.get_last_error())
        # Shared named handle lives until the process exits. Do not acquire it.
        check = ctypes.WinDLL('kernel32', use_last_error=True).OpenMutexW
        check.restype = ctypes.c_void_p
        handle = check(0x100000, False, r'Local\S3Studio2Migrating')
        if handle:
            ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(handle))
        if handle or (home()/'MigrationPending.json').exists():
            raise RuntimeError('位置迁移尚未完成，请先在桌面端处理。')

def write_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name('.'+uuid.uuid4().hex+'.tmp')
    try:
        with temp.open('x',encoding='utf-8') as f:
            json.dump(obj, f, ensure_ascii=False, allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)

def config(workspace=None, media=(), frames=False, modes=('desktop','headless')):
    exe = str(Path(sys.executable).with_name('python.exe'))
    server = ROOT/('mcp_server.pyc' if __file__.endswith('.pyc') else 'mcp_server.py')
    opts = ['-I','-B','-X','utf8',str(server),'--mode']
    clients = {}
    def encode(value):
        return json.dumps(value,ensure_ascii=False)
    stanzas = []
    for mode in modes:
        name = 's3studio2_'+mode
        args = opts+[mode]
        if mode == 'headless':
            args += ['--workspace',str(workspace or preferences()['workspace'])]
            for path in media:
                args += ['--media-root',str(path)]
            if frames:
                args += ['--allow-frames']
        clients[name] = dict(command=exe,args=args)
        stanzas.append('[mcp_servers.'+name+']\ncommand = '+encode(exe)+'\nargs = '+encode(args))
    return dict(toml='\n\n'.join(stanzas)+'\n',json=json.dumps({'mcpServers':clients},ensure_ascii=False,indent=2))

if __name__ == '__main__' and sys.argv[1:] == ['--analysis-devices']:
    print(json.dumps(analysis_devices.options()))
