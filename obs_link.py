"""Optional localhost-only OBS v5 output notifications. Never change OBS settings."""
import base64, hashlib, time, threading, queue, json, ctypes, os
from pathlib import Path
import websocket
def b64(s):
    return base64.b64encode(hashlib.sha256(s.encode()).digest()).decode()
def identify(hello,pwd):
    ident={'rpcVersion':1,'eventSubscriptions':64}
    auth=hello.get('authentication')
    if auth:ident['authentication']=b64(b64(pwd+auth['salt'])+auth['challenge'])
    return {'op':1,'d':ident}
class Link:
    def __init__(self,db):
        self.db=db;self.cmd=queue.Queue();self.version=0
        self.port=4455;self.password='';self.chapters=False;self.thread=None
        db.onkill=self.onkill
    def configure(self,enabled,port,password,chapters):
        if not 1<=int(port)<=65535:raise ValueError('端口无效')
        self.version+=1;self.port=int(port);self.password=password if enabled else ''
        self.chapters=bool(enabled and chapters);self.cmd=queue.Queue()
        self.db.obs={'status':'连接中'} if enabled else {}
        if enabled:
            self.thread=threading.Thread(target=self.run,args=(self.version,),daemon=True);self.thread.start()
    def onkill(self,i,t):
        s=self.db.obs
        if self.chapters and s.get('chapter') and s.get('active') and not s.get('paused') and abs(s.get('elapsed',0)-t)<4:
            self.cmd.put((time.monotonic(),i,t))
    def handle(self,d):
        typ=d.get('eventType','');obj=d.get('eventData',{});s=self.db.obs
        if typ=='RecordStateChanged':s['active']=obj.get('outputActive',False)
        if typ=='RecordFileChanged':s['split']=True
        if typ not in ('ReplayBufferSaved','RecordFileChanged','RecordStateChanged'):return
        path=obj.get('savedReplayPath') or obj.get('newOutputPath') or obj.get('outputPath')
        if path and self.db.watch:
            path=Path(path).resolve()
            if path.parent==self.db.directory.resolve() and path.is_file():
                self.db.enqueue(path,typ=='RecordFileChanged')
    def run(self,version):
        def running():return version==self.version and not self.db.stopping.is_set()
        while running():
            ws=None
            try:
                ws=websocket.create_connection('ws://127.0.0.1:'+str(self.port),timeout=3,http_no_proxy=['127.0.0.1'])
                hello=json.loads(ws.recv())
                if hello['op']!=0:raise ValueError()
                if not running():return
                ws.send(json.dumps(identify(hello['d'],self.password)))
                if json.loads(ws.recv())['op']!=2:raise ValueError()
                if not running():return
                s=self.db.obs={'status':'已连接','active':False,'chapter':False}
                ws.settimeout(.22)
                seq=0
                def ask(k,**data):
                    nonlocal seq
                    seq+=1
                    ws.send(json.dumps({'op':6,'d':{'requestType':k,'requestId':str(seq),'requestData':data}}))
                ask('GetVersion');poll=0;last=time.monotonic()
                while running():
                    now=time.monotonic()
                    if now-last>6:raise TimeoutError
                    if now-poll>=.5:ask('GetRecordStatus');poll=now
                    if self.chapters and s.get('active') and not s.get('paused') and not s.get('split') and not self.cmd.empty():
                        when,i,t=self.cmd.get()
                        if now-when<2 and abs(s.get('elapsed',0)-t)<4:
                            ask('CreateRecordChapter',chapterName='KILL · '+str(round(t,1))+'s')
                    try:msg=json.loads(ws.recv())
                    except websocket.WebSocketTimeoutException:continue
                    if not running():return
                    last=time.monotonic()
                    d=msg['d']
                    if msg['op']==5:self.handle(d)
                    if msg['op']!=7:continue
                    res=d.get('responseData',{});k=d.get('requestType')
                    if k=='GetVersion':s['chapter']='CreateRecordChapter' in res.get('availableRequests',[])
                    if k=='GetRecordStatus':
                        s.update(active=res.get('outputActive'),paused=res.get('outputPaused'),elapsed=res.get('outputDuration',0)/1000)
                        if not s['active']:s['split']=False
                    if k=='CreateRecordChapter' and not d['requestStatus']['result']:
                        self.chapters=False;s['status']='文件不支持章节，已停用章节'
            except Exception:
                if running():self.db.obs={'status':'未连接，检查端口和密码 · 自动重试'}
            finally:
                if ws:
                    try:ws.close(timeout=.2)
                    except Exception:pass
            if running():self.db.stopping.wait(4)
def register_hotkey(db):
    if os.name!='nt':return
    from ctypes import wintypes
    api=ctypes.windll.user32
    if not api.RegisterHotKey(None,1837,0x4003,0x78):return
    db.hotkey=True
    try:
        msg=wintypes.MSG()
        while not db.stopping.wait(.07):
            while api.PeekMessageW(ctypes.byref(msg),None,0x312,0x312,1):
                try:db.star()
                except ValueError:pass
    finally:api.UnregisterHotKey(None,1837);db.hotkey=False
