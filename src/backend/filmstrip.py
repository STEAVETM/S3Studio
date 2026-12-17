"""Bounded, cancellable storyboard decoder for a range of source timestamps."""
import threading
from collections import OrderedDict
from pathlib import Path
from refine import av, np, cv2

slots=threading.BoundedSemaphore(2)

def render(job,a,z,count,stale):
    p=Path(job['path']);dur=job['meta'].get('duration',0)
    if job['status']!='已完成' or not 0<=a<z<=dur+.001 or not 4<=count<=36:
        raise ValueError('预览范围超出录像')
    s=p.stat()
    if not job['stamp'].startswith(f'{s.st_size}-{s.st_mtime_ns}-'):raise ValueError('原片已改变')
    key=(str(p),job['stamp'],round(a,5),round(z,5),count)
    with lock:
        if key in cache:
            cache.move_to_end(key)
            return cache[key]
    with slots:
        if stale():return None
        with av.open(str(p)) as c:
            v=c.streams.video[0]
            start=v.start_time or 0;tb=float(v.time_base)
            step=(z-a)/count
            targets=[a+(k+.5)*step for k in range(count)]
            sparse=step>1.3
            v.codec_context.thread_count=3 if sparse else 5
            v.codec_context.thread_type='SLICE' if sparse else 'AUTO'
            if sparse:v.codec_context.skip_frame='NONKEY'
            elif step>.12:v.codec_context.skip_frame='NONREF'
            v.codec_context.options={'skip_loop_filter':'all'}
            tiles=[]
            def seek(t):
                c.seek(start+int(t/tb),stream=v,backward=True)
            def tile(frame):
                return frame.reformat(width=128,height=72,format='bgr24',interpolation='FAST_BILINEAR').to_ndarray()
            if sparse:
                for t in targets:
                    if stale():return None
                    seek(t);f=next(c.decode(v),None)
                    if f is None:break
                    tiles.append(tile(f))
            else:
                seek(targets[0])
                for i,f in enumerate(c.decode(v)):
                    if i%8==0 and stale():return None
                    if f.pts is None:continue
                    t=(f.pts-start)*tb
                    if t+1e-5<targets[len(tiles)]:continue
                    pic=tile(f)
                    while len(tiles)<count and targets[len(tiles)]<=t+1e-5:tiles.append(pic)
                    if len(tiles)==count:break
            if not tiles:raise ValueError('无可解码帧')
            tiles.extend([tiles[-1]]*(count-len(tiles)))
            ok,arr=cv2.imencode('.jpg',np.hstack(tiles),[cv2.IMWRITE_JPEG_QUALITY,82])
            if not ok:raise ValueError('预览生成失败')
            buf=arr.tobytes()
    with lock:
        cache[key]=buf
        while len(cache)>48:cache.popitem(last=False)
    return buf

cache=OrderedDict()
lock=threading.Lock()
