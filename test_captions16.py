"""Offline tests using only temporary libraries and bundled stock art."""
import os, sys, tempfile, threading, unittest, shutil, base64
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

HERE=Path(__file__).resolve().parent
STAGE=Path(sys.argv.pop(1)).resolve() if len(sys.argv)>1 and Path(sys.argv[1]).is_dir() else HERE.parent/'work'/'v2016'/'stage'
sys.path.insert(0,str(STAGE))
from refine import cv2,np,av
sys.path.insert(0,str(HERE))
import agent_api,captions,effects,keyframes,library,sequence,toolkit,render_video,production
from refine import cv2,np,av

SRT='\ufeff1\r\n00:00:00,100 --> 00:00:00,300\r\n第一条\r\n多行字幕\r\n\r\n2\r\n00:00:00.300 --> 00:00:00.500\r\n第二条'

class CaptionTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(prefix='isolated-text-',dir=STAGE.parent)
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        env=patch.dict(os.environ,S3STUDIO2_HOME=str(self.root))
        env.start()
        self.addCleanup(env.stop)
        self.reopen()
        self.addCleanup(lambda:self.db.db.close())

    def reopen(self):
        if hasattr(self,'db'):self.db.db.close()
        self.db=library.Library(self.root/'Library',offline=True,session={'agents':True})
        self.db.autopilot=True

    def call(self,name,**kw):
        agent_api.validate('desktop',name,kw)
        agent_api.validate('headless',name,kw)
        return agent_api.invoke(SimpleNamespace(db=self.db),name,kw)

    def edit(self,*ops):
        return self.call('edit_fine',revision=self.call('get_fine')['revision'],title='测试标题',ops=list(ops))

    def test_stock(self):
        stock=HERE/'stock'
        if not stock.exists():stock=sequence.STOCK
        folder=self.root/'stock'
        sources=[]
        for item in (stock/'斯普拉遁 3').rglob('*.webm'):
            target=folder/item.relative_to(stock)
            target.parent.mkdir(parents=True,exist_ok=True)
            sources.append(shutil.copy2(item,target))
        self.assertGreaterEqual(len(sources),4)
        with patch.object(sequence,'STOCK',folder):
            items=sequence.import_local(self.db,sources)['assets']
            self.assertEqual(len(sequence.import_local(self.db,sources)['assets']),len(items))
        self.assertEqual(len(items),len(sources))
        self.assertTrue(all(m['alpha'] and m['rate']=='60/1' and not m['vfr'] for m in items))
        self.edit(*(dict(op='add',asset=m['id'],track='V2',at=sum(x['duration'] for x in items[:i])) for i,m in enumerate(items)))
        folder.rename(self.root/'detached')
        self.reopen()
        snap=sequence.view(self.db,private=True)
        for m in snap['assets']:
            self.assertEqual(sequence.check_file(m).parent,self.db.home/'内置素材')
            frames=render_video._decode(m,0,threading.Event())
            try:
                a=next(frames)[1].to_ndarray(format='bgra')[:,:,3]
                self.assertLess(a.min(),255)
                if '黑场' not in m['name']:
                    self.assertTrue(m['hasAudio'])
                    self.assertLess(a.max(),255)
                    settled=next(f for t,f,*_ in frames if t>=.5).to_ndarray(format='bgra')[:,:,3]
                    self.assertEqual(settled.max(),255)
                    self.assertGreater(settled.mean(),a.mean())
            finally:frames.close()
        self.assertEqual(len(snap['assets']),len(items))

    def test_preview(self):
        preview=sequence.change(self.db,dict(action='captionPreview',srt=SRT,track='S1'))
        self.assertEqual((preview['count'],preview['first'],preview['last']),(2,.1,.5))
        preview=cv2.imdecode(np.frombuffer(base64.b64decode(preview['image']),np.uint8),cv2.IMREAD_UNCHANGED)
        self.assertEqual(preview.shape,(432,768,4))
        self.assertGreater(cv2.boundingRect(preview[:,:,3])[1],310)
        self.assertFalse(self.call('list_assets')['total'])
        for font in ('Microsoft YaHei','SimHei','SimSun','KaiTi'):
            a=captions.raster(captions.definition('中文文字\n标题',dict(font=font,anchor='top',italic=True,
                    color='#ff0000',align='left',backgroundOpacity=50)))
            self.assertEqual(a.shape,(1080,1920,4))
            np.testing.assert_allclose(a[56,99],(27,18,16,128),atol=1)
            self.assertGreater((a[:,:,2]==255).sum(),100)
            self.assertLess(cv2.boundingRect(a[:,:,3])[1],80)

    def test_edit_history(self):
        first=self.edit(dict(op='text',track='V3',text='标题',at=.1,duration=.5),
                        dict(op='srt',srt=SRT,at=.2,format=dict(color='#ffee00')))
        clips=first['items']
        self.assertEqual(len(clips),3)
        a,b,c=clips
        self.assertEqual((a['track'],b['track'],c['track']),('V3','S1','S1'))
        self.assertEqual(b['caption']['text'],'第一条\n多行字幕')
        self.assertAlmostEqual(b['at'],.3)
        self.assertAlmostEqual(first['seconds'],.7)
        keys={'x':[{'t':0,'value':-20},{'t':1,'value':20}]}
        second=self.edit(dict(op='set',id=b['id'],keyframes=keys),
                         dict(op='text',id=b['id'],text='改名',format=dict(size=76)))
        self.assertEqual(second['items'][1]['keyframes'],keys)
        self.assertEqual(second['items'][1]['caption']['format']['color'],'#ffee00')
        self.assertNotEqual(second['items'][1]['asset'],b['asset'])
        self.assertEqual(second['items'][2],c)
        before=self.call('fine_history',revision=second['revision'],action='undo')
        self.assertEqual(before['items'],first['items'])
        self.call('fine_history',revision=before['revision'],action='redo')
        self.reopen()
        self.assertEqual(self.call('get_fine')['items'],second['items'])
        split=self.edit(dict(op='split',id=b['id'],time=.4))
        left,right=split['items'][1:3]
        self.assertEqual(left['caption'],right['caption'])
        self.assertAlmostEqual(left['keyframes']['x'][-1]['value'],0)
        self.assertAlmostEqual(right['keyframes']['x'][0]['value'],0)
        altered=self.edit(dict(op='text',id=right['id'],text='分割后单独编辑'))
        self.assertEqual(altered['items'][1]['caption']['text'],'改名')

    def test_invalid(self):
        text=dict(op='text',track='S1',text='测试')
        for bad in (dict(op='srt',srt=SRT.replace('00:00:00.300','00:00:00.150')),
                    dict(op='srt',srt='not an srt'),dict(text,format=dict(color='red')),
                    dict(text,format=dict(font='S3__missing_font')),dict(text,text=' '),
                    dict(text,track='V1'),dict(text,duration=0),dict(text,asset='bogus')):
            with self.assertRaises(ValueError):self.edit(bad)
        with self.assertRaises(ValueError):self.edit(text,text)
        self.assertEqual(self.call('get_fine')['version'],0)
        self.assertEqual(self.call('list_assets')['total'],0)
        self.db.autopilot=False
        with self.assertRaises(ValueError):self.edit(text)
        self.db.autopilot=True
        self.edit(dict(op='track',track='S1',lock=True))
        with self.assertRaises(ValueError):self.edit(text)
        self.assertFalse(list(self.root.rglob('*.png')))

    def test_rollback(self):
        original=sequence._register_file
        def fail(*args):
            original(*args)
            raise ValueError('模拟写入失败')
        with patch.object(sequence,'_register_file',side_effect=fail):
            with self.assertRaisesRegex(ValueError,'模拟写入失败'):self.edit(dict(op='srt',srt=SRT))
        self.assertFalse(list(self.root.rglob('*.png')))
        self.assertEqual(self.call('get_fine')['version'],0)
        self.assertFalse(self.call('list_assets')['total'])
        def revoke(*args):
            self.db.autopilot=False
            return b''
        with patch.object(captions,'png',side_effect=revoke):
            with self.assertRaisesRegex(ValueError,'全权'):self.edit(dict(op='srt',srt=SRT))
        self.assertFalse(list(self.root.rglob('*.png')))

    def test_trigger(self):
        name=next(n for n in keyframes.LIMITS if n.endswith('.trigger'))
        self.assertEqual(toolkit.KEYFRAMES['properties'][name]['minItems'],0)
        fx=dict(id=name.split('.')[1],enabled=True,value=70)
        clip=self.edit(dict(op='text',track='S1',text='触发',duration=1))['items'][0]
        op=dict(op='set',id=clip['id'],effects=[fx],keyframes={name:[]})
        empty=self.edit(op)['items'][0]
        self.assertEqual(keyframes.strength(empty,fx,.4),0)
        rows=[dict(t=t,value=50) for t in (.1,.5,.75)]
        self.edit(dict(op,keyframes={name:rows}))
        left,right=self.edit(dict(op='split',id=clip['id'],time=.5))['items']
        self.assertEqual([p['t'] for p in left['keyframes'][name]],[.2])
        self.assertEqual([p['t'] for p in right['keyframes'][name]],[0,.5])
        self.assertEqual(keyframes.strength(right,fx,0),35)
        self.assertEqual(keyframes.strength(right,fx,.45),0)

    def test_export(self):
        self.edit(dict(op='text',track='V5',text='文字',duration=.5,format=dict(color='#ff0000')),
                  dict(op='text',track='S1',text='文字',at=.1,duration=.2,
                       format=dict(color='#00ff00',anchor='middle',size=80,outline=4)))
        self.reopen()
        snap=sequence.view(self.db,private=True)
        path=production.run(snap,self.root,'sample','off',threading.Event(),lambda *a:None)
        with av.open(str(path)) as f:
            frames=[fr.to_ndarray(format='rgb24') for fr in f.decode(video=0)]
        self.assertEqual(len(frames),15)
        for i,pixels in enumerate(frames):
            active=1 if 3<=i<9 else 0
            self.assertGreater((pixels[:,:,active]>200).sum(),200)
            self.assertLess((pixels[:,:,1-active]>200).sum(),100)
        self.edit(dict(op='track',track='S1',mute=True))
        snap=sequence.view(self.db,private=True)
        frames=render_video.pictures(snap,{m['id']:m for m in snap['assets']},(640,360),30,10,'off',threading.Event())
        self.assertTrue(all(fr[:,:,1].max()<100 for fr in frames))

if __name__=='__main__':unittest.main(verbosity=2)
