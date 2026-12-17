"""Offline v2.0.16 preview/export parity and composition checks. Pass the stage directory."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch


HERE = Path(__file__).resolve().parent
PAIRS = ('squidSpinReveal','filmDissolve','noiseDissolve','wipeDiagonal','blinds','checker',
         'radial','diamond','boxIris','splitVertical','pushUp','pushDown')


class Visual16(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global effects, keyframes, sequence, rv, np, cv2, production, av
        stage=Path(sys.argv[1]).resolve()
        cls.root=Path(cls.enterClassContext(tempfile.TemporaryDirectory(dir=stage.parent)))
        cls.enterClassContext(patch.dict(os.environ,S3STUDIO2_HOME=str(cls.root/'profile')))
        sys.path.insert(0,str(stage))
        from refine import np, cv2, av
        sys.path.insert(0,str(HERE))
        import effects, keyframes, sequence, render_video as rv, production

    def setUp(self):
        self.assets={}
        self.cancel=threading.Event()

    def clip(self,colour,track='V1',z=1,**kw):
        pixels=np.broadcast_to(np.uint8(colour),(90,160,len(colour))).copy()
        path=self.root/(str(len(self.assets))+'.png')
        fmt=cv2.COLOR_RGBA2BGRA if len(colour)==4 else cv2.COLOR_RGB2BGR
        path.write_bytes(cv2.imencode('.png',cv2.cvtColor(pixels,fmt))[1].tobytes())
        asset=sequence.probe(path)
        if track=='S1':asset['caption']=dict(text='测试',format={})
        self.assets[asset['id']]=asset
        return sequence.make(asset, track, z=z, **kw)

    def project(self,*clips):
        return sequence.layout(dict(clips=list(clips),muted=[],assets=list(self.assets.values())),self.assets)

    def frames(self,*clips,n=1):
        project=self.project(*clips)
        return list(rv.pictures(project,self.assets,(160,90),60,n,'off',self.cancel))

    def test_chroma_channels_alpha_and_order(self):
        bg=self.clip([255,0,0])
        fx=dict(id='chromaKey',enabled=True)
        top=self.clip([0,200,0,128],'V5',effects=[fx],brightness=15)
        np.testing.assert_array_equal(self.frames(bg,top)[0][45,80],[255,0,0])
        caption=self.clip([0,0,255,128],'S1')
        np.testing.assert_allclose(self.frames(bg,caption,top)[0][45,80],[127,0,128],atol=1)
        top.update(brightness=100,effects=[dict(fx,r=0,g=0,b=255)])
        np.testing.assert_allclose(self.frames(bg,caption,top)[0][45,80],[63,50,128],atol=1)
        top['effects']=[dict(fx,r=0,g=200,b=0,value=0,softness=0)]
        np.testing.assert_array_equal(self.frames(bg,top)[0][45,80],[255,0,0])
        for name,v in [('r',256),('softness',-1),('spill',101),('g',False)]:
            with self.assertRaises(ValueError):
                effects.validate_values([dict(fx,**{name:v})])

    def test_spill_and_colour_automation(self):
        params=dict(r=0,g=255,b=0,softness=15,spill=0)
        src=np.uint8([[[0,100,0,180],[240,20,0,127],[0,255,0,255]]])
        edge=rv._chroma(src,32,params)
        corrected=rv._chroma(src,32,dict(params,spill=100))
        self.assertTrue(0<edge[0,0,3]<180)
        np.testing.assert_array_equal(edge[:,:,3],corrected[:,:,3])
        self.assertLess(corrected[0,0,1],edge[0,0,1])
        np.testing.assert_array_equal(corrected[0,1],src[0,1])
        self.assertEqual(corrected[0,2,3],0)
        bg=self.clip([255,0,0])
        top=self.clip([0,0,255],'V2',effects=[dict(id='chromaKey',enabled=True,g=0)],
                      keyframes={'fx.chromaKey.b':[dict(t=0,value=0),dict(t=.5,value=255)]})
        frames=self.frames(bg,top,n=31)
        np.testing.assert_array_equal(frames[0][45,80],[0,0,255])
        np.testing.assert_array_equal(frames[-1][45,80],[255,0,0])

    def test_trigger_still_split_and_strength(self):
        name='fx.flash.trigger'
        fx=dict(id='flash',enabled=True,value=80)
        clip=self.clip([0,0,0],effects=[fx],keyframes={
            name:[dict(t=.25,value=100),dict(t=.5,value=50)]})
        frames=self.frames(clip,n=60)
        for i,expected in [(0,0),(14,0),(15,184),(20,46),(25,0),(29,0),(30,92),(40,0),(59,0)]:
            self.assertAlmostEqual(int(frames[i][10,10,0]),expected,delta=1)
        rhs=sequence.split(clip,.25)
        self.assertEqual(clip['keyframes'][name],[])
        self.assertEqual(rhs['keyframes'][name][0],dict(t=0,value=100))
        repeated=self.frames(clip,rhs,n=60)
        np.testing.assert_array_equal(frames,repeated)
        for v in [-1,101,True]:
            with self.assertRaises(ValueError):keyframes.validate_tracks({name:[dict(t=.1,value=v)]})
        with self.assertRaises(ValueError):keyframes.validate_tracks({'fx.blur.trigger':[]})

    def test_pair_progress_and_edges(self):
        a=np.full((180,320,3),[255,0,0],np.uint8)
        b=np.full_like(a,[0,0,255])
        for kind in PAIRS:
            self.assertNotIn(kind,effects.CENTERED)
            frames=[rv.transition(a,b,kind,i/10) for i in range(11)]
            np.testing.assert_array_equal(frames[0],a)
            np.testing.assert_array_equal(frames[-1],b)
            self.assertTrue(np.all(np.diff([f[:,:,2].mean() for f in frames])>0),kind)
            np.testing.assert_array_equal(frames[5],rv.transition(a,b,kind,.5))
            if kind!='filmDissolve':
                self.assertLessEqual(np.max(np.abs(frames[5].astype(int).sum(axis=2)-255)),1)
            if kind=='squidSpinReveal':
                self.assertTrue(100<frames[5][:,:,2].mean()<155)
                self.assertGreater(frames[5][90,160,0],240)
                self.assertGreater(frames[5][0,0,2],100)
        self.assertEqual(rv.transition(a,b,'filmDissolve',.5)[0,0,2],188)

    def test_encoded_squid_and_chroma(self):
        a=self.clip([255,0,0],z=.5)
        b=self.clip([0,0,255],z=.5,transition='squidSpinReveal',overlap=.4)
        screen=self.clip([0,255,0],'V3',z=.6,effects=[dict(id='chromaKey',enabled=True)])
        timeline=self.project(a,b,screen)
        path=production.run(timeline,self.root,'sample','off',self.cancel,lambda *_: None)
        with av.open(str(path)) as stream:
            frames=[f.to_ndarray(format='rgb24') for f in stream.decode(video=0)]
        self.assertEqual(len(frames),18)
        self.assertGreater(frames[0][:,:,0].mean(),240)
        self.assertGreater(frames[-1][:,:,2].mean(),240)
        self.assertTrue(100<frames[9][:,:,2].mean()<155)
        self.assertGreater(frames[9].astype(int).sum(axis=2).mean(),245)

    def test_stock_webm_decodes_alpha_and_exports_over_colour(self):
        base=self.clip([0,255,0],z=.4)
        overlays=[]
        expected=[]
        files=sorted((HERE/'stock'/'斯普拉遁 3').rglob('*.webm'))
        self.assertGreaterEqual(len(files),4)
        for i,path in enumerate(files[:4]):
            asset=sequence.probe(path)
            self.assertTrue(asset.get('alpha'))
            self.assets[asset['id']]=asset
            with av.open(str(path)) as movie:
                self.assertEqual(movie.streams.video[0].cctx.name,'vp9')
            # Allow the 60 fps entrance animation to settle before testing the opaque fill.
            t=.5 if asset['hasAudio'] else .25
            gen=rv._decode(asset,t,self.cancel)
            try:
                frame=next(rec[1] for rec in gen if rec[0]>=t-1e-6)
                self.assertEqual(frame.format.name,'yuva420p')
                rgba=frame.to_ndarray(format='rgba')
            finally:
                gen.close()
            alpha=rgba[:,:,3]
            self.assertEqual((int(alpha.min()),int(alpha.max())),(0,255))
            coverage=cv2.resize(alpha,(1280,720),interpolation=cv2.INTER_AREA)
            expected.append(coverage)
            overlays.append(sequence.make(asset,'V2',a=t,z=t+.1,at=.1*i))
        folder=self.root/'stock-export'
        folder.mkdir()
        path=production.run(self.project(base,*overlays),folder,'sample','off',self.cancel,lambda *_:None)
        with av.open(str(path)) as stream:
            frames=[f.to_ndarray(format='rgb24') for f in stream.decode(video=0)]
        self.assertEqual(len(frames),12)
        for i,alpha in enumerate(expected):
            frame=frames[3*i].astype(int)
            green=frame[:,:,1]-np.maximum(frame[:,:,0],frame[:,:,2])
            self.assertGreater(np.mean(green[alpha==0]),220)
            self.assertLess(np.mean(green[alpha==255]),150)

    def test_js_software_pixel_parity(self):
        # Test the public preview APIs against the export math. Supply only
        # raw ImageData; no DOM, screen, media player or audio device needed.
        script=r"""
        global.window={}
        require('./visual_fx.js')
        const K=require('./keyframes.js'),V=window.S3Visual
        const clip=JSON.parse(process.argv[1]),samples=[]
        for(let i=0;i<60;i++)samples.push(K.evaluate(clip,i/60).effects.map(f=>f.value))
        const pixels=new Uint8ClampedArray(256*4)
        for(let i=0;i<256;i++)pixels.set([0,i,0,193],4*i)
        V.apply({getImageData:()=>({data:pixels}),putImageData(){}},null,256,1,{id:'chromaKey'},32)
        const maps={}
        const src=n=>({getContext:()=>({getImageData:()=>({data:new Uint8ClampedArray(80*45*4).fill(n)})})})
        for(const name of V.paired){
          if(name.startsWith('push')||name==='squidSpinReveal')continue
          const ctx={save(){},restore(){},fillRect(){},putImageData(x){maps[name]=Array.from(x.data.filter((_,i)=>i%4===0))}}
          V.pair(ctx,src(0),src(255),80,45,name,.42)
        }
        console.log(JSON.stringify({samples,pixels:Array.from(pixels),maps}))
        """
        clip=dict(duration=1,effects=[dict(id=i,enabled=True) for i in effects.TRIGGER_IDS],keyframes={})
        for name in keyframes.TRIGGERS:
            clip['keyframes'][name]=[dict(t=.25,value=100),dict(t=.33,value=32)]
        clip['keyframes']['fx.shake.value']=[dict(t=0,value=20),dict(t=1,value=45)]
        data=json.loads(subprocess.check_output(['node','-e',script,json.dumps(clip)],cwd=HERE))
        samples=np.array([keyframes.strength(clip,fx,np.arange(60)/60) for fx in clip['effects']]).T
        np.testing.assert_allclose(data['samples'],samples,atol=1e-7)
        src=np.uint8([[[0,i,0,193] for i in range(256)]])
        raw=rv._chroma(src,32,dict(r=0,g=255,b=0,softness=15,spill=65))
        preview=np.array(data['pixels']).reshape(raw.shape)
        np.testing.assert_allclose(preview[:,:,3],raw[:,:,3],atol=1)
        visible=raw[:,:,3]>0
        np.testing.assert_allclose(preview[visible],raw[visible],atol=1)
        base=np.zeros((45,80,3),np.uint8)
        for kind,preview in data['maps'].items():
            expected=rv.transition(base,255-base,kind,.42)[:,:,0].ravel()
            np.testing.assert_allclose(preview,expected,atol=1,err_msg=kind)


if __name__=='__main__':
    unittest.main(argv=[sys.argv[0]],verbosity=2)
