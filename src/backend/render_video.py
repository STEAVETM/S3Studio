"""Bounded PTS sampling, RGB effects and ordered video layer compositing."""
from functools import lru_cache
import math
from pathlib import Path

import effects
import keyframes
from refine import av, cv2, np
from render_mask import FeedMask, _rect, paint
from sequence import interp

_GRAY = np.float32([[.2126, .7152, .0722]] * 3)
_SEPIA = np.float32([[.393, .769, .189], [.349, .686, .168], [.272, .534, .131]])
_COLOUR = ('brightness', 'contrast', 'saturation', 'hue')
_MOTION = ('x', 'y', 'rotate', 'scale', 'opacity')
_CLIP_FX = ('shake', 'beatZoom', 'titlePop')
_CLIP_TRACKS = tuple('fx.' + ident + '.' for ident in _CLIP_FX + effects.AUDIO_IDS)
_NOTICES = {'scheduleNotice': 'schedule-notice.png', 'disconnectNotice': 'disconnect-notice.png',
            'connectionErrorNotice': 'connection-error-notice.png'}
_CROP = ('cropLeft', 'cropRight', 'cropTop', 'cropBottom')
_SNAP = .001 + 1e-8  # Capture-clock jitter around an original presentation.
_MAX_GAP = .125 + 1e-8  # Longer pauses hold the last picture.


def _decode(asset, start, cancel, interpolate=False):
    with open(asset['path'], 'rb') as file, av.open(file, options={'protocol_whitelist': 'pipe'}) as c:
        video = c.streams.video[0]
        codec = video.cctx
        # The default native VP8/VP9 decoder discards WebM's additional alpha
        # bitstream. Feed its packets, including BlockAdditional, to libvpx.
        if codec.name in ('vp8', 'vp9') and any(k.lower() == 'alpha_mode' and v == '1'
                                                 for k, v in video.metadata.items()):
            codec = av.CodecContext.create('libvpx-vp9' if codec.name == 'vp9' else 'libvpx', 'r')
        codec.thread_count = 3
        codec.thread_type = 'AUTO'
        base = video.start_time or 0
        unit = float(video.time_base)
        rate = effects.stream_rate(video)
        # Rate is only a fallback for untimed frames, never an inference clock.
        period = 1 / float(rate) if rate and rate > 0 else 1/30
        ratio = float(video.sample_aspect_ratio or 1)
        if asset['kind'] == 'video' and start > .15:
            c.seek(base + int((start - .15) / unit), stream=video, backward=True)
        fallback = 0
        for packet in c.demux(video):
            if cancel.is_set():
                raise InterruptedError()
            for frame in codec.decode(packet):
                pts = frame.pts if frame.pts is not None else getattr(frame, 'best_effort_timestamp', None)
                t = (pts - base) * unit if pts is not None else fallback
                fallback = t + period
                yield t, frame, ratio, min(.001, .5 * unit + 1e-7), pts is not None
                if asset['kind'] == 'image':
                    return


def _reverse_decode(asset, start, stop, cancel, interpolate=False, seek_offset=0):
    """Walk the source backwards while preserving the display time of each frame.
    Decode forward from keyframes, retaining only a bounded tail of each window.
    """
    from collections import deque
    from contextlib import closing
    from fractions import Fraction
    budget = 64 << 20
    rate = max(1, float(Fraction(asset.get('rate') or '30')))
    cap = max(2, min(180, budget // max(1, 2 * asset.get('width',1920) * asset.get('height',1080))))
    right = edge = stop - max(0, seek_offset - .15)
    while right > start + 1e-8:
        left = max(start, right - cap / rate)
        frames, size = deque(), 0
        with closing(_decode(asset, left, cancel, interpolate)) as source:
            for record in source:
                t, frame, _, tol, _ = record
                if t >= right - tol:break
                if t <= start + tol:
                    frames.clear()
                    size = 0
                n = sum(p.buffer_size for p in frame.planes)
                frames.append((record,n))
                size += n
                while len(frames)>1 and (size>budget or len(frames)>cap):
                    size -= frames.popleft()[1]
        if not frames:
            right = left
            continue
        while frames:
            (t, frame, sar, tol, timed), _ = frames.pop()
            if cancel.is_set():raise InterruptedError()
            # Reversing shifts the display duration by one source pair. Also
            # guard the original interval and the partial frame before in.
            if interpolate and (t < start - tol or not 0 < edge - t <= _MAX_GAP):
                timed = False
            yield start + (stop-edge), frame, sar, tol, timed
            edge = t
        right = t
        if t <= start+tol:break


@lru_cache(maxsize=2)
def _matte(name):
    try:
        raw = np.fromfile(Path(__file__).with_name(name), dtype=np.uint8)
        image = cv2.imdecode(raw, cv2.IMREAD_UNCHANGED)
        if image is None or image.shape != (1080, 1920) or image.dtype != np.uint8:
            raise ValueError('蒙版格式错误')
    except (OSError, ValueError, cv2.error) as error:
        raise ValueError('无法加载画面效果蒙版 · ' + name) from error
    return image


@lru_cache(maxsize=4)
def _scaled_matte(name, w, h, mirror=False):
    image = _matte(name)
    if image.shape != (h, w):
        method = cv2.INTER_AREA if name == 'hit-rays.png' and w < 1920 else cv2.INTER_LINEAR
        image = cv2.resize(image, (w, h), interpolation=method)
    return cv2.flip(image, 1) if mirror else image


def _rays(w, h):
    # An unusually large still should not stay resident after the clip ends.
    if w * h > 3840 * 2160:
        return cv2.resize(_matte('hit-rays.png'), (w, h))
    return _scaled_matte('hit-rays.png', w, h)


def _art(name, width, height):
    """Keep PNGs premultiplied through resampling and clipping."""
    try:
        raw = np.fromfile(Path(__file__).with_name(name), dtype=np.uint8)
        bgra = cv2.imdecode(raw, cv2.IMREAD_UNCHANGED)
        if bgra is None or bgra.shape != (height, width, 4) or bgra.dtype != np.uint8:
            raise ValueError('透明图格式错误')
    except (OSError, ValueError, cv2.error) as error:
        raise ValueError('无法加载画面效果素材 · ' + name) from error
    # Premultiplication treats all three colour channels identically. Keep
    # OpenCV's native BGR order until the visible portion has been sampled.
    return cv2.cvtColor(bgra, cv2.COLOR_RGBA2mRGBA)


def _atop(image, layer, opacity=1):
    """Composite premultiplied BGRA atop premultiplied RGB(A), returning RGB."""
    alpha = cv2.extractChannel(layer, 3)
    inv = (cv2.bitwise_not(alpha) if opacity == 1 else
           cv2.convertScaleAbs(alpha, alpha=-opacity, beta=255))
    foreground = cv2.cvtColor(layer, cv2.COLOR_BGRA2RGB)
    if image.shape[2] == 4:
        coverage = cv2.cvtColor(cv2.extractChannel(image, 3), cv2.COLOR_GRAY2RGB)
        foreground = cv2.multiply(foreground, coverage, scale=1/255)
    back = cv2.multiply(image[:, :, :3], cv2.cvtColor(inv, cv2.COLOR_GRAY2RGB), scale=1/255)
    result = cv2.addWeighted(back, 1, foreground, opacity, 0, dst=back)
    return cv2.min(result, coverage) if image.shape[2] == 4 else result


@lru_cache(maxsize=len(_NOTICES))
def _notice_source(ident):
    name = _NOTICES[ident]
    source = _art(name, 1920, 1080)
    x, y, w, h = cv2.boundingRect(cv2.extractChannel(source, 3))
    if not w or not h:
        raise ValueError('弹窗图像为空 · ' + name)
    return x, y, source[y:y+h, x:x+w].copy()


@lru_cache(maxsize=4)
def _notice_size(ident, w, h):
    _, _, source = _notice_source(ident)
    if (h, w) == source.shape[:2]:
        return source
    method = cv2.INTER_AREA if w < source.shape[1] else cv2.INTER_LINEAR
    return cv2.resize(source, (w, h), interpolation=method)


def _notice(image, ident, strength, scale, offset, sar, bars):
    h, w = image.shape[:2]
    # Place the *full* artboard at the source centre, using display pixels.
    # Only scale and blend its occupied rectangle. The crop and motion of
    # the underlying clip will be applied to both together.
    x, y, source = _notice_source(ident)
    sy = min(w*sar/1920, h/1080) * scale/100
    sx = sy/sar
    left = round(w/2 + (x-960)*sx)
    top = round(h*(.5+offset/100) + (y-540)*sy)
    width, height = max(1, round(source.shape[1]*sx)), max(1, round(source.shape[0]*sy))
    x0, y0 = max(0, left), max(bars, top)
    x1, y1 = min(w, left+width), min(h-bars, top+height)
    if x1 <= x0 or y1 <= y0:
        return image
    if width * height <= 1920 * 1080:
        sprite = _notice_size(ident, width, height)
        layer = sprite[y0-top:y1-top, x0-left:x1-left]
    else:
        # Bound the cache and temporary buffers for oversized source images.
        matrix = np.float32([[sx, 0, left-x0+(sx-1)/2], [0, sy, top-y0+(sy-1)/2]])
        layer = cv2.warpAffine(source, matrix, (x1-x0, y1-y0), borderMode=cv2.BORDER_REPLICATE)
    out = image.copy()
    out[y0:y1, x0:x1, :3] = _atop(image[y0:y1, x0:x1], layer, strength/100)
    return out


@lru_cache(maxsize=1)
def _squid_mask():
    return cv2.extractChannel(_art('squid-spin.png', 1920, 1080), 3)


def _squid_hole(w, h, u, p):
    mask = _squid_mask()
    z = (1-p/.90)**1.2 * (1.35 + 2.1*max(0, 1-p/.45)**2)
    # Rotate clockwise in display space. Compose the resize into the same
    # inverse sampling operation so each output pixel samples the master once.
    angle = (360 if u < .5 else -360)*(p-.5)
    matrix = cv2.getRotationMatrix2D(((w-1)/2, (h-1)/2), -angle, z)
    sx, sy = w/1920, h/1080
    matrix = matrix @ [[sx, 0, (sx-1)/2], [0, sy, (sy-1)/2], [0, 0, 1]]
    hole = cv2.warpAffine(mask, matrix, (w, h), flags=cv2.INTER_LINEAR,
                          borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    if p < .34:
        fade = (p/.34)**1.5
        hole = cv2.convertScaleAbs(hole, alpha=fade, beta=255*(1-fade))
    return hole


def _squid_spin(image, u, p):
    if p >= .90:
        return np.zeros_like(image)
    hole = _squid_hole(image.shape[1], image.shape[0], u, p)
    return cv2.multiply(image, cv2.cvtColor(hole, cv2.COLOR_GRAY2RGB), scale=1/255)


@lru_cache(maxsize=1)
def _green_texture():
    source = _art('ink-curtain.png', 1920, 1080)
    if cv2.extractChannel(source, 3).min() != 255:
        raise ValueError('墨水幕帘纹理必须完全不透明')
    return cv2.cvtColor(source, cv2.COLOR_BGRA2RGB)


def _curtain_geometry(w, h):
    texture = _green_texture()
    if (w, h) != (1920, 1080):
        method = cv2.INTER_AREA if w < 1920 else cv2.INTER_LINEAR
        texture = cv2.resize(texture, (w, h), interpolation=method)
    x = (np.arange(w)+.5)/w
    return texture, .065*np.sin(math.tau*(4.35*x+.06))


_cached_curtain = lru_cache(maxsize=3)(_curtain_geometry)


def _ink_curtain(image, u, p):
    h, w = image.shape[:2]
    geometry = _cached_curtain if w*h <= 1920*1080 else _curtain_geometry
    texture, wave = geometry(w, h)
    if p >= .90:
        return texture.copy()
    boundary = np.clip((max(0, (p-.055)/.845)*1.16-.08-wave)*h, 0, h)
    solid, limit = math.floor(boundary.min()), math.ceil(boundary.max())
    if not limit:
        return image
    # Measure from the bottom on exit without moving the texture. Only the
    # narrow wave band needs floating-point weights, with 1 px coverage AA.
    step = 1 if u < .5 else -1
    result = image.copy()
    out, layer = result[::step], texture[::step]
    out[:solid] = layer[:solid]
    if limit > solid:
        coverage = boundary.astype(np.float32) - np.arange(solid,limit,dtype=np.float32)[:,None]
        np.clip(coverage, 0, 1, out=coverage)
        band = slice(solid, limit)
        out[band] = cv2.blendLinear(out[band], layer[band], 1-coverage, coverage)
    return result


def _gaussian(image, sigma):
    # Large kernels are evaluated on a reduced image. Account for the area
    # filter and bilinear reconstruction when choosing the remaining variance.
    h, w = image.shape[:2]
    factor = 1
    while sigma / factor > 5 and min(h, w) >= factor * 4:
        factor *= 2
    if factor == 1:
        return cv2.GaussianBlur(image, (0, 0), sigma)
    reduced = cv2.resize(image, (round(w / factor), round(h / factor)), interpolation=cv2.INTER_AREA)
    sigma = math.sqrt(sigma*sigma - (factor*factor-1)/4) / factor
    soft = cv2.GaussianBlur(reduced, (0, 0), sigma)
    return cv2.resize(soft, (w, h), interpolation=cv2.INTER_LINEAR)


def _horizontal_blur(image, radius):
    r = round(radius)
    if not r:
        return image
    return cv2.blur(image, (2*r+1, 1), borderType=cv2.BORDER_REFLECT_101)


def _direction_blur(image, radius, angle):
    r = round(radius)
    if not r or angle % 180 == 0:
        return _horizontal_blur(image, r)
    if angle == 90:
        return cv2.blur(image, (1, 2*r+1), borderType=cv2.BORDER_REFLECT_101)
    # Sample an oriented box filter with bilinear weights. Filtering the
    # original once avoids reprojecting it into a rotated intermediate.
    rad = math.radians(angle)
    taps = np.arange(-r, r+1)
    x, y = r+taps*math.cos(rad), r+taps*math.sin(rad)
    i, j = np.floor(x).astype(int), np.floor(y).astype(int)
    dx, dy = x-i, y-j
    kernel = np.zeros((2*r+2, 2*r+2), np.float32)
    for row, wy in ((j, 1-dy), (j+1, dy)):
        for col, wx in ((i, 1-dx), (i+1, dx)):
            np.add.at(kernel, (row, col), wx*wy)
    return cv2.filter2D(image, -1, kernel[:-1, :-1]/len(taps), borderType=cv2.BORDER_REFLECT_101)


def _shift(image, dx, dy=0):
    h, w = image.shape[:2]
    return cv2.warpAffine(image, np.float32([[1, 0, dx], [0, 1, dy]]), (w, h),
                          flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT_101)


def _split_rgb(rgb, s, angle=0, coverage=None):
    offset = .015 * s * rgb.shape[1]
    rad = math.radians(angle)
    dx, dy = offset*math.cos(rad), offset*math.sin(rad)
    red, green, blue = cv2.split(rgb)
    # A displaced channel must still respect the destination's opacity.
    if coverage is not None:
        red = cv2.divide(red, coverage, scale=255)
        blue = cv2.divide(blue, coverage, scale=255)
    red, blue = _shift(red, -dx, -dy), _shift(blue, dx, dy)
    if coverage is not None:
        red = cv2.multiply(red, coverage, scale=1/255)
        blue = cv2.multiply(blue, coverage, scale=1/255)
    return cv2.merge((red, green, blue))


def _flash(rgb, amount, white=None):
    if white is None:
        return cv2.convertScaleAbs(rgb, alpha=1-amount, beta=255*amount)
    return cv2.addWeighted(rgb, 1-amount, white, amount, 0)


def _vignette(w, h, strength):
    u = (2 * np.arange(w, dtype=np.float32) + 1) / w - 1
    v = (2 * np.arange(h, dtype=np.float32) + 1) / h - 1
    shade = u*u + (v*v)[:, None]
    np.square(shade, out=shade)
    fade = cv2.convertScaleAbs(shade, alpha=-255 * strength / 400, beta=255)
    return cv2.cvtColor(fade, cv2.COLOR_GRAY2RGB)


def _shape_mask(image, strength, p):
    """Apply the shape to premultiplied colour and alpha together."""
    h,w=image.shape[:2]
    angle=math.radians(p['rotation'])
    c,s=math.cos(angle),math.sin(angle)
    rx,ry=w*p['sizeX']/200,h*p['sizeY']/200
    x=(np.arange(w,dtype=np.float32)+.5-w*p['centerX']/100)[None,:]
    soft=max(1,min(rx,ry)*p['feather']*.02)
    factor=min(rx,ry)/soft
    alpha=np.empty((h,w),np.uint8)
    for start in range(0,h,128):
        end=min(h,start+128)
        y=(np.arange(start,end,dtype=np.float32)+.5-h*p['centerY']/100)[:,None]
        u,v=(x*c+y*s)/rx,(y*c-x*s)/ry
        dist=np.maximum(abs(u),abs(v)) if p['shape']>=.5 else np.sqrt(u*u+v*v)
        k=np.clip(.5+(1-dist)*factor,0,1)
        k=k*k*(3-2*k)
        if p['inverse']>=.5:k=1-k
        alpha[start:end]=np.rint(255*(1-(1-k)*strength*.01))
    if image.shape[2]==3:image=cv2.cvtColor(image,cv2.COLOR_RGB2RGBA)
    return cv2.multiply(image,cv2.merge((alpha,)*4),scale=1/255)


@lru_cache(maxsize=1)
def _pencil_grain():
    # A fixed paper surface, shared mathematically with both preview paths.
    # Do not reseed on each frame or the paper will shimmer during playback.
    y,x=np.indices((256,256),dtype=np.int32)
    n=((y*256+x)*25173+13849)&65535
    n=((n^(n>>7))*17431)&65535
    a=np.abs(((2*x+3*y+(n&3))&15)-8)
    b=np.abs(((3*x-2*y+((n>>2)&3))&31)-16)
    return np.uint8(128+((n>>8)-128)//5+(4-a)*4+(8-b))


def _illustrate(image, style, strength, detail, scale):
    # Match the preview's separable wash and luminance colour-dodge. Blurring
    # premultiplied samples avoids dark fringes next to transparent pixels.
    soft=_gaussian(image,max(.45,detail*scale*1.9))
    alpha=image.shape[2]==4
    if alpha:
        original=image
        image=cv2.cvtColor(cv2.cvtColor(image,cv2.COLOR_mRGBA2RGBA),cv2.COLOR_RGBA2RGB)
        soft=cv2.cvtColor(cv2.cvtColor(soft,cv2.COLOR_mRGBA2RGBA),cv2.COLOR_RGBA2RGB)
    gray=cv2.cvtColor(image,cv2.COLOR_RGB2GRAY)
    wash=cv2.cvtColor(soft,cv2.COLOR_RGB2GRAY)
    if style=='pencil':
        paper=cv2.divide(cv2.add(gray,4),cv2.add(wash,4),scale=255)
        # Coloured pigment and local line work. The grooves of the paper
        # break up dark strokes more strongly than unshaded highlights.
        h,w=gray.shape
        texture=cv2.repeat(_pencil_grain(),(h+255)//256,(w+255)//256)[:h,:w]
        tone=cv2.addWeighted(paper,.52,gray,-.20,42-.52*255,dtype=cv2.CV_16S)
        grain=cv2.subtract(texture,128,dtype=cv2.CV_16S)
        grain=cv2.multiply(grain,cv2.bitwise_not(gray),scale=1/255,dtype=cv2.CV_16S)
        shade=cv2.add(tone,grain)
        pigment=cv2.addWeighted(image,.8,soft,.2,0)
        paint=cv2.addWeighted(pigment,1.03,cv2.merge([shade]*3),1,0,dtype=cv2.CV_8U)
    else:
        smooth=cv2.addWeighted(soft,.68,image,.32,0)
        levels=np.arange(256,dtype=np.float32)
        pigment=np.uint8(np.clip(levels*.4+np.rint(levels/22)*13.2+10,0,255))
        lines=cv2.subtract(wash,gray)
        paint=cv2.subtract(cv2.LUT(smooth,pigment),cv2.cvtColor(lines,cv2.COLOR_GRAY2RGB))
    mix=strength*.01
    paint=cv2.addWeighted(image,1-mix,paint,mix,0)
    if not alpha:return paint
    paint=cv2.cvtColor(paint,cv2.COLOR_RGB2RGBA)
    cv2.insertChannel(cv2.extractChannel(original,3),paint,3)
    return cv2.cvtColor(paint,cv2.COLOR_RGBA2mRGBA)


def _grade_state(clip, u):
    """A compact cache key. Only active effects take part, in the saved order."""
    def at(name, default):
        return default if u is None else keyframes.value(clip, name, u, default)
    colour = tuple(at(k, clip[k]) for k in _COLOUR)
    steps = []
    for fx in clip.get('effects', ()):
        ident = fx['id']
        if ident in ('nameMask', 'rife2x') or ident in _CLIP_FX or ident in effects.AUDIO_IDS:
            continue
        prefix = 'fx.' + ident + '.'
        if at(prefix + 'enabled', fx['enabled']):
            strength = None
            if ident in effects.ADJUSTABLE:
                strength = effects.strength(fx) if u is None else keyframes.strength(clip,fx,u)
            if strength != 0 or ident == 'chromaKey':
                extra = {p: at(prefix+p, effects.parameter(fx, p))
                         for p in effects.PARAMETERS.get(ident, ())} or None
                steps.append((ident, strength, extra))
    return colour, tuple(steps)


def _chroma(image, tolerance, params):
    """Key straight RGB before grading. Keep inherited alpha and work in strips."""
    key = np.float32([params[k] for k in ('r','g','b')])
    axis = key - key.mean()
    norm = float(axis @ axis)
    # Saturated screens vary with lighting. Discount their neutral component,
    # retaining full luminance discrimination for near-white or grey keys.
    discount = min(.27, norm / 9600)
    low, width = 3.6*tolerance, 2.55*params['softness']
    spill = params['spill']/100
    h, w, channels = image.shape
    out = np.empty((h,w,4),np.uint8)
    rows = max(1,262144//w)
    for y in range(0,h,rows):
        src, dst = image[y:y+rows], out[y:y+rows]
        r,g,b = cv2.split(src[:,:,:3].astype(np.float32))
        dr,dg,db = r-key[0],g-key[1],b-key[2]
        distance = np.sqrt(np.maximum(0, dr*dr+dg*dg+db*db-discount*(dr+dg+db)**2))
        if width:
            a = np.clip((distance-low)/width,0,1)
            a *= a*(3-2*a)
        else:
            a = (distance>low).astype(np.float32)
        alpha = src[:,:,3] if channels == 4 else 255
        dst[:,:,3] = np.rint(alpha*a)
        if spill and norm > 1:
            # Only desaturate the positive screen-colour projection near
            # the matte boundary. Neutrals and opposite hues stay unchanged.
            excess = np.maximum(0,(r*axis[0]+g*axis[1]+b*axis[2])/norm)
            reach = np.clip(1-(distance-low)/(width+40),0,1)
            factor = excess * reach * spill
            for i,c in enumerate((r,g,b)):
                dst[:,:,i] = np.rint(np.clip(c-factor*axis[i],0,255))
        else:
            dst[:,:,:3] = src[:,:,:3]
    return out


class _Grade:
    def __init__(self, clip, state=None):
        self.state = state or _grade_state(clip, None)
        (brightness, contrast, saturation, angle), self.steps = self.state
        self.chroma = next((fx for fx in self.steps if fx[0]=='chromaKey'),None)
        if self.chroma:
            self.steps = tuple(fx for fx in self.steps if fx[0]!='chromaKey')
        brightness *= .01
        contrast *= .01
        saturation *= .01
        angle = math.radians(angle)
        self.lut = None
        self.horizontal = ('flipH', None, None) in self.steps
        self.vertical = ('flipV', None, None) in self.steps
        self.fade = None
        if brightness != 1 or contrast != 1:
            values = (np.arange(256) * brightness).clip(0, 255)
            self.lut = np.rint((values - 127.5) * contrast + 127.5).clip(0, 255).astype('uint8')
        # Coefficients from CSS Filter Effects' saturate and hueRotate matrices.
        self.matrices = []
        luma = np.tile([.213, .715, .072], (3, 1))
        if saturation != 1:
            self.matrices.append(np.float32(luma + saturation * (np.eye(3) - luma)))
        if angle:
            skew = np.array([[-.213, -.715, .928], [.143, .140, -.283], [-.787, .715, .072]])
            self.matrices.append(np.float32(luma + math.cos(angle) * (np.eye(3) - luma)
                                             + math.sin(angle) * skew))

    def apply(self, image):
        if self.chroma:
            image = _chroma(image, *self.chroma[1:])
        if self.lut is None and not self.matrices:
            return image
        alpha = image[:, :, 3] if image.shape[2] == 4 else None
        rgb = image[:, :, :3]
        if self.lut is not None:
            rgb = cv2.LUT(rgb, self.lut)
        for m in self.matrices:
            rgb = cv2.transform(rgb, m)
        if alpha is None:
            return rgb
        return cv2.merge((*cv2.split(rgb), alpha))

    def filter(self, image, sar=1):
        """Filter premultiplied pixels so transparent neighbours cannot bleed colour."""
        h, w = image.shape[:2]
        scale = min(w/1920, h/1080)
        bars = 0
        for ident, value, extra in self.steps:
            if ident=='shapeMask':
                image=_shape_mask(image,value,extra)
                continue
            if ident in ('watercolor','pencil'):
                image=_illustrate(image,ident,value,extra['detail'],scale)
                continue
            if ident in _NOTICES:
                image = _notice(image, ident, value, extra['scale'], extra['offsetY'], sar, bars)
                continue
            if ident in ('flipH', 'flipV'):
                continue  # Mirrors transform the finished local layer, as in preview.
            if ident == 'blur':
                image = _gaussian(image, .24 * value * scale)
                continue
            if ident == 'letterbox':
                rows = round(.002 * value * h)
                if rows:
                    bars = rows
                    image = image.copy()
                    image[:rows, :, :3] = 0
                    image[-rows:, :, :3] = 0
                continue
            if ident == 'pixelate':
                edge = max(1, (2 + value * .8) * scale)
                cells = max(1, round(w/edge)), max(1, round(h/edge))
                small = cv2.resize(image, cells, interpolation=cv2.INTER_AREA)
                image = cv2.resize(small, (w, h), interpolation=cv2.INTER_NEAREST_EXACT)
                continue

            # Colour operations keep the original coverage, including for
            # partially transparent pixels. In premultiplied RGB white is alpha.
            coverage = white = None
            rgb = image
            if image.shape[2] == 4:
                coverage = cv2.extractChannel(image, 3)
                rgb = cv2.cvtColor(image, cv2.COLOR_RGBA2RGB)
                white = cv2.cvtColor(coverage, cv2.COLOR_GRAY2RGB)
            if ident == 'grayscale':
                rgb = cv2.transform(rgb, _GRAY)
            elif ident == 'sepia':
                rgb = cv2.transform(rgb, _SEPIA)
            elif ident == 'invert':
                rgb = cv2.bitwise_not(rgb) if coverage is None else cv2.subtract(white, rgb)
            elif ident == 'impact':
                rays = _rays(w, h)
                if coverage is not None:
                    rays = cv2.multiply(rays, coverage, scale=1/255)
                rgb = cv2.addWeighted(rgb, 1, cv2.cvtColor(rays, cv2.COLOR_GRAY2RGB),
                                      .0024 * value, 0)
            elif ident == 'flash':
                rgb = _flash(rgb, .009 * value, white)
            elif ident == 'rgbSplit':
                rgb = _split_rgb(rgb, value/100, extra['angle'], coverage)
            elif ident == 'directionBlur':
                # Directional colour streaks must not enlarge the silhouette
                # of an overlay. Transparent source pixels carry no colour.
                if coverage is not None:
                    rgb = cv2.divide(rgb, white, scale=255)
                rgb = _direction_blur(rgb, .36 * value * h/1080, extra['angle'])
                if coverage is not None:
                    rgb = cv2.multiply(rgb, white, scale=1/255)
            elif ident == 'glow':
                soft = _gaussian(image, extra['radius'] * value/100 * h/1080)
                if coverage is not None:
                    blurred_alpha = cv2.cvtColor(cv2.extractChannel(soft, 3), cv2.COLOR_GRAY2RGB)
                    soft = cv2.divide(cv2.cvtColor(soft, cv2.COLOR_RGBA2RGB), blurred_alpha, scale=255)
                gap = cv2.bitwise_not(rgb) if white is None else cv2.subtract(white, rgb)
                rgb = cv2.add(rgb, cv2.multiply(gap, soft, scale=.005 * value / 255))
            elif ident == 'sharpen':
                smooth = _gaussian(rgb, 1.5 * scale)
                amount = value / 40
                rgb = cv2.addWeighted(rgb, 1+amount, smooth, -amount, 0)
            elif ident == 'vignette':
                if self.fade is None or self.fade.shape[:2] != (h, w):
                    self.fade = _vignette(w, h, value)
                rgb = cv2.multiply(rgb, self.fade, scale=1/255)
            else:
                raise ValueError('无法渲染未知画面效果')
            if coverage is None:
                image = rgb
            else:
                image = cv2.cvtColor(cv2.min(rgb, white), cv2.COLOR_RGB2RGBA)
                cv2.insertChannel(coverage, image, 3)
        if self.horizontal or self.vertical:
            return cv2.flip(image, -1 if self.horizontal and self.vertical else int(self.horizontal))
        return image


def _fit(w, h, width, height, sar):
    factor = min(width / (w * sar), height / h)
    return max(1, round(w * sar * factor)), max(1, round(h * factor))


def _animate(clip, stack, key, local, u):
    """Apply clip-space effects to the sampled motion, on the output clock."""
    duration = clip['duration']
    fills = key['scale'] >= 100 and not (key['x'] or key['y'] or key['rotate'])
    cover = False
    for fx in stack:
        ident = fx['id']
        prefix = 'fx.' + ident + '.'
        if not keyframes.value(clip, prefix+'enabled', u, fx['enabled']):
            continue
        value = keyframes.strength(clip, fx, u)
        if not value:
            continue
        if ident == 'shake':
            cover = fills
            frequency = effects.parameter(fx, 'frequency')
            name = prefix + 'frequency'
            if name in clip.get('keyframes', {}):
                cycles = duration * keyframes.integral(clip, name, u, frequency)
            else:
                cycles = local * frequency
            s, w = value/100, math.tau*(cycles/10)
            key['x'] += s*3*(.64*math.sin(8.3*w+.37) + .36*math.sin(13.1*w+1.57))
            key['y'] += s*2.6*(.67*math.sin(10.7*w+1.11) + .33*math.sin(6.2*w+.45))
            key['rotate'] += s*.8*math.sin(7.1*w+.3)
            key['scale'] *= 1+.087*s
        elif ident == 'beatZoom':
            cover = fills
            key['scale'] *= 1+.0018*value
        elif ident == 'titlePop':
            cover = fills
            intro = keyframes.value(clip, prefix+'duration', u, effects.parameter(fx, 'duration'))
            t = local*.25/intro
            zoom = (.135*max(0, 1-t/.25)**3 + .045*math.exp(-((t-.16)/.075)**2)
                    + .015*min(1, local/duration))
            key['scale'] *= 1+value/100*zoom
    return cover


def _crop(image, margins, grade, overlay):
    """Clear source-space margins without changing the layer's centre or fit."""
    left, right, top, bottom = margins
    # The upright display pixels may already be mirrored. Swap the margins
    # back to their original sides and clip after filters to keep edges clean.
    if grade.horizontal:
        left, right = right, left
    if grade.vertical:
        top, bottom = bottom, top
    h, w, channels = image.shape
    result = np.zeros((h, w, 4 if overlay else channels), np.uint8)
    if left + right >= 100 or top + bottom >= 100:
        return result
    x0, x1 = round(w*left/100), w-round(w*right/100)
    y0, y1 = round(h*top/100), h-round(h*bottom/100)
    kept = result[y0:y1, x0:x1]
    kept[:, :, :channels] = image[y0:y1, x0:x1]
    if overlay and channels == 3:
        kept[:, :, 3] = 255
    return result


def _transform(image, size, sar, key, overlay, cover=False):
    """Transform premultiplied pixels. For V1 transparent pixels sit over black."""
    width, height = size
    h, w = image.shape[:2]
    fw, fh = _fit(w, h, width, height, sar)
    opacity = key['opacity'] / 100
    still = not (key['x'] or key['y'] or key['rotate'] or key['scale'] != 100)
    if still and (fw, fh) == size:
        if (w, h) != size:
            mode = cv2.INTER_AREA if w > fw else cv2.INTER_LINEAR
            image = cv2.resize(image, size, interpolation=mode)
    else:
        if overlay and image.shape[2] == 3:
            image = cv2.cvtColor(image, cv2.COLOR_RGB2RGBA)
        sx = fw / w * key['scale'] / 100
        sy = fh / h * key['scale'] / 100
        angle = math.radians(key['rotate'])
        cos, sin = math.cos(angle), math.sin(angle)
        # Centres are pixel centres, and +Y points downward (clockwise positive).
        matrix = np.array([[cos*sx, -sin*sy, (width-1)/2 + key['x']*width/100],
                           [sin*sx, cos*sy, (height-1)/2 + key['y']*height/100]])
        matrix[:, 2] -= matrix[:, :2] @ [(w-1)/2, (h-1)/2]
        # Subpixel sampling at the outer half-pixel of an enlarged image must
        # not mix in black. Leave intentional offsets and letterboxing intact.
        border = cv2.BORDER_REPLICATE if cover and (fw, fh) == size else cv2.BORDER_CONSTANT
        image = cv2.warpAffine(image, matrix, size, flags=cv2.INTER_LINEAR, borderMode=border)
    inverse = None
    if image.shape[2] == 4:
        if overlay:
            alpha = cv2.extractChannel(image, 3)
            if opacity != 1:
                alpha = cv2.convertScaleAbs(alpha, alpha=opacity)
            inverse = cv2.cvtColor(cv2.bitwise_not(alpha), cv2.COLOR_GRAY2RGB)
        image = cv2.cvtColor(image, cv2.COLOR_RGBA2RGB)
    if opacity != 1 and (not overlay or inverse is not None):
        image = cv2.convertScaleAbs(image, alpha=opacity)
    return image, inverse, opacity


class _Interpolation:
    """One lazily opened backend for all active layers of a single export."""
    def __init__(self, cancel, report):
        self.cancel = cancel
        self.engine = None
        self.stats = report if report is not None else {}
        self.stats.update(effect='rife2x', clips=0, backend='', interpolated=0,
                          skippedCuts=0, skippedTiming=0, skippedEnds=0)

    def close(self):
        if self.engine is not None:
            self.engine.close()
            self.engine = None

    def middle(self, left, right, fraction):
        if self.cancel.is_set():
            raise InterruptedError()
        if self.engine is None:
            try:
                from rife_engine import Interpolator
                self.engine = Interpolator()
            except InterruptedError:
                raise
            except Exception as error:
                raise RuntimeError('AI 补帧引擎加载失败，请检查模型和推理组件 · ' + str(error)) from error
        if self.cancel.is_set():
            raise InterruptedError()
        # The model sees the entire picture, including the scoreboard. Cover the
        # union in both inputs when a name slides, fades, appears or disappears.
        boxes = left.boxes
        colors = left.cover_colors
        a, b = left.rgb, right.rgb
        if left.boxes != right.boxes:
            boxes += right.boxes
            colors += right.cover_colors
            a, b = a.copy(), b.copy()
            paint(a, boxes, colors)
            paint(b, boxes, colors)
        elif boxes:
            colors = tuple(tuple(int(v+(w-v)*fraction+.5) for v,w in zip(c,d))
                           for c,d in zip(colors, right.cover_colors))
        try:
            rgb = self.engine.middle(a, b, fraction)
        except InterruptedError:
            raise
        except Exception as error:
            raise RuntimeError('AI 补帧推理失败 · ' + str(error)) from error
        if self.cancel.is_set():
            raise InterruptedError()
        if not isinstance(rgb, np.ndarray) or rgb.shape != a.shape or rgb.dtype != np.uint8:
            raise ValueError('AI 补帧返回的画面尺寸或格式不正确')
        self.stats['backend'] = self.engine.backend
        self.stats['interpolated'] += 1
        return _Picture(rgb, left.sar, left.turns, False, boxes, colors)


class _Picture:
    """A source or intermediate picture, in unrotated source coordinates."""
    def __init__(self, rgb, sar, turns, alpha, boxes, colors=None):
        self.rgb = np.ascontiguousarray(rgb)
        self.sar, self.turns, self.alpha = sar, turns, alpha
        self.boxes = tuple(boxes)
        self.cover_colors = ()
        if self.boxes:
            if not self.rgb.flags.writeable:
                self.rgb = self.rgb.copy()
            self.cover_colors = paint(self.rgb, self.boxes, colors)
            if self.alpha:
                # A transparent video can encode glyph contours in its alpha
                # plane too. Cover the same rectangle as a saved freeze frame.
                h, w = self.rgb.shape[:2]
                for box in self.boxes:
                    x0, y0, x1, y1 = _rect(box, w, h)
                    self.rgb[y0:y1, x0:x1, 3] = 255
        self.small = self.display = self.cached = self.grade_state = None

    def thumbnail(self):
        if self.small is None:
            self.small = cv2.resize(self.rgb, (96, 54), interpolation=cv2.INTER_AREA)
        return self.small

    def transform(self, grade, size, key, overlay, still, cover=False, crop=None, edge=None):
        # A photo or slow-motion source frame can span several output frames.
        # Re-grade from the clean, protected source, never from a prior result.
        if self.grade_state != grade.state:
            self.display = self.cached = None
            self.grade_state = grade.state
        if self.cached is not None and edge is None:
            return self.cached
        sar = 1 / self.sar if self.turns % 2 else self.sar
        if self.display is None:
            image = grade.apply(self.rgb)
            # Resample the local backing after grading. Strict mode stays black.
            if self.boxes and image is not self.rgb:
                paint(image, self.boxes, protected=True)
            if image.shape[2] == 4:
                image = cv2.cvtColor(image, cv2.COLOR_RGBA2mRGBA)
            if self.turns:
                image = np.ascontiguousarray(np.rot90(image, self.turns))
            if grade.steps:
                image = grade.filter(image, sar)
                if self.boxes:
                    # Map a view back to the HUD's axes to repaint after a
                    # blur, inversion or flip. Never restore any source text.
                    view = image[:, ::-1] if grade.horizontal else image
                    if grade.vertical:
                        view = view[::-1]
                    if self.turns:
                        view = np.rot90(view, -self.turns)
                    paint(view, self.boxes, protected=True)
            self.display = image
        image = _overlay_edge(self.display, edge) if edge else self.display
        if crop and any(crop):
            image = _crop(image, crop, grade, overlay)
        result = _transform(image, size, sar, key, overlay, cover)
        if still and edge is None:
            self.cached = result
        return result


def _cut(left, right):
    # A high global jump, or a moderate jump with a largely new colour
    # distribution. Local motion on an otherwise stable field is not a cut.
    a, b = left.thumbnail(), right.thumbnail()
    delta = sum(cv2.mean(cv2.absdiff(a, b))[:3]) / 3
    if delta < 30:
        return False
    if delta >= 70:
        return True
    def histogram(image):
        return cv2.calcHist([image], [0, 1, 2], None, [8, 8, 8], [0, 256] * 3)
    overlap = cv2.compareHist(histogram(a), histogram(b), cv2.HISTCMP_INTERSECT)
    return overlap < a.shape[0] * a.shape[1] * .5


class _Layer:
    def __init__(self, clip, asset, size, mode, cancel, fx=None, end=None, seek_time=None):
        self.clip = clip
        self.asset = asset
        self.size = size
        self.overlay = clip['track'] != 'V1'
        if mode == 'off' and effects.enabled(clip, 'nameMask'):
            mode = 'smart'
        self.mask = FeedMask(mode if asset['kind'] == 'video' else 'off')
        tracks = clip.get('keyframes', {})
        self.ramp = 'speed' in tracks
        self.motion = tuple(k for k in _MOTION if k in tracks)
        self.timed = tuple(fx for fx in clip.get('effects', ()) if fx['id'] in _CLIP_FX and
                           (fx['enabled'] or 'fx.'+fx['id']+'.enabled' in tracks))
        self.crop = tuple(clip.get(k, 0) for k in _CROP)
        self.dynamic_crop = any(k in tracks for k in _CROP)
        self.still = (not self.timed and not self.dynamic_crop and len(clip['keys']) == 1
                      and all(len(tracks[k]) == 1 for k in self.motion))
        self.dynamic_grade = any(k in _COLOUR or k.startswith('fx.') and not k.startswith(_CLIP_TRACKS)
                                 for k in tracks)
        self.grade = None if self.dynamic_grade else _Grade(clip)
        self.max_zoom = (max(k['value'] for k in tracks['scale']) if 'scale' in tracks else
                         max(k['scale'] for k in clip['keys']))
        self.fx = fx
        self.stop = clip['z']
        if fx is not None:
            effects.validate(clip, asset)
            fx.stats['clips'] += 1
            if end is not None:
                self.stop = min(self.stop, clip['a'] + end - clip['at'])
        offset = 0
        if seek_time is not None and asset['kind'] == 'video':
            local = max(0, seek_time - clip['at'])
            offset = keyframes.source_offset(clip, local / clip['duration']) if self.ramp else local * clip['speed']
            offset = min(offset, clip['z'] - clip['a'])
        self.decoder = (_reverse_decode(asset, clip['a'], clip['z'], cancel, interpolate=fx is not None, seek_offset=offset)
                        if clip.get('reverse') else _decode(asset, clip['a'] + offset, cancel, interpolate=fx is not None))
        self.reformat = av.video.reformatter.VideoReformatter()
        self.current = self.pending = None
        self.left = self.right = self.middle = self.middle_time = self.pair = None

    def close(self):
        self.decoder.close()
        self.current = self.pending = self.left = self.right = self.middle = None

    def _prepare(self, record):
        t, frame, sar, _, _ = record
        alpha = frame.format.name == 'pal8' or any(p.is_alpha for p in frame.format.components)
        if self.fx is not None and alpha:
            raise ValueError(self.clip['track'] + ' AI 补帧不支持带透明通道的视频 · ' + self.asset['name'])
        boxes = self.mask.boxes(frame, t)
        w, h = frame.width, frame.height
        turns = round(frame.rotation / 90) % 4
        # Keep the same resampling path when a name appears or disappears.
        # The boxes are scaled from HUD coordinates, before any layer motion.
        if not alpha and not turns and self.max_zoom <= 100:
            w, h = _fit(w, h, *self.size, sar)
            sar = 1
        if self.fx is not None and (w > 1920 or h > 1080):
            w, h = _fit(w, h, 1920, 1080, 1)
        space = frame.colorspace
        if space in (0, 2) and not frame.format.is_rgb:
            space = 1 if frame.height >= 720 else 5
        rgb = self.reformat.reformat(frame, width=w, height=h, format='rgba' if alpha else 'rgb24',
                                     src_colorspace=space, interpolation='BICUBIC', threads=2)
        image = rgb.to_ndarray()
        if boxes and rgb is frame:
            image = image.copy()
        return _Picture(image, sar, turns, alpha, boxes)

    def _check_pair(self):
        # Count each rejected source pair once, even for a long timestamp gap.
        if self.pending is None or self.pending[0] >= self.stop - self.pending[3]:
            return 'skippedEnds'
        t, frame, _, tol, timed = self.current
        u, other, _, _, next_timed = self.pending
        if t < self.clip['a'] - tol:
            return 'skippedEnds'
        if (not timed or not next_timed or not 0 < u - t <= _MAX_GAP or
                self.current[2] != self.pending[2] or
                (frame.width, frame.height, frame.rotation) != (other.width, other.height, other.rotation)):
            return 'skippedTiming'
        self.right = self._prepare(self.pending)
        if _cut(self.left, self.right):
            return 'skippedCuts'
        return 'valid'

    def _resample(self, target):
        # Each output instant can fall anywhere between two presentations.
        # Cache cut detection per pair, but only reuse the same instant.
        elapsed = target - self.current[0]
        if elapsed <= _SNAP:
            return self.left
        if self.pair is None:
            self.pair = self._check_pair()
            if self.pair != 'valid':
                self.fx.stats[self.pair] += 1
        if self.pair != 'valid':
            return self.left
        if self.middle is None or self.middle_time != target:
            fraction = elapsed / (self.pending[0] - self.current[0])
            self.middle = self.fx.middle(self.left, self.right, fraction)
            self.middle_time = target
        return self.middle

    def sample(self, time, edge=None):
        local = max(0, time - self.clip['at'])
        u = local / self.clip['duration']
        offset = keyframes.source_offset(self.clip, u) if self.ramp else local * self.clip['speed']
        target = self.clip['a'] + offset
        if self.current is None:
            self.current = next(self.decoder, None)
            if self.current is None or self.current[0] >= self.stop - 1e-8:
                raise ValueError('没有可读取的画面 · ' + self.asset['name'])
            self.pending = next(self.decoder, None)
        # Only the two adjacent decoded frames of this clip are retained.
        while self.pending is not None:
            t, _, _, tol, _ = self.pending
            if t >= self.stop - (tol if self.fx else 1e-8):
                break
            # Prefer the nearest original if a burst places two in the snap
            # window. In particular never replace an exact match with a later one.
            lead = min(_SNAP, abs(target - self.current[0])) if self.fx else tol
            if t > target + lead:
                break
            if self.fx and t <= self.current[0]:
                # A duplicate or regressing stamp cannot start a new pair.
                self.current = (*self.current[:4], False)
                self.pending = next(self.decoder, None)
                self.right = self.middle = self.pair = None
                continue
            self.current = self.pending
            self.pending = next(self.decoder, None)
            self.left = self.right
            self.right = self.middle = self.pair = None
        if self.left is None:
            self.left = self._prepare(self.current)
        picture = self._resample(target) if self.fx is not None else self.left
        if self.dynamic_grade:
            state = _grade_state(self.clip, u)
            if self.grade is None or self.grade.state != state:
                self.grade = _Grade(self.clip, state)
        if edge is None and picture.cached is not None and picture.grade_state == self.grade.state:
            return picture.cached
        key = interp(self.clip['keys'], u)
        for name in self.motion:
            key[name] = keyframes.value(self.clip, name, u, key[name])
        cover = _animate(self.clip, self.timed, key, local, u) if self.timed else False
        crop = self.crop
        if self.dynamic_crop:
            crop = tuple(keyframes.value(self.clip, k, u, default) for k, default in zip(_CROP, crop))
        return picture.transform(self.grade, self.size, key, self.overlay, self.still, cover, crop, edge)


def _ink(image, reverse, phase):
    """Use the same two colours and leading edge as the original BGR swipe."""
    h, w = image.shape[:2]
    mask = _scaled_matte('ink-map.png', w, h, reverse)
    levels = np.arange(256) / 255
    if phase < 1:
        accent, body = levels < phase+.055, levels < phase-.01
    else:
        accent, body = levels > phase-1.05, levels > phase-1
    # Both regions are a function of the same eight-bit mask. Build tiny
    # lookup tables instead of unpacking it into full-size float planes.
    colors = np.zeros((256, 1, 3), np.uint8)
    colors[accent] = (233, 255, 10)
    colors[body] = (16, 15, 23) if reverse else (87, 44, 229)
    layer = cv2.applyColorMap(mask, colors)
    inside = cv2.LUT(mask, accent.astype(np.uint8))
    return cv2.copyTo(layer, inside, image.copy())


def centered(image, kind, fraction):
    """Post-composite transition. The clip and audio clocks keep their cut."""
    u = fraction
    if not 0 < u < 1:
        return image
    if kind == 'squidSpin':
        return _squid_spin(image, u, 2*min(u,1-u))
    if kind == 'inkCurtain':
        return _ink_curtain(image, u, 2*min(u,1-u))
    if kind in ('inkWipe', 'inkWipeDark'):
        return _ink(image, kind == 'inkWipeDark', 2*u)
    h, w = image.shape[:2]
    a = 1-abs(2*u-1)
    m = a*a*(3-2*a)
    if kind == 'zoomPunch':
        if m < .01:
            return image
        total = np.zeros_like(image, dtype=np.float32)
        for zoom in np.linspace(1+.02*m, 1+.18*m, 7):
            matrix = np.float32([[zoom, 0, w*.5*(1-zoom)], [0, zoom, h*.54*(1-zoom)]])
            warped = cv2.warpAffine(image, matrix, (w, h), flags=cv2.INTER_LINEAR,
                                    borderMode=cv2.BORDER_REPLICATE)
            cv2.accumulate(warped, total)
        return cv2.convertScaleAbs(total, alpha=(1+.019*m)/7)
    if kind in ('whipLeft', 'whipRight'):
        sign = -1 if (kind == 'whipLeft') == (u < .5) else 1
        return _shift(_horizontal_blur(image, .06*m*w), sign*.24*m*w)
    if kind == 'snapBlur':
        return _gaussian(image, 40*m*h/1080)
    if kind == 'glitchCut':
        out = np.empty_like(image)
        for j in range(18):
            y, end = round(h*j/18), round(h*(j+1)/18)
            if y < end:
                dx = .07*m*math.sin(13*j + math.floor(10*u)*4)*w
                out[y:end] = _shift(image[y:end], dx)
        return _split_rgb(out, m)
    if kind == 'flashCut':
        return _flash(image, .95*m)
    if kind == 'spinCut':
        matrix = cv2.getRotationMatrix2D(((w-1)/2, (h-1)/2), (-45 if u < .5 else 45)*m, 1+1.7*m)
        return cv2.warpAffine(image, matrix, (w, h), flags=cv2.INTER_LINEAR,
                              borderMode=cv2.BORDER_REFLECT_101)
    raise ValueError('无法渲染未知居中转场')


_REVEALS = ('wipeDiagonal','blinds','checker','radial','diamond','boxIris','splitVertical','noiseDissolve')


def _reveal_map(kind, w, h):
    """Arrival of the wipe edge at each pixel centre and its AA width in time."""
    x = (np.arange(w,dtype=np.float32)+.5)/w
    y = ((np.arange(h,dtype=np.float32)+.5)/h)[:,None]
    if kind == 'noiseDissolve':
        # Mix a fixed 960x540 grid so pausing, seeking and rendering repeat
        # the same grain pattern, independent of decode/frame rate.
        col = (2*np.arange(w,dtype=np.uint32)+1)*480//w
        row = (2*np.arange(h,dtype=np.uint32)+1)*270//h
        n = col + row[:,None]*960
        n ^= n >> 16
        n *= 0x7feb352d
        n ^= n >> 15
        n *= 0x846ca68b
        n ^= n >> 16
        return (n >> 8).astype(np.float32)/16777216, 0
    if kind == 'wipeDiagonal':
        return (x+y)*.5, .5*math.hypot(1/w,1/h)
    if kind == 'blinds':
        return (12*y)%1, 12/h
    if kind == 'checker':
        phase = (np.floor(x*16)+np.floor(y*9))%2
        return (phase+(16*x)%1)*.5, 8/w
    if kind == 'radial':
        return (np.arctan2(x-.5,(.5-y)*h/w)/math.tau)%1, 1/(math.pi*h)
    if kind == 'diamond':
        return np.abs(x-.5)+np.abs(y-.5), math.hypot(1/w,1/h)
    if kind == 'boxIris':
        return np.maximum(np.abs(2*x-1),np.abs(2*y-1)), 2/h
    if kind == 'splitVertical':
        return np.abs(2*y-1), 2/h
    raise ValueError('无法渲染未知划像')


_cached_reveal = lru_cache(maxsize=2)(_reveal_map)


@lru_cache(maxsize=1)
def _linear_light():
    srgb = np.arange(256,dtype=np.float32)/255
    linear = np.arange(65536,dtype=np.float32)/65535
    decode = np.where(srgb<=.04045,srgb/12.92,((srgb+.055)/1.055)**2.4)
    encode = np.where(linear<=.0031308,linear*12.92,1.055*linear**(1/2.4)-.055)
    return np.rint(decode*65535).astype(np.uint16), np.rint(encode*255).astype(np.uint8)


def transition(left, right, kind, fraction):
    t = min(1, max(0, fraction))
    if kind == 'cut':
        return right
    if kind in effects.CENTERED:
        return centered(left if t < .5 else right, kind, t)
    if t == 0 or t == 1:
        return right if t else left
    height, width = left.shape[:2]
    if kind == 'squidSpinReveal':
        # The closing half of the original plate supplies a travelling matte.
        # Its clear hole keeps outgoing pixels. Black reveals the incoming shot.
        hole = _squid_hole(width,height,0,.90*t**1.72).astype(np.float32)/255
        return cv2.blendLinear(left,right,hole,1-hole)
    if kind == 'filmDissolve':
        decode, encode = _linear_light()
        return encode[cv2.addWeighted(cv2.LUT(left,decode),1-t,cv2.LUT(right,decode),t,0)]
    if kind in _REVEALS:
        make = _cached_reveal if width*height <= 1920*1080 else _reveal_map
        arrival, aa = make(kind,width,height)
        if not aa:
            return cv2.copyTo(right,(arrival<t).view(np.uint8),left.copy())
        weight = np.clip((t-arrival)/aa+.5,0,1)
        if weight.shape[1] == 1:
            weight = cv2.repeat(weight,1,width)
        return cv2.blendLinear(left,right,1-weight,weight)
    if kind in ('pushUp','pushDown'):
        rows = math.floor(height*t+.5)
        if kind == 'pushUp':
            return np.concatenate((left[rows:], right[:rows]))
        return np.concatenate((right[height-rows:], left[:height-rows]))
    if kind == 'dissolve':
        return cv2.addWeighted(left, 1 - t, right, t, 0)
    if kind in ('dip', 'dipWhite'):
        scale = abs(2*t - 1)
        return cv2.convertScaleAbs(left if t < .5 else right, alpha=scale,
                                   beta=255*(1-scale) if kind == 'dipWhite' else 0)
    if kind in ('wipeUp', 'wipeDown'):
        height = left.shape[0]
        rows = round(height * t)
        if kind == 'wipeDown':
            return np.concatenate((right[:rows], left[rows:]))
        return np.concatenate((left[:height-rows], right[height-rows:]))
    split = round(width * t)
    if kind == 'splitOpen':
        start = (width - split)//2
        result = left.copy()
        result[:, start:start+split] = right[:, start:start+split]
        return result
    if kind == 'iris':
        if t == 0 or t == 1:
            return right if t else left
        x = 2*np.arange(width, dtype=np.float32)+1-width
        y = 2*np.arange(height, dtype=np.float32)+1-height
        disk = x*x + (y*y)[:, None] <= (width*width+height*height)*t*t
        return cv2.copyTo(right, disk.view(np.uint8), left.copy())
    if kind == 'wipe':
        return np.concatenate((right[:, :split], left[:, split:]), axis=1)
    if kind == 'wipeLeft':
        return np.concatenate((left[:, :width-split], right[:, width-split:]), axis=1)
    if kind == 'pushLeft':
        return np.concatenate((left[:, split:], right[:, :split]), axis=1)
    if kind == 'pushRight':
        return np.concatenate((right[:, width-split:], left[:, :width-split]), axis=1)
    return right


def _edge_at(clip, index, fps):
    """Map the first and last *displayed* frames of a half-open window to 0 and 1."""
    for field in ('edgeIn', 'edgeOut'):
        edge = clip.get(field)
        if not edge or not edge.get('enabled', True):
            continue
        entering = field == 'edgeIn'
        if entering:
            start = clip['at']
            end = start + edge['duration']
        else:
            end = clip['at'] + clip['duration']
            start = end - edge['duration']
        first = math.ceil(start*fps-1e-8)
        last = math.ceil(end*fps-1e-8)-1
        if first <= index <= last:
            # If exactly one frame lands in the window, keep its black endpoint.
            u = (index-first)/(last-first) if last > first else (0 if entering else 1)
            return edge['kind'], entering, u
    return None


def _edge_rgb(rgb, black, edge):
    kind, entering, u = edge
    left, right = (black, rgb) if entering else (rgb, black)
    return transition(left, right, kind, u)


def _overlay_edge(image, edge):
    # V2–V5 use black inside this layer's own footprint. Give the transition
    # straight RGB, then restore exactly the original alpha, crop and motion.
    if image.shape[2] == 3:
        return _edge_rgb(image, np.zeros_like(image), edge)
    coverage = cv2.cvtColor(cv2.extractChannel(image, 3), cv2.COLOR_GRAY2RGB)
    rgb = cv2.divide(image[:, :, :3], coverage, scale=255)
    blended = _edge_rgb(rgb, np.zeros_like(rgb), edge)
    result = image.copy()
    result[:, :, :3] = cv2.multiply(blended, coverage, scale=1/255)
    return result


def _primary(layer, time, index, fps, black):
    # The V1 edge covers this primary's complete canvas, before any V1
    # overlap and before higher layers are composited.
    rgb = layer.sample(time)[0]
    edge = _edge_at(layer.clip, index, fps)
    return _edge_rgb(rgb, black, edge) if edge else rgb


def _over(base, layer):
    colour, inverse, opacity = layer
    if inverse is None:
        if opacity == 1:
            return colour
        return cv2.addWeighted(base, 1 - opacity, colour, opacity, 0)
    under = cv2.multiply(base, inverse, scale=1/255)
    return cv2.add(under, colour, dst=under)


def poster_frame(project, time):
    """Composite the current edit at native size without replaying earlier clips."""
    from contextlib import closing
    import threading
    from sequence import check_file
    if project['seconds'] <= 0:
        raise ValueError('请先在时间线上添加画面')
    index = min(math.floor(time * 60 + 1e-6), max(0, math.ceil(project['seconds'] * 60 - 1e-6) - 1))
    assets = {m['id']: m for m in project['assets']}
    found = False
    for c in project['clips']:
        if c['track'] in effects.VISUAL_TRACKS and c['track'] not in project['muted'] and (
                c['at'] <= index / 60 + 1e-8 < c['at'] + c['duration']):
            m = assets[c['asset']]
            if m.get('offline'):
                raise ValueError('当前帧素材缺失，请先恢复素材')
            check_file(m)
            found = True
    if not found:
        raise ValueError('当前播放位置没有画面，请将播放头移到视频或图片上')
    with closing(pictures(project, assets, (1920, 1080), 60, index + 1, 'smart',
                          threading.Event(), still_index=index)) as stream:
        rgb = next(stream)
        ok, png = cv2.imencode('.png', cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR),
                               [cv2.IMWRITE_PNG_COMPRESSION, 2])
        if not ok:
            raise ValueError('无法生成当前帧')
        return png.tobytes()


def pictures(project, assets, size, fps, frame_count, mode, cancel, report=None, *, still_index=None):
    visible = [x for x in project['clips'] if x['track'] in effects.VISUAL_TRACKS
               and x['track'] not in project['muted']]
    # A dissolve can cover its entire predecessor. Pop ties in edit order.
    queue = sorted(visible, key=lambda x: x['at'])[::-1]
    # Pre-schedule the leading half too. No need to open the incoming
    # decoder early. A muted V1 also mutes its post-composite transitions.
    cuts = [x for x in queue if x['track'] == 'V1' and x.get('transition') in effects.CENTERED]
    black = np.zeros((size[1], size[0], 3), np.uint8)
    active = []
    fx = None
    try:
        for i in range(still_index or 0, frame_count):
            if cancel.is_set():
                raise InterruptedError()
            t = i / fps
            while queue and queue[-1]['at'] <= t + 1e-8:
                clip = queue.pop()
                if still_index is not None and clip['at'] + clip['duration'] <= t + 1e-8:
                    continue
                enabled = still_index is None and fps == 60 and effects.enabled(clip, 'rife2x')
                if enabled and fx is None:
                    fx = _Interpolation(cancel, report)
                active.append(_Layer(clip, assets[clip['asset']], size, mode, cancel,
                                     fx if enabled else None, project['seconds'],
                                     t if still_index is not None else None))
            primary = []
            overlays = []
            for layer in active[:]:
                x = layer.clip
                if x['at'] + x['duration'] <= t + 1e-8:
                    layer.close()
                    active.remove(layer)
                elif layer.overlay:
                    overlays.append(layer)
                else:
                    primary.append(layer)
            image = _primary(primary[0], t, i, fps, black) if primary else black
            if len(primary) == 2:
                new = primary[1]
                clip = new.clip
                image = transition(image, _primary(new, t, i, fps, black), clip['transition'],
                                   (t - clip['at']) / clip['overlap'])
            for overlay in sorted(overlays, key=lambda layer: effects.VISUAL_TRACKS.index(layer.clip['track'])):
                image = _over(image, overlay.sample(t, _edge_at(overlay.clip, i, fps)))
            center = (i+.5) / fps
            while cuts and center >= cuts[-1]['at'] + cuts[-1]['overlap']/2 - 1e-10:
                cuts.pop()
            if cuts:
                cut = cuts[-1]
                dt = center - cut['at']
                if dt > -cut['overlap']/2 + 1e-10:
                    u = .5 if abs(dt) < 1e-10 else .5 + dt/cut['overlap']
                    image = centered(image, cut['transition'], u)
            yield image
    finally:
        try:
            for layer in active:
                layer.close()
        finally:
            if fx is not None:
                fx.close()
