"""Discover only live consenting instances. A binding is never reassigned implicitly."""
import http.client, json, re
from pathlib import Path
import environment
KEY = re.compile(r'[a-f0-9]{32}')

class Desktop:
    def __init__(self):
        self.folder = environment.home()/'Instances'
        self.target = None

    @staticmethod
    def send(record, name, a, timeout=20):
        body=dict(name=name,arguments=a,instanceId=record['instanceId'],grant=record.get('grant'))
        c=http.client.HTTPConnection('127.0.0.1',record['port'],timeout=timeout)
        try:
            c.request('POST','/agent',json.dumps(body).encode(),{'X-Local-Key':record['token'],'Content-Type':'application/json'})
            res=c.getresponse()
            if res.status==403:raise ConnectionError('授权失效')
            obj=json.loads(res.read())
            # A successful job poll carries an error field even while running.
            if res.status>=400:raise ValueError(obj.get('error') or '窗口请求失败')
            return obj
        finally:c.close()

    def lookup(self,ident):
        if not KEY.fullmatch(ident):raise ValueError('实例编号无效')
        path=self.folder/(ident+'.json')
        record=json.loads(path.read_text(encoding='utf-8'))
        if (record.get('instanceId')!=ident or type(record.get('port'))!=int or
                not 0<record['port']<65536 or not re.fullmatch('[a-f0-9]{64}',record.get('token',''))):
            raise ValueError('实例记录无效')
        result=self.send(record,'_identify',{},timeout=2)
        if result['instanceId']!=ident:raise ValueError('实例已变化')
        record['grant']=result.pop('grant')
        return record,result

    def call(self,name,a):
        if name=='list_instances':
            items=[]
            for path in self.folder.glob('*.json'):
                try:items.append(self.lookup(path.stem)[1])
                except (OSError,KeyError,TypeError,ValueError,http.client.HTTPException):continue
            return dict(items=items,total=len(items),attached=self.target['instanceId'] if self.target else None)
        if name=='detach_instance':
            self.target=None
            return dict(detached=True)
        if name=='attach_instance':
            self.target=None
            try:self.target,result=self.lookup(a['instanceId'])
            except Exception as e:raise ValueError('窗口未开放协作、已关闭或实例编号无效。请重新 list_instances') from e
            return result
        if not self.target:raise ValueError('请先 list_instances 并显式 attach_instance')
        try:
            return self.send(self.target,name,a,300 if name in ('import_media','backup_project','project_health') else 30)
        except (OSError,json.JSONDecodeError,http.client.HTTPException) as e:
            self.target=None
            raise ValueError('连接已失效或请求超时。请显式重新绑定并检查工程状态，避免重复编辑') from e

    def close(self, **kwargs):
        self.target=None
