"""Offline audio signal, crop and encoded movie checks on isolated fixtures."""
import copy
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from fractions import Fraction
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import wave


def fx(name, value=None, enabled=True):
    item = dict(id=name, enabled=enabled)
    if value is not None:
        item['value'] = value
    return item


def points(*pairs):
    return [dict(t=t, value=v) for t, v in pairs]


class AudioCrop(unittest.TestCase):
    def test_capture_jitter_does_not_drop_samples_but_gaps_remain(self):
        # A short game capture with jitter within one packet, followed by
        # a real 100 ms recording gap. Use distinct sample values for each
        # packet so both dropped and inserted samples are observable.
        tbase = Fraction(1,48000)
        stamps = [0,1440,2400,3360,4320,5280,6240,7200,8160,9600,10240+4800]
        frames = []
        for i,pts in enumerate(stamps):
            frame=ra.audio_frame(np.full((2,1024),(i+1)/16,np.float32),pts)
            frames.append(frame)
        stream=SimpleNamespace(cctx=SimpleNamespace(name='aac'),start_time=0,time_base=tbase)
        streams=SimpleNamespace(audio=[stream],video=[stream])
        source=SimpleNamespace(streams=streams,demux=lambda _: [SimpleNamespace(decode=lambda:frames)])
        from contextlib import nullcontext
        with patch.object(ra.av,'open',return_value=nullcontext(source)):
            out=np.concatenate(list(ra._source(self.movie,0,11*1024+4800,threading.Event())),axis=1)
        np.testing.assert_array_equal(out[0,:10240],np.repeat(np.arange(1,11)/16,1024))
        self.assertFalse(out[:,10240:15040].any())
        self.assertTrue((out[:,15040:]==11/16).all())

    @classmethod
    def setUpClass(cls):
        global av, cv2, np, production, sequence, rv, ra
        stage = Path(sys.argv[1]).resolve()
        scratch = Path(sys.argv[2]).resolve()
        scratch.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=scratch)
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.enterClassContext(patch.dict(os.environ, S3STUDIO2_HOME=str(cls.root/'config')))
        sys.path.insert(0, str(stage))
        from refine import av, cv2, np
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import production, sequence, render_video as rv, render_audio as ra
        movie = cls.root/'white.mp4'
        subprocess.run([str(stage/'bin/ffmpeg.exe'), '-v', 'error', '-nostdin',
                        '-f', 'lavfi', '-i', 'color=c=white:s=320x180:r=30:d=1',
                        '-f', 'lavfi', '-i', 'sine=f=440:r=48000:d=1', '-c:v', 'libx264',
                        '-threads', '1', '-c:a', 'aac', str(movie)], check=True)
        cls.movie = sequence.probe(movie)
        cls.red = cls.image('red', (0,0,255))
        cls.blue = cls.image('blue', (255,0,0,128))
        cls.constant = cls.audio('constant', np.tile([24576,12288], (48000,1)))
        phase = np.arange(48000)/48000 * math.tau
        cls.tone = cls.audio('tone', np.column_stack([np.sin(1000*phase), np.sin(2000*phase)])*24576)

    @classmethod
    def image(cls, name, bgr):
        file = cls.root/(name+'.png')
        data = np.full((180,320,len(bgr)), bgr, np.uint8)
        file.write_bytes(cv2.imencode('.png', data)[1].tobytes())
        return sequence.probe(file)

    @classmethod
    def audio(cls, name, samples):
        file = cls.root/(name+'.wav')
        with wave.open(str(file),'wb') as f:
            f.setparams((2,2,48000,0,'NONE',''))
            f.writeframes(np.asarray(samples,'<i2').tobytes())
        return sequence.probe(file)

    def setUp(self):
        self.assets = {}
        self.cancel = threading.Event()

    def clip(self, asset, *stack, track='V1', **kw):
        self.assets[asset['id']] = asset
        return sequence.make(asset, track, effects=list(stack), z=1, **kw)

    def project(self, *clips, master=None):
        p = dict(clips=list(clips), assets=list(self.assets.values()), muted=[])
        if master is not None:
            p['masterLimiter'] = dict(enabled=True, value=master)
        return sequence.layout(p, self.assets)

    def pictures(self, *clips, count=1):
        return list(rv.pictures(self.project(*clips),self.assets,(320,180),60,count,'off',self.cancel))

    def mix(self, *clips, master=None, size=800):
        blocks = ra.mix_blocks(self.project(*clips, master=master),self.assets,size,48000//size,self.cancel)
        return np.hstack(list(blocks))

    def test_crop_four_edges_mirror_and_no_automatic_zoom(self):
        for stack, x, y in (([],40,18), ([fx('flipH'),fx('flipV')],80,36)):
            clip = self.clip(self.red,*stack,cropLeft=12.5,cropRight=25,cropTop=10,cropBottom=20)
            out = self.pictures(clip)[0]
            reference = np.zeros_like(out)
            reference[y:y+126,x:x+200,0] = 255
            np.testing.assert_array_equal(out,reference)
        empty = self.clip(self.red,cropLeft=56,cropRight=44)
        self.assertFalse(self.pictures(empty)[0].any())

    def test_overlay_alpha_and_animated_crop_on_still(self):
        base = self.clip(self.red)
        tracks = {'cropLeft':points((0,0),(.5,50)), 'cropBottom':points((0,0),(1,20))}
        top = self.clip(self.blue,fx('blur',50),track='V2',keyframes=tracks)
        frames = self.pictures(base,top,count=31)
        np.testing.assert_array_equal(frames[0][80,10],[127,0,128])
        np.testing.assert_array_equal(frames[-1][80,159],[255,0,0])
        np.testing.assert_array_equal(frames[-1][80,160],[127,0,128])
        np.testing.assert_array_equal(frames[-1][162,210],[255,0,0])
        top['cropRight'] = 60
        np.testing.assert_array_equal(self.pictures(base,top,count=31)[-1],self.pictures(base)[0])

    def test_crop_held_video_frame_before_scale_and_translation(self):
        pose = dict(sequence.IDENTITY,t=0,scale=50,x=10)
        layer = self.clip(self.movie,fx('flipH'),keys=[pose],
                          keyframes={'cropLeft':points((0,0),(1/60,50))})
        a,b = self.pictures(layer,count=2)
        self.assertGreater(a[90,220,0],240)
        self.assertFalse(b[90,220].any())
        self.assertGreater(b[90,160,0],240)
        self.assertFalse(a[20,160].any())

    def test_butterworth_response_and_state_continuity(self):
        t = np.arange(48000)/48000
        for high in (True,False):
            for hz in (120,1000,6000):
                data = np.tile(np.sin(math.tau*hz*t).astype('float32'),(2,1))
                out = ra._Biquad(high).apply(data,True,1000)
                ratio = math.tan(math.pi*hz/48000)/math.tan(math.pi*1000/48000)
                expected = 1/math.sqrt(1+ratio**(-4 if high else 4))
                self.assertAlmostEqual(float(np.sqrt(np.mean(out[0,12000:]**2)*2)),expected,places=6)
            enabled = (t<.25) | (t>=.5)
            f = 120+650*t if high else 2000+16000*t
            whole = ra._Biquad(high).apply(data,enabled,f)
            filt = ra._Biquad(high)
            split = np.hstack([filt.apply(data[:,i:i+311],enabled[i:i+311],f[i:i+311])
                               for i in range(0,48000,311)])
            np.testing.assert_array_equal(whole,split)
            np.testing.assert_array_equal(whole[:,12000:24000],data[:,12000:24000])

    def test_width_and_enabled_sample_automation(self):
        tracks = {'fx.stereoWidth.value':points((0,0),(1,200)),
                  'fx.stereoWidth.enabled':points((0,1),(.25,0),(.5,1))}
        clip = self.clip(self.constant,fx('stereoWidth',enabled=False),track='A3',keyframes=tracks)
        out = self.mix(self.clip(self.red),clip)
        t = np.arange(48000)/48000
        side = .1875*np.where((t>=.25)&(t<.5),1,t*2)
        np.testing.assert_allclose(out,[.5625+side,.5625-side],atol=1e-7)

    def test_commentary_suppression_keeps_stereo_difference_and_length(self):
        # Load the bundled worker beside the tested build, even when the test
        # normally imports the editable renderer sources first.
        from unittest.mock import patch
        import voice_remove
        with patch.object(voice_remove,'ROOT',Path(sys.argv[1]).resolve()):
            plain=self.mix(self.clip(self.red),self.clip(self.tone,track='A2'))
            for effect in (fx('vocalRemoval',0),fx('vocalRemoval',enabled=False)):
                np.testing.assert_array_equal(self.mix(self.clip(self.red),self.clip(self.tone,effect,track='A2')),plain)
            curves={'fx.vocalRemoval.enabled':points((0,1),(.5,0)), 'fx.vocalRemoval.value':points((0,10),(.4,100))}
            out=self.mix(self.clip(self.red),self.clip(self.tone,fx('vocalRemoval'),track='A2',keyframes=curves))
            np.testing.assert_array_equal(out[:,24000:],plain[:,24000:])
            np.testing.assert_allclose(out[0]-out[1],plain[0]-plain[1],atol=2e-7)

    def test_processing_order_ignores_effect_insertion_order_on_all_lanes(self):
        stack = [fx('highPass',500),fx('lowPass',3000),fx('stereoWidth',50),fx('limiter',-18)]
        tracks = {'fx.highPass.value':points((0,20),(1,1000)),
                  'fx.lowPass.value':points((0,20000),(1,1000)),
                  'fx.highPass.enabled':points((0,0),(.25,1))}
        for lane in ('V1','V2','V3','V4','V5','A2','A3'):
            def render(fxlist):
                clip = self.clip(self.movie,*fxlist,track=lane,gain=12,keyframes=tracks)
                return self.mix(clip) if lane=='V1' else self.mix(self.clip(self.red),clip)
            before = render(stack)
            after = render(stack[::-1])
            np.testing.assert_array_equal(before,after)
            self.assertAlmostEqual(float(abs(after).max()),10**(-18/20),places=6)

    def test_peaks_are_linked_and_lookahead_has_no_delay_or_packet_dependency(self):
        samples = np.tile(np.array([[.2],[.1]],np.float32),(1,48000))
        samples[0,800] = 2
        samples[1,-1] = -2
        def apply(size):
            chunks = (samples[:,i:i+size] for i in range(0,48000,size))
            return np.hstack(list(ra._limited(chunks,dict(enabled=True,value=-6))))
        out = apply(127)
        self.assertEqual(out.shape,samples.shape)
        for block in (800,1600,4096):
            np.testing.assert_allclose(apply(block),out,atol=1e-7)
        cap = 10**(-6/20)
        self.assertAlmostEqual(float(out[0,800]),cap,places=6)
        self.assertAlmostEqual(float(out[1,-1]),-cap,places=6)
        self.assertAlmostEqual(float(out[1,800]),.1*cap/2,places=6)
        self.assertAlmostEqual(float(out[1,560]),.1,places=6)
        self.assertAlmostEqual(float(out[1,680]),.1*(.5+cap/4),places=6)
        self.assertAlmostEqual(float(out[1,4640]),.1*(1-(1-cap/2)/math.e),places=6)
        first = list(ra._limited([samples[:,800:801]],dict(value=-6)))[0]
        self.assertAlmostEqual(float(first[0,0]),cap,places=6)

    def test_clip_limiter_after_gain_and_bus_after_unclipped_sum(self):
        floor = self.clip(self.red)
        tracks = {'fx.limiter.value':points((0,-3),(1,-18)),
                  'fx.limiter.enabled':points((0,0),(.25,1))}
        voice = self.clip(self.constant,fx('limiter',enabled=False),
                          track='A2',gain=6,keyframes=tracks)
        out = self.mix(floor,voice)
        self.assertEqual(float(out[0,:12000].min()),1.)
        cap = 10**((-3-15*np.arange(12000,48000)/48000)/20)
        self.assertTrue(np.all(out[0,12000:]<=cap+1e-6))
        self.assertTrue(np.all(out[0,12000:]>=.99*cap))
        a,b = (self.clip(self.constant,track=name) for name in ('A2','A3'))
        summed = self.mix(floor,a,b,master=-6)
        np.testing.assert_allclose(summed[0],10**(-6/20),atol=1e-6)
        np.testing.assert_allclose(summed[1],summed[0]*.5,atol=1e-6)

    def test_h264_aac_real_crop_and_master_limit(self):
        overlay = self.clip(self.movie,fx('flipH'),fx('lowPass'),track='V2',gain=-60,
                            keyframes={'cropLeft':points((0,0),(1,100))})
        voice = self.clip(self.tone,fx('highPass'),fx('lowPass'),fx('stereoWidth'),track='A2')
        project = self.project(self.clip(self.red),overlay,voice,master=-12)
        before = copy.deepcopy(project)
        with tempfile.TemporaryDirectory(dir=self.root) as folder:
            path = production.run(project,folder,'sample','off',self.cancel,lambda *_:None)
            self.assertEqual(project,before)
            with av.open(str(path)) as c:
                self.assertEqual(c.streams.audio[0].duration,48000)
                sound = np.hstack([f.to_ndarray() for f in c.decode(audio=0)])
                peak = float(abs(sound[:,6000:42000]).max())
                self.assertAlmostEqual(peak,10**(-12/20),delta=.02)
            with av.open(str(path)) as c:
                self.assertEqual(c.streams.video[0].frames,30)
                frame = next(f for i,f in enumerate(c.decode(video=0)) if i==15)
                rgb = frame.to_ndarray(format='rgb24')
                np.testing.assert_allclose(rgb[360,180],[255,255,255],atol=6)
                np.testing.assert_allclose(rgb[360,900],[255,0,0],atol=6)


if __name__=='__main__':
    unittest.main(argv=[sys.argv[0]],verbosity=2)
