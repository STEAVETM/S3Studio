"""Immutable project text layers. The same transparent PNG is used by preview and export."""
import base64
import ctypes as ct
from contextlib import ExitStack
from functools import lru_cache
from pathlib import Path
import re
import json
from itertools import groupby

WIDTH, HEIGHT = 1920, 1080
TRACKS = ('V2','V3','V4','V5','S1')
FONTS = {
    'Noto Sans CJK SC Bold':'NotoSansCJKsc-Bold.otf','LXGW WenKai':'LXGWWenKai-Regular.ttf',
    'Splatoon1':'BlitzBold.otf', 'Splatoon2':'BlitzMain.otf',
    'DFPZongYiW7-GB':'DFP_GBZY7.ttf', 'DFPZongYiW9-GB':'DFP_GBZY9.ttf',
    'DFPHuaZongW5-B5':'DFPT_AZ5.ttf', 'DFPZongYiW9-B5':'DFPT_ZY9.ttf',
    'FOT-Kurokane Std EB':'FOT-KurokaneStd-EB.otf', 'FOT-Rowdy Std EB':'FOT-RowdyStd-EB.otf',
    'AsiaKCUBE-R':'AsiaKCUBE-R.ttf', 'AsiaKERIN-M':'AsiaKERIN-M.ttf',
    'nintendoP_DotGothic12-M_003':'nintendoP_DotGothic12-M.otf',
    'Sp Alterna':'SpAlterna-Regular.otf', 'Nin-SplatoonSorderNumber':'NinSplatoonSdodrNumber-Reg.otf'
}
DEFAULT = dict(font='Microsoft YaHei',size=80,bold=True,italic=False,color='#ffffff',
               outline=4,outlineColor='#10121b',background='#10121b',backgroundOpacity=0,
               align='center',anchor='middle')
SUBTITLE = dict(DEFAULT,size=54,outline=3,anchor='bottom')
_STAMP = r'(\d{1,4}):([0-5]\d):([0-5]\d)[,.](\d{1,3})'
_INTERVAL = re.compile(rf'{_STAMP}[ \t]*-->[ \t]*{_STAMP}')


def _ms(h,m,s,ms):
    return ((int(h)*60+int(m))*60+int(s))*1000+int(ms.ljust(3,'0'))


def cues(source):
    """Parse plain SubRip text without loading paths or interpreting embedded markup."""
    result=[]
    source=source.lstrip('\ufeff').replace('\r\n','\n').replace('\r','\n').strip()
    for i,block in enumerate(re.split(r'\n(?:[ \t]*\n)+',source),1):
        lines=block.split('\n')
        if lines[0].strip().isdigit():lines.pop(0)
        match=lines and _INTERVAL.fullmatch(lines[0].strip())
        if not match or any('-->' in line for line in lines[1:]):
            raise ValueError(f'SRT 第 {i} 条时间码或分隔空行有误')
        fields=match.groups()
        start,end=_ms(*fields[:4]),_ms(*fields[4:])
        if not 34<=end-start<=3600000:
            raise ValueError(f'SRT 第 {i} 条时长应为 34 毫秒至 1 小时')
        text='\n'.join(lines[1:]).strip()
        if not text or len(text)>1000:
            raise ValueError(f'SRT 第 {i} 条应包含 1 至 1000 字')
        if len(result)>=2000:raise ValueError('每条时间线最多 2000 个片段')
        result.append((start,end,text,i))
    result.sort(key=lambda row:row[0])
    for previous,current in zip(result,result[1:]):
        if previous[1]>current[0]:
            raise ValueError(f'SRT 第 {previous[3]} 和第 {current[3]} 条重叠，请先调整时间码')
    return result


def definition(text,fmt,subtitle=False):
    from toolkit import check,CAPTION_FORMAT,CAPTION_TEXT
    check(text,CAPTION_TEXT)
    check(fmt,CAPTION_FORMAT)
    text=text.replace('\r\n','\n').replace('\r','\n').strip()
    if not text or re.search(r'[\x00-\x08\x0b-\x1f\ud800-\udfff]',text):
        raise ValueError('请输入有效文字')
    fmt={**(SUBTITLE if subtitle else DEFAULT),**fmt}
    if not fmt['font'].strip() or re.search(r'[\x00-\x1f\ud800-\udfff]',fmt['font']):
        raise ValueError('请输入系统字体名称')
    for key in ('color','outlineColor','background'):
        if not re.fullmatch(r'#[a-fA-F0-9]{6}',fmt[key]):raise ValueError('颜色格式应为 #RRGGBB')
        fmt[key]=fmt[key].lower()
    return dict(text=text,format=fmt)


class _Startup(ct.Structure):
    _fields_=[('version',ct.c_uint),('callback',ct.c_void_p),('thread',ct.c_int),('codec',ct.c_int)]


@lru_cache(maxsize=1)
def _gdiplus():
    import atexit
    gd=ct.WinDLL('gdiplus.dll',winmode=0x800)  # System32
    token=ct.c_size_t()
    if gd.GdiplusStartup(ct.byref(token),ct.byref(_Startup(1)),None):
        raise ValueError('无法启动系统文字绘制服务')
    atexit.register(gd.GdiplusShutdown,token)
    return gd


@lru_cache(maxsize=1)
def _coverage():
    # Actual non-empty glyph outlines, excluding placeholder cmap entries.
    file=Path(__file__).resolve().parent/'fonts'/'coverage.json'
    return {k:frozenset(v) for k,v in json.loads(file.read_text('utf8')).items()}

def _face_for(name,char):
    cp=ord(char)
    if name not in FONTS or char.isspace():return name
    coverage=_coverage()
    if cp in coverage[FONTS[name]]:return name
    for other in ('Noto Sans CJK SC Bold','LXGW WenKai'):
        if cp in coverage[FONTS[other]]:return other
    return 'Microsoft YaHei'

@lru_cache(maxsize=len(FONTS))
def _private_collection(name):
    # Each file contains exactly one face. Use the family handle, since names
    # returned by Windows can change with the locale. No system registration.
    import atexit
    gd=_gdiplus()
    collection=ct.c_void_p()
    if gd.GdipNewPrivateFontCollection(ct.byref(collection)):
        raise ValueError('无法初始化内置字体')
    path=Path(__file__).resolve().parent/'fonts'/FONTS[name]
    if gd.GdipPrivateAddFontFile(collection,str(path)):
        gd.GdipDeletePrivateFontCollection(ct.byref(collection))
        raise ValueError('无法加载内置字体 '+name)
    atexit.register(gd.GdipDeletePrivateFontCollection,ct.byref(collection))
    return collection


def raster(caption):
    from refine import np
    gd=_gdiplus()
    f=caption['format']
    F=ct.c_float
    Rect=F*4
    def call(name,*args):
        status=getattr(gd,'Gdip'+name)(*args)
        if status:
            if name=='CreateFontFamilyFromName':raise ValueError('系统未安装该字体，请选择其他字体')
            if name=='AddPathString':raise ValueError('无法绘制该字体或字形，请更换字体或取消加粗、斜体')
            raise ValueError(f'绘制文字失败 · {name} ({status})')
    def create(name,release,*args):
        handle=ct.c_void_p()
        call(name,*args,ct.byref(handle))
        stack.callback(getattr(gd,'Gdip'+release),handle)
        return handle
    def argb(color,opacity=100):
        return ct.c_uint((round(opacity*255/100)<<24)|int(color[1:],16))
    # Render into caller-owned straight-alpha BGRA, releasing all native handles
    # before encoding. The paragraph uses a 5% horizontal safe area.
    pixels=np.zeros((HEIGHT,WIDTH,4),dtype=np.uint8)
    with ExitStack() as stack:
        bitmap=create('CreateBitmapFromScan0','DisposeImage',WIDTH,HEIGHT,WIDTH*4,
                      0x26200A,ct.c_void_p(pixels.ctypes.data))
        g=create('GetImageGraphicsContext','DeleteGraphics',bitmap)
        call('SetSmoothingMode',g,4)
        @lru_cache(None)
        def face(name):
            if name not in FONTS:return create('CreateFontFamilyFromName','DeleteFontFamily',name,None)
            font=ct.c_void_p()
            count=ct.c_int()
            call('GetFontCollectionFamilyList',_private_collection(name),1,ct.byref(font),ct.byref(count))
            if not font.value:raise ValueError('内置字库没有可用字体')
            # The collection owns the returned family. Release only our clone.
            return create('CloneFontFamily','DeleteFontFamily',font)
        fmt=create('CreateStringFormat','DeleteStringFormat',0x4000,0)
        call('SetStringFormatAlign',fmt,{'left':0,'center':1,'right':2}[f['align']])
        path=create('CreatePath','DeletePath',0)
        style=int(f['bold'])+2*int(f['italic'])
        size=f['size']
        family=f['font']
        pick=lambda c:_face_for(family,c)
        used={pick(c) for c in caption['text'] if not c.isspace()}
        if len(used)<=1:
            call('AddPathString',path,caption['text'],-1,face(next(iter(used),family)),style,F(size),
                 ct.byref(Rect(0,0,WIDTH*.9,100000)),fmt)
        else:
            # Lay out mixed scripts on the same baseline. Keep consecutive glyphs
            # in a single native run for kerning, shaping and outline fidelity.
            typ=create('StringFormatGetGenericTypographic','DeleteStringFormat')
            call('SetStringFormatFlags',typ,0x7804)
            @lru_cache(None)
            def metrics(name):
                font=face(name)
                em,up=ct.c_ushort(),ct.c_ushort()
                call('GetEmHeight',font,style,ct.byref(em))
                call('GetCellAscent',font,style,ct.byref(up))
                return create('CreateFont','DeleteFont',font,F(size),style,2),size*up.value/max(1,em.value)
            limit=WIDTH*.9
            rows=[]
            for line in caption['text'].split('\n'):
                row=[];length=0
                for name,chars in groupby(line,pick):
                    value=''.join(chars)
                    instance,up=metrics(name)
                    while value:
                        bounds=Rect()
                        call('MeasureString',g,value,-1,instance,ct.byref(Rect(0,0,1e6,1e6)),typ,ct.byref(bounds),None,None)
                        if length+bounds[2]<=limit or len(value)==1:
                            if length and length+bounds[2]>limit:
                                rows.append((row,length));row=[];length=0
                            row.append((name,value,length,up));length+=bounds[2];break
                        # Only wrap an overlong run. Measure its prefix with the
                        # actual face, avoiding UTF-16 splits within a codepoint.
                        n=max(1,int(len(value)*(limit-length)/bounds[2]))
                        n=min(n,len(value)-1)
                        while n>0:
                            call('MeasureString',g,value[:n],-1,instance,ct.byref(Rect(0,0,1e6,1e6)),typ,ct.byref(bounds),None,None)
                            if length+bounds[2]<=limit:break
                            n-=1
                        if n:
                            row.append((name,value[:n],length,up));length+=bounds[2];value=value[n:]
                        rows.append((row,length));row=[];length=0
                rows.append((row,length))
            for line,(row,length) in enumerate(rows):
                left=(limit-length)*{'left':0,'center':.5,'right':1}[f['align']]
                for name,txt,x,up in row:
                    call('AddPathString',path,txt,-1,face(name),style,F(size),
                         ct.byref(Rect(left+x,size*(1.4*line+1.2)-up,1e6,1e6)),typ)
        bounds=Rect()
        call('GetPathWorldBounds',path,ct.byref(bounds),None,None)
        x,y,w,h=bounds
        if w<=0 or h<=0:raise ValueError('没有可显示的文字')
        pad=f['outline']+12
        scale=min(1,(WIDTH*.9-2*pad)/w,(HEIGHT*.9-2*pad)/h)
        if scale*f['size']<12:raise ValueError('文字过多，请拆分为多个片段')
        left={'left':96+pad,'center':(WIDTH-w*scale)/2,'right':WIDTH-96-pad-w*scale}[f['align']]
        top={'top':54+pad,'middle':(HEIGHT-h*scale)/2,'bottom':HEIGHT-54-pad-h*scale}[f['anchor']]
        transform=create('CreateMatrix2','DeleteMatrix',F(scale),F(0),F(0),F(scale),
                         F(left-x*scale),F(top-y*scale))
        call('TransformPath',path,transform)
        if f['backgroundOpacity']:
            background=create('CreateSolidFill','DeleteBrush',argb(f['background'],f['backgroundOpacity']))
            call('FillRectangle',g,background,F(left-pad),F(top-pad),F(w*scale+2*pad),F(h*scale+2*pad))
        if f['outline']:
            pen=create('CreatePen1','DeletePen',argb(f['outlineColor']),F(2*f['outline']),2)
            call('SetPenLineJoin',pen,2)
            call('DrawPath',g,pen,path)
        brush=create('CreateSolidFill','DeleteBrush',argb(f['color']))
        call('FillPath',g,brush,path)
    return pixels


def png(caption,preview=False):
    from refine import cv2
    pixels=raster(caption)
    if preview:
        pixels=cv2.cvtColor(cv2.resize(cv2.cvtColor(pixels,cv2.COLOR_RGBA2mRGBA),(768,432),
                                       interpolation=cv2.INTER_AREA),cv2.COLOR_mRGBA2RGBA)
    ok,data=cv2.imencode('.png',pixels)
    if not ok:raise ValueError('文字图片编码失败')
    return data.tobytes()


def preview(d):
    src=d.get('srt')
    if src is not None:
        from toolkit import check,SRT
        check(src,SRT)
        rows=cues(src)
        body=rows[0][2]
    else:body=d.get('text')
    caption=definition(body,d.get('format',{}),d.get('track')=='S1')
    result=dict(image=base64.b64encode(png(caption,True)).decode('ascii'))
    if src is not None:result.update(count=len(rows),first=rows[0][0]/1000,last=rows[-1][1]/1000)
    return result
