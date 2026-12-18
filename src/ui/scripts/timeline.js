/* Source-time tracks. The navigator changes the visible interval, never a saved cut. */
const trackBody=$('trackBody'), overview=$('overview'), layers=[...$('trackOptions').querySelectorAll('input')]
let windowDrag=null,tlSignature='',filmRequest='',filmGen=0,filmTimer=0,filmReader=null,navFrame=0
window.timelineFollow=(()=>{
 const controls=new Set(),preference='s3-timeline-follow'
 let enabled=true
 try{enabled=localStorage.getItem(preference)!=='false'}catch{}
 function sync(button){
  button.setAttribute('aria-pressed',String(enabled))
  button.title=enabled?'窗口跟随播放已开启，播放头到达右边界时自动移动窗口':'窗口跟随播放已关闭，播放头到达右边界时暂停'
 }
 function toggleFollow(){
  enabled=!enabled
  try{localStorage.setItem(preference,String(enabled))}catch{}
  controls.forEach(sync)
 }
 return {
  get enabled(){return enabled},
  bind(button){
   if(!button||controls.has(button))return
   controls.add(button)
   button.addEventListener('click',toggleFollow)
   sync(button)
  }
 }
})()
window.timelineFollow.bind($('sourceFollow'))

// Shared source, rough and fine ruler. All tick indices are integral 60 fps
// frames, even if a viewport starts between frames or crosses an hour.
const timelineFrames=(()=>{
 const fps=60
 const steps=[1,2,3,5,10,15,20,30,...[1,2,5,10,15,30,60,120,300,600,900,1800,3600,7200,14400,21600,43200,86400].map(s=>s*fps)]
 const digits=n=>String(n).padStart(2,'0')
 const frame=t=>Math.floor(Math.max(0,Number.isFinite(t)?t:0)*fps+.000060001)
 function stamp(t,full=false){
  const n=frame(t),s=Math.floor(n/fps)
  return (full||s>=3600?digits(Math.floor(s/3600))+':':'')+digits(Math.floor(s/60)%60)+':'+digits(s%60)+':'+digits(n%fps)
 }
 function grid(start,end,width){
  const span=end-start
  if(!(span>0&&width>0&&Number.isFinite(span)&&Number.isFinite(width)))return {frames:false,frameWidth:0,ticks:[]}
  const frameWidth=width/(span*fps),full=end>=3600,target=(full?92:82)/frameWidth
  const stepFrames=steps.find(x=>x>=target)||Math.ceil(target/fps)*fps
  const frames=stepFrames<fps,minorFrames=frames?1:stepFrames/5
  const ticks=[]
  const first=Math.ceil((start*fps-1e-7)/minorFrames)*minorFrames
  for(let n=first;n<=end*fps+1e-7;n+=minorFrames){
   const x=Math.min(width,Math.max(0,(n-start*fps)*frameWidth)),major=n%stepFrames===0
   let label=''
   if(major){
    const code=stamp(n/fps,full)
    label=frames?code:code.slice(0,-3)
    if(width-x<label.length*6.8+5)label=''
   }
   ticks.push({n,x,major,label})
  }
  return {start,end,width,frames,frameWidth,stepFrames,minorFrames,ticks}
 }
 function html(g){
  return g.ticks.map(({x,major,label})=>{
   const style=' style="left:'+x/g.width*100+'%"'
   return major?'<time'+style+'>'+label+'</time>':'<i'+style+'></i>'
  }).join('')
 }
 return {stamp,floor:t=>frame(t)/fps,grid,html}
})()

// Pan is a signed fraction of the visible interval. Zoom is a multiplier
// for its duration, so high-resolution wheels can use fractional deltas.
function timelineWheel(e,width){
 if(e.altKey)return {mode:'none',value:1}
 width=Math.max(1,width||1)
 const x=e.deltaX||0,y=e.deltaY||0,amount=Math.abs(x)>Math.abs(y)?x:y
 const pixels=amount*(e.deltaMode===1?16:e.deltaMode===2?width:1)
 if(e.ctrlKey||e.shiftKey)return {mode:e.ctrlKey?'pointer':'head',value:2**clamp(pixels/240,-1,1)}
 return {mode:'pan',value:clamp(pixels/width,-1,1)}
}

function timelineDuration(){
 if(!job)return 1
 const loaded=ready&&currentSrc.startsWith(job.id+'-')
 return job.meta.duration||(loaded&&videoSpan)||job.progress||1
}
// Clip out points and the viewport are independent. A zoom inside the
// selected clip retains its out point; an explicit full-source view does not.
function sourceLimit(){
 const view=cur||held
 return view&&(runningCut||!whole||customWindow?.clip===view.id)?view.z:Infinity
}
function followSource(t,a,z,limit){
 const span=z-a,end=Math.min(limit,timelineDuration())
 if(z>=end-.001)return [a,z]
 // Page in source time, leaving a little context before the playhead.
 // Automatic paging must not seek, pause or change the active clip.
 const start=Math.min(t-span*.1,end-span)
 customWindow={...customWindow,a:start,z:start+span}
 paintRailTicks(start,start+span)
 paintTimeline()
 return [start,start+span]
}
function movableHead(node,center=false){
 // The head is a thin overlay. Translate within the measured lane without
 // laying out the ruler, thumbnails or music canvas on every video tick.
 let width=0,fraction=0,extent=0
 const frame=node.querySelector('[data-frame-span]')
 const place=()=>{
  node.style.transform='translateX('+(fraction*width)+'px)'+(center?' translateX(-50%)':'')
  if(frame)frame.style.width=extent*width+'px'
 }
 node.style.left='0'
 node.style.willChange='transform'
 new ResizeObserver(([entry])=>{width=entry.contentRect.width;place()}).observe(node.parentElement)
 return (value,visible,span=0)=>{
  if(node.hidden===visible)node.hidden=!visible
  if(visible&&(fraction!==value||extent!==span)){fraction=value;extent=span;place()}
 }
}
const sourceHead=movableHead($('playhead')),navHead=movableHead($('overviewHead'))
const railHead=movableHead(rail.querySelector('b'),true)
let sourceFrames=false
function frameExtent(frame,a,z){
 return Math.max(0,Math.min(z,frame+1/60)-Math.max(a,frame))/(z-a)
}
function sourceSeek(t,[a,z]){
 return sourceFrames&&t>a&&t<z?clamp(timelineFrames.floor(t),a,z):t
}
function positionHead(t,[a,z]=range(),label=timelineFrames.stamp(t)){
 if(label!==null&&$('tlClock').textContent!==label)$('tlClock').textContent=label
 const at=sourceFrames?timelineFrames.floor(t):t
 sourceHead(clamp((at-a)/(z-a),0,1),!!job&&t>=a-.001&&t<=z+.001,sourceFrames?frameExtent(at,a,z):0)
 navHead(clamp(at/timelineDuration(),0,1),!!job)
}
function setLayer(input){
 for(const e of document.querySelectorAll('[data-layer="'+input.value+'"]'))e.hidden=!input.checked
}
try{
 const saved=JSON.parse(localStorage.getItem('s3-track-visibility'))
 if(Array.isArray(saved))for(const x of layers){x.checked=saved.includes(x.value);setLayer(x)}
}catch{}
function toggleOptions(open){
 $('trackOptions').hidden=!open
 $('trackMenu').setAttribute('aria-expanded',String(open))
}
$('trackMenu').onclick=()=>toggleOptions($('trackOptions').hidden)
document.addEventListener('pointerdown',e=>{if(!e.target.closest('.menuWrap'))toggleOptions(false)})
document.addEventListener('keydown',e=>{if(e.key==='Escape')toggleOptions(false)})
for(const x of layers)x.onchange=()=>{
 setLayer(x)
 try{localStorage.setItem('s3-track-visibility',JSON.stringify(layers.filter(e=>e.checked).map(e=>e.value)))}catch{}
 paintTimeline()
}
function fit(full){
 if(!job||!full&&!cur&&!held)return
 stopCut();customWindow=null;whole=full;describe()
}
bind('fitSource',()=>fit(true))
bind('fitClip',()=>fit(false))
function queueWindowPaint(){
 if(navFrame)return
 navFrame=requestAnimationFrame(()=>{
  navFrame=0
  if(closed||mode==='fine'||!job)return
  const bounds=range()
  $('expand').textContent=whole&&(cur||held)?'回到片段':'全片'
  paintRailTicks(...bounds)
  paintTimeline()
  paintTime(drag?.target??v.currentTime,bounds)
 })
}
function pauseOutsideWindow(){
 if(!ready||v.paused)return
 const [a,z]=range()
 if(v.currentTime<a-.001||v.currentTime>z+.001){
  if(runningCut)stopCut()
  v.pause()
 }
}
function setWindow(start,end){
 if(!job)return
 const d=timelineDuration(),min=Math.min(d,Math.max(.15,4/rate()))
 const length=clamp(end-start,min,d)
 const a=clamp(start,0,d-length)
 const [left,right]=range()
 if(Math.abs(left-a)<1e-8&&Math.abs(right-a-length)<1e-8)return
 const view=cur||held
 const inside=view&&Number.isFinite(sourceLimit())&&a>=view.a-.001&&a+length<=view.z+.001
 customWindow=length>=d-.000001?null:{job:job.id,a,z:a+length,clip:inside?view.id:null}
 whole=true
 if(!windowDrag)pauseOutsideWindow()
 queueWindowPaint()
}
function zoom(factor,pivot){
 if(!job)return
 const [a,z]=range(),d=timelineDuration()
 const center=pivot??(v.currentTime>=a&&v.currentTime<=z?v.currentTime:(a+z)/2)
 const span=clamp((z-a)*factor,Math.min(d,Math.max(.15,4/rate())),d)
 const start=center-span*(center>=a&&center<=z?(center-a)/(z-a):.5)
 setWindow(start,start+span)
}
bind('zoomOut',()=>zoom(2));bind('zoomIn',()=>zoom(.5))
function paintTimeline(){
 if(mode==='fine')return
 const [a,z]=range(),span=z-a,dur=timelineDuration(),width=Math.max(100,trackBody.clientWidth)
 const pct=t=>clamp((t-a)/span*100,0,100)
 $('timebase').textContent=job?(job.meta.width?job.meta.width+' × '+job.meta.height+'   '+rate().toFixed(2)+' fps':'跟随文件'):''
 $('viewTimes').textContent=job?timelineFrames.stamp(a)+'  –  '+timelineFrames.stamp(z):'未加载原片'
 if(job&&!cur&&!held){
  const m=mode==='select'&&job.matches.find(m=>m.b===matchFilter)
  $('title').textContent=customWindow&&m&&a===m.a&&z===m.z?(m.suspect?'疑似短段':'第 '+pad(m.number)+' 局'):customWindow?'原片局部':'整段原片'
 }
 $('fitClip').disabled=!cur&&!held
 $('fitSource').disabled=!job
 $('zoomIn').disabled=!job||span<=Math.max(.15,4/rate())+.00001
 $('zoomOut').disabled=!job||span>=dur-.00001
 const left=clamp(a/dur,0,1),right=clamp(z/dur,0,1)
 $('viewport').style.left=left*100+'%'
 $('viewport').style.width=(right-left)*100+'%'
 overview.classList.toggle('mini',(right-left)*width<28)
 overview.classList.toggle('inactive',!job)
 for(const [e,t] of [[$('leftGrip'),a],[$('rightGrip'),z]]){
  e.setAttribute('aria-valuemax',dur);e.setAttribute('aria-valuenow',t);e.setAttribute('aria-valuetext',timelineFrames.stamp(t))
 }
 const signature=[mode,db.catalog,job?.id,a,z,width,job?.status].join('|')
 if(tlSignature!==signature){
  tlSignature=signature
  const grid=timelineFrames.grid(a,z,width)
  sourceFrames=!!job&&grid.frames
  $('ruler').innerHTML=job?timelineFrames.html(grid):'<time>00:00</time>'
  const kills=[],stars=[],bands=[]
  for(const x of jobClips.get(job?.id)||[]){
   if(x.last<a||x.first>z)continue
   if(x.kind==='star'){
    stars.push('<i class="pin" data-t="'+x.first+'" title="标星 '+tc(x.first)+'" style="left:'+pct(x.first)+'%"></i>')
   }else if(x.kind==='kill'){
    for(const e of groupEvents(x))if(e.t>=a&&e.t<=z){
     const manual=e.evidence==='manual'
     kills.push('<i class="strike'+(manual?' manual':'')+'" data-event="'+e.id+'" data-t="'+e.t+'" title="'+(manual?'手动击杀':'击杀提示')+' '+tc(e.t)+' · 右键编辑" style="left:'+pct(e.t)+'%"></i>')
    }
   }
  }
  for(const m of mode==='select'?job?.matches||[]:[]){
   const stop=m.closed?m.z:Math.max(m.z,dur)
   if(stop<=a||m.a>=z)continue
   const from=pct(m.a),size=pct(stop)-from
   const title=(m.suspect?'疑似短段':'第 '+pad(m.number)+' 局')+(m.closed?'':' · 进行中或未完整')
   const color=m.suspect?'uncertain':'band'+((m.number-1)%4)
   bands.push('<span class="battle '+color+'" title="'+title+'　'+tc(m.a)+' – '+tc(stop)+'" style="left:'+from+'%;width:'+size+'%">'+(size*width/100>54?title:'')+'</span>')
  }
  $('kills').innerHTML=kills.join('')
  $('stars').innerHTML=stars.join('')
  $('battles').innerHTML=bands.join('')
 }
 positionHead(v.currentTime||0)
 drawStrip(a,z,width)
}
// Source markers are independent of the suggested cut and the actual hit frame.
// Do not seek, reopen media, or fit a new candidate after a marker correction.
async function changeKill(action,point){
 if(starBusy||drag||windowDrag)return
 if(point.job!==job?.id&&action!=='undo')return toast('录像已切换，请重新选择击杀点')
 const here=job?.id, view=range(), previous=cur
 starBusy=true;$('addKill').disabled=true
 try{
  const result=await api('killMarker',{revision:db.editRevision,...point,action})
  if(action==='undo')removed.pop()
  else{
   removed.push({kind:'kill',job:point.job,undoToken:result.undoToken})
   if(removed.length>64)removed.shift()
  }
  await refresh(true)
  if(job?.id===here&&here===point.job&&mode!=='fine'&&previous?.kind==='kill'&&!whole&&!customWindow&&
     (previous.events.some(e=>e.id===point.event)||previous.id===cur?.id||!cur)){
   const [a,z]=range()
   if(a!==view[0]||z!==view[1]){customWindow={job:here,a:view[0],z:view[1]};describe()}
  }
  toast(({add:'已添加击杀点',remove:'已删除击杀点',move:'已移动击杀点',undo:'已撤销击杀点编辑'})[action]+
        (point.time==null?'':' · '+tc(point.time)))
  showUndo(action==='undo')
 }catch(e){
  if(action==='undo'&&removed.at(-1)===point&&/无法直接撤销|没有撤销记录/.test(e.message))removed.pop()
  toast(e.message)
 }finally{starBusy=false;$('addKill').disabled=!job||!ready}
}
bind('addKill',()=>{
 if(!ready||!job)return toast('请先打开录像')
 return changeKill('add',{job:job.id,time:v.currentTime})
})
function editPoint(e,point){
 e.preventDefault()
 if(!ready||!job||drag||starBusy)return
 const existing=point.event!=null
 const context={job:job.id,revision:db.editRevision,...point}
 stopCut();v.pause();$('trackTip').hidden=true
 const playhead=v.currentTime, dialog=$('killEdit')
 $('killEditTitle').textContent=(existing?'编辑击杀点':'添加击杀点')+'　'+tc(point.time)
 const x=existing&&jobClips.get(job.id)?.find(x=>groupEvents(x).some(ev=>ev.id===point.event))
 $('killInfo').textContent=existing?(x?.choice.state==='keep'&&groupEvents(x).length===1?
  '这是已入选片段的唯一击杀点。删除后会将片段移出粗剪。':'播放头位于 '+tc(playhead)+'。删除或移动后会更新连杀分组。'):'将这里标记为本人击杀，播放头位置保持不变。'
 $('killRemove').hidden=!existing
 $('killRemove').onclick=()=>{dialog.close();changeKill('remove',context)}
 $('killApply').textContent=existing?'移到播放头':'添加击杀点'
 $('killApply').disabled=existing&&Math.abs(point.time-playhead)<=.5/rate()
 $('killApply').onclick=()=>{dialog.close();changeKill(existing?'move':'add',{...context,time:existing?playhead:point.time})}
 dialog.showModal()
}
bind('killCancel',()=>$('killEdit').close())
$('kills').oncontextmenu=e=>{
 const marker=e.target.closest('[data-event]')
 const [a,z]=range()
 editPoint(e,marker?{event:+marker.dataset.event,time:+marker.dataset.t}:
  {time:a+fractionAt(e,trackBody.getBoundingClientRect())*(z-a)})
}
$('events').oncontextmenu=e=>{
 const b=e.target.closest('[data-k]')
 if(!b||!cur)return
 const marker=cur.events[+b.dataset.k]
 if(marker.k!=='kill')return
 editPoint(e,{event:marker.id,time:marker.t})
}

// Reuse whole strips and map nearby cached tiles to source time during navigation.
const filmCache=new Map()
let stripAbort=null
function paintTiles(c,entry,from,to,count,exact){
 const ctx=c.getContext('2d'),w=c.width,h=c.height,sw=entry.image.width/entry.count,sh=entry.image.height
 const cell=(to-from)/count,step=(entry.to-entry.from)/entry.count
 if(!exact&&step>2*cell)return
 for(let i=0;i<count;i++){
  const t=from+cell*(i+.5),n=exact?i:Math.floor((t-entry.from)/step)
  if(n<0||n>=entry.count)continue
  const x=Math.round(i*w/count),width=Math.max(1,Math.round((i+1)*w/count)-x-1)
  ctx.drawImage(entry.image,n*sw,0,sw,sh,x,0,width,h)
 }
}
function fastStrip(canvas,gen,a,z,count,source,live=false){
 const cacheKey=[source,a.toFixed(5),z.toFixed(5),count].join('|')
 const hit=filmCache.get(cacheKey)
 if(hit){
  filmCache.delete(cacheKey);filmCache.set(cacheKey,hit)
  paintTiles(canvas,hit,a,z,count,true)
  canvas.dataset.method='memory';canvas.dataset.loading='done'
  return
 }
 for(const entry of filmCache.values()){
  if(entry.source===source&&entry.from<z&&entry.to>a)paintTiles(canvas,entry,a,z,count,false)
 }
 if(windowDrag){filmRequest='';return}
 if(!v.paused&&customWindow&&window.timelineFollow.enabled&&z-a<.8){deferStrip(canvas);return}
 const controller=new AbortController(),u=new URLSearchParams({job:job.id,a,z,count})
 if(live)u.set('live','1')
 stripAbort=controller
 filmTimer=setTimeout(async()=>{
  // Chained previews already decode the current and standby clips. Draw
  // cached tiles immediately, but leave uncached work for the next pause.
  if(!live&&runningCut){deferStrip(canvas);return}
  try{
   const res=await fetch('/strip?'+u,{headers,signal:controller.signal})
   if(!res.ok||res.status===204)throw Error('strip unavailable')
   const image=await createImageBitmap(await res.blob())
   if(gen!==filmGen){image.close();return}
   const entry={image,count,from:a,to:z,source}
   filmCache.set(cacheKey,entry)
   if(filmCache.size>24){const k=filmCache.keys().next().value;filmCache.get(k).image.close();filmCache.delete(k)}
   paintTiles(canvas,entry,a,z,count,true)
   canvas.dataset.method='native';canvas.dataset.loading='done'
  }catch(e){
   if(gen===filmGen&&!controller.signal.aborted){
    if(live||v.src.startsWith('blob:')){canvas.dataset.loading='deferred';filmRequest='';return}
    if(runningCut||!v.paused){deferStrip(canvas);return}
    browserStrip(canvas,gen,a,z,count,v.src)
   }
  }
 },35)
}
function suspendStrip(){
 filmRequest='';++filmGen
 clearTimeout(filmTimer)
 stripAbort?.abort();stripAbort=null
 if(filmReader){
  filmReader.onloadedmetadata=filmReader.onseeked=filmReader.onerror=null
  filmReader.removeAttribute('src');filmReader.load();filmReader=null
 }
}
function deferStrip(canvas){
 suspendStrip()
 canvas.dataset.loading='paused-until-idle'
}
function resumeStrip(){
 if($('stripCanvas').dataset.loading!=='paused-until-idle')return
 requestAnimationFrame(()=>{
  if(mode==='fine'||closed||!job||!ready||!v.paused||runningCut||windowDrag)return
  const [a,z]=range()
  drawStrip(a,z,Math.max(100,trackBody.clientWidth))
 })
}
function drawStrip(a,z,width){
 const canvas=$('stripCanvas'),strip=$('film'),h=strip.clientHeight
 const visible=job&&ready&&!strip.hidden&&currentSrc.startsWith(job.id+'-')&&v.src
 const id=visible?[v.src,a,z,width,h,job.status==='已完成'].join('|'):'off'
 if(filmRequest===id)return
 suspendStrip()
 filmRequest=id
 const gen=filmGen
 canvas.width=width;canvas.height=Math.max(1,h)
 canvas.dataset.loading=visible?'loading':'off'
 if(!visible)return
 const count=clamp(Math.round(width/(h*16/9)),4,36)
 if(job.status==='已完成')return fastStrip(canvas,gen,a,z,count,job.id+'-'+job.stamp)
 if(window.livePlayback?.active())return fastStrip(canvas,gen,a,z,count,job.id+'-live-'+window.livePlayback.epoch(),true)
 if(windowDrag){filmRequest='';return}
 browserStrip(canvas,gen,a,z,count,v.src)
}
function browserStrip(canvas,gen,a,z,count,src){
 const width=canvas.width,h=canvas.height
 canvas.dataset.method='browser'
 filmTimer=setTimeout(()=>{
  if(gen!==filmGen)return
  if(!v.paused||runningCut){deferStrip(canvas);return}
  const reader=document.createElement('video'),ctx=canvas.getContext('2d')
  filmReader=reader;reader.muted=true;reader.preload='auto'
  let n=0
  function next(){
   if(gen!==filmGen)return
   if(!v.paused||runningCut){deferStrip(canvas);return}
   if(n>=count){
    reader.onseeked=reader.onloadedmetadata=null
    reader.removeAttribute('src');reader.load();filmReader=null;canvas.dataset.loading='done';return
   }
   if(drag){filmTimer=setTimeout(next,120);return}
   const t=a+(n+.5)*(z-a)/count
   reader.currentTime=Math.max(0,Math.min(t,timelineDuration()-1/rate()))
  }
  reader.onloadedmetadata=next
  reader.onseeked=()=>{
   if(gen!==filmGen)return
   if(reader.videoWidth&&reader.readyState>=2){
    const w=Math.round((n+1)*width/count)-Math.round(n*width/count),x=Math.round(n*width/count)
    const scale=Math.max(w/reader.videoWidth,h/reader.videoHeight)
    const sw=w/scale,sh=h/scale
    ctx.drawImage(reader,(reader.videoWidth-sw)/2,(reader.videoHeight-sh)/2,sw,sh,x,0,Math.max(1,w-1),h)
   }
   n++;filmTimer=setTimeout(next,12)
  }
  reader.src=src;reader.load()
 },180)
}
const fractionAt=(e,r)=>clamp((e.clientX-r.left)/Math.max(1,r.width),0,1)
function moveTimeline(e){
 if(!drag||drag.capture!==trackBody||drag.pid!==e.pointerId)return
 const frac=fractionAt(e,drag.rect)
 drag.target=sourceSeek(drag.bounds[0]+frac*(drag.bounds[1]-drag.bounds[0]),drag.bounds)
 if(drag.snap!==null&&Math.abs(e.clientX-drag.x)<3)drag.target=drag.snap
 paintTime(drag.target,drag.bounds);requestPreview()
}
trackBody.onpointerdown=e=>{
 if(e.button===1)return startPan(e)
 if(!ready||!job||drag||windowDrag||e.button!==0||!e.isPrimary)return
 e.preventDefault();stopCut()
 const snap=e.target.dataset.t
 drag={capture:trackBody,pid:e.pointerId,bounds:range(),rect:trackBody.getBoundingClientRect(),resume:!v.paused,target:v.currentTime,snap:snap===undefined?null:+snap,x:e.clientX}
 trackBody.setPointerCapture(e.pointerId)
 document.documentElement.classList.add('scrubbing');$('trackTip').hidden=true
 v.pause();cancelAnimationFrame(clock);$('big').hidden=true;moveTimeline(e)
}
trackBody.onpointermove=e=>{
 if(windowDrag?.capture===trackBody)return dragWindow(e)
 if(drag)return moveTimeline(e)
 if(!job||windowDrag)return
 const [a,z]=range(),frac=fractionAt(e,trackBody.getBoundingClientRect()),out=$('trackTip')
 out.textContent=timelineFrames.stamp(e.target.dataset.t!==undefined?+e.target.dataset.t:a+frac*(z-a));out.hidden=false
 out.style.left=clamp(frac*100,5,95)+'%'
}
trackBody.onpointerleave=()=>$('trackTip').hidden=true
for(const ev of ['pointerup','pointercancel','lostpointercapture'])trackBody.addEventListener(ev,release)
function startPan(e){
 if(!job||drag||windowDrag||!e.isPrimary)return
 e.preventDefault()
 const capture=e.currentTarget,[a,z]=range()
 windowDrag={capture,pid:e.pointerId,x:e.clientX,a,z,w:Math.max(1,capture.clientWidth),d:z-a,mode:'pan'}
 capture.setPointerCapture(e.pointerId)
 capture.classList.add('moving')
 $('trackTip').hidden=true
}
function dragWindow(e){
 const g=windowDrag
 if(!g||g.pid!==e.pointerId)return
 const d=(e.clientX-g.x)*g.d/g.w,min=Math.min(g.d,Math.max(.15,4/rate()))
 if(g.mode==='pan')setWindow(g.a-d,g.z-d)
 else if(g.mode==='leftGrip')setWindow(clamp(g.a+d,0,g.z-min),g.z)
 else if(g.mode==='rightGrip')setWindow(g.a,clamp(g.z+d,g.a+min,g.d))
 else setWindow(g.a+d,g.z+d)
}
overview.onpointerdown=e=>{
 if(e.button===1)return startPan(e)
 if(!job||drag||windowDrag||!e.isPrimary||e.button!==0)return
 e.preventDefault()
 const rect=overview.getBoundingClientRect(),d=timelineDuration(),id=e.target.id
 let [a,z]=range()
 if(id==='overview'||id==='overviewRail'){
  const span=z-a
  a=clamp(fractionAt(e,rect)*d-span/2,0,d-span);z=a+span;setWindow(a,z)
 }
 windowDrag={capture:overview,pid:e.pointerId,x:e.clientX,a,z,w:rect.width,d,mode:id}
 overview.setPointerCapture(e.pointerId)
 overview.classList.add('moving')
}
overview.onpointermove=dragWindow
function endWindow(e){
 if(!windowDrag||e&&(windowDrag.pid!==e.pointerId||windowDrag.capture!==e.currentTarget))return
 if(e?.type==='pointerup')dragWindow(e)
 const {pid,capture}=windowDrag;windowDrag=null
 if(capture.hasPointerCapture(pid))capture.releasePointerCapture(pid)
 capture.classList.remove('moving')
 pauseOutsideWindow()
 queueWindowPaint()
}
window.addEventListener('blur',()=>endWindow())
for(const grip of [$('leftGrip'),$('rightGrip')])grip.onkeydown=e=>{
 if(!['ArrowLeft','ArrowRight'].includes(e.key)||!job)return
 e.stopPropagation();e.preventDefault()
 const [a,z]=range(),delta=(e.key==='ArrowLeft'?-1:1)*(e.shiftKey?1:1/rate())
 if(grip.id==='leftGrip')setWindow(clamp(a+delta,0,Math.max(0,z-.15)),z)
 else setWindow(a,clamp(z+delta,a+.15,timelineDuration()))
}
function wheelSource(e){
 if(!job)return
 e.preventDefault()
 if(drag||windowDrag)return
 const target=e.currentTarget
 const {mode,value}=timelineWheel(e,target.clientWidth)
 const [a,z]=range()
 if(mode==='pan'){
  const d=value*(z-a)
  if(d)setWindow(a+d,z+d)
 }else if(value!==1){
  if(mode==='head')return zoom(value,ready?v.currentTime:null)
  const frac=fractionAt(e,target.getBoundingClientRect())
  zoom(value,target===overview?frac*timelineDuration():a+frac*(z-a))
 }
}
for(const target of [trackBody,overview]){
 target.addEventListener('wheel',wheelSource,{passive:false})
 target.addEventListener('auxclick',e=>{if(e.button===1)e.preventDefault()})
 for(const ev of ['pointerup','pointercancel','lostpointercapture'])target.addEventListener(ev,endWindow)
}
