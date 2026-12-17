'use strict'
window.S3Stock={
 init({by,api,esc,attr,key,toast,request,showEffectLibrary}){
  const panel=by('Stock'),search=by('StockSearch')
  let items=[],group='',pending=false,importing=false
  let browseOpen=null,filteredOpen=null
  const weapons=new Map(),state={unit:'',family:'',query:'',ink:''}
  const icon='武器图标',badge='武器等级徽章',decal='武器贴纸',wins='特殊武器胜场徽章'
  const kinds=[icon,badge,decal,wins],styles=['立体','平面','带底','透明','普通','全息']
  const order=['射击枪','爆破枪','滚筒','画笔','蓄力狙击枪','泼桶','旋转枪','机动枪','防空伞','猎鱼弓','刮水刀','副武器','特殊武器','真格鱼虎']
  const url=(a,ink='')=>'/stock-thumb?key='+encodeURIComponent(key)+'&id='+encodeURIComponent(a.id)+'&v='+a.version+
    (ink&&a.ink?'&ink='+encodeURIComponent(ink):'')
  const image=(a,ink='')=>'<img loading="lazy" alt="" src="'+attr(url(a,ink))+'">'
  const tokens=v=>v.trim().toLowerCase().split(/\s+/)
  const index=a=>[a.name,a.group,a.weapon,a.alias,a.code,a.stars?'★'+a.stars+' '+a.stars+'星':''].join(' ').toLowerCase()
  function organize(){
   weapons.clear()
   for(const a of items){
    a.search=index(a)
    if(!a.unit)continue
    if(!weapons.has(a.unit))weapons.set(a.unit,{id:a.unit,name:a.weapon,family:a.family,assets:[]})
    weapons.get(a.unit).assets.push(a)
   }
   for(const w of weapons.values()){
    w.assets.sort((a,b)=>kinds.indexOf(a.category)-kinds.indexOf(b.category)||(a.stars-b.stars)||(a.wins-b.wins)||styles.indexOf(a.style)-styles.indexOf(b.style))
    w.cover=w.assets[0];w.search=w.assets.map(a=>a.search).join(' ')
   }
  }
  async function add(a,ink='',dialog=null){
   if(importing||!a)return
   importing=true
   if(dialog)dialog.setAttribute('aria-busy','true')
   try{
    const p=await request('import',{stock:a.id,...(a.ink&&ink?{ink}:{})})
    if(p){
     dialog?.close()
     showEffectLibrary(false)
     toast('已选入项目素材 · '+a.name)
    }else if(dialog)dialog.querySelector('[role=status]').textContent=document.getElementById('toast')?.textContent||'未能导入，请重试'
   }finally{
    importing=false
    dialog?.removeAttribute('aria-busy')
   }
  }
  function draw(){
   const words=tokens(search.value),match=a=>words.every(w=>a.search.includes(w))
   const folderItems=items.filter(a=>!a.unit)
   const found=folderItems.filter(match)
   const groups=new Map()
   for(const a of found){
    if(group&&a.group!==group)continue
    if(!groups.has(a.group))groups.set(a.group,[])
    groups.get(a.group).push(a)
   }
   const filtered=!!(group||search.value.trim())
   let open=filtered?filteredOpen:browseOpen
   if(open===null||open&&!groups.has(open)){
    open=groups.keys().next().value??null
    if(filtered)filteredOpen=open
    else browseOpen=open
   }
   const n=Array.from(weapons.values()).filter(w=>words.every(q=>w.search.includes(q))).length
   const entry=weapons.get('Roller_Normal_00')||weapons.values().next().value
   const html=a=>'<button type="button" class="feStockItem" data-stock="'+attr(a.id)+'" title="'+attr(a.name+' · 点击添加到项目并预览')+'">'+
    (a.kind==='audio'?'<b>♫</b>':image(a))+'<span>'+esc(a.name)+'</span></button>'
   panel.innerHTML='<div class="feRow feStockPath"><select aria-label="素材目录"><option value="">所有目录</option>'+
    Array.from(new Set(folderItems.map(a=>a.group))).map(g=>'<option '+(g===group?'selected':'')+' value="'+attr(g)+'">'+esc(g)+'</option>').join('')+
    '</select><button type="button" class="feBtn feText" data-refresh>刷新</button></div>'+
    (entry?'<button class="s3WeaponOpen" type="button" data-weapons>'+image(entry.cover)+'<span><b>选择武器</b><small>'+
      (search.value.trim()&&n?'匹配 '+n+' 款武器':'等级徽章、贴纸和图标')+'</small></span><i>›</i></button>':'')+
    ([...groups].map(([g,entries])=>{
     return '<details name="feStockFolders" data-folder="'+attr(g)+'" '+(g===open?'open':'')+'><summary>'+esc(g)+' <small>'+entries.length+'</small></summary><div class="feStockItems">'+entries.map(html).join('')+'</div></details>'
    }).join('')||(!n?'<div class="feNote">没有匹配的素材</div>':''))
  }
  function picker(){
   if(document.querySelector('.s3Weapons[open]'))return
   const d=document.createElement('dialog')
   d.className='s3Weapons';d.setAttribute('aria-label','选择武器素材')
   const all=Array.from(weapons.values()).sort((a,b)=>order.indexOf(a.family)-order.indexOf(b.family)||a.name.localeCompare(b.name,'zh-CN',{numeric:true}))
   const families=[...new Set(all.map(w=>w.family))]
   d.innerHTML='<div class="wpHeader"><h2>武器素材</h2><span>点选徽章、贴纸或图标，自动加入项目素材</span><button type="button" data-close aria-label="关闭">×</button></div>'+
    '<div class="wpLayout"><section class="wpBrowser"><div class="wpFilters"><input type="search" aria-label="搜索武器" placeholder="搜索武器" title="输入武器名称或简称" autocomplete="off" autofocus>'+
    '<select aria-label="武器类型"><option value="">全部类型</option>'+families.map(f=>'<option>'+esc(f)+'</option>').join('')+'</select></div>'+
    '<div class="wpGrid" aria-label="武器列表"></div><div class="wpCount"></div></section>'+
    '<section class="wpDetails" aria-label="当前武器素材"></section></div>'
   const q=s=>d.querySelector(s),grid=q('.wpGrid'),detail=q('.wpDetails'),input=q('input'),family=q('select')
   const inks=[['原色',''],['亮黄','#f9ec36'],['紫色','#8453ff'],['青绿','#1adbb5'],['粉色','#ff4997'],['蓝色','#3595ff'],['橙色','#ff7930'],['白色','#ffffff']]
   let results=[],active,timer
   const title=a=>a.stars?'★ '+a.stars:a.style
   function choose(w){
    active=w
    grid.querySelectorAll('[data-unit]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.unit===w?.id)))
    if(!w){detail.innerHTML='<div class="wpEmpty">没有匹配的武器</div>';return}
    state.unit=w.id
    const block=category=>{
     const list=w.assets.filter(a=>a.category===category)
     if(!list.length)return ''
     const ink=category===icon&&list.some(a=>a.ink)
     return '<div class="wpBlock"><h3>'+category+'</h3><div class="wpTiles '+(category===badge?'wpStars':'')+'">'+list.map(a=>
       '<button type="button" data-stock="'+attr(a.id)+'" aria-label="'+attr(a.name)+'" title="'+attr(a.name+' · 加入项目素材')+'"'+(a.ink?' data-inkable':'')+'>'+
       image(a,state.ink)+'<span>'+esc(title(a))+'</span></button>').join('')+'</div>'+
       (ink?'<div class="wpColors" role="group" aria-label="图标黑色区域换色"><span>黑色区域</span>'+
        inks.map(([label,hex])=>'<button type="button" data-color="'+hex+'" aria-label="'+label+'" title="'+label+'" style="--ink:'+(hex||'#000000')+'">'+(hex?'':'原色')+'</button>').join('')+
        '<label title="自定义颜色"><input type="color" aria-label="自定义颜色" value="'+(state.ink||'#55baff')+'"></label></div>':'')+'</div>'
    }
    detail.innerHTML='<div class="wpName"><div><small>'+esc(w.family)+'</small><h2>'+esc(w.name)+'</h2></div>'+image(w.cover,state.ink)+'</div>'+
     [badge,wins,decal,icon].map(block).join('')+'<div role="status"></div>'
    detail.scrollTop=0
    paintColor()
   }
   function paintColor(){
    if(!active)return
    detail.style.setProperty('--ink',state.ink||'#000000')
    detail.querySelectorAll('[data-color]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.color===state.ink)))
    const custom=q('.wpColors input')
    if(custom){
     custom.classList.toggle('wpCustom',!!state.ink&&!inks.some(i=>i[1]===state.ink))
     if(state.ink)custom.value=state.ink
    }
    for(const b of detail.querySelectorAll('[data-inkable]')){
     const a=active.assets.find(i=>i.id===b.dataset.stock)
     b.querySelector('img').src=url(a,state.ink)
    }
    if(active.cover.ink)q('.wpName img').src=url(active.cover,state.ink)
   }
   function filter(){
    state.family=family.value;state.query=input.value
    const words=tokens(input.value)
    results=all.filter(w=>(!family.value||w.family===family.value)&&words.every(k=>w.search.includes(k)))
    grid.innerHTML=results.map(w=>'<button type="button" data-unit="'+attr(w.id)+'" title="'+attr(w.name)+'">'+image(w.cover)+'<span>'+esc(w.name)+'</span></button>').join('')||
     '<div class="wpEmpty"><button type="button" data-reset>清空筛选</button></div>'
    q('.wpCount').textContent=results.length+' 款武器'
    grid.scrollTop=0
    choose(results.find(w=>w.id===state.unit)||results[0])
    const selected=grid.querySelector('[aria-pressed=true]')
    if(selected)selected.scrollIntoView({block:'nearest'})
   }
   if(search.value.trim()&&all.some(w=>tokens(search.value).every(k=>w.search.includes(k)))){
    state.query=search.value;state.family=''
   }
   input.value=state.query;family.value=state.family
   input.oninput=family.onchange=filter
   grid.onclick=e=>{
    if(e.target.closest('[data-reset]')){input.value=family.value='';filter();input.focus();return}
    const b=e.target.closest('[data-unit]')
    if(b)choose(weapons.get(b.dataset.unit))
   }
   detail.oninput=e=>{
    if(!e.target.matches('input[type=color]'))return
    state.ink=e.target.value==='#000000'?'':e.target.value
    clearTimeout(timer);timer=setTimeout(paintColor,48)
   }
   detail.onclick=e=>{
    const swatch=e.target.closest('[data-color]')
    if(swatch){state.ink=swatch.dataset.color;paintColor();return}
    const b=e.target.closest('[data-stock]')
    if(b)add(active.assets.find(a=>a.id===b.dataset.stock),state.ink,d)
   }
   q('[data-close]').onclick=()=>d.close()
   d.onclose=()=>{clearTimeout(timer);d.remove()}
   document.body.append(d);d.showModal();filter()
  }
  async function load(action='list',force=false){
   if(pending)return
   if(action==='list'&&!force&&items.length)return
   pending=true
   try{
    const data=await api('stock',{action})
    items=data.items;organize()
    if(data.copied){search.value='';group='个人素材 / 我的导入';filteredOpen=null;panel.scrollTop=0;toast('已添加 '+data.copied+' 项个人素材')}
    if(!items.some(a=>!a.unit&&a.group===group))group=''
    draw()
   }catch(e){toast(e.message)}finally{pending=false}
  }
  search.oninput=()=>{filteredOpen=null;panel.scrollTop=0;draw()}
  panel.onchange=e=>{if(e.target.matches('select')){group=e.target.value;search.oninput()}}
  panel.onclick=e=>{
   const heading=e.target.closest('summary')
   if(heading){
    e.preventDefault()
    const folder=heading.parentElement,opening=!folder.open
    for(const other of panel.querySelectorAll('details[open]'))other.open=false
    folder.open=opening
    const active=opening?folder.dataset.folder:''
    if(group||search.value.trim())filteredOpen=active
    else browseOpen=active
    heading.scrollIntoView({block:opening?'start':'nearest'})
    return
   }
   if(e.target.closest('[data-refresh]'))return load('list',true)
   if(e.target.closest('[data-weapons]'))return picker()
   const id=e.target.closest('[data-stock]')?.dataset.stock
   if(id)add(items.find(a=>a.id===id))
  }
  return {load}
 }
}
