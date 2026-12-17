"""Standalone public media window. No project, OBS worker, agent grant or editor instance."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import argparse,os,secrets,threading,uuid
import app,environment

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--ready',type=Path,required=True)
    parser.add_argument('--parent',type=int,required=True)
    parser.add_argument('--smoke',action='store_true')
    args=parser.parse_args()
    if args.ready.exists():raise ValueError('临时握手文件已存在')
    try:
        environment.running()
        app.db=None
        with app.LocalServer(('127.0.0.1',0),app.Handler) as server:
            app.server=server
            server.standalone=True
            server.address='127.0.0.1:'+str(server.server_port)
            server.url='http://'+server.address
            server.token=secrets.token_hex(24)
            server.ticket=secrets.token_hex(32)
            server.stopkey=secrets.token_hex(32)
            server.cookie='s3_library_'+uuid.uuid4().hex
            server.cookievalue=secrets.token_hex(32)
            # No alternate POST credentials or project services exist in this host.
            server.dock=server.agent=object()
            data=dict(app='library',url=server.url+'/?ticket='+server.ticket,origin=server.url,
                      shutdownUrl=server.url+'/shutdown',shutdownKey=server.stopkey)
            if args.smoke:data['uiKey']=server.token
            environment.write_json(args.ready,data)
            if args.parent!=os.getpid():threading.Thread(target=app.watch_parent,args=(args.parent,server),daemon=True).start()
            try:server.serve_forever(.2)
            finally:server.finish_requests()
    except Exception as exc:
        if not args.ready.exists() and not getattr(getattr(app,'server',None),'ticket',None):
            environment.write_json(args.ready,dict(error=str(exc)[:300]))
        raise

if __name__=='__main__':main()
