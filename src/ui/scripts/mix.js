/* The ruler uses assembled time. Source trim points remain in recording time. */
;(()=>{
 const axis=$('musicAxis'),canvas=$('musicWave'),head=$('musicHead'),picker=$('musicTrack')
 const musicHead=movableHead(head)
 let parts=[],byId=new Map(),length=0,catalog,track,mix,peaks,peaksRequest
 let audio,solo=false,failed=false,scrub,drawKey='',writing=false
 let pending=Promise.resolve(),local={},serial=0
 let editing=null,queued=0
 const span=()=>track?Math.min(length,Math.max(0,track.duration-mix.offset)):0
 const fileUrl=kind=>'/'+kind+'?id='+encodeURIComponent(track.id)+'&key='+encodeURIComponent(key)
 function pause(){
  if(!solo)audio?.pause()
 }
 function silence(){
  solo=false;audio?.pause()
  $('listen').textContent='▶ 试听'
  $('songTime').textContent=track?tc(track.duration):''
 }
 function release(){
  silence()
  if(audio){
   audio.onended=audio.onerror=audio.ontimeupdate=null
   audio.removeAttribute('src');audio.load();audio=null
  }
  peaksRequest?.abort();peaksRequest=null;peaks=null;failed=false
 }
 function stop(){
  release();suspendStrip()
  v.volume=1;catalog=track=mix=scrub=null;drawKey=''
 }
 function soundError(){
  if(failed)return
  failed=true;silence()
  toast('配乐无法试听，请检查文件或换用 MP3 / WAV')
 }
 function startAudio(){
  const player=audio
  player.play().catch(e=>{
   if(audio===player&&e.name!=='AbortError'){
    if(e.name==='NotAllowedError'){silence();toast('请点击试听以允许播放音乐')}
    else soundError()
   }
  })
 }
 function loadAudio(){
  if(audio)return
  audio=new Audio()
  audio.preload='auto'
  audio.onerror=soundError
  audio.onended=silence
  audio.ontimeupdate=()=>{if(solo)$('songTime').textContent=tc(audio.currentTime)}
  audio.src=fileUrl('music')
 }
 let cursorTime=0,musicFrames=false
 function cursor(t,readout=true){
  const visible=length>0&&t!=null
  cursorTime=t||0
  const at=musicFrames?timelineFrames.floor(cursorTime):cursorTime
  musicHead(visible?clamp(at/length,0,1):0,visible,visible&&musicFrames?frameExtent(at,0,length):0)
  if(!readout&&!musicFrames)return
  const label=visible?timelineFrames.stamp(t):'--:--:--'
  if($('mixClock').textContent!==label)$('mixClock').textContent=label
  const value=at.toFixed(6),description=visible?label:'未定位到入选片段'
  if(axis.getAttribute('aria-valuenow')!==value)axis.setAttribute('aria-valuenow',value)
  if(axis.getAttribute('aria-valuetext')!==description)axis.setAttribute('aria-valuetext',description)
 }
 function tick(sourceTime,readout=true){
  if(mode!=='cut'||!mix||scrub)return
  const p=byId.get(cur?.id)
  const t=p?p.at+clamp(sourceTime-p.a,0,p.z-p.a):null
  cursor(t,readout)
  const within=p&&ready&&sourceTime>=p.a-.02&&sourceTime<p.z
  const gain=track&&within?mix.gameGain:1
  if(v.volume!==gain)v.volume=gain
  if(solo){
   if(v.paused)return
   silence()
  }
  const end=span()
  if(!within||v.paused||v.seeking||v.readyState<3||mix.mute||t>=end||!end||failed){pause();return}
  loadAudio()
  const desired=mix.offset+t
  // Keep the same player alive across deck swaps. Correct only seeks or substantial drift.
  if(!audio.seeking&&Math.abs(audio.currentTime-desired)>(audio.paused ? .02 : .12))audio.currentTime=desired
  const fade=Math.min(mix.fade,end/2)
  const level=mix.musicGain*(fade?clamp(Math.min(t,end-t)/fade,0,1):1)
  if(Math.abs(audio.volume-level)>.0001)audio.volume=level
  if(audio.paused&&!audio.ended)startAudio()
 }
 bind('listen',()=>{
  if(solo)return silence()
  if(!track)return
  stopCut();v.pause();loadAudio()
  if(failed){failed=false;audio.load()}
  solo=true;audio.currentTime=mix.offset;audio.volume=mix.musicGain
  $('listen').textContent='■ 停止';startAudio()
 })
 async function loadPeaks(){
  const request=peaksRequest=new AbortController()
  try{
   const r=await fetch(fileUrl('peaks'),{signal:request.signal})
   if(!r.ok)throw Error()
   const a=new Uint8Array(await r.arrayBuffer())
   if(request!==peaksRequest)return
   peaks=a;draw()
  }catch(e){if(!request.signal.aborted)toast('无法读取配乐波形')}
 }
 function draw(){
  if(mode!=='cut'||!mix)return
  const w=axis.clientWidth,h=axis.clientHeight,dpr=Math.min(2,window.devicePixelRatio||1)
  const key=[catalog,mix.music,mix.offset,mix.fade,mix.mute,peaks?.length,w,h,dpr].join('|')
  if(drawKey===key||!w||!h)return
  drawKey=key
  canvas.width=Math.round(w*dpr);canvas.height=Math.round(h*dpr)
  const g=canvas.getContext('2d')
  g.scale(dpr,dpr)
  const rail=16,mid=(h+rail)/2,end=span()
  $('musicEmpty').textContent=!length?'入选后可在这里定位镜头':!track?'左栏导入配乐 · 点击定位成片时间':''
  axis.setAttribute('aria-valuemax',length)
  if(!length)return
  const px=w/length
  const grid=timelineFrames.grid(0,length,w)
  if(musicFrames!==grid.frames){
   musicFrames=grid.frames
   cursor(head.hidden?null:cursorTime)
  }
  g.font='10px Consolas, monospace'
  for(const {x,major,label} of grid.ticks){
   const size=major?5:3
   g.fillStyle=major?'#a0a5af':'#696d76';g.fillRect(x,rail-size,1,size)
   if(label)g.fillText(label,x+3,11)
  }
  if(track){
   const extent=end*px
   g.fillStyle=mix.mute?'#33343a':'#193d39';g.fillRect(0,rail,extent,h-rail)
   if(peaks){
    g.fillStyle=mix.mute?'#81828a':'#60c9aa'
    for(let x=0;x<extent;x++){
     let peak=0
     const first=Math.floor((mix.offset+x/px)*100)
     const last=Math.min(peaks.length,Math.ceil((mix.offset+(x+1)/px)*100))
     for(let i=first;i<last;i++)peak=Math.max(peak,peaks[i])
     const half=Math.max(.5,peak/255*(h-rail-3)/2)
     g.fillRect(x,mid-half,1,half*2)
    }
   }
   if(track.bpm>0){
    const period=60/track.bpm
    const stride=period*Math.max(1,Math.ceil(7/(period*px)))
    const start=(track.phase||0)-mix.offset
    g.fillStyle='#f1da8d'
    for(let t=start+Math.ceil(-start/stride)*stride;t<end;t+=stride)g.fillRect(Math.round(t*px),h-5,1,5)
   }
   if(mix.fade){
    const d=Math.min(end/2,mix.fade)*px
    g.strokeStyle='#d7fff0';g.beginPath();g.moveTo(0,h);g.lineTo(d,rail+1)
    g.lineTo(extent-d,rail+1);g.lineTo(extent,h);g.stroke()
   }
  }
  g.fillStyle='#92bbf2'
  for(const p of parts)if(p.at)g.fillRect(Math.round(p.at*px),rail,1,h-rail)
 }
 function configure(){
  mix={...db.mix,...local,...(editing?{[editing.id]:editing.value}:{})}
  const song=(db.tracks||[]).find(t=>t.id===mix.music)
  if(song?.id!==track?.id){
   release();track=song
   if(track)loadPeaks()
  }
  picker.value=track?.id||'';picker.title=track?.name||'无配乐'
  for(const id of ['listen','musicMute','musicGain','gameGain','offset','fade'])$(id).disabled=!track
  paintMuteButton($('musicMute'),!!track&&!!mix.mute,'粗剪配乐','会更改粗剪混音设置。')
  if(!solo)$('songTime').textContent=track?tc(track.duration):''
  $('offset').max=String(Math.max(0,(track?.duration||0)-.1))
  for(const id of ['offset','fade'])if(document.activeElement!==$(id))$(id).value=mix[id]
  for(const id of ['music','game']){
   const value=id==='game'&&!track?100:Math.round(mix[id+'Gain']*100)
   $(id+'Gain').value=value;$(id+'Level').textContent=value+'%'
  }
  const short=track&&length-span()>.02
  $('mixHint').classList.toggle('warning',!!short)
  $('mixHint').textContent=!track?'未选配乐，成片保留原声。':
   (track.bpm?'约 '+track.bpm+' BPM · ':'')+(short?'尾部 '+(length-span()).toFixed(1)+' 秒无配乐':'连播可听混音')
  draw();tick(v.currentTime)
 }
 function paint(){
  if(mode!=='cut'||!db.mix)return
  if(catalog!==db.catalog){
   catalog=db.catalog;length=0;parts=[];byId.clear()
   for(const id of db.sequence){
    const x=clip(id)
    if(!x)continue
    const p={id,at:length,a:x.a,z:x.z}
    parts.push(p);byId.set(id,p);length+=x.z-x.a
   }
   const opts=[new Option('无配乐',''),...db.tracks.map(t=>new Option(t.name,t.id))]
   picker.replaceChildren(...opts);configure()
  }else draw()
 }
 function save(patch,base=db.editRevision){
  const n=++serial
  queued++
  Object.assign(local,patch);configure()
  pending=pending.then(async()=>{
   try{await post('mix',{patch,revision:base})}
   catch(e){
    await refresh(true)
    if(base===db.editRevision||!confirm('配乐版本已变化。将本次参数写到最新版本？\n取消会放弃本次更改。')){
     toast(e.message);return
    }
    await post('mix',{patch,revision:db.editRevision})
   }
  }).catch(e=>toast(e.message)).finally(()=>{queued--;if(n===serial){local={};if(mode==='cut')configure()}})
  return pending
 }
 for(const id of ['offset','fade','musicGain','gameGain']){
  const control=$(id),isGain=id.endsWith('Gain')
  const value=()=>isGain?+control.value/100:clamp(+control.value,0,+control.max)
  control.oninput=()=>{
   if(!mix||control.value==='')return
   editing={id,value:value(),revision:editing?.revision||db.editRevision}
   mix[id]=value()
   if(isGain)$(id.replace('Gain','Level')).textContent=control.value+'%'
   if(solo){
    if(id==='offset')audio.currentTime=mix.offset
    audio.volume=mix.musicGain
   }
   draw();tick(v.currentTime)
  }
  control.onchange=()=>{
   if(!mix)return
   if(!control.value)control.value=db.mix[id]
   if(!isGain)control.value=value()
   const revision=editing?.revision||db.editRevision;editing=null
   save({[id]:value()},revision)
  }
  control.onblur=()=>{if(editing?.id===id){editing=null;if(mode==='cut')configure()}}
  if(!isGain)control.onkeydown=e=>{if(e.key==='Enter')control.blur()}
 }
 picker.onchange=()=>save({music:picker.value,offset:0,mute:false})
 bind('musicMute',()=>{silence();return save({mute:!mix.mute})})
 bind('musicImport',()=>$('musicFile').click())
 $('musicFile').onchange=async e=>{
  const file=e.target.files[0]
  e.target.value=''
  if(!file||writing)return
  stopCut();silence();v.pause()
  writing=true;picker.disabled=$('musicImport').disabled=true;$('musicImport').textContent='分析中…'
  try{
   await pending
   const r=await fetch('/music?name='+encodeURIComponent(file.name)+'&revision='+encodeURIComponent(db.editRevision),{method:'POST',headers:{'X-Local-Key':key},body:file})
   const result=await r.json()
   if(!r.ok||result.error)throw Error(result.error||'配乐导入失败')
   await refresh(true);toast('已导入配乐 · '+tc(result.duration))
  }catch(e){toast(e.message)}
  finally{writing=false;picker.disabled=$('musicImport').disabled=false;$('musicImport').textContent='＋ 导入配乐'}
 }
 function seek(t,resume=false){
  if(!length)return
  const i=parts.findIndex(p=>t<p.at+p.z-p.a),p=i<0?parts.at(-1):parts[i]
  const x=clip(p.id)
  if(!x)return
  const start=clamp(x.a+t-p.at,x.a,x.z-.001)
  stopCut();silence();scope=0;$('source').value='0';resetFilters();filter=keptFilter
  if(resume){
   runningCut=db.sequence.slice(parts.indexOf(p)+1);$('preview').textContent='■ 停止连播'
  }
  openClip(x,resume,resume,start)
  if(resume)prepareNext(null)
 }
 function hover(e){
  if(!length)return
  const frac=fractionAt(e,axis.getBoundingClientRect()),t=musicFrames&&frac<1?timelineFrames.floor(length*frac):length*frac
  const tip=$('mixTip')
  tip.hidden=false;tip.textContent=timelineFrames.stamp(t)+(track&&t<span()?'　♫ '+timelineFrames.stamp(mix.offset+t):'')
  tip.style.left=clamp(frac*100,9,91)+'%'
  if(scrub){scrub.t=t;cursor(t)}
 }
 axis.onpointerdown=e=>{
  if(e.button||!e.isPrimary||!length)return
  e.preventDefault();axis.focus({preventScroll:true})
  scrub={pid:e.pointerId,resume:!!runningCut,t:0,revision:db.editRevision}
  stopCut();silence();v.pause();axis.setPointerCapture(e.pointerId);hover(e)
 }
 axis.onpointermove=hover
 axis.onpointerleave=()=>{if(!scrub)$('mixTip').hidden=true}
 axis.onpointerup=axis.onpointercancel=axis.onlostpointercapture=e=>{
  if(e.pointerId!==scrub?.pid)return
  hover(e);const state=scrub;scrub=null;$('mixTip').hidden=true
  if(e.type==='pointerup'&&state.revision===db.editRevision)seek(state.t,state.resume&&state.t<length-.01)
  else tick(v.currentTime)
 }
 axis.onkeydown=e=>{
  if(!length||!['ArrowLeft','ArrowRight','Home','End'].includes(e.key))return
  e.preventDefault();e.stopPropagation()
  const t=musicFrames?timelineFrames.floor(cursorTime):cursorTime
  seek(e.key==='Home'?0:e.key==='End'?length:clamp(t+(e.key==='ArrowLeft'?-1:1)*(e.shiftKey?1:1/(musicFrames?60:rate())),0,length))
 }

 // Snapshot the reviewed revision when opening a dialog. Reject stale submissions.
 let historyRevision='',renderRevision='',renderTimeline='',renderBusy=false,previousRender
 function pauseWorkspace(){
  stopCut();v.pause();silence();window.fine?.pause?.()
 }
 bind('roughHistory',async()=>{
  pauseWorkspace();await pending
  if(mode==='fine')return
  historyRevision=db.editRevision
  $('versionError').textContent='';$('versionRows').textContent='正在读取历史…'
  $('versions').showModal()
  try{
   const {items}=await api('history')
   $('versionRows').innerHTML=items.map(item=>'<div class="versionRow"><div class="flex"><b>#'+Number(item.id)+'　'+esc(item.label)+'</b><br><time>'+esc(item.created)+'</time></div><button data-version="'+Number(item.id)+'">恢复</button></div>').join('')||'<p class="soft">尚无粗剪历史</p>'
  }catch(e){$('versionRows').textContent='';$('versionError').textContent=e.message}
 })
 $('versionRows').onclick=async e=>{
  const version=Number(e.target.dataset.version)
  if(!version||!confirm('恢复粗剪版本 #'+version+'？当前粗剪会自动留档。'))return
  const buttons=$('versionRows').querySelectorAll('button')
  buttons.forEach(b=>b.disabled=true)
  try{
   await post('restore',{version,revision:historyRevision})
   $('versions').close();workspace(true);toast('已恢复粗剪版本 #'+version)
  }catch(e){$('versionError').textContent=e.message}
  finally{buttons.forEach(b=>b.disabled=false)}
 }
 const timelineLabel=t=>t==='fine'?'精剪':'粗剪'
 let renderEffects=null
 function effectNotice(){
  const line=$('deliveryEffects'),{active=0,bypassed=0,masked=0,maskOff=0}=renderEffects||{}
  line.hidden=!active&&!bypassed&&!masked&&!maskOff||db.render?.status==='running'
  if(line.hidden)return
  const interpolate=$('renderFps').value==='60'
  const mask=$('mask').value,notes=[]
  line.classList.toggle('sample',!!active&&!interpolate||!!masked&&mask==='off')
  if(active||bypassed)notes.push('AI 补帧　'+[active?active+' 段已启用':'',bypassed?bypassed+' 段已停用':''].filter(Boolean).join('，')+
   (!active?'':interpolate?'　·　补至 60 fps':'　·　30 fps 跳过补帧'))
  if(masked||maskOff){
   const counts=[masked?masked+' 段已启用':'',maskOff?maskOff+' 段已停用':''].filter(Boolean).join('，')
   notes.push('逐段遮名　'+counts+'。'+(mask==='off'?
    masked?'全局关闭，已启用的片段仍会智能遮挡昵称。':'全局关闭，本次不遮挡昵称。':
    mask==='strict'?'全局严格遮挡优先，适用于全片。':'全局智能遮挡适用于全片，逐段停用不会关闭全局设置。'))
  }
  line.textContent=notes.join('\n')
 }
 $('renderFps').addEventListener('change',effectNotice)
 $('mask').addEventListener('change',effectNotice)
 function status(){
  if($('agents').open)syncAccess()
  const r=db.render,active=r?.status==='running'
  const percent=Math.min(active?99:100,Math.floor((r?.progress||0)*100))+'%'
  $('deliver').textContent=active?'成片 '+percent:'成片'
  $('deliver').title=active&&r.eta?taskEta(r.eta):'导出成片'
  if(previousRender?.status==='running'&&r&&!active&&!$('delivery').open)toast(r.status==='done'?'成片已导出':r.message||'渲染已停止')
  previousRender=r
  if(!$('delivery').open)return
  effectNotice()
  $('renderTask').hidden=!r
  $('startRender').hidden=active
  $('startRender').textContent=renderBusy&&!active?'选择位置…':'导出'
  $('stopRender').hidden=!active
  $('stopRender').disabled=renderBusy
  $('renderResolution').disabled=$('renderFps').disabled=$('mask').disabled=active||renderBusy
  $('startRender').disabled=renderBusy||!renderRevision||renderTimeline==='rough'&&!db.sequence.length||writing
  if(!r)return
  const state={running:'渲染中',cancelled:'已取消',done:'已完成',error:'导出失败'}
  $('renderLabel').textContent=timelineLabel(r.timeline)+(r.version?' #'+r.version:'')+' · '+r.resolution+'p · '+r.fps+' fps　'+state[r.status]
  $('renderPercent').textContent=percent
  $('renderBar').value=r.progress||0
  $('renderEta').hidden=!active||!r.eta
  $('renderEta').textContent=active&&r.eta?(r.eta.stage==='封装与检查'?'正在收尾…':taskEta(r.eta)):''
  $('renderMessage').textContent=r.message||''
  $('renderMessage').classList.toggle('warning',r.status==='error')
  $('renderFolder').textContent=r.output||r.target||r.folder||''
 }
 bind('deliver',async()=>{
  pauseWorkspace();await pending
  renderTimeline=mode==='fine'?'fine':'rough'
  renderRevision=renderTimeline==='fine'?window.fine?.revision?.():db.editRevision
  renderEffects=renderRevision&&renderTimeline==='fine'?window.fine.effectSummary():null
  $('deliveryTitle').textContent=timelineLabel(renderTimeline)+' · 导出成片'
  $('deliveryNote').textContent=!renderRevision?'正在同步剪辑，请稍后重新打开。':renderTimeline==='fine'?'使用当前精剪版本，输出到所有轨道的最晚结束点。':db.sequence.length?'使用当前入选序列与粗剪混音　'+$('sumTime').textContent:'请先在选片区按 S 入选片段。'
  $('renderError').textContent=''
  const cover=$('deliveryCover')
  cover.hidden=true
  $('delivery').showModal();status()
  try{
   const result=await api('cover',{action:'status'})
   if(result.confirmed&&$('delivery').open){
    cover.querySelector('img').src='/cover-preview?key='+encodeURIComponent(key)+'&v='+encodeURIComponent(result.revision)
    cover.hidden=false
   }
  }catch(e){$('renderError').textContent='未能读取封面状态 · '+e.message}
 })
 async function render(start){
  if(renderBusy)return
  renderBusy=true;$('renderError').textContent='';status()
  try{
   if(start){
    const result=await post('render',{timeline:renderTimeline,resolution:+$('renderResolution').value,fps:+$('renderFps').value,mask:$('mask').value,revision:renderRevision})
    if(result.dismissed)toast('已取消选择，未开始导出')
   }
   else await post('stopRender',{renderId:db.render?.id})
  }catch(e){$('renderError').textContent=e.message;await refresh(true)}
  finally{renderBusy=false;status()}
 }
 bind('startRender',()=>render(true))
 bind('stopRender',()=>render(false))
 bind('openRenderFolder',async()=>{try{await api('folder',{moviesOnly:true})}catch(e){$('renderError').textContent=e.message}})
 function view(){
  const part=byId.get(cur?.id)
  return {job:part?job?.id:null,time:part?part.at+clamp(v.currentTime-part.a,0,part.z-part.a):0,
   playing:!!part&&ready&&!v.paused&&!v.ended}
 }
 function chain(){
  const part=byId.get(cur?.id)
  if(!part)throw Error('没有定位到入选片段')
  stopCut();silence()
  if(v.currentTime<part.a||v.currentTime>=part.z-.001)jump(part.a)
  runningCut=db.sequence.slice(parts.indexOf(part)+1);$('preview').textContent='■ 停止连播'
  prepareNext(null)
 }
 const saving=()=>writing||queued>0
 window.roughMusic={stop,pause,paint,tick,status,view,seek,chain,silence,saving,
  dirty:()=>saving()||!!scrub||!!editing,positioned:()=>byId.has(cur?.id)}
 window.addEventListener('pagehide',stop)
})()
