"""Offline notice and transition checks. Pass the stage and a private scratch directory."""
from contextlib import contextmanager
import copy
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch


def effect(name, **values):
    return dict(id=name, enabled=True, **values)


def curve(*values):
    return [dict(t=t, value=v) for t,v in values]


def png(path, image):
    order = cv2.COLOR_RGBA2BGRA if image.shape[2] == 4 else cv2.COLOR_RGB2BGR
    path.write_bytes(cv2.imencode('.png', cv2.cvtColor(image, order))[1].tobytes())


class NoticeRendering(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global av, cv2, np, effects, production, sequence, rv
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
        import effects, production, sequence, render_video as rv

        movie = cls.root/'fixture.mp4'
        subprocess.run([str(stage/'bin/ffmpeg.exe'), '-v', 'error', '-nostdin',
                        '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=30:d=2',
                        '-f', 'lavfi', '-i', 'sine=f=550:r=48000:d=2',
                        '-c:v', 'libx264', '-threads', '1', '-c:a', 'aac', str(movie)], check=True)
        cls.movie = sequence.probe(movie)
        for name, size in (('wide', (90,320)), ('still', (180,320)), ('tall', (320,180))):
            path = cls.root / (name+'.png')
            png(path, np.full((*size,3), [20,40,80], np.uint8))
            setattr(cls, name, sequence.probe(path))
        # Known colours and geometry isolate clipping/alpha errors from the
        # visual design of the shipped artwork. No project assets are changed.
        cls.fake = cls.root/'透明图'
        cls.fake.mkdir()
        card = np.full((1080,1920,4), [255,0,255,0], np.uint8)
        card[420:660,660:1260] = [200,60,20,128]
        png(cls.fake/'schedule-notice.png', card)
        card[420:660,660:1260] = [8,170,50,255]
        png(cls.fake/'disconnect-notice.png', card)
        mask = np.full((1080,1920,4), [255,0,255,0], np.uint8)
        mask[210:810,480:1440] = [255,255,255,255]
        png(cls.fake/'squid-spin.png',mask)
        png(cls.fake/'ink-curtain.png', np.full_like(mask, [12,202,48,255]))

    @contextmanager
    def fixtures(self):
        cached = (rv._squid_mask,rv._green_texture,rv._cached_curtain,rv._notice_source,rv._notice_size)
        for fn in cached:
            fn.cache_clear()
        try:
            with patch.object(rv, '__file__', str(self.fake/'render_video.py')):
                yield
        finally:
            for fn in cached:
                fn.cache_clear()

    def setUp(self):
        self.assets = {}
        self.cancel = threading.Event()

    def clip(self, asset, *stack, z=1, track='V1', **kw):
        self.assets[asset['id']] = asset
        return sequence.make(asset, track, z=z, effects=list(stack), **kw)

    def project(self, *clips):
        obj = dict(clips=list(clips), assets=list(self.assets.values()), muted=[])
        return sequence.layout(obj, self.assets)

    def frames(self, *clips, count=1, fps=60, mask='off'):
        return list(rv.pictures(self.project(*clips), self.assets, (320,180), fps, count,
                                mask, self.cancel))

    def test_fixture_opacity_user_bars_automatic_fit_and_pixel_aspect(self):
        with self.fixtures():
            notice = effect('scheduleNotice', value=50, scale=150, offsetY=-25)
            bars = effect('letterbox', value=100)
            a = self.frames(self.clip(self.still, bars, notice))[0]
            b = self.frames(self.clip(self.still, notice, bars))[0]
            np.testing.assert_array_equal(a, b)
            np.testing.assert_allclose(a[36:75,85:235], np.full((39,150,3), [65,45,65]), atol=1)
            self.assertFalse(a[:36].any() or a[144:].any())
            np.testing.assert_array_equal(a[75,160], [20,40,80])
            np.testing.assert_array_equal(a[40,84], [20,40,80])
            top = effect('disconnectNotice', scale=180, offsetY=-50)
            wide = self.frames(self.clip(self.wide, top))[0]
            self.assertFalse(wide[:45].any() or wide[135:].any())
            np.testing.assert_array_equal(wide[46,160], [8,170,50])
            tall = self.frames(self.clip(self.tall, top))[0]
            self.assertFalse(tall[:,:109].any() or tall[:,211:].any())
            grade = rv._Grade(dict(sequence.DEFAULTS, effects=[effect('disconnectNotice')]))
            frame = grade.filter(np.zeros((180,160,3),np.uint8), sar=2)
            self.assertEqual(cv2.boundingRect(frame[:,:,0]), (55,70,50,40))

    def test_fixture_alpha_and_order_without_mutating_source(self):
        with self.fixtures():
            pixels = np.full((180,320,4), [10,20,40,128], np.uint8)
            pixels[:, :160] = 0
            original = pixels.copy()
            items = [effect('disconnectNotice'), effect('scheduleNotice')]
            filtered = rv._Grade(dict(sequence.DEFAULTS, effects=items)).filter(pixels)
            np.testing.assert_array_equal(pixels, original)
            np.testing.assert_array_equal(filtered[:,:,3], pixels[:,:,3])
            self.assertFalse(filtered[:,:160].any())
            np.testing.assert_allclose(filtered[90,170], [52,58,18,128], atol=1)
            items.reverse()
            swapped = rv._Grade(dict(sequence.DEFAULTS, effects=items)).filter(pixels)
            np.testing.assert_allclose(swapped[90,170], [4,85,25,128], atol=1)
            self.assertTrue(np.all(swapped[:,:,:3] <= swapped[:,:,3:]))

    def test_real_squid_uses_native_alpha_and_continuous_motion(self):
        path = Path(rv.__file__).with_name('squid-spin.png')
        src = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_UNCHANGED)
        self.assertEqual(src.shape, (1080,1920,4))
        base = np.full((1080,1920,3), [20,40,200], np.uint8)
        for u in (.085, .185, .25, .356, .68, .837):
            p = 2*min(u,1-u)
            z = (1-p/.90)**1.2*(1.35+2.1*max(0,1-p/.45)**2)
            theta = math.tau*(1 if u<.5 else -1)*(p-.5)
            c, s = z*math.cos(theta), z*math.sin(theta)
            matrix = np.array([[c,-s,959.5*(1-c)+539.5*s],[s,c,539.5*(1-c)-959.5*s]])
            a = cv2.warpAffine(src[:,:,3], matrix, (1920,1080), flags=cv2.INTER_LINEAR)
            weight = 1-min(1,p/.34)**1.5*(1-a.astype(np.float32)/255)
            actual = rv.centered(base,'squidSpin',u)
            self.assertLess(np.abs(actual[:,:,2]-200*weight).max(), 1.01)
        self.assertTrue(np.all(base == [20,40,200]))

    def test_real_curtain_exact_boundary_antialiasing_and_stationary_texture(self):
        path = Path(rv.__file__).with_name('ink-curtain.png')
        raw = cv2.imdecode(np.fromfile(path,np.uint8),cv2.IMREAD_UNCHANGED)
        self.assertEqual(raw.shape,(1080,1920,4))
        self.assertEqual(int(raw[:,:,3].min()),255)
        for width,height in ((1920,1080),(1280,720),(853,480)):
            base = np.full((height,width,3), [34,20,180], np.uint8)
            texture = cv2.resize(cv2.cvtColor(raw,cv2.COLOR_BGRA2RGB),(width,height),
                                 interpolation=cv2.INTER_AREA)
            columns = np.arange(0,width,11)
            x = (columns+.5)/width
            y = np.arange(height)[:,None]
            for u in (.03, .206, .374, .648, .735, .952):
                p = 2*min(u,1-u)
                b = np.clip((p-.055)/.845,0,1)*1.16-.08-.065*np.sin(2*np.pi*(4.35*x+.06))
                area = np.clip(b*height-(y if u<.5 else height-1-y),0,1)[:,:,None]
                expected = base[:,columns]*(1-area)+texture[:,columns]*area
                frame = rv.centered(base,'inkCurtain',u)
                np.testing.assert_allclose(frame[:,columns],expected,atol=1)
            np.testing.assert_array_equal(rv.centered(base,'inkCurtain',.5),texture)

    def test_fixture_centered_window_covers_higher_tracks_and_respects_clock(self):
        with self.fixtures():
            a = self.clip(self.still)
            b = self.clip(self.still, transition='squidSpin')
            v5 = self.clip(self.still, effect('invert'), z=2, track='V5')
            frames = self.frames(a,b,v5,count=120)
            for i in (0,29,90,119):
                np.testing.assert_array_equal(frames[i][60,90], [235,215,175])
            for i in (59,60):
                self.assertFalse(frames[i].any())
            for i in (42,47,69,75):
                expected = rv.centered(frames[0],'squidSpin',(i+.5)/60-.5)
                np.testing.assert_array_equal(frames[i],expected)

    def test_fixture_single_clip_curtain_stays_inside_overlay_and_alpha(self):
        path = self.root/'半透明.png'
        title = np.full((180,320,4), [255,255,255,128], np.uint8)
        title[:,160:] = [255,0,255,0]
        png(path, title)
        with self.fixtures():
            top = self.clip(sequence.probe(path), track='V5', cropLeft=25,
                            keys=[dict(sequence.IDENTITY, t=0, scale=50)],
                            edgeOut=dict(kind='inkCurtain',duration=.5))
            frames = self.frames(self.clip(self.still),top,count=30,fps=30)
            # The overlay covers half the canvas. Its right half is fully
            # transparent, the left quarter cropped, the rest half opaque.
            for i in (14,15,22,29):
                for y,x in ((90,100),(90,180),(30,140),(160,140)):
                    np.testing.assert_array_equal(frames[i][y,x], [20,40,80])
            np.testing.assert_allclose(frames[14][90,140], [138,148,168], atol=1)
            np.testing.assert_allclose(frames[22][90,140], [16,121,64], atol=1)
            np.testing.assert_allclose(frames[29][90,140], [10,20,40], atol=1)

    def test_alpha_channel_cannot_reveal_covered_text(self):
        image = np.zeros((180,320,4), np.uint8)
        image[130:165,80:180:3] = [255,255,255,255]
        picture = rv._Picture(image, 1, 0, True, rv.FeedMask('strict').boxes(None,0))
        self.assertTrue(np.all(picture.rgb[130:165,80:180] == [0,0,0,255]))
        self.assertFalse(picture.rgb[40,40].any())

    def test_connection_error_uses_disconnect_plate_and_one_centered_line(self):
        error = rv._art(rv._NOTICES['connectionErrorNotice'],1920,1080)
        lost = rv._art(rv._NOTICES['disconnectNotice'],1920,1080)
        # The ticket, button and barcode outside the text area must match.
        changed = np.any(error != lost,axis=2)
        changed[390:690,620:1300] = False
        self.assertFalse(changed.any())
        label = np.all(error[390:690,620:1300,:3] > 200,axis=2)
        x,y,w,h = cv2.boundingRect(label.astype(np.uint8))
        self.assertLess(abs(x+w/2-340),5)
        self.assertLess(abs(y+h/2-150),5)
        self.assertTrue(195 < w < 212 and 35 < h < 46)
        # The full-width stop is separate from the last character.
        self.assertTrue(label[:,432:442].any())

    def test_real_keyframes_and_held_images(self):
        for ident in ('scheduleNotice','disconnectNotice','connectionErrorNotice'):
            prefix = 'fx.'+ident+'.'
            tracks = {prefix+'enabled':curve((0,1),(.875,0)),
                      prefix+'scale':curve((0,60),(.5,140)),
                      prefix+'offsetY':curve((0,-10),(.5,-10),(.75,10)),
                      prefix+'value':curve((0,70),(.75,70),(1,100))}
            frames = self.frames(self.clip(self.still, effect(ident), keyframes=tracks), count=8, fps=8)
            for i, frame in enumerate(frames):
                args = dict(scale=60+min(4,i)*20, offsetY=-10+min(2,max(0,i-4))*10, value=70)
                stack = [effect(ident, **args)] if i < 7 else []
                fixed = self.frames(self.clip(self.still, *stack))[0]
                np.testing.assert_array_equal(frame, fixed)
                if i:
                    self.assertFalse(np.array_equal(frames[i-1], frame))
            bypass = self.frames(self.clip(self.still, effect(ident, value=0)))[0]
            np.testing.assert_array_equal(bypass, frames[-1])
            self.assertLessEqual(rv._notice_size.cache_info().currsize, 4)

    def test_real_midpoints_fully_cover_cut_and_stay_bounded(self):
        dark = np.zeros((360,640,3), np.uint8)
        bright = np.full_like(dark, 255)
        for kind in ('squidSpin','inkCurtain'):
            self.assertEqual(effects.DEFAULT_DURATIONS[kind], 1)
            for t in (.5-1/60, .5, .5+1/60):
                np.testing.assert_array_equal(rv.centered(dark,kind,t),rv.centered(bright,kind,t))
            for t in (0,1):
                np.testing.assert_array_equal(rv.centered(bright,kind,t),bright)
        self.assertFalse(rv.centered(bright,'squidSpin',.5).any())
        self.assertLessEqual(rv._cached_curtain.cache_info().currsize, 3)

    def test_real_strict_mask_and_clipping(self):
        for name in ('scheduleNotice','disconnectNotice','connectionErrorNotice'):
            layer = self.clip(self.movie, effect(name, scale=180, offsetY=30), effect('flipH'),
                              cropRight=25, track='V4')
            frame = self.frames(self.clip(self.still), layer, mask='strict')[0]
            self.assertFalse(frame[130:170,125:235].any())
            np.testing.assert_array_equal(frame[130,25], [20,40,80])

    def test_real_disconnect_freeze_holds_then_exits_to_black(self):
        clip = self.clip(self.movie)
        self.project(clip)
        pts, frozen = sequence._freeze_pixels(self.movie, clip, 1, 'strict')
        self.assertAlmostEqual(pts, 29/30, places=4)
        self.assertFalse(frozen[132:170,80:180].any())
        path = self.root/'定格.png'
        path.write_bytes(cv2.imencode('.png', frozen)[1].tobytes())
        source = sequence.probe(path)
        self.assets[source['id']] = source
        still = sequence.make(source, z=2.5, **sequence._freeze_look(clip, 1),
                              edgeOut=dict(kind='squidSpin',duration=1))
        still["effects"].append(effect("disconnectNotice"))
        frames = self.frames(clip,still,count=105,fps=30,mask='strict')
        np.testing.assert_array_equal(frames[30],frames[74])
        self.assertFalse(np.array_equal(frames[29],frames[30]))
        for i in (75,80,89,90,98,104):
            base = frames[30] if i < 90 else np.zeros_like(frames[30])
            expected = rv.centered(base,'squidSpin',(i-75)/29)
            np.testing.assert_array_equal(frames[i],expected)
        self.assertFalse(frames[-1].any())

    def test_real_encode_both_one_second_transitions_and_notices(self):
        clips = [self.clip(self.movie, effect('scheduleNotice'), keyframes={
                    'fx.scheduleNotice.scale':curve((0,70),(1,130)),
                    'fx.scheduleNotice.offsetY':curve((0,-22),(1,10))}),
                 self.clip(self.movie, effect('disconnectNotice'), transition='squidSpin'),
                 self.clip(self.movie, effect('connectionErrorNotice'), transition='inkCurtain')]
        project = self.project(*clips)
        before = copy.deepcopy(project)
        path = production.run(project,self.root,'sample','strict',self.cancel,lambda *_:None)
        self.assertEqual(project,before)
        with av.open(str(path)) as container:
            self.assertEqual(container.streams.audio[0].duration,144000)
            self.assertEqual(container.streams.video[0].frames,90)
            decoded = {i:f.to_ndarray(format='rgb24') for i,f in enumerate(container.decode(video=0))
                       if i in (29,30,59,60)}
        blank = np.zeros((720,1280,3),np.uint8)
        for pos,name in ((30,'squidSpin'), (60,'inkCurtain')):
            for i in (pos-1,pos):
                expected = rv.centered(blank, name, .5+(i+.5-pos)/30)
                self.assertLess(float(cv2.absdiff(decoded[i],expected).mean()), 9)


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0],*sys.argv[3:]], verbosity=2)
