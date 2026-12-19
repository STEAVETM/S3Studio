/* S3 Studio · 精剪。源时间、序列时间和归一化关键帧只在各自边界转换。 */
;(() => {
'use strict'
const curves=window.S3Curves
const root=$('fineRoot')
if(!root)return
const by=id=>$('fe'+id)
const q=s=>root.querySelector(s), all=s=>Array.from(root.querySelectorAll(s))
const attr=x=>esc(x).replaceAll("'",'&#39;')
const limit=(n,a,b)=>Math.max(a,Math.min(b,n))
const round=(n,d=6)=>+n.toFixed(d)
const end=c=>c.at+c.duration
const idOf=c=>c?.id
const frame=1/60, minimum=1/30, epsilon=.000001
const visualTrack=t=>t==='S1'||t?.startsWith('V')
const tracks=['S1','V5','V4','V3','V2','V1','A1','A2','A3']
const lanes={S1:'字幕',V5:'叠加',V4:'叠加',V3:'叠加',V2:'叠加',V1:'主轨',A1:'原声',A2:'配乐',A3:'音效'}
const overlayTrack=t=>t==='S1'||/^V[2-5]$/.test(t)
const transitions={cut:'直切',dissolve:'交叉溶解',dip:'渐隐至黑',dipWhite:'渐隐至白',
 wipe:'向右划像',wipeLeft:'向左划像',wipeUp:'向上划像',wipeDown:'向下划像',pushLeft:'向左推入',pushRight:'向右推入',
 iris:'圆形划像',splitOpen:'中心展开',zoomPunch:'短推镜',inkWipe:'墨水转场',inkWipeDark:'墨水转场 · 反向',
 whipLeft:'左甩镜',whipRight:'右甩镜',snapBlur:'模糊切换',glitchCut:'故障切换',flashCut:'闪光切换',spinCut:'旋转切换',
 squidSpin:'鱿鱼旋转（旧版）',squidSpinReveal:'鱿鱼旋转',filmDissolve:'胶片溶解',noiseDissolve:'颗粒溶解',
 wipeDiagonal:'斜向划像',blinds:'百叶窗',checker:'棋盘划像',radial:'钟摆划像',diamond:'菱形划像',boxIris:'矩形划像',splitVertical:'上下展开',pushUp:'向上推入',pushDown:'向下推入',inkCurtain:'墨水幕帘'}
const centeredDurations={zoomPunch:14/60,inkWipe:15/60,inkWipeDark:14/60,whipLeft:.24,whipRight:.24,snapBlur:.32,glitchCut:.18,flashCut:.16,spinCut:.30,squidSpin:1,inkCurtain:1}
function centered(kind){return Object.hasOwn(centeredDurations,kind)}
const transitionSpan=c=>c?(centered(c.transition)?c.overlap/2:c.overlap):0
const cutLeft=c=>c.at-(centered(c.transition)?c.overlap/2:0)
const cutRight=c=>c.at+transitionSpan(c)
const cutCenter=c=>centered(c.transition)?c.at:c.at+c.overlap/2
const colors={brightness:100,contrast:100,saturation:100,hue:0}
const pose={x:0,y:0,scale:100,rotate:0,opacity:100}
const cropDefaults={cropLeft:0,cropRight:0,cropTop:0,cropBottom:0}
const audioDefaults={gain:0,fadeIn:0,fadeOut:0}
const iconPaths={
 folder:'M2 6h7l2 2h11v12H2z M2 9h20',open:'M2 18V5h7l2 2h9v3M2 19l3-9h18l-3 9z',
 search:'M16 10a6 6 0 1 1-12 0 6 6 0 0 1 12 0M14.5 14.5L21 21',
 video:'M2 5h14v14H2zM16 10l6-4v12l-6-4z',audio:'M9 17V6l11-3v12M9 9l11-3M9 17a3 2.5 0 1 1-6 0 3 2.5 0 0 1 6 0M20 15a3 2.5 0 1 1-6 0 3 2.5 0 0 1 6 0',
 image:'M3 4h18v16H3zM3 17l5-5 4 4 3-3 6 6M17 9a1.5 1.5 0 1 1-3 0 1.5 1.5 0 0 1 3 0',
 play:'M6 3l14 9-14 9z',pause:'M6 4h3v16H6zM15 4h3v16h-3z',
 prev:'M6 4v16M19 5L9 12l10 7z',next:'M18 4v16M5 5l10 7-10 7z',
 back:'M3 5v14M20 5L6 12l14 7',forward:'M21 5v14M4 5l14 7-14 7',
 volume:'M3 9h5l5-5v16l-5-5H3zM16 8q4 4 0 8M19 5q7 7 0 14',
 mute:'M3 9h5l5-5v16l-5-5H3zM17 9l5 6M17 15l5-6',
 full:'M3 9V4h6M15 4h6v5M3 15v5h6M15 20h6v-5',
 move:'M12 2v20M2 12h20M8 6l4-4 4 4M8 18l4 4 4-4M6 8l-4 4 4 4M18 8l4 4-4 4',
 loop:'M4 9V7q0-2 2-2h14l-3-3m3 3-3 3M20 15v2q0 2-2 2H4l3 3m-3-3 3-3',
 arrow:'M5 3l14 10-7 1-4 7z', razor:'M3 14L14 3l7 7-11 11zM8 16l8-8M10 13l2 2M12 9l3 3',
 snap:'M3 4v9a9 9 0 1 0 18 0V4h-5v9a4 4 0 0 1-8 0V4zM3 9h5M16 9h5',
 split:'M4 3l16 16M4 21L20 5M9 6a3 3 0 1 1-6 0 3 3 0 0 1 6 0M9 18a3 3 0 1 1-6 0 3 3 0 0 1 6 0',
 trash:'M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7M14 10v7',
 undo:'M8 5L3 10l5 5M3 10h12q6 0 6 6v3', redo:'M16 5l5 5-5 5M21 10H9q-6 0-6 6v3',
 history:'M3 5v6h6M3 11a9 9 0 1 1 2 7M12 7v6l4 2',
 fit:'M4 4v16M20 4v16M4 12h16M8 8l-4 4 4 4M16 8l4 4-4 4',
 lock:'M5 10h14v11H5zM8 10V7a4 4 0 1 1 8 0v3M12 14v3',
 unlock:'M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0M12 14v3',
 eye:'M2 12Q12-3 22 12Q12 27 2 12zM15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0',
 blind:'M3 3l18 18M7 7q-3 1-5 5 4 7 12 7M10 5q7-2 12 7l-3 4',
 reset:'M3 4v6h6M3 10a9 9 0 1 1 2 8',key:'M3 12l9-9 9 9-9 9z',
 plus:'M5 12h14M12 5v14',minus:'M5 12h14',close:'M5 5l14 14M5 19L19 5',
 fx:'M4 21q4 0 5-9l1-5q1-5 6-4M5 9h10M14 13l7 7M14 20l7-7',
 down:'M5 9l7 7 7-7',right:'M9 5l7 7-7 7',left:'M15 5l-7 7 7 7',
 more:'M5 11v2M12 11v2M19 11v2',help:'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0M9 9a3 3 0 1 1 4 3q-1 .5-1 2M12 17v.1',
 grid:'M3 4h7v7H3zM14 4h7v7h-7zM3 14h7v6H3zM14 14h7v6h-7z',list:'M3 6h2m3 0h13M3 12h2m3 0h13M3 18h2m3 0h13'
}
function svg(name,size=16){
 const fill=['play','pause','prev','next','arrow'].includes(name)?'currentColor':'none'
 return '<svg width="'+size+'" height="'+size+'" viewBox="0 0 24 24" aria-hidden="true" fill="'+fill+'" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round"><path d="'+iconPaths[name]+'"/></svg>'
}
function btn(act,title,icon='',text='',cls=''){
 return '<button type="button" data-action="'+act+'" title="'+attr(title)+'" aria-label="'+attr(title)+'" class="feBtn '+cls+'">'+(icon?svg(icon):'')+text+'</button>'
}
const ctrl=act=>q('[data-action="'+act+'"]')
function toggle(act,on){const b=ctrl(act);if(b){b.classList.toggle('feOn',!!on);b.setAttribute('aria-pressed',String(!!on))}}
function playIcon(act,on){const b=ctrl(act);b.innerHTML=svg(on?'pause':'play');b.setAttribute('aria-pressed',String(!!on))}
function text(id,s){const b=by(id);if(b&&b.textContent!==String(s))b.textContent=s}
const gap='<i class="feGap"></i>',line='<i class="feLine"></i>'
const stamp=t=>timelineFrames.stamp(t,true)
function parseTime(value){
 const p=value.trim().replaceAll('：',':').split(':')
 if(p.length>4||!p.every(n=>/^\d+(\.\d*)?$/.test(n)))return NaN
 let f=0
 if(p.length===4){
  if(!p.every(n=>/^\d+$/.test(n))||+p[1]>=60||+p[2]>=60)return NaN
  f=+p.pop();if(f>=60)return NaN
 }
 return p.reduce((s,n)=>s*60+Number(n),0)+f/60
}
function assetURL(id,deck,t=0,c){return '/asset?id='+encodeURIComponent(id)+'&key='+encodeURIComponent(key)+'&deck='+deck+(c?.reverse?'&reverse='+encodeURIComponent(c.id)+'&range='+c.a+','+c.z:'')+(t>0?'#t='+t.toFixed(6):'')}
function thumb(a,t){return a?.job&&!a.offline?'/thumb?job='+encodeURIComponent(a.job)+'&time='+Math.max(0,t).toFixed(2)+'&key='+encodeURIComponent(key):''}
const clipName=c=>(c?.reverse?'倒放 · ':'')+(assets.get(c?.asset)?.name||'离线素材')
const kindNames={video:'视频',audio:'音频',image:'图片'}
const titleHtml=(label,id)=>'<b>'+label+'</b><span class="feName" id="fe'+id+'"></span>'
function layout(){
 root.innerHTML=
 '<div class="feMonitors">'+
 '<section class="fePanel feBin" id="feBin" aria-label="项目素材与效果库"><div class="feBar feBinTabs">'+
 btn('projectBin','项目素材','','项目','feText')+btn('effectLibrary','效果库','','效果库','feText')+btn('stockBin','浏览内置及个人常用素材','','内置素材','feText')+gap+
 btn('grid','切换缩略图与列表','list')+btn('import','导入视频、图片或音频','plus','导入','feText')+'</div>'+
 '<div class="feSearch">'+svg('search')+'<input type="search" id="feSearch" aria-label="搜索素材" placeholder="搜索名称或标签" autocomplete="off">'+
 '<input type="search" id="feEffectSearch" aria-label="搜索效果" placeholder="搜索效果或类别" autocomplete="off" hidden><input type="search" id="feStockSearch" placeholder="查找内置素材" aria-label="查找内置素材" hidden><small id="feCount"></small></div>'+
 '<div id="feStock" hidden></div><div id="feStockFoot" hidden class="feRow feBinFoot">'+btn('stockDir','打开个人素材文件夹','','打开目录','feText')+gap+btn('stockAdd','复制媒体到个人素材目录','plus','添加素材','feText')+'</div>'+
 '<div id="feLibrary" tabindex="0" aria-label="素材列表"><div id="feBinRows"></div></div>'+
 '<div class="feRow feBinFoot" id="feAssetFoot">'+btn('sync','从粗剪追加新素材或重建序列','reset','粗剪同步','feText')+gap+'<button type="button" class="feBtn feText" id="feMissing" data-action="missingList" hidden></button><small id="feBinInfo"></small></div>'+
 '<div id="feEffectList" hidden></div><div class="feRow feBinFoot" id="feEffectFoot" hidden>'+svg('fx',14)+'<small id="feEffectTarget"></small></div></section>'+
 '<section class="fePanel feMonitor" id="feSrc" aria-label="源监视器"><div class="feBar">'+titleHtml('源监视器','SourceName')+
 btn('sourceZoom','切换全片 / 入出点附近','','全片','feText')+btn('srcExpand','放大源监视器','full')+'</div>'+
 '<div class="feScreen" id="feSourceScreen"><video playsinline id="feSourceVideo" preload="auto"></video><img id="feSourceImage" hidden alt=""><canvas id="feSourceWave" hidden></canvas><div class="feEmpty" id="feSourceHint"></div></div>'+
 '<div class="feRow feSourceTimes"><input id="feSourceTC" class="feTime" aria-label="源时间码" title="源时间码 HH:MM:SS:FF · 60 帧网格，支持直接输入秒数">'+gap+'<span>入</span><input class="feTime" id="feMarkA" aria-label="源入点"><span>出</span><input class="feTime" id="feMarkZ" aria-label="源出点"></div>'+
 '<div id="feSourceRail" class="feRail"><i></i><b></b></div>'+
 '<div class="feRow feTransport">'+btn('markA','标记入点  I','','｛')+btn('markZ','标记出点  O','','｝')+btn('marksReset','恢复素材默认范围','reset')+gap+
 btn('sourcePrev','源上一帧','prev')+btn('sourcePlay','试听或播放源素材','play')+btn('sourceNext','源下一帧','next')+gap+
 '<select id="feTarget" aria-label="插入目标轨道"></select>'+btn('insert','插入到目标轨道，V1 在当前镜头之前 / 之后的最近剪辑点插入，其他轨道从播放头开始','plus','插入','feText feBlue')+'</div></section>'+
 '<section class="fePanel feMonitor feFocused" id="fePgm" aria-label="节目监视器"><div class="feBar">'+titleHtml('节目监视器','ProgramName')+
 '<button type="button" class="feBtn feText" id="feCover" data-action="cover" aria-haspopup="dialog" title="编辑视频封面"><img alt="" hidden><svg width="15" height="15" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.55"><rect x="2" y="3" width="16" height="14" rx="2"/><circle cx="7" cy="8" r="1.35"/><path d="m3 15 4-4 3 3 3-5 5 6"/></svg><span>封面编辑</span></button>'+
 btn('transform','直接在画面上拖动位置或缩放','move')+btn('solo','切换单 / 双监视器','','单屏','feText')+btn('pgmExpand','最大化节目监视器  `','full')+'</div>'+
 '<div id="feProgramScreen" class="feScreen"><div id="feOutput"><div id="feMainLayer"></div><div id="feOverlayLayer"></div><img id="feWarmPoster" hidden alt=""><div id="feBox" hidden><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i><b title="旋转 · Shift 吸附 15°" data-rotate></b></div></div><div class="feEmpty" id="feProgramHint"></div><span id="feMediaError" hidden></span></div>'+
 '<div class="feRow feSourceTimes"><input class="feTime" aria-label="成片时间码" title="成片时间码 HH:MM:SS:FF · 60 帧网格，支持直接输入秒数" id="feTC">'+gap+'<small id="fePlayback"></small><small id="fePreviewRate" title="节目监视器的目标刷新率，导出帧率不变"></small>'+gap+'<time id="feEnd"></time></div>'+
 '<div id="feProgramRail" class="feRail"><i></i><b></b></div>'+
 '<div class="feRow feTransport">'+btn('loop','循环播放选中片段（无选择时为整条序列）','loop')+gap+
 btn('back','上一个剪辑点  ↑','back')+btn('prev','上一帧  ←','prev')+btn('play','播放 / 暂停  空格','play')+btn('next','下一帧  →','next')+btn('forward','下一个剪辑点  ↓','forward')+gap+
 '<select id="fePreviewScale" aria-label="回放分辨率" title="回放与预渲染分辨率 · 不影响成片"><option value="1">完整</option><option value="2" selected>1/2</option><option value="4">1/4</option><option value="8">1/8</option></select>'+
 btn('volume','节目监听','','','feText')+'</div></section>'+
 '<section class="fePanel feEffects" aria-label="效果控件"><div class="feBar"><b>效果控件</b><span class="feName" id="feSelection"></span>'+btn('match','在源监视器中匹配当前帧  F','','匹配帧','feText')+'</div>'+
 '<div id="feInspector"></div></section>'+
 '</div><div id="feDivider" title="拖动调整监视器和时间线高度，双击还原"></div>'+
 '<section class="fePanel feSequence" aria-label="精剪时间线"><div class="feBar feTools"><b>序列</b><span id="feVersion"></span><span id="feSaved"></span>'+line+
 btn('undo','撤销  Ctrl+Z','undo')+btn('redo','重做  Ctrl+Shift+Z','redo')+btn('history','查看和恢复精剪版本','history','历史','feText')+line+
 btn('pointer','选择与移动工具  V','arrow')+btn('razor','剃刀工具  C','razor')+btn('snap','拖动时吸附剪辑点及播放头  S','snap')+line+
 btn('caption','添加文字、字幕或导入 SRT','','文字','feText')+btn('split','在播放头处分割选中片段  Ctrl+K','split','分割','feText')+btn('trimIn','将选中片段开头修剪到播放头  Q','','修入','feText')+btn('trimOut','将选中片段结尾修剪到播放头  W','','修出','feText')+btn('delete','删除选中片段，主轨自动闭合  Delete','trash')+
 gap+'<span class="feDim" id="feSummary"></span>'+btn('more','更多片段操作','more')+btn('help','快捷键和时间基准  ?','help')+'</div>'+
 '<div class="feTimeline"><div id="feLabels"></div><div id="feView" tabindex="0" aria-label="序列时间线"><div id="feScale"></div>'+
 tracks.map(t=>'<div class="feLane" data-lane="'+t+'"></div>').join('')+
 '<div id="fePressure" aria-hidden="true"></div><div id="feTail"></div><div id="feTargetLine" hidden></div><div id="feHead"></div><div id="feGhost" hidden></div></div>'+
 '<div id="feMeters" title="实际监听峰值 · dBFS"><div class="feRow"><span>L</span><span>R</span></div><div class="fePair"><i><b></b></i><i><b></b></i></div>'+
 '<div class="feDB">'+[0,-6,-12,-18,-24,-30,-36,-42,-48,-54,-60].map(n=>'<span>'+n+'</span>').join('')+'</div></div></div>'+
 '<div class="feRow feBottom">'+btn('fit','适配整个序列  \\','fit')+btn('zoomOut','缩小时间线  −','minus')+btn('zoomIn','放大时间线  +','plus')+btn('fitClip','适配当前片段','','片段','feText')+
 btn('followWindow','窗口跟随播放','','窗口跟随播放','feText')+
 btn('prerender','预渲染当前可见范围  Ctrl + Space','','预渲染','feText')+
 '<div id="feNavigator"><span><i></i><i></i></span><b></b></div><time id="feSpan"></time></div></section>'+
 '<div id="feTip" hidden></div><div id="feMenu" hidden></div>'+
 '<dialog id="feDialog"><div class="feRow"><h2></h2>'+gap+btn('dismiss','关闭','close')+'</div><div id="feDialogBody"></div></dialog>'
}
layout()
window.timelineFollow.bind(ctrl('followWindow'))
let project=null,assets=new Map(),clips=new Map(),rows={},primary='',currentTrack='V1',selected=new Set(),copied=null
let epoch=0,busy=false,stale=false,drag=null,activePanel='program',tab='clip',grid=true
const openControls=new Set()
const controlNames={clip:'片段信息',speed:'变速',motion:'运动',crop:'裁切',color:'调色',sound:'音频调整',added:'已添加',masterLimiter:'总线限幅'}
let roughRevision,mediaRevision
let conflict=null,saving=false,settled=false,passive=false,waitingEdit=null
let cursor=0,span=0,start=0,width=1,loop=false,snap=true,razor=false,transform=false,muted=false
function paintProgramMute(){
 const button=ctrl('volume')
 paintMuteButton(button,muted,'节目监听','不影响源监视器和成片。')
 button.classList.toggle('feOn',muted)
}
paintProgramMute()
let source=null,srcFrame=0,playing=false,drawFrame=0,rateDir=1,lastTick=0,navFrame=0,binFrame=0
let previewClip=null,volumeMix=null,peakAbort=null,editing=false
const enabled=()=>mode==='fine'&&!root.hidden
const preview=S3Preview.create({api,key,stamp,toast,button:ctrl('prerender'),
 get:()=>({start,span,cursor,playing,seconds:project?.seconds||0,
  ok:enabled()&&!!project&&!busy&&!editing&&!drag&&!conflict&&!stale&&!previewClip})})
let cachedPreview=false
const chosen=()=>clips.get(primary)
const locked=t=>project.locked.includes(t)||(['A1','V1'].includes(t)&&project.locked.some(l=>l==='V1'||l==='A1'))
const writable=c=>c&&!locked(c.track)
const focused=()=>previewClip||chosen()
function focusPanel(name){
 activePanel=name
 by('Src').classList.toggle('feFocused',name==='source')
 by('Pgm').classList.toggle('feFocused',name==='program')
}
function select(c,t=c?.track,keep=false){
 if(!keep)selected.clear()
 if(keep&&selected.has(c?.id)){selected.delete(c.id);c=clips.get([...selected].at(-1));t=c?.track}
 if(c)selected.add(c.id)
 primary=c?.id||'';currentTrack=t||'V1'
 transform=!!c&&selected.size===1&&visualTrack(t)
 if(c&&t?.startsWith('A')&&tab!=='added'&&assets.get(c.asset)?.hasAudio){
  tab='sound';openControls.add('sound')
 }
 repaintSelection()
 inspector();updateTools();redrawMedia()
}
function updateTools(){
 const c=chosen(),ok=writable(c),p=project
 ctrl('undo').disabled=busy||!p?.canUndo
 ctrl('redo').disabled=busy||!p?.canRedo
 ctrl('import').disabled=busy
 ctrl('cover').disabled=busy||!p
 ctrl('history').disabled=!p||busy
 ctrl('prerender').disabled=!p?.seconds||busy
 ctrl('sync').disabled=!p||busy
 ctrl('transform').disabled=!ok||!visualTrack(c.track)
 ctrl('fitClip').disabled=!c
 for(const act of ['trimIn','trimOut','split','delete'])ctrl(act).disabled=!ok||busy
 for(const act of ['play','prev','next','back','forward','loop'])ctrl(act).disabled=!p?.seconds
 ctrl('match').disabled=!c
 toggle('pointer',!razor);toggle('razor',razor);toggle('snap',snap);toggle('loop',loop);toggle('transform',transform)
 root.classList.toggle('feRazor',razor)
 text('Version',p?'v'+p.version:'')
 text('Summary',p?p.clips.length+' 段　'+stamp(p.seconds)+'　60 fps':'')
 text('Saved',busy?'处理中…':conflict?'处理冲突':stale?'有新版本':!p?'重试':p.incomplete?'粗剪待处理 '+p.incomplete:p.changed?'粗剪已更新':p.dirty?'已保存':'跟随粗剪')
 by('Saved').classList.toggle('feWarn',!busy&&(conflict||stale||!!p?.changed||!p))
 by('Saved').title=conflict?'本地调整尚未提交，点击处理冲突':!p||stale?'重新载入精剪':'粗剪同步选项'
 paintCatalog();updateEffectButtons(by('Inspector'))
}
let statusPending=false,mediaTimer=0
function invalidateMedia(id){
 binCache.delete(id);peaks.delete(id);peakQueue.delete(id)
 for(const deck of players)if(deck.clip?.asset===id)deck.clear()
}
function updateMissing(){
 const count=project.assets.filter(a=>a.offline).length
 by('Missing').hidden=!count;by('BinInfo').hidden=!!count
 text('Missing','素材缺失 · '+count)
}
async function checkMedia(force=false){
 if(!enabled()||!project||document.hidden||busy||statusPending||drag)return
 const snap=project
 statusPending=true
 try{
  const data=await api('fine',{action:'mediaStatus',force:force===true})
  if(snap!==project||!enabled()||busy||drag||mediaRevision!==data.mediaRevision)return
  let changed=false
  for(const item of snap.assets){
   if(item.hiddenFromBin)continue
   const reason=data.issues[item.id]||''
   if((item.offline||'')===reason)continue
   item.offline=reason;invalidateMedia(item.id);changed=true
   if(source?.id===item.id)sourceLoad(item,true,source)
  }
  if(changed){
   updateMissing();rebuildBin();drawLanes();redrawMedia()
   window.desktop?.projectInfo?.()
   if(by('Dialog').open&&by('DialogBody').querySelector('.feMissingList'))missingList()
  }
 }catch{}finally{statusPending=false}
}
window.addEventListener('focus',checkMedia)
document.addEventListener('visibilitychange',checkMedia)
function indexProject(p){
 for(const a of p.assets)if((a.offline||'')!==(assets.get(a.id)?.offline||''))invalidateMedia(a.id)
 project=p;assets=new Map(p.assets.map(a=>[a.id,a]));clips=new Map(p.clips.map(c=>[c.id,c]))
 updateMissing()
 S3Visual.prepare(p.clips,redrawMedia)
 S3PreviewFX.prepare(p.clips)
 rows={S1:[],V1:[],V2:[],V3:[],V4:[],V5:[],A2:[],A3:[]}
 for(const c of p.clips)rows[c.track].push(c)
 for(const list of Object.values(rows))list.sort((a,b)=>a.at-b.at)
 rows.A1=rows.V1
 // Older snapshots can carry a duration computed from V1 alone.
 p.seconds=p.clips.reduce((last,c)=>Math.max(last,end(c)),0)
 preview.update(p)
}
function accept(p,action,options){
 if(Number.isFinite(p.mediaRevision))mediaRevision=p.mediaRevision
 const old=project,oldClips=clips,oldPos=chosen()?.at||0
 const fit=!span||!old||span>=extent()-.001||options.fit
 const ratio=options.fit||!old?.seconds?1:Math.max(1,span/extent())
 indexProject(p)
 let focus=clips.get(primary)
 if(options.added)focus=p.clips.find(c=>!oldClips.has(c.id)&&(!options.track||c.track===options.track))||focus
 if(action==='freeze'&&p.frozenClip){
  focus=clips.get(p.frozenClip)||focus
  tab=plugins(focus).length?'added':'clip'
  openControls.add(tab);transform=false
 }
 if(options.jump&&focus)cursor=focus.at
 if(options.relative!=null&&focus)cursor=focus.at+focus.duration*options.relative
 if(!focus)focus=rows.V1.find(c=>c.at>=oldPos-.001)||rows.V1.at(-1)||p.clips[0]
 if(!old||options.fit){
  cursor=0;start=0;focus=rows.V1[0]||p.clips[0];tab=by('EffectList').hidden?'clip':'added'
  openControls.clear()
  if(tab==='added'||plugins(focus).length)openControls.add('added')
 }
 cursor=limit(cursor,0,p.seconds)
 primary=focus?.id||''
 if(!focus||currentTrack!=='A1'||focus.track!=='V1'||options.added)currentTrack=focus?.track||'V1'
 selected=new Set([...selected].filter(id=>clips.has(id)))
 if(options.added)transform=!!focus&&visualTrack(focus.track)
 if(!selected.has(primary)||options.added||options.fit)selected=new Set(primary?[primary]:[])
 const added=action==='import'?assets.get(p.stockAsset)||p.assets.find(a=>!sourceAssetsBefore.has(a.id)):action==='freeze'?assets.get(p.frozenAsset):null
 if(added&&action==='freeze'&&!p.frozenClip){solo(false);showEffectLibrary(false);focusPanel('source')}
 if(added)by('Search').value=''
 const pick=added||[assets.get(source?.id),assets.get(focus?.asset)].find(a=>a&&!a.hiddenFromBin)||p.assets.find(a=>!a.hiddenFromBin)
 if(added)folded.delete(added.folder)
 if(!old&&rows.V1.length)warmStart(rows.V1[0])
 sourceLoad(pick,!!added||!old)
 rebuildBin(!!added)
 updateTools();inspector();drawLabels();sizeMonitor()
 if(options.revealEffect)q('[data-installed="'+options.revealEffect+'"]')?.scrollIntoView({block:'nearest'})
 if(options.revealCut)q('.feCutControls')?.scrollIntoView({block:'nearest'})
 setViewport(start,fit?extent()*ratio:span)
 if(options.jump)followHead(true)
 renderCursor(true)
}
let sourceAssetsBefore=new Set()
function checkLocal(){
 return playing||srcFrame||drag||editing||root.contains(document.activeElement)&&document.activeElement.matches('input,select')||
  document.querySelector('dialog[open]:not(#agents):not(#projectDialog)')
}
function showConflict(){
 if(!conflict)return
 const {data,latest}=conflict
 const ops=data.ops||[]
 const local=ops.map(op=>{
  const c=clips.get(op.id)
  const title=c?c.track+' · '+clipName(c):op.track||''
  const values=Object.entries(op).filter(([k])=>!['id','asset','op','track'].includes(k)).map(([k,v])=>
   k==='masterLimiter'?'总线限幅 · '+(v.enabled?'启用':'停用')+' · '+v.value+' dB':
   k==='keyframes'?(Object.keys(v).map(id=>keyLabel(id)+' '+v[id].length+' 帧').join('、')||'清空独立关键帧'):
   k==='effects'?(v.length?v.map(f=>effectName(f.id)+(f.enabled?'（启用）':'（停用）')).join('、'):'移除片段效果'):
   k==='keys'?v.length+' 个关键帧':(fields[k]?.[0]||k)+' '+(typeof v==='number'?round(v,4):v)).join('，')
  return '<div class="feVersionRow">'+esc([title,values].filter(Boolean).join('　'))+'</div>'
 }).join('')
 // Positional inserts, splits and reorder operations cannot safely be replayed on another layout.
 const applicable=latest&&ops.length>0&&ops.every(op=>op.op==='set'&&latest.clips.some(c=>c.id===op.id&&c.asset===clips.get(op.id)?.asset&&c.track===clips.get(op.id)?.track))
 dialog('精剪有未提交的调整','<p>本地基于 v'+project.version+' 调整了「'+esc(data.title||'精剪')+'」。'+
  (latest?'当前工程已更新为 v'+latest.version+'。':'暂时无法获取当前工程。')+'</p>'+local+
  '<p class="feDim">'+(applicable?'选择应用时，仅将本次调整的字段写入新版本。关键帧改动将替换该片段的整组关键帧。':'请先复制调整记录，再读取最新版本并重新操作。')+'</p>'+
  '<div class="feRow">'+btn('copyConflict','复制本地更改记录','','复制调整','feText')+gap+btn('discardConflict','放弃未保存的操作并加载最新版本','','放弃并刷新','feText')+
  (applicable?btn('applyConflict','将本次参数写入最新版本','','应用到 v'+latest.version,'feText feBlue'):'')+'</div>')
}
function resolveConflict(keep){
 if(!conflict||busy)return
 const {latest,data}=conflict
 by('Dialog').close();conflict=null
 previewClip=null;editing=false;stale=false
 if(!keep)return request('get')
 if(!latest)return
 accept(latest,'get',{})
 return request('edit',data)
}
async function request(action,data={},options={}){
 if(!enabled())return
 if(conflict){showConflict();return}
 if(busy){
  if(passive&&action==='edit'&&!waitingEdit){waitingEdit={action,data,options};return}
  toast('正在保存，请稍候');return
 }
 const generation=epoch
 if(action==='import')sourceAssetsBefore=new Set(assets.keys())
 passive=!!options.passive;saving=!['open','get'].includes(action)
 busy=true;pause();updateTools()
 try{
  const payload={action,...data}
  if(!['get','open','import'].includes(action))payload.revision=project.revision
  const p=await api('fine',payload)
  if(generation!==epoch||!enabled())return
  if(passive&&(checkLocal()||waitingEdit)){stale=true;return}
  stale=false;previewClip=null
  accept(p,action,options)
  if(action==='freeze')toast((p.frozenClip?'已插入定格':'已保存定格素材')+' · 原片 '+round(p.frozenTime,3)+' 秒'+
   ({off:' · 未遮名',smart:' · 智能遮名，请复核',strict:' · 严格遮名'}[p.frozenMask]||''))
  if(options.message)toast(options.message)
  return p
 }catch(e){
  if(generation!==epoch||!enabled())return
  previewClip=null
  toast(e.message||'无法打开精剪工程')
  if(project&&!['open','get','import'].includes(action)){
   try{
    const p=await api('fine',{action:'get'})
    if(generation===epoch&&enabled()){
     if(action==='edit'&&p.revision!==project.revision){
      conflict={data,latest:p};stale=true;showConflict()
     }else accept(p,'get',{})
    }
   }catch{
    if(generation===epoch&&enabled()){
     stale=true
     if(action==='edit'){conflict={data,latest:null};showConflict()}
    }
   }
  }else if(!project)by('ProgramHint').innerHTML='无法载入精剪工程'+btn('reload','重新加载','','重试','feText')
 }finally{
  if(generation===epoch){
   busy=saving=passive=false;sourceAssetsBefore.clear();updateTools()
   if(waitingEdit){
    const item=waitingEdit;waitingEdit=null
    request(item.action,item.data,item.options)
   }
  }
 }
}
function edit(title,ops,options){
 if(!ops.length||!project)return
 return request('edit',{title,ops},options)
}
function setClip(c,values,title,options){
 if(!writable(c))return toast('请先解锁相应轨道')
 if(values.keyframes?.speed!==c.keyframes?.speed&&values.keyframes&&cursor>=c.at&&cursor<=end(c))
  options={relative:relative(c),...options}
 return edit(title,[{op:'set',id:c.id,...values}],options)
}
function status(version,rough,media){
 if(!enabled()||!Number.isFinite(+version))return
 const roughChanged=rough!==undefined&&rough!==roughRevision
 const mediaChanged=media!==undefined&&media>(mediaRevision??-1)
 if(!project||busy||conflict||+version===project.version&&!roughChanged&&!mediaChanged&&!stale)return
 if(checkLocal()){
  stale=true;updateTools();return
 }
 roughRevision=rough;mediaRevision=media
 request(roughChanged?'open':'get',{}, {passive:true})
}

/* 素材箱只挂载可见的行，标题、素材名和版本标签均按文本处理。 */
let binRows=[],binLength=0,binStamp='',folded=new Set()
function rebuildBin(reveal=false){
 const filter=by('Search').value.trim().toLowerCase(),list=by('Library')
 let top=0,target=null,n=0
 const lineHeight=grid?54:32
 binRows=[];binStamp=''
 const groups=new Map(['素材库','导入素材','配乐','历史引用'].map(f=>[f,[]]))
 for(const a of assets.values()){
  if(a.hiddenFromBin)continue
  if(filter&&![a.name,a.defaultName||'',a.folder,a.gameMode||'',a.selection?.note||'',a.selection?.weapon||'',...(a.tags||[])].some(s=>s.toLowerCase().includes(filter)))continue
  if(!groups.has(a.folder))groups.set(a.folder,[])
  groups.get(a.folder).push(a)
 }
 for(const [folder,items] of groups){
  if(!items.length&&(filter||folder==='历史引用'))continue
  binRows.push({folder,count:items.length,top,height:28});top+=28;n+=items.length
  if(!folded.has(folder)){
   for(const a of items){
    if(a.id===source?.id)target=top
    binRows.push({a,top,height:lineHeight})
    top+=lineHeight
   }
  }
 }
 const box=by('BinRows')
 binLength=top
 box.style.height=top+'px'
 if(reveal&&target!==null&&(target<list.scrollTop||target+lineHeight>list.scrollTop+list.clientHeight))list.scrollTop=Math.max(0,target-28)
 text('Count',assets.size+' 项')
 text('BinInfo',filter?n+' 项匹配':source?kindNames[assets.get(source.id)?.kind]+' · '+round(source.z-source.a,2)+'s':'')
 renderBin()
}
function renderBin(){
 const list=by('Library'),box=by('BinRows'),top=list.scrollTop
 const stamp=[top,list.clientHeight,source?.id].join('/')
 if(binStamp===stamp)return
 binStamp=stamp
 let html=''
 for(const item of binRows){
  const {a,folder,count,height}=item
  if(item.top+height<top-55)continue
  if(item.top>top+list.clientHeight+55)break
  const style='style="top:'+item.top+'px;height:'+height+'px"'
  if(!a){
   const foldedNow=folded.has(folder)
   html+='<button class="feFolder" '+style+' data-folder="'+attr(folder)+'" aria-expanded="'+!foldedNow+'">'+svg(foldedNow?'right':'down',13)+svg(foldedNow?'folder':'open')+esc(folder)+gap+'<small>'+count+'</small></button>'
   continue
  }
  const d=round(a.z-a.a,2)
  const tags=[...new Set([a.gameMode,...(a.tags||[])].filter(Boolean))]
  const title=a.name+(a.defaultName?'（'+a.defaultName+'）':'')+'　'+timelineFrames.stamp(a.a)+' – '+timelineFrames.stamp(a.z)+(tags.length?'　'+tags.join(' · '):'')+
    (a.selection?.note?'　'+a.selection.note:'')+'　拖入轨道或双击插入'
  html+='<div role="button" tabindex="0" class="feAsset '+(a.offline?'feOffline ':'')+(a.id===source?.id?'feSelected':'')+'" data-asset="'+attr(a.id)+'" '+style+' title="'+attr(a.offline?'素材缺失 · '+a.offline+' · '+a.name:title)+'">'+
   '<span class="feThumb '+(grid?'':'feListIcon')+'">'+(a.offline?'!':svg(a.kind,grid?21:16))+'</span>'+
   '<div class="feName">'+esc(a.name)+(grid?'<small>'+(a.offline?'素材缺失 · '+esc(a.offline):kindNames[a.kind]+'　'+(a.kind!=='image'?timelineFrames.stamp(a.a)+'　':'')+'<time>'+d+'s</time>')+'</small>':'')+'</div>'+(!grid?'<small>'+(a.offline?'素材缺失':d+'s')+'</small>':'')+'</div>'
 }
 box.innerHTML=html+(!assets.size||!binLength?'<p class="feNote" style="top:'+binLength+'px">'+(!assets.size?'从素材库选入片段、对局，或导入本地素材。':'没有匹配的素材')+'</p>':'')
 refreshBinThumbs()
}
// Keep decoded thumbnails, never full media elements, across virtual-row
// replacement. A new scroll position supersedes all work not yet started.
const binCache=new Map(),binPending=new Set()
let visibleThumbs=new Map(),thumbTimer=0
function binWave(slot,a){
 const data=peaks.get(a.id)
 if(!data?.length)return
 const wave=slot.querySelector('canvas')||document.createElement('canvas')
 if(!wave.parentNode)slot.replaceChildren(wave)
 drawPeaks(wave,data,a.a,a.z,'#69d3ba')
}
function displayThumb(id,img){
 const slot=visibleThumbs.get(id)
 if(!slot)return
 if(!img){slot.title='缩略图不可用，请检查原文件';return}
 if(assets.get(id)?.kind==='image')slot.classList.add('feTransparent')
 slot.replaceChildren(img)
}
function refreshBinThumbs(){
 visibleThumbs=new Map()
 clearTimeout(thumbTimer)
 if(!grid||by('Library').hidden||!enabled())return
 for(const row of by('BinRows').querySelectorAll('[data-asset]')){
  const id=row.dataset.asset,a=assets.get(id),slot=row.querySelector('.feThumb')
  if(!a||!slot||a.offline)continue
  visibleThumbs.set(id,slot)
  if(a.kind==='audio')binWave(slot,a)
  else if(binCache.has(id)){
   const img=binCache.get(id)
   binCache.delete(id);binCache.set(id,img);displayThumb(id,img)
  }
 }
 if(!warming)thumbTimer=setTimeout(loadBinThumbs,70)
}
function loadBinThumbs(){
 if(!enabled()||warming||by('Library').hidden)return
 const generation=epoch
 for(const [id,slot] of visibleThumbs){
  const a=assets.get(id)
  if(!a||a.offline||!slot.isConnected)continue
  if(a.kind==='audio'){requestPeaks(a);continue}
  if(binPending.size>=2||binCache.has(id)||binPending.has(id))continue
  binPending.add(id)
  const img=new Image()
  img.alt='';img.draggable=false;img.decoding='async'
  img.src='/asset-thumb?id='+encodeURIComponent(id)+'&key='+encodeURIComponent(key)
  const finish=pic=>{
   if(epoch!==generation)return
   binPending.delete(id)
   binCache.set(id,pic)
   while(binCache.size>72)binCache.delete(binCache.keys().next().value)
   displayThumb(id,pic)
   loadBinThumbs()
  }
  img.decode().then(()=>finish(img),()=>finish(null))
 }
}
by('Library').onscroll=()=>{if(!binFrame)binFrame=requestAnimationFrame(()=>{binFrame=0;renderBin()})}
by('Search').oninput=()=>{by('Library').scrollTop=0;rebuildBin()}
function chooseAsset(a){
 if(!a)return
 pause()
 focusPanel('source');sourceLoad(a,source?.id!==a.id)
 renderBin()
 if(root.classList.contains('feSolo'))solo(false)
}
by('Library').onclick=e=>{
 const f=e.target.closest('[data-folder]')?.dataset.folder
 if(f){if(folded.has(f))folded.delete(f);else folded.add(f);rebuildBin();return}
 const a=assets.get(e.target.closest('[data-asset]')?.dataset.asset)
 if(a)chooseAsset(a)
}
by('Library').ondblclick=e=>{if(e.target.closest('[data-asset]'))insertSource()}
by('Library').onkeydown=e=>{
 if(e.key==='Enter'){
  const a=assets.get(e.target.closest('[data-asset]')?.dataset.asset)
  if(a){e.preventDefault();chooseAsset(a)}
 }
}
const peaks=new Map(),peakQueue=new Set()
let peakActive=false
function requestPeaks(a){
 if(!a||a.offline||(!a.music&&a.kind!=='audio')||peaks.has(a.id)||peakQueue.has(a.id))return
 if(peakQueue.size<24){peakQueue.add(a.id);readNextPeak()}
}
async function readNextPeak(){
 if(!enabled()||warming||peakActive||!peakQueue.size)return
 const id=peakQueue.values().next().value,a=assets.get(id)
 if(!a){peakQueue.delete(id);return readNextPeak()}
 peakActive=true
 const generation=epoch
 let data=null
 try{
  const response=await fetch('/peaks?'+(a.music?'id='+encodeURIComponent(a.music):'asset='+encodeURIComponent(id))+'&key='+encodeURIComponent(key),{signal:peakAbort.signal})
  if(response.ok&&+response.headers.get('Content-Length')<=8*1024*1024)data=new Uint8Array(await response.arrayBuffer())
 }catch{}
 if(generation!==epoch)return
 peakQueue.delete(id);peakActive=false
 peaks.set(id,data)
 while(peaks.size>24)peaks.delete(peaks.keys().next().value)
 if(source?.id===id)sourceWave()
 if(visibleThumbs.has(id))binWave(visibleThumbs.get(id),a)
 for(const canvas of all('[data-peaks]'))if(canvas.dataset.peaks===id)drawClipWave(canvas)
 readNextPeak()
}
function drawPeaks(canvas,data,from,to,color,remap){
 const w=canvas.width=Math.max(1,Math.min(4096,Math.round(canvas.clientWidth*Math.min(2,devicePixelRatio))))
 const h=canvas.height=Math.max(1,Math.round(canvas.clientHeight*Math.min(2,devicePixelRatio)))
 if(!data?.length)return
 const ctx=canvas.getContext('2d')
 ctx.fillStyle=color
 for(let x=0;x<w;x++){
  const p=remap?remap(x/w):from+(to-from)*x/w,q=remap?remap((x+1)/w):from+(to-from)*(x+1)/w
  const a=Math.max(0,Math.floor(100*Math.min(p,q))),z=Math.min(data.length,Math.ceil(100*Math.max(p,q)))
  let peak=0
  for(let i=a;i<z;i+=Math.max(1,Math.floor((z-a)/256)))peak=Math.max(peak,data[i])
  const n=Math.max(1,Math.round(h*peak/255))
  ctx.fillRect(x,Math.floor((h-n)/2),1,n)
 }
}
const srcVideo=by('SourceVideo'),srcImage=by('SourceImage')
let warming=false,warmTimer=0
function warmStart(c){
 const a=assets.get(c.asset)
 if(!a||a.offline||a.kind!=='video')return
 warming=true
 const url=thumb(a,c.reverse?Math.max(c.a,c.z-frame):c.a),poster=by('WarmPoster')
 if(url&&!project.muted.includes('V1')){
  poster.src=url;poster.hidden=false
  poster.style.transform=animated(c,0);poster.style.filter=filterCSS(c)
  poster.style.opacity=String(poseAt(c,0).opacity/100)
 }
 sizeMonitor()
 players[0].prepare(c,0,false)
 warmTimer=setTimeout(finishWarm,3200)
}
function finishWarm(){
 if(!warming||!enabled())return
 clearTimeout(warmTimer);warming=false
 by('WarmPoster').hidden=true;release(by('WarmPoster'))
 const a=assets.get(source?.id)
 if(a?.kind==='video'&&!srcVideo.hasAttribute('src'))openSourceMedia(a)
 binStamp='';renderBin();drawLanes()
 readNextPeak();redrawMedia()
}
function openSourceMedia(a){
 if(a.offline)return
 srcVideo.src=assetURL(a.id,'source',source.t)
 srcVideo.load()
}
function release(el){
 if(!el.hasAttribute('src'))return
 if(el instanceof HTMLMediaElement){el.pause();el.removeAttribute('src');el.load()}
 else el.removeAttribute('src')
}
function sourcePause(){
 cancelAnimationFrame(srcFrame);srcFrame=0
 srcVideo.pause();playIcon('sourcePlay',false)
}
function sourceLoad(a,force=false,range=null){
 const change=a?.id!==source?.id||(a?.offline||'')!==(source?.offline||'')
 if(change||force){
  sourcePause()
  if(change){release(srcVideo);srcVideo.removeAttribute('poster');release(srcImage)}
  source=a?{id:a.id,offline:a.offline,a:range?.a??a.a,z:range?.z??a.z,t:range?.t??a.a,full:!!range?.full}:null
  if(a){
   srcVideo.hidden=a.kind!=='video'
   srcImage.hidden=a.kind!=='image'
   by('SourceWave').hidden=a.kind!=='audio'
   if(change&&!a.offline){
    if(a.kind==='image')srcImage.src=assetURL(a.id,'source')
    else{
     if(a.job)srcVideo.poster=thumb(a,source.a)
     if(!warming||a.kind!=='video')openSourceMedia(a)
    }
   }
   const target=by('Target'),prior=target.value
   const options=['S1','V1','V2','V3','V4','V5','A2','A3'].filter(t=>canPlace(a,t))
   target.innerHTML=options.map(t=>'<option value="'+t+'">'+t+'</option>').join('')
   if(options.includes(prior)&&range)target.value=prior
   if(source.t<source.a||source.t>source.z)source.t=source.a
   sourceSeek(source.t)
  }
 }
 if(!a){
  source=null
  by('SourceHint').hidden=false
  by('SourceHint').innerHTML=svg('folder',32)+'<strong>选择素材</strong>'+btn('importEmpty','导入视频、图片或音频','plus','导入素材','feText feBlue')
 }else{
  by('SourceHint').hidden=!a.offline
  if(a.offline)by('SourceHint').innerHTML='<strong>素材缺失</strong>'+esc(a.offline)
  else if(a.kind==='audio'){requestPeaks(a);sourceWave()}
 }
 text('SourceName',a?.name||'')
 by('SourceName').title=a?.name||''
 for(const el of by('Src').querySelectorAll('input,select,button:not([data-action="srcExpand"],[data-action="importEmpty"])'))el.disabled=!a||!!a.offline
 if(a?.kind==='image')ctrl('sourcePlay').disabled=true
 sourceTimes()
}
function sourceBounds(){
 if(!source)return [0,1]
 const a=assets.get(source.id),len=source.z-source.a
 if(source.full)return [0,a.duration]
 return [Math.max(0,source.a-Math.max(.5,len*.12)),Math.min(a.duration,source.z+Math.max(.5,len*.12))]
}
function sourceTimes(){
 const s=source
 for(const [k,v] of [['SourceTC',s?.t],['MarkA',s?.a],['MarkZ',s?.z]]){
  const input=by(k)
  if(document.activeElement!==input)input.value=stamp(v||0)
 }
 const [a,z]=sourceBounds()
 const pct=n=>limit((n-a)/(z-a)*100,0,100)+'%'
 const rail=by('SourceRail')
 rail.firstElementChild.style.left=pct(s?.a||0)
 rail.firstElementChild.style.right=s?'calc(100% - '+pct(s.z)+')':'100%'
 rail.lastElementChild.style.left=pct(s?.t||0)
 ctrl('sourceZoom').textContent=s?.full?'范围':'全片'
}
function sourceWave(){
 const a=assets.get(source?.id)
 if(a?.kind!=='audio')return
 drawPeaks(by('SourceWave'),peaks.get(a.id),...sourceBounds(),'#63d8b6')
 if(!peaks.get(a.id)){
  by('SourceHint').innerHTML=svg('audio',36)+'<strong>'+esc(a.name)+'</strong>'+timelineFrames.stamp(a.duration)
  by('SourceHint').hidden=false
 }else by('SourceHint').hidden=true
}
function sourceSeek(t){
 if(!source)return
 const a=assets.get(source.id)
 sourcePause()
 source.t=limit(t,0,a.duration)
 if(a.kind!=='image'&&srcVideo.readyState>=1)srcVideo.currentTime=source.t
 const [l,r]=sourceBounds()
 if(source.t<l||source.t>r){source.full=true;sourceWave()}
 sourceTimes()
}
function sourceMark(k,t=source?.t){
 if(!source)return
 const a=assets.get(source.id)
 if(!Number.isFinite(t)||t<0||t>a.duration||(k==='a'?source.z-t:t-source.a)<minimum-epsilon){
  sourceTimes();return toast('源入出点须在素材范围内，至少相隔 1/30 秒')
 }
 sourcePause();source[k]=t;sourceSeek(t);sourceWave()
 text('BinInfo',kindNames[a.kind]+' · '+round(source.z-source.a,2)+'s')
}
function sourcePlay(){
 if(!source||source.offline||assets.get(source.id).kind==='image')return
 finishWarm()
 if(!srcVideo.paused||srcFrame)return sourcePause()
 pause()
 focusPanel('source')
 if(source.t>=source.z-.005||source.t<source.a)sourceSeek(source.a)
 function tick(){
  srcFrame=0
  if(srcVideo.paused||!source)return
  source.t=srcVideo.currentTime
  if(source.t>=source.z-.003)return sourceSeek(source.z)
  sourceTimes();srcFrame=requestAnimationFrame(tick)
 }
 srcVideo.play().then(()=>{if(!srcVideo.paused){playIcon('sourcePlay',true);tick()}}).catch(e=>{if(e.name!=='AbortError')toast('浏览器无法预览该素材')})
}
srcVideo.onloadedmetadata=()=>{if(source)srcVideo.currentTime=source.t}
srcVideo.onended=()=>{if(source)sourceSeek(Math.min(source.z,srcVideo.currentTime))}
srcVideo.onerror=srcImage.onerror=()=>{
 if(!enabled()||!source||source.offline)return
 checkMedia(true)
 by('SourceHint').hidden=false;by('SourceHint').textContent='无法预览，请检查素材是否存在及浏览器解码支持'
 sourcePause()
}
function canPlace(a,t){return t==='S1'?!!a?.caption:!!a&&(t==='V1'||overlayTrack(t)?a.kind!=='audio':(t==='A2'||t==='A3')&&(a.hasAudio||a.kind==='audio'))}
function insertion(t,skip=''){
 let order=0
 for(const c of rows.V1)if(c.id!==skip){
  if(t<c.at+c.duration/2)break
  order++
 }
 return order
}
function addAsset(a,track,t,range,tail=false){
 if(a?.offline)return missingList(a.id)
 if(!canPlace(a,track))return toast('该素材无法放入此轨道')
 if(locked(track))return toast('请先解锁 '+track+' 轨道')
 const pos=track==='V1'?{index:tail?rows.V1.length:insertion(t)}:{at:round(t)}
 const marks=range?{a:range.a,z:range.z}:{}
 focusPanel('program')
 return edit('插入'+lanes[track]+'素材',[{op:'add',asset:a.id,track,...marks,...pos}],{added:true,track,jump:true})
}
function insertSource(tail=false){
 if(source)return addAsset(assets.get(source.id),by('Target').value,cursor,source,tail)
}
function matchFrame(){
 const c=chosen(),a=assets.get(c?.asset)
 if(!a)return
 pause();focusPanel('source');solo(false)
 showEffectLibrary(false)
 by('Search').value='';folded.delete(a.folder)
 sourceLoad(a,true,{a:c.a,z:c.z,t:curves.sourceAt(c,relative(c))})
 rebuildBin(true)
}


/* 节目监视器。主轨交替复用两个解码器，叠加一份，音轨各一份。
   保持 DOM 媒体元素，避免逐帧在 JS 和显存间复制像素。 */
function atIndex(list,t){
 let l=0,r=list.length
 while(l<r){const m=(l+r)>>1;if(list[m].at<=t)l=m+1;else r=m}
 return l-1
}
function atTime(t){
 // 终点停在最后一个可见采样位置，出点仍然是开区间
 return Math.min(t,Math.max(0,project.seconds-.0001))
}
function currentMain(t,i=atIndex(rows.V1,t)){
 const c=rows.V1[i]
 return c&&t<end(c)?c:null
}
function relative(c,t=cursor){return limit((t-c.at)/c.duration,0,1)}
function poseAt(c,t){
 const p=basePose(c,t)
 let out
 for(const name in pose)if(c.keyframes?.[name]){
  if(!out)out={...p}
  out[name]=curves.value(c,name,t,p[name])
 }
 return out||p
}
function basePose(c,t){
 const k=c.keys
 if(k.length===1||t<=k[0].t)return k[0]
 for(let i=1;i<k.length;i++){
  const a=k[i-1],b=k[i]
  if(t>b.t)continue
  const u=(t-a.t)/(b.t-a.t),out={t}
  for(const name in pose)out[name]=a[name]+(b[name]-a[name])*u
  return out
 }
 return k.at(-1)
}
function visualPose(c,t){
 return curves.visualPose(c,poseAt(c,relative(c,t)),t-c.at)
}
function animated(c,t,p=visualPose(c,t)){
 return 'translate('+p.x+'%,'+p.y+'%) rotate('+p.rotate+'deg) scale('+p.scale/100+')'+
  (plugin(c,'flipH')?.enabled?' scaleX(-1)':'')+(plugin(c,'flipV')?.enabled?' scaleY(-1)':'')
}
function gradeCSS(c){
 return c.brightness===100&&c.contrast===100&&c.saturation===100&&!c.hue?'':
  'brightness('+c.brightness+'%) contrast('+c.contrast+'%) saturate('+c.saturation+'%) hue-rotate('+c.hue+'deg)'
}
const toneFilters={grayscale:'grayscale(1)',sepia:'sepia(1)',invert:'invert(1)'}
function filterCSS(c){
 const filters=[gradeCSS(c)]
 for(const f of plugins(c))if(f.enabled&&toneFilters[f.id])filters.push(toneFilters[f.id])
 return filters.filter(Boolean).join(' ')||'none'
}

class FrameEffects{
 constructor(wrap,live){
  this.live=live
  this.output=document.createElement('canvas')
  this.output.className='feFxFrame'
  this.scratch=document.createElement('canvas')
  this.ctx=this.output.getContext('2d',{willReadFrequently:!live})
  this.temp=this.scratch.getContext('2d',{willReadFrequently:!live})
  this.stamp=''
  wrap.append(this.output)
 }
 release(){
  this.output.remove()
  this.output.width=this.scratch.width=0
 }
 draw(el,c,play,deck,edge){
  const iw=el.videoWidth||el.naturalWidth,ih=el.videoHeight||el.naturalHeight
  if(!iw||!ih||el.tagName==='VIDEO'&&(el.readyState<2||el.seeking))return
  const target=play?preview.width():plugins(c).some(f=>f.enabled&&S3Visual.notices[f.id])?1920:960
  const fit=Math.min(target/iw,target*9/16/ih)
  const w=Math.max(1,Math.round(iw*fit)),h=Math.max(1,Math.round(ih*fit))
  const scale=Math.min(w/1920,h/1080),ctx=this.ctx,tmp=this.temp
  // A media clock boundary can arrive before the actual decoded frame.
  // Never cache the old image under the new frame's time.
  let frame=deck.image?'still':play&&!el.paused?deck.playbackStamp():'seek:'+el.currentTime
  // A gain ramp or transform may change on every animation tick. Neither
  // invalidates the decoded pixels or the effect canvas.
  if(c!==deck.clip)frame+='|'+gradeCSS(c)+'|'+JSON.stringify(plugins(c).filter(f=>f.enabled&&(toneFilters[f.id]||S3Visual.sampled.has(f.id))))
  if(edge)frame+='|'+edge.kind+':'+edge.incoming+':'+edge.u
  if(this.clip===deck.clip&&this.stamp===frame&&this.output.width===w)return
  this.clip=deck.clip;this.stamp=frame
  if(this.output.width!==w||this.output.height!==h){this.output.width=w;this.output.height=h}
  ctx.globalCompositeOperation='copy'
  const keyer=plugin(c,'chromaKey'),grade=gradeCSS(c)||'none'
  ctx.filter=keyer?.enabled?'none':grade;ctx.drawImage(el,0,0,w,h);ctx.filter='none'
  if(keyer?.enabled){
   if(!this.live||!S3PreviewFX.apply(ctx,tmp,w,h,keyer,strength(keyer)))
    S3Visual.apply(ctx,tmp,w,h,keyer,strength(keyer),redrawMedia,0)
   if(grade!=='none'){
    S3Visual.fit(tmp,w,h);tmp.globalCompositeOperation='copy';tmp.filter='none'
    tmp.drawImage(this.output,0,0);ctx.filter=grade;ctx.drawImage(tmp.canvas,0,0);ctx.filter='none'
   }
  }
  let bars=0
  for(const fx of plugins(c)){
   if(!fx.enabled)continue
   const {id}=fx,value=strength(fx)
   if(id==='chromaKey')continue
   if(this.live&&S3PreviewFX.apply(ctx,tmp,w,h,fx,value,id==='impact'?S3Visual.rays():null))continue
   if(id==='vignette'){
    ctx.save();ctx.globalCompositeOperation='source-atop'
    ctx.setTransform(w/2,0,0,h/2,w/2,h/2)
    const gradient=ctx.createRadialGradient(0,0,0,0,0,Math.SQRT2)
    for(let i=0;i<=20;i++)gradient.addColorStop(i/20,'rgba(0,0,0,'+((i/20)**4*value/100)+')')
    ctx.fillStyle=gradient;ctx.fillRect(-1,-1,2,2);ctx.restore()
    continue
   }
   if(!toneFilters[id]&&!['blur','sharpen','pixelate'].includes(id)){
    if(S3Visual.sampled.has(id)&&!S3Visual.apply(ctx,tmp,w,h,fx,value,redrawMedia,bars))this.stamp=''
    if(id==='letterbox')bars=Math.round(.002*value*h)
    continue
   }
   const tile=id==='pixelate'?Math.max(1,(2+.8*value)*scale):1
   const sw=Math.max(1,Math.round(w/tile)),sh=Math.max(1,Math.round(h/tile))
   if(this.scratch.width!==sw||this.scratch.height!==sh){this.scratch.width=sw;this.scratch.height=sh}
   tmp.globalCompositeOperation='copy'
   tmp.filter=toneFilters[id]||(['blur','sharpen'].includes(id)?'blur('+((id==='blur' ? .24*value : 1.5)*scale)+'px)':'none')
   tmp.drawImage(this.output,0,0,sw,sh)
   if(id==='sharpen'){
    const frame=ctx.getImageData(0,0,w,h),rgb=frame.data,soft=tmp.getImageData(0,0,w,h).data,k=value/40
    for(let i=0;i<rgb.length;i+=4){
     rgb[i]+=k*(rgb[i]-soft[i]);rgb[i+1]+=k*(rgb[i+1]-soft[i+1]);rgb[i+2]+=k*(rgb[i+2]-soft[i+2])
    }
    ctx.putImageData(frame,0,0)
   }else{
    ctx.imageSmoothingEnabled=id!=='pixelate';ctx.drawImage(this.scratch,0,0,w,h);ctx.imageSmoothingEnabled=true
   }
  }
  if(edge){
   S3Visual.fit(tmp,w,h);tmp.filter='none';tmp.globalCompositeOperation='copy';tmp.drawImage(this.output,0,0)
   S3Visual.edge(ctx,this.scratch,w,h,edge,redrawMedia,true)
  }
 }
}
function level(c,t,cross=1){
 if(c.gain<=-60||project.muted.includes(c.track==='V1'?'A1':c.track))return 0
 const fadeIn=c.fadeIn?limit((t-c.at)/c.fadeIn,0,1):1
 const fadeOut=c.fadeOut?limit((end(c)-t)/c.fadeOut,0,1):1
 return Math.pow(10,c.gain/20)*fadeIn*fadeOut*cross
}
function mixInit(){
 if(!volumeMix&&window.AudioContext){
  try{
   const ctx=new AudioContext({latencyHint:'interactive',sampleRate:48000}),master=ctx.createGain(),split=ctx.createChannelSplitter(2)
   master.channelCount=2;master.channelCountMode='explicit'
   master.connect(split);master.connect(ctx.destination)
   const meters=[0,1].map(i=>{
    const analyser=ctx.createAnalyser()
    analyser.fftSize=1024;split.connect(analyser,i)
    return {analyser,samples:new Float32Array(1024),value:-60}
   })
   const bus=ctx.createGain(),path=new S3Audio.Path(bus,null,master)
   volumeMix={ctx,master,meters,bus,path}
   S3Audio.load(ctx).then(ok=>{
    if(ok&&volumeMix?.ctx===ctx){
     path.ready=true
     for(const deck of players)if(deck.audioPath)deck.audioPath.ready=true
    }
   })
   for(const slot of players)slot.connect()
  }catch{toast('监听设备不可用，预览增益最高为 0 dB')}
 }
 if(volumeMix){
  volumeMix.master.gain.value=muted?0:1
  if(volumeMix.ctx.state==='suspended')volumeMix.ctx.resume().catch(()=>{})
 }
}
let meterTick=0
// The dB scale stays still. Only the two solid covers move, avoiding shader
// work from clipping and rerasterizing gradients on the first audio peaks.
const meterBars=all('#feMeters .fePair i b')
function meter(reset=false){
 if(!reset&&performance.now()-meterTick<35)return
 meterTick=performance.now()
 for(let i=0;i<2;i++){
  const m=volumeMix?.meters[i]
  let db=-60
  if(!reset&&m){
   m.analyser.getFloatTimeDomainData(m.samples)
   let peak=0
   for(const x of m.samples)peak=Math.max(peak,Math.abs(x))
   m.value=db=Math.max(-60,m.value-2,20*Math.log10(Math.max(.001,peak)))
  }else if(m)m.value=-60
  meterBars[i].style.transform='scaleY('+limit(-db/60,0,1)+')'
  meterBars[i].parentElement.classList.toggle('fePeak',db>=0)
 }
}
function redrawMedia(){
 if(enabled()&&project&&!playing&&!drawFrame){
  drawFrame=requestAnimationFrame(()=>{drawFrame=0;if(enabled()&&project&&!playing)renderMedia(atTime(cursor),false)})
 }
}
class Deck{
 constructor(id,track){
  this.id=id;this.track=track
  this.visual=visualTrack(track)
  const media=this.media=document.createElement(this.visual?'video':'audio')
  media.preload='auto';media.playsInline=true;media.preservesPitch=true
  if(this.visual){
   this.wrap=document.createElement('div')
   this.picture=document.createElement('img')
   this.picture.alt=''
   this.wrap.className='fePicture'
   this.wrap.append(media,this.picture)
   by(track==='V1'?'MainLayer':'OverlayLayer').append(this.wrap)
  }else by('Output').append(media)
  media.onloadedmetadata=()=>{this.seek(true);redrawMedia()}
  media.oncanplay=media.onseeked=media.onloadeddata=redrawMedia
  media.onerror=()=>{if(media.error&&this.el===media)this.fail()}
  this.hide()
 }
 connect(){
  try{
   const {ctx,bus}=volumeMix
   this.gainNode=ctx.createGain()
   this.input=ctx.createMediaElementSource(this.media)
   this.audioPath=new S3Audio.Path(this.input,this.gainNode,bus)
   // Before the first Play, paused scrubbing uses HTMLMediaElement.volume.
   // Drop that temporary gain once Web Audio owns it, including zero at a fade.
   this.media.volume=1
  }catch{this.gainNode=null}
 }
 fail(){
  if(!this.clip||!this.el?.hasAttribute('src'))return
  this.failed=true;checkMedia(true);redrawMedia()
 }
 playbackStamp(){
  const m=this.media
  if(!this.frameRequest&&m.requestVideoFrameCallback){
   this.frameRequest=m.requestVideoFrameCallback((now,meta)=>{
    this.frameRequest=0;this.frameTime=meta.mediaTime;this.frameAt=now
   })
  }
  // Hidden decoders may throttle or stop callbacks. Fall back to the
  // source clock if callbacks are absent, stale or from before a seek.
  if(this.frameAt&&performance.now()-this.frameAt<60&&Math.abs(m.currentTime-this.frameTime)<.08)
   return 'pts:'+this.frameTime
  return 'play:'+Math.floor(m.currentTime*this.frameRate+1e-6)
 }
 resetFrame(){
  if(this.frameRequest)this.media.cancelVideoFrameCallback(this.frameRequest)
  this.frameRequest=this.frameAt=0
 }
 hide(){
  this.resetFrame()
  if(!this.media.paused)this.media.pause()
  this.direct=null
  if(this.wrap&&this.wrap.style.visibility!=='hidden'){
   this.wrap.style.visibility='hidden'
  }
 }
 // A video element can paint a new decoded frame independently of JS.
 // Preserve its last committed pixels and CSS pose while seeking. Sampled
 // effects already own a stable canvas, so they never need an extra copy.
 hold(){
  const el=this.direct
  if(!el)return
  const iw=el.videoWidth||el.naturalWidth,ih=el.videoHeight||el.naturalHeight
  if(!iw||!ih)return
  const scale=Math.min(1,1920/iw,1080/ih)
  if(!this.still){
   this.still=document.createElement('canvas')
   this.still.className='feHeldFrame'
  }
  if(!this.still.isConnected)this.wrap.append(this.still)
  const frame=this.still,ctx=frame.getContext('2d')
  S3Visual.fit(ctx,Math.max(1,Math.round(iw*scale)),Math.max(1,Math.round(ih*scale)))
  ctx.globalCompositeOperation='copy'
  ctx.drawImage(el,0,0,frame.width,frame.height)
  frame.style.cssText=el.style.cssText
  frame.hidden=false
  el.style.visibility='hidden'
  this.direct=null
 }
 clear(keepFrame=false){
  this.resetFrame()
  if(keepFrame)this.hold()
  else{
   this.hide()
   if(this.fx){this.fx.release();this.fx=null}
   if(this.idleFx){this.idleFx.release();this.idleFx=null}
   if(this.still){this.still.width=0;this.still.remove();this.still=null}
  }
  this.imageRequest=null
  if(this.audioPath?.voice)this.audioPath.update([])
  release(this.media);if(this.picture)release(this.picture)
  this.raw=null;this.clip=null;this.el=null;this.failed=false;this.lastSeek=null
 }
 seek(force=false){
  const m=this.media
  if(this.image||this.failed||m.readyState<1||m.seeking&&!force)return
  const target=Math.min(this.want,Number.isFinite(m.duration)?Math.max(0,m.duration-.0001):this.want)
  if(Math.abs(m.currentTime-target)>(force ? .0005 : this.tolerance)&&this.lastSeek!==target){
   this.hold()
   this.audioPath?.voice?.port.postMessage('reset')
   this.resetFrame();this.lastSeek=target;m.currentTime=target
  }
 }
 prepare(c,t,play){
  const a=assets.get(c.asset),raw=c.reverse?['rev',c.id,c.asset,c.a,c.z].join(':'):a?.job?'j:'+a.job:'a:'+c.asset
  if(a?.offline){
   if(!this.failed||this.clip?.id!==c.id||this.raw)this.clear()
   this.failed=true;this.clip=c
   return true
  }
  const sourceTime=curves.sourceAt(c,relative(c,t))
  this.want=c.reverse?c.z-sourceTime:sourceTime
  // 预读播放器已停在入点。切点后的第一次 rAF 往往晚到几毫秒，
  // 这时再次 seek 会回退到关键帧并阻塞全部轨道。新素材和手动定位仍精确查找。
  const prepared=play&&this.clip?.id===c.id&&this.media.readyState>=2
  this.tolerance=prepared ? (this.media.paused ? .05 : .105)*curves.value(c,'speed',relative(c,t),c.speed) : .0015
  if(this.raw!==raw){
   this.clear(true);this.raw=raw;this.image=a?.kind==='image'
   const [num,den=1]=String(a?.rate||'').split('/').map(Number)
   this.frameRate=!a?.vfr&&num>0&&den>0?limit(num/den,1,60):60
   this.el=this.image?this.picture:this.media
   if(this.visual){
    this.media.hidden=this.image;this.picture.hidden=!this.image
    this.el.style.visibility='hidden'
   }
   this.el.src=assetURL(c.asset,this.id,this.image?0:this.want,c)
   if(this.image){
    const request=this.imageRequest=this.picture.decode()
    request.then(()=>{
     if(this.imageRequest===request){this.imageRequest=null;redrawMedia()}
    },()=>{if(this.imageRequest===request)this.fail()})
   }else this.el.load()
  }else if(c.id!==this.clip?.id){
   this.lastSeek=null
   if(this.audioPath?.voice)this.audioPath.update([])
  }
  this.clip=c
  if(this.failed)return true
  if(this.image)return !this.imageRequest&&this.el.complete&&this.el.naturalWidth>0
  this.seek()
  return this.media.readyState>=2&&!this.media.seeking
 }
 show(t,play,cross=1,alpha=1,clipPath='none',front=false,blend=false,offset=0){
  if(this.failed){this.hide();return}
  const c=curves.evaluate(this.clip,relative(this.clip,t)),el=this.el,m=this.media
  if(this.visual&&!cachedPreview){
   if(this.still?.isConnected)this.still.remove()
   this.direct=null
   this.wrap.style.visibility=this.failed||project.muted.includes(c.track)?'hidden':'visible'
   const p=visualPose(c,t)
   this.wrap.style.opacity=String(alpha*p.opacity/100)
   this.wrap.style.clipPath=clipPath
   this.wrap.style.transform=offset?'translateX('+offset+'%)':'none'
   this.wrap.style.mixBlendMode=blend?'plus-lighter':'normal'
   this.wrap.style.zIndex=this.track==='V1'?(front?'2':'1'):this.track==='S1'?'6':this.track.slice(1)
   const edge=this.track!=='V1'&&edgeAt(c,t)
   const sampled=edge||plugins(c).some(needsCanvas)||play&&(el.videoWidth||el.naturalWidth)>preview.width()
   const crop=curves.cropPath(c,el.videoWidth||el.naturalWidth,el.videoHeight||el.naturalHeight)
   if(sampled&&!this.failed){
    const live=play&&(S3PreviewFX.ready()||!plugins(c).some(S3PreviewFX.needsShader))
    if(this.fx&&this.fx.live!==live){this.fx.release();this.fx=null}
    if(!this.fx&&live&&this.idleFx){
     this.fx=this.idleFx;this.idleFx=null;this.wrap.append(this.fx.output)
    }
    if(!this.fx)this.fx=new FrameEffects(this.wrap,live)
    this.fx.draw(el,c,play,this,edge)
    this.fx.output.style.transform=animated(c,t,p)
    this.fx.output.style.clipPath=crop
    el.style.visibility='hidden'
    if(!this.image)el.classList.add('feDecode')
   }else{
    if(this.fx){
     // Keep one pair of playback surfaces per deck between short pulses.
     if(this.fx.live){this.fx.output.remove();this.fx.stamp='';this.idleFx=this.fx}
     else this.fx.release()
     this.fx=null
    }
    el.classList.remove('feDecode')
    el.style.visibility=''
    el.style.transform=animated(c,t,p)
    el.style.clipPath=crop
    el.style.filter=filterCSS(c)
    if(this.wrap.style.visibility==='visible')this.direct=el
   }
  }
  if(this.image||this.failed)return
  const volume=level(c,t,cross)
  this.audioPath?.update(c.effects)
  if(this.gainNode)this.gainNode.gain.value=volume
  else m.volume=muted?0:Math.min(1,volume)
  if(m.preservesPitch===!!c.keyframes?.speed)m.preservesPitch=!c.keyframes?.speed
  if(Math.abs(m.playbackRate-c.speed)>1e-5)m.playbackRate=c.speed
  if(!play){m.pause();return}
  if(m.paused&&!m.ended&&!this.starting){
   this.starting=true;this.lastSeek=null
   m.play().catch(e=>{
    if(e.name!=='AbortError'&&this.clip?.id===c.id){this.fail();toast('播放失败，请检查文件及浏览器解码支持')}
   }).finally(()=>{this.starting=false})
  }
 }
 dispose(){
  this.clear();this.audioPath?.clear();this.input?.disconnect();this.gainNode?.disconnect()
  ;(this.wrap||this.media).remove()
 }
}
let players=[]
function makePlayers(){
 players=['V1','V1','V2','A2','A3','V3','V4','V5','S1'].map((track,i)=>new Deck('program'+i,track))
}
const draftOf=c=>c&&previewClip?.id===c.id?previewClip:c
let pairedOld,pairedNew
function edgeSurface(w,h){
 if(!edgeOutput){
  edgeOutput=S3Visual.surface()
  const el=edgeOutput.canvas
  el.id='feEdge';el.className='feFxFrame';el.style.zIndex='3'
  by('MainLayer').append(el)
 }
 return S3Visual.fit(edgeOutput,w,h)
}
function transitionView(oldSlot,newSlot,t,r,kind,play){
 if(cachedPreview){
  oldSlot.show(t,play,1-r);newSlot.show(t,play,r)
  return
 }
 if(S3Visual.paired.has(kind)){
  oldSlot.show(t,play,1-r);newSlot.show(t,play,r)
  const w=play?preview.width():960,h=w*9/16,out=edgeSurface(w,h)
  const layer=(ctx,slot)=>{
   S3Visual.fit(ctx,w,h)
   ctx.fillStyle='#000';ctx.fillRect(0,0,w,h);drawCutLayer(ctx,slot,t,w,h)
   return ctx.canvas
  }
  S3Visual.pair(out,layer(pairedOld??=S3Visual.surface(),oldSlot),layer(pairedNew??=S3Visual.surface(),newSlot),w,h,kind,r,redrawMedia)
  out.canvas.hidden=false
  return
 }
 const wipe={
  iris:['none','circle('+(Math.SQRT1_2*r*100)+'% at 50% 50%)'],
  splitOpen:['none','inset(0 '+(1-r)*50+'%)'],
  wipe:['inset(0 0 0 '+r*100+'%)','inset(0 '+(1-r)*100+'% 0 0)'],
  wipeLeft:['inset(0 '+r*100+'% 0 0)','inset(0 0 0 '+(1-r)*100+'%)'],
  wipeDown:['inset('+r*100+'% 0 0 0)','inset(0 0 '+(1-r)*100+'% 0)'],
  wipeUp:['inset(0 0 '+r*100+'% 0)','inset('+(1-r)*100+'% 0 0 0)']
 }[kind]
 const push=kind==='pushLeft'?-100:kind==='pushRight'?100:0
 const dip=kind==='dip'||kind==='dipWhite',slide=push||wipe
 oldSlot.show(t,play,1-r,slide?1:dip?Math.max(0,1-2*r):1-r,wipe?.[0]||(push?'inset(0)':'none'),false,false,push*r)
 newSlot.show(t,play,r,slide?1:dip?Math.max(0,2*r-1):r,wipe?.[1]||(push?'inset(0)':'none'),true,!slide&&!dip,push*(r-1))
}
// A centred transition is composited over the entire monitor (including
// transparent overlays). Preserve the live decoders and the source clock.
let cutOutput=null,cutBase=null,edgeOutput=null,overlayStack=null
function presentOverlays(needed,t,play){
 const layer=by('OverlayLayer')
 const visible=play?[]:needed.filter(d=>d.visual&&d.track!=='V1'&&!d.failed)
 const composite=visible.length>=2
 if(composite){
  if(!overlayStack){
   overlayStack=S3Visual.surface()
   overlayStack.canvas.id='feStack';overlayStack.canvas.className='feFxFrame'
   layer.append(overlayStack.canvas)
  }
  const w=visible.some(d=>d.fx?.output.width>960)?1920:960,h=w*9/16
  const ctx=S3Visual.fit(overlayStack,w,h)
  ctx.clearRect(0,0,w,h)
  for(const deck of visible)drawCutLayer(ctx,deck,t,w,h)
 }
 if(overlayStack)overlayStack.canvas.hidden=!composite
 layer.classList.toggle('feComposited',composite)
}
function edgeAt(c,t){
 const index=Math.floor(t*60+1e-8)
 for(const incoming of [true,false]){
  const desc=incoming?c.edgeIn:c.edgeOut
  if(!desc||desc.enabled===false)continue
  const first=Math.ceil((incoming?c.at:end(c)-desc.duration)*60-1e-8)
  const last=Math.ceil((incoming?c.at+desc.duration:end(c))*60-1e-8)-1
  if(first<=index&&index<=last){
   const u=last>first?(index-first)/(last-first):incoming?0:1
   return {kind:desc.kind,u,incoming,center:centered(desc.kind)}
  }
 }
 return null
}
function drawEdge(edge,slot,t,play){
 const w=play?preview.width():960,h=w*9/16
 const out=edgeSurface(w,h)
 if(!cutBase)cutBase=S3Visual.surface()
 const base=S3Visual.fit(cutBase,w,h)
 base.fillStyle='#000';base.fillRect(0,0,w,h)
 drawCutLayer(base,slot,t,w,h)
 S3Visual.edge(out,base.canvas,w,h,edge,redrawMedia)
 edgeOutput.canvas.hidden=false
}
function drawCutLayer(ctx,deck,t,w,h){
 if(!deck.visual||deck.failed||project.muted.includes(deck.track))return
 const el=deck.fx?.output||deck.el
 const iw=el.videoWidth||el.naturalWidth||el.width,ih=el.videoHeight||el.naturalHeight||el.height
 if(!iw||!ih||el.tagName==='VIDEO'&&el.readyState<2)return
 const c=curves.evaluate(deck.clip,relative(deck.clip,t)),p=visualPose(c,t)
 const fit=Math.min(w/iw,h/ih),fw=iw*fit,fh=ih*fit
 const left=(c.cropLeft||0)/100,right=(c.cropRight||0)/100,top=(c.cropTop||0)/100,bottom=(c.cropBottom||0)/100
 if(left+right>=1||top+bottom>=1)return
 ctx.save()
 ctx.translate(w*(.5+p.x/100),h*(.5+p.y/100));ctx.rotate(p.rotate*Math.PI/180)
 ctx.scale(p.scale/(plugin(c,'flipH')?.enabled?-100:100),p.scale/(plugin(c,'flipV')?.enabled?-100:100))
 ctx.globalAlpha=p.opacity/100
 if(!deck.fx)ctx.filter=filterCSS(c)||'none'
 ctx.beginPath();ctx.rect(fw*(left-.5),fh*(top-.5),fw*(1-left-right),fh*(1-top-bottom));ctx.clip()
 ctx.drawImage(el,-fw/2,-fh/2,fw,fh);ctx.restore()
}
function drawCut(c,t,play,needed){
 const w=play?preview.width():960,h=w*9/16
 if(!cutOutput){
  cutOutput=S3Visual.surface()
  const el=cutOutput.canvas
  el.className='feFxFrame';el.style.zIndex='2';el.id='feCentred'
  by('Output').append(el)
 }
 const kind=c.transition
 if(!S3Visual.mattes[kind]){
  if(!cutBase)cutBase=S3Visual.surface()
  const ctx=S3Visual.fit(cutBase,w,h)
  ctx.fillStyle='#000';ctx.fillRect(0,0,w,h)
  for(const p of needed)drawCutLayer(ctx,p,t,w,h)
 }
 const u=limit(.5+(t+.5/60-c.at)/c.overlap,0,1)
 cutOutput.canvas.hidden=!S3Visual.centred(S3Visual.fit(cutOutput,w,h),cutBase?.canvas,w,h,kind,u,redrawMedia)
}
function renderMedia(t,play){
 settled=false
 if(!project||!players.length)return false
 volumeMix?.path.update(null,project.masterLimiter)
 const list=rows.V1,i=atIndex(list,t),main=draftOf(currentMain(t,i))
 if(!project.seconds){
  cachedPreview=preview.show(0,false)
  if(warming)finishWarm()
  presentOverlays([],t,play)
  if(cutOutput)cutOutput.canvas.hidden=true
  if(edgeOutput)edgeOutput.canvas.hidden=true
  players.forEach(p=>{if(p.clip)p.clear()})
  by('ProgramHint').hidden=false
  if(!by('ProgramHint').childElementCount)by('ProgramHint').innerHTML=svg('video',32)+'<strong>序列为空</strong>将素材拖到画面轨或独立音轨'
  text('ProgramName','');text('Playback','')
  by('Box').hidden=true;by('MediaError').hidden=true
  by('MainLayer').style.backgroundColor=''
  settled=true;return true
 }
 by('ProgramHint').hidden=true
 const prev=main&&i>0&&!centered(main.transition)&&main.overlap>0&&t<main.at+main.overlap&&t<end(list[i-1])?draftOf(list[i-1]):null
 const cut=main&&centered(main.transition)&&t<cutRight(main)?main:
  list[i+1]&&centered(list[i+1].transition)&&t>=cutLeft(list[i+1])?list[i+1]:null
 const slot=players[i%2],other=players[1-i%2]
 let ready=!main||slot.prepare(main,t,play)
 if(prev)ready=other.prepare(prev,t,play)&&ready
 const needed=main?[slot]:[],idle=[]
 if(prev)needed.push(other)
 const mainCount=needed.length
 for(let j=2;j<players.length;j++){
  const p=players[j],row=rows[p.track],k=atIndex(row,t)
  const c=draftOf(row[k])
  if(c&&t<end(c)&&!project.muted.includes(p.track)){
   needed.push(p)
   ready=p.prepare(c,t,play)&&ready
  }else idle.push([p,row[k+1]])
 }
 // Readiness is a barrier for the entire composite, including paused steps.
 // Keep previous transforms, sampled surfaces and transition until every
 // requested decoder and mask can be committed in this same paint.
 let maskError=false
 function requireMask(name){
  const state=S3Visual.dependency(name,redrawMedia)
  if(state==='pending')ready=false
  if(state==='error')maskError=true
 }
 const matte=S3Visual.mattes[cut?.transition]||(prev&&S3Visual.mattes[main.transition])
 if(matte&&!project.muted.includes('V1'))requireMask(matte)
 const primaryEdge=main&&!prev&&!project.muted.includes('V1')&&edgeAt(main,t)
 for(const p of needed){
  if(p.failed||!p.visual||project.muted.includes(p.track))continue
  const edge=p.track==='V1'?primaryEdge:edgeAt(p.clip,t)
  if(edge&&S3Visual.mattes[edge.kind])requireMask(S3Visual.mattes[edge.kind])
  const actual=curves.evaluate(p.clip,relative(p.clip,t))
  for(const f of plugins(actual))if(needsCanvas(f)&&S3Visual.resources[f.id])requireMask(S3Visual.resources[f.id])
 }
 if(!ready){
  for(const p of players)if(!p.media.paused)p.media.pause()
  text('Playback',play?'正在缓冲…':'正在定位…')
  return false
 }
 if(warming)finishWarm()
 cachedPreview=preview.show(t,play&&!maskError&&!previewClip&&!needed.some(p=>p.failed))
 if(cutOutput)cutOutput.canvas.hidden=true
 if(edgeOutput)edgeOutput.canvas.hidden=true
 for(const [p,next] of idle){
  p.hide()
  if(next&&next.at-t<1.5&&!project.muted.includes(p.track))p.prepare(next,next.at,false)
  else if(p.clip)p.clear()
 }
 by('MainLayer').style.backgroundColor=prev&&main.transition==='dipWhite'&&!project.muted.includes('V1')?'#fff':''
 if(!main){
  // Let the black output show through, with higher layers and audio still live.
  for(const p of [players[0],players[1]])if(p.clip)p.clear()
 }else if(prev){
  const r=limit((t-main.at)/main.overlap,0,1)
  transitionView(other,slot,t,r,main.transition,play)
 }else{
  slot.show(t,play)
  if(primaryEdge&&!cachedPreview){
   if(play&&primaryEdge.kind==='dissolve'){
    slot.wrap.style.opacity=String(+slot.wrap.style.opacity*(primaryEdge.incoming?primaryEdge.u:1-primaryEdge.u))
   }else drawEdge(primaryEdge,slot,t,play)
  }
  other.hide()
  const next=list[i+1]
  if(next&&(!drag||play))other.prepare(next,next.at,false)
  else if(!next&&other.clip)other.clear()
 }
 for(let k=mainCount;k<needed.length;k++)needed[k].show(t,play)
 presentOverlays(needed,t,play)
 if(!cachedPreview&&ready&&cut&&!project.muted.includes('V1'))drawCut(cut,t,play,needed)
 const offline=needed.find(p=>p.failed&&assets.get(p.clip.asset)?.offline)
 const error=offline||needed.find(p=>p.failed)
 const notice=by('MediaError')
 notice.hidden=!error&&!maskError
 notice.classList.toggle('feOffline',!!offline)
 notice.classList.toggle('feOfflineScreen',!!offline&&offline.visual&&!needed.some(p=>p.visual&&!p.failed&&!project.muted.includes(p.track)))
 if(offline){
  const item=assets.get(offline.clip.asset)
  notice.dataset.missing=item.id
  const label='素材缺失 · '+offline.track+' · '+item.name
  if(notice.dataset.label!==label||!notice.querySelector('button')){
   notice.dataset.label=label
   notice.innerHTML='<strong>素材缺失</strong><span>'+esc(offline.track+' · '+item.name)+'</span>'+btn('missingList','查看缺失素材','','处理','feText')
  }
 }else{
  delete notice.dataset.missing
  if(error||maskError)text('MediaError',error?'预览不可用 · '+clipName(error.clip):'预览不可用 · 效果贴图加载失败')
 }
 text('Playback',play?(rateDir<0?'倒放':prev?transitions[main.transition]:''):'')
 text('ProgramName',main?clipName(main):needed.length?clipName(needed.at(-1).clip):'')
 const c=focused(),box=by('Box')
 box.hidden=!transform||play||!c||!needed.some(p=>!p.failed&&p.clip.id===c.id&&p.visual&&!project.muted.includes(c.track))
 if(!box.hidden)positionBox(box,draftOf(c),t)
 settled=!error&&!maskError
 return true
}
function positionTimelineHead(){
 const head=by('Head'),grid=scaleGrid?.frames,edge=cursor>=start+span-epsilon
 const t=grid&&!edge?timelineFrames.floor(cursor):cursor
 const x=limit((t-start)/span*100,0,100)
 head.hidden=cursor<start-epsilon||cursor>start+span+epsilon
 head.style.left=edge?'calc(100% - 1px)':x+'%'
 if(grid){
  // Intersect the current half-open frame with the actual visible interval.
  const right=Math.min(t+frame,start+span,project.seconds)
  const pixels=edge?0:Math.max(0,(right-Math.max(t,start))*width/span)
  const size=pixels.toFixed(3)+'px'
  if(head.style.getPropertyValue('--frame-width')!==size)head.style.setProperty('--frame-width',size)
 }
 by('Navigator').lastElementChild.style.left=cursor/extent()*100+'%'
}
function renderCursor(immediate=false){
 positionTimelineHead()
 const pct=cursor/Math.max(.001,project.seconds)*100+'%'
 by('ProgramRail').firstElementChild.style.width=pct
 by('ProgramRail').lastElementChild.style.left=pct
 const tc=by('TC'),label=stamp(cursor)
 if(document.activeElement!==tc&&tc.value!==label)tc.value=label
 text('Clock',label)
 if(chosen()&&(!playing||(by('KeyRail')||!by('EffectList').hidden)&&performance.now()-lastMotionUpdate>=50)){
  lastMotionUpdate=performance.now()
  syncMotion()
 }
 if(!playing){
  preview.idle()
  settled=false
  if(immediate)renderMedia(atTime(cursor),false)
  else redrawMedia()
 }
}
let lastMotionUpdate=0
function pause(){
 sourcePause()
 if(drawFrame){cancelAnimationFrame(drawFrame);drawFrame=0}
 const wasPlaying=playing
 playing=false;rateDir=1
 preview.reset()
 for(const slot of players)slot.media.pause()
 playIcon('play',false);meter(true)
 if(wasPlaying&&project&&enabled()){
  if(scaleGrid?.frames&&cursor>start+epsilon&&cursor<start+span-epsilon&&cursor<project.seconds-epsilon)
   cursor=Math.max(start,timelineFrames.floor(cursor))
  renderCursor()
 }
}
function seek(t,follow=false){
 if(!project||!Number.isFinite(t))return
 if(playing||srcFrame)pause()
 focusPanel('program')
 cursor=limit(t,0,project.seconds)
 if(follow)followHead(true)
 renderCursor()
}
function segment(){
 const c=chosen()
 const selection=loop&&c&&c.at<project.seconds
 const a=selection?c.at:0,z=selection?Math.min(project.seconds,end(c)):project.seconds
 if(window.timelineFollow.enabled)return [a,z,loop]
 // Only wrap a loop wholly inside the viewport. A clipped loop must never
 // jump to a hidden frame when the user has pinned the window.
 const inside=rateDir===1?z<start+span-epsilon:a>start+epsilon
 return [Math.max(a,start),Math.min(z,start+span),loop&&inside&&a>=start-epsilon&&z<=start+span+epsilon]
}
let waiting=null,stalledAt=0,playRequest=0
function playTick(now){
 drawFrame=0
 if(!playing||!enabled())return
 const [lo,hi,wrap]=segment()
 if(hi<=lo||cursor<lo-epsilon||cursor>hi+epsilon){pause();return}
 const pts=rateDir===1?preview.tick(now):now-lastTick>=50?now:null
 if(pts!=null){
  const t=limit(waiting??(cursor+Math.max(0,pts-lastTick)/1000*rateDir),lo,hi)
  lastTick=pts
  // Stop all decks before requesting the boundary image. In particular,
  // don't briefly start audio from the next shot while its frame buffers.
  if(!wrap&&(rateDir===1?t>=hi:t<=lo)){
   waiting=null;stalledAt=0;cursor=t
   if(window.timelineFollow.enabled)followHead(false)
   pause();renderCursor(true);return
  }
  const before=performance.now()
  const arrived=rateDir===1?renderMedia(atTime(t),true):true
  if(arrived){
   if(rateDir===-1)renderMedia(atTime(t),false)
   stalledAt=0;waiting=null;cursor=t
   if((rateDir===1&&cursor>=hi)||(rateDir===-1&&cursor<=lo)){
    cursor=rateDir===1?lo:hi
   }
   if(window.timelineFollow.enabled)followHead(false)
   renderCursor();meter()
   if(rateDir===1)preview.sample(t,now,performance.now()-before,cachedPreview)
  }else{
   waiting=t
   if(!stalledAt)stalledAt=now
   if(now-stalledAt>10000){pause();toast('缓冲超时，请检查素材是否可读');return}
  }
 }
 drawFrame=requestAnimationFrame(playTick)
}
function play(direction=1,force=false){
 if(!project?.seconds)return
 if(playing&&rateDir===direction&&!force)return pause()
 pause();focusPanel('program');mixInit()
 const [lo,hi]=segment()
 if(hi<=lo){toast('循环片段在窗口外，请移动窗口或关闭循环');return}
 if(cursor<lo||cursor>hi||direction>0&&cursor>=hi-.001||direction<0&&cursor<=lo+.001)cursor=direction>0?lo:hi
 playing=true;rateDir=direction;waiting=null;stalledAt=0
 playIcon('play',true)
 const request=++playRequest
 const begin=()=>{
  if(!playing||request!==playRequest||!enabled())return
  lastTick=performance.now();playTick(lastTick)
 }
 // Warm the local processor before any affected signal reaches the output.
 if(volumeMix&&project.clips.some(c=>c.effects?.some(f=>f.id==='vocalRemoval'&&(f.enabled||c.keyframes?.['fx.vocalRemoval.enabled']))))
  S3Audio.loadVoice(volumeMix.ctx).then(begin)
 else begin()
}
function step(n){
 if(activePanel==='source'&&source)return sourceSeek(source.t+n*frame)
 seek(timelineFrames.floor(cursor)+n*frame,true)
}
function jumpEdit(dir){
 const list=rows.V1
 const i=atIndex(list,cursor+(dir<0?-.0001:.0001))+(dir>0?1:0)
 const c=list[i]
 if(c)select(c)
 seek(c?c.at:dir>0?project.seconds:0,true)
}


/* 效果库。内置控件与转场沿用现有时间线参数，只有片段效果写入 effects。 */
let effectCatalog=null,effectLoading=false,effectError=''
const plugins=c=>c?.effects||[]
const needsCanvas=f=>f.enabled&&S3Visual.sampled.has(f.id)&&(f.id==='chromaKey'||f.value!==0)
const plugin=(c,id)=>plugins(c).find(f=>f.id===id)
const effectInfo=id=>effectCatalog?.find(f=>f.id===id)
const effectNames={chromaKey:'色度键',rife2x:'AI 补帧 · 30 → 60 fps',nameMask:'自动遮挡昵称',shake:'震屏',
 scheduleNotice:'日程已更新',disconnectNotice:'连接已中断',connectionErrorNotice:'发生连接错误',
 impact:'命中光效',titlePop:'动态封面',beatZoom:'节拍推近',flash:'闪光',rgbSplit:'RGB 分离',glow:'柔光',directionBlur:'动感模糊',letterbox:'宽银幕遮幅',
 vocalRemoval:'人声消除',highPass:'低切',lowPass:'高频切除',stereoWidth:'立体声宽度',limiter:'限幅器',
 blur:'高斯模糊',sharpen:'锐化',pixelate:'马赛克',vignette:'暗角',
 watercolor:'水彩风',pencil:'彩铅画风',shapeMask:'蒙版',flipH:'水平镜像',flipV:'垂直镜像',grayscale:'黑白',sepia:'复古',invert:'反相'}
const effectName=id=>effectInfo(id)?.name||effectNames[id]||id
// Saved projects can play and open the inspector before the lazy catalogue request.
const amountSpec={min:1,max:100,default:35,step:1,unit:''}
const noticeSpec={min:0,max:100,default:100,step:1,unit:'%',valueName:'不透明度'}
const forNotices=spec=>Object.fromEntries(Object.keys(S3Visual.notices).map(id=>[id,spec]))
const limitSpec={min:-24,max:0,default:-3,step:.1,unit:'dB',audioOnly:true}
const effectDefaults={chromaKey:{...amountSpec,min:0,default:32,valueName:'容差'},blur:amountSpec,sharpen:amountSpec,pixelate:amountSpec,vignette:amountSpec,
 ...forNotices(noticeSpec),
 watercolor:{...noticeSpec,default:80,valueName:'强度'},pencil:{...noticeSpec,valueName:'强度'},shapeMask:{...noticeSpec,valueName:'强度'},
 ...Object.fromEntries(Object.entries({shake:25,impact:75,titlePop:75,beatZoom:60,flash:35,rgbSplit:35,glow:40,directionBlur:45,letterbox:70})
  .map(([id,value])=>[id,{...amountSpec,min:0,default:value}])),
 vocalRemoval:{min:0,max:100,default:90,step:1,unit:'%',audioOnly:true},
 highPass:{min:20,max:1000,default:120,step:1,unit:'Hz',audioOnly:true},
 lowPass:{min:1000,max:20000,default:12000,step:1,unit:'Hz',audioOnly:true},
 stereoWidth:{min:0,max:200,default:100,step:1,unit:'%',audioOnly:true},limiter:limitSpec,masterLimiter:limitSpec}
const effectSpec=id=>effectInfo(id)||effectDefaults[id]
const adjustable=id=>effectSpec(id)?.default!==undefined
const noticeParams=[{id:'scale',name:'缩放',min:40,max:180,default:100,step:1,unit:'%'},
 {id:'offsetY',name:'垂直位置',min:-50,max:50,default:0,step:1,unit:'%'}]
const additionalParams={
 ...Object.fromEntries(['watercolor','pencil'].map(k=>[k,[{id:'detail',name:'笔触',min:1,max:12,default:5,step:1,unit:''}]])),
 shapeMask:[['shape','形状',0,1,0],['inverse','反选',0,1,0],['centerX','中心 X',-50,150,50],['centerY','中心 Y',-50,150,50],
  ['sizeX','宽度',.1,200,50],['sizeY','高度',.1,200,60],['rotation','旋转',-360,360,0],['feather','羽化',0,100,4]]
  .map(([id,name,min,max,value])=>({id,name,min,max,default:value,step:max===1?1:.1,unit:max===1?'':id==='rotation'?'°':'%'})),
 chromaKey:['红','绿','蓝','柔边','去溢色'].map((name,i)=>({id:['r','g','b','softness','spill'][i],name,min:0,max:i<3?255:100,step:1,default:[0,255,0,15,65][i],unit:i<3?'':'%'})),
 ...forNotices(noticeParams),
 shake:[{id:'frequency',name:'频率',min:1,max:20,default:10,step:.1,unit:'Hz'}],
 glow:[{id:'radius',name:'半径',min:1,max:60,default:12,step:1,unit:'px'}],
 directionBlur:[{id:'angle',name:'方向',min:0,max:180,default:0,step:1,unit:'°'}],
 rgbSplit:[{id:'angle',name:'方向',min:0,max:360,default:0,step:1,unit:'°'}],
 titlePop:[{id:'duration',name:'入场时长',min:.05,max:2,default:.25,step:.01,unit:'秒'}]
}
const extraParams=id=>effectSpec(id)?.parameters||additionalParams[id]||[]
const paramSpec=(id,k)=>k==='value'?effectSpec(id):extraParams(id).find(p=>p.id===k)
const strength=(fx,k='value')=>fx[k]??paramSpec(fx.id,k)?.default
const paramName=(id,k)=>k==='value'?(effectSpec(id)?.valueName??{秒:'时长',Hz:'截止频率',dB:'阈值','%':'宽度'}[effectSpec(id)?.unit]??'强度'):paramSpec(id,k)?.name||k
const effectLabel=(id,k='value')=>effectName(id)+(id==='stereoWidth'&&k==='value'?'':paramName(id,k))
const effectAliases={nameMask:'打码 遮名 名字 昵称 隐私 击倒 提示框 鱿鱼 整行',dissolve:'淡入 淡出 渐入 渐出',shake:'抖动 抖屏 震动',
 beatKeys:'踩点 卡点 鼓点 节奏 自动关键帧 组合',pencil:'铅笔画风 彩色铅笔 彩铅画 排线 纸纹',
 scheduleNotice:'日程更新 弹窗 提示',disconnectNotice:'断线 掉线 连接中断 弹窗 提示',
 connectionErrorNotice:'网络错误 连接失败 弹窗 提示',
 impact:'命中高光 击中 放射',titlePop:'片头 标题',beatZoom:'踩点 卡点 节奏 缩放 BPM',flash:'踩点 卡点 闪白',rgbSplit:'色差 重影',glow:'发光',directionBlur:'运动模糊',letterbox:'上下黑边',
 vocalRemoval:'去人声 解说 旁白 语音 人声分离 直播 录播',highPass:'高通 滤波',lowPass:'低通 高切 滤波',sound:'声音 音量',speed:'速度',crop:'裁剪',masterLimiter:'全局 混音'}
// Keep browse and search independent. Empty means manually closed, null picks the best match.
let effectGroup='抠像',matchedGroup=null
const helpGroup='控件帮助'
const freezeTools=[
 {id:'freezeFrame',name:'定格帧',kind:'freeze',category:'时间',description:'提取当前帧或末帧为工程图片，也可以插入时间线。'},

]
let described='nameMask'
function videoRate(a){
 const raw=String(a?.rate||'').trim()
 const value=raw.length<65&&raw.match(/^([0-9]+(?:\.[0-9]+|\/[0-9]+)?)\s*(?:fps|p)?$/i)
 if(!value)return 0
 const [n,d=1]=value[1].split('/').map(Number)
 return d&&Number.isFinite(n/d)?n/d:0
}
function effectConstraint(c,id){
 if(id==='masterLimiter')return ''
 if(!c)return '请先选中时间线上的一个片段。'
 const a=assets.get(c.asset),item=effectInfo(id)
 if(item?.kind==='transition')return transitionReason(c,transitionTarget(c),id)
 if(id==='speed')return ''
 if(id==='sound'||effectSpec(id)?.audioOnly)return a?.hasAudio?'':'请选择带声音的片段。'
 if(!visualTrack(c.track))return '仅支持 V1 至 V5 上的视频和图片。'
 if((id==='nameMask'||id==='rife2x'||item?.videoOnly)&&a?.kind!=='video')return '仅支持 V1 至 V5 上的视频片段。'
 if(id==='rife2x'){
  if(a.alpha)return '不支持带透明通道的视频。'
  if(a.vfr)return '不支持可变帧率的视频。'
  const rate=videoRate(a)
  if(Math.min(Math.abs(rate-30),Math.abs(rate-30000/1001))>.0001)
   return (rate?'原片为 '+round(rate,3)+' fps。':'原片帧率未知。')+'请选择 29.97 或 30 fps 视频。'
  if(c.speed!==1||c.keyframes?.speed?.some(k=>k.value!==1))return '请先将片段速度恢复为 1×。'
 }
 return ''
}
function effectBlock(c,id,action){
 if(action==='manage'||id==='masterLimiter')return ''
 if(selected.size>1)return '请只选中一个片段。'
 if(c&&!writable(c))return '请先解锁片段所在的轨道。'
 if(action==='add'&&plugin(c,id))return '已添加'
 if(!['remove','bypass'].includes(action))return effectConstraint(c,id)
 return ''
}
function effectButton(id,action,label,extra=''){
 return '<button type="button" data-effect="'+attr(id)+'" data-fx="'+action+'" class="feBtn feText '+extra+'">'+
  label+'</button>'
}
const beatSingles=['beatZoom','shake','flash','impact','rgbSplit','directionBlur','glow']
const isTrigger=k=>k.endsWith('.trigger')
const keyShape=keys=>keys.some(isTrigger)?'feTrigger':keys.every(k=>k.endsWith('.enabled'))?'feSwitch':''
function syncBeats(){
 const c=chosen()
 for(const b of all('[data-beat-style]')){
  const id=b.dataset.beatStyle
  const here=c?.keyframes?.['fx.'+id+'.trigger']?.some(k=>Math.abs(relative(c)-k.t)<epsilon)
  b.disabled=!!(busy||conflict||!writable(c)||selected.size!==1||cursor<c.at-epsilon||cursor>=end(c))
  b.textContent=here?'移除节拍':'＋ 踩点'
  b.title=here?'删除此处的单次触发':'在当前帧触发一次，10 帧内衰减'
 }
}
function addBeat(id){
 const c=chosen(),k='fx.'+id+'.trigger'
 if(!writable(c)||busy||cursor<c.at-epsilon||cursor>=end(c))return
 pause()
 const t=relative(c),list=c.keyframes?.[k]||[],i=list.findIndex(p=>Math.abs(p.t-t)<epsilon)
 if(i<0&&list.length>=100)return toast('每条触发轨最多 100 个节拍')
 const next=i<0?curves.put(list,t,100):list.filter((_,j)=>j!==i)
 tab='added';openControls.add(tab);keyFocus.added=k
 return setClip(c,{keyframes:{...c.keyframes,[k]:next}},(i<0?'添加节拍 · ':'移除节拍 · ')+effectName(id))
}
const transitionGroup=id=>{
 if(['cut','dissolve','dip','dipWhite','filmDissolve','noiseDissolve'].includes(id))return '溶解'
 if(['iris','diamond','boxIris'].includes(id))return '光圈'
 if(id.startsWith('push')||id.startsWith('split'))return '滑动'
 if(id.startsWith('wipe')||['blinds','checker','radial'].includes(id))return '划像'
 if(id.startsWith('ink')||id==='squidSpinReveal')return '墨水与鱿鱼'
 return '镜头与风格化'
}
const controlHelp=[
 ['转场','片头从黑场过渡到素材，片尾从素材过渡到黑场。选中 V1 后一段，点「与前一段」衔接两个镜头。居中保留剪点，重叠会缩短序列。'],
 ['变速','移除 AI 补帧后可变速。速度关键帧会改变片长，声音随速度变调。'],
 ['关键帧','点参数旁的菱形加帧。移动播放头后改值即可加帧，点击轨道上的菱形可定位或拖动。用下拉框切换参数，删除最后一帧保留当前值。'],
 ['运动','各参数可以独立加帧，关键帧之间线性插值。独立轨道优先于联动运动，其他参数继续联动。'],
 ['调色','可调整亮度、对比度、饱和度与色相。重置同时清除调色关键帧。'],
 ['裁切','四边按原画面百分比裁切。相对两边合计达到 100% 时画面完全隐藏。'],
 ['音频调整','−60 dB 为静音。淡出随片段末尾移动。成片到所有轨道中最晚的片段结束为止，主轨结束后以黑色为底。片段限幅器只处理当前片段，总线限幅作用于整条序列。'],
 ['动效','「日程已更新」「连接已中断」和「发生连接错误」可调整不透明度、缩放和垂直位置。透明图片可逐层添加到叠加轨，用「运动」单独调整。'],
 ['踩点','选中画面片段，把播放头移到鼓点，点「在此踩点」。组合会同时添加节拍推近、震屏和闪光的强度关键帧。展开设置可换为单项，也可在已添加的动效旁点「踩点」。'],
 ['已添加','左侧菱形控制开关，数值旁的菱形控制参数。开关在关键帧处切换。补帧和遮名应用于整段。']
]
function paintCatalog(){
 const list=by('EffectList')
 if(list.hidden)return
 const c=chosen(),a=assets.get(c?.asset)
 const rate=videoRate(a)
 text('EffectTarget',!c?'未选择片段':selected.size>1?'已选 '+selected.size+' 项':
  [c.track,a?.kind==='video'&&rate?round(rate,3)+' fps':kindNames[a?.kind],c.keyframes?.speed?'变速':c.speed+'×'].join('　'))
 by('EffectTarget').title=c?clipName(c):''
 if(effectLoading){list.innerHTML='<p class="feNote">正在读取效果目录…</p>';return}
 if(effectError){list.innerHTML='<p class="feNote feWarn">'+esc(effectError)+'</p>'+btn('reloadEffects','重试获取效果目录','','重试','feText feBlue');return}
 const query=by('EffectSearch').value.trim().toLowerCase(),words=query.split(/\s+/)
 const place=transitionTarget(c)
 const matches=[...(effectCatalog||[]),...freezeTools].filter(item=>{
  if(item.legacy||['titlePop','beatKeys','grayscale'].includes(item.id))return false
  if(item.id==='cut'&&place!=='join')return false
  const timing=item.kind==='transition'?'视频过渡 视频转场 片头 片尾 黑场 '+(centered(item.id)?'居中 踩点 卡点':item.id==='cut'?'':'重叠'):''
  const params=item.parameters?.map(p=>p.id+' '+p.name).join(' ')
  const haystack=[item.trigger?'踩点 节拍 鼓点 卡点':'',item.kind==='transition'?transitionGroup(item.id):'',item.name,item.category,item.id,item.description,timing,effectAliases[item.id],params].join(' ').toLowerCase()
  return words.every(w=>haystack.includes(w))
 })
 const tips=controlHelp.filter(pair=>words.every(w=>pair.join(' ').toLowerCase().includes(w)))
 const groups=new Map(['抠像','踩点特效','时间','隐私','画质','风格','色彩','变换','音频','基础调节'].map(g=>[g,[]]))
 for(const item of matches){
  const group=item.kind==='transition'?'转场 · '+transitionGroup(item.id):item.trigger?'踩点特效':item.id==='letterbox'?'风格':item.category
  if(!groups.has(group))groups.set(group,[])
  groups.get(group).push(item)
 }
 const visibleGroups=[...groups].filter(([,items])=>items.length)
 if(query&&matchedGroup===null){
  const exact=visibleGroups.find(([name,items])=>name===query||items.some(i=>i.id.toLowerCase()===query||i.name.toLowerCase()===query))
  matchedGroup=exact?.[0]??visibleGroups[0]?.[0]??(tips.length?helpGroup:'')
  described=matches.length===1?matches[0].id:''
 }
 const activeGroup=query?matchedGroup:effectGroup
 const help=tips.length?'<details class="feFxHelp"'+(activeGroup===helpGroup?' open':'')+'><summary data-category="'+helpGroup+'">控件帮助</summary>'+
  tips.map(([name,desc])=>'<p><b>'+name+'</b>　'+desc+'</p>').join('')+'</details>':''
 const shown=c?curves.evaluate(c,relative(c)):null
 const renderItem=item=>{
  const {id,kind,description,name}=item,installed=plugin(shown,id)
  const transition=kind==='transition',control=kind==='control',current=transition&&id===(place==='join'?c?.transition:c?.[place]?.kind)
  const off=installed?.enabled===false||current&&c?.[place]?.enabled===false
  const action=control?'control':transition?'transition':installed?'manage':'add'
  const reason=kind==='freeze'?freezeReason(c):effectBlock(c,id,action)
  const label=control?'打开':transition?current?'调整':'应用':installed?'管理':'添加'
  const open=described===id
  const icon=transition?'split':item.audioOnly||id==='masterLimiter'?'audio':control?'move':id==='nameMask'?'blind':'fx'
  const bounds=transition&&place!=='join'?' 单片转场保持片长和原声。':centered(id)?' 默认 '+round(centeredDurations[id],3)+' 秒，居中覆盖剪点，声音位置不变。':
   transition&&id!=='cut'?' 两段重叠，序列随之缩短。':
   id==='shake'?' 强度 '+item.min+' 至 '+item.max+'，画面会稍微放大。':''
  const detail=transition&&place!=='join'?(place==='edgeIn'?'黑场 → 素材':'素材 → 黑场')+'，使用'+name+'。'+bounds:
   id==='nameMask'?description+' 全局关闭时，已启用此效果的片段仍会在导出时智能遮挡。':description+bounds+(item.trigger?' 每个三角关键帧触发一次，持续 10 帧。':'')
  const canDrag=transition&&id!=='cut'
  return '<div class="feFxCard'+(open?' feDescribed':'')+'">'+
   '<div class="feRow"><button type="button" class="feFxLabel" data-info="'+attr(id)+'" aria-expanded="'+open+'" '+
   (canDrag?'data-drag-transition="'+attr(id)+'" ':'')+'title="'+attr(detail+(canDrag?' 拖到片段左右两侧可加片头或片尾转场。':''))+'">'+
   svg(icon,14)+'<span>'+esc(name)+'</span></button>'+
   (installed||current?'<i class="feFxState'+(off?' feFxOff':'')+'" aria-label="'+(off?'已停用':'已启用')+'"></i>':'')+
   (kind==='freeze'?'<button class="feBtn feText feBlue" data-action="'+id+'" '+(busy||reason?'disabled':'')+' title="'+attr(reason||name)+'">设置</button>':
    effectButton(id,action,label,installed||current?'':'feBlue'))+'</div>'+
   (open?'<small>'+esc(detail)+'</small>':'')+
   (reason&&(open||matches.length===1)?'<small class="feWarn" role="status">'+esc(reason)+'</small>':'')+'</div>'
 }
 const before=list.scrollTop
 list.innerHTML=visibleGroups.map(([name,items])=>{
  const open=activeGroup===name
  return '<button class="feFxCategory" type="button" data-category="'+attr(name)+'" aria-expanded="'+open+'">'+
   svg(open?'down':'right',13)+esc(name)+gap+'<small>'+items.length+'</small></button>'+
   (open?(name.startsWith('转场 · ')?'<div class="feCutList">'+placeButtons(c,true):'')+items.map(renderItem).join('')+(name.startsWith('转场 · ')?'</div>':''):'')
 }).join('')+help||'<div class="feNote">没有匹配的效果</div>'
 updateEffectButtons(list)
 list.scrollTop=before
}
function updateEffectButtons(panel){
 for(const b of panel.querySelectorAll('button[data-effect]')){
  const {effect,fx}=b.dataset,reason=effectBlock(chosen(),effect,fx)
  b.disabled=!!(busy||conflict||!project||!chosen()&&effect!=='masterLimiter'||reason)
  b.setAttribute('aria-label',b.textContent+' · '+effectName(effect))
  if(panel===by('EffectList'))b.title=reason||b.textContent+' · '+effectName(effect)
 }
 syncBeats()
}
async function fetchEffects(){
 if(effectLoading||effectCatalog)return
 effectLoading=true;effectError='';paintCatalog()
 try{effectCatalog=(await api('effects')).items}
 catch(e){effectError=e.message||'暂时无法读取效果目录'}
 finally{effectLoading=false;paintCatalog()}
}
const stock=S3Stock.init({by,api,esc,attr,key,toast,request,showEffectLibrary})
function showEffectLibrary(show,isStock=false){
 toggle('stockBin',isStock)
 for(const id of ['Stock','StockFoot','StockSearch'])by(id).hidden=!isStock
 toggle('effectLibrary',show);toggle('projectBin',!show&&!isStock)
 for(const id of ['Search','Library','AssetFoot','Count'])by(id).hidden=show||isStock
 for(const id of ['EffectSearch','EffectList','EffectFoot'])by(id).hidden=!show
 ctrl('grid').hidden=ctrl('import').hidden=show||isStock
 if(isStock){visibleThumbs.clear();clearTimeout(thumbTimer);return stock.load()}
 if(show){
  visibleThumbs.clear();clearTimeout(thumbTimer)
  fetchEffects()
  if(project)changeTab('added')
  else paintCatalog()
 }else if(project)rebuildBin(true)
}
by('EffectSearch').oninput=()=>{
 matchedGroup=null;described=''
 by('EffectList').scrollTop=0
 paintCatalog()
}
by('EffectList').onclick=e=>{
 const button=e.target.closest('button,summary')
 if(!button)return
 const {info,category}=button.dataset
 if(category){
  e.preventDefault()
  if(by('EffectSearch').value.trim())matchedGroup=matchedGroup===category?'':category
  else effectGroup=effectGroup===category?'':category
  described=''
 }else if(info)described=described===info?'':info
 else return
 paintCatalog()
 const next=[...by('EffectList').querySelectorAll('button,summary')].find(b=>info?b.dataset.info===info:b.dataset.category===category)
 next?.focus({preventScroll:true})
 if(info)next?.closest('.feFxCard').scrollIntoView({block:'nearest'})
 else next?.scrollIntoView({block:next.getAttribute('aria-expanded')==='true'||next.parentElement.open?'start':'nearest'})
}
function effectInputs(f,part,disabled){
 const {min,max,step=1,unit=''}=paramSpec(f.id,part)
 const label=effectLabel(f.id,part),name=paramName(f.id,part)
 if(f.id==='shapeMask'&&['shape','inverse'].includes(part)){
  const options=part==='shape'?['椭圆','矩形']:['保留内部','保留外部']
  return '<div class="feFxAdjust" data-param="'+part+'">'+diamond('fx.'+f.id+'.'+part)+'<span>'+esc(name)+'</span>'+
   '<select style="grid-column:3/-1;min-width:0" aria-label="'+attr(label)+'" data-mask-mode="'+part+'" '+(disabled?'disabled':'')+'>'+
   options.map((s,i)=>'<option value="'+i+'" '+(Math.round(strength(f,part))===i?'selected':'')+'>'+s+'</option>').join('')+'</select></div>'
 }
 const input=type=>'<input data-strength="'+attr(f.id+(part==='value'?'':'.'+part))+'" data-fx-param="'+attr(part)+'" type="'+type+'" '+
  'aria-label="'+attr(label+(type==='range'?'滑块':'')+(unit?'（'+unit+'）':''))+'" '+
  'min="'+min+'" max="'+max+'" step="'+step+'" value="'+round(strength(f,part),3)+'" '+(disabled?'disabled':'')+'>'
 return '<div class="feFxAdjust" data-param="'+attr(part)+'">'+diamond('fx.'+f.id+'.'+part)+'<span>'+esc(name)+'</span>'+
  input('range')+input('number')+'<span class="feFxUnit">'+esc(unit)+'</span></div>'
}
const foldedEffects=new Set()
function toggleEffectFold(c,id){
 const key=c.id+':'+id
 if(foldedEffects.has(key))foldedEffects.delete(key)
 else foldedEffects.add(key)
 inspector()
 const b=q('[data-fx-fold="'+id+'"]')
 b?.focus({preventScroll:true});b?.scrollIntoView({block:'nearest'})
}
const keyColor=f=>'#'+['r','g','b'].map(k=>Math.round(strength(f,k)).toString(16).padStart(2,'0')).join('')
function chromaPicker(f){
 return '<div class="feKeyColor"><input type="color" aria-label="键控颜色" value="'+keyColor(f)+'">'+
 '<button type="button" class="feBtn feText" data-color="#00ff00">绿幕</button>'+
 '<button type="button" class="feBtn feText" data-color="#0000ff">蓝幕</button>'+
 btn('sampleColor','在节目监视器中吸取选中素材的原始颜色','','吸管','feText')+'</div>'
}
function changeColor(color){
 const c=chosen()
 if(!writable(c)||busy||!plugin(c,'chromaKey'))return
 const patch={}
 for(const [i,k] of ['r','g','b'].entries())patch['fx.chromaKey.'+k]=parseInt(color.slice(i*2+1,i*2+3),16)
 return applyParameters(c,patch,'设置键控颜色')
}
let picking=''
by('Inspector').addEventListener('change',e=>{if(e.target.matches('.feKeyColor input'))changeColor(e.target.value)})
function installedEffects(c){
 if(!plugins(c).length)return '<div class="feFxEmpty">'+btn('browseEffects','打开效果库','plus','添加效果','feText')+'</div>'
 return plugins(curves.evaluate(c,relative(c))).map(f=>{
  const key='fx.'+f.id+'.',anim=!['rife2x','nameMask'].includes(f.id)
  const details=adjustable(f.id),open=details&&!foldedEffects.has(c.id+':'+f.id)
  const title='<span class="feFxName">'+(f.id==='rife2x'?'AI 补帧 <span>30 → 60</span>':esc(effectName(f.id)))+'</span>'
  const params=open?['value',...extraParams(f.id).map(p=>p.id)].map(k=>effectInputs(f,k,!f.enabled||selected.size>1)).join(''):''
  return '<div class="feFxGroup" role="group" data-installed="'+attr(f.id)+'" aria-label="'+attr(effectName(f.id))+'"><div class="feFxInstalled">'+
   (anim?diamond(key+'enabled'):'<span class="feFxState'+(f.enabled?'':' feFxOff')+'" role="img" aria-label="'+(f.enabled?'已启用':'已停用')+'"></span>')+
   (details?'<button class="feBtn feDisclosure feFxFold" type="button" data-fx-fold="'+attr(f.id)+'" aria-expanded="'+open+'">'+svg(open?'down':'right',13)+title+'</button>':title)+
   (beatSingles.includes(f.id)?'<button type="button" class="feBtn feText" data-beat-style="'+f.id+'">踩点</button>':'')+
   effectButton(f.id,f.enabled?'bypass':'enable',f.enabled?'停用':'启用')+
   effectButton(f.id,'remove','移除')+'</div>'+(open&&f.id==='chromaKey'&&f.enabled&&selected.size===1?chromaPicker(f):'')+params+'</div>'
 }).join('')
}
function changeEffect(id,action){
 const c=chosen()
 if(busy||!c&&id!=='masterLimiter'||effectBlock(c,id,action))return
 if(action==='control')return changeTab(id)
 if(action==='transition'){
  changeTab('clip')
  q('.feCutControls')?.scrollIntoView({block:'nearest'})
  const place=transitionTarget(c)
  if(place!=='join')return c[place]?.kind===id?by('EdgeType')?.focus():changeEdge(c,place,id)
  return c.transition===id?by('Transition')?.focus():changeTransition(c,id)
 }
 if(action==='manage'||action==='add')foldedEffects.delete(c.id+':'+id)
 if(action==='manage'){
  changeTab('added')
  q('[data-installed="'+id+'"]')?.scrollIntoView({block:'nearest'})
  return
 }
 const enabledKey='fx.'+id+'.enabled'
 if((action==='enable'||action==='bypass')&&c.keyframes?.[enabledKey])
  return applyParameters(c,{[enabledKey]:Number(action==='enable')},'开关关键帧 · '+effectName(id))
 const effects=plugins(c).filter(f=>f.id!==id)
 if(action==='add'){
  if(!effectCatalog?.some(f=>f.id===id))return
  effects.push({id,enabled:true})
 }else{
  if(!plugin(c,id))return
  if(action!=='remove')effects.splice(plugins(c).findIndex(f=>f.id===id),0,{...plugin(c,id),enabled:action==='enable'})
 }
 const verb={add:'添加',remove:'移除',bypass:'停用',enable:'启用'}[action]
 tab='added';openControls.add(tab);transform=false
 const patch={effects}
 if(action==='add'&&beatSingles.includes(id)){
  if(cursor<c.at||cursor>=end(c))seek(c.at,true)
  const k=keyFocus.added='fx.'+id+'.trigger'
  patch.keyframes={...c.keyframes,[k]:[{t:relative(c),value:100}]}
 }
 return setClip(c,patch,verb+' · '+effectName(id),{revealEffect:action==='add'?id:''})
}
function effectSummary(){
 const all=project?.clips.map(c=>plugin(c,'rife2x')).filter(Boolean)||[]
 const active=all.filter(f=>f.enabled).length
 const masks=project?.clips.map(c=>plugin(c,'nameMask')).filter(Boolean)||[]
 const masked=masks.filter(f=>f.enabled).length
 return {active,bypassed:all.length-active,masked,maskOff:masks.length-masked}
}
showEffectLibrary(false)

/* 效果控件。滑块和画布拖动只预览，松开后按完整操作写一次历史。 */
const fields={
 a:['源入点','秒',0,1e8,.001],z:['源出点','秒',0,1e8,.001],at:['成片位置','秒',0,1e8,.001],
 speed:['速度','×',.5,2,.01],overlap:['重叠','秒',.05,3,.01],
 edgeIn:['片头时长','秒',.05,10,.001],edgeOut:['片尾时长','秒',.05,10,.001],
 cropLeft:['左侧','%',0,100,.1],cropRight:['右侧','%',0,100,.1],cropTop:['顶部','%',0,100,.1],cropBottom:['底部','%',0,100,.1],
 x:['水平','%',-200,200,.1],y:['垂直','%',-200,200,.1],scale:['缩放','%',1,500,.1],
 rotate:['旋转','°',-360,360,.1],opacity:['不透明度','%',0,100,.1],
 brightness:['亮度','%',0,200,1],contrast:['对比度','%',0,200,1],saturation:['饱和度','%',0,200,1],hue:['色相','°',-180,180,1],
 gain:['增益','dB',-60,12,.1],fadeIn:['淡入','秒',0,7200,.01],fadeOut:['淡出','秒',0,7200,.01]
}
function group(title,reset=''){
 return '<div class="feGroup"><strong>'+title+'</strong>'+gap+(reset?btn(reset,'重置'+title,'reset'):'')+'</div>'
}
const transitionPlaces={edgeIn:'片头',join:'与前一段',edgeOut:'片尾'}
const selectedPlaces=new Map()
const canJoin=c=>c?.track==='V1'&&rows.V1[0]!==c
const nextMain=c=>c.track==='V1'?rows.V1[rows.V1.indexOf(c)+1]:null
const usedEdge=(c,side)=>c?.[side]&&c[side].enabled!==false?c[side].duration:0
const usedIn=c=>transitionSpan(c)+usedEdge(c,'edgeIn')
const usedOut=c=>transitionSpan(nextMain(c))+usedEdge(c,'edgeOut')
function transitionTarget(c){
 if(!c)return 'edgeIn'
 const last=selectedPlaces.get(c.id)
 if(last&&!(last==='join'&&!canJoin(c)))return last
 if(c.edgeIn)return 'edgeIn'
 if(c.edgeOut&&c.transition==='cut')return 'edgeOut'
 return canJoin(c)?'join':'edgeIn'
}
function placeButtons(c,library=false){
 const target=transitionTarget(c)
 const buttons=Object.entries(transitionPlaces).map(([side,label])=>{
  const invalid=!visualTrack(c?.track)||side==='join'&&!canJoin(c)
  const placed=side==='join'?!!c?.overlap:!!c?.[side],off=placed&&side!=='join'&&!usedEdge(c,side)
  const hint=side==='join'?'连接前一段与选中片段 · V1 第二段起':side==='edgeIn'?'黑场 → 本片':'本片 → 黑场'
  return '<button type="button" data-place="'+side+'" aria-label="'+label+'" aria-pressed="'+(side===target)+'" title="'+hint+'" '+
   (invalid?'disabled':'')+'>'+label+(placed?'<i class="'+(off?'feOff':'')+'"></i>':'')+'</button>'
 }).join('')
 return '<div role="group" aria-label="转场位置" class="fePlaces'+(library?' fePlaceBar':'')+'">'+buttons+'</div>'
}
function selectPlace(c,side){
 selectedPlaces.set(c.id,side)
 changeTab('clip')
 q('.feCutControls')?.scrollIntoView({block:'nearest'})
}
function maxEdge(c,side){
 if(side==='edgeIn'&&transitionSpan(c)||side==='edgeOut'&&transitionSpan(nextMain(c)))return 0
 return limit(c.duration-(side==='edgeIn'?usedOut(c):usedIn(c)),0,10)
}
function transitionReason(c,place,id){
 if(!visualTrack(c?.track))return '请选择 V1 至 V5 上的视频或图片。'
 if(place==='join'){
  if(!canJoin(c))return '请选择 V1 第二段或以后的片段。'
  if(id==='cut')return ''
  if(usedEdge(c,'edgeIn'))return '请先停用本片的片头转场。'
  if(usedEdge(rows.V1[rows.V1.indexOf(c)-1],'edgeOut'))return '请先停用上一段的片尾转场。'
  if(maxOverlap(c,id)<.05-epsilon)return '相邻片段没有足够的转场空间。'
 }else{
  if(place==='edgeIn'&&transitionSpan(c))return '请先将本片的「与前一段」改为直切。'
  if(place==='edgeOut'&&transitionSpan(nextMain(c)))return '请先将下一段的「与前一段」改为直切。'
  if(maxEdge(c,place)<.05-epsilon)return '请缩短另一端的转场或延长片段。'
 }
 return ''
}
function maxOverlap(c,kind=c.transition){
 const i=rows.V1.indexOf(c),prev=rows.V1[i-1],next=rows.V1[i+1]
 if(!prev||usedEdge(prev,'edgeOut')||usedEdge(c,'edgeIn'))return 0
 const available=Math.min(prev.duration-usedIn(prev),c.duration-transitionSpan(next)-usedEdge(c,'edgeOut'))
 return limit(available*(centered(kind)?2:1),0,3)
}
function changeTransition(c,transition){
 const max=maxOverlap(c,transition)
 const reason=transitionReason(c,'join',transition)
 if(reason){inspector();return toast(reason)}
 const duration=centered(transition)?effectInfo(transition)?.defaultDuration??centeredDurations[transition]:
  centered(c.transition)?.5:c.overlap||.5
 const overlap=transition==='cut'?0:limit(duration,.05,max)
 return setClip(c,{transition,overlap},'与前一段 · '+transitions[transition],{jump:true,revealCut:true})
}
function changeEdge(c,side,kind){
 if(!kind)return setClip(c,{[side]:null},'移除'+transitionPlaces[side]+'转场',{revealCut:true})
 const reason=transitionReason(c,side,kind)
 if(reason){inspector();return toast(reason)}
 const duration=limit(centeredDurations[kind]??c[side]?.duration??.5,.05,maxEdge(c,side))
 return setClip(c,{[side]:{kind,duration,enabled:true}},transitionPlaces[side]+' · '+transitions[kind],
  {relative:side==='edgeIn'?duration/(2*c.duration):1-duration/(2*c.duration),jump:true,revealCut:true})
}
function toggleEdge(c,side){
 const edge=c?.[side]
 if(!edge||!writable(c))return
 const enabled=edge.enabled===false
 if(enabled){
  const reason=transitionReason(c,side,edge.kind)
  if(reason)return toast(reason)
  if(edge.duration>maxEdge(c,side)+epsilon)return toast('请先将时长缩短到 '+round(maxEdge(c,side),3)+' 秒以内')
 }
 return setClip(c,{[side]:{...edge,enabled}},(enabled?'启用':'停用')+transitionPlaces[side]+'转场',{revealCut:true})
}
const hasTransition=c=>!!c&&(c.transition!=='cut'||!!c.edgeIn||!!c.edgeOut)
function resetAllTransitions(confirm=false){
 const targets=project.clips.filter(c=>visualTrack(c.track)&&hasTransition(c))
 if(!targets.length)return toast('序列中没有转场')
 const blocked=targets.find(c=>!writable(c))
 if(blocked)return toast('请先解锁 '+blocked.track+' 及关联轨道')
 if(confirm){
  by('Dialog').close()
  return edit('全序列转场重置为直切',[{op:'resetAllTransitions'}],{revealCut:true})
 }
 pause()
 return dialog('全序列改为直切？','<p>将移除 '+targets.length+' 个片段的所有转场，包括已停用的片头和片尾。解除重叠会顺延后面的主轨镜头。可一次撤销。</p>'+
  '<div class="feRow">'+btn('dismiss','取消','','取消','feText')+gap+btn('confirmResetTransitions','全序列改为直切','','全部改为直切','feText feBlue')+'</div>')
}
function cutControls(c){
 const side=transitionTarget(c),join=side==='join',edge=c[side],kind=join?c.transition:edge?.kind
 const center=join&&centered(kind)
 const title=join?(center?'与前一段 · 居中':kind==='cut'?'与前一段 · 直切':'与前一段 · 重叠'):(side==='edgeIn'?'黑场 → 本片':'本片 → 黑场')
 const suggestion=transitionReason(c,side,'zoomPunch')
 const opt=([k,v])=>'<option value="'+k+'" '+(kind===k?'selected':'')+'>'+v+'</option>'
 const choices=Object.entries(transitions).filter(([k])=>k!=='cut'&&(k!=='squidSpin'||[c.transition,c.edgeIn?.kind,c.edgeOut?.kind].includes(k)))
 const options=isCenter=>choices.filter(([k])=>centered(k)===isCenter).map(opt).join('')
 let html='<div class="feCutControls"><div class="fePlaceLine">'+placeButtons(c)+
  btn('resetTransitions','重置本片所有转场为直切','reset')+
  btn('resetAllTransitions','全序列改为直切…','more')+
  '</div><div class="feGroup"><strong>'+title+'</strong>'+gap
 if(edge)html+=btn('toggleEdge','切换'+transitionPlaces[side]+'转场','',edge.enabled===false?'启用':'停用','feText')+
  btn('removeEdge','移除'+transitionPlaces[side]+'转场','trash')
 html+='</div><div class="feRow feSelect">'
 if(join){
  html+='<select id="feTransition" aria-label="与前一段转场"><option value="cut">直切</option>'+
   '<optgroup label="居中 · 剪点不变" '+(maxOverlap(c,'zoomPunch')<.05-epsilon?'disabled':'')+'>'+options(true)+'</optgroup>'+
   '<optgroup label="重叠 · 缩短序列" '+(maxOverlap(c,'dissolve')<.05-epsilon?'disabled':'')+'>'+options(false)+'</optgroup></select>'
 }else{
  html+='<select id="feEdgeType" aria-label="'+transitionPlaces[side]+'转场" '+(suggestion?'disabled':'')+'>'+
   '<option value="">无转场</option>'+choices.map(opt).join('')+'</select>'
 }
 if(join||edge)html+=btn('watchCut','从转场前一秒开始播放','play','预览','feText')
 html+='</div>'
 if(join&&kind!=='cut')html+=field('overlap',c.overlap,{max:Math.max(maxOverlap(c),.05),label:center?'总时长':'重叠',step:center?.001:.01})
 if(edge)html+=field(side,edge.duration,{max:edge.enabled===false?10:Math.max(.05,maxEdge(c,side))})
 if(suggestion)html+='<div class="feCutHint">'+suggestion+'</div>'
 return html+'</div>'
}
function trimMinimum(c){
 return Math.max(minimum,usedIn(c)+usedOut(c))
}
function field(k,n,opts={}){
 const [name,unit,min,max,step]=fields[k],hi=opts.max??max,label=opts.label||name
 const rangeName='aria-label="'+label+'滑块" data-slider="'+k+'"'
 const value=round(n,3)
 const keyed=k in pose||k in colors||k in audioDefaults||k in cropDefaults||k==='speed'
 return '<div class="feField'+(keyed?' feParam':'')+'" data-field="'+k+'">'+(keyed?diamond(k):'')+'<label for="feProp-'+k+'">'+label+'</label>'+
  (opts.range===false?'<time>'+timelineFrames.stamp(n)+'</time>':'<input type="range" '+rangeName+' min="'+min+'" max="'+(opts.sliderMax??hi)+'" step="'+(opts.step??step)+'" value="'+value+'">')+
  '<input id="feProp-'+k+'" aria-label="'+label+'" data-prop="'+k+'" type="number" step="any" min="'+min+'" max="'+hi+'" value="'+value+'"><span>'+unit+'</span></div>'
}
// Independent property tracks coexist with the original linked motion keys.
// An individual track overrides only its own component of the linked pose.
const keyFocus={motion:'',sound:'',added:'',clip:'',color:'',speed:'',crop:''}
const propertyTab=k=>k.startsWith('fx.')?'added':k in pose?'motion':k in colors?'color':k in audioDefaults?'sound':k in cropDefaults?'crop':k==='speed'?'speed':'clip'
function keyLabel(k){
 if(!k)return '联动运动'
 if(fields[k])return (k in cropDefaults?'裁切':'')+fields[k][0]
 const [,id,part]=k.split('.')
 return part==='trigger'?effectName(id)+' · 单次触发':part==='enabled'?effectName(id)+'开关':effectLabel(id,part)
}
function diamond(k){
 return '<button type="button" class="feBtn feAnimate" data-animate="'+attr(k)+'" aria-label="'+attr(keyLabel(k))+'关键帧" aria-pressed="false">'+svg('key',14)+'</button>'
}
const activeKeys=c=>keyFocus[tab]?c.keyframes?.[keyFocus[tab]]||[]:tab==='motion'?c.keys:[]
const keyIndex=(c,u)=>activeKeys(c).findIndex(k=>Math.abs(k.t-u)<epsilon)
function keyRail(c){
 const names=Object.keys(c.keyframes||{}).filter(k=>propertyTab(k)===tab)
 if(tab==='motion')names.unshift('')
 if(!names.includes(keyFocus[tab]))keyFocus[tab]=names[0]||''
 if(!names.length)return ''
 const track=keyFocus[tab]
 return '<div class="feKeyEditor"><div class="feRow feKeyControls">'+
  '<select id="feKeyTrack" aria-label="当前关键帧参数">'+names.map(k=>'<option value="'+attr(k)+'" '+(k===track?'selected':'')+'>'+esc(keyLabel(k))+'</option>').join('')+'</select>'+
  btn('prevKey','上一个关键帧','left')+btn('addKey','在当前位置加帧','key')+btn('nextKey','下一个关键帧','right')+
  '<time id="feKeyCount"></time>'+btn('delKey','删除此关键帧','trash')+'</div>'+
  '<div id="feKeyRail"><b></b>'+activeKeys(c).map((k,i)=>'<i class="'+keyShape([track])+'" data-key="'+i+'" title="'+stamp(c.at+k.t*c.duration)+'" style="left:'+k.t*100+'%"></i>').join('')+'</div></div>'
}
function currentValue(c,k,u){
 if(k in pose)return poseAt(c,u)[k]
 if(!k.startsWith('fx.'))return curves.value(c,k,u,c[k])
 const [,id,part]=k.split('.'),f=plugin(c,id)
 return curves.value(c,k,u,part==='enabled'?Number(f.enabled):strength(f,part))
}
function animateParameter(c,k){
 if(!writable(c)||busy||selected.size>1)return
 pause()
 if(cursor<c.at||cursor>end(c))seek(c.at,true)
 tab=propertyTab(k);openControls.add(tab);keyFocus[tab]=k
 const u=relative(c)
 if(keyIndex(c,u)>=0){inspector();return}
 const n=currentValue(c,k,u)
 let points=c.keyframes?.[k]
 // Preserve existing motion animation when taking one parameter out of a group.
 if(!points&&k in pose&&c.keys.length>1)points=c.keys.map(x=>({t:x.t,value:x[k]}))
 points=curves.put(points||[],u,n)
 if(!points)return toast('每个参数最多 100 个关键帧')
 return setClip(c,{keyframes:{...c.keyframes,[k]:points}},'添加关键帧 · '+keyLabel(k))
}
function staticValue(c,k,n){
 if(k in pose)return {keys:c.keys.map(key=>({...key,[k]:n}))}
 if(!k.startsWith('fx.'))return {[k]:n}
 const [,id,part]=k.split('.')
 return {effects:plugins(c).map(f=>f.id===id?{...f,[part]:part==='enabled'?!!n:n}:f)}
}
function resetGroup(c,defaults,title){
 const keyframes={...c.keyframes}
 for(const k in defaults)delete keyframes[k]
 const groupName=propertyTab(Object.keys(defaults)[0])
 keyFocus[groupName]=''
 return setClip(c,defaults===pose?{keyframes,keys:[{t:0,...pose}]}:{keyframes,...defaults},title)
}
function parameterPatch(c,changes){
 const patch={},motion={}
 for(const [k,n] of Object.entries(changes)){
  const points=c.keyframes?.[k]
  if(points){
   const next=curves.put(points,relative(c),n)
   if(!next)return null
   if(!patch.keyframes)patch.keyframes={...c.keyframes}
   patch.keyframes[k]=next
  }else if(k in pose)motion[k]=n
  else Object.assign(patch,staticValue(patch.effects?{...c,effects:patch.effects}:c,k,n))
 }
 if(Object.keys(motion).length){
  patch.keys=keysAt(c,motion)
  if(!patch.keys)return null
 }
 return patch
}
function applyParameters(c,changes,title){
 const patch=parameterPatch(c,changes)
 if(!patch){inspector();redrawMedia();return toast('每个参数最多 100 个关键帧')}
 for(const k in changes)if(c.keyframes?.[k]){tab=propertyTab(k);keyFocus[tab]=k}
 return setClip(c,patch,title)
}
function masterConfig(){
 return project?.masterLimiter||{enabled:false,value:limitSpec.default}
}
function masterPanel(){
 const state=masterConfig(),spec=effectSpec('masterLimiter')
 const input=type=>'<input type="'+type+'" data-master-value aria-label="总线限幅阈值'+(type==='range'?'滑块':'')+'（dB）" '+
  'min="'+spec.min+'" max="'+spec.max+'" step="'+spec.step+'" value="'+round(state.value,2)+'" '+(state.enabled?'':'disabled')+'>'
 return '<label class="feMaster"><input type="checkbox" id="feMasterEnabled" '+(state.enabled?'checked':'')+'>启用总线限幅</label>'+
  '<div class="feField"><label>阈值</label>'+input('range')+input('number')+'<span>dB</span></div>'
}
function setMaster(state){
 editing=false
 const old=masterConfig()
 if(state.value===old.value&&state.enabled===old.enabled)return
 return edit('总线限幅 · '+(state.enabled?state.value+' dB':'停用'),[{op:'master',masterLimiter:state}])
}
function updateMaster(input,commit){
 const value=input.valueAsNumber
 editing=!commit
 if(!Number.isFinite(value)||value<limitSpec.min||value>limitSpec.max){
  if(commit){inspector();toast('总线限幅阈值须在 −24 至 0 dB 之间')}
  return
 }
 if(commit)return setMaster({...masterConfig(),value})
 for(const node of all('[data-master-value]'))if(node!==input)node.value=value
}
function controlGroup(name,summary,reset,body){
 const open=openControls.has(name),active=open&&tab===name,label=controlNames[name]
 return '<section data-control="'+name+'" class="feControl'+(active?' feControlActive':'')+'">'+
  '<div class="feRow feControlHead"><button type="button" class="feBtn feDisclosure" data-action="'+name+'" aria-expanded="'+open+'" aria-pressed="'+active+'">'+
  svg(open?'down':'right',13)+label+gap+'<span>'+esc(summary)+'</span></button>'+
  (reset?btn(reset,'重置'+label,'reset','', 'feControlReset'):'')+'</div>'+
  (open?'<div class="feControlBody">'+body()+'</div>':'')+'</section>'
}
function inspector(){
 const c=chosen(),a=assets.get(c?.asset),visual=visualTrack(c?.track)
 const box=by('Inspector'),oldScroll=box.scrollTop
 text('Selection',c?(selected.size>1?selected.size+' 项 · ':'')+c.track+'　'+clipName(c):'')
 by('Selection').title=clipName(c)
 const master=masterConfig()
 let html=''
 if(c){
  if(!writable(c))html+='<div class="feNote feWarn">轨道已锁定</div>'
  else if(selected.size>1)html+='<div class="feNote">请选择单个片段调整效果</div>'
  if(a?.caption)html+='<div class="feRow">'+btn('editCaption','修改文字、样式和时长','','编辑文字','feText feBlue')+'</div>'
  const repeat=(defaults,settings={})=>Object.keys(defaults).map(k=>field(k,c[k]??defaults[k],settings[k])).join('')
  const rail=name=>tab===name?keyRail(c):''
  const points=Object.keys(c.keyframes||{})
  const hint=(name,note='')=>points.some(k=>propertyTab(k)===name)?'◆ 关键帧':note
  html+=controlGroup('clip',timelineFrames.stamp(c.duration),'',()=>{
   const i=rows.V1.indexOf(c)
   let body=field('a',c.a,{range:false,max:a.duration})+field('z',c.z,{range:false,max:a.duration})+
    (i<0?field('at',c.at,{range:false}):'<div class="feRow feOrder"><span>顺序</span><time>'+(i+1)+' / '+rows.V1.length+'</time>'+gap+btn('moveLeft','向前移动一段','left')+btn('moveRight','向后移动一段','right')+'</div>')
   if(visual)body+=cutControls(c)
   return body
  })
  html+=controlGroup('speed',hint('speed',(c.reverse?'倒放 · ':'')+c.speed+'×'),'resetSpeed',()=>rail('speed')+field('speed',c.speed)+
   (a?.kind==='image'?'':'<label style="display:flex;gap:7px;align-items:center;margin:7px 12px"><input type="checkbox" id="feReverse" '+(c.reverse?'checked ':'')+(!writable(c)||selected.size>1?'disabled':'')+'>倒放</label>'))
  if(visual){
   html+=controlGroup('motion',hint('motion',c.keys.length>1?'◆ 联动':''),'resetMotion',()=>rail('motion')+
    Object.keys(pose).map(k=>field(k,c.keys[0][k])).join(''))
   html+=controlGroup('crop',hint('crop'),'resetCrop',()=>rail('crop')+repeat(cropDefaults))
   html+=controlGroup('color',hint('color'),'resetColor',()=>rail('color')+repeat(colors)+
    '<div class="feRow fePresets">'+btn('contrastLook','增强对比度和饱和度','','鲜明','feText')+btn('softLook','降低对比度与饱和度','','柔和','feText')+btn('monoLook','将饱和度设为零','','黑白','feText')+'</div>')
  }
  if(a?.hasAudio){
   const fadeSetting={sliderMax:Math.max(.05,Math.min(7200,c.duration))}
   html+=controlGroup('sound',hint('sound',c.track==='V1'?'A1 · 联动原声':c.gain+' dB'),'resetAudio',()=>rail('sound')+
    repeat(audioDefaults,{fadeIn:fadeSetting,fadeOut:fadeSetting})+
    '<div class="feRow fePresets">'+btn('quiet','片段静音','','静音','feText')+btn('unity','设为原始增益','','0 dB','feText')+btn('fades','首尾各淡化半秒','','首尾淡化','feText')+'</div>')
  }
  html+=controlGroup('added',plugins(c).length+' 项','',()=>rail('added')+installedEffects(c))
 }else html='<div class="feNote">未选择片段</div>'
 html+=controlGroup('masterLimiter','全局 · '+(master.enabled?master.value+' dB':'停用'),'resetMaster',masterPanel)
 box.innerHTML=html
 for(const button of box.querySelectorAll('button[title]'))button.removeAttribute('title')
 if(!c)return
 if(plugin(c,'rife2x')){
  for(const el of box.querySelectorAll('[data-field=speed] input,[data-field=speed] button,[data-action=resetSpeed]'))el.disabled=true
 }
 updateEffectButtons(box)
 if(!writable(c)||selected.size>1){
  for(const el of box.querySelectorAll('.feControl:not([data-control=masterLimiter]) :is(button:not(.feDisclosure),select,input)'))el.disabled=true
 }else{
  if(ctrl('moveLeft'))ctrl('moveLeft').disabled=c===rows.V1[0]
  if(ctrl('moveRight'))ctrl('moveRight').disabled=c===rows.V1.at(-1)
 }
 syncMotion()
 box.scrollTop=oldScroll
}
function syncMotion(){
 const c=focused()
 if(!c)return
 syncBeats()
 const t=relative(chosen()),at=keyIndex(c,t),list=activeKeys(c),track=keyFocus[tab]
 if(!by('EffectList').hidden)for(const f of plugins(c)){
  const key='fx.'+f.id+'.enabled'
  if(!c.keyframes?.[key])continue
  const state=q('[data-info="'+f.id+'"] + .feFxState')
  if(!state)continue
  const on=curves.value(c,key,t,+f.enabled)
  state.classList.toggle('feFxOff',!on)
  state.setAttribute('aria-label',on?'已启用':'已停用')
 }
 const picker=q('.feKeyColor input')
 if(picker&&document.activeElement!==picker&&plugin(c,'chromaKey'))picker.value=keyColor(plugin(curves.evaluate(c,t),'chromaKey'))
 const rail=by('KeyRail')
 if(rail){
  rail.firstElementChild.style.left=t*100+'%'
  for(const node of rail.querySelectorAll('i')){
   const k=list[+node.dataset.key]
   if(k){node.style.left=k.t*100+'%';node.classList.toggle('feCurrent',+node.dataset.key===at)}
  }
  text('KeyCount',(at<0?'–':at+1)+'/'+list.length)
  const usable=writable(c)&&selected.size===1&&!(track==='speed'&&plugin(c,'rife2x'))
  ctrl('delKey').disabled=!usable||at<0||!track&&list.length===1
  ctrl('addKey').disabled=!usable
  toggle('addKey',at>=0)
 }
 for(const b of by('Inspector').querySelectorAll('[data-animate]')){
  const k=b.dataset.animate,points=c.keyframes?.[k],active=!!points
  b.classList.toggle('feArmed',active)
  b.classList.toggle('feIsKey',!!points?.some(p=>Math.abs(p.t-t)<epsilon))
  b.classList.toggle('feEditingKey',track===k)
  b.setAttribute('aria-pressed',String(active))
  if(selected.size>1)b.disabled=true
  if(!active&&!(k in pose))continue
  const n=currentValue(c,k,t)
  if(k.endsWith('.enabled')){
   const row=b.closest('[data-installed]'),btn=row.querySelector('[data-fx=enable],[data-fx=bypass]')
   const action=n?'bypass':'enable'
   if(btn.dataset.fx!==action){
    btn.dataset.fx=action;btn.textContent=n?'停用':'启用'
    btn.setAttribute('aria-label',btn.textContent+' · '+effectName(btn.dataset.effect))
    for(const el of row.querySelectorAll('input,select'))el.disabled=!writable(c)||!n||selected.size>1
   }
   continue
  }
  const row=b.parentElement
  const mode=row.querySelector('[data-mask-mode]')
  if(mode){mode.value=String(Math.round(n));continue}
  if(editing&&row.contains(document.activeElement))continue
  const s=String(round(n,3))
  for(const input of row.querySelectorAll('input')){
   if(input===document.activeElement&&editing)continue
   if(input.value!==s)input.value=s
  }
 }
}
function keysAt(c,patch,explicit=false){
 const u=relative(c),i=c.keys.findIndex(k=>Math.abs(k.t-u)<epsilon),keys=c.keys.slice()
 if(!explicit&&keys.length===1)keys[0]={...keys[0],...patch}
 else if(i>=0)keys[i]={...keys[i],...patch}
 else{
  if(keys.length>=100)return null
  keys.push({...basePose(c,u),t:u,...patch});keys.sort((a,b)=>a.t-b.t)
 }
 return keys
}
function keyAction(dir){
 const c=chosen()
 if(!writable(c)||selected.size>1)return
 pause()
 const u=relative(c),k=keyIndex(c,u),track=keyFocus[tab],list=activeKeys(c)
 if(dir==='add'){
  if(isTrigger(track))return k<0?addBeat(track.split('.')[1]):undefined
  if(track)return animateParameter(c,track)
  if(k>=0)return toast('此处已有关键帧，直接调整参数即可')
  const keys=keysAt(c,{},true)
  if(!keys)return toast('每组最多 100 个关键帧')
  return setClip(c,{keys},'添加联动关键帧')
 }
 if(dir==='remove'){
  if(k<0)return
  const next=list.filter((_,i)=>i!==k)
  if(track){
   const keyframes={...c.keyframes}
   if(isTrigger(track))return addBeat(track.split('.')[1])
   if(next.length)keyframes[track]=next
   else delete keyframes[track]
   const patch=next.length?{}:staticValue(c,track,list[k].value)
   return setClip(c,{...patch,keyframes},'删除关键帧 · '+keyLabel(track))
  }
  if(next.length)return setClip(c,{keys:next},'移除联动关键帧')
  return
 }
 const key=dir===-1?list.filter(x=>x.t<u-epsilon).at(-1):list.find(x=>x.t>u+epsilon)
 if(key)seek(c.at+c.duration*key.t,true)
}
function draft(c,patch){
 if(!c||!patch)return
 previewClip={...c,...patch}
 // The playhead and timeline remain on the pre-edit ruler during a ramp drag.
 // The committed revision remaps both to the new duration in accept().
 previewClip.duration=patch.keyframes?.speed?c.duration:curves.duration(previewClip)
 redrawMedia()
}
function patchFor(c,k,n){return parameterPatch(c,{[k]:n})}
function trimOps(c,k,n,keepEnd){
 const field=c.reverse?(k==='a'?'z':'a'):k
 const ops=[{op:'set',id:c.id,[field]:n}]
 if(keepEnd&&k==='a'&&c.track!=='V1'){
  const at=Math.max(0,c.at+(c.reverse?c.z-n:n-c.a)/curves.mean(c))
  ops.push({op:'move',id:c.id,at})
 }
 return ops
}
function commitProp(k,n){
 const c=chosen()
 editing=false;previewClip=null
 if(!writable(c))return
 const [label,,min,hi]=fields[k]
 const single=k==='edgeIn'||k==='edgeOut'
 const max=k==='overlap'?Math.max(.05,maxOverlap(c)):single&&c[k]?.enabled!==false?Math.max(.05,maxEdge(c,k)):hi
 if((single||k==='overlap')&&n>max&&n<=max+.0005)n=max
 if(!Number.isFinite(n)||n<min||n>max){
  inspector();redrawMedia();return toast(label+'须在 '+min+' 至 '+max+' 之间')
 }
 if(single)return setClip(c,{[k]:{...c[k],duration:n}},'调整'+label,{revealCut:true})
 const patch=patchFor(c,k,n)
 if(!patch){inspector();redrawMedia();return toast('每个参数最多 100 个关键帧')}
 if(k==='at')return edit('调整起始位置',[{op:'move',id:c.id,at:n}],{jump:true})
 if(c.keyframes?.[k]){tab=propertyTab(k);keyFocus[tab]=k}
 return setClip(c,patch,'调整'+label)
}
function updateStrength(input,commit){
 const c=chosen(),id=input.closest('[data-installed]').dataset.installed,part=input.dataset.fxParam,value=input.valueAsNumber
 if(!writable(c)||!plugin(curves.evaluate(c,relative(c)),id)?.enabled||selected.size>1)return
 if(playing)pause()
 editing=!commit
 if(commit)previewClip=null
 const {min,max,unit=''}=paramSpec(id,part),label=effectLabel(id,part)
 if(!Number.isFinite(value)||value<min||value>max){
  if(commit){inspector();redrawMedia();toast(label+'须在 '+min+' 至 '+max+(unit?' '+unit:'')+' 之间')}
  return
 }
 const changes={['fx.'+id+'.'+part]:value}
 if(commit)return applyParameters(c,changes,'调整'+label)
 for(const sibling of input.parentElement.querySelectorAll('[data-strength]'))if(sibling!==input)sibling.value=value
 draft(c,parameterPatch(c,changes))
}
by('Inspector').oninput=e=>{
 if(e.target.hasAttribute('data-master-value'))return updateMaster(e.target,false)
 if(e.target.dataset.strength)return updateStrength(e.target,false)
 const k=e.target.dataset.slider||e.target.dataset.prop,c=chosen()
 if(!k||!writable(c)||!Number.isFinite(e.target.valueAsNumber))return
 if(playing)pause()
 editing=true
 const n=e.target.valueAsNumber
 if(e.target.dataset.slider)by('Prop-'+k).value=n
 else{const slider=q('[data-slider="'+k+'"]');if(slider)slider.value=n}
 if(k==='edgeIn'||k==='edgeOut'){
  if(n>=.05&&n<=(c[k]?.enabled===false?10:maxEdge(c,k)))draft(c,{[k]:{...c[k],duration:n}})
 }else if(!['a','z','at','overlap'].includes(k)&&n>=fields[k][2]&&n<=fields[k][3])draft(c,patchFor(c,k,n))
}
by('Inspector').onchange=e=>{
 if(e.target.id==='feReverse')return setClip(chosen(),{reverse:e.target.checked},'切换倒放')
 if(e.target.dataset.maskMode)return applyParameters(chosen(),{['fx.shapeMask.'+e.target.dataset.maskMode]:+e.target.value},'调整蒙版')
 if(e.target.id==='feMasterEnabled')return setMaster({...masterConfig(),enabled:e.target.checked})
 if(e.target.hasAttribute('data-master-value'))return updateMaster(e.target,true)
 if(e.target.id==='feKeyTrack'){keyFocus[tab]=e.target.value;inspector();return}
 if(e.target.dataset.strength)return updateStrength(e.target,true)
 const k=e.target.dataset.slider||e.target.dataset.prop,c=chosen()
 if(k)return commitProp(k,e.target.valueAsNumber)
 if(e.target.id==='feTransition'&&writable(c))return changeTransition(c,e.target.value)
 if(e.target.id==='feEdgeType'&&writable(c))return changeEdge(c,transitionTarget(c),e.target.value)
}
function changeTab(name,fold=false){
 const closing=fold&&openControls.has(name)
 if(closing)openControls.delete(name)
 else{openControls.add(name);tab=name}
 if(name==='motion'&&!closing&&visualTrack(chosen()?.track))transform=true
 if(!closing&&chosen()&&!['clip','added','masterLimiter'].includes(name)&&(cursor<chosen().at||cursor>=end(chosen())))seek(chosen().at,true)
 inspector();updateTools();redrawMedia()
 if(!closing)q('[data-control="'+name+'"]')?.scrollIntoView({block:'nearest'})
}
function split(c=chosen(),time=cursor){
 if(!writable(c))return toast('选择一个可编辑的片段')
 if(time-c.at<minimum-epsilon||end(c)-time<minimum-epsilon)return toast('请将播放头放在片段内，两侧至少保留 1/30 秒')
 if(time-c.at<usedIn(c)-epsilon||end(c)-time<usedOut(c)-epsilon)
  return toast('请将播放头移到转场范围之外再分割')
 return edit('分割'+lanes[c.track],[{op:'split',id:c.id,time}],{added:true,track:c.track})
}
function trimAt(k){
 const c=chosen()
 if(!writable(c))return
 const n=curves.sourceAt(c,relative(c))
 if(n<=c.a||n>=c.z)return toast('将播放头移入选中的片段后再修剪')
 if(((k==='a')!==!!c.reverse?c.z-n:n-c.a)/curves.mean(c)<trimMinimum(c)-epsilon)return toast('剩余片段过短，请先缩短转场或调整修剪位置')
 if(k==='a'&&c.track==='V1')cursor=c.at
 return edit(k==='a'?'修剪入点':'修剪出点',trimOps(c,k,n,true))
}
function moveMain(n){
 const c=chosen(),i=rows.V1.indexOf(c)
 if(i<0||!rows.V1[i+n])return
 return edit('调整主轨顺序',[{op:'move',id:c.id,index:i+n}],{jump:true})
}
function removeSelection(){
 if(!selected.size)return
 if([...selected].some(id=>!writable(clips.get(id))))return toast('请先解锁选中片段所在轨道')
 return edit('删除 '+selected.size+' 个片段',[...selected].map(id=>({op:'remove',id})))
}
function copyProps(c,range=false){
 const values={speed:c.speed,keys:c.keys,keyframes:c.keyframes||{},effects:plugins(c)}
 if(visualTrack(c.track))for(const side of ['edgeIn','edgeOut'])if(c[side])values[side]=c[side]
 for(const k of [...Object.keys(colors),...Object.keys(audioDefaults),...Object.keys(cropDefaults)])values[k]=c[k]
 if(range){values.a=c.a;values.z=c.z;values.reverse=!!c.reverse}
 return values
}
function pasteClip(c,t=cursor,track=c.track,move=false){
 if(!c||!canPlace(assets.get(c.asset),track))return toast('素材无法放入该轨道')
 if(locked(track))return toast('目标轨道已锁定')
 for(const f of plugins(c)){
  const reason=effectConstraint({...c,track},f.id)
  if(reason)return toast(reason)
 }
 const pos=track==='V1'?{index:insertion(t,move?c.id:'')}:{at:t}
 const ops=move?[{op:'remove',id:c.id}]:[]
 const values=copyProps(c,true)
 if(track.startsWith('A')){delete values.edgeIn;delete values.edgeOut}
 ops.push({op:'add',track,asset:c.asset,...values,...pos})
 return edit(move?'移动至 '+track:'复制片段',ops,{added:true,track,jump:true})
}
function pasteEffects(){
 if(!copied||!selected.size)return
 const ops=[]
 for(const id of selected){
  const c=clips.get(id)
  if(!writable(c))return toast('请先解锁选中片段所在轨道')
  for(const f of plugins(copied)){
   const reason=effectConstraint({...c,speed:copied.speed,keyframes:copied.keyframes},f.id)
   if(reason)return toast(reason)
  }
  const values=copyProps(copied)
  if(c.track.startsWith('A')){delete values.edgeIn;delete values.edgeOut}
  ops.push({op:'set',id,...values})
 }
 edit('粘贴效果至 '+ops.length+' 个片段',ops)
}


/* 序列仅渲染视口内的片段。V1 与 A1 共享片段 ID。 */
function extent(){return project?.seconds||30}
function maxSpan(){return project?.seconds?extent()*1.25:extent()}
function spanSize(n){return limit(n,Math.min(5*frame,extent()),maxSpan())}
function laneEnd(row){return row.length?end(row.at(-1)):0}
function visibleEnd(c){return end(c)}
function viewportX(t){return width*(t-start)/span}
function pointerTime(e,rect=by('View').getBoundingClientRect()){
 return limit(start+(e.clientX-rect.left)/rect.width*span,0,Math.max(span,extent()))
}
function drawLabels(){
 const visible=tracks.filter(t=>!/^V[3-5]$/.test(t)||rows[t].length||project.locked.includes(t)||project.muted.includes(t))
 root.style.setProperty('--fe-overlays',visible.length-4)
 for(const lane of all('.feLane'))lane.hidden=!visible.includes(lane.dataset.lane)
 by('Labels').innerHTML='<time id="feClock">'+stamp(cursor)+'</time>'+visible.map(t=>{
  const off=project.muted.includes(t),lock=project.locked.includes(t)
  const video=visualTrack(t)
  const action=video?(overlayTrack(t)?(off?'开启':'关闭')+'叠加画面及声音':(off?'显示':'隐藏')+'主轨画面')
   :(off?'恢复声音':'设为静音')
  return '<div data-label="'+t+'"><span>'+t+'</span>'+lanes[t]+gap+
   btn('lock'+t,(lock?'解锁 ':'锁定 ')+t,lock?'lock':'unlock','','feLock '+(lock?'feOn':''))+
   btn('mute'+t,t+' · '+action+'（影响成片）',video?off?'blind':'eye':off?'mute':'volume','','feMute '+(off?'feOn':''))+'</div>'
 }).join('')
}
function trackToggle(t,k){
 const value=!(k==='lock'?project.locked:project.muted).includes(t)
 return edit(t+(k==='lock'?(value?' 锁定':' 解锁'):(value?' 关闭':' 开启')),[{op:'track',track:t,[k]:value}])
}
let scaleGrid=null
function drawScale(){
 scaleGrid=timelineFrames.grid(start,start+span,width)
 by('Scale').innerHTML=timelineFrames.html(scaleGrid)
 preview.paint()
 by('Head').classList.toggle('feFrameStep',scaleGrid.frames)
}
function playheadTime(t){
 if(!scaleGrid?.frames||t>=project.seconds-epsilon)return t
 return timelineFrames.floor(t)
}
function drawClipWave(node){
 const c=clips.get(node.closest('[data-clip]').dataset.clip)
 const l=Math.max(start,c.at),r=Math.min(start+span,visibleEnd(c))
 const map=c.keyframes?.speed?x=>curves.sourceAt(c,relative(c,l+(r-l)*x)):null
 drawPeaks(node,peaks.get(node.dataset.peaks),+node.dataset.a,+node.dataset.z,'#9ce6c699',map)
}
function hasEnvelope(c){
 return c.keyframes?.gain||c.keyframes?.fadeIn||c.keyframes?.fadeOut
}
function curvedEnvelope(c,l,r){
 // Sample on the visible canvas only, always including exact gain key positions.
 const count=limit(Math.ceil((r-l)*width/span/4),8,512),xs=[]
 for(let i=0;i<=count;i++)xs.push(i/count)
 for(const k of c.keyframes.gain||[]){
  const x=(c.at+k.t*c.duration-l)/(r-l)
  if(x>0&&x<1)xs.push(x)
 }
 const path=xs.sort((a,b)=>a-b).map((x,i)=>{
  const t=l+x*(r-l),u=relative(c,t),gain=curves.value(c,'gain',u,c.gain)
  const a=curves.value(c,'fadeIn',u,c.fadeIn),z=curves.value(c,'fadeOut',u,c.fadeOut)
  const fade=(a?limit((t-c.at)/a,0,1):1)*(z?limit((visibleEnd(c)-t)/z,0,1):1)
  const db=limit(gain+20*Math.log10(fade),-60,12)
  return (i?'L':'M')+round(100*x,2)+' '+round(18+(12-db)*75/72,2)
 }).join('')
 return '<svg viewBox="0 0 100 100" preserveAspectRatio="none" class="feCurve"><path d="'+path+'" vector-effect="non-scaling-stroke"/>'+
  '<path d="'+path+'" class="feLevelHit" data-envelope="gain" vector-effect="non-scaling-stroke"/></svg>'
}
function envelope(c,l,r){
 if(hasEnvelope(c))return curvedEnvelope(c,l,r)
 const total=visibleEnd(c)-c.at
 const db=limit((12-c.gain)/72,0,1),y=round(18+db*75,2)
 const f=(c.fadeIn+c.fadeOut)>0?Math.min(1,total/(c.fadeIn+c.fadeOut)):1
 const x1=(c.at+c.fadeIn*f-l)/(r-l)*100,x2=(visibleEnd(c)-c.fadeOut*f-l)/(r-l)*100
 const startX=(c.at-l)/(r-l)*100,endX=(visibleEnd(c)-l)/(r-l)*100
 const path='M'+startX+' 100L'+x1+' '+y+'H'+x2+'L'+endX+' 100'
 const handle=(x,prop,title)=>x<0||x>100?'':'<i class="feFade" data-envelope="'+prop+'" style="left:clamp(9px,'+x+'%,calc(100% - 9px));top:'+y+'%" title="'+title+'"></i>'
 return '<svg viewBox="0 0 100 100" preserveAspectRatio="none" class="feCurve"><path d="'+path+'" vector-effect="non-scaling-stroke"/></svg>'+
  '<i class="feGain" data-envelope="gain" title="拖动调整增益" style="top:'+y+'%"></i>'+handle(x1,'fadeIn','拖动淡入')+handle(x2,'fadeOut','拖动淡出')
}
function timelineKeys(c,track,l,r){
 const marks=new Map(),audio=track.startsWith('A')
 function add(name,points){
  for(const k of points){
   const at=c.at+k.t*c.duration
   if(at<l-epsilon||at>r+epsilon)continue
   const x=Math.round((at-l)*width/span)
   if(!marks.has(x))marks.set(x,{u:k.t,names:[]})
   marks.get(x).names.push(name)
  }
 }
 if(!audio&&c.keys.length>1)add('',c.keys)
 for(const [k,list] of Object.entries(c.keyframes||{})){
   const onAudio=k in audioDefaults||k.startsWith('fx.')&&effectSpec(k.split('.')[1])?.audioOnly
   if(audio?onAudio||k==='speed'&&track!=='A1':!onAudio||overlayTrack(track))add(k,list)
 }
 let html=''
 for(const [x,{u,names}] of marks){
  html+='<i class="feDiamond '+keyShape(names)+'" data-key-time="'+u+'" data-channels="'+attr(names.join(','))+'" style="left:clamp(8px,'+x+'px,calc(100% - 8px))" title="'+attr(names.map(keyLabel).join('、'))+' · '+stamp(c.at+c.duration*u)+'"></i>'
 }
 return html
}
function shotHtml(c,t,l,r,allowThumb){
 const a=assets.get(c.asset),w=Math.max(1,(r-l)*width/span),x=viewportX(l)
 const isAudio=t.startsWith('A'),name=clipName(c)
 const ai=!isAudio&&plugin(c,'rife2x')
 const privateNames=!isAudio&&plugin(c,'nameMask')?.enabled
 const missing=isAudio&&!a?.hasAudio
 const cls='feShot'+(selected.has(c.id)?' feSelected':'')+(a?.offline?' feOffline':missing?' feSilent':'')+(ai?(ai.enabled?' feAiOn':' feAiOff'):'')
 const title=(a?.offline?'素材缺失 · '+a.offline+' · ':'')+name+'　'+timelineFrames.stamp(c.at)+' – '+timelineFrames.stamp(visibleEnd(c))+(c.keyframes?.speed?'　变速':c.speed!==1?'　'+c.speed+'×':'')+
  (ai?'　AI 补帧 · '+(ai.enabled?'已启用':'已停用'):'')+(privateNames?'　逐段遮名':'')+
  (missing?'　无原声':isAudio?(hasEnvelope(c)?'　音量曲线':'　'+round(c.gain,2)+' dB'):'')
 let content=''
 if(w>28){
  const pic=allowThumb&&!a?.offline&&!isAudio&&w>105&&thumb(a,c.a)
  const effects=plugins(c).some(f=>(f.enabled||c.keyframes?.['fx.'+f.id+'.enabled'])&&
   !['rife2x','nameMask'].includes(f.id)&&(overlayTrack(t)||!!effectSpec(f.id)?.audioOnly===isAudio))||
   !isAudio&&(c.keys.length>1||Object.keys(colors).some(k=>c[k]!==colors[k])||Object.keys(pose).some(k=>c.keys[0][k]!==pose[k])||
    Object.keys(cropDefaults).some(k=>c[k])||Object.keys(c.keyframes||{}).some(k=>!k.startsWith('fx.')&&!(k in audioDefaults)))
  if(pic)content+='<img src="'+pic+'" loading="lazy" draggable="false" alt="">'
  if(isAudio&&!missing&&!a?.offline){
   if(a.music||a.kind==='audio'){
    requestPeaks(a)
    content+='<canvas data-peaks="'+attr(a.id)+'" data-a="'+curves.sourceAt(c,relative(c,l))+'" data-z="'+curves.sourceAt(c,relative(c,r))+'"></canvas>'
   }
   content+=envelope(c,l,r)
  }
  content+='<span>'+(privateNames?'<em class="fePrivateMark">遮名</em> ':'')+(ai?'<em class="feAiMark">'+(w<66?'AI':ai.enabled?'AI 60':'AI 停用')+'</em> ':'')+
   (effects?'<em>fx</em> ':'')+(c.keyframes?.speed?'<em>变速</em> ':c.speed!==1?'<em>'+c.speed+'×</em> ':'')+
   (isAudio?(missing?'无原声':(t==='A1'?'原声':esc(name))+'　'+(hasEnvelope(c)?'音量曲线':round(c.gain,1)+' dB')):esc(name))+'</span>'
  if(a?.offline)content='<span><b>'+(w<71?'!':'素材缺失')+'</b>　'+esc(name)+'</span>'
  if(!missing)content+=timelineKeys(c,t,l,r)
 }
 if(w>11){
  if(l<=c.at+epsilon)content+='<i class="feHandle feL" data-edge="a" title="拖动修剪入点"></i>'
  if(r>=visibleEnd(c)-epsilon)content+='<i class="feHandle feR" data-edge="z" title="拖动修剪出点"></i>'
 }
 if(!isAudio)for(const side of ['edgeIn','edgeOut']){
  const d=usedEdge(c,side)
  if(!d)continue
  const name=transitions[c[side].kind],a=side==='edgeIn'?c.at:end(c)-d
  const title=transitionPlaces[side]+' · '+name+'　'+round(d,3)+' 秒 · 拖动调整时长'
  content+='<div class="feEdgeBlock" data-fx-edge="'+side+'" title="'+title+'" style="left:'+((a-l)*width/span-1)+'px;width:'+
   Math.max(3,d*width/span)+'px"><b>'+name+'</b></div>'
 }
 return '<div class="'+cls+'" data-clip="'+attr(c.id)+'" title="'+attr(title)+'" style="left:'+x+'px;width:'+w+'px">'+content+'</div>'
}
function transitionHtml(c,l=start,r=start+span){
 const left=Math.max(l,cutLeft(c)),right=Math.min(r,cutRight(c))
 if(right-left<epsilon)return ''
 const center=centered(c.transition),w=Math.max(2,(right-left)*width/span)
 const title=transitions[c.transition]+'　'+round(c.overlap,3)+' 秒 · '+(center?'拖动任一侧调整总时长，剪点固定':'向左拖长，向右缩短')
 return '<div data-cut="'+attr(c.id)+'" class="feOverlap'+(center?' feCentered':'')+'" style="left:'+viewportX(left)+'px;width:'+w+'px;--fe-cut:'+
  ((c.at-left)*width/span)+'px" title="'+title+'"><span>'+transitions[c.transition]+'</span></div>'
}
function drawLanes(){
 let budget=warming?1:20
 for(const lane of all('.feLane')){
  const t=lane.dataset.lane,row=rows[t]
  lane.classList.toggle('feMuted',project.muted.includes(t))
  lane.classList.toggle('feLocked',locked(t))
  let shots='',cuts=''
  for(let i=Math.max(0,atIndex(row,start)-1);i<row.length;i++){
   const c=row[i]
   // A centered transition may enter the viewport before its incoming clip.
   if(t==='V1'&&c.overlap>0)cuts+=transitionHtml(c)
   if(c.at>start+span)break
   const l=Math.max(start,c.at),r=Math.min(start+span,visibleEnd(c))
   if(r-l<epsilon)continue
   const allow=budget>0&&visualTrack(t)&&assets.get(c.asset)?.job&&(r-l)*width/span>105
   if(allow)budget--
   shots+=shotHtml(c,t,l,r,allow)
  }
  if(!shots&&t==='V1'&&!project.seconds)shots='<div class="feDropHint">将素材拖到 V1 开始精剪</div>'
  lane.innerHTML=shots+cuts
 }
 for(const canvas of all('[data-peaks]'))drawClipWave(canvas)
}
by('View').addEventListener('error',e=>{if(e.target.tagName==='IMG')e.target.hidden=true},true)
function repaintSelection(){
 for(const el of all('[data-clip]'))el.classList.toggle('feSelected',selected.has(el.dataset.clip))
}
let viewportFrame=0
function setViewport(left,length,defer=false){
 const size=spanSize(length)
 const next=limit(left,0,Math.max(0,extent()-size))
 if(defer&&next===start&&size===span)return
 start=next;span=size
 // Accumulate high-rate wheel and drag input, then rebuild visible clips
 // once per frame. Navigating alone never seeks or re-filters paused decks.
 if(defer){
  if(!viewportFrame)viewportFrame=requestAnimationFrame(()=>{
   viewportFrame=0
   if(enabled()&&project){paintViewport();positionTimelineHead()}
  })
  return
 }
 if(viewportFrame){cancelAnimationFrame(viewportFrame);viewportFrame=0}
 paintViewport();renderCursor()
}
function paintViewport(){
 width=Math.max(1,by('View').clientWidth)
 drawScale();drawLanes()
 const window=by('Navigator').firstElementChild
 window.style.left=start/extent()*100+'%'
 window.style.width=Math.min(1,span/extent())*100+'%'
 by('Tail').style.left=viewportX(project.seconds)+'px'
 text('Span',timelineFrames.stamp(start)+' – '+timelineFrames.stamp(Math.min(start+span,extent())));text('End',stamp(project.seconds))
}
function followHead(center){
 if(cursor>=start-.000001&&cursor<=start+span+.000001)return
 setViewport(cursor-span*(center?.5:rateDir<0?.85:.15),span)
}
function zoomBy(n,center,defer=false){
 const point=center??limit(cursor,start,start+span)
 const size=spanSize(span*n)
 const ratio=(point<start||point>start+span) ? .5 : (point-start)/span
 setViewport(point-ratio*size,size,defer)
}
function fitShot(){
 const c=chosen()
 if(c)setViewport(c.at-c.duration*.05,Math.min(c.duration*1.1,Math.max(0,project.seconds-c.at)*1.1))
}
function snapPoint(t,skip,ev,d=0){
 let delta=Infinity
 if(snap&&!ev.shiftKey){
  const threshold=span*8/width
  function consider(b){
   for(const v of [b-t,b-t-d])if(Math.abs(v)<Math.abs(delta)&&Math.abs(v)<=threshold)delta=v
  }
  consider(0);consider(cursor);consider(project.seconds)
  for(const c of clips.values())if(c.id!==skip){consider(c.at);consider(end(c))}
 }
 return Number.isFinite(delta)?t+delta:t
}
function scrollTimeline(e){
 if(!project)return
 e.preventDefault()
 if(drag||busy||!span)return
 const {mode,value}=timelineWheel(e,width)
 if(mode==='pan')setViewport(start+value*span,span,true)
 else if(value!==1){
  let pivot=cursor
  if(mode==='pointer'){
   if(e.currentTarget===by('Navigator')){
    const r=by('Navigator').getBoundingClientRect()
    pivot=limit((e.clientX-r.left)/r.width,0,1)*extent()
   }else pivot=pointerTime(e)
  }
  zoomBy(value,pivot,true)
 }
}
for(const area of [by('View'),by('Navigator')]){
 area.addEventListener('wheel',scrollTimeline,{passive:false})
 area.addEventListener('auxclick',e=>{if(e.button===1)e.preventDefault()})
}
function showTip(e,content){
 const tip=by('Tip')
 tip.hidden=false;tip.textContent=content
 tip.style.left=limit(e.clientX+12,6,innerWidth-tip.offsetWidth-8)+'px'
 tip.style.top=limit(e.clientY-35,6,innerHeight-tip.offsetHeight-8)+'px'
}
function guide(t){
 by('TargetLine').hidden=false
 by('TargetLine').style.left=limit(viewportX(t),0,width-1)+'px'
}
function ghost(t,d,track,label){
 const lane=q('[data-lane="'+track+'"]'),g=by('Ghost')
 if(!lane)return
 g.hidden=false
 const l=limit(viewportX(t),0,width-1),r=limit(viewportX(t+d),l+1,width)
 Object.assign(g.style,{top:lane.offsetTop+'px',height:lane.clientHeight+'px',width:(r-l)+'px',left:l+'px'})
 g.textContent=label
}
function begin(e,move,done,cancel,immediate=false){
 if(drag||e.button!==0&&e.button!==1)return
 e.preventDefault()
 const id=e.pointerId,x=e.clientX,y=e.clientY
 root.setPointerCapture(id)
 drag={id,x,y,move,done,cancel,moved:false,immediate}
 if(immediate)move(e,0,0)
}
function dragMove(e){
 if(!drag||drag.id!==e.pointerId)return
 const dx=e.clientX-drag.x,dy=e.clientY-drag.y
 if(!drag.immediate&&!drag.moved&&Math.abs(dx)+Math.abs(dy)<4)return
 drag.moved=true;drag.move(e,dx,dy)
}
function dragEnd(e,cancel=false){
 if(!drag||e&&e.pointerId!==drag.id)return
 if(e&&!cancel&&drag.sampleRelease)dragMove(e)
 const d=drag;drag=null
 if(root.hasPointerCapture(d.id))root.releasePointerCapture(d.id)
 by('TargetLine').hidden=by('Ghost').hidden=by('Tip').hidden=true
 for(const el of all('.feDropping'))el.classList.remove('feDropping')
 previewClip=null
 if(cancel){d.cancel?.();if(project&&enabled()){inspector();redrawMedia()}}
 else d.done?.(e,d.moved)
 if(enabled()&&project&&!busy)redrawMedia()
}
root.addEventListener('pointermove',dragMove)
root.addEventListener('pointerup',e=>dragEnd(e))
root.addEventListener('pointercancel',e=>dragEnd(e,true))
root.addEventListener('lostpointercapture',e=>dragEnd(e,true))
window.addEventListener('blur',()=>{if(drag)dragEnd(null,true)})
function laneUnder(e){
 return document.elementFromPoint(e.clientX,e.clientY)?.closest('[data-lane]')?.dataset.lane
}
// Keep transition drops inside the editor, on the same pointer path as asset drags.
function transitionDrop(e,kind){
 const target=document.elementFromPoint(e.clientX,e.clientY)
 const lane=target?.closest('[data-lane]'),shot=target?.closest('[data-clip]')
 const c=clips.get(shot?.dataset.clip||target?.closest('[data-cut]')?.dataset.cut)
 if(!c||!visualTrack(lane?.dataset.lane))return {reason:'拖到画面片段的左侧或右侧'}
 const side=shot?(pointerTime(e)<c.at+c.duration/2?'edgeIn':'edgeOut'):'join'
 const reason=locked(c.track)?'轨道已锁定':transitionReason(c,side,kind)
 return {c,side,reason}
}
by('EffectList').onpointerdown=e=>{
 const label=e.target.closest('[data-drag-transition]'),kind=label?.dataset.dragTransition
 if(e.button!==0||!kind||busy||drag||!project||conflict)return
 pause()
 begin(e,ev=>{
  const {c,side,reason}=transitionDrop(ev,kind)
  by('Ghost').hidden=by('TargetLine').hidden=true
  if(reason)return showTip(ev,reason)
  if(side==='join')guide(cutCenter(c))
  else{
   const d=limit(centeredDurations[kind]??c[side]?.duration??.5,.05,maxEdge(c,side))
   ghost(side==='edgeIn'?c.at:end(c)-d,d,c.track,transitionPlaces[side])
  }
  showTip(ev,transitionPlaces[side]+' · '+transitions[kind])
 },(ev,moved)=>{
  if(!moved)return q('[data-drag-transition="'+kind+'"]')?.click()
  const {c,side,reason}=transitionDrop(ev,kind)
  if(reason||busy||conflict)return toast(reason||'请稍候再试')
  select(c);selectPlace(c,side);changeEffect(kind,'transition')
 })
 if(drag)drag.sampleRelease=true
}
function dropPosition(e,a,c,offset=0,copy=false){
 const track=laneUnder(e),t=pointerTime(e)
 for(const lane of all('.feDropping'))lane.classList.remove('feDropping')
 by('Ghost').hidden=by('TargetLine').hidden=true
 if(!track||!canPlace(a,track)||locked(track)){
  showTip(e,track==='A1'?'A1 随主轨联动':track&&locked(track)?'轨道已锁定':'拖入兼容的轨道')
  return
 }
 q('[data-lane="'+track+'"]').classList.add('feDropping')
 if(track==='V1'){
  const skip=c&&!copy?c.id:''
  const index=insertion(t,skip),list=rows.V1.filter(x=>x.id!==skip)
  guide(list[index]?.at??laneEnd(rows.V1))
  showTip(e,'V1 · 插入到第 '+(index+1)+' 位')
  return {track,index,t}
 }
 const d=c?.duration??(source?.id===a.id?source.z-source.a:a.z-a.a)
 const at=round(limit(snapPoint(t-offset,copy?'':c?.id,e,d),0,Math.max(span,extent())))
 guide(at);ghost(at,d,track,a.name)
 showTip(e,track+' · '+stamp(at))
 return {track,t:at}
}
function dragAsset(e,a,fromSource){
 if(!a||!project||busy)return
 let pos
 begin(e,ev=>{pos=dropPosition(ev,a)},(ev,moved)=>{
  if(moved){
   if(pos)addAsset(a,pos.track,pos.t,source?.id===a.id?source:null)
  }else if(fromSource&&!srcVideo.hidden)sourcePlay()
  else if(!fromSource){
   const double=lastAsset.id===a.id&&performance.now()-lastAsset.time<340
   chooseAsset(a)
   if(double){insertSource();lastAsset={}}
   else lastAsset={id:a.id,time:performance.now()}
  }else if(fromSource&&a.kind==='audio')sourcePlay()
 })
}
let lastAsset={}
function dragClip(e,c,t){
 const offset=pointerTime(e)-c.at
 const duplicate=e.altKey
 let pos
 begin(e,ev=>{
  if(!writable(c))return
  const lane=laneUnder(ev)
  if(lane==='A1'&&t==='A1'){
   const at=pointerTime(ev),index=insertion(at,duplicate?'':c.id)
   pos={track:'V1',index,t:at}
   const list=rows.V1.filter(x=>duplicate||x.id!==c.id)
   guide(list[index]?.at??laneEnd(rows.V1))
   showTip(ev,'V1 · 第 '+(index+1)+' 位');return
  }
  pos=dropPosition(ev,assets.get(c.asset),c,offset,duplicate)
 },(ev,moved)=>{
  if(!moved){
   if(!e.shiftKey&&!e.ctrlKey)seek(limit(playheadTime(pointerTime(ev)),c.at,end(c)))
   if(ev.timeStamp-lastShot.time<350&&lastShot.id===c.id){matchFrame();lastShot={}}
   else lastShot={time:ev.timeStamp,id:c.id}
   return
  }
  if(!pos||!writable(c))return
  if(duplicate||pos.track!==c.track)return pasteClip(c,pos.t,pos.track,!duplicate&&!pos.track.startsWith('A')===!c.track.startsWith('A'))
  const op=c.track==='V1'?{index:pos.index}:{at:pos.t}
  if(op.index===rows.V1.indexOf(c)||Math.abs(op.at-c.at)<epsilon)return
  return edit('移动片段',[{op:'move',id:c.id,...op}],{jump:true})
 })
}
let lastShot={}
function dragTrim(e,c,k,t){
 const a=assets.get(c.asset),pos=k==='a'?c.at:visibleEnd(c),oldCursor=cursor,min=trimMinimum(c)
 let value=c[k]
 begin(e,(ev,dx)=>{
  const candidate=snapPoint(pos+dx*span/width,c.id,ev)
  const speed=curves.mean(c),start=c.reverse?a.duration-c.z:c.a,stop=c.reverse?a.duration-c.a:c.z
  const lo=k==='a'?Math.max(0,c.track==='V1'?0:start-c.at*speed):start+min*speed
  const hi=k==='a'?stop-min*speed:a.duration
  const raw=limit(start+(candidate-c.at)*speed,lo,hi)
  value=c.reverse?a.duration-raw:raw
  const bound=c.at+(raw-start)/speed
  const l=k==='a'?bound:c.at,r=k==='a'?end(c):bound
  guide(bound);ghost(l,r-l,t,'时长 '+timelineFrames.stamp(r-l));showTip(ev,(k==='a'?'源入 ':'源出 ')+timelineFrames.stamp(value)+'　'+timelineFrames.stamp(r-l))
  cursor=limit(k==='a'?bound:bound-frame,0,project.seconds);renderCursor()
 },(ev,moved)=>{
  if(!moved){seek(pos);return}
  if(k==='a'&&c.track==='V1')cursor=c.at
  edit(k==='a'?'拖动修剪入点':'拖动修剪出点',trimOps(c,k,value,true))
 },()=>seek(oldCursor))
}
function dragVolume(e,c,k,t){
 const h=q('[data-lane="'+t+'"]').clientHeight
 const initial=currentValue(c,k,relative(c))
 let n=initial
 begin(e,(ev,dx,dy)=>{
  if(k==='gain')n=round(limit(initial-dy/(h*.75)*72,-60,12),1)
  else n=round(limit(initial+dx*span/width*(k==='fadeIn'?1:-1),0,Math.min(7200,visibleEnd(c)-c.at)),3)
  const label=fields[k][0]+' '+n+' '+fields[k][1]
  showTip(ev,label);ghost(c.at,c.duration,t,label)
  if(k!=='gain')guide(k==='fadeIn'?c.at+n:visibleEnd(c)-n)
  if(by('Prop-'+k))by('Prop-'+k).value=n
 },(_,moved)=>{if(moved)commitProp(k,n);else seek(playheadTime(pointerTime(e)))})
}
function dragEdge(e,c,side,block){
 selectPlace(c,side)
 const entry=c[side],head=side==='edgeIn',at=head?c.at:end(c),direction=head?1:-1
 const midpoint=at+direction*entry.duration/2
 if(!writable(c)||selected.size!==1)return seek(midpoint)
 const scale=width/span,max=Math.max(.05,maxEdge(c,side)),base=Math.max(c.at,start)
 const number=by('Prop-'+side),slider=q('[data-slider="'+side+'"]')
 let duration=entry.duration
 begin(e,(ev,dx)=>{
  duration=limit(round(entry.duration+direction*dx/scale),.05,max)
  block.classList.add('feStretch')
  block.style.left=((head?at:at-duration)-base)*scale-1+'px'
  block.style.width=Math.max(3,duration*scale)+'px'
  if(number)number.value=round(duration)
  if(slider)slider.value=duration
  guide(at+direction*duration)
  showTip(ev,transitionPlaces[side]+' · '+transitions[entry.kind]+'　'+duration.toFixed(3)+' 秒')
  draft(c,{[side]:{...entry,duration}})
 },(_,moved)=>{
  if(!moved)return seek(midpoint)
  if(Math.abs(duration-entry.duration)<epsilon){drawLanes();inspector();return}
  commitProp(side,duration)
 },drawLanes)
 if(drag)drag.sampleRelease=true
}
function dragTransition(e,c,block){
 changeTab('clip')
 const maximum=Math.max(.05,maxOverlap(c)),center=centered(c.transition),anchor=center?c.at:cutRight(c),scale=width/span
 const number=by('Prop-overlap'),slider=q('[data-slider="overlap"]'),tip=by('Tip')
 const rect=block.parentElement.getBoundingClientRect()
 const side=center&&e.clientX>rect.left+viewportX(anchor)?1:-1
 const otherEnd=Math.max(...tracks.filter(t=>t!=='V1'&&t!=='A1').map(t=>laneEnd(rows[t])))
 let overlap=c.overlap,items
 // Only the incoming shot and the following linked clips ripple. Buffer the
 // exposed edge once, then update positions without rebuilding the tracks.
 function prepare(){
  block.classList.add('feStretch')
  tip.hidden=false;tip.classList.add('feCutTip')
  tip.style.top=Math.max(4,rect.top-32)+'px'
  items=[]
  if(center)return
  const right=start+span,extra=maximum-c.overlap
  for(const track of ['V1','A1']){
   const lane=q('[data-lane="'+track+'"]')
   let html=''
   for(let i=atIndex(rows.V1,right-epsilon)+1;i<rows.V1.length;i++){
    const x=rows.V1[i]
    if(cutLeft(x)>right+extra)break
    if(x.at<right-epsilon)continue
    if(x.at<=right+extra)html+=shotHtml(x,track,x.at,end(x),false)
    if(track==='V1'&&x.overlap&&cutLeft(x)>=right-epsilon)html+=transitionHtml(x,cutLeft(x),cutRight(x))
   }
   if(html)lane.insertAdjacentHTML('beforeend',html)
  }
  const first=rows.V1.indexOf(c)
  for(const el of all('[data-lane="V1"] [data-clip],[data-lane="A1"] [data-clip],[data-cut]')){
   const x=clips.get(el.dataset.clip||el.dataset.cut)
   if(!x||x.at<c.at||x.at===c.at&&rows.V1.indexOf(x)<first)continue
   items.push({el,left:el.dataset.cut?cutLeft(x):x.at,right:el.dataset.cut?cutRight(x):end(x),mid:el.dataset.cut&&centered(x.transition)?x.at:null})
  }
 }
 function reset(){
  tip.classList.remove('feCutTip');block.classList.remove('feStretch')
  by('Tail').style.left=viewportX(project.seconds)+'px'
  if(items)drawLanes()
 }
 begin(e,(ev,dx)=>{
  if(!items)prepare()
  overlap=limit(round(c.overlap+side*dx/scale*(center?2:1)),.05,maximum)
  const shift=center?0:c.overlap-overlap,edge=center?anchor+side*overlap/2:anchor-overlap
  if(center){
   const a=limit(viewportX(anchor-overlap/2),0,width),b=limit(viewportX(anchor+overlap/2),0,width)
   block.hidden=b<=a
   block.style.left=a+'px';block.style.width=Math.max(2,b-a)+'px'
   block.style.setProperty('--fe-cut',viewportX(anchor)-a+'px')
  }
  for(const {el,left,right,mid} of items){
   const a=limit(viewportX(left+shift),0,width)
   const b=limit(viewportX(el===block?anchor:right+shift),0,width)
   el.hidden=b<=a
   el.style.left=a+'px';el.style.width=Math.max(el.dataset.cut?2:1,b-a)+'px'
   if(mid!=null)el.style.setProperty('--fe-cut',viewportX(mid+shift)-a+'px')
  }
  by('Tail').style.left=viewportX(Math.max(otherEnd,laneEnd(rows.V1)+shift))+'px'
  guide(edge)
  tip.textContent=transitions[c.transition]+'　'+overlap.toFixed(3)+' 秒'
  tip.style.left=limit(rect.left+viewportX(edge)-tip.offsetWidth/2,6,innerWidth-tip.offsetWidth-6)+'px'
  if(number)number.value=round(overlap,6)
  if(slider)slider.value=overlap
 },(_,moved)=>{
  if(!moved)return seek(cutCenter(c))
  if(Math.abs(overlap-c.overlap)<epsilon){reset();inspector();return}
  tip.classList.remove('feCutTip');block.classList.remove('feStretch')
  commitProp('overlap',overlap)
 },reset)
 if(drag)drag.sampleRelease=true
}
by('View').onpointerdown=e=>{
 if(!project||busy||e.button>1||drag)return
 pause();focusPanel('program')
 const t=e.target.closest('[data-lane]')?.dataset.lane
 const k=e.target.dataset,el=e.target.closest('[data-clip]'),c=clips.get(el?.dataset.clip||k.cut)
 if(e.button===1||e.altKey&&!c){
  const old=start,duration=span,scale=duration/width
  root.classList.add('fePanning')
  const finish=()=>root.classList.remove('fePanning')
  begin(e,(_,dx)=>setViewport(old-dx*scale,duration,true),finish,()=>{
   finish();setViewport(old,duration,true)
  })
  drag.sampleRelease=true
  return
 }
 if(!c){
  const rect=by('View').getBoundingClientRect()
  begin(e,ev=>{seek(Math.max(start,playheadTime(pointerTime(ev,rect))));showTip(ev,stamp(cursor))},null,null,true);return
 }
 if(k.cut||k.fxEdge)selectedPlaces.set(c.id,k.fxEdge||'join')
 select(c,t,e.shiftKey||e.ctrlKey)
 if(!selected.has(c.id))return
 if(razor){seek(playheadTime(pointerTime(e)));split(c);return}
 if(k.keyTime!=null){
  const names=k.channels.split(','),name=names.includes(keyFocus[tab])?keyFocus[tab]:names[0]
  const group=name?propertyTab(name):'motion'
  keyFocus[group]=name
  changeTab(group);seek(c.at+c.duration*(+k.keyTime),true);return
 }
 if(k.fxEdge)return dragEdge(e,c,k.fxEdge,e.target)
 if(k.cut)return writable(c)&&selected.size===1?dragTransition(e,c,e.target):seek(cutCenter(c))
 if(k.edge&&writable(c))return dragTrim(e,c,k.edge,t)
 if(k.envelope&&writable(c)){
  if(hasEnvelope(c)){changeTab('sound');seek(playheadTime(pointerTime(e)))}
  return dragVolume(e,c,k.envelope,t)
 }
 dragClip(e,c,t)
}
by('Navigator').onpointerdown=e=>{
 if(!project||busy||e.button>1||drag)return
 const rect=by('Navigator').getBoundingClientRect(),l=start,d=Math.min(span,extent())
 const handle=by('Navigator').firstElementChild
 if(e.button===1){
  pause()
  begin(e,(_,dx)=>setViewport(l-dx*d/rect.width,d,true),null,()=>setViewport(l,d,true))
  drag.sampleRelease=true
  return
 }
 if(!handle.contains(e.target))return setViewport((e.clientX-rect.left)/rect.width*extent()-span/2,span)
 begin(e,(_,dx)=>{
  const dt=dx/rect.width*extent()
  if(e.target===handle.firstElementChild){const left=limit(l+dt,0,l+d-5*frame);setViewport(left,l+d-left,true)}
  else if(e.target===handle.lastElementChild)setViewport(l,Math.min(d+dt,extent()-l),true)
  else setViewport(l+dt,d,true)
 })
 if(drag)drag.sampleRelease=true
}


/* 直接操控、版本历史和键盘焦点。 */
by('Library').onpointerdown=e=>{
 const a=assets.get(e.target.closest('[data-asset]')?.dataset.asset)
 if(a&&e.button===0)dragAsset(e,a,false)
}
by('SourceScreen').onpointerdown=e=>{if(e.button===0)dragAsset(e,assets.get(source?.id),true)}
by('Inspector').onpointerdown=e=>{
 if(!project||!e.target.closest('#feKeyRail'))return
 const c=chosen(),rail=by('KeyRail'),rect=rail.getBoundingClientRect()
 if(!writable(c))return
 const i=e.target.dataset.key
 if(i==null){begin(e,ev=>seek(c.at+c.duration*limit((ev.clientX-rect.left)/rect.width,0,1),true),null,null,true);return}
 const list=activeKeys(c),track=keyFocus[tab]
 if(!list[+i]||selected.size>1||track==='speed'&&plugin(c,'rife2x'))return
 const n=+i,item=list[n],before=cursor
 let patch
 seek(c.at+c.duration*item.t,true)
 begin(e,(ev,dx)=>{
  const t=limit(item.t+dx/rect.width,n?Math.min(item.t,list[n-1].t+epsilon):0,n===list.length-1?1:Math.max(item.t,list[n+1].t-epsilon))
  const keys=list.slice();keys[n]={...item,t}
  patch=track?{keyframes:{...c.keyframes,[track]:keys}}:{keys}
  draft(c,patch);seek(c.at+c.duration*t,true)
  showTip(ev,stamp(cursor))
 },(_,moved)=>{if(moved)setClip(c,patch,'移动关键帧 · '+keyLabel(track))},()=>seek(before,true))
}
const cachedBounds=new WeakMap()
function contentBounds(el,a){
 const w=el?.videoWidth||el?.naturalWidth||a?.width||1920,h=el?.videoHeight||el?.naturalHeight||a?.height||1080
 const fw=Math.min(1,w/h*9/16),fh=Math.min(1,h/w*16/9)
 const full={x:(1-fw)/2,y:(1-fh)/2,w:fw,h:fh}
 if(!a?.caption||!el?.naturalWidth)return full
 const old=cachedBounds.get(el)
 if(old?.id===a.id)return old.rect
 const ctx=S3Visual.fit(S3Visual.surface(),480,270)
 ctx.drawImage(el,0,0,480,270)
 const bytes=ctx.getImageData(0,0,480,270).data
 let x=480,y=270,b=0,r=0
 for(let i=3;i<bytes.length;i+=4)if(bytes[i]>20){
  const u=(i>>2)%480,v=Math.floor((i>>2)/480)
  x=Math.min(x,u);r=Math.max(r,u);y=Math.min(y,v);b=Math.max(b,v)
 }
 const rect=r<=x?full:{x:(x-2)/480,y:(y-2)/270,w:(r-x+5)/480,h:(b-y+5)/270}
 cachedBounds.set(el,{id:a.id,rect})
 return rect
}
function positionBox(box,c,t){
 const a=assets.get(c.asset),el=players.find(d=>d.clip?.id===c.id)?.el
 const sample=curves.evaluate(c,relative(c,t)),p=visualPose(sample,t),b=contentBounds(el,a)
 const w=b.w*(1-(sample.cropLeft+sample.cropRight)/100),h=b.h*(1-(sample.cropTop+sample.cropBottom)/100)
 const x=b.x+b.w*sample.cropLeft/100,y=b.y+b.h*sample.cropTop/100
 const scale=p.scale/100
 Object.assign(box.style,{left:100*(.5+scale*(x-.5))+p.x+'%',top:100*(.5+scale*(y-.5))+p.y+'%',
  width:100*w*scale+'%',height:100*h*scale+'%',transformOrigin:(.5-x)*100/w+'% '+(.5-y)*100/h+'%',transform:'rotate('+p.rotate+'deg)'})
 const room=(.5+scale*(y-.5)+p.y/100)*by('Output').clientHeight
 box.classList.toggle('inside',room<34)
 box.querySelector('b').style.top=room<34?Math.max(24,24-room)+'px':''
}
function samplePixel(e,c){
 picking='';by('Output').classList.remove('fePicking')
 const el=players.find(d=>d.clip?.id===c?.id)?.el
 if(!el||!c)return toast('请将播放头移入选中的片段')
 const rect=by('Output').getBoundingClientRect(),w=el.videoWidth||el.naturalWidth,h=el.videoHeight||el.naturalHeight
 const fx=curves.evaluate(c,relative(c)),p=visualPose(fx,cursor),a=-p.rotate*Math.PI/180
 const dx=e.clientX-rect.left-(.5+p.x/100)*rect.width,dy=e.clientY-rect.top-(.5+p.y/100)*rect.height
 const scale=Math.min(rect.width/w,rect.height/h)*p.scale/100
 const x=Math.floor(w/2+(dx*Math.cos(a)-dy*Math.sin(a))/scale*(plugin(fx,'flipH')?.enabled?-1:1))
 const y=Math.floor(h/2+(dx*Math.sin(a)+dy*Math.cos(a))/scale*(plugin(fx,'flipV')?.enabled?-1:1))
 if(!(x>=0&&x<w&&y>=0&&y<h))return toast('请在素材画面内取色')
 const ctx=S3Visual.fit(S3Visual.surface(),1,1)
 ctx.drawImage(el,x,y,1,1,0,0,1,1)
 const [r,g,b,alpha]=ctx.getImageData(0,0,1,1).data
 if(!alpha)return toast('该像素为透明区域')
 return changeColor(keyColor({r,g,b}))
}
by('ProgramScreen').onpointerdown=e=>{
 if(e.button!==0||!project||e.target.closest('#feMediaError button'))return
 const c=chosen()
 if(picking)return samplePixel(e,c)
 if(!transform||!writable(c)||by('Box').hidden){play();return}
 const rect=by('Output').getBoundingClientRect(),p=poseAt(c,relative(c))
 const scale=e.target.tagName==='I',rotate=e.target.hasAttribute('data-rotate')
 if(!openControls.has('motion')){openControls.add('motion');tab='motion';inspector()}
 const cx=rect.left+rect.width*(.5+p.x/100),cy=rect.top+rect.height*(.5+p.y/100)
 const dist=Math.max(1,Math.hypot(e.clientX-cx,e.clientY-cy))
 let patch
 begin(e,(ev,dx,dy)=>{
  const delta=Math.atan2(ev.clientY-cy,ev.clientX-cx)-Math.atan2(e.clientY-cy,e.clientX-cx)
  const turn=p.rotate+Math.atan2(Math.sin(delta),Math.cos(delta))*180/Math.PI
  const change=rotate?{rotate:limit(ev.shiftKey?Math.round(turn/15)*15:round(turn,2),-360,360)}:scale?{scale:round(limit(p.scale*Math.hypot(ev.clientX-cx,ev.clientY-cy)/dist,1,500),2)}:
   {x:round(limit(p.x+100*dx/rect.width,-200,200),2),y:round(limit(p.y+100*dy/rect.height,-200,200),2)}
  patch=parameterPatch(c,change)
  if(!patch)return
  draft(c,patch);syncMotion()
  showTip(ev,rotate?'旋转 '+change.rotate+'°':scale?'缩放 '+change.scale+'%':'X '+change.x+'%　Y '+change.y+'%')
 },(_,moved)=>{if(moved&&patch)setClip(c,patch,rotate?'画布旋转':scale?'画布缩放':'画布移动')})
}
by('SourceRail').onpointerdown=e=>{
 if(!source)return
 const rect=by('SourceRail').getBoundingClientRect(),[a,z]=sourceBounds()
 pause();focusPanel('source')
 begin(e,ev=>{sourceSeek(a+limit((ev.clientX-rect.left)/rect.width,0,1)*(z-a));showTip(ev,timelineFrames.stamp(source.t))},null,null,true)
}
by('ProgramRail').onpointerdown=e=>{
 if(!project)return
 const rect=by('ProgramRail').getBoundingClientRect()
 begin(e,ev=>{seek(playheadTime((ev.clientX-rect.left)/rect.width*project.seconds),true);showTip(ev,stamp(cursor))},null,null,true)
}
for(const id of ['TC','SourceTC','MarkA','MarkZ']){
 const input=by(id)
 input.onfocus=()=>{pause();input.select()}
 input.onchange=()=>{
  const t=parseTime(input.value)
  if(!Number.isFinite(t))toast('输入秒数、分:秒.毫秒，或 时:分:秒:帧')
  else if(id==='TC')seek(t,true)
  else if(id==='SourceTC')sourceSeek(t)
  else sourceMark(id==='MarkA'?'a':'z',t)
  setTimeout(()=>{if(project){sourceTimes();renderCursor()}},0)
 }
 input.onblur=()=>{if(project){sourceTimes();renderCursor()}}
}
by('Divider').onpointerdown=e=>{
 const origin=q('.feSequence').offsetHeight
 begin(e,(_,dx,dy)=>{root.style.setProperty('--fe-height',limit(origin-dy,229,Math.max(229,root.clientHeight-272))+'px')})
}
by('Divider').ondblclick=()=>root.style.removeProperty('--fe-height')
function solo(on){
 root.classList.toggle('feSolo',on)
 ctrl('solo').textContent=on?'双屏':'单屏'
 toggle('solo',on)
}
function expand(name){
 const before=root.dataset.expand
 delete root.dataset.expand
 if(name&&before!==name)root.dataset.expand=name
}
function sizeMonitor(){
 const screen=by('ProgramScreen'),output=by('Output')
 const w=Math.min(screen.clientWidth,screen.clientHeight*16/9)
 output.style.width=w+'px';output.style.height=w*9/16+'px'
}
function resize(){
 if(!enabled()||!project)return
 sizeMonitor()
 setViewport(start,span||extent())
 rebuildBin();sourceWave()
}
const observer=new ResizeObserver(()=>{
 if(!navFrame&&enabled())navFrame=requestAnimationFrame(()=>{navFrame=0;resize()})
})
for(const id of ['View','ProgramScreen','SourceScreen','Library'])observer.observe(by(id))
function dialog(title,content){
 pause()
 q('#feDialog h2').textContent=title;by('DialogBody').innerHTML=content
 if(!by('Dialog').open)by('Dialog').showModal()
}
function history(){
 dialog('精剪版本　v'+project.version,'<p class="feDim">恢复会另存为一个新版本。</p>'+project.versions.map(v=>
  '<div class="feRow feVersionRow"><strong>v'+v.id+'</strong><div><span>'+esc(v.label)+'</span><small>'+esc(v.created)+'</small></div>'+gap+
  (v.id===project.version?'<span class="feAccent">当前</span>':'<button data-restore="'+v.id+'">恢复</button>')+'</div>').join(''))
}
function syncOptions(){
 if(project.incomplete)return dialog('粗剪待处理','<p>粗剪中有 '+project.incomplete+' 个镜头尚未完成分析或入出点无效。当前精剪已保留，仍可继续编辑。请先在选片工作区处理这些镜头，再追加或重建。</p>')
 dialog('从粗剪同步','<p>'+(project.changed?'粗剪已更改，已保留当前精剪。':'当前精剪与最近一次导入的粗剪基线一致。')+'</p>'+
 '<p class="feDim">追加仅补入新选择的镜头，保留已调节的顺序和效果。重建会重新生成主轨和配乐，旧版本可从历史恢复。</p>'+
 '<div class="feRow">'+btn('reset','按当前粗剪重新生成','','从粗剪重建','feText')+gap+btn('append','追加新片段','','只追加新增片段','feText feBlue')+'</div>')
}
function help(){
 const commands=[
  ['Ctrl + Space','预渲染当前可见时间范围。也可按 Ctrl + Enter。在「任务」中查看进度或取消。'],
  ['压力色带','绿为低压力，黄为中压力，红为高压力，亮绿为已预渲染。'],
  ['空格','播放或暂停当前监视器'],['J / K / L','倒放浏览（静音） / 暂停 / 正放'],['← / →','前后 1 帧，按住 Shift 移动 5 帧'],['↑ / ↓','主轨上一个或下一个剪辑点'],
  ['I / O','设置源素材入点或出点'],[', / .','在最近的剪辑点插入 / 追加到主轨末尾'],['F','在源监视器中匹配所选片段'],['V / C / S','选择工具 / 剃刀 / 切换吸附'],
  ['Ctrl + K','在播放头处分割选中片段'],['Q / W','从左侧 / 右侧修剪至播放头'],['Delete','删除所选片段，主轨自动闭合'],
  ['Shift + 单击','多选片段，拖动时临时关闭吸附'],['Alt + 拖动','复制片段，或拖动空白处平移视口'],['Ctrl + C / V','复制或粘贴片段，Ctrl + Alt + V 粘贴效果'],
  ['Ctrl + Z / Y','撤销 / 重做'],['− / + / \\','缩小 / 放大 / 适配序列'],
  ['滚轮 / 中键拖动','左右平移时间轴'],
  ['Ctrl + 滚轮','以鼠标位置为中心缩放'],['Shift + 滚轮','以播放头为中心缩放'],
  ['Esc','关闭菜单、取消拖动或退出最大化']
 ]
 dialog('精剪快捷键','<p class="feDim">成片按每秒 60 帧显示。输入时间码或秒数可精确定位。源入点包含，出点不含。V1 和 A1 联动，其他轨道保留绝对位置。</p>'+
 commands.map(([k,v])=>'<div class="feRow feShortcut"><kbd>'+k+'</kbd><span>'+v+'</span></div>').join(''))
}
function freezeReason(c){
 if(!c||!visualTrack(c.track)||assets.get(c.asset)?.kind!=='video')return '请选择画面轨道上的视频片段。'
 if(selected.size!==1)return '请选择一个视频片段。'
 return ''
}
function freezeOptions(c){
 const reason=freezeReason(c)
 if(reason)return toast(reason)
 pause()
 const current=cursor>=c.at-epsilon&&cursor<end(c)-epsilon
 const last=!current,locked=!writable(c)
 dialog('定格帧',
  '<div class="feFreeze" data-id="'+attr(c.id)+'">'+
   '<div class="feRow"><b>'+c.track+'</b><span class="feName">'+esc(clipName(c))+'</span></div>'+
    '<div class="feRow feFreezeSource"><span>取帧位置</span>'+
     '<label><input type="radio" name="feFreezeSource" value="current" '+(current?'checked':'disabled')+'>当前帧'+(current?'　'+stamp(cursor):'')+'</label>'+
     '<label><input type="radio" name="feFreezeSource" value="last" '+(last?'checked':'')+'>末帧</label></div>'+
   (locked?'<p>轨道已锁定，仍可把定格帧保存为工程图片。</p>':
    '<label class="feRow" for="feFreezeDuration">定格时长'+
    '<input id="feFreezeDuration" type="number" step="any" min="'+minimum+'" max="3600" value="2">秒'+
    '</label>')+
   '<p class="feDim">定格图片保存到工程。按首选项及片段遮名设置处理，智能遮名后请复核。</p>'+
   '<div id="feFreezeError" role="alert" class="feWarn" hidden></div>'+
   '<div class="feRow">'+btn('dismiss','取消','','取消','feText')+gap+
   btn('freezeSave','保存 PNG 到工程素材区，保留原时间线','','仅保存至工程','feText'+(locked?' feBlue':''))+
   (locked?'':btn('freezeInsert','保存并插入到时间线','','插入定格','feText feBlue'))+'</div></div>')
}
function submitFreeze(insert){
 const panel=q('.feFreeze'),c=chosen()
 if(!panel||!c||panel.dataset.id!==c.id||busy)return
 const last=q('[name="feFreezeSource"]:checked')?.value==='last'
 const fail=message=>{text('FreezeError',message);by('FreezeError').hidden=false}
 const reason=freezeReason(c)
 if(reason)return fail(reason)
 const data={id:c.id,insert,...(last?{last:true}:{time:cursor})}
 if(insert){
  if(!writable(c))return fail('请先解锁轨道。')
  const input=by('FreezeDuration'),n=input?.valueAsNumber
  if(!Number.isFinite(n)||n<minimum||n>+input.max)return fail('时长须在 1/30 至 '+input.max+' 秒之间。')
  data.duration=n
  if(!last){
   const fromStart=cursor-c.at,toEnd=end(c)-cursor
   if(fromStart>epsilon&&(fromStart<Math.max(minimum,usedIn(c))-epsilon||toEnd<Math.max(minimum,usedOut(c))-epsilon))
    return fail('请移出转场范围，并在两侧至少留出 1/30 秒。')
   if(fromStart<=epsilon&&c.overlap)return fail('请避开与前一段的转场再插入。')
  }
 }
 by('Dialog').close()
 return request('freeze',data,{added:insert,track:c.track,jump:insert})
}
function missingList(preferred=''){
 const missing=project.assets.filter(a=>a.offline)
 if(!missing.length){by('Dialog').close();return toast('素材已恢复')}
 missing.sort((a,b)=>Number(b.id===preferred)-Number(a.id===preferred))
 const uses=new Map()
 for(const c of project.clips)uses.set(c.asset,(uses.get(c.asset)||0)+1)
 dialog('素材缺失 · '+missing.length,'<div class="feMissingList">'+missing.map(a=>{
  const count=uses.get(a.id)||0
  const action=a.hiddenFromBin?'restoreOne':a.music||a.caption||a.job?'':'relink'
  const label=a.hiddenFromBin?'恢复素材':'重新链接…'
  const note=action?a.offline:a.offline+'，请将原文件放回原位置'
  return '<div class="feRow"><div><strong>'+esc(a.name)+'</strong><small>'+esc(note)+(count?' · 引用 '+count+' 处':'')+'</small></div>'+
    (action?'<button type="button" class="feBtn feText feBlue" data-action="'+action+'" data-media="'+attr(a.id)+'">'+label+'</button>':'')+'</div>'
 }).join('')+'</div><div class="feRow feMissingFoot">'+btn('rescanFiles','重新检查文件','','重新检查','feText')+gap+btn('dismiss','关闭','','完成','feText')+'</div>')
}
async function renameInBin(item){
 if(!item||busy)return
 pause();sourcePause()
 const snap=project
 const name=await window.S3Rename(item,'重命名项目素材','当前项目中使用这份素材的片段会同步显示新名称，原文件和素材库不变。')
 if(!name||!enabled())return
 if(snap!==project)return toast('项目已变化，请重新选择素材')
 return request('binRename',{asset:item.id,previous:item.name,name})
}
async function removeFromBin(item){
 if(!item||busy)return
 pause();sourcePause()
 const snap=project
 const uses=project.clips.filter(c=>c.asset===item.id).length
 const note=uses?'时间轴上的 '+uses+' 个片段将显示「素材缺失」，剪辑点和效果会保留。':'可在项目素材列表中右键恢复。'
 if(await window.S3ConfirmRemoval('从项目移除素材？',item.name,note+'原文件和素材库不受影响。')&&snap===project&&enabled())
  return request('binRemove',{asset:item.id})
}
function more(e){
 const menu=by('Menu')
 const items=[['match','匹配帧','F'],['copy','复制片段','Ctrl+C'],['paste','粘贴片段','Ctrl+V'],['pasteEffects','粘贴效果','Ctrl+Alt+V'],
 ['duplicate','复制到片段后方',''],['freezeFrame','定格帧…',''],['split','分割','Ctrl+K'],['delete','删除','Del'],['fitClip','适配片段',''],['help','快捷键','?']]
 if(assets.get(chosen()?.asset)?.offline)items.unshift(['missingClip','处理缺失素材…',''])
 menu.innerHTML=items.map(([action,label,key])=>{
  const reason=action.startsWith('freeze')?freezeReason(chosen()):''
  const disabled=reason||['paste','pasteEffects'].includes(action)&&!copied||action!=='help'&&action!=='paste'&&!chosen()
  return '<button data-menu="'+action+'" title="'+attr(reason||label)+'" '+(disabled?'disabled':'')+'>'+label+gap+'<small>'+key+'</small></button>'
 }).join('')
 menu.hidden=false
 menu.style.left=limit(e.clientX,8,innerWidth-menu.offsetWidth-8)+'px'
 menu.style.top=limit(e.clientY,8,innerHeight-menu.offsetHeight-8)+'px'
}
let binTarget=''
by('Library').oncontextmenu=e=>{
 if(!project)return
 e.preventDefault()
 binTarget=e.target.closest('[data-asset]')?.dataset.asset||''
 const menu=by('Menu')
 menu.innerHTML=(assets.get(binTarget)?.offline?'<button data-menu="missingBin">处理缺失素材…</button>':'')+
  (binTarget?'<button data-menu="renameBin">重命名…</button><button data-menu="removeBin">从项目素材列表移除</button>':'')+
  (project.hiddenCount?'<button data-menu="restoreBin">恢复已移除的素材（'+project.hiddenCount+'）</button>':'')
 menu.hidden=!menu.childElementCount
 menu.style.left=limit(e.clientX,8,innerWidth-menu.offsetWidth-8)+'px'
 menu.style.top=limit(e.clientY,8,innerHeight-menu.offsetHeight-8)+'px'
}
by('View').oncontextmenu=e=>{
 if(!project)return
 e.preventDefault()
 const c=clips.get(e.target.closest('[data-clip]')?.dataset.clip||e.target.dataset.cut)
 if(c&&!selected.has(c.id))select(c)
 more(e)
}
function showCoverStatus(state){
 const btn=by('Cover'),img=btn.querySelector('img')
 if(state.confirmed)img.src='/cover-preview?key='+encodeURIComponent(key)+'&v='+encodeURIComponent(state.revision)
 else img.removeAttribute('src')
 img.hidden=!state.confirmed
 btn.classList.toggle('feHasCover',state.confirmed)
 btn.title=state.confirmed?'已设置封面 · 点击重新编辑':'编辑视频封面'
}
async function grabCoverFrame(){
 if(!project?.seconds)throw Error('请先在时间线上添加画面')
 if(stale||busy||saving||drag||editing||conflict)throw Error('精剪尚未同步，请稍后再试')
 const query=new URLSearchParams({key,t:String(atTime(cursor)),revision:project.revision})
 const response=await fetch('/cover-frame?'+query)
 if(!response.ok)throw Error((await response.json()).error||'截取当前帧失败')
 const bitmap=await createImageBitmap(await response.blob())
 try{
  const canvas=document.createElement('canvas')
  canvas.width=bitmap.width;canvas.height=bitmap.height
  canvas.getContext('2d').drawImage(bitmap,0,0)
  return canvas
 }finally{bitmap.close()}
}
async function editCover(){
 if(!project||busy||editing||drag||waitingEdit||saving||stale)return toast('精剪正在同步，请稍后再打开封面')
 pause()
 try{await S3Cover.open({api,key,toast,frame:grabCoverFrame,onChange:showCoverStatus})}
 catch(e){toast(e.message||'打开封面失败')}
}
function run(act,e){
 if(act==='followWindow')return
 if(act==='prerender')return preview.manual()
 const c=chosen(),a=assets.get(source?.id)
 if(act==='importEmpty')act='import'
 if(act==='dismiss')return by('Dialog').close()
 if(act==='copyConflict')return window.desktop.copy(JSON.stringify(conflict?.data,null,2),ctrl(act))
 if(act==='applyConflict')return resolveConflict(true)
 if(act==='discardConflict')return resolveConflict(false)
 if(conflict)return showConflict()
 if(act==='cover')return editCover()
 if(act==='help')return help()
 if(act==='reload')return request('open')
 if(act==='restoreBin')return request('binRestore')
 if(act==='renameBin')return renameInBin(assets.get(binTarget))
 if(act==='removeBin')return removeFromBin(assets.get(binTarget))
 if(act==='missingBin')return missingList(binTarget)
 if(act==='missingClip')return missingList(c?.asset)
 if(act==='missingList')return missingList(e?.target?.closest('#feMediaError')?.dataset.missing)
 if(act==='rescanFiles')return request('get',{rescan:true}).then(p=>{if(p){window.desktop?.projectInfo?.();missingList()}})
 if(act==='restoreOne'||act==='relink'){
  const asset=e.target.closest('[data-media]')?.dataset.media
  if(!asset)return
  by('Dialog').close()
  return request(act==='restoreOne'?'binRestore':'relink',{asset})
 }
 if(act==='stockBin')return showEffectLibrary(false,true)
 if(act==='stockDir'||act==='stockAdd')return stock.load(act==='stockDir'?'open':'copy')
 if(act==='projectBin'||act==='effectLibrary'||act==='browseEffects')return showEffectLibrary(act!=='projectBin')
 if(act==='sampleColor'){
  pause()
  const c=chosen()
  if(!c)return
  if(cursor<c.at||cursor>=end(c))seek(c.at,true)
  picking=c.id;by('Output').classList.add('fePicking')
  return toast('点击画面吸取原始颜色，Esc 取消')
 }
 if(act==='caption'||act==='editCaption'){
  if(!project||busy&&!passive)return toast('正在保存，请稍候')
  pause()
  return S3Captions.open({project,cursor,clip:act==='editCaption'?chosen():null,edit,toast,api})
 }
 if(act==='reloadEffects')return fetchEffects()
 if(act==='import'&&!busy)return request('import')
 if(!project)return
 if(act==='addedControls')return changeTab('added')
 if(Object.hasOwn(controlNames,act))return changeTab(act,true)
 if(act.startsWith('lock')||act.startsWith('mute'))return trackToggle(act.slice(-2),act.slice(0,4))
 switch(act){
  case 'history':return history()
  case 'sync':return syncOptions()
  case 'undo':case 'redo':if(!ctrl(act).disabled)return request(act);return
  case 'reset':return dialog('重建序列','<p>从当前粗剪重新铺设主轨与配乐，替换当前精剪内容。历史版本继续保留。</p><div class="feRow">'+btn('dismiss','取消','','取消','feText')+gap+btn('confirmReset','确认重建','','确认重建','feText feBlue')+'</div>')
  case 'append':by('Dialog').close();return request('append',{}, {added:true,track:'V1',jump:true})
  case 'confirmReset':by('Dialog').close();return request('reset',{}, {fit:true})
  case 'more':return more(e)
  case 'freezeFrame':return freezeOptions(c)
  case 'freezeSave':case 'freezeInsert':return submitFreeze(act==='freezeInsert')
  case 'grid':grid=!grid;ctrl('grid').innerHTML=svg(grid?'list':'grid');return rebuildBin(true)
  case 'sourceZoom':if(source){source.full=!source.full;if(!source.full)sourceSeek(limit(source.t,source.a,source.z));sourceTimes();sourceWave()}return
  case 'sourcePlay':return sourcePlay()
  case 'sourcePrev':case 'sourceNext':if(source)sourceSeek(source.t+(act==='sourcePrev'?-1:1)*frame);return
  case 'markA':return sourceMark('a')
  case 'markZ':return sourceMark('z')
  case 'marksReset':if(a){sourceLoad(a,true);rebuildBin()}return
  case 'insert':return insertSource()
  case 'match':return matchFrame()
  case 'solo':return solo(!root.classList.contains('feSolo'))
  case 'srcExpand':return expand('src')
  case 'pgmExpand':return expand('pgm')
  case 'play':return play()
  case 'loop':loop=!loop;toggle('loop',loop);return
  case 'prev':case 'next':focusPanel('program');return step(act==='prev'?-1:1)
  case 'back':case 'forward':return jumpEdit(act==='back'?-1:1)
  case 'toggleEdge':return toggleEdge(c,transitionTarget(c))
  case 'resetTransitions':
   if(!hasTransition(c))return toast('当前片段已是直切')
   return setClip(c,{transition:'cut',overlap:0,edgeIn:null,edgeOut:null},'重置本片所有转场',{revealCut:true})
  case 'resetAllTransitions':return resetAllTransitions()
  case 'confirmResetTransitions':return resetAllTransitions(true)
  case 'removeEdge':return changeEdge(c,transitionTarget(c),'')
  case 'watchCut':if(c){
   const side=transitionTarget(c)
   const at=side==='join'?cutLeft(c):side==='edgeIn'?c.at:end(c)-c.edgeOut.duration
   loop=false;toggle('loop',false);seek(Math.max(0,at-1),true);play()
  }return
  case 'volume':
   muted=!muted;paintProgramMute()
   if(volumeMix)volumeMix.master.gain.value=muted?0:1
   return
  case 'pointer':case 'razor':razor=act==='razor';updateTools();return
  case 'snap':snap=!snap;toggle('snap',snap);return
  case 'split':return split()
  case 'trimIn':case 'trimOut':return trimAt(act==='trimIn'?'a':'z')
  case 'delete':return removeSelection()
  case 'copy':if(c){copied=structuredClone(c);toast('已复制片段和效果')}return
  case 'paste':if(copied)pasteClip(copied);return
  case 'pasteEffects':return pasteEffects()
  case 'duplicate':if(c)pasteClip(c,end(c));return
  case 'moveLeft':case 'moveRight':return moveMain(act==='moveLeft'?-1:1)
  case 'fit':return setViewport(0,extent())
  case 'zoomIn':case 'zoomOut':return zoomBy(act==='zoomIn'?.5:2)
  case 'fitClip':return fitShot()
  case 'transform':pause();transform=!transform;if(transform)return changeTab('motion');updateTools();redrawMedia();return
  case 'prevKey':case 'nextKey':return keyAction(act==='prevKey'?-1:1)
  case 'addKey':case 'delKey':return keyAction(act==='addKey'?'add':'remove')
  case 'resetColor':return resetGroup(c,colors,'重置色彩')
  case 'resetSpeed':return resetGroup(c,{speed:1,reverse:false},'重置变速')
  case 'resetCrop':return resetGroup(c,cropDefaults,'重置裁切')
  case 'resetMaster':return setMaster({enabled:false,value:limitSpec.default})
  case 'resetMotion':return resetGroup(c,pose,'重置运动')
  case 'resetAudio':return resetGroup(c,audioDefaults,'重置音量与淡化')
  case 'monoLook':return applyParameters(c,{saturation:0},'黑白')
  case 'contrastLook':return applyParameters(c,{...colors,contrast:112,saturation:116},'鲜明')
  case 'softLook':return applyParameters(c,{...colors,contrast:88,saturation:85,brightness:104},'柔和')
  case 'quiet':case 'unity':return applyParameters(c,{gain:act==='quiet'?-60:0},'调整增益')
  case 'fades':{const t=Math.min(.5,c.duration/2);return applyParameters(c,{fadeIn:t,fadeOut:t},'设置首尾淡化')}
 }
}
root.addEventListener('pointerdown',e=>{
 if(!e.target.closest('[data-clip]'))lastShot={}
 if(!e.target.closest('#feMenu'))by('Menu').hidden=true
 if(e.target.closest('#feSrc'))focusPanel('source')
 else if(!e.target.closest('#feLibrary'))focusPanel('program')
},true)
root.addEventListener('click',e=>{
 const b=e.target.closest('button')
 if(b?.disabled)return
 if(b?.dataset.place&&chosen())return selectPlace(chosen(),b.dataset.place)
 if(b?.dataset.animate)return animateParameter(chosen(),b.dataset.animate)
 if(b?.dataset.fxFold)return toggleEffectFold(chosen(),b.dataset.fxFold)
 if(b?.dataset.color)return changeColor(b.dataset.color)
 if(b?.dataset.beatStyle)return addBeat(b.dataset.beatStyle)
 if(b?.dataset.fx)return changeEffect(b.dataset.effect,b.dataset.fx)
 if(b?.dataset.restore){
  by('Dialog').close()
  return request('restore',{version:+b.dataset.restore},{fit:true})
 }
 if(e.target===by('Saved'))return run(!project||stale?'reload':'sync',e)
 if(!b)return
 const action=b.dataset.action||b.dataset.menu
 if(action){by('Menu').hidden=true;run(action,e)}
})
document.addEventListener('pointerdown',e=>{if(!root.contains(e.target))by('Menu').hidden=true})
// The OS shortcut and normal key events share one route. An IME can emit
// VK_PROCESSKEY instead of a space; only trust the physical code outside inputs.
const hostKeys=window.chrome?.webview
let registeredScope=false,shortcutWarning=false,previousShortcut=null
function acceptsPreview(){
 return enabled()&&!document.querySelector('dialog[open]')&&!S3Keys.typing(document.activeElement)
}
function syncShortcut(force=false){
 if(!hostKeys)return
 const accept=acceptsPreview()&&document.hasFocus()
 if(force||registeredScope!==accept){
  registeredScope=accept
  hostKeys.postMessage(accept?'preview:on':'preview:off')
 }
}
function previewShortcut(source){
 const now=performance.now()
 if(previousShortcut&&source!==previousShortcut.source&&now-previousShortcut.time<250)return
 previousShortcut={source,time:now}
 preview.manual()
}
if(hostKeys?.addEventListener){
 hostKeys.addEventListener('message',e=>{
  if(e.data==='preview:sync')syncShortcut(true)
  if(e.data==='preview:run'&&document.hasFocus()&&acceptsPreview())previewShortcut('host')
  if(e.data==='preview:unavailable'&&!shortcutWarning&&acceptsPreview()){
   shortcutWarning=true
   toast('Ctrl + Space 暂不可用，按 Ctrl + Enter 也能预渲染')
  }
 })
 const sync=()=>syncShortcut()
 window.addEventListener('focus',sync)
 window.addEventListener('blur',sync)
 document.addEventListener('focusin',sync,true)
 document.addEventListener('focusout',()=>queueMicrotask(sync),true)
 new MutationObserver(sync).observe(document.body,{subtree:true,attributes:true,attributeFilter:['open']})
}
window.addEventListener('keydown',e=>{
 if(!(e.ctrlKey||e.metaKey)||e.shiftKey||e.altKey)return
 const space=e.code==='Space'||e.key===' '||e.keyCode===32
 if(!space&&(e.key!=='Enter'||S3Keys.writing(e)))return
 if(!acceptsPreview()||S3Keys.typing(e.target))return
 e.preventDefault();e.stopImmediatePropagation()
 if(!e.repeat)previewShortcut('keyboard')
},true)
document.addEventListener('keydown',e=>{
 if(picking&&e.key==='Escape'){picking='';by('Output').classList.remove('fePicking');return}
 if(!enabled()||e.isComposing||e.keyCode===229||document.querySelector('dialog[open]'))return
 const k=e.key.toLowerCase(),ctrlKey=e.ctrlKey||e.metaKey,el=e.target
 if(k==='escape'&&drag){e.preventDefault();return dragEnd(null,true)}
 if(S3Keys.typing(el)){
  if(el.matches('textarea')||el.isContentEditable)return
  if(k==='enter'){e.preventDefault();el.blur()}
  if(k==='escape'){
   e.preventDefault()
   if(el.closest('#feInspector')){previewClip=null;editing=false;inspector();redrawMedia()}
   else{el.value=el.defaultValue;el.blur();if(el===by('EffectSearch')||el===by('StockSearch'))el.oninput()}
  }
  return
 }
 if(k==='escape'){
  e.preventDefault()
  if(drag)return dragEnd(null,true)
  if(!by('Menu').hidden){by('Menu').hidden=true;return}
  if(root.dataset.expand){expand();return}
  transform=false;run('pointer');redrawMedia();return
 }
 if(!project||busy||drag)return
 const actions=ctrlKey?{z:e.shiftKey?'redo':'undo',y:'redo',k:'split',c:'copy',v:e.altKey?'pasteEffects':'paste'}:
  {s:'snap',v:'pointer',c:'razor',f:'match',i:'markA',o:'markZ',q:'trimIn',w:'trimOut',delete:'delete',backspace:'delete',
   arrowup:'back',arrowdown:'forward','\\':'fit','+':'zoomIn','=':'zoomIn','-':'zoomOut','?':'help',',':'insert'}
 const act=actions[k]
 if(act){e.preventDefault();if(!e.repeat||['zoomIn','zoomOut','back','forward'].includes(act))run(act,e);return}
 if(ctrlKey||e.altKey)return
 const n=e.shiftKey?5:1
 const fn={
  ' ':()=>activePanel==='source'?sourcePlay():play(),j:()=>play(-1,true),k:pause,l:()=>play(1,true),
  arrowleft:()=>step(-n),arrowright:()=>step(n),home:()=>seek(0,true),end:()=>seek(project.seconds,true),
  '.':()=>insertSource(true),[String.fromCharCode(96)]:()=>expand(activePanel==='source'?'src':'pgm')
 }[k]
 if(fn){e.preventDefault();if(!e.repeat||k.startsWith('arrow'))fn()}
})
function open(){
 if(enabled())return
 if(mode==='select')selectionScope=scope
 stopCut();v.pause();window.roughMusic?.stop()
 mode='fine';document.body.classList.remove('cut');document.body.classList.add('fine')
 markWorkspace('fineMode')
 epoch++;root.hidden=false;peakAbort=new AbortController()
 syncShortcut()
 roughRevision=db.editRevision;mediaRevision=db.mediaRevision
 makePlayers();fetchEffects();focusPanel('program')
 api('cover',{action:'status'}).then(showCoverStatus).catch(e=>toast('读取封面失败 · '+e.message))
 clearInterval(mediaTimer);mediaTimer=setInterval(checkMedia,5000)
 by('ProgramHint').textContent='正在载入精剪工程…';by('ProgramHint').hidden=false
 return request('open')
}
function close(){
 if(root.hidden)return
 clearInterval(mediaTimer)
 epoch++
 dragEnd(null,true);pause()
 root.hidden=true;document.body.classList.remove('fine')
 syncShortcut();previousShortcut=null
 by('Dialog').close();by('Menu').hidden=true;expand()
 cancelAnimationFrame(drawFrame);cancelAnimationFrame(navFrame);cancelAnimationFrame(binFrame)
 cancelAnimationFrame(viewportFrame)
 drawFrame=navFrame=binFrame=viewportFrame=0
 peakAbort?.abort();peakAbort=null;peaks.clear();peakQueue.clear();peakActive=false
 clearTimeout(thumbTimer);visibleThumbs.clear();binCache.clear();binPending.clear();by('BinRows').replaceChildren()
 clearTimeout(warmTimer);warming=false;release(by('WarmPoster'));by('WarmPoster').hidden=true;srcVideo.removeAttribute('poster')
 release(srcVideo);release(srcImage)
 for(const p of players)p.dispose()
 preview.close();cachedPreview=false
 S3PreviewFX.release()
 overlayStack?.canvas.remove();overlayStack=null;by('OverlayLayer').classList.remove('feComposited')
 cutOutput?.canvas.remove();edgeOutput?.canvas.remove();cutOutput=cutBase=edgeOutput=null;pairedOld=pairedNew=null;S3Visual.release()
 players=[];volumeMix?.path.clear();volumeMix?.ctx.close().catch(()=>{});volumeMix=null
 source=null;project=null;clips.clear();assets.clear();selected.clear();sourceAssetsBefore.clear();rows={}
 copied=null;primary='';currentTrack='V1';cursor=start=span=0
 busy=stale=editing=transform=loop=razor=passive=saving=settled=false;conflict=waitingEdit=null;previewClip=null;binRows=[];binStamp=''
 for(const el of all('.feLane,#feBinRows,#feInspector,#feLabels,#feDialogBody'))el.replaceChildren()
}
window.addEventListener('blur',()=>{if(drag)dragEnd(null,true)})
window.addEventListener('pagehide',close)
let lastControlCheck=-Infinity
function view(checkSeek=false){
 // WebView may suspend rAF while minimized. Recheck actual decoder state
 // during a pending paused seek; never advance playback from the poller.
 if(checkSeek&&!settled&&!playing&&enabled()&&project&&!busy&&!drag&&!stale&&performance.now()-lastControlCheck>=100){
  lastControlCheck=performance.now()
  renderMedia(atTime(cursor),false)
 }
 const c=project&&currentMain(atTime(cursor))
 const positioned=settled&&(!playing||!players.some(p=>p.starting))
 return {job:assets.get(c?.asset)?.job??null,time:cursor,playing,duration:project?.seconds||0,settled:positioned,error:!by('MediaError').hidden}
}
async function prepareControl(cmd){
 if(cmd.transport==='pause'||cmd.time!=null||stale)pause()
 if(!busy&&!project)throw Error('精剪工程尚未载入，请先处理工作台提示')
 if(stale&&!busy){
  if(checkLocal()||conflict)throw Error('用户正在编辑精剪，暂缓切换版本')
  roughRevision=db.editRevision;mediaRevision=db.mediaRevision
  await request('open',{}, {passive:true})
 }
}
function control(cmd){
 if(!enabled()||!project||busy||editing||conflict||drag||stale)throw Error('精剪正在同步或仍有待确认的调整')
 if(cmd.transport==='pause'||cmd.time!=null)pause()
 if(cmd.time!=null){
  seek(cmd.time,true);renderCursor(true)
  const c=currentMain(atTime(cursor))
  if(c)select(c)
 }
 if(cmd.transport==='play'){
  loop=false;toggle('loop',false)
  if(!playing||rateDir<0)play(1,true)
 }
}
function canLeave(){
 if(conflict){showConflict();return false}
 if(saving||editing||waitingEdit){toast('请先完成当前精剪调整');return false}
 return true
}
window.fine={open,close,pause,status,view,control,prepareControl,canLeave,effectSummary,
 dirty:()=>enabled()&&!!(saving||editing||conflict||waitingEdit||drag),saving:()=>saving,
 ready:()=>enabled()&&!!project&&!busy&&!stale,
 revision:()=>!busy&&!editing&&!stale&&!conflict&&project?project.revision:''}
$('fineMode').onclick=open
})()

