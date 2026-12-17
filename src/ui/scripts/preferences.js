/* The project centre and workbench share one native preferences window. */
;(()=>{
 const open=()=>{
   if(window.chrome?.webview)window.chrome.webview.postMessage('preferences')
   else toast('请在 S3 Studio 2 桌面窗口打开首选项')
 }
 const button=document.getElementById('preferences')
 if(button)button.addEventListener('click',open)
 document.addEventListener('keydown',e=>{
   if(!S3Keys.writing(e)&&e.ctrlKey&&e.key===','&&!e.repeat){
     e.preventDefault();e.stopImmediatePropagation();open()
   }
 },true)
 let applied='',loaded=false,serial=0,busy=false
 function createLabels(field,filterId,label,key){
   const picker=$(field),filter=$(filterId)
   const badge=document.createElement('span'),legacy=document.createElement('span'),clear=document.createElement('button')
   legacy.className='soft caption'
   legacy.style.maxWidth='165px'
   clear.className='plain'
   clear.type='button'
   clear.textContent='×'
   clear.setAttribute('aria-label','清除旧'+label+'标注')
   badge.hidden=true
   badge.append(legacy,clear)
   $('title').after(badge)
   picker.disabled=true
   let enabled=[],filterKey='',pickerKey=''
   function current(x){
     const value=x?.[field]||'',old=!!value&&!enabled.includes(value)
     const revision=JSON.stringify([enabled,old,loaded])
     if(revision!==pickerKey){
       pickerKey=revision
       picker.replaceChildren(new Option(old?'更改'+label:label+'待确认',''),...enabled.map(name=>new Option(name,name)))
     }
     picker.value=old?'':value
     picker.disabled=!loaded||!x||busy||!enabled.length
     picker.title=loaded&&!enabled.length?'请在首选项 → '+label+'标签中勾选可用标签':value||'确认本局'+label
     badge.hidden=!loaded||!old
     badge.className='matchOnly'+(badge.hidden?'':' row')
     clear.disabled=busy
     if(old){
       legacy.title=legacy.textContent=value+' · 已停用'
       clear.title='清除原有标注「'+value+'」，恢复待确认'
     }
   }
   function sync(){
     // Keep labels from earlier edits available for search, even after disabling them.
     const names=new Set(enabled)
     for(const x of db.clips)if(x[field])names.add(x[field])
     const revision=JSON.stringify([...names])
     if(revision===filterKey)return false
     filterKey=revision
     const i=filter.selectedIndex,v=filter.value
     filter.replaceChildren(new Option('全部'+label,''),new Option('待确认',''),
       ...Array.from(names,name=>new Option(name,name)))
     if(i===1)filter.selectedIndex=1
     else if(i>1&&names.has(v))filter.value=v
     return i>1&&filter.selectedIndex===0
   }
   async function change(value){
     if(!cur||!loaded||busy||(value&&!enabled.includes(value)))return current(cur)
     busy=true
     for(const node of controls)node.disable()
     try{
       await post(field,{value},(cur.b>0?'已更新本局':'已更新片段')+label)
     }catch(e){toast(e.message);await update()}
     finally{busy=false;window.clipLabels.current(cur)}
   }
   picker.onchange=()=>change(picker.value)
   clear.onclick=()=>change('')
   return {sync,current,disable(){picker.disabled=clear.disabled=true},load(cfg){enabled=cfg[key]||[]}}
 }
 const controls=[createLabels('weapon','wf','武器','enabledWeapons'),createLabels('gameMode','mf','模式','enabledModes')]
 window.clipLabels={
   current(x){for(const node of controls)node.current(x)},
   sync(){for(const node of controls)node.sync()}
 }
 function archiveSettings(cfg){
   const enabled=cfg.autoArchive!==false
   const folder=cfg.sharedFolder||''
   const path=folder?folder.replace(/[\\/]+$/,'')+'\\原录像':'素材库默认目录下的「原录像」'
   window.archiveHint=enabled?'分析录像自动归档到素材库，原文件保留。':'分析录像按原路径入库。请保留原文件。'
   if($('archiveHint'))$('archiveHint').textContent=window.archiveHint
   $('import').title='导入并分析录像。'+window.archiveHint
   $('archivePolicy').textContent=enabled?'自动归档 · 保留原文件':'自动归档已关闭 · 原位引用'
   $('archivePath').title=$('archivePath').textContent=enabled?path:'所有分析录像仍会登记到素材库。请保留原文件和路径。'
   $('pickArchive').textContent=enabled?'同源片段共用一份完整录像，缺少归档时会补存原片。':'自动归档已关闭，片段引用原录像，请保留原文件。'
   for(const el of document.querySelectorAll('[data-recording-archive]')){
     el.textContent='停录并写完后，'+(enabled?'完整录像自动归档到素材库，保留原文件。':'录像按原路径入库，请保留原文件。')+'进度见「任务」。'
     el.title=enabled?path:''
   }
 }
 async function update(){
   const request=++serial
   try{
     const cfg=await api('defaults')
     if(request!==serial)return
     loaded=true
     archiveSettings(cfg)
     let reset=false
     for(const node of controls){
       node.load(cfg)
       if(node.sync())reset=true
       node.current(cur)
     }
     if(reset)list()
     const version=[cfg.renderResolution,cfg.renderFps,cfg.mask].join('-')
     if(applied!==version&&!$('delivery').open){
       $('renderResolution').value=cfg.renderResolution
       $('renderFps').value=cfg.renderFps
       $('mask').value=cfg.mask
       applied=version
     }
   }catch{if(!loaded)window.clipLabels.current(cur)}
 }
 window.addEventListener('s3preferences',update)
 window.addEventListener('focus',update)
 window.addEventListener('DOMContentLoaded',update)
 if(document.readyState!=='loading')update()
})()
