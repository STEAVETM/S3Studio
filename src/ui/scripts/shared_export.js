/* 素材库的独立文件导出。提交时只发送用户核对过的素材版本。 */
;(()=>{
'use strict'
const el=id=>document.getElementById(id)
const ui=id=>el('sx'+id)
const dialog=document.createElement('dialog')
dialog.id='sharedExportDialog'
dialog.setAttribute('aria-labelledby','sxTitle')
const folder='<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><path d="M3 10V5h7l2 3h9v3M3 11h19l-3 8H3z"/></svg>'
dialog.innerHTML=
 '<div class="sxHead">'+folder+'<h2 id="sxTitle">导出素材到文件夹</h2>'+
 '<button type="button" id="sxClose" aria-label="关闭导出面板" title="关闭面板  Esc"><svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18"/></svg></button></div>'+
 '<div id="sxSetup">'+
  '<div class="sxBatch"><div class="sxLine"><h3 id="sxTotal"></h3><span id="sxTypes"></span></div>'+
   '<ol id="sxList" tabindex="0" aria-label="所选素材与导出范围"></ol>'+
   '<p id="sxRange">片段、整局按已保存的入出点导出，完整录像导出全长。</p></div>'+
  '<div class="sxSetupVideo"><h3 id="sxSettings">视频设置</h3>'+
   '<label for="sxSize">分辨率</label><select id="sxSize" aria-describedby="sxSizeHint">'+
    '<option value="source">保持原分辨率</option>'+
    '<option value="540">960 × 540</option><option value="720">1280 × 720</option>'+
    '<option value="1080">1920 × 1080</option><option value="1440">2560 × 1440</option>'+
    '<option value="2160">3840 × 2160</option></select>'+
   '<p id="sxSizeHint"></p>'+
   '<label for="sxFps">帧率</label><select id="sxFps" aria-describedby="sxFpsHint">'+
    '<option value="source">保持原帧率</option>'+
    '<option value="24000/1001">23.976 fps</option><option value="24">24 fps</option><option value="25">25 fps</option>'+
    '<option value="30000/1001">29.97 fps</option><option value="30">30 fps</option><option value="50">50 fps</option>'+
    '<option value="60000/1001">59.94 fps</option><option value="60">60 fps</option></select>'+
   '<p id="sxFpsHint"></p>'+
   '<div class="sxCodec"><strong id="sxFormat">MP4　H.264 + AAC</strong><p id="sxAudio">保留多条音轨</p>'+
    '<p id="sxCopy">图片和音频按原文件复制。</p></div>'+
  '</div></div>'+
 '<div id="sxTask" hidden>'+
  '<div class="sxLine"><h3 id="sxState" role="status"></h3><span id="sxPercent"></span></div>'+
  '<progress id="sxProgress" max="100" value="0" aria-label="素材导出进度"></progress>'+
  '<div class="taskEta" id="sxEta" hidden></div>'+
  '<div class="sxLine"><span id="sxName"></span><span id="sxDone"></span></div>'+
  '<p id="sxTaskError" role="alert" hidden></p>'+
  '<div id="sxLocation">'+folder+'<div><span>输出文件夹</span><div id="sxFolder"></div></div>'+
   '<button type="button" id="sxOpen">打开文件夹</button></div>'+
  '<p id="sxKeep">收起后仍会继续导出。请保持窗口开启。</p></div>'+
 '<div id="sxWarning" hidden><span id="sxError" role="alert"></span><button type="button" id="sxRetry">重新连接</button></div>'+
 '<div class="sxFoot"><span id="sxInfo" role="status"></span>'+
  '<button type="button" id="sxCancel">取消导出</button><button type="button" id="sxBack">返回</button>'+
  '<button type="button" id="sxStart" class="sxPrimary">选择文件夹并导出…</button></div>'
document.body.append(dialog)

const stateNames={running:'正在导出',cancelling:'正在取消',cancelled:'已取消导出',done:'导出完成',error:'导出失败'}
const uiBadge=document.createElement('button')
uiBadge.type='button'
uiBadge.id='shExportStatus'
uiBadge.hidden=true
uiBadge.setAttribute('aria-haspopup','dialog')
const request=(action,data={})=>api('libraryExport',{action,...data})
let task={status:'idle'},batch=[],hasVideo=false,setup=false
let operation='',timer,reading=null,verified=false,requestId=0
let warning='',notice='',seen=''
const active=()=>task.status==='running'||task.status==='cancelling'
const busy=()=>operation==='start'||operation==='cancel'||active()
const percentage=()=>task.status==='done'?100:Math.min(100,Math.max(0,Math.floor((+task.progress||0)*100)))
const pad=n=>String(n).padStart(2,'0')
function time(t){
 const ms=Math.max(0,Math.round(1000*t)),s=Math.floor(ms/1000)
 return (s>=3600?pad(Math.floor(s/3600))+':':'')+pad(Math.floor(s/60)%60)+':'+pad(s%60)+'.'+String(ms%1000).padStart(3,'0')
}
function batchView(items){
 batch=items.map(({id,revision})=>({id,revision}))
 const counts=new Map(),rows=document.createDocumentFragment()
 hasVideo=false
 for(const item of items){
  const isMatch=item.match!=null||String(item.id).startsWith('match-')
  const video=item.kind==='video',trim=video&&item.z!=null
  const type=isMatch?'整局':trim?'片段':video?'完整视频':item.kind==='audio'?'音频':'图片'
  if(video)hasVideo=true
  counts.set(type,(counts.get(type)||0)+1)
  const row=document.createElement('li'),name=document.createElement('div'),detail=document.createElement('div')
  name.textContent=item.name
  name.title=item.name
  const range=trim?time(item.a)+' – '+time(item.z):video?'全长':'复制原文件'
  detail.textContent=[type,item.gameMode,range].filter(Boolean).join('　·　')
  detail.title=detail.textContent
  row.append(name,detail)
  const labels=(item.tags||[]).filter(t=>t!==item.gameMode)
  if(labels.length){
   const tags=document.createElement('div')
   tags.title=tags.textContent=labels.join(' · ')
   row.append(tags)
  }
  rows.append(row)
 }
 ui('List').replaceChildren(rows)
 ui('List').scrollTop=0
 ui('Total').textContent='已选 '+batch.length+' 项'
 ui('Types').textContent=[...counts].map(([kind,n])=>kind+' '+n).join('　')
 ui('Range').textContent=hasVideo?'片段、整局按已保存的入出点导出，完整录像导出全长。':'图片和音频保留原格式，不进行转码。'
 ui('Settings').textContent=hasVideo?'视频设置':'本批没有视频'
 ui('Format').hidden=ui('Audio').hidden=!hasVideo
 ui('Copy').hidden=!counts.has('图片')&&!counts.has('音频')
 ui('Size').value=ui('Fps').value='source'
 hints()
}
function hints(){
 ui('SizeHint').textContent=!hasVideo?'仅适用于视频':ui('Size').value==='source'?'按各视频的原始尺寸输出。':'按原比例居中，空白区域补黑边。'
 ui('FpsHint').textContent=!hasVideo?'仅适用于视频':ui('Fps').value==='source'?'按各视频的原始帧率输出。':'通过丢帧或重复帧转换，不使用 AI 补帧。'
}
function badge(){
 const button=el('shExport'),opener=el('openShared')
 if(button&&!uiBadge.isConnected)button.before(uiBadge)
 const state=stateNames[task.status],running=active(),percent=percentage()
 uiBadge.hidden=!state
 uiBadge.textContent=running?(task.status==='cancelling'?'正在取消':'导出 '+percent+'%'):task.status==='error'?'导出失败':'上次导出'
 uiBadge.dataset.status=task.status
 uiBadge.title=state?state+' · '+task.done+' / '+task.total+(task.eta?' · '+taskEta(task.eta):'')+'　查看进度与位置':''
 if(!opener)return
 const unread=state&&!running&&task.id!==seen
 if(running||unread){
  opener.dataset.exportStatus=task.status
  opener.style.setProperty('--sxDone',(running?percent:100)+'%')
  opener.title=uiBadge.title
 }else if(opener.hasAttribute('data-export-status')){
  delete opener.dataset.exportStatus
  opener.style.removeProperty('--sxDone')
  opener.removeAttribute('title')
 }
}
function paint(){
 badge()
 if(!dialog.open)return
 const running=active(),locked=!!operation
 const configuring=setup&&!running
 ui('Setup').hidden=!configuring
 ui('Task').hidden=configuring
 ui('Size').disabled=ui('Fps').disabled=locked||!hasVideo
 ui('Warning').hidden=!warning
 ui('Error').textContent=warning
 ui('Retry').hidden=verified
 ui('Retry').disabled=locked||!!reading
 ui('Cancel').hidden=!running
 ui('Cancel').disabled=locked||task.status==='cancelling'
 ui('Cancel').textContent=operation==='cancel'||task.status==='cancelling'?'正在取消…':'取消导出'
 ui('Start').hidden=running||!batch.length
 ui('Start').disabled=locked||!verified
 ui('Start').textContent=operation==='start'?'等待选择文件夹…':configuring?'选择文件夹并导出…':'设置新导出'
 ui('Back').textContent=running?'收起到后台':configuring?'返回':'关闭'
 ui('Back').disabled=ui('Close').disabled=operation==='start'
 ui('Info').textContent=notice||(configuring?'新建子文件夹，逐项编号并附素材清单.csv。':running?'可在素材库查看进度。':
  task.done&&task.status!=='done'?'已完成的文件会保留。':'')
 if(configuring)return
 const percent=percentage()
 const state=stateNames[task.status]
 ui('Task').dataset.status=task.status
 ui('State').textContent=state||(reading?'正在读取进度…':'暂无导出任务')
 ui('Percent').textContent=state?percent+'%':''
 ui('Progress').value=percent
 ui('Progress').hidden=!state
 ui('Eta').hidden=task.status!=='running'||!task.eta
 ui('Eta').textContent=task.eta?taskEta(task.eta):''
 ui('Done').textContent=state?'已完成 '+task.done+' / '+task.total+' 项':''
 ui('Name').title=ui('Name').textContent=task.name||''
 ui('TaskError').hidden=!task.error
 ui('TaskError').textContent=task.error||''
 ui('Location').hidden=!task.folder
 ui('Folder').textContent=task.folder||''
 ui('Open').disabled=locked
 ui('Keep').hidden=!running
}
function schedule(){
 clearTimeout(timer)
 if(!operation&&(active()||!verified&&dialog.open)){
  timer=setTimeout(sync,!verified?3000:dialog.open?500:1100)
 }
}
function accept(data){
 if(!data||data.status!=='idle'&&!Object.hasOwn(stateNames,data.status))throw Error('无法读取导出状态。')
 task=data
 verified=true
 if(active())setup=false
 if(!setup&&dialog.open&&!active())seen=task.id
}
// 轮询可以与选择目录或取消相遇。只接受最近一次操作之后的结果。
function sync(){
 if(operation||reading)return reading
 clearTimeout(timer)
 const token=++requestId
 reading=request('status').then(data=>{
  if(token!==requestId)return
  if(!verified)warning=''
  accept(data)
 }).catch(e=>{
  if(token!==requestId)return
  verified=false
  warning=e.message||'暂时无法读取导出进度。'
 }).finally(()=>{
  if(token!==requestId)return
  reading=null
  paint()
  schedule()
 })
 return reading
}
async function act(action){
 if(operation)return
 clearTimeout(timer)
 requestId++
 reading=null
 operation=action
 notice=warning=''
 paint()
 try{
  const params=action==='start'?{items:batch,size:ui('Size').value,fps:ui('Fps').value}:{exportId:task.id}
  const data=await request(action,params)
  if(action==='open'&&data.folder)window.chrome?.webview?.postMessage('focusExport:'+data.folder)
  if(action==='start'&&data.dismissed){notice='已取消选择文件夹，导出未开始。';return}
  if(action==='start')setup=false
  accept(data)
 }catch(e){
  warning=e.message||'本次操作未完成。'
 }finally{
  operation=''
  paint()
  if(warning&&action==='start')sync()
  else schedule()
 }
}
function show(items=[]){
 if(dialog.open)return
 notice=''
 if(verified)warning=''
 batchView(items)
 setup=!!batch.length&&!active()
 if(!setup&&!active())seen=task.id
 dialog.showModal()
 paint()
 if(setup&&hasVideo)ui('Size').focus()
 else ui('Back').focus()
 sync()
}
function close(){
 if(operation==='start')return
 dialog.close()
 batch=[]
 ui('List').replaceChildren()
 schedule()
}
ui('Size').onchange=ui('Fps').onchange=hints
ui('Back').onclick=ui('Close').onclick=close
dialog.oncancel=e=>{e.preventDefault();close()}
ui('Start').onclick=()=>{
 if(!batch.length||busy()||!verified)return
 if(setup)return act('start')
 setup=true;warning=notice='';paint()
}
ui('Cancel').onclick=()=>act('cancel')
ui('Open').onclick=()=>act('open')
ui('Retry').onclick=sync
uiBadge.onclick=()=>show()
window.addEventListener('pagehide',()=>{clearTimeout(timer);requestId++})
window.sharedExport={show,sync,busy}
sync()
})()
