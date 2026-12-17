"""Global defaults, old project adoption, instant regrouping and both MCP modes."""
import os,sys,json,tempfile
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
import app,agent_api,library,catalog

with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp)
    os.environ['S3STUDIO2_HOME']=tmp
    def load():
        db=app.db=library.Library(root/'project',session={'agents':True},offline=True)
        db.autopilot=True
        return db
    def change(value):
        (root/'Preferences.json').write_text(json.dumps(dict(gap=value,autoArchive=False)),encoding='utf8')
        return app.action(dict(op='defaults'))['gap']
    db=load()
    try:
        assert db.gap==5 and db.follow_gap
        db.write("insert into files values(?,?,?,?,?,?,?)",1,'t','stamp','已完成',99,json.dumps(dict(duration=99)),'')
        for t in (10,14.2,19.2,25,26,34):
            db.event(1,'kill',t,b=1,ev='slide')
        db.event(1,'star',35,b=1,ev='manual')
        db.event(1,'kill',36,b=2,ev='slide')
        def counts():return [x['count'] for x in catalog.contents(db)[1]]
        assert counts()==[3,2,1,0,1]
        for mode in ('desktop','headless'):
            args=dict(sort='kills')
            agent_api.validate(mode,'find_clips',args)
            assert [x['count'] for x in agent_api.invoke(SimpleNamespace(db=db),'find_clips',args)['items']]==[3,2,1,1,0]
        assert change(4.5)==4.5 and counts()==[2,1,2,1,0,1]
        app.action(dict(op='gap',value='4'))
        assert counts()==[1,1,1,2,1,0,1]
        change(6)
        db.db.close()
        db=load()
        assert db.gap==4 and not db.follow_gap
        app.action(dict(op='gap',follow=True))
        assert db.gap==6 and db.follow_gap and counts()==[5,1,0,1]
        change(5)
        assert counts()==[3,2,1,0,1]
        for saved,expected in ((4,5),(3,3)):
            db.write("delete from preferences where key='followGap'")
            db.setpref('gap',saved)
            db.db.close()
            db=load()
            assert db.gap==expected and db.follow_gap==(saved==4)
        print('PASS 5s inclusive, boundary, global update, explicit 4s override, reopen, adoption, both MCP modes')
    finally:db.db.close()
