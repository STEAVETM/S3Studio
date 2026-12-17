/* Project-owned transparent text layers. The preview uses the production rasterizer. */
;(() => {
'use strict'
const title={font:'Microsoft YaHei',size:80,bold:true,italic:false,color:'#ffffff',outline:4,outlineColor:'#10121b',
 background:'#10121b',backgroundOpacity:0,align:'center',anchor:'middle'}
const subtitle={...title,size:54,outline:3,anchor:'bottom'}
const template=`
 <form>
  <div class="scHead"><h2>文字与字幕</h2>
   <div class="scTabs" role="group" aria-label="添加方式">
    <button type="button" data-mode="text">文本框</button>
    <button type="button" data-mode="subtitle">单条字幕</button>
    <button type="button" data-mode="srt">导入 SRT</button>
   </div>
  </div>
  <div class="scGrid">
   <div class="scContent">
    <div class="scScreen"><img alt="文字静帧预览" hidden></div>
    <small class="scSummary">静帧预览 · 添加后可在运动面板调整位置和动画</small>
    <div class="scImport" hidden>
     <input name="file" type="file" accept=".srt" aria-label="选择 SRT 文件" hidden>
     <button type="button" class="scChoose">选择 SRT 文件</button>
     <small class="scFilename"></small>
    </div>
    <textarea name="body" rows="3" maxlength="1000" aria-label="文字内容" placeholder="输入文字，回车换行" spellcheck="false" required></textarea>
    <textarea name="source" rows="4" maxlength="500000" aria-label="SRT 时间码及内容" placeholder="也可粘贴 SRT 内容，条目之间以空行分隔" spellcheck="false" hidden></textarea>
   </div>
   <div class="scStyle">
    <label>目标轨道<select name="track">
     <option value="V2">V2 · 叠加</option><option value="V3">V3 · 叠加</option>
     <option value="V4">V4 · 叠加</option><option value="V5">V5 · 叠加</option>
     <option value="S1">S1 · 字幕</option>
    </select></label>
    <div class="scPair">
     <label><span class="scStart">开始 / 秒</span><input name="at" type="number" min="0" max="100000000" step="any" required></label>
     <label>时长 / 秒<input name="duration" type="number" min="0.03333333333333333" max="3600" step="any" value="3" required></label>
    </div>
    <label>字体<select name="font" required>
     <optgroup label="斯普拉遁 3 · 中文">
      <option value="DFPZongYiW7-GB">简中 · 华康新综艺 W7</option>
      <option value="DFPZongYiW9-GB">简中 · 华康新综艺 W9</option>
      <option value="DFPHuaZongW5-B5">繁中 · 華康華綜 W5</option>
      <option value="DFPZongYiW9-B5">繁中 · 華康新綜藝 W9</option>
     </optgroup>
     <optgroup label="斯普拉遁 3 · 拉丁与特殊字形">
      <option>Splatoon1</option><option>Splatoon2</option>
      <option>Sp Alterna</option><option value="Nin-SplatoonSorderNumber">秩序篇 · 数字</option>
     </optgroup>
     <optgroup label="斯普拉遁 3 · 日文与韩文">
      <option>FOT-Kurokane Std EB</option><option>FOT-Rowdy Std EB</option>
      <option value="nintendoP_DotGothic12-M_003">DotGothic 12 · 点阵</option>
      <option>AsiaKCUBE-R</option><option>AsiaKERIN-M</option>
     </optgroup>
     <optgroup label="中文扩展 · 自动补字">
      <option value="Noto Sans CJK SC Bold">Noto Sans CJK · 粗体</option>
      <option value="LXGW WenKai">霞鹜文楷</option>
     </optgroup>
     <optgroup label="系统字体">
     <option value="Microsoft YaHei">微软雅黑</option><option value="DengXian">等线</option>
     <option value="SimHei">黑体</option><option value="SimSun">宋体</option>
     <option value="KaiTi">楷体</option><option value="FangSong">仿宋</option>
     <option>Arial</option><option>Segoe UI</option><option>Impact</option>
     <option value="">输入其他系统字体…</option></optgroup>
    </select></label>
    <label class="scCustom" hidden>系统字体名称<input name="customFont" maxlength="64" autocomplete="off" disabled></label>
    <div class="scPair"><label>字号 / px<input name="size" type="number" min="12" max="300" required></label>
     <label>字色<input name="color" type="color"></label></div>
    <div class="scPair scChecks"><label><input type="checkbox" name="bold">加粗</label><label><input type="checkbox" name="italic">斜体</label></div>
    <div class="scPair">
     <label>水平对齐<select name="align"><option value="left">靠左</option><option value="center">居中</option><option value="right">靠右</option></select></label>
     <label>垂直位置<select name="anchor"><option value="top">顶部</option><option value="middle">中间</option><option value="bottom">底部</option></select></label>
    </div>
    <div class="scPair"><label>描边 / px<input name="outline" type="number" min="0" max="24" step="any" required></label>
     <label>描边颜色<input name="outlineColor" type="color"></label></div>
    <div class="scPair"><label>底色不透明度 / %<input name="backgroundOpacity" type="number" min="0" max="100" step="any" required></label>
     <label>底色<input name="background" type="color"></label></div>
   </div>
  </div>
  <div class="scFoot"><span role="status" aria-live="polite"></span>
   <button type="button" class="scCancel">取消</button>
   <button type="submit" class="scSave">添加文字</button>
  </div>
 </form>`

function open({project,cursor,clip,edit,toast,api}){
 if(!project||document.querySelector('.s3Captions[open]'))return
 const prior=clip&&project.assets.find(m=>m.id===clip.asset)?.caption
 if(clip&&!prior)return toast('请选择要编辑的文字或字幕')
 if(clip&&project.locked.includes(clip.track))return toast('请先解锁 '+clip.track)
 const dialog=document.createElement('dialog')
 dialog.className='s3Captions'
 dialog.setAttribute('aria-label','文字与字幕')
 dialog.innerHTML=template
 const q=s=>dialog.querySelector(s),form=q('form'),fields=form.elements,save=q('.scSave'),message=q('[role=status]')
 const image=q('.scScreen img'),hint=q('.scSummary'),tabs=[...dialog.querySelectorAll('[data-mode]')]
 let mode='',timer,version=0,saving=false,read=0
 const visualTracks=['V2','V3','V4','V5']
 const available=visualTracks.find(track=>!project.locked.includes(track)&&!project.clips.some(c=>
   c.track===track&&c.at<cursor+3-1e-6&&c.at+c.duration>cursor+1e-6))||'V2'
 const getFormat=()=>Object.fromEntries(Object.keys(title).map(name=>{
  if(name==='font'&&!fields.font.value)return [name,fields.customFont.value.trim()]
  const field=fields[name]
  return [name,field.type==='checkbox'?field.checked:field.type==='number'?field.valueAsNumber:field.value]
 }))
 const syncFont=()=>{
  const custom=!fields.font.value
  q('.scCustom').hidden=fields.customFont.disabled=!custom
  fields.font.required=!custom
  fields.customFont.required=custom
 }
 fields.font.onchange=()=>{syncFont();schedule()}
 const setFormat=format=>{
  for(const name of Object.keys(title)){
   const field=fields[name]
   if(field.type==='checkbox')field.checked=format[name]
   else field.value=format[name]
  }
 }
 const content=()=>mode==='srt'?{srt:fields.source.value}:{text:fields.body.value}
 function schedule(){
  if(saving)return
  const tick=++version
  clearTimeout(timer)
  message.textContent=''
  const data=content()
  if(!(data.text||data.srt||'').trim()){
   image.hidden=true
   hint.textContent=mode==='srt'?'按文件时间码导入 S1，可额外设置整体偏移。':'添加后可在运动面板调整位置和动画。'
   return
  }
  timer=setTimeout(async()=>{
   try{
    const result=await api('fine',{action:'captionPreview',track:fields.track.value,...data,format:getFormat()})
    if(tick!==version||!dialog.open)return
    image.src='data:image/png;base64,'+result.image
    image.hidden=false
    const shift=Number(fields.at.value)
    hint.textContent=result.count?'首条预览 · 共 '+result.count+' 条 · '+(result.first+shift).toFixed(3)+' – '+(result.last+shift).toFixed(3)+' 秒':
     '文字原图 · 1920 × 1080 · 运动和效果请在节目监视器查看'
   }catch(e){
    if(tick!==version||!dialog.open)return
    image.hidden=true;hint.textContent='无法显示预览';message.textContent=e.message
   }
  },180)
 }
 function setMode(next){
  if(next===mode)return
  const batch=next==='srt',sub=next!=='text'
  if(!mode||sub!==(mode!=='text')){
   const style=prior?.format||(sub?subtitle:title)
   setFormat(style)
   if(!fields.font.value){fields.font.value='';fields.customFont.value=style.font}
   syncFont()
  }
  mode=next
  tabs.forEach(el=>el.setAttribute('aria-pressed',String(el.dataset.mode===mode)))
  fields.track.value=clip?.track||(sub?'S1':available)
  fields.track.disabled=!!clip||sub
  fields.track.querySelector('[value="S1"]').disabled=!sub
  fields.at.value=clip?.at??(batch?0:+cursor.toFixed(6))
  fields.at.disabled=!!clip
  fields.duration.closest('label').hidden=fields.duration.disabled=batch
  if(clip)fields.duration.value=clip.duration
  q('.scStart').textContent=batch?'偏移 / 秒':'开始 / 秒'
  q('.scImport').hidden=!batch
  fields.source.hidden=fields.source.disabled=!batch
  fields.source.required=batch
  fields.body.hidden=fields.body.disabled=batch
  save.textContent=clip?'保存修改':batch?'导入字幕':sub?'添加字幕':'添加文字'
  schedule()
 }
 tabs.forEach(el=>el.onclick=()=>setMode(el.dataset.mode))
 fields.body.value=prior?.text||''
 if(clip){
  q('.scTabs').hidden=true
  q('h2').textContent=clip.track==='S1'?'编辑字幕':'编辑文本框'
 }
 q('.scChoose').onclick=()=>fields.file.click()
 fields.file.onchange=async()=>{
  const file=fields.file.files[0]
  if(!file)return
  const token=++read
  fields.file.value=''
  try{
   if(file.size>1600000)throw new Error('文件过大，请分段导入')
   const bytes=new Uint8Array(await file.arrayBuffer())
   if(token!==read||!dialog.open||saving)return
   let source
   const charset=bytes[0]===255&&bytes[1]===254?'utf-16le':bytes[0]===254&&bytes[1]===255?'utf-16be':'utf-8'
   try{source=new TextDecoder(charset,{fatal:true}).decode(bytes)}
   catch{source=new TextDecoder('gb18030',{fatal:true}).decode(bytes)}
   if(source.length>500000)throw new Error('单次最多导入 50 万字符')
   fields.source.value=source
   q('.scFilename').textContent=file.name
   schedule()
  }catch(e){message.textContent=e.message||'文件读取失败，请另存为 UTF-8 格式'}
 }
 q('.scCancel').onclick=()=>dialog.close()
 dialog.oncancel=e=>{if(saving)e.preventDefault()}
 dialog.onclose=()=>{version++;read++;clearTimeout(timer);dialog.remove()}
 form.oninput=e=>{if(e.target===fields.source)read++;schedule()}
 form.onsubmit=async e=>{
  e.preventDefault()
  if(saving)return
  const batch=mode==='srt',track=fields.track.value
  if(project.locked.includes(track)){message.textContent='请先解锁 '+track;return}
  const command={op:batch?'srt':'text',...content(),format:getFormat()}
  if(clip)command.id=clip.id
  else command.at=fields.at.valueAsNumber
  if(!batch){
   if(!clip)command.track=track
   if(!clip||fields.duration.valueAsNumber!==clip.duration)command.duration=fields.duration.valueAsNumber
  }
  const label=save.textContent
  clearTimeout(timer);version++;saving=true
  form.inert=true
  message.textContent=batch?'正在生成字幕图片…':'正在保存…'
  try{
   const result=await edit(label,[command],{added:!clip,jump:true,track})
   if(result){
    dialog.close()
    if(batch)toast('已导入 '+(result.clips.length-project.clips.length)+' 条字幕')
   }else message.textContent=document.getElementById('toast')?.textContent||'保存失败，请检查时间和轨道'
  }catch(error){message.textContent=error.message}
  finally{saving=false;form.inert=false}
 }
 setMode(clip?.track==='S1'?'subtitle':'text')
 document.body.append(dialog)
 dialog.showModal()
 fields.body.focus()
}
window.S3Captions={open}
})()
