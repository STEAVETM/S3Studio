"""Project media availability, using only a generated WAV in an isolated profile."""
from pathlib import Path
import os,sys,tempfile,wave,hashlib,threading
stage=Path(sys.argv[1]).resolve()
sys.path.insert(0,str(stage))

def expect_error(fn,text):
    try:fn()
    except ValueError as exc:
        assert text in str(exc),exc
        return
    raise AssertionError('Expected '+text)

def run(home):
    os.environ['S3STUDIO2_HOME']=str(home)
    import app,sequence,delivery
    original=home/'take.wav'
    moved=home/'moved.wav'
    def sound(path,amp):
        with wave.open(str(path),'wb') as f:
            f.setparams((1,2,48000,0,'NONE',''))
            f.writeframes(amp.to_bytes(2,'little')*96000)
    sound(original,123)
    digest=hashlib.sha256(original.read_bytes()).digest()
    def open_db():
        app.db=app.Library(home/'project',offline=True,session={'agents':False})
        return app.db
    db=open_db()
    def change(action,**kw):
        return sequence.change(db,dict(action=action,revision=sequence.view(db)['revision'],**kw))
    try:
        sequence.change(db,dict(action='open'))
        a=sequence.import_local(db,[original])['assets'][0]
        ident=a['id']
        add=dict(op='add',asset=ident,track='A2',a=.125,z=1.75,at=0,reverse=True,gain=-9,
                 effects=[dict(id='highPass',enabled=True,value=120)],
                 keyframes={'gain':[dict(t=0,value=-9),dict(t=1,value=-3)]})
        before=change('edit',title='两段原声',ops=[add,dict(add,at=3)])
        def ensure(why):
            p=change('get')
            assert (p['assets'][0].get('offline') or '')==why,p['assets'][0]
            assert before['clips']==p['clips'] and p['version']==before['version']
            return p
        def export():
            return delivery.start(db,dict(timeline='fine',revision=before['revision'],mask='off',profile='sample'))
        change('binRemove',asset=ident)
        ensure('已从项目移除')
        expect_error(export,'素材缺失')
        expect_error(lambda:sequence.asset_path(db,ident),'素材缺失')
        db.db.close()
        db=open_db()
        ensure('已从项目移除')
        change('binRestore',asset=ident)
        ensure('')
        assert original.exists()
        print('PASS removal, two retained clips, keyframes, restart, export guard and recovery')
        original.rename(moved)
        ensure('文件不存在')
        export()
        db.renderWorker.join(12)
        assert db.render['status']=='error' and '素材缺失' in db.render['message'],db.render
        sound(original,456)
        ensure('文件已变化')
        d=dict(asset=ident,revision=before['revision'])
        expect_error(lambda:sequence.relink(db,d,[original]),'不匹配')
        sequence.relink(db,d,[moved])
        ensure('')
        assert sequence.asset_path(db,ident)==moved
        assert digest==hashlib.sha256(moved.read_bytes()).digest()
        assert hashlib.sha256(original.read_bytes()).digest()!=digest
        db.db.close()
        db=open_db()
        ensure('')
        assert sequence.asset_path(db,ident)==moved
        print('PASS missing/changed file, reject wrong media, persist correct relink with original edits')
    finally:db.db.close()

with tempfile.TemporaryDirectory(dir=stage.parent) as tmp:run(Path(tmp))
