/* 共享目录、命名片段与工程整局。跨页勾选时保留用户看到的版本，提交由后端统一验证。 */
;(()=>{
'use strict'
const ui=id=>$('sh'+id), dialog=document.createElement('dialog')
const standalone=!!window.s3Standalone
// A native HTML dialog stays inside the workbench and never displays a localhost address.
window.S3ConfirmRemoval=(title,name,message,label='移除')=>new Promise(resolve=>{
 const box=document.createElement('dialog')
 box.className='s3RemoveDialog'
 box.setAttribute('aria-labelledby','s3RemoveTitle')
 box.setAttribute('aria-describedby','s3RemoveFile s3RemoveMessage')
 box.innerHTML='<h2 id="s3RemoveTitle"></h2><strong id="s3RemoveFile"></strong><p id="s3RemoveMessage"></p>'+
  '<form method="dialog"><button value="cancel" autofocus>取消</button><button value="remove"></button></form>'
 box.querySelector('h2').textContent=title
 box.querySelector('strong').textContent=name
 box.querySelector('p').textContent=message
 box.querySelector('[value=remove]').textContent=label
 box.onclose=()=>{box.remove();resolve(box.returnValue==='remove')}
 document.body.append(box);box.showModal()
})
window.S3Rename=(item,title,message)=>new Promise(resolve=>{
 const box=document.createElement('dialog')
 box.className='s3RemoveDialog s3Rename'
 box.setAttribute('aria-labelledby','s3RenameTitle')
 box.innerHTML='<h2 id="s3RenameTitle"></h2><form method="dialog">'+
  '<input name="label" aria-label="显示名称" aria-describedby="s3RenameHint" maxlength="160" autocomplete="off" autofocus>'+
  '<p id="s3RenameHint"></p><div><button type="button" data-reset>恢复原名</button>'+
  '<button type="button" data-cancel>取消</button><button type="submit" class="strong" value="save">保存</button></div></form>'
 box.querySelector('h2').textContent=title
 box.querySelector('p').textContent=message
 const field=box.querySelector('input'),save=box.querySelector('[value=save]'),reset=box.querySelector('[data-reset]')
 const valid=()=>{save.disabled=!field.value.trim()||field.value.trim()===item.name}
 field.value=item.name
 field.oninput=valid
 reset.hidden=!item.defaultName
 reset.onclick=()=>{field.value=item.defaultName;field.select();valid()}
 box.querySelector('[data-cancel]').onclick=()=>box.close()
 box.onkeydown=e=>e.stopPropagation()
 box.onclose=()=>{box.remove();resolve(box.returnValue==='save'&&!save.disabled?field.value.trim():null)}
 valid();document.body.append(box);box.showModal();field.select()
})
dialog.id='sharedLibrary'
dialog.setAttribute('aria-labelledby','shTitle')
const paths={
 library:'M3 7h18v13H3z M5 3h14 M9 12h6',
 folder:'M3 5h7l2 3h9v11H3z', film:'M3 4h18v16H3z M7 4v16M17 4v16M3 9h4M3 15h4M17 9h4M17 15h4',
 music:'M9 17V6l11-2v11M9 17a3 3 0 1 1-3-3h3M20 15a3 3 0 1 1-3-3h3',
 clock:'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0 M12 7v5l3 2',
 refresh:'M4 11a8 8 0 0 1 14-4l2 3M20 5v5h-5M20 13a8 8 0 0 1-14 4l-2-3M4 19v-5h5',
 close:'M6 6l12 12M6 18 18 6',search:'M16 10a6 6 0 1 1-12 0 6 6 0 0 1 12 0M15 15l5 5',
 image:'M3 4h18v16H3z M3 17l5-5 4 4 4-6 5 6M8 8h1',
 home:'M3 11 12 3l9 8M5 10v10h14V10M10 20v-6h4v6',
 left:'M15 5 8 12l7 7', right:'M9 5l7 7-7 7', plus:'M12 4v16M4 12h16', basket:'M3 12l6 6L21 6'
}
function icon(name,size=16){
 return '<svg aria-hidden="true" width="'+size+'" height="'+size+'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round"><path d="'+paths[name]+'"/></svg>'
}
dialog.innerHTML=
 '<div class="shTop">'+icon('library',21)+'<h2 id="shTitle">素材库</h2><span id="shArchive" class="shMuted">原文件保留在原处</span><span class="flex"></span>'+
 '<button id="shDefault">'+icon('home')+'默认位置</button><button id="shChoose">'+icon('plus')+'选择素材文件夹</button>'+
 '<button id="shRefresh" disabled>'+icon('refresh')+'刷新</button><button id="shClose" class="plain" aria-label="关闭素材库" title="关闭  Esc">'+icon('close',20)+'</button></div>'+
 '<div class="shBody">'+
 '<div class="shPanel shFilters">'+
  '<div class="shCaption">来源</div><button class="shSource" id="shMatches">'+icon('film')+'整局<small>当前工程</small></button>'+
  '<button class="shSource" id="shPicks">'+icon('film')+'入选片段</button>'+
  '<button class="shSource" id="shAll">'+icon('library')+'全部文件夹</button><div id="shRoots"></div>'+
  '<div class="shCaption"><label><input type="checkbox" id="shRemoved"> 已移除</label><button class="plain" id="shReset">清除筛选</button></div>'+
  '<div class="shCaption">模式</div>'+
  '<select id="shGameMode" aria-label="按模式筛选"><option value="">全部模式</option></select>'+
  '<div class="shCaption">日期</div>'+
  '<button id="shRecent" class="shSource">'+icon('clock')+'最近新增<small>7 天</small></button>'+
  '<select id="shDate" aria-label="日期来源"><option value="added">首次入库日期</option><option value="modified">文件修改日期</option></select>'+
  '<label>从<input id="shSince" type="date" aria-label="开始日期"></label>'+
  '<label>至<input id="shUntil" type="date" aria-label="结束日期，含当天"></label>'+
  '<div class="shCaption">标签<small>同时包含</small></div><input type="search" id="shTagFind" aria-label="查找标签" placeholder="查找标签" hidden>'+
  '<div id="shTags"></div>'+
 '</div>'+
 '<div class="shPanel shResults">'+
  '<div class="shTools"><div class="shSearch flex">'+icon('search')+'<input id="shText" type="search" maxlength="2048" aria-label="搜索素材" placeholder="搜索名称或路径" autocomplete="off"></div>'+
   '<select id="shKind" aria-label="素材类型"><option value="">全部类型</option><option value="video">完整视频</option><option value="clip">片段</option><option value="savedMatch">已存整局</option><option value="image">图片</option><option value="audio">音频</option></select>'+
   '<select id="shSort" aria-label="排序"><option value="added">最新入库</option><option value="modified">最近修改</option><option value="name">名称顺序</option></select></div>'+
  '<div id="shHint" class="shMuted" hidden></div>'+
  '<div class="shHead"><input id="shPageAll" type="checkbox" aria-label="勾选本页"><span class="flex caption" id="shContext"></span><span id="shTotal"></span><span id="shColumn"></span></div>'+
  '<div id="shRows" tabindex="0" aria-label="素材列表"></div>'+
  '<div class="shPages"><button class="plain" id="shPrev" aria-label="上一页">'+icon('left')+'</button>'+
   '<input id="shPage" type="number" min="1" step="1" aria-label="跳至页码"><span id="shPages"></span>'+
   '<button class="plain" id="shNext" aria-label="下一页">'+icon('right')+'</button></div>'+
 '</div>'+
 '<div class="shPanel shInspector">'+
  '<div class="shCaption">源预览<small id="shSourceInfo"></small></div>'+
  '<div id="shPreview"></div>'+
  '<div id="shDetails" hidden>'+
   '<div class="shLine"><strong class="flex caption" id="shName"></strong><button class="plain" id="shCopyPath">复制路径</button></div>'+
   '<div id="shPath" class="caption"></div><div id="shDates" class="shMuted"></div>'+
   '<div id="shPickDetails" hidden></div>'+
   '<div id="shProblem" role="alert" hidden></div>'+
   '<div id="shRange" hidden>'+
    '<div class="shLine"><button id="shPlay" title="从入点播放到出点">▶ 预览区间</button><time id="shClock" class="flex"></time><span id="shLength"></span></div>'+
    '<div id="shTrim"><div class="shLine"><button id="shIn" title="将当前位置设为入点（I）">入点 I</button><input type="number" min="0" step=".001" id="shA" aria-label="入点秒数"><button id="shOut" title="将当前位置设为出点（O）">出点 O</button><input type="number" min="0" step=".001" id="shZ" aria-label="出点秒数"><small>秒</small></div>'+
    '<div id="shTrack" title="点击跳转原片时间"><i></i><b></b></div></div><div id="shSpan" hidden></div>'+
   '</div>'+
   '<div id="shTagLine" class="shLine"><select id="shItemMode" aria-label="素材模式" title="素材模式"></select><div class="flex" id="shTagEditor"><span id="shTagList"></span><input type="text" id="shTagInput" aria-label="添加标签" placeholder="输入标签，回车添加" autocomplete="off"></div><button id="shSaveTag">保存标签</button></div>'+
   '<div id="shClipLine" class="shLine" hidden><input type="text" class="flex" id="shClipName" placeholder="新片段名称" maxlength="160" autocomplete="off" aria-label="新片段名称"><button id="shSaveClip" title="以当前入出点和标签另存素材片段，并加入已选清单">保存并勾选片段</button></div>'+
  '</div>'+
 '</div></div>'+
 '<div class="shBottom">'+
  '<div class="shLine"><button id="shBasket">'+icon('basket')+'<span id="shCount"></span></button><button class="plain" id="shClear">清空</button></div>'+
  '<div class="flex caption" role="status" aria-live="polite" id="shStatus"></div>'+
  '<button id="shGo" hidden>查看精剪</button><div id="shTarget" class="caption"></div><button id="shExport" disabled>导出到文件夹</button><button id="shImport" class="strong">添加到当前工程</button></div>'
document.body.append(dialog)
if(standalone){
 for(const id of ['Close','Matches','Import','Target'])ui(id).hidden=true
 ui('Export').classList.add('strong')
}

const limit=30, maximum=200, picked=new Map(), labels=new Set()
let roots=[], tags=[], items=[], target='', source='catalog', defaultFolder='', defaultRoot=''
let modes=[], enabledModes=[]
let current=null, media=null, pending=false, searching=false
let draftTags=[], original='', offset=0, total=0, next=null
let version=0, previewVersion=0, debounce, playback
const shared=(action,values={})=>api('shared',{action,...values})
const reference=item=>({id:item.id,revision:item.revision})
const match=item=>item.match!=null||item.id.startsWith('match-')
const mediaUrl=(item,thumb=false)=>(thumb?'/shared-thumb?':'/shared-media?')+new URLSearchParams({...reference(item),key})
const types={video:'视频',audio:'音频',image:'图片'}
const type=item=>match(item)?'整局 '+item.match:item.selection?'入选片段':item.id.startsWith('game-')?'已存整局':item.clip?'片段':types[item.kind]
const pad=n=>String(n).padStart(2,'0')
const day=d=>d.getFullYear()+'-'+pad(d.getMonth()+1)+'-'+pad(d.getDate())
const realDay=(time,detail=false)=>{
 if(!Number.isFinite(time))return '—'
 const d=new Date(time*1000)
 return day(d)+(detail?' '+pad(d.getHours())+':'+pad(d.getMinutes()):'')
}
const stamp=t=>{
 const ms=Math.max(0,Math.round(t*1000)),s=Math.floor(ms/1000)
 return (s>=3600?pad(Math.floor(s/3600))+':':'')+pad(Math.floor(s/60)%60)+':'+pad(s%60)+'.'+String(ms%1000).padStart(3,'0')
}
function size(n){
 if(!Number.isFinite(n))return ''
 let i=0
 while(n>=1024&&i<4){i++;n/=1024}
 return n.toFixed(i>1?1:0)+' '+['B','KB','MB','GB','TB'][i]
}
function dayStart(value,after=false){
 if(!value)return
 const d=new Date(value+'T00:00:00')
 if(after)d.setDate(d.getDate()+1)
 return d.getTime()/1000
}
function recent(){
 const now=new Date(),start=new Date()
 start.setDate(now.getDate()-6)
 return [day(start),day(now)]
}
function notice(text='',error=false){
 const el=ui('Status')
 el.classList.toggle('shAlert',error)
 el.title=el.textContent=text||(standalone?'勾选素材可批量导出到文件夹':'按引用添加，时间线保持不变')
}
function fail(e){notice(e.message||'本次操作未完成',true)}
function draft(){
 return JSON.stringify([draftTags,ui('TagInput').value.trim(),ui('ClipName').value.trim(),ui('A').value,ui('Z').value])
}
function dirty(){return dialog.open&&!!(pending||original&&draft()!==original)}
function discard(){return !pending&&(!dirty()||confirm('当前预览还有未保存的标签或片段。放弃这些调整？'))}
function visibleError(text){
 ui('Problem').hidden=!text;ui('Problem').textContent=text||''
}
function keyed(name,fn){ui(name).onclick=()=>{if(!pending)fn()}}
function press(name,yes){ui(name).setAttribute('aria-pressed',String(yes))}
function markCurrent(){
 for(const el of ui('Rows').querySelectorAll('[data-row]'))el.classList.toggle('shActive',items[+el.dataset.row]?.id===current?.id)
}
function syncPicked(){
 ui('Count').textContent='已选 '+picked.size+' / '+maximum
 ui('Clear').disabled=!picked.size
 ui('Import').disabled=!picked.size||pending
 ui('Export').disabled=!picked.size||pending
 ui('Basket').disabled=!picked.size&&source!=='selection'
 press('Basket',source==='selection')
 let count=0,available=0
 for(const check of ui('Rows').querySelectorAll('input[data-pick]')){
  const item=items[+check.dataset.pick]
  check.checked=picked.has(item.id)
  check.disabled=item.missing&&!check.checked
  if(!check.disabled){available++;if(check.checked)count++}
 }
 ui('PageAll').disabled=!available||source==='selection'
 ui('PageAll').checked=!!available&&count===available
 ui('PageAll').indeterminate=!!count&&count<available
}
function pick(list,selected){
 const add=list.filter(x=>!x.missing&&!picked.has(x.id))
 if(selected&&picked.size+add.length>maximum){notice('每批最多添加 200 项，请先添加一批或减少勾选。',true);syncPicked();return}
 for(const x of list){
  if(!selected)picked.delete(x.id)
  else if(!picked.has(x.id)&&!x.missing)picked.set(x.id,x)
 }
 notice()
 if(source==='selection')reload(offset)
 else syncPicked()
}


// 只请求列表视口内的缩略图。慢磁盘上限制排队数量，切页后直接丢弃未开始的任务。
const thumbs=new Set()
let activeThumbs=0
function pump(){
 while(activeThumbs<2&&thumbs.size){
  const img=thumbs.values().next().value
  thumbs.delete(img)
  if(!img.isConnected||!dialog.open||!img.dataset.src)continue
  activeThumbs++
  img.onload=img.onerror=event=>{
   if(event.type==='error')img.hidden=true
   activeThumbs--;pump()
  }
  img.src=img.dataset.src;delete img.dataset.src
 }
}
const observer=new IntersectionObserver(entries=>{
 for(const {target,isIntersecting} of entries){
  if(isIntersecting&&target.isConnected&&target.dataset.src)thumbs.add(target)
  else thumbs.delete(target)
 }
 pump()
},{root:ui('Rows'),rootMargin:'50px'})
function modeOptions(select,value,filter=false){
 const options=modes.filter(m=>enabledModes.includes(m)||m===value||(filter&&tags.includes(m)))
 select.replaceChildren(new Option(filter?'全部模式':'未标模式',''),...options.map(m=>new Option(m,m)))
 if(filter)select.add(new Option('未标模式','unmarked'))
 select.value=value
 select.disabled=!options.length
 select.classList.toggle('shHasMode',!!value)
}
function renderTags(){
 const term=ui('TagFind').value.trim().toLowerCase()
 const other=tags.filter(t=>!modes.includes(t))
 const shown=[...new Set([...labels,...other])].filter(t=>labels.has(t)||t.toLowerCase().includes(term))
 ui('TagFind').hidden=other.length<15&&!term
 ui('Tags').innerHTML=shown.length?shown.map(t=>'<button title="'+esc(t)+'" aria-pressed="'+labels.has(t)+'" data-label="'+esc(t)+'">'+esc(t)+'</button>').join(''):'<small>'+(term?'没有匹配的标签':source==='matches'?'暂无对局标签':'在源预览中添加标签')+'</small>'
}
const collapsed=new Set(),shownFolders=new Set()
let folderMap=new Map(),lastFolder=''
function renderFolders(){
 const groups=new Map(),parent=ui('Roots')
 folderMap=new Map(roots.map(r=>[r.id,r]))
 for(const [i,r] of roots.entries()){
  if(!groups.has(r.parent||''))groups.set(r.parent||'',[])
  groups.get(r.parent||'').push(i)
 }
 const active=source==='catalog'?target:'',reveal=active!==lastFolder
 const ancestors=new Set()
 for(let node=folderMap.get(active);node?.parent;node=folderMap.get(node.parent)){
  ancestors.add(node.parent)
  if(reveal)collapsed.delete(node.parent)
 }
 lastFolder=active
 function row(i,depth){
  const r=roots[i],kids=groups.get(r.id)||[],name=esc(r.name||r.path)
  if(!shownFolders.has(r.id)){
   if(depth>=1&&!ancestors.has(r.id)&&r.id!==active)collapsed.add(r.id)
   shownFolders.add(r.id)
  }
  const open=!collapsed.has(r.id)
  const arrow=kids.length?'<button class="shTwist" data-fold="'+i+'" aria-label="'+(open?'折叠':'展开')+name+'" aria-expanded="'+open+'">'+icon('right',13)+'</button>':'<span class="shTwig"></span>'
  return '<div class="shBranch"><div class="shFolderLine'+(ancestors.has(r.id)?' shParent':'')+'">'+arrow+
   '<button class="shSource" data-root="'+i+'" title="'+esc(r.path)+'" aria-pressed="'+(r.id===active)+'">'+icon('folder')+
   '<span class="caption flex">'+name+'</span>'+(r.id===defaultRoot?'<small>默认</small>':'')+'</button></div>'+
   (open&&kids.length?'<div class="shChildren">'+kids.map(k=>row(k,depth+1)).join('')+'</div>':'')+'</div>'
 }
 const html=(groups.get('')||[]).map(i=>row(i,0)).join('')
 if(parent._tree!==html){parent.innerHTML=html;parent._tree=html}
 if(reveal)parent.querySelector('[aria-pressed=true]')?.scrollIntoView({block:'nearest'})
}
function folderLabel(){
 const names=[]
 for(let r=folderMap.get(target);r;r=folderMap.get(r.parent))names.unshift(r.name||r.path)
 return names.join('  ›  ')||'全部文件夹'
}
function renderSources(){
 const selected=source==='selection',matches=source==='matches',picks=source==='picks'
 ui('Default').title=defaultFolder?'扫描默认位置 · '+defaultFolder:'扫描首选项里的默认素材文件夹'
 ui('Refresh').disabled=selected||(!matches&&!picks&&!target&&roots.filter(r=>!r.parent).length!==1)
 ui('Refresh').title=matches?'重新读取本工程对局':ui('Refresh').disabled?'先选择左侧的一个文件夹':'重新扫描选中的素材文件夹'
 renderFolders()
 press('Matches',matches);press('All',source==='catalog'&&!target)
 press('Picks',picks)
 if(picks)ui('Refresh').title='重新读取入选片段'
 const [a,z]=recent()
 press('Recent',ui('Date').value==='added'&&ui('Since').value===a&&ui('Until').value===z)
 ui('Text').placeholder=matches?'搜索录像名或局号':'搜索名称或路径'
 ui('Kind').hidden=matches||picks
 ui('Date').options[0].text=matches?'对局入库日期':'首次入库日期'
 ui('Sort').options[0].text=matches?'最新对局':'最新入库'
 ui('Context').textContent=selected?'已选清单':matches?'整局':picks?'入选片段':folderLabel()
 ui('Context').title=roots.find(r=>r.id===target)?.path||''
 ui('Column').textContent=ui('Date').value==='added'?'首次入库':'文件修改'
 dialog.classList.toggle('shPicked',selected)
 modeOptions(ui('GameMode'),ui('GameMode').value,true)
 renderTags()
}
function row(item,i){
 const stale=picked.has(item.id)&&picked.get(item.id).revision!==item.revision
 const info=item.changed?'原片已更改':item.missing?'文件失联':stale?'已更新，需重选':''
 const badge=item.gameMode?'<span class="shModeBadge">'+esc(item.gameMode)+'</span>':''
 const sub=[type(item),item.clip?stamp(item.z-item.a):size(item.bytes),...(item.tags||[]).filter(t=>t!==item.gameMode)].join('  ·  ')
 const img=item.missing||item.kind==='audio'?'':'<img decoding="async" data-src="'+esc(mediaUrl(item,true))+'" alt="">'
 return '<div class="shItem" data-row="'+i+'">'+
  '<input type="checkbox" data-pick="'+i+'" aria-label="勾选 '+esc(item.name)+'">'+
  '<button class="shEntry" title="'+esc(item.name+'　'+item.path)+'">'+
  '<span class="shThumb">'+icon(item.kind==='audio'?'music':item.kind==='image'?'image':'film',21)+img+'</span>'+
  '<span class="flex"><span class="shLabel caption">'+esc(item.name)+'</span><span class="shSub caption">'+badge+esc(sub)+'</span></span>'+
  '<span class="shTime'+(info?' shAlert':'')+'">'+(info||realDay(item[ui('Date').value]))+'</span>'+
  '</button></div>'
}
function showRows(message='',reset=true){
 observer.disconnect();thumbs.clear()
 const rows=ui('Rows')
 rows.innerHTML=message?'<div class="shEmpty">'+icon(source==='matches'?'film':'library',30)+'<span>'+esc(message)+'</span></div>':items.map(row).join('')
 if(reset)rows.scrollTop=0
 for(const img of rows.querySelectorAll('img'))observer.observe(img)
 const pages=Math.max(1,Math.ceil(total/limit))
 ui('Page').max=pages;ui('Page').value=Math.floor(offset/limit)+1
 ui('Pages').textContent='/ '+pages
 ui('Total').textContent=total.toLocaleString()+' 项'
 ui('Prev').disabled=offset===0;ui('Next').disabled=next==null
 ui('Page').disabled=pages<=1
 markCurrent();syncPicked()
}
function query(at){
 const result={text:ui('Text').value.trim(),tags:[...labels],dateField:ui('Date').value,sort:ui('Sort').value,
  since:dayStart(ui('Since').value),until:dayStart(ui('Until').value,true),offset:at,limit}
 if(result.since>=result.until)throw Error('开始日期不能晚于结束日期')
 if(ui('GameMode').value)result.gameMode=ui('GameMode').value==='unmarked'?'':ui('GameMode').value
 if(source==='matches')result.kind='match'
 else if(source==='picks')result.kind='savedPick'
 else{
  if(ui('Removed').checked)result.removedOnly=true
  result.tree=true
  if(target)result.folder=target
  if(ui('Kind').value)result.kind=ui('Kind').value
 }
 return result
}
async function reload(at=0,{initial=false,keep=false}={}){
 clearTimeout(debounce)
 const token=++version
 if(!dialog.open)return
 searching=true;ui('Rows').inert=true;ui('Rows').setAttribute('aria-busy','true')
 ui('PageAll').disabled=true
 try{
  let data
  if(source==='selection'){
   const all=[...picked.values()]
   at=Math.min(at,Math.max(0,Math.ceil(all.length/limit)-1)*limit)
   data={items:all.slice(at,at+limit),total:all.length,nextOffset:at+limit<all.length?at+limit:null}
  }else{
   data=await shared('search',query(at))
   if(token!==version)return
   if(data.roots&&source==='catalog')roots=data.folders||data.roots
   if('defaultFolder' in data){
    defaultFolder=data.defaultFolder||''
    if(source==='catalog')defaultRoot=data.defaultRoot||''
   }
   if('autoArchive' in data){
    ui('Archive').textContent=data.autoArchive?'保存片段时归档完整录像，保留原文件':'自动归档已关闭，保存片段时引用原文件'
    ui('Archive').title=data.autoArchive?'素材库默认目录 · '+defaultFolder:'请保留原录像和路径'
   }
   // With copying off, analysis recordings may be linked from several external folders.
   if(initial&&data.autoArchive!==false&&source==='catalog'&&defaultRoot&&target!==defaultRoot){target=defaultRoot;return reload()}
   if(target&&source==='catalog'&&!roots.some(r=>r.id===target)){target='';return reload()}
   if(at&&data.total<=at)return reload(Math.max(0,Math.ceil(data.total/limit)-1)*limit)
   tags=data.tags||[]
   modes=data.gameModes||[]
   enabledModes=data.enabledModes||modes
  }
  items=data.items;total=data.total;offset=at;next=data.nextOffset??null
  ui('Hint').hidden=source!=='matches'
  ui('Hint').textContent='仅显示本工程已分析的完整对局。请先在选片中导入录像并分析。'+(data.incomplete?'另有 '+data.incomplete+' 局边界未确定。':'')
  renderSources()
  const reason=source==='selection'?'暂未勾选素材':source==='matches'?'暂无符合条件的完整对局':source==='picks'?'没有匹配的入选片段。在选片或粗剪时间线上点「存入素材库」。':!roots.length?'选择素材文件夹，或扫描首选项中的默认位置。':'没有符合筛选条件的素材'
  showRows(items.length?'':reason,!keep)
  if(!current&&!keep&&items.length)inspect(items.find(x=>!x.missing)||items[0])
  else if(!dirty()&&!keep&&current&&!items.some(x=>x.id===current.id&&x.revision===current.revision)){
   if(items.length)inspect(items.find(x=>!x.missing)||items[0])
   else resetPreview()
  }
  if(items.some(x=>picked.has(x.id)&&picked.get(x.id).revision!==x.revision))notice('已选素材有更新，请取消勾选并核对新版本。',true)
 }catch(e){
  if(token!==version)return
  offset=total=0;next=null;items=[]
  renderSources();showRows(e.message);fail(e)
 }finally{
  if(token===version){searching=false;ui('Rows').inert=false;ui('Rows').setAttribute('aria-busy','false');if(standalone)window.s3LibraryReady=true}
 }
}
function resetFilters(){
 labels.clear()
 for(const id of ['Text','TagFind','Since','Until','Kind','GameMode'])ui(id).value=''
 ui('Removed').checked=false
 ui('Date').value=ui('Sort').value='added'
}
function navigate(where,id=''){
 if(pending)return
 if(where!=='selection'){
  if(where!==source||target!==id)resetFilters()
  if(where==='catalog')target=id
 }
 ui('Removed').disabled=where!=='catalog'
 source=where;notice();reload()
}
function schedule(){
 clearTimeout(debounce);debounce=setTimeout(()=>{notice();reload()},225)
}
ui('Text').oninput=schedule
ui('Text').onkeydown=e=>{if(!e.isComposing&&e.key==='Enter'){notice();reload()}}
for(const id of ['Date','Since','Until','Kind','Sort','GameMode'])ui(id).onchange=()=>{notice();reload()}
ui('TagFind').oninput=renderTags
ui('Tags').onclick=e=>{
 const value=e.target.closest('[data-label]')?.dataset.label
 if(!value)return
 if(labels.has(value))labels.delete(value)
 else if(labels.size>=32)return notice('一次最多筛选 32 个标签',true)
 else labels.add(value)
 notice();reload()
}
ui('Roots').onclick=e=>{
 const fold=e.target.closest('[data-fold]')?.dataset.fold
 if(fold!==undefined){
  const r=roots[fold]
  if(collapsed.has(r.id))collapsed.delete(r.id)
  else collapsed.add(r.id)
  renderFolders()
  ui('Roots').querySelector('[data-fold="'+fold+'"]')?.focus({preventScroll:true})
  return
 }
 const item=roots[e.target.closest('[data-root]')?.dataset.root]
 if(item&&!pending){collapsed.delete(item.id);navigate('catalog',item.id)}
}
keyed('Matches',()=>navigate('matches'))
keyed('Picks',()=>navigate('picks'))
keyed('All',()=>navigate('catalog'))
keyed('Recent',()=>{
 const reset=ui('Recent').getAttribute('aria-pressed')==='true'
 const [a,z]=recent()
 ui('Date').value=ui('Sort').value='added'
 ui('Since').value=reset?'':a;ui('Until').value=reset?'':z
 notice();reload()
})
keyed('Reset',()=>{resetFilters();notice();reload()})
keyed('Prev',()=>reload(Math.max(0,offset-limit)))
keyed('Next',()=>{if(next!=null)reload(next)})
ui('Page').onchange=()=>reload((Math.min(+ui('Page').max,Math.max(1,Math.trunc(+ui('Page').value)))-1)*limit)
ui('Page').onkeydown=e=>{if(e.key==='Enter')ui('Page').blur()}
ui('Removed').onchange=()=>{
 if(!discard()){ui('Removed').checked=!ui('Removed').checked;return}
 if(source!=='catalog'){source='catalog';target=''}
 notice();reload()
}
ui('Rows').oncontextmenu=e=>{
 const item=items[e.target.closest('[data-row]')?.dataset.row]
 if(!item||match(item)||pending||searching||source==='selection')return
 e.preventDefault()
 const remove=!(source==='catalog'&&ui('Removed').checked)
 const menu=document.createElement('div')
 menu.popover='auto';menu.className='shMenu'
 menu.innerHTML=remove?'<button data-rename>重命名…</button><button>从素材库移除</button>':'<button>恢复到素材库</button>'
 dialog.appendChild(menu);menu.showPopover()
 menu.style.left=Math.max(4,Math.min(e.clientX,innerWidth-menu.offsetWidth-5))+'px'
 menu.style.top=Math.max(4,Math.min(e.clientY,innerHeight-menu.offsetHeight-5))+'px'
 menu.ontoggle=()=>{if(!menu.matches(':popover-open'))menu.remove()}
 menu.querySelector('button').focus({preventScroll:true})
 menu.onclick=async e=>{
  if(!e.target.matches('button'))return
  menu.hidePopover()
  if(!discard())return
  if(e.target.hasAttribute('data-rename')){
   const name=await window.S3Rename(item,'重命名素材','只更改素材库中的显示名称，原文件和已导入的项目不变。')
   if(!name||!dialog.open)return
   return write('正在更改名称…',async()=>{
    const saved=await shared('rename',{...reference(item),name})
    if(picked.get(item.id)?.revision===item.revision)picked.set(item.id,saved)
    resetPreview()
    await reload(offset)
    notice('素材已重命名')
   })
  }
  if(remove&&!await window.S3ConfirmRemoval('从素材库移除？',item.name,'原始文件、归档和已导入的工程都会保留。你可以在「已移除」中恢复此素材。'))return
  if(!dialog.open)return
  write('正在更新素材库…',async()=>{
   await shared('setRemoved',{...reference(item),removed:remove})
   picked.delete(item.id);resetPreview()
   await reload(items.length===1?Math.max(0,offset-limit):offset)
   notice(remove?'已移除。勾选“已移除”可恢复。':'已恢复到素材库。')
  })
 }
}
ui('Rows').onclick=e=>{
 const item=items[e.target.closest('[data-row]')?.dataset.row]
 if(!item||pending)return
 if(e.target.matches('[data-pick]'))pick([item],e.target.checked)
 else if(e.target.closest('.shEntry')&&discard()){notice();inspect(item)}
}
ui('PageAll').onchange=()=>{if(!searching)pick(items,ui('PageAll').checked)}
let from='catalog',previous=0
keyed('Basket',()=>{
 if(source==='selection'){source=from;notice();reload(previous)}
 else{from=source;previous=offset;navigate('selection')}
})
keyed('Clear',()=>{picked.clear();notice();if(source==='selection'){source=from;reload(previous)}else syncPicked()})


// 预览与入出点均使用原文件绝对秒数，已有片段可继续在区间内细分。
function releaseMedia(){
 cancelAnimationFrame(playback)
 if(media){
  const old=media;media=null
  old.onerror=old.onloadedmetadata=old.onpause=old.onplay=old.ontimeupdate=old.onseeking=null
  old.pause();old.removeAttribute('src');old.removeAttribute('poster');old.load()
 }
}
function resetPreview(){
 previewVersion++;releaseMedia()
 current=null;original='';draftTags=[]
 for(const id of ['TagInput','ClipName','A','Z'])ui(id).value=''
 ui('Details').hidden=ui('Range').hidden=ui('TagLine').hidden=ui('ClipLine').hidden=true
 ui('SourceInfo').textContent=''
 ui('Preview').innerHTML='<span>'+icon('film',34)+'<span>选择一项预览</span></span>'
 visibleError();markCurrent()
}
function bounds(){
 const lo=current.a,hi=current.z??current.duration
 let a=ui('A').valueAsNumber,z=ui('Z').valueAsNumber
 if(a===+lo.toFixed(3))a=lo
 if(z===+hi.toFixed(3))z=hi
 const valid=Number.isFinite(a)&&Number.isFinite(z)&&a>=lo&&z<=hi&&z-a>=1/30-1e-6
 return {lo,hi,a,z,valid}
}
function timeline(){
 if(!current||ui('Range').hidden)return
 const {lo,hi,a,z,valid}=bounds()
 const t=media?.currentTime||0
 ui('Clock').textContent=stamp(t)
 ui('Length').textContent=valid?stamp(z-a):'区间无效'
 ui('Length').classList.toggle('shAlert',!valid)
 const pct=v=>Math.min(100,Math.max(0,100*(v-lo)/(hi-lo)))+'%'
 const track=ui('Track')
 track.firstElementChild.hidden=!valid
 track.style.setProperty('--in',pct(a));track.style.setProperty('--out',pct(z));track.style.setProperty('--here',pct(t))
}
function seekSource(to){
 if(!media||media.readyState<1||!Number.isFinite(to))return
 const {lo,hi}=bounds()
 media.pause();media.currentTime=Math.max(lo,Math.min(hi,to));timeline()
}
function previewTick(){
 if(!media||media.paused)return
 const {z,valid,hi}=bounds()
 if(media.currentTime>=(valid?z:hi)){media.pause();timeline();return}
 timeline();playback=requestAnimationFrame(previewTick)
}
function loadMedia(item,position=item.a){
 releaseMedia();visibleError()
 const image=item.kind==='image',url=mediaUrl(item)
 const node=document.createElement(image?'img':item.kind)
 ui('Preview').replaceChildren(node)
 node.onerror=()=>{if(ui('Preview').contains(node))visibleError('当前格式无法在窗口中预览，或原文件已更改。请检查文件后刷新。')}
 if(image){node.alt=item.name;node.src=url;return}
 media=node;node.controls=true;node.preload='metadata'
 node.controlsList='nodownload noremoteplayback'
 if(item.kind==='video'){
  node.disablePictureInPicture=true
  node.poster=mediaUrl(item,true)
  node.ontimeupdate=timeline
  node.onseeking=()=>{
   if(node.currentTime<item.a-.001)node.currentTime=item.a
   else if(item.z&&node.currentTime>item.z+.001)node.currentTime=item.z
   timeline()
  }
  node.onplay=()=>{
   const {a,z,valid}=bounds()
   if(valid&&(node.currentTime<a-.0001||node.currentTime>=z-.001))node.currentTime=a
   ui('Play').innerHTML='<svg width="14" height="14" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true" style="vertical-align:middle"><rect x="3" y="2" width="4" height="12"/><rect x="9" y="2" width="4" height="12"/></svg> 暂停预览'
   cancelAnimationFrame(playback);previewTick()
  }
  node.onpause=()=>{cancelAnimationFrame(playback);ui('Play').textContent='▶ 预览区间';timeline()}
 }
 node.onloadedmetadata=()=>{if(position>0)node.currentTime=position;timeline()}
 node.src=url
}
const draftMode=()=>draftTags.find(t=>modes.includes(t))||''
const modePatch=()=>draftMode()===(current.gameMode||'')?{}:{gameMode:draftMode()}
function tagChips(){
 const disabled=match(current), selected=disabled?current.gameMode||'':draftMode()
 modeOptions(ui('ItemMode'),selected)
 if(disabled)ui('ItemMode').disabled=true
 ui('ItemMode').title=disabled?'在选片台修改本局模式':'选择模式后保存标签，或另存新片段'
 ui('TagList').innerHTML=draftTags.map((t,i)=>t===selected?'':'<button data-index="'+i+'" title="'+esc(t)+'"'+(disabled?' disabled':' aria-label="移除标签 '+esc(t)+'"')+'><span class="caption">'+esc(t)+'</span>'+(disabled?'':icon('close',12))+'</button>').join('')
 ui('TagInput').hidden=ui('SaveTag').hidden=disabled
 ui('TagLine').hidden=disabled&&!draftTags.length
}
ui('ItemMode').onchange=()=>{
 if(!current||match(current))return
 const mode=ui('ItemMode').value,other=draftTags.filter(t=>!modes.includes(t))
 if(mode)other.push(mode)
 if(other.length>32)notice('模式和其他标签合计不能超过 32 个。',true)
 else draftTags=other
 tagChips()
}
function addTags(){
 const tokens=ui('TagInput').value.split(/[，,\r\n]/).map(t=>t.trim()).filter(Boolean)
 const mode=tokens.filter(t=>modes.includes(t)).at(-1)
 if(mode&&!enabledModes.includes(mode)&&mode!==current.gameMode){
  notice('该模式未启用，请先在首选项中勾选。',true);return false
 }
 const updated=[...new Set([...draftTags,...tokens])].filter(t=>!mode||!modes.includes(t)||t===mode)
 if(updated.length>32||updated.some(t=>Array.from(t).length>64)){
  notice('最多可保存 32 个标签，每个标签不超过 64 个字。',true);return false
 }
 draftTags=updated;ui('TagInput').value='';tagChips()
 return true
}
async function inspect(item){
 resetPreview();const token=previewVersion
 current=item;markCurrent()
 ui('Details').hidden=false
 ui('SourceInfo').textContent=type(item)
 ui('Preview').innerHTML='<span>'+icon('film',34)+'<span>'+(item.missing?'素材不可用':'正在读取…')+'</span></span>'
 ui('Name').textContent=ui('Name').title=item.name
 ui('Path').textContent=ui('Path').title=item.path
 ui('Dates').textContent='修改 '+realDay(item.modified,true)+'　入库 '+realDay(item.added,true)
 const saved=item.selection,details=ui('PickDetails')
 details.hidden=!saved;details.replaceChildren()
 if(saved){
  const note=document.createElement('div')
  note.textContent=[saved.match?'第 '+saved.match+' 局':'',saved.weapon,saved.note].filter(Boolean).join(' · ')
  details.append(note)
  saved.events.forEach((ev,n)=>{
   const button=document.createElement('button')
   button.textContent=((ev.k||saved.kind)==='star'?'★':'K'+(saved.kind==='star'?n:n+1))+' '+stamp(ev.t)
   button.disabled=item.missing
   button.onclick=()=>{if(media){media.pause();seekSource(ev.t)}}
   details.append(button)
  })
 }
 if(item.missing)return visibleError(item.changed?'原片已更换。请从当前视频重新截取片段。':'文件已失联。请检查原文件后刷新所在目录。')
 try{
  const info=await shared('inspect',reference(item))
  if(token!==previewVersion)return
  current=info
  const format=[type(info),info.width&&info.height?info.width+' × '+info.height:'',info.kind==='video'&&+info.rate?+Number(info.rate).toFixed(2)+' fps':'',size(info.bytes)]
  ui('SourceInfo').textContent=format.filter(Boolean).join('  ·  ')
  draftTags=[...(info.tags||[])];tagChips()
  if(info.kind==='video'){
   const z=info.z??info.duration
   ui('Range').hidden=false;ui('Trim').hidden=ui('ClipLine').hidden=match(info)
   ui('Play').textContent='▶ 预览区间'
   for(const id of ['A','Z']){
    ui(id).min=info.a.toFixed(3);ui(id).max=z.toFixed(3)
    ui(id).value=id==='A'?ui(id).min:ui(id).max
   }
   ui('Span').hidden=!match(info)
   if(match(info))ui('Span').innerHTML='<time class="flex">'+stamp(info.a)+' – '+stamp(z)+'</time><button id="shPublish" title="保存整局区间，原录像按首选项入库">存入素材库</button>'
   timeline()
  }
  original=draft()
  loadMedia(info)
 }catch(e){if(token===previewVersion){ui('Preview').innerHTML='<span>'+icon('film',34)+'<span>暂不能预览</span></span>';visibleError(e.message)}}
}
keyed('Play',()=>{
 if(!media)return
 if(!media.paused){media.pause();return}
 const {a,valid}=bounds()
 if(!valid)return notice('请将入出点设在素材区间内，片段不能短于 1/30 秒。',true)
 const node=media
 node.currentTime=a;node.play().catch(e=>{if(node===media&&e.name!=='AbortError')visibleError('无法播放该视频，请检查文件。')})
})
keyed('CopyPath',()=>{if(current)window.desktop.copy(current.path,ui('CopyPath')).catch(fail)})
for(const [id,btn] of [['A','In'],['Z','Out']]){
 keyed(btn,()=>{if(media&&media.readyState){media.pause();ui(id).value=media.currentTime.toFixed(3);timeline()}})
 ui(id).oninput=timeline
 ui(id).onchange=()=>seekSource(ui(id).valueAsNumber)
 ui(id).onkeydown=e=>{if(e.key==='Enter')ui(id).blur()}
}
ui('Track').onpointerdown=e=>{
 if(e.button!==0)return
 ui('Track').setPointerCapture(e.pointerId)
 ui('Track').onpointermove(e)
}
ui('Track').onpointermove=e=>{
 if(ui('Track').hasPointerCapture(e.pointerId)){
  const box=ui('Track').getBoundingClientRect(),{lo,hi}=bounds()
  seekSource(lo+(hi-lo)*(e.clientX-box.left)/box.width)
 }
}
ui('TagInput').onkeydown=e=>{
 if(e.isComposing)return
 if(['Enter',',','，'].includes(e.key)){e.preventDefault();addTags()}
 if(e.key==='Backspace'&&!ui('TagInput').value){
  const i=draftTags.findLastIndex(t=>t!==draftMode())
  if(i>=0){draftTags.splice(i,1);tagChips()}
 }
}
ui('TagList').onclick=e=>{
 const btn=e.target.closest('[data-index]')
 if(btn&&!match(current)){draftTags.splice(+btn.dataset.index,1);tagChips()}
}


async function write(status,fn){
 if(pending)return
 clearTimeout(debounce)
 pending=true;ui('Import').disabled=true
 media?.pause()
 dialog.setAttribute('aria-busy','true')
 for(const el of dialog.children)el.inert=true
 notice(status)
 try{await fn()}
 catch(e){fail(e)}
 finally{
  pending=false
  dialog.removeAttribute('aria-busy')
  for(const el of dialog.children)el.inert=false
  syncPicked()
 }
}
function scan(action){
 if(action==='refresh'&&(source==='matches'||source==='picks')){notice();reload(offset);return}
 if(!discard())return
 const root=folderMap.get(target)?.owner||target||roots.find(r=>!r.parent)?.id
 write(action==='choose'?'等待选择素材文件夹，随后将扫描素材…':'正在扫描素材文件夹…',async()=>{
  const result=await shared(action,action==='refresh'?{root}:{})
  if(result.cancelled){notice('已取消选择');return}
  resetPreview()
  if(action!=='refresh')resetFilters()
  source='catalog';target=action==='refresh'&&target?target:result.root
  await reload()
  notice('新增 '+result.added+' 项　更新 '+result.updated+' 项　失联 '+result.missing+' 项')
 })
}
keyed('Choose',()=>scan('choose'))
keyed('Default',()=>scan('default'))
keyed('Refresh',()=>scan('refresh'))
keyed('SaveTag',()=>{
 if(!current||match(current)||!addTags())return
 write('正在保存标签…',async()=>{
  const saved=await shared('tag',{...reference(current),tags:draftTags,...modePatch()})
  // 只延续本次编辑时已勾选的版本。若原片已经变化，需要用户重新勾选。
  if(picked.get(saved.id)?.revision===current.revision)picked.set(saved.id,saved)
  current={...current,...saved}
  // 标签写入也会更换版本号。预览后续的 Range 请求必须带上新版本。
  loadMedia(current,media?.currentTime||current.a)
  draftTags=[...saved.tags];tagChips()
  original=JSON.stringify([draftTags,'',...JSON.parse(original).slice(2)])
  await reload(offset,{keep:true});notice('素材库标签已保存，已添加到工程的素材保持原标签。')
 })
})
keyed('SaveClip',()=>{
 if(!current||match(current)||current.kind!=='video')return
 const name=ui('ClipName').value.trim(),{a,z,valid}=bounds()
 if(!name){ui('ClipName').focus();return notice('请为新片段命名。',true)}
 if(!valid)return notice('区间需在当前素材内，片段不能短于 1/30 秒。',true)
 if(picked.size>=maximum)return notice('每批最多 200 项，请先减少勾选。',true)
 if(!addTags())return
 write('正在核对原录像并保存片段…',async()=>{
  const saved=await shared('clip',{...reference(current),name,a,z,tags:draftTags,...modePatch()})
  picked.set(saved.id,saved)
  source='catalog';target=saved.root;resetFilters()
  inspect(saved);await reload(0,{keep:true})
  notice('新片段已保存到素材库并勾选。')
 })
})
ui('Span').onclick=e=>{
 if(!e.target.closest('#shPublish')||!current||!match(current))return
 write('正在核对原录像并保存整局…',async()=>{
  const saved=await shared('publishMatch',reference(current))
  source='catalog';target='';resetFilters();labels.add('整局')
  inspect(saved);await reload(0,{keep:true})
  notice('已存入素材库。在其他工程按「整局」标签即可找到。')
 })
}
keyed('Export',()=>{
 if(!picked.size)return
 media?.pause()
 window.sharedExport.show([...picked.values()])
})
keyed('Import',()=>{
 if(!picked.size)return
 write('正在核对并添加 '+picked.size+' 项素材…',async()=>{
  const result=await shared('import',{items:[...picked.values()].map(reference)})
  picked.clear()
  if(source==='selection'){source=from;await reload(previous,{keep:true})}
  ui('Go').hidden=false
  notice('已添加 '+result.added+' 项到素材库'+(result.skipped?'，跳过 '+result.skipped+' 项重复素材':'')+'。时间线保持不变。')
  await refresh(true)
 })
})
function close(){
 if(standalone)return false
 if(!discard())return false
 clearTimeout(debounce);version++;searching=false
 resetPreview();observer.disconnect();thumbs.clear();ui('Rows').replaceChildren()
 dialog.close()
 if(mode==='fine')window.fine.status(db.fineVersion,db.editRevision,db.mediaRevision)
 return true
}
function open(matches=false,recording=''){
 if(dialog.open)return
 if(!standalone){stopCut();v.pause();window.roughMusic?.silence();window.fine?.pause()}
 source=matches==='picks'?'picks':matches?'matches':'catalog'
 target='';resetFilters();resetPreview()
 ui('Removed').disabled=source!=='catalog'
 if(recording){
  ui('Text').value=recording.length>2048?recording.split(/[\\/]/).pop():recording
  ui('Kind').value='video'
 }
 if(!standalone)ui('Target').textContent=(db.project?.name||'当前工程')+'  ›  素材库'
 ui('Target').title=ui('Target').textContent
 ui('Go').hidden=true;ui('Hint').hidden=true
 ui('Total').textContent='载入中…'
 renderSources();syncPicked();notice()
 dialog.showModal();ui('Text').focus()
 window.sharedExport?.sync()
 reload(0,{initial:!recording})
}
keyed('Close',close)
keyed('Go',()=>{if(close()&&mode!=='fine')window.fine.open()})
dialog.oncancel=e=>{e.preventDefault();close()}
dialog.onkeydown=e=>{
 if(S3Keys.writing(e)||pending||e.ctrlKey||e.metaKey||e.altKey)return
 if(ui('Range').hidden)return
 if(!ui('Trim').hidden&&['i','o'].includes(e.key.toLowerCase())){
  e.preventDefault();ui(e.key.toLowerCase()==='i'?'In':'Out').click()
 }else if(e.code==='Space'){
  e.preventDefault();if(!e.repeat)ui('Play').click()
 }
}
if(!standalone){
 $('openShared').onclick=()=>open()
 $('openMatches').onclick=()=>open(true)
 const sheet=$('pickDialog'),list=$('pickList'),confirm=$('pickConfirm')
 let revision,items=[],saving=false
 const checked=()=>[...list.querySelectorAll('input:checked')].map(el=>Number(el.value))
 function update(){
  const n=checked().length
  $('pickAll').checked=n===items.length
  $('pickAll').indeterminate=n>0&&n<items.length
  $('pickCount').textContent='已勾选 '+n+' / '+items.length
  confirm.disabled=!n||saving
 }
 function choose(fn){
  for(const el of list.querySelectorAll('input'))el.checked=fn(+el.value)
  update()
 }
 $('savePicks').onclick=()=>{
  if(saving)return
  stopCut();v.pause();window.roughMusic?.silence()
  items=db.sequence.map(clip).filter(Boolean);revision=db.editRevision
  if(!items.length)return toast('请先入选片段')
  list.innerHTML=items.map((x,i)=>'<label><input type="checkbox" checked value="'+x.id+'"><span class="mono">'+pad(i+1)+'</span>'+
   '<span class="flex"><b>'+esc([title(x),x.weapon,x.gameMode,jobs(x.job).name].filter(Boolean).join(' · '))+'</b>'+
   '<small>'+esc(x.choice.note||x.choice.reason||'')+'</small></span><time>'+tc(x.a)+' – '+tc(x.z)+'</time></label>').join('')
  $('pickOne').disabled=!items.some(x=>x.id===cur?.id)
  $('pickMessage').textContent='';$('pickView').hidden=true
  update();sheet.showModal();list.scrollTop=0
 }
 $('pickAll').onchange=e=>choose(()=>e.target.checked)
 $('pickOne').onclick=()=>choose(id=>id===cur?.id)
 list.onchange=update
 sheet.oncancel=e=>{if(saving)e.preventDefault()}
 $('pickCancel').onclick=()=>{if(!saving)sheet.close()}
 $('pickView').onclick=()=>{if(!saving){sheet.close();open('picks')}}
 confirm.onclick=async()=>{
  if(saving)return
  const ids=checked()
  if(items.some(x=>ids.includes(x.id)&&window.desktop?.note(x)!==undefined)){
   $('pickMessage').textContent='请先保存片段的备注，再存入素材库。';return
  }
  saving=true;list.inert=true;$('pickAll').disabled=$('pickOne').disabled=$('pickCancel').disabled=true
  $('pickView').hidden=true
  $('pickMessage').textContent='正在核对原录像并保存片段…';update()
  try{
   const r=await shared('publishPicks',{ids,revision})
   const counts=[r.copied?'新归档 '+r.copied+' 份':'',r.managed>r.copied?'复用 '+(r.managed-r.copied)+' 份':'',r.linked?'原位引用 '+r.linked+' 份':''].filter(Boolean)
   $('pickMessage').textContent='新增 '+r.added+' 段，更新 '+r.updated+' 段，未变化 '+r.skipped+' 段'+(counts.length?'。录像'+counts.join('，'):'')
   $('pickView').hidden=false;$('pickView').focus()
  }catch(e){$('pickMessage').textContent=e.message}
  finally{
   saving=false;list.inert=false;$('pickAll').disabled=$('pickCancel').disabled=false
   $('pickOne').disabled=!items.some(x=>x.id===cur?.id);update()
  }
 }
}
window.addEventListener('s3preferences',()=>{
 roots=[];tags=[];defaultFolder=defaultRoot=''
 if(!dialog.open||pending)return
 if(!dirty())resetPreview()
 target='';source='catalog';resetFilters();reload(0,{initial:true})
})
window.addEventListener('pagehide',()=>{version++;resetPreview();observer.disconnect();thumbs.clear()})
window.sharedLibrary={open,dirty,pending:()=>pending}
})()

