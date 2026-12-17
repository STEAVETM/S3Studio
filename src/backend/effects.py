"""Built-in effect registry and edit-time checks. Inference is owned by the renderer."""
from copy import deepcopy
from fractions import Fraction
import re

VISUAL_TRACKS=('V1','V2','V3','V4','V5','S1')
MEDIA_TRACKS=VISUAL_TRACKS+('A2','A3')
TRACKS=VISUAL_TRACKS+('A1','A2','A3')
BEAT_STYLES=('punch','beatZoom','shake','flash','impact','rgbSplit','directionBlur','glow')
TRIGGER_IDS=BEAT_STYLES[1:]
TRIGGER_FRAMES=10

def _item(ident,name,category,description,*,kind='effect',tracks=VISUAL_TRACKS,**extra):
    if ident in ('scheduleNotice','disconnectNotice','connectionErrorNotice','squidSpin','titlePop','beatKeys','grayscale'):
        extra['legacy']=True
    if ident in TRIGGER_IDS:
        category='踩点特效'
        extra.update(trigger='fx.'+ident+'.trigger',releaseFrames=TRIGGER_FRAMES)
    return dict(id=ident,name=name,category=category,description=description,
                kind=kind,tracks=list(tracks),**extra)

def _transition(ident,name,description,*,duration=None):
    timing={} if duration is None else dict(centered=True,defaultDuration=duration)
    if ident!='cut':timing['edgeTracks']=list(VISUAL_TRACKS)
    return _item(ident,name,'转场',description,kind='transition',tracks=('V1',),**timing)

def _adjustable(ident,name,category,description,*,low=1,high=100,default=35,step=1,unit='',**extra):
    return _item(ident,name,category,description,min=low,max=high,default=default,step=step,unit=unit,**extra)

def _param(ident,name,low,high,default,step,unit):
    return dict(id=ident,name=name,min=low,max=high,default=default,step=step,unit=unit)

def _notice(ident,name,description):
    return _adjustable(ident,name,'动效',description+'可调整弹窗的不透明度、缩放和垂直位置，正值向下。',
                       low=0,default=100,unit='%',valueName='不透明度',parameters=[
                           _param('scale','缩放',40,180,100,1,'%'),
                           _param('offsetY','垂直位置',-50,50,0,1,'%')])

_AUDIO=dict(audioOnly=True,tracks=MEDIA_TRACKS)
_LIMITER=dict(low=-24,high=0,step=.1,unit='dB',default=-3)

_ITEMS = (
    _item('rife2x','AI 补帧 · 30 → 60 fps','时间',
          '60 fps 导出时，在同一片段的相邻视频帧之间生成中间帧。仅支持 29.97 或 30 fps 的原速、不透明、恒定帧率视频。回放、预渲染与 30 fps 导出保留原帧。',
          videoOnly=True,sourceRates=[29.97,30],speed=1,outputFps=60,profiles=['480p60','720p60','1080p60']),
    _item('nameMask','自动遮挡昵称','隐私',
          '导出成片与提取定格图片时，按鱿鱼图标和提示框定位，遮住「击倒了」与昵称的整行文字。剪辑预览保留原画。全局严格遮挡优先，停用此效果仍保留全局遮挡设置。',videoOnly=True),
    _adjustable('chromaKey','色度键','抠像','移除绿幕、蓝幕或自定义颜色，透出下层画面。容差决定去除范围，柔边平滑轮廓，去溢色减轻边缘残色。先抠像再调色。',
                low=0,default=32,unit='%',valueName='容差',parameters=[
                    _param('r','红',0,255,0,1,''),_param('g','绿',0,255,255,1,''),
                    _param('b','蓝',0,255,0,1,''),_param('softness','柔边',0,100,15,1,'%'),
                    _param('spill','去溢色',0,100,65,1,'%')]),
    _item('beatKeys','踩点关键帧组','动效','在播放头处放置强度峰值，自动添加起势和回落关键帧。可选推近、震屏与闪光组合，或单独给一种动效踩点。',kind='control',
          styles=list(BEAT_STYLES),action='beatKeys',attack=3,release=10,strength=100),
    _adjustable('shake','震屏','动效','让本片段的画面快速抖动。可用强度关键帧控制震动幅度，设为 0 时画面稳定。',
                low=0,default=25,parameters=[_param('frequency','频率',1,20,10,.1,'Hz')]),
    _adjustable('impact','命中光效','动效','叠加放射状高光。用开关或强度关键帧限定命中光效出现的时间。',
                low=0,default=75),
    _adjustable('titlePop','动态封面','动效','开场弹出推近，并在片段中缓慢放大封面。可分别调整入场时长和强度。',
                low=0,default=75,parameters=[_param('duration','入场时长',.05,2,.25,.01,'秒')]),
    _notice('scheduleNotice','日程已更新','在画面上叠加日程更新提示。'),
    _notice('disconnectNotice','连接已中断','在画面上叠加断线提示。'),
    _notice('connectionErrorNotice','发生连接错误','在画面上叠加单行的连接错误提示。'),
    _adjustable('beatZoom','节拍推近','动效','按当前强度放大画面。在节拍处设置强度关键帧手动踩点，不自动识别 BPM。',
                low=0,default=60),
    _adjustable('flash','闪光','动效','提亮画面。用短促的强度关键帧配合节拍制造闪光。',
                low=0,default=35),
    _adjustable('rgbSplit','RGB 分离','动效','错开红、绿、蓝色通道，在画面边缘形成彩色重影。',
                low=0,default=35,parameters=[_param('angle','方向',0,360,0,1,'°')]),
    _adjustable('glow','柔光','动效','柔化并扩散画面中的亮部，营造发光效果。',
                low=0,default=40,parameters=[_param('radius','半径',1,60,12,1,'px')]),
    _adjustable('directionBlur','动感模糊','动效','沿指定方向模糊画面，突出运动感。0° 为水平方向。',
                low=0,default=45,parameters=[_param('angle','方向',0,180,0,1,'°')]),
    _adjustable('letterbox','宽银幕遮幅','动效','为画面上下添加黑边，调整强度改变遮幅高度。',
                low=0,default=70),
    _adjustable('blur','高斯模糊','画质','柔化整幅画面。强度越高，模糊范围越大。'),
    _adjustable('sharpen','锐化','画质','增强画面细节和边缘对比度。'),
    _adjustable('pixelate','马赛克','风格','用方格概括画面。强度越高，格子越大。'),
    _adjustable('vignette','暗角','风格','压暗画面边缘，突出画面中心。'),
    _item('flipH','水平镜像','变换','水平翻转，左右互换。'),
    _item('flipV','垂直镜像','变换','垂直翻转，上下互换。'),
    _adjustable('watercolor','水彩风','色彩','柔化纹理、分层晕染色块并勾勒边缘。',low=0,default=80,unit='%',valueName='强度',
                parameters=[_param('detail','笔触',1,12,5,1,'')]),
    _adjustable('pencil','彩铅画风','色彩','保留原片色彩和透明区域，用彩色铅笔勾勒轮廓、叠加排线与纸纹。笔触越大，描边范围越宽。',low=0,default=100,unit='%',valueName='强度',
                parameters=[_param('detail','笔触',1,12,5,1,'')]),
    _adjustable('shapeMask','蒙版','抠像','用椭圆或矩形保留局部画面，反选可挖空内部。位置和尺寸按源画面百分比计算。',low=0,default=100,unit='%',valueName='强度',
                parameters=[_param('shape','形状',0,1,0,1,''),_param('inverse','反选',0,1,0,1,''),
                    _param('centerX','中心 X',-50,150,50,.1,'%'),_param('centerY','中心 Y',-50,150,50,.1,'%'),
                    _param('sizeX','宽度',.1,200,50,.1,'%'),_param('sizeY','高度',.1,200,60,.1,'%'),
                    _param('rotation','旋转',-360,360,0,.1,'°'),_param('feather','羽化',0,100,4,.1,'%')]),
    _item('grayscale','黑白','色彩','移除颜色，保留明暗层次。'),
    _item('sepia','复古','色彩','将画面转换为暖棕色的旧照片色调。'),
    _item('invert','反相','色彩','反转各颜色通道，产生底片效果。'),
    _adjustable('vocalRemoval','人声消除','音频','减弱录播中居中的解说声，保留左右声道差异。若游戏音效或音乐也变弱，请降低强度。',
                low=0,high=100,default=90,unit='%',**_AUDIO),
    _adjustable('highPass','低切','音频','衰减截止频率以下的低频声音，减轻低频杂音。',
                low=20,high=1000,default=120,unit='Hz',**_AUDIO),
    _adjustable('lowPass','高频切除','音频','衰减截止频率以上的高频声音，柔化尖锐的音色。',
                low=1000,high=20000,default=12000,unit='Hz',**_AUDIO),
    _adjustable('stereoWidth','立体声宽度','音频','调节左右声道的差异。0% 合并为单声道，100% 保持原宽度。',
                low=0,high=200,default=100,unit='%',**_AUDIO),
    _adjustable('limiter','限幅器','音频','限制本片段声音的峰值。阈值越低，受限制的声音越多。',
                **_LIMITER,**_AUDIO),
    _transition('cut','直切','直接切换到下一段，两段不重叠。'),
    _transition('dissolve','交叉溶解','前一段淡出的同时，后一段逐渐显现。在单片头尾可从黑屏淡入或淡出至黑屏。'),
    _transition('dip','渐隐至黑','前一段淡至黑色，再由黑色淡入后一段。'),
    _transition('dipWhite','渐隐至白','前一段淡至白色，再由白色淡入后一段。'),
    _transition('wipe','向右划像','新画面从左向右揭开。'),
    _transition('wipeLeft','向左划像','新画面从右向左揭开。'),
    _transition('wipeUp','向上划像','新画面从下向上揭开。'),
    _transition('wipeDown','向下划像','新画面从上向下揭开。'),
    _transition('pushLeft','向左推入','新画面从右侧进入，将原画面向左推出。'),
    _transition('pushRight','向右推入','新画面从左侧进入，将原画面向右推出。'),
    _transition('zoomPunch','短推镜','在切点前后快速推近镜头，保留原剪辑点和声音位置。',duration=14/60),
    _transition('inkWipe','墨水转场','在切点前后用墨水覆盖并揭开画面，保留原剪辑点和声音位置。',duration=15/60),
    _transition('inkWipeDark','墨水转场 · 反向','反向展开墨水转场，保留原剪辑点和声音位置。',duration=14/60),
    _transition('squidSpin','鱿鱼旋转（旧版）','在切点前后用旋转的鱿鱼图案衔接两段画面。',duration=1),
    _transition('squidSpinReveal','鱿鱼旋转','旋转收拢鱿鱼蒙版，透明处保留上一段，黑色区域显示下一段。'),
    _transition('inkCurtain','墨水幕帘','在切点前后用墨水幕帘遮住并揭开画面。',duration=1),
    _transition('whipLeft','左甩镜','在切点前后快速向左甩动画面。',duration=.24),
    _transition('whipRight','右甩镜','在切点前后快速向右甩动画面。',duration=.24),
    _transition('snapBlur','模糊切换','在切点附近迅速模糊画面，再恢复清晰。',duration=.32),
    _transition('glitchCut','故障切换','在切点附近制造短暂的画面错位和故障感。',duration=.18),
    _transition('flashCut','闪光切换','在切点瞬间用亮光衔接两段画面。',duration=.16),
    _transition('spinCut','旋转切换','在切点前后短暂旋转画面。',duration=.30),
    _transition('iris','圆形划像','用逐渐扩大的圆形揭开下一段画面。'),
    _transition('splitOpen','中心展开','从画面中心向两侧展开下一段画面。'),
    _transition('filmDissolve','胶片溶解','在线性光空间交叠两段画面，保留亮部的光感。'),
    _transition('noiseDissolve','颗粒溶解','以细密的随机颗粒逐点显现下一段画面。'),
    _transition('wipeDiagonal','斜向划像','从左上角沿对角线揭开下一段画面。'),
    _transition('blinds','百叶窗','多条水平带同时向下展开。'),
    _transition('checker','棋盘划像','交错展开两组棋盘方格。'),
    _transition('radial','钟摆划像','从正上方顺时针扫过画面。'),
    _transition('diamond','菱形划像','从中心向四角展开菱形窗口。'),
    _transition('boxIris','矩形划像','从中心向外扩大矩形窗口。'),
    _transition('splitVertical','上下展开','从水平中线向上下展开下一段画面。'),
    _transition('pushUp','向上推入','新画面从底部进入，将原画面向上推出。'),
    _transition('pushDown','向下推入','新画面从顶部进入，将原画面向下推出。'),
    _adjustable('speed','变速','基础调节','调整播放速度或设置变速关键帧。倒放会将片段入出点内的画面与声音同时反向播放。',
                kind='control',tracks=MEDIA_TRACKS,low=.5,high=2,default=1,step=.01,unit='×'),
    _item('motion','运动','基础调节','使用关键帧调整位置、缩放、旋转与不透明度。关键帧之间线性插值。',kind='control'),
    _adjustable('crop','裁切','基础调节','按原画面宽高的百分比分别裁切左、右、上、下四边。裁切区域透明。',
                kind='control',low=0,default=0,step=.1,unit='%'),
    _item('color','调色','基础调节','调整亮度、对比度、饱和度与色相。',kind='control'),
    _item('sound','音频调整','基础调节','调整有声片段的增益以及淡入、淡出时长。−60 dB 为静音。',kind='control',**_AUDIO),
    _adjustable('masterLimiter','总线限幅','音频','限制整条时间线混音后的峰值，作用于所有声音。',
                kind='control',tracks=(),**_LIMITER),
)
_EFFECTS={item['id']:item for item in _ITEMS if item['kind']=='effect'}
IDS=tuple(_EFFECTS)
AUDIO_IDS=tuple(i for i in IDS if _EFFECTS[i].get('audioOnly'))
MASTER_DEFAULT=dict(enabled=False,value=_LIMITER['default'])
ADJUSTABLE=tuple(i for i in IDS if 'default' in _EFFECTS[i])
VALUE_RANGES={i:(_EFFECTS[i]['min'],_EFFECTS[i]['max']) for i in ADJUSTABLE}
PARAMETERS={i:{p['id']:p for p in _EFFECTS[i].get('parameters',())} for i in IDS}
TRANSITIONS=tuple(item['id'] for item in _ITEMS if item['kind']=='transition')
DEFAULT_DURATIONS={i['id']:i['defaultDuration'] for i in _ITEMS if i.get('centered')}
CENTERED=tuple(DEFAULT_DURATIONS)

def overlap(clip):
    """Timeline overlap in seconds. A centered effect leaves the cut in place."""
    if clip.get('transition') in CENTERED or clip.get('transition')=='cut':return 0
    return clip.get('overlap',0)

def coverage(clip):
    """Time reserved by an incoming transition on each side of its cut."""
    return clip['overlap']/2 if clip.get('transition') in CENTERED else overlap(clip)

def catalogue(*,text='',kind=None,track=None):
    terms=text.casefold().split()
    items=[]
    for item in _ITEMS:
        if kind and kind!=item['kind'] or (track and track not in item['tracks'] and track not in item.get('edgeTracks',())):continue
        if terms:
            words=' '.join(item[k] for k in ('id','name','category','description')).casefold()
            for param in item.get('parameters',()):
                words+=' '+param['id']+' '+param['name']
            if item['kind']=='transition':words+=' 视频过渡 视频转场'
            if item.get('centered'):words+=' 居中 固定切点 节拍 踩点'
            if item['id']=='impact':words+=' 闪光 命中高光'
            if item['id']=='titlePop':words+=' 片头 标题'
            if item['id']=='nameMask':words+=' 打码 遮名 名字 昵称 隐私 击倒 提示框 鱿鱼 整行'
            if item['id']=='shake':words+=' 振动 屏幕抖动 振屏'
            if item.get('trigger'):words+=' 踩点 单次 触发'
            if item['id']=='chromaKey':words+=' chroma key 色键 抠图 去背景 绿屏 蓝屏'
            if item['id']=='vocalRemoval':words+=' 去人声 解说 旁白 语音 人声分离 直播 录播'
            if item['id']=='highPass':words+=' 高通 滤波'
            if item['id']=='lowPass':words+=' 低通 滤波'
            if item['id']=='masterLimiter':words+=' 混音 总音量 限幅器'
            if item['id']=='sound':words+=' 原音 原声 音量 混音'
            if not all(term in words for term in terms):continue
        items.append(deepcopy(item))
    return {'items':items}

def strength(fx):
    return fx.get('value',_EFFECTS[fx['id']]['default'])

def parameter(fx,name):
    return fx.get(name,PARAMETERS[fx['id']][name]['default'])

def enabled(clip, ident):
    return ident in IDS and any(fx.get('id')==ident and fx.get('enabled') is True
                                for fx in clip.get('effects',()))

def stream_rate(stream):
    # Some Switch recordings include a final partial sample in the frame
    # count. Their nominal 30 Hz stream can report an average of 30.033 Hz.
    average = stream.average_rate
    nominal = stream.guessed_rate or stream.base_rate
    if not average:
        return nominal
    if not supported_rate(average) and supported_rate(nominal) and abs(float(average)-float(nominal)) < .10:
        return nominal
    return average

def asset_rate(asset):
    rate=asset.get('rate')
    if rate and 'vfr' not in asset and not supported_rate(rate):
        # Metadata saved by 1.1 only has the average. Allow a possible partial
        # end sample in the picker. Attaching still probes and checks the file.
        try:
            hz=float(Fraction(rate))
            n=float(asset['duration'])
            if n>=1 and 30<hz<30.10 and min(abs(hz-30),abs(hz-1/n-30))<.002:
                return '30'
        except (TypeError, KeyError, ValueError, OverflowError, ZeroDivisionError):
            pass
    return rate

def supported_rate(rate):
    """Allow 29.97, 30000/1001, 30p and equivalent numeric representations."""
    raw = str(rate).strip()
    match = re.fullmatch(r'([0-9]+(?:\.[0-9]+|/[0-9]+)?)\s*(?:fps|p)?',raw,re.I)
    if not match or len(raw)>64:
        return False
    try:
        hz = float(Fraction(match[1]))
    except (ValueError, ZeroDivisionError, OverflowError):
        return False
    return min(abs(hz-30),abs(hz-30000/1001)) <= .0001

def validate_values(values):
    if type(values) != list or len(values)>len(IDS):
        raise ValueError('片段效果列表无效或存在重复效果')
    seen = set()
    for fx in values:
        if (type(fx) != dict or fx.get('id') not in IDS
                or type(fx.get('enabled')) != bool or fx['id'] in seen):
            raise ValueError('效果必须包含有效的 id 和布尔值 enabled，且不能重复')
        ident=fx['id']
        seen.add(ident)
        for name in fx.keys()-{'id','enabled','value'}:
            param=PARAMETERS[ident].get(name)
            if not param:raise ValueError(_EFFECTS[ident]['name']+'不支持该参数')
            if type(fx[name]) not in (int,float) or not param['min']<=fx[name]<=param['max']:
                raise ValueError(f"{param['name']}需要在 {param['min']} 到 {param['max']}{param['unit']}之间")
        if 'value' in fx:
            spec=_EFFECTS[ident]
            if ident not in ADJUSTABLE:raise ValueError(spec['name']+'不支持调整强度')
            if type(fx['value']) not in (int,float) or not spec['min']<=fx['value']<=spec['max']:
                label=spec.get('valueName') or {'秒':'时长','dB':'阈值','Hz':'频率','%':'数值'}.get(spec['unit'],'强度')
                raise ValueError(f"{spec['name']}{label}需要在 {spec['min']} 到 {spec['max']}{spec['unit']}之间")
    return seen

def validate(clip, asset):
    seen=validate_values(clip.get('effects',[]))
    audio=seen.intersection(AUDIO_IDS)
    if audio and (clip['track'] not in MEDIA_TRACKS or asset['kind'] not in ('audio','video')
                  or not asset.get('hasAudio',asset['kind']=='audio')):
        raise ValueError('音频效果仅适用于 V1 至 V5、A2 或 A3 上的有声素材')
    if seen-audio and (clip['track'] not in VISUAL_TRACKS or asset['kind'] not in ('image','video')):
        raise ValueError('画面效果仅适用于 V1 至 V5 的视频和图片，或 S1 上的字幕')
    if asset['kind']!='video':
        for ident in seen:
            if _EFFECTS[ident].get('videoOnly'):
                raise ValueError(_EFFECTS[ident]['name']+'仅适用于视频片段')
    if 'rife2x' in seen:
        if asset.get('alpha'):
            raise ValueError('AI 补帧不支持带透明通道的视频')
        if asset.get('vfr'):
            raise ValueError('AI 补帧不支持可变帧率视频')
        if not supported_rate(asset_rate(asset)):
            raise ValueError('AI 补帧需要 29.97 或 30 fps 视频')
        tracks=clip.get('keyframes',{})
        speed=tracks.get('speed',[]) if type(tracks) is dict else None
        if (clip.get('speed',1)!=1 or type(speed) is not list or
                any(type(k) is not dict or k.get('value')!=1 for k in speed)):
            raise ValueError('AI 补帧仅适用于原速视频，请先移除补帧效果再变速')
