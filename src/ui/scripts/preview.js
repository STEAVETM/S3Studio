// One playback controller per fine workspace. Status/requests are serialized
// so a late poll cannot overwrite the next render or a newer edit.
;(()=>{
'use strict'
const Hz=60
function create({api,key,stamp,toast,get,button}){
 const load=S3PreviewLoad.create(),el=id=>document.getElementById(id)
 const host=el('fePressure'),task=el('previewTask'),cancel=el('previewCancel')
 const scale=el('fePreviewScale')
 let divisor=Number(scale.value)
 const legend='实时压力  绿 · 低　黄 · 中　红 · 高　亮绿 · 已预渲染'
 const title='预渲染当前可见范围  Ctrl + Space 或 Ctrl + Enter\n'+legend
 let reader,revision='',ranges=[],job=null,serial=Promise.resolve(),lastProbe=0,seq=0
 let poll=0,primeTimer=0,lookTimer=0,enabled=false,pending=false,blocked=false
 let since=0,initial=0,lastPaint=0,previous=0,due=0
 function paint(){
  const {start,span}=get()
  if(enabled&&span>0)load.paint(host,start,span,ranges)
 }
 function taskInfo(){
  const running=job?.running,n=(job?.end||0)-(job?.start||0)
  task.hidden=!n&&!job?.error
  cancel.hidden=!running
  scale.disabled=!!running&&!job.auto
  button.title=running&&!job.auto?'在任务中查看或取消预渲染\n'+legend:title
  const percent=job&&n>0?Math.floor(100*job.done/n):0
  const label=job?.auto?'前向缓冲':'预渲染'
  task.dataset.progress=running?label+' '+percent+'%':''
  button.textContent=running&&!job.auto?'预渲染 '+percent+'%':'预渲染'
  if(task.hidden)return
  el('previewTitle').textContent='精剪 · '+label
  el('previewRange').textContent=stamp(job.start/Hz)+' – '+stamp(job.end/Hz)+'　'+job.done+' / '+n+' 帧'
  const progress=el('previewProgress')
  progress.max=Math.max(1,n);progress.value=job.done
  const elapsed=(performance.now()-since)/1000
  const seconds=Math.ceil(elapsed*(n-job.done)/Math.max(1,job.done-initial))
  const eta=elapsed>.5&&job.done>initial?'约 '+(seconds>=60?Math.floor(seconds/60)+' 分 ':'')+seconds%60+' 秒':'估算中…'
  el('previewEta').textContent=running?percent+'% · '+eta:job.error?'渲染失败':job.done===n?'已完成':'已取消 · '+percent+'%'
  el('previewIssue').hidden=!job.error
  el('previewIssue').textContent=job.error||''
 }
 function request(action,extra={}){
  const id=++seq,rev=revision
  clearTimeout(poll);pending=true
  const current=()=>seq===id&&rev===revision
  serial=serial.then(async()=>{
   if(!current())return
   try{
    const r=await api('preview',{action,revision:rev,divisor,...extra})
    if(!current())return
    if(r.revision!==rev)throw Error('精剪版本已变化')
    const began=action==='start'||!job
    if(began){since=performance.now();initial=r.done}
    const finished=job?.running&&!r.running||action==='start'&&!r.running
    job=r;ranges=r.ranges
    reader?.update(rev,ranges)
    if(enabled&&!get().playing)reader?.prime(get().cursor)
    paint();taskInfo()
    if(r.running)poll=setTimeout(()=>request('status'),180)
    else if(r.error){blocked=true;if(!r.auto)toast(r.error)}
    else if(action!=='cancel'&&finished&&!r.auto&&r.done===r.end-r.start)toast('当前范围已预渲染')
   }catch(e){
    if(!current())return
    blocked=true
    job={...job,revision:rev,running:false,error:e.message,auto:extra.auto??job?.auto??false,
     start:extra.start??job?.start??0,end:extra.end??job?.end??0,done:action==='start'?0:job?.done||0}
    taskInfo()
    if(!job.auto&&action!=='status')toast(e.message)
   }finally{if(current())pending=false}
  })
  return serial
 }
 cancel.onclick=()=>{if(job?.running){blocked=true;request('cancel')}}
 function update(project){
  enabled=true
  load.update(project)
  reader??=S3PreviewReader.create(el('feOutput'),key,divisor)
  const rev=project.revision
  if(revision!==rev){
   revision=rev;ranges=[];job=null;blocked=false
   reader.update(rev,[]);taskInfo()
  }
  paint();request('status')
  idle()
 }
 function manual(){
  const {start,span,seconds,ok}=get()
  if(!ok||!enabled)return toast('请先完成当前编辑，再预渲染')
  const a=Math.max(0,Math.floor(start*Hz+1e-6)),b=Math.ceil(Math.min(seconds,start+span)*Hz-1e-6)
  if(b<=a)return toast('可见范围内没有可渲染的画面')
  if(job?.running&&!job.auto&&job.start===a&&job.end===b){el('manage').click();return}
  blocked=false
  toast('正在预渲染 '+stamp(a/Hz)+' – '+stamp(b/Hz)+'，可在「任务」查看进度')
  request('start',{start:a,end:b,auto:false})
 }
 function look(){
  if(!enabled||blocked||pending||job?.running)return
  const {cursor,seconds,ok,playing}=get()
  if(!ok||!seconds)return
  // Leave the easy parts on the native video path. Start with upcoming
  // effects instead of continuously writing a copy of the entire recording.
  const end=Math.min(seconds,cursor+5)
  let t=cursor+(playing ? .35 : 0)
  for(const [a,b] of [...ranges,[Infinity,Infinity]]){
   if(t>=end)return
   if(t>=b/Hz)continue
   const hit=load.hot(t,Math.min(end,a/Hz))
   if(hit){
    const first=Math.floor(hit[0]*Hz+1e-6)
    const stop=Math.min(a,Math.ceil(seconds*Hz-1e-6),first+120,Math.ceil(hit[1]*Hz-1e-6)+6)
    if(first<stop)request('start',{start:first,end:stop,auto:true})
    return
   }
   t=b/Hz
  }
 }
 function idle(){
  clearTimeout(primeTimer);clearTimeout(lookTimer)
  if(!enabled)return
  primeTimer=setTimeout(()=>{if(enabled&&!get().playing)reader?.prime(get().cursor)},65)
  lookTimer=setTimeout(look,850)
 }
 function reset(){
  load.reset();due=previous=lastProbe=0
  el('fePreviewRate').textContent=''
 }
 function tick(now){
  if(now+.65<due)return null
  const period=1000/load.fps()
  // Schedule on a fixed grid. Using the raw rAF time as the presentation
  // time makes a 165 Hz screen repeat then skip cached 60 Hz frames.
  const pts=due?due+Math.max(0,Math.floor((now-due)/period))*period:now
  due=pts+period
  return pts
 }
 function sample(t,now,cost,hit){
  const old=load.level(t),fps=load.fps()
  if(previous)load.sample(t,now-previous,cost,hit)
  previous=now
  if(now-lastProbe>550){lastProbe=now;look()}
  if(old!==load.level(t)||now-lastPaint>1000){lastPaint=now;paint()}
  if(fps!==load.fps())due=now+1000/load.fps()
  const label=(hit?'缓存 · ':'回放 · ')+load.fps()+' fps'
  if(el('fePreviewRate').textContent!==label)el('fePreviewRate').textContent=label
 }
 function show(t,play){
  if(play&&ranges.length&&reader)return reader.show(t)
  reader?.hide()
  return false
 }
 function close(){
  enabled=false
  clearTimeout(primeTimer);clearTimeout(lookTimer)
  if(job?.running&&job.auto)request('cancel')
  reader?.release();reader=null
  reset()
 }
 scale.onchange=()=>{
  if(!enabled||divisor===Number(scale.value))return
  divisor=Number(scale.value)
  reader?.release()
  reader=S3PreviewReader.create(el('feOutput'),key,divisor)
  ranges=[];job=null;blocked=false
  reset();paint();taskInfo();request('status');idle()
 }
 return {update,paint,idle,manual,show,tick,sample,reset,close,width:()=>1920/divisor}
}
window.S3Preview={create}
})()
