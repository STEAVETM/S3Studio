"""Print or explicitly register desktop, headless, or both stdio MCP services in Codex."""
import argparse, json, shutil, subprocess, sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import environment

def main():
    p=argparse.ArgumentParser(description='S3 Studio 2 · 默认仅预览配置，指定 --apply 才会注册到本机 Codex')
    p.add_argument('--mode',choices=['headless','desktop','both'],default='both')
    p.add_argument('--workspace',type=Path,default=Path(environment.preferences()['workspace']))
    p.add_argument('--media-root',type=Path,action='append',default=[])
    p.add_argument('--allow-frames',action='store_true')
    p.add_argument('--apply',action='store_true')
    args=p.parse_args()
    if args.mode=='desktop' and (args.media_root or args.allow_frames):p.error('桌面协作的授权由窗口管理')
    from headless import Headless
    if args.mode!='desktop':
        Headless(args.workspace,args.media_root,args.allow_frames)
    modes=['desktop','headless'] if args.mode=='both' else [args.mode]
    conf=environment.config(args.workspace,args.media_root,args.allow_frames,modes)
    if not args.apply:
        print(conf['toml'])
        return
    codex=shutil.which('codex.exe')
    if not codex:
        raise SystemExit('未找到 codex.exe。可将以下内容合并到 Codex 的 config.toml。\n'+conf['toml'])
    servers=json.loads(conf['json'])['mcpServers']
    def registered():
        r=subprocess.run([codex,'mcp','list','--json'],capture_output=True,encoding='utf8',timeout=20,check=True)
        return {entry['name']:entry for entry in json.loads(r.stdout)}
    def matches(entry,desired):
        obj=entry.get('transport',{})
        return obj.get('command')==desired['command'] and obj.get('args')==desired['args']
    current=registered()
    for name,value in servers.items():
        if name in current and not matches(current[name],value):
            raise SystemExit('保留已有的同名配置。请先在 Codex 中检查 '+name+' 的设置。没有添加服务。')
    for name,value in servers.items():
        if name in current:
            print('已存在相同配置 · '+name)
            continue
        subprocess.run([codex,'mcp','add',name,'--',value['command'],*value['args']],check=True,timeout=30)
        if not matches(registered().get(name,{}),value):
            raise SystemExit('请在 Codex 中核对实际保存的参数 · '+name)
        print('接入完成 · '+name)
    print('请在新的 Codex 会话中使用。')

if __name__=='__main__':main()
