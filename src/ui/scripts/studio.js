const durationOf=j=>j?.meta.duration||j?.progress||0
let clientConfig,lastProject='',proposalSig='',selectionScope=0
function welcome(){
 return '<div class="clapper"><svg width="48" height="42" viewBox="0 0 48 42" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="10" width="42" height="29" rx="3"/><path d="M9 5h30M14 1h20M21 18l10 6-10 6z"/></svg></div><strong>开始剪辑</strong><p>'+(db.watch?'正在等待下一份 OBS 录像':'从素材库选入片段，或导入对局录像自动选片')+'</p><div class="row start"><button class="strong" onclick="event.stopPropagation();$(\'openShared\').click()">素材库</button><button onclick="event.stopPropagation();$(\'import\').click()">导入录像</button><button onclick="event.stopPropagation();$(\'fineMode\').click()">直接精剪</button></div>'
}
function refreshBinTimes(){
 for(const label of $('files').querySelectorAll('[data-bin-time]')){
  const eta=jobs(+label.parentElement.dataset.job)?.eta
  label.hidden=!eta
  if(eta){
   const line=eta.stage+' · '+taskEta(eta,true)
   if(label.textContent!==line)label.textContent=line
   label.title=taskEta(eta)
  }
 }
}
function updateStudio(){
 window.roughMusic?.status()
 window.fine?.status?.(db.fineVersion,db.editRevision,db.mediaRevision)
 $('agent').textContent=(db.autopilot?'Agent · 全权':db.agents?'Agent · 协作':'Agent')+(db.pending.length?' · '+db.pending.length:'')
 $('agent').classList.toggle('authorized',!!db.autopilot)
 $('agent').classList.toggle('connected',!!db.agents&&!db.autopilot)
 $('revoke').hidden=!db.agents
 $('hot').textContent=db.hotkey?'Ctrl + Alt + F9':db.jobs.some(j=>j.status==='录制中')?'热键占用':''
 $('restoreOBS').disabled=!db.canRestoreOBS
 if($('agents').open)renderProposals()
 if(mode==='fine')return
 const proj=[mode,db.catalog,scope,job?.id,matchFilter,Math.floor(job?.progress||0)].join('-')
 if(proj===lastProject){refreshBinTimes();return}
 lastProject=proj
 $('files').innerHTML=db.jobs.map(j=>{
  const active=j.id===scope
  const hint=esc(j.name+(j.defaultName?'（'+j.defaultName+'）':''))+' · '+(active?'点击取消筛选':'点击筛选片段')+' · 右键打开录像菜单'
  return '<button data-job="'+j.id+'" class="bin '+(active?'selected':'')+'" aria-haspopup="menu" aria-controls="recordingMenu" aria-expanded="'+(menuJob===j.id)+'" aria-pressed="'+active+'" title="'+hint+'"><div class="row"><span class="caption flex">'+(j.id===job?.id?'▸　':'　　')+esc(j.name)+'</span>'+archiveBadge(j)+'</div><small>'+esc(j.status)+'　'+recordingTime(durationOf(j))+'　'+j.num+' 组</small><small data-bin-time hidden></small></button>'
 }).join('')||'<div class="hint" id="archiveHint">'+esc(window.archiveHint||'分析的录像会全部入库，原文件保留。')+'</div>'
 refreshBinTimes()
 if(mode==='cut'){
  $('matches').replaceChildren();$('matchN').textContent=''
  if(!job&&!ready)message(welcome())
  return
 }
 const matches=job?.matches||[]
 $('matchN').textContent=matches.filter(m=>!m.suspect).length+' 局'
 function match(m){return '<button class="match '+(matchFilter===m.b?'selected':'')+'" data-b="'+m.b+'"><span class="row spread"><b>'+(m.suspect?'疑似短段':'第 '+pad(m.number)+' 局')+'</b><time>'+tc(m.a).split('.')[0]+' – '+(m.closed?tc(m.z).split('.')[0]:'…')+'</time></span><small>'+m.kills+' 击倒　'+m.multi+' 连杀　'+m.stars+' 标星　'+m.kept+' 入选</small></button>'}
 $('matches').innerHTML=job?'<button data-b="all" class="flat '+(matchFilter===null?'on':'')+'">本片全部</button>'+matches.filter(x=>!x.suspect).map(match).join('')+matches.filter(x=>x.suspect).map(match).join('')+
 (db.clips.some(x=>x.job===job.id&&!x.b)?'<button class="flat '+(matchFilter===0?'on':'')+'" data-b="0">局外 / 未分局</button>':''):'<div class="hint">识别后可按局查看击倒、连杀和手动标星。</div>'
 if(!job&&!ready)message(welcome())
}
$('files').onclick=e=>{
 const id=+e.target.closest('[data-job]')?.dataset.job
 if(id)filterRecording(scope===id?0:id)
}
$('matches').onclick=e=>{
 const id=e.target.closest('[data-b]')?.dataset.b
 if(!job||id===undefined)return
 resetFilters();scope=job.id;$('source').value=String(scope);matchFilter=id==='all'?null:+id
 const m=job.matches.find(m=>m.b===matchFilter)
 stopCut();cur=null;held=null;whole=true
 customWindow=m&&m.z>m.a?{job:job.id,a:m.a,z:m.z}:null
 list();describe(true);source(job,m?.a||0)
}
let sequenceCatalog=null,sequenceNodes=new Map(),chosenNode=null
function paintStudio(){
 updateStudio()
 if(mode==='fine')return
 paintTimeline()
 window.roughMusic?.paint()
 if(sequenceCatalog!==db.catalog){
 sequenceCatalog=db.catalog
 const seq=db.sequence.map(clip).filter(Boolean)
 $('sumTime').textContent=seq.length+' 段　'+timelineFrames.stamp(seq.reduce((n,x)=>n+x.z-x.a,0))
 $('preview').disabled=!seq.length
 $('savePicks').disabled=!seq.length
 $('sequence').innerHTML=seq.map((x,i)=>'<div class="stripclip '+(cur?.id===x.id?'chosen':'')+'" data-id="'+x.id+'"><button data-move="-1" aria-label="左移" '+(!i?'disabled':'')+'>‹</button><button class="clipjump" title="'+esc(x.choice.note||x.choice.reason||tc(x.first))+'">'+pad(i+1)+'　'+title(x)+' · '+(x.z-x.a).toFixed(1)+'s</button><button data-move="1" aria-label="右移" '+(i===seq.length-1?'disabled':'')+'>›</button></div>').join('')||'<span class="hint">按 S 入选片段，使用左右按钮调整顺序</span>'
 sequenceNodes=new Map(Array.from($('sequence').children,n=>[+n.dataset.id,n]))
 chosenNode=null
 }
 const active=sequenceNodes.get(cur?.id)
 if(active!==chosenNode){
  chosenNode?.classList.remove('chosen');active?.classList.add('chosen');chosenNode=active
  if(mode==='cut')active?.scrollIntoView({block:'nearest',inline:'nearest'})
 }
}
function showClip(x,chain=false){
 if(!x)return
 if(scope&&scope!==x.job){scope=x.job;$('source').value=String(scope)}
 resetFilters();if(mode==='cut'&&x.choice.state==='keep')filter=keptFilter
 openClip(x,chain,chain)
}
$('sequence').onclick=async e=>{
 const id=+e.target.closest('[data-id]')?.dataset.id
 if(!id)return
 const d=+e.target.dataset.move
 if(!d)return showClip(clip(id))
 const ids=[...db.sequence],i=ids.indexOf(id)
 if(i<0||!ids[i+d])return
 stopCut();ids.splice(i,1);ids.splice(i+d,0,id)
 await post('reorder',{ids})
 $('sequence').querySelector('[data-id="'+id+'"]')?.scrollIntoView({block:'nearest',inline:'nearest'})
}
let standby=null,preloadTimer=0
function releaseNext(){
 clearTimeout(preloadTimer)
 if(!standby)return
 const el=standby.el;standby=null
 el.onloadedmetadata=el.onerror=null;el.pause();el.removeAttribute('src');el.load();el.remove()
}
function stopCut(){runningCut=null;releaseNext();window.roughMusic?.pause();$('preview').textContent='▶ 连播入选'}
function prepareNext(recycle){
 const next=clip(runningCut?.[0])
 if(!next){
  if(recycle){standby={el:recycle};releaseNext()}
  return
 }
 const el=recycle||document.createElement('video')
 el.muted=true;el.playsInline=true;el.preload='auto'
 el.removeAttribute('id');el.style.visibility='hidden'
 el.onerror=el.onloadedmetadata=null
 if(!recycle){attachPlayer(el);$('screen').prepend(el)}
 const item=standby={el,id:next.id,a:next.a,job:next.job}
 const seek=()=>{if(item===standby)el.currentTime=item.a}
 const url='/video?job='+next.job+'&key='+key+'&limit=0&deck=2'
 preloadTimer=setTimeout(()=>{
  if(item!==standby)return
  if(recycle&&+new URL(el.src).searchParams.get('job')===next.job&&el.readyState>=1)seek()
  else{el.onloadedmetadata=seek;el.src=url;el.load()}
 },Math.min(180,Math.max(0,(cur.z-Math.max(cur.a,v.currentTime))*1000-800)))
}
function nextCut(){
 if(!runningCut)return
 const x=clip(runningCut.shift())
 if(!x){stopCut();return}
 const pre=standby
 if(pre&&pre.id===x.id&&pre.a===x.a&&pre.el.readyState>=2&&!pre.el.seeking&&Math.abs(pre.el.currentTime-x.a)<.025){
  const prev=v
  window.livePlayback?.detach()
  standby=null;cancelAnimationFrame(clock);++loadId
  prev.pause();prev.onloadedmetadata=prev.onerror=null;prev.removeAttribute('id')
  v=pre.el;v.onloadedmetadata=null;v.id='v';v.muted=prev.muted;v.volume=prev.volume
  cur=x;job=jobs(x.job);whole=false;held=null;customWindow=null
  videoSpan=job.meta.duration;currentSrc=job.id+'-final';ready=true;loading=false
  v.style.visibility='';prev.style.visibility='hidden'
  v.play().catch(()=>{if(cur===x){stopCut();toast('连播暂停，请检查原片编码')}})
  if(scope&&scope!==x.job){scope=x.job;$('source').value=String(scope);list(true)}
  else renderCards(true,true)
  describe(true);prepareNext(prev)
 }else{
  releaseNext();showClip(x,true);prepareNext(null)
 }
}
window.addEventListener('pagehide',stopCut)
bind('preview',()=>{
 if(runningCut){stopCut();v.pause();return}
 if(db.sequence.some(i=>jobs(clip(i).job).status!=='已完成'))return toast('请等待分析完成')
 runningCut=[...db.sequence];$('preview').textContent='■ 停止连播';nextCut()
})
let returnTime=null
function leaveSource(){
 if(mode==='fine')return
 returnTime=ready?{id:job?.id,t:v.currentTime}:null
 stopCut();window.roughMusic?.stop()
 window.livePlayback?.detach()
 ++loadId;cancelAnimationFrame(clock)
 v.pause();v.onloadedmetadata=v.onerror=null
 ready=loading=false;currentSrc='';videoSpan=0
 v.removeAttribute('src');v.load()
}
$('fineMode').addEventListener('click',leaveSource)
function markWorkspace(current){
 for(const id of ['selectMode','cutMode','fineMode']){
  $(id).classList.toggle('active',id===current)
  $(id).setAttribute('aria-pressed',String(id===current))
 }
}
function workspace(cut){
 const fromFine=mode==='fine'
 if(fromFine&&!window.fine?.canLeave())return false
 if(mode==='select')selectionScope=scope
 window.fine?.close()
 stopCut();v.pause();window.roughMusic?.stop()
 mode=cut?'cut':'select';document.body.classList.toggle('cut',cut)
 markWorkspace(cut?'cutMode':'selectMode')
 scope=!cut&&jobs(selectionScope)?selectionScope:0
 $('source').value=String(scope);resetFilters();filter=cut?keptFilter:0;list()
 if(cut&&db.sequence.length)openClip(clip(db.sequence[0]))
 else if(scope&&job?.id!==scope)openClip(shown[0]||null)
 else if(!cut&&shown.length&&!cur)openClip(shown[0])
 else{
  describe()
  if(fromFine&&job)source(job,returnTime?.id===job.id?returnTime.t:cur?.a||0)
 }
 if(cut&&!db.sequence.length)toast('在选片区按 S 入选镜头，或采纳 Agent 提案')
 return true
}
bind('selectMode',()=>workspace(false));bind('cutMode',()=>workspace(true))
function report(){
 $('obsReport').textContent=(db.watch?'监控中　':'监控已停　')+db.folder
 checkFormat()
}
let checkingFormat=0
async function checkFormat(){
 const seq=++checkingFormat
 $('obsDetected').textContent='正在读取录制格式…'
 $('obsAdvice').textContent=''
 const a=await api('obsCompatibility').catch(()=>({format:'未读到设置',support:'unknown'}))
 if(checkingFormat!==seq)return
 $('obsDetected').textContent='本机 OBS　·　'+a.format
 $('obsAdvice').dataset.support=a.support
 $('obsAdvice').textContent=({
  live:'该封装支持连续回看。录制前请确认视频和音频编码。',
  codec:'当前编码可能无法连续回看。请改用 H.264 视频和 AAC 音频。',
  after:'当前格式建议停录后再剪辑。需要连续回看时，请切换录制格式。',
  unknown:'没有读到标准录制配置。请先安装并启动 OBS Studio，保存输出设置后重新检测，或在录制设置中手动选目录。'
 })[a.support]
}
bind('obsRecheck',checkFormat)
bind('adapt',()=>{report();$('obsSetup').showModal()})
bind('copyOBSSite',()=>window.desktop.copy('https://obsproject.com/download',$('copyOBSSite')))
bind('existing',async()=>{
 $('existing').disabled=true
 $('obsReport').textContent='正在读取本机 OBS 的录制目录…'
 try{await post('provision',{mode:'existing'});report()}
 catch(e){$('obsReport').textContent=e.message}
 finally{$('existing').disabled=false}
})
bind('restoreOBS',async()=>{await post('restoreOBS');report()})
function renderProposals(){
 const stamp=JSON.stringify(db.pending.map(x=>x.uid))
 if(stamp===proposalSig)return
 proposalSig=stamp
 $('proposals').innerHTML=db.pending.map(p=>'<div class="draft"><b>'+esc(p.title)+'</b>'+p.items.map((y,i)=>{
  const x=clip(y.id)
  return '<div class="draftline"><button data-peek="'+y.id+'">'+pad(i+1)+' '+(x?title(x):'已变化')+'</button><time>'+tc(y.a)+' – '+tc(y.z)+'</time><span>'+esc(y.reason)+'</span></div>'
 }).join('')+'<p class="soft">采纳会应用以上入出点和顺序，保留其他入选镜头在尾部。</p><div class="row"><button class="strong" data-yes="'+p.uid+'">采纳</button><button data-no="'+p.uid+'">拒绝</button></div></div>').join('')||'<p class="soft">暂无待审提案</p>'
}
$('proposals').onclick=async e=>{
 let d=e.target.dataset
 if(d.peek){$('agents').close();if(mode==='fine')workspace(false);showClip(clip(+d.peek));return}
 if(d.yes||d.no){
  try{await post('resolve',{uid:d.yes||d.no,accept:!!d.yes});if(d.yes){$('agents').close();workspace(true)}}
  catch(e){$('proposals').insertAdjacentHTML('afterbegin','<p class="warning">'+esc(e.message)+'</p>')}
 }
}
let accessBusy=false
function syncAccess(){
 if(accessBusy)return
 $('allow').checked=!!db.agents
 $('frames').checked=!!db.frames;$('sharedAccess').checked=!!db.shared;$('full').checked=!!db.autopilot
 $('frames').disabled=$('sharedAccess').disabled=$('full').disabled=!db.agents
 $('accessState').textContent=(db.autopilot?'全权剪辑':db.agents?(db.frames?'协作与画面':'只读与提案'):'未开放')+(db.shared?' · 素材库':'')
 $('accessState').className=db.autopilot?'warning':db.agents?'green':'soft'
}
bind('agent',async()=>{
 $('accessError').textContent='';syncAccess()
 renderProposals();$('agents').showModal()
 $('copy').disabled=true;$('snippet').value='正在读取配置…'
 try{clientConfig=await api('clientConfig');$('format').onchange();$('copy').disabled=false}
 catch(e){$('accessError').textContent=e.message;$('snippet').value=''}
})
$('format').onchange=()=>{if(clientConfig)$('snippet').value=clientConfig[$('format').value]}
async function setAccess(revoke=false){
 if(accessBusy)return
 const agents=!revoke&&$('allow').checked
 if(!agents)$('frames').checked=$('sharedAccess').checked=$('full').checked=false
 accessBusy=true;$('accessError').textContent='';$('revoke').disabled=true
 $('allow').disabled=$('frames').disabled=$('sharedAccess').disabled=$('full').disabled=true
 try{
  if(!$('full').checked)window.desktop?.cancelCommand()
  await post('access',{agents,frames:$('frames').checked,shared:$('sharedAccess').checked,full:$('full').checked})
  if(revoke)toast('已关闭本窗口 Agent 权限')
 }catch(e){$('accessError').textContent=e.message;if(revoke)toast(e.message);await refresh(true)}
 finally{accessBusy=false;$('allow').disabled=$('revoke').disabled=false;syncAccess()}
}
$('allow').onchange=$('frames').onchange=$('sharedAccess').onchange=$('full').onchange=()=>setAccess()
bind('revoke',()=>setAccess(true))
bind('copy',()=>window.desktop.copy($('snippet').value,$('copy')))
window.addEventListener('resize',()=>{if(!closed&&db.sequence)paintStudio()})
