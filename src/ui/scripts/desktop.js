/* Desktop project identity, local drafts and acknowledged window commands.
   Each page is pinned to the first instance and project that answered /state. */
;(()=>{
'use strict'
let instance='',projectId='',online=false,scanning=false,manualBackup=false,backupInfo=null
let scanTimer=0,scanSignature='',viewTimer=0,viewDue=0,viewKey='',lastSeq=0,active=null,delivery=null,reporting=false
const notes=new Map()
let noteSession=null
const buttons=new WeakMap()
const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms))
const label={select:'选片',rough:'粗剪',fine:'精剪'}
const currentWorkspace=()=>mode==='cut'?'rough':mode
const finite=n=>Number.isFinite(n)&&n>=0
const getView=()=>{
 const workspace=currentWorkspace()
 let state=workspace==='fine'?window.fine.view():workspace==='rough'?window.roughMusic.view():{job:job?.id,time:ready?v.currentTime:0,playing:ready&&!v.paused&&!v.ended}
 return {workspace,job:state.job??null,time:finite(state.time)?Math.round(state.time*1e6)/1e6:0,playing:!!state.playing}
}
function dirty(){
 return notes.size>0||manualBackup||!!window.fine?.dirty()||!!window.roughMusic?.dirty()||!!window.sharedLibrary?.dirty()||!!window.S3Cover?.dirty()
}
function updateSave(){
 const edited=dirty()
 $('projectBadge').classList.toggle('unsaved',edited)
 $('saveStatus').textContent=manualBackup?'正在生成备份…':edited?'有未提交的调整':'更改自动保存到本机'
 $('projectBadge').title=(db.project?.name||'工程')+' · '+$('saveStatus').textContent+' · 点击查看位置和备份'
 $('noteBtn').textContent=notes.has(cur?.id)?'保存 *':'保存'
}
function note(c){return notes.get(c?.id)?.value}
$('note').addEventListener('focus',()=>{noteSession={id:cur?.id,revision:db.editRevision}})
$('note').addEventListener('input',()=>{
 if(!cur)return
 const value=$('note').value
 if(value===(cur.choice.note||''))notes.delete(cur.id)
 else notes.set(cur.id,{revision:notes.get(cur.id)?.revision||(noteSession?.id===cur.id?noteSession.revision:db.editRevision),value})
 updateSave()
})
async function saveNote(c=cur,quiet=false){
 if(!c)return
 const item=notes.get(c.id)
 if(!item)return
 let revision=item.revision
 if(revision!==db.editRevision){
  const current=clip(c.id)
  if(!current)throw Error('原片段已变化，未提交的备注仍保留在当前窗口')
  const confirmed=confirm('工程版本已变化。将这条备注写到最新版本？\n\n当前备注　'+(current.choice.note||'（空）')+'\n本地备注　'+item.value)
  if(!confirmed)throw Error('本地备注已保留，未修改工程')
  revision=db.editRevision
 }
 await post('edit',{id:c.id,job:c.job,note:item.value,revision},quiet?'':'备注已保存')
 if(notes.get(c.id)===item)notes.delete(c.id)
 if(cur?.id===c.id)noteSession={id:c.id,revision:db.editRevision}
 updateSave()
}
function draftList(){
 const box=$('localDrafts')
 box.hidden=!notes.size;box.replaceChildren()
 if(!notes.size)return
 const title=document.createElement('strong')
 title.textContent='未提交的本地备注 · '+notes.size;box.append(title)
 for(const [id,item] of notes){
  const row=document.createElement('div'),note=document.createElement('span'),c=clip(id)
  row.className='row';note.className='flex'
  note.textContent=(c?'#'+id+' · '+tc(c.first):'#'+id+' · 原片段已变更')+'　'+(item.value||'清空备注')
  row.append(note)
  function action(text,handler){
   const button=document.createElement('button');button.textContent=text
   button.onclick=async()=>{try{await handler(button);draftList();updateSave()}catch(e){issue(e)}}
   row.append(button)
  }
  if(item.value)action('复制',b=>copy(item.value,b))
  if(c)action('保存',()=>saveNote(c,true))
  action('放弃',()=>{if(confirm('放弃这条未提交的备注？')){notes.delete(id);if(cur?.id===id)$('note').value=cur.choice.note||''}})
  box.append(row)
 }
}
async function copy(value,button){
 if(!value)throw Error('该内容尚未就绪')
 let copied=false
 try{await navigator.clipboard.writeText(value);copied=true}catch{
  const host=document.querySelector('dialog[open]')||document.body
  const input=document.createElement('textarea');input.className='clipboardHelper';input.value=value
  host.append(input);input.select()
  try{copied=document.execCommand('copy')}finally{input.remove()}
 }
 if(!copied)throw Error('无法复制到剪贴板，请手动选择文字复制')
 if(button&&button!==$('copyInstance')){
  const old=buttons.get(button)
  clearTimeout(old?.timer)
  const original=old?.original||button.textContent
  button.textContent='已复制'
  buttons.set(button,{original,timer:setTimeout(()=>{button.textContent=original;buttons.delete(button)},1450)})
 }else toast('已复制此窗口的实例 ID')
}
function offline(expired=false){
 if(closed)return
 online=false;cancelCommand()
 $('engineNotice').hidden=false
 $('engineNotice').textContent=expired?'当前窗口的工程连接已失效，请从工程中心重新打开。':'工程连接中断，正在重试…'
}
function accepts(data){
 const id=data.instanceId,project=data.project
 if(!id||!project?.id||instance&&(id!==instance||project.id!==projectId)){offline(true);return false}
 return true
}
function identity(data){
 const project=data.project
 if(instance&&projectId===project.id&&$('projectName').textContent===project.name)return
 instance=data.instanceId;projectId=project.id
 document.title=project.name+' · S3 Studio 2'
 for(const id of ['projectName','projectHeading','agentProject'])$(id).textContent=project.name
 for(const id of ['projectInstance','agentInstance'])$(id).textContent=instance
 $('shortInstance').textContent=instance.slice(0,8)
 $('copyInstance').title='窗口实例 ID　'+instance+'　点击复制完整 ID'
 $('projectFile').textContent=project.path
 $('projectHome').textContent=project.home
}
function showMissing(list){
 $('missingBadge').hidden=!list.length
 $('missingBadge').textContent='素材缺失 '+list.length
 $('missingStatus').textContent=list.length?'素材缺失 · '+list.length+' 份文件不存在、已变化或无法读取':'已登记素材均可访问'
 $('missingStatus').className=list.length?'warning':'green'
 const box=$('missingList')
 box.replaceChildren()
 // Render only as many rows as the user opens, even in projects with thousands of missing sources.
 let start=0
 function more(){
  for(const m of list.slice(start,start+60)){
   const row=document.createElement('div'),name=document.createElement('span'),why=document.createElement('small'),path=document.createElement('code')
   name.textContent=m.name||m.id;why.textContent=m.reason||'文件失联';path.textContent=m.path||''
   row.append(name,why,path);box.append(row)
  }
  start+=60
  if(start<list.length){
   const next=document.createElement('button')
   next.textContent='继续查看剩余 '+(list.length-start)+' 项'
   next.onclick=()=>{next.remove();more()};box.append(next)
  }
 }
 more()
}
async function projectInfo(){
 if(scanning||!online||closed)return
 scanning=true;$('scanMedia').disabled=true;$('missingStatus').textContent='正在核对本地素材…'
 try{
  const info=await api('projectInfo')
  if(!accepts(info)||closed)return
  showMissing(info.missing||[])
 }catch(e){$('missingStatus').textContent=e.message;$('missingStatus').className='warning'}
 finally{scanning=false;$('scanMedia').disabled=false}
}
function openProject(){
 $('projectError').textContent=''
 updateSave();draftList()
 $('projectDialog').showModal()
 clearTimeout(scanTimer);projectInfo()
}
function center(){
 if(window.chrome?.webview)window.chrome.webview.postMessage('projectCenter')
 else toast('请使用桌面启动器打开工程中心')
}
function issue(e){
 if($('projectDialog').open)$('projectError').textContent=e.message
 else toast(e.message)
}
async function backup(){
 if(manualBackup||closed)return
 if(!online)return issue(Error('工程连接尚未恢复'))
 $('projectError').textContent=''
 try{
  if(window.fine.dirty()||window.roughMusic.dirty())throw Error('请先完成正在编辑的参数或解决版本冲突，再保存备份')
  for(const id of [...notes.keys()]){
   if(!clip(id))throw Error('存在已失去原片段的本地备注，请先处理后备份')
   await saveNote(clip(id),true)
  }
  manualBackup=true
  $('makeBackup').disabled=$('quickBackup').disabled=true
  updateSave();draftList()
  backupInfo=await api('backup')
  $('backupResult').hidden=false
  $('backupResult').textContent='备份已保存　'+backupInfo.path
  if(!$('projectDialog').open)toast('已保存工程备份 · '+backupInfo.path)
 }catch(e){issue(e)}
 finally{
  manualBackup=false;$('makeBackup').disabled=$('quickBackup').disabled=false
  updateSave()
 }
}
async function quit(){
 if(closed)return
 try{
  if(db.render?.status==='running')throw Error('请等待成片导出完成，或先取消渲染')
  if(window.sharedExport?.busy())throw Error('请等待素材库导出完成，或先在素材库取消导出')
  if(manualBackup||window.fine.saving()||window.roughMusic.saving())throw Error('请等待正在保存的修改完成')
  const busy=db.jobs.some(j=>['录制中','识别中','排队','校准中','等封装'].includes(j.status))
  const archiving=db.jobs.some(j=>['queued','copying'].includes(j.meta.archive?.status))
  const reasons=[dirty()?'本窗口中尚未提交的调整会丢失。':'',busy?'当前工程的监控和分析会停止，OBS 仍将继续录制。':'',archiving?'未完成的录像入库会在下次打开工程时重试。':''].filter(Boolean)
  if(reasons.length&&!confirm(reasons.join('\n')+'\n关闭当前工程？'))return
  cancelCommand();closed=true
  stopCut();v.pause();window.roughMusic.stop();window.fine.pause()
  await api('shutdown')
  clearInterval(viewTimer);clearTimeout(scanTimer)
  window.fine.close();v.removeAttribute('src');v.load()
  document.querySelector('main').innerHTML='<div class="empty">工程已关闭，可以关闭此窗口。</div>'
  $('projectDialog').close()
 }catch(e){closed=false;issue(e)}
}
for(const id of ['projectCenter','projectCenterNew'])bind(id,center)
for(const id of ['quickBackup','makeBackup'])bind(id,backup)
for(const id of ['quit','closeProject'])bind(id,quit)
bind('projectBadge',openProject)
bind('showProject',async()=>{try{await api('showProject')}catch(e){issue(e)}})
bind('copyProjectPath',()=>copy(db.project?.path,$('copyProjectPath')))
bind('scanMedia',projectInfo)
bind('copyInstance',()=>copy(instance,$('copyInstance')))
for(const b of document.querySelectorAll('.copyID'))b.onclick=()=>copy(instance,b).catch(issue)
bind('copyTarget',()=>copy('请通过 S3 Studio 桌面 MCP 先列出已开放的实例，再用 attach_instance 绑定实例 ID '+instance+'，读取 get_context 确认后仅操作该窗口。如果实例不可用，请停止。',$('copyTarget')))
bind('dock',()=>copy(db.dockUrl,$('dock')))
document.addEventListener('keydown',e=>{
 if(!closed&&!S3Keys.writing(e)&&(e.ctrlKey||e.metaKey)&&!e.altKey&&e.key.toLowerCase()==='s'){
  e.preventDefault()
  if(!e.repeat&&!document.querySelector('dialog[open]:not(#projectDialog)'))backup()
 }
})


/* Commands are acknowledged only after the requested media has actually been
   positioned. A retry of the same seq repeats the report, never the action. */
function cancelCommand(reason='当前窗口已撤销控制权限'){
 if(active)active.cancelled=reason
}
function guard(ticket){
 if(ticket.cancelled)throw Error(ticket.cancelled)
 if(closed||!online||!db.agents||!db.autopilot||accessBusy)throw Error('本窗口未开放全权控制')
 if(drag||windowDrag||starBusy||window.fine.dirty()||window.roughMusic.dirty()||notes.size||
  document.querySelector('dialog[open]:not(#agents):not(#projectDialog)'))throw Error('用户正在操作或有未提交的调整，请稍后重试')
}
async function until(ticket,examine,message){
 const end=performance.now()+8000
 while(true){
  guard(ticket)
  if(examine())return
  if(performance.now()>end)throw Error(message)
  await wait(18)
 }
}
function validate(cmd){
 const target=cmd.workspace??currentWorkspace()
 if(!Object.hasOwn(label,target))throw Error('未知工作区')
 if(cmd.job!=null&&(cmd.workspace!=='select'||!jobs(cmd.job)))throw Error('录像不在当前工程中，或命令未指定选片工作区')
 if(cmd.time!=null&&!finite(cmd.time))throw Error('播放时间无效')
 if(cmd.transport!=null&&!['play','pause'].includes(cmd.transport))throw Error('未知播放命令')
 return target
}
function requireTime(t,duration,play){
 if(duration<=0)throw Error('没有可预览的素材')
 if(t!=null&&(t>duration+1e-6||play&&t>=duration))throw Error('定位时间超出范围，总时长 '+tc(duration))
}
async function controlSource(ticket,targetWorkspace){
 const {cmd}=ticket,t=cmd.time,wantsPlay=cmd.transport==='play',rough=targetWorkspace==='rough'
 const moving=targetWorkspace!==currentWorkspace()
 const target=rough?null:(jobs(cmd.job)||job||db.jobs[0])
 if(t!=null||wantsPlay){
  if(rough){
   const duration=db.sequence.reduce((d,id)=>{const x=clip(id);return d+x.z-x.a},0)
   requireTime(t,duration,wantsPlay)
  }else{
   if(!target)throw Error('当前无录像')
   const duration=durationOf(target)
   if(duration>0)requireTime(t,duration,wantsPlay)
  }
 }
 if(moving&&window.fine?.saving())throw Error('精剪正在保存，请稍候')
 if(moving){
  if(!workspace(rough))throw Error('尚有未保存的精剪调整')
  guard(ticket)
 }
 if(cmd.transport==='pause'||t!=null||cmd.job!=null){stopCut();v.pause();window.roughMusic.silence()}
 if(rough){
  window.roughMusic.paint()
  if(t!=null)window.roughMusic.seek(t)
  else if(wantsPlay&&!window.roughMusic.positioned())window.roughMusic.seek(0)
 }else if(target&&(cmd.job!=null||t!=null)){
  const same=target.id===job?.id&&cmd.job==null
  if(!same||!ready||t!=null&&(t<range()[0]||t>=range()[1])){
   scope=target.id;$('source').value=String(scope);resetFilters();openClip(null,false,false,t??0)
  }else if(t!=null)jump(t)
 }
 if(!job||!moving&&t==null&&!wantsPlay&&cmd.job==null)return
 if(rough&&!db.sequence.length)return
 const load=loadId,player=v
 await until(ticket,()=>{
  if(load!==loadId||player!==v)throw Error('当前录像已被切换')
  if(player.error||!ready&&!loading)throw Error('录像尚未就绪，或当前位置不可读取')
  return ready&&player.readyState>=2&&!player.seeking
 },'等待录像定位超时')
 const view=getView()
 if(t!=null&&Math.abs(view.time-t)>.05)throw Error('实际定位时间与请求不符')
 if(wantsPlay){
  if(rough)window.roughMusic.chain()
  else{
   const [a,z]=range()
   if(t==null&&(v.currentTime<a-.01||v.currentTime>=z-.01))jump(a)
  }
  let failure='',started=false
  player.play().then(()=>{started=true}).catch(e=>{failure=e.name==='NotAllowedError'?'请先在窗口内点击一次播放':'录像播放失败'})
  try{
   await until(ticket,()=>{
    if(failure)throw Error(failure)
    return started&&!v.paused&&v.readyState>=2
   },'等待播放超时')
  }catch(e){
   if(!ticket.cancelled){stopCut();v.pause()}
   throw e
  }
 }
}
async function execute(ticket){
 const cmd=ticket.cmd
 guard(ticket)
 const target=validate(cmd)
 if(target==='fine'){
  if(mode!=='fine'){leaveSource();await window.fine.open()}
  guard(ticket)
  await window.fine.prepareControl(cmd)
  await until(ticket,()=>window.fine.ready(),'精剪工程尚未就绪')
  const state=window.fine.view()
  if(cmd.time!=null||cmd.transport==='play')requireTime(cmd.time,state.duration,cmd.transport==='play')
  guard(ticket)
  window.fine.control(cmd)
  if(cmd.time!=null||cmd.transport==='play'){
   await until(ticket,()=>{
    const current=window.fine.view(true)
    if(current.error)throw Error('精剪素材离线或无法解码')
    if(cmd.transport==='play'&&!current.playing)return false
    return current.settled
   },'等待节目监视器就绪超时')
  }
 }else await controlSource(ticket,target)
 guard(ticket)
 if(currentWorkspace()!==target)throw Error('未能到达指定工作区')
}
async function run(cmd){
 const ticket=active={cmd,cancelled:''}
 let error=''
 try{await execute(ticket)}
 catch(e){error=String(e.message||'命令执行失败').slice(0,150)}
 finally{
  active=null
  const snapshot=getView()
  lastSeq=cmd.seq
  delivery={...snapshot,seq:lastSeq,...(error?{error}:{})}
  $('lastCommand').textContent='最近命令 #'+lastSeq+'　'+(error||label[snapshot.workspace]+' · '+tc(snapshot.time)+(snapshot.playing?' · 播放中':' · 已定位'))
  report()
 }
}
async function report(){
 if(closed||!online||!instance||reporting)return
 const now=performance.now(),ack=delivery
 const payload=ack||{...getView(),seq:lastSeq}
 const stamp=[payload.workspace,payload.job,payload.playing,Math.floor(payload.time*10)].join('|')
 if(!ack&&now<viewDue&&(stamp===viewKey||now<viewDue-950))return
 reporting=true
 try{
  await api('view',payload)
  if(ack&&delivery===ack)delivery=null
  viewDue=performance.now()+1450;viewKey=stamp
 }catch{
  // /state handles the offline indicator. Keep an unsent acknowledgement for retry.
 }finally{
  reporting=false
  if(delivery&&delivery!==ack)report()
 }
}
function receive(data){
 if(closed||!accepts(data))return
 identity(data);online=true;$('engineNotice').hidden=true
 document.documentElement.dataset.desktopReady='1'
 updateSave()
 const signature=[db.jobs.length,db.mediaRevision,db.tracks?.length].join('-')
 if(signature!==scanSignature){
  scanSignature=signature;clearTimeout(scanTimer);scanTimer=setTimeout(projectInfo,850)
 }
 if(!data.agents||!data.autopilot)cancelCommand()
 const cmd=data.command
 if(cmd&&Number.isSafeInteger(cmd.seq)&&cmd.seq>lastSeq&&!active&&!delivery)run(cmd)
 if(!viewTimer){
  viewTimer=setInterval(report,400)
  report()
 }
}
document.addEventListener('pointerdown',()=>{if(active)cancelCommand('用户已在窗口中接手')},true)
document.addEventListener('keydown',e=>{if(active&&!e.repeat)cancelCommand('用户已在窗口中接手')},true)
window.addEventListener('pagehide',()=>{clearInterval(viewTimer);clearTimeout(scanTimer);cancelCommand()})
window.desktop={accepts,receive,offline,dirty,copy,saveNote,note,cancelCommand,projectInfo}
})()

