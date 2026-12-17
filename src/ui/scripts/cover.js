'use strict'
window.S3Cover=(()=>{
 const W=1920,H=1080,MAX=60
 const guides=[
  ['xhs-h','小红书横','3:2','#ff8ba7'],['xhs-v','小红书竖','2:3','#ffc079'],
  ['bili-43','B站横','4:3','#4be5d0'],['bili-34','B站竖','3:4','#88baff'],
  ['bili-h','B站横','16:9','#cb9cff'],['bili-v','B站竖','9:16','#e4ee86']
 ]
 const customFonts=new Set(['Splatoon1','Splatoon2','DFPZongYiW9-GB','LXGW WenKai','Noto Sans CJK SC Bold']),loadedFonts=new Set()
 const fonts={'Microsoft YaHei':'微软雅黑',Splatoon1:'Splatoon 1',Splatoon2:'Splatoon 2',
  'DFPZongYiW9-GB':'华康综艺体 W9','LXGW WenKai':'霞鹜文楷','Noto Sans CJK SC Bold':'思源黑体 粗',SimHei:'黑体',SimSun:'宋体',KaiTi:'楷体',DengXian:'等线',
  Arial:'Arial',Impact:'Impact',Georgia:'Georgia',Consolas:'Consolas'}
 const icons={
  text:'M4 7V4h16v3M12 4v16m-4 0h8',
  stock:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
  import:'M5 20h14a2 2 0 0 0 2-2v-6M3 9v9a2 2 0 0 0 2 2M9 4H5a2 2 0 0 0-2 2v3m0 8 6-6 5 5 3-3 4 4M17 2v8m-4-4h8',
  capture:'M3 8V4h5m8 0h5v4m0 8v4h-5m-8 0H3v-4 M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0',
  undo:'M9 5 3 11l6 6M4 11h10q7 0 7 8',redo:'m15 5 6 6-6 6m5-6H10q-7 0-7 8',
  up:'m6 11 6-6 6 6m-6-6v15',down:'m6 13 6 6 6-6m-6 6V4',
  remove:'M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7',
  visibility:'M2 12Q12-3 22 12 12 27 2 12M15 12a3 3 0 1 0-6 0 3 3 0 1 0 6 0',
  hidden:'M3 3l18 18M5 8l-3 4q5 8 13 7m-6-14q8-1 13 7l-3 4',
  duplicate:'M8 8h13v13H8zM4 16H3V3h13v1',
  eyedrop:'M10 5l9 9m-6-6 5-5q3-2 3 3l-5 5m-5-4L4 14l-2 8 8-2 7-7',
  close:'M5 5l14 14M5 19 19 5'
 }
 function icon(id){
  return '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="'+icons[id]+'"/></svg>'
 }
 // Only the fixed UI vocabulary is used in markup. User and file data go through DOM properties.
 const button=(id,label,title=label,graphic=id)=>'<button type="button" data-cv-action="'+id+'" aria-label="'+title+'" title="'+title+'">'+
  (icons[graphic]?icon(graphic):'')+label+'</button>'
 const number=(name,label,min,max)=>'<label>'+label+'<input type="number" data-cv-prop="'+name+'" min="'+min+'" max="'+max+'" step="1"></label>'
 const check=(name,label)=>'<label><input type="checkbox" data-cv-prop="'+name+'">'+label+'</label>'
 const color=(name,label)=>'<label>'+label+'<input type="color" data-cv-prop="'+name+'"></label>'
 function layout(){
  return `
  <div class="cvTop">
   <h2>封面编辑</h2><span class="cvSize">1920 × 1080</span>
   <div class="cvTools">${button('text','文字')}${button('stock','素材库')}${button('import','导入图片')}${button('capture','截取当前帧')}</div>
   <div class="cvHistory">${button('undo','','撤销 (Ctrl+Z)')}${button('redo','','重做 (Ctrl+Y)')}</div>
  </div>
  <div class="cvWork">
   <div class="cvMain">
    <div class="cvGuides" role="group" aria-label="参考线，仅编辑时显示"><b>参考线</b>
     ${guides.map(([id,label,ratio,c])=>'<label style="--guide:'+c+'"><input type="checkbox" data-cv-guide="'+id+'">'+label+' '+ratio+'</label>').join('')}
    </div>
    <div class="cvStage">
     <canvas id="coverCanvas" width="1920" height="1080" tabindex="0" aria-label="封面画布"></canvas>
     <div class="cvEmpty"><b>从一个画面开始</b>截取当前帧，或添加文字和图片</div>
     <canvas class="cvOverlay" aria-hidden="true"></canvas>
    </div>
    <div class="cvInfo">${color('background','背景')}<span class="cvHint"></span><span class="cvZoom"></span></div>
   </div>
   <div class="cvSide">
    <div class="cvInspector">
     <div class="cvSection cvPrompt"><b>图层属性</b><p>选中图层后可调整位置、大小和样式。</p></div>
     <div class="cvSection cvText" hidden>
      <b>文字</b>
      <textarea data-cv-prop="text" aria-label="文字内容" maxlength="500" rows="2" spellcheck="false"></textarea>
      <div class="cvRow"><select data-cv-prop="font" aria-label="字体">${Object.entries(fonts).map(([k,v])=>'<option value="'+k+'">'+v+'</option>').join('')}</select>${number('fontSize','字号',1,2048)}</div>
      <div class="cvRow">${check('bold','粗体')}${check('italic','斜体')}${check('shadow','阴影')}
       <select data-cv-prop="align" aria-label="文字对齐"><option value="left">左对齐</option><option value="center">居中</option><option value="right">右对齐</option></select>
      </div>
      <div class="cvRow">${color('color','字色')}${color('strokeColor','描边')}${number('strokeWidth','粗细',0,40)}</div>
     </div>
     <div class="cvSection cvImage" hidden>
      <div class="cvRow"><b>图片</b><span class="cvFilename"></span></div>
      <div class="cvRow">${button('replace','替换图片')}${button('replaceStock','从素材库替换')}</div>
      <div class="cvRow cvFit">${button('contain','适应画布')}${button('fill','铺满画布')}${button('native','原始大小')}</div>
      <div class="cvRow cvKey">${check('chroma','颜色抠图')}${color('keyColor','移除')}${button('eyedrop','吸色')}</div>
      <div class="cvRow cvKey"><input type="range" data-cv-prop="tolerance" min="0" max="100" aria-label="抠图容差">${number('tolerance','容差',0,100)}</div>
     </div>
     <div class="cvSection cvTransform" hidden>
      <div class="cvRow"><b>变换</b>${button('center','居中')}</div>
      <div class="cvPair">${number('x','中心 X',-100000,100000)}${number('y','中心 Y',-100000,100000)}
       ${number('width','宽度',1,100000)}${number('height','高度',1,100000)}
       ${number('rotation','旋转 °',-36000,36000)}${number('opacity','不透明 %',0,100)}
      </div>
      <div class="cvRow"><label><input type="checkbox" class="cvLock" checked>锁定宽高比</label></div>
     </div>
    </div>
    <div class="cvLayers">
     <div class="cvLayerBar"><b>图层</b><span class="cvCount"></span>${button('up','','上移')}${button('down','','下移')}${button('duplicate','','复制图层')}${button('remove','','删除图层')}</div>
     <div class="cvList"></div>
    </div>
   </div>
  </div>
  <div class="cvBottom">${button('clear','清除封面')}<span class="cvStatus" role="status"></span>${button('cancel','取消')}${button('confirm','确认并设置封面')}</div>`
 }
 const clamp=(x,min,max)=>Math.max(min,Math.min(max,x))
 const round=x=>Math.round(x*100)/100
 const uid=()=>crypto.randomUUID()
 const rad=l=>l.rotation*Math.PI/180
 function rotate(x,y,r){
  return {x:x*Math.cos(r)-y*Math.sin(r),y:x*Math.sin(r)+y*Math.cos(r)}
 }
 const local=(p,l)=>rotate(p.x-l.x,p.y-l.y,-rad(l))
 const inside=(p,l)=>Math.abs(p.x)<=l.width/2&&Math.abs(p.y)<=l.height/2
 function textBox(ctx,l){
  ctx.font=(l.italic?'italic ':'')+(l.bold?'bold ':'')+l.fontSize+'px "'+l.font+'","Microsoft YaHei",sans-serif'
  const lines=l.text.split('\n'),step=l.fontSize*1.25
  const width=Math.max(l.fontSize*.4,...lines.map(line=>ctx.measureText(line).width))
  return {lines,step,width,height:step*lines.length}
 }
 function paintText(ctx,l){
  const {lines,step,width,height}=textBox(ctx,l)
  ctx.scale(l.width/width,l.height/height)
  ctx.textAlign=l.align;ctx.textBaseline='middle';ctx.lineJoin='round'
  ctx.fillStyle=l.color;ctx.strokeStyle=l.strokeColor;ctx.lineWidth=l.strokeWidth
  if(l.shadow){ctx.shadowColor='#000b';ctx.shadowOffsetY=l.fontSize*.045;ctx.shadowBlur=l.fontSize*.09}
  const x=l.align==='center'?0:l.align==='left'?-width/2:width/2
  lines.forEach((line,i)=>{
   const y=(i+.5)*step-height/2
   if(l.strokeWidth)ctx.strokeText(line,x,y)
   ctx.fillText(line,x,y)
  })
 }
 function keyedImage(img,l){
  const result=document.createElement('canvas')
  const scale=Math.min(1,4096/Math.max(img.width,img.height))
  result.width=Math.max(1,Math.round(img.width*scale))
  result.height=Math.max(1,Math.round(img.height*scale))
  const ctx=result.getContext('2d',{willReadFrequently:true})
  ctx.imageSmoothingQuality='high';ctx.drawImage(img,0,0,result.width,result.height)
  const pixels=ctx.getImageData(0,0,result.width,result.height),d=pixels.data
  const rgb=parseInt(l.keyColor.slice(1),16),r=rgb>>16,g=(rgb>>8)&255,b=rgb&255
  const radius=l.tolerance*2.55,soft=Math.min(16,radius*.25)
  for(let i=0;i<d.length;i+=4){
   const distance=(d[i]-r)**2+(d[i+1]-g)**2+(d[i+2]-b)**2
   if(distance<=radius*radius)d[i+3]=0
   else if(distance<(radius+soft)**2)d[i+3]*=(Math.sqrt(distance)-radius)/soft
  }
  ctx.putImageData(pixels,0,0)
  return result
 }
 async function open({api,key,toast,frame,onChange}){
  if(document.getElementById('coverEditor'))return
  const dialog=document.createElement('dialog')
  dialog.id='coverEditor';dialog.setAttribute('aria-label','封面编辑')
  dialog.innerHTML=layout()
  const q=s=>dialog.querySelector(s),all=s=>dialog.querySelectorAll(s)
  const btn=id=>q('[data-cv-action="'+id+'"]')
  const canvas=q('#coverCanvas'),ctx=canvas.getContext('2d',{alpha:false})
  const stage=q('.cvStage'),overlay=q('.cvOverlay'),pen=overlay.getContext('2d')
  const images=new Map(),keyed=new Map(),undo=[],redo=[]
  let design={version:1,background:'#15171d',layers:[]},original='',selected='',revision,confirmed=false
  let busy=false,ready=false,picking=false,drag=null,raf=0,scale=1,edit=null,error=''
  const snapshot=()=>JSON.stringify(design)
  const current=()=>design.layers.find(l=>l.id===selected)
  const missing=l=>l.type==='image'&&(l.unavailable||!images.has(l.source))
  const base=kind=>({id:uid(),type:kind,name:'文字',x:W/2,y:H/2,width:1,height:1,rotation:0,opacity:1,hidden:false})
  const imageURL=id=>'/cover-image?'+new URLSearchParams({key,id})
  const list=q('.cvList'),status=q('.cvStatus')
  btn('capture').hidden=!frame;btn('confirm').className='strong'
  function info(){
   const absent=design.layers.filter(missing)
   const canSave=!absent.length&&design.layers.some(l=>!l.hidden&&l.opacity>0&&(l.type==='image'||l.text.trim()))
   btn('confirm').disabled=!ready||!canSave
   btn('clear').hidden=!confirmed
   btn('undo').disabled=!undo.length;btn('redo').disabled=!redo.length
   status.classList.toggle('cvWarning',!!(absent.length||error))
   status.textContent=error||(absent.length?'缺失 '+absent.length+' 张图片，请替换或删除对应图层。'+(confirmed?'取消后仍可导出原封面。':''):
    '确认后保存图层，导出时生成 PNG 并设置为视频首帧。')
   q('.cvHint').textContent=picking?'点击选中图片取色，Esc 退出':'拖动移动 · 拉角缩放 · 圆点旋转 · 参考线不导出'
   btn('eyedrop').setAttribute('aria-pressed',String(picking))
   q('.cvEmpty').hidden=!!design.layers.length
  }
  function remember(before,id=selected){
   if(before===snapshot())return
   undo.push({before,id});if(undo.length>80)undo.shift()
   redo.length=0;error='';info()
  }
  function endEdit(){
   if(edit){remember(edit.before,edit.id);edit=null}
  }
  function mutate(fn){
   endEdit()
   const before=snapshot(),id=selected
   fn();picking=false;remember(before,id);refresh()
  }
  function history(from,to){
   endEdit()
   if(!from.length)return
   to.push({before:snapshot(),id:selected})
   const s=from.pop();design=JSON.parse(s.before);selected=s.id;picking=false;error='';refresh()
  }
  function drawLayers(){
   const layers=design.layers,index=layers.indexOf(current())
   q('.cvCount').textContent=layers.length
   btn('up').disabled=index<0||index===layers.length-1
   btn('down').disabled=index<=0;btn('remove').disabled=index<0
   btn('duplicate').disabled=index<0||layers.length>=MAX
   list.replaceChildren()
   if(!layers.length)list.textContent='暂无图层'
   for(const l of [...layers].reverse()){
    const row=document.createElement('div')
    row.dataset.cvLayer=l.id;row.classList.toggle('cvSelected',l.id===selected)
    row.classList.toggle('cvMuted',l.hidden);row.classList.toggle('cvMissing',missing(l))
    row.innerHTML=button('visibility','',l.hidden?'显示图层':'隐藏图层',l.hidden?'hidden':'visibility')+
     '<button type="button" data-cv-action="select"><span></span></button>'
    const label=row.querySelector('span')
    label.textContent=(missing(l)?'素材缺失 · ':'')+(l.type==='text'?l.text||'空文本':l.name)
    label.parentNode.title=label.textContent
    if(l.type==='text'||missing(l))label.insertAdjacentHTML('beforebegin',icon(l.type==='text'?'text':'import'))
    else{
     const preview=images.get(l.source).cloneNode()
     preview.alt='';label.before(preview)
    }
    list.append(row)
   }
  }
  function syncValues(skip){
   const l=current()
   for(const el of all('[data-cv-prop]')){
    const prop=el.dataset.cvProp,val=prop==='background'?design.background:l?.[prop]
    if(val===undefined||el===skip)continue
    if(el.type==='checkbox')el.checked=val
    else el.value=typeof val==='number'?round(prop==='opacity'?val*100:val):val
   }
  }
  function refresh(){
   const l=current()
   q('.cvPrompt').hidden=!!l;q('.cvTransform').hidden=!l
   q('.cvText').hidden=l?.type!=='text';q('.cvImage').hidden=l?.type!=='image'
   if(l?.type==='image'){
    const name=q('.cvFilename')
    name.textContent=(missing(l)?'素材缺失 · ':'')+l.name;name.title=name.textContent
    name.classList.toggle('cvWarning',missing(l))
    for(const block of all('.cvKey,.cvFit'))block.hidden=missing(l)
    btn('eyedrop').disabled=l.hidden
   }
   syncValues();drawLayers();info();paint()
   list.querySelector('.cvSelected')?.scrollIntoView({block:'nearest'})
  }
  function select(id){
   endEdit();selected=id;picking=false;error='';refresh()
   q('.cvInspector').scrollTop=0
  }
  function fit(l,mode){
   const img=images.get(l.source)
   const ratio=mode==='native'?1:mode==='fill'?Math.max(W/img.width,H/img.height):Math.min(W/img.width,H/img.height)
   Object.assign(l,{width:img.width*ratio,height:img.height*ratio,x:W/2,y:H/2,rotation:0})
  }
  function resize(l,ratio){
   const factor=clamp(ratio,1/Math.min(l.width,l.height),100000/Math.max(l.width,l.height))
   l.width*=factor;l.height*=factor
  }
  function change(el){
   const prop=el.dataset.cvProp,l=current()
   if(!prop||drag||(!l&&prop!=='background'))return
   if(el.type==='number'&&el.value==='')return
   if(edit?.el!==el){endEdit();edit={before:snapshot(),id:selected,el}}
   let value=el.type==='checkbox'?el.checked:el.value
   if(el.type==='number'||el.type==='range')value=clamp(Number(value),Number(el.min),Number(el.max))
   if(prop==='background')design.background=value
   else if((prop==='width'||prop==='height')&&q('.cvLock').checked){
    const start=JSON.parse(edit.before).layers.find(item=>item.id===l.id)
    l.width=start.width;l.height=start.height;resize(l,value/l[prop])
   }else{
    // Preserve any user-applied scaling (including unlocked proportions) when reflowing the text.
    const before=['font','fontSize','bold','italic','text'].includes(prop)?textBox(ctx,l):null
    l[prop]=prop==='opacity'?value/100:value
    if(before){
     const box=textBox(ctx,l)
     l.width=clamp(l.width*box.width/before.width,1,100000)
     l.height=clamp(l.height*box.height/before.height,1,100000)
     if(prop==='text'){l.name=Array.from(l.text.trim()).slice(0,32).join('')||'文字';drawLayers()}
    }
    if(['keyColor','tolerance'].includes(prop))l.chroma=true
   }
   picking=false;error='';syncValues(el);info();paint()
   btn('undo').disabled=false
  }
  function sourceFor(l){
   const img=images.get(l.source)
   if(!img||!l.chroma||(picking&&l.id===selected))return img
   const k=JSON.stringify([l.source,l.keyColor,l.tolerance])
   if(!keyed.has(k)){
    if(keyed.size>=3)keyed.delete(keyed.keys().next().value)
    keyed.set(k,keyedImage(img,l))
   }
   return keyed.get(k)
  }
  // The output canvas never contains editor chrome. Guides and handles use a separate, screen-sized buffer.
  function render(){
   ctx.fillStyle=design.background;ctx.fillRect(0,0,W,H)
   ctx.imageSmoothingQuality='high'
   for(const l of design.layers){
    if(l.hidden||(picking&&l.id!==selected))continue
    ctx.save()
    ctx.translate(l.x,l.y);ctx.rotate(rad(l));ctx.globalAlpha=picking?1:l.opacity
    if(l.type==='text')paintText(ctx,l)
    else{
     const img=missing(l)?null:sourceFor(l)
     if(img)ctx.drawImage(img,-l.width/2,-l.height/2,l.width,l.height)
     else{
      ctx.fillStyle='#502d33';ctx.fillRect(-l.width/2,-l.height/2,l.width,l.height)
      ctx.fillStyle='#ffd4b0';ctx.textAlign='center';ctx.font='36px "Microsoft YaHei"'
      ctx.fillText('素材缺失',0,0,l.width)
     }
    }
    ctx.restore()
   }
  }
  const corners=[[-1,-1],[1,-1],[1,1],[-1,1]]
  function drawOverlay(){
   const dpr=window.devicePixelRatio||1
   pen.setTransform(dpr,0,0,dpr,0,0)
   pen.clearRect(0,0,overlay.width,overlay.height)
   pen.save()
   pen.translate((stage.clientWidth-W*scale)/2,(stage.clientHeight-H*scale)/2)
   pen.shadowColor='#000';pen.shadowBlur=3
   let index=0
   for(const [id,,ratio,c] of guides){
    if(!q('[data-cv-guide="'+id+'"]').checked)continue
    const [a,b]=ratio.split(':').map(Number),w=H*a/b
    pen.strokeStyle=c;pen.lineWidth=1.75
    pen.setLineDash([8,4]);pen.lineDashOffset=index++*3
    const left=(W-w)*scale/2
    pen.strokeRect(left,0,w*scale,H*scale)
   }
   pen.setLineDash([]);pen.lineDashOffset=0
   const l=current()
   if(l&&!l.hidden&&!picking){
    const w=l.width*scale,h=l.height*scale
    pen.translate(l.x*scale,l.y*scale);pen.rotate(rad(l))
    pen.lineWidth=1.5;pen.strokeStyle='#6cbaff';pen.fillStyle='#fff'
    pen.strokeRect(-w/2,-h/2,w,h)
    pen.beginPath();pen.moveTo(0,-h/2);pen.lineTo(0,-h/2-21);pen.stroke()
    pen.beginPath();pen.arc(0,-h/2-21,5,0,Math.PI*2);pen.fill();pen.stroke()
    for(const [x,y] of corners){
     pen.fillRect(x*w/2-4,y*h/2-4,8,8);pen.strokeRect(x*w/2-4,y*h/2-4,8,8)
    }
   }
   pen.restore()
  }
  function paint(){
   if(!raf)raf=requestAnimationFrame(()=>{raf=0;render();drawOverlay()})
  }
  const observer=new ResizeObserver(()=>{
   scale=Math.max(.001,Math.min((stage.clientWidth-64)/W,(stage.clientHeight-64)/H))
   canvas.style.width=W*scale+'px';canvas.style.height=H*scale+'px'
   overlay.width=Math.round(stage.clientWidth*devicePixelRatio);overlay.height=Math.round(stage.clientHeight*devicePixelRatio)
   q('.cvZoom').textContent=Math.round(scale*100)+'%'
   drawOverlay()
  })
  function point(e){
   const box=canvas.getBoundingClientRect()
   return {x:(e.clientX-box.left)*W/box.width,y:(e.clientY-box.top)*H/box.height}
  }
  function hit(p){
   const l=current()
   if(l&&!l.hidden){
    const {x,y}=local(p,l)
    if(Math.hypot(x*scale,(y+l.height/2)*scale+21)<10)return {l,kind:'rotate',cursor:'grab'}
    for(const [u,v] of corners){
     if(Math.hypot(x-u*l.width/2,y-v*l.height/2)*scale<9)
      return {l,kind:'scale',u,v,cursor:u===v?'nwse-resize':'nesw-resize'}
    }
   }
   if(p.x<0||p.y<0||p.x>W||p.y>H)return
   const target=[...design.layers].reverse().find(item=>!item.hidden&&inside(local(p,item),item))
   if(target)return {l:target,kind:'move',cursor:'move'}
  }
  function pick(p){
   const l=current(),img=images.get(l.source),pos=local(p,l)
   if(!inside(pos,l)||!img)return
   const c=document.createElement('canvas').getContext('2d')
   const x=clamp(Math.floor((pos.x/l.width+.5)*img.width),0,img.width-1)
   const y=clamp(Math.floor((pos.y/l.height+.5)*img.height),0,img.height-1)
   c.drawImage(img,x,y,1,1,0,0,1,1)
   const rgb=c.getImageData(0,0,1,1).data
   if(!rgb[3]){error='此处已透明，请选择有颜色的区域。';info();return}
   mutate(()=>{l.keyColor='#'+Array.from(rgb.slice(0,3),v=>v.toString(16).padStart(2,'0')).join('');l.chroma=true})
  }
  stage.onpointerdown=e=>{
   if(e.button!==0||busy||drag)return
   e.preventDefault()
   canvas.focus({preventScroll:true})
   const p=point(e)
   if(picking)return pick(p)
   const target=hit(p)
   if(!target)return select('')
   select(target.l.id)
   drag={...target,p,id:e.pointerId,start:{...target.l},before:snapshot()}
   stage.setPointerCapture(e.pointerId)
  }
  stage.onpointermove=e=>{
   const p=point(e)
   if(!drag){stage.style.cursor=picking?'crosshair':hit(p)?.cursor||'default';return}
   if(e.pointerId!==drag.id)return
   const {l,start:s,p:a,kind,u,v}=drag
   if(kind==='move'){
    l.x=clamp(s.x+p.x-a.x,-100000,100000);l.y=clamp(s.y+p.y-a.y,-100000,100000)
   }else if(kind==='rotate'){
    const delta=Math.atan2(p.y-s.y,p.x-s.x)-Math.atan2(a.y-s.y,a.x-s.x)
    const degrees=s.rotation+delta*180/Math.PI
    l.rotation=round((e.shiftKey?Math.round(degrees/15)*15:degrees)%360)
   }else{
    const d=rotate(p.x-a.x,p.y-a.y,-rad(s))
    if(q('.cvLock').checked){
     l.width=s.width;l.height=s.height
     resize(l,1+(u*d.x*s.width+v*d.y*s.height)/(s.width**2+s.height**2))
    }else{
     l.width=clamp(s.width+u*d.x,1,100000);l.height=clamp(s.height+v*d.y,1,100000)
    }
    const shift=rotate(u*(l.width-s.width)/2,v*(l.height-s.height)/2,rad(s))
    l.x=clamp(s.x+shift.x,-100000,100000);l.y=clamp(s.y+shift.y,-100000,100000)
   }
   syncValues();paint()
  }
  function stopDrag(cancel){
   if(!drag)return
   const d=drag;drag=null
   if(cancel)Object.assign(d.l,d.start)
   else remember(d.before)
   if(stage.hasPointerCapture(d.id))stage.releasePointerCapture(d.id)
   syncValues();paint()
  }
  stage.onpointerup=stage.onlostpointercapture=e=>{if(drag?.id===e.pointerId)stopDrag(false)}
  stage.onpointercancel=e=>{if(drag?.id===e.pointerId)stopDrag(true)}
  stage.ondblclick=()=>{if(current()?.type==='text')q('textarea').select()}
  stage.onwheel=e=>{
   const l=current()
   if(!l||l.hidden||busy||drag||picking)return
   e.preventDefault()
   mutate(()=>resize(l,e.deltaY<0?1.05:1/1.05))
  }
  async function loadImage(id){
   if(images.has(id))return
   const img=new Image()
   img.src=imageURL(id)
   try{await img.decode()}catch{throw new Error('图片无法读取，请重新选择素材。')}
   images.set(id,img)
  }
  async function addImages(items,replace=null,stock=false){
   if(!items?.length)return
   if(replace)items=items.slice(0,1)
   else if(design.layers.length+items.length>MAX)throw new Error('最多可添加 60 个图层，请减少选择数量。')
   for(const a of items)await loadImage(a.id)
   mutate(()=>{
    for(const a of items){
     const l=replace||{...base('image'),chroma:false,keyColor:'#00ff00',tolerance:20}
     delete l.unavailable;l.source=a.id;l.name=a.name||'图片'
     if(!replace){
      fit(l,'contain')
      if(stock)resize(l,Math.min(1,620/Math.max(l.width,l.height)))
      design.layers.push(l)
     }
     selected=l.id
    }
   })
  }
  function childDialog(title,html){
   const d=document.createElement('dialog')
   d.className='cvChild';d.setAttribute('aria-label',title)
   d.innerHTML=html
   d.onclose=()=>d.remove()
   dialog.append(d);d.showModal()
   return d
  }
  function approve(title,description,action){
   return new Promise(resolve=>{
    const d=childDialog(title,'<h2>'+title+'</h2><p>'+description+'</p><form method="dialog"><button value="cancel" autofocus>取消</button><button value="accept">'+action+'</button></form>')
    d.addEventListener('close',()=>resolve(d.returnValue==='accept'))
   })
  }
  async function library(replace){
   const data=await api('stock',{action:'list'})
   const items=data.items.filter(a=>a.kind==='image')
   const d=childDialog('封面素材库','<div class="cvRow"><h2>封面素材库</h2>'+button('close','','关闭')+'</div>'+
    '<div class="cvRow"><input type="search" placeholder="搜索名称、武器或类别" aria-label="搜索图片" autofocus><select aria-label="素材目录"><option value="">所有目录</option></select></div>'+
    '<div class="cvGrid"></div><div class="cvRow"><span></span>'+button('more','显示更多')+'</div>')
   d.classList.add('cvLibrary')
   const grid=d.querySelector('.cvGrid'),group=d.querySelector('select'),search=d.querySelector('input')
   const more=d.querySelector('[data-cv-action=more]')
   for(const name of new Set(items.map(a=>a.group).filter(Boolean)))group.add(new Option(name,name))
   let found=[],shown=0
   function page(){
    for(const a of found.slice(shown,shown+90)){
     const b=document.createElement('button'),img=new Image(),label=document.createElement('span')
     b.dataset.cvStock=a.id;b.title=label.textContent=a.name
     img.loading='lazy';img.alt='';img.src='/stock-thumb?'+new URLSearchParams({key,id:a.id,v:a.version})
     b.append(img,label);grid.append(b);shown++
     b.onclick=()=>{d.close();run('正在载入图片…',()=>addImages([a],replace,true))}
    }
    d.querySelector('.cvRow>span').textContent='已显示 '+shown+' / '+found.length+' 张图片'
    more.hidden=shown===found.length
   }
   function filter(){
    const words=search.value.trim().toLowerCase().split(/\s+/)
    found=items.filter(a=>{
     if(group.value&&a.group!==group.value)return false
     const index=[a.name,a.group,a.category,a.weapon,a.alias,a.code].join(' ').toLowerCase()
     return words.every(w=>index.includes(w))
    })
    grid.replaceChildren();grid.scrollTop=shown=0
    if(!found.length)grid.textContent='没有匹配的图片'
    page()
   }
   search.oninput=group.onchange=filter;more.onclick=page
   d.querySelector('[data-cv-action=close]').onclick=()=>d.close()
   filter()
  }
  async function run(message,fn){
   if(busy)return
   busy=true;error=''
   dialog.setAttribute('aria-busy','true')
   for(const block of dialog.querySelectorAll(':scope > div'))block.inert=true
   status.textContent=message
   try{await fn()}catch(e){error=e.message||'操作失败，请重试。'}
   finally{
    busy=false;dialog.removeAttribute('aria-busy')
    for(const block of dialog.querySelectorAll(':scope > div'))block.inert=false
    info()
   }
  }
  async function cancel(){
   if(busy)return
   if(drag)return stopDrag(true)
   if(picking){picking=false;info();paint();return}
   if(!dirty()||await approve('放弃本次编辑？','尚未确认的修改将丢失，已设置的封面保持不变。','放弃修改'))dialog.close()
  }
  async function save(clear){
   if(clear&&!await approve('清除封面？','将移除已确认的封面及其图层。导出时不再生成封面 PNG 或替换视频首帧。','清除封面'))return
   await run(clear?'正在清除…':'正在保存封面…',async()=>{
    const request={action:clear?'clear':'confirm',revision}
    if(!clear){
     const fontsBefore=loadedFonts.size
     await loadFonts()
     // Use the actual preview pixels. Only flush outstanding edits or exit colour sampling.
     if(raf||picking||fontsBefore!==loadedFonts.size){
      cancelAnimationFrame(raf);raf=0;picking=false;render()
     }
     request.design=design;request.png=canvas.toDataURL('image/png')
    }
    const result=await api('cover',request)
    original=snapshot()
    dialog.close()
    onChange?.(result)
    toast?.(clear?'已清除封面':'已保存封面和图层')
   })
  }
  async function fontReady(name){
   if(!customFonts.has(name)||loadedFonts.has(name))return
   const face=new FontFace(name,'url("/cover-font?'+new URLSearchParams({key,name})+'")')
   try{await face.load()}catch{throw new Error('字体“'+fonts[name]+'”无法加载，请更换字体后重试。')}
   document.fonts.add(face);loadedFonts.add(name)
  }
  async function loadFonts(){
   for(const l of design.layers)if(l.type==='text')await fontReady(l.font)
  }
  function addText(){
   mutate(()=>{
    const l={...base('text'),text:'封面标题',name:'封面标题',font:'Microsoft YaHei',fontSize:132,bold:true,
     italic:false,shadow:true,color:'#ffffff',strokeColor:'#10121b',strokeWidth:8,align:'center'}
    const {width,height}=textBox(ctx,l)
    Object.assign(l,{width,height});design.layers.push(l);selected=l.id
   })
   q('.cvInspector').scrollTop=0
   q('textarea').focus();q('textarea').select()
  }
  function action(id,row){
   if(busy||drag||!id)return
   endEdit()
   const l=current(),layers=design.layers,i=layers.indexOf(l)
   if(layers.length>=MAX&&['text','stock','capture','import','duplicate'].includes(id)){
    error='最多可添加 60 个图层。';info();return
   }
   switch(id){
    case 'cancel':return cancel()
    case 'clear':return save(true)
    case 'confirm':if(!btn('confirm').disabled)return save(false);return
    case 'undo':return history(undo,redo)
    case 'redo':return history(redo,undo)
    case 'text':return addText()
    case 'import':case 'replace':
     return run('正在导入图片…',async()=>addImages((await api('cover',{action:'import'})).items,id==='replace'?l:null))
    case 'capture':
     return run('正在截取当前帧…',async()=>{
      const source=await frame()
      if(!source)throw new Error('当前帧不可用，请选择有画面的时间点。')
      await addImages((await api('cover',{action:'capture',png:source.toDataURL('image/png')})).items)
     })
    case 'stock':case 'replaceStock':return run('正在打开素材库…',()=>library(id==='replaceStock'?l:null))
    case 'select':return select(row)
    case 'visibility':return mutate(()=>{const item=layers.find(a=>a.id===row);item.hidden=!item.hidden})
   }
   if(!l)return
   switch(id){
    case 'remove':return mutate(()=>{layers.splice(i,1);selected=layers[Math.min(i,layers.length-1)]?.id||''})
    case 'duplicate':return mutate(()=>{
     selected=uid();layers.splice(i+1,0,{...l,id:selected,x:Math.min(100000,l.x+40),y:Math.min(100000,l.y+40)})
    })
    case 'up':case 'down':return mutate(()=>{layers.splice(i,1);layers.splice(i+(id==='up'?1:-1),0,l)})
    case 'center':return mutate(()=>{l.x=W/2;l.y=H/2})
    case 'contain':case 'fill':case 'native':return mutate(()=>fit(l,id))
    case 'eyedrop':picking=!picking;info();paint();return
   }
  }
  const inChild=e=>e.target.closest('dialog')!==dialog
  dialog.onclick=e=>{
   if(inChild(e))return
   action(e.target.closest('button')?.dataset.cvAction,e.target.closest('[data-cv-layer]')?.dataset.cvLayer)
  }
  dialog.oninput=e=>{
   if(inChild(e))return
   const el=e.target
   if(el.dataset.cvGuide)return drawOverlay()
   if(el.dataset.cvProp==='font'&&!loadedFonts.has(el.value)&&customFonts.has(el.value)){
    const font=el.value
    return run('正在加载字体…',async()=>{
     try{await fontReady(font);el.value=font;change(el);endEdit()}
     finally{syncValues()}
    })
   }
   change(el)
  }
  dialog.onchange=e=>{if(!inChild(e)&&e.target.dataset.cvProp){endEdit();syncValues()}}
  dialog.addEventListener('focusout',e=>{if(!inChild(e)&&e.target.dataset.cvProp){endEdit();syncValues()}})
  dialog.onkeydown=e=>{
   e.stopPropagation()
   if(inChild(e)||busy||drag||e.isComposing)return
   const input=S3Keys.writing(e),ctrl=e.ctrlKey||e.metaKey,k=e.key.toLowerCase()
   if(ctrl&&['z','y'].includes(k)&&!input){
    e.preventDefault();return action(k==='y'||e.shiftKey?'redo':'undo')
   }
   if(input)return
   if(k==='delete'||k==='backspace'){e.preventDefault();return action('remove')}
   const dir={arrowleft:[-1,0],arrowright:[1,0],arrowup:[0,-1],arrowdown:[0,1]}[k],l=current()
   if(dir&&l){
    e.preventDefault()
    mutate(()=>{
     l.x=clamp(l.x+dir[0]*(e.shiftKey?10:1),-100000,100000)
     l.y=clamp(l.y+dir[1]*(e.shiftKey?10:1),-100000,100000)
    })
   }
  }
  dialog.oncancel=e=>{if(e.target===dialog){e.preventDefault();cancel()}}
  dialog.onclose=e=>{
   if(e.target!==dialog)return
   observer.disconnect();cancelAnimationFrame(raf);dialog.remove();dirty=()=>false
  }
  document.body.append(dialog);dialog.showModal();observer.observe(stage)
  dirty=()=>ready&&snapshot()!==original
  await run('正在读取封面…',async()=>{
   const result=await api('cover',{action:'get'})
   revision=result.revision;confirmed=result.confirmed
   if(result.design)design=result.design
   for(const l of design.layers){
    if(l.type!=='image')continue
    if(result.missing?.includes(l.source)){l.unavailable=true;continue}
    try{await loadImage(l.source)}catch{l.unavailable=true}
   }
   try{await loadFonts()}catch(e){error=e.message}
   original=snapshot();ready=true
   selected=design.layers.find(missing)?.id||design.layers.at(-1)?.id||''
   refresh()
  })
  if(!ready){dialog.close();toast?.(error||'封面读取失败。')}
 }
 let dirty=()=>false
 return {open,dirty:()=>dirty()}
})()
