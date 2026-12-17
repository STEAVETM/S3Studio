// Run via effects_check.py STAGE SCRATCH --transitions. The fixture has three 3 s V1 clips.
const {chromium}=require(process.env.S3_PLAYWRIGHT||'playwright')
const assert=require('node:assert/strict')
const fs=require('node:fs')
const round=x=>Math.round(x*1000)/1000
const near=(a,b,tol=.002)=>Number.isFinite(a)&&Number.isFinite(b)&&Math.abs(a-b)<=tol
const cases=[],errors=[],failures=[],writes=[]
function check(ok,label){
 if(!ok)failures.push(label)
}
async function test(browser){
 const p=await browser.newPage({viewport:{width:1600,height:900}})
 p.setDefaultTimeout(6500)
 p.on('pageerror',e=>errors.push(e.message))
 p.on('request',r=>{
  if(!r.url().endsWith('/action'))return
  const d=r.postDataJSON()
  if(d.op==='fine'&&!['get','open'].includes(d.action))writes.push({action:d.action,ops:d.ops})
 })
 const shot=name=>p.screenshot({path:'transition-'+name+'.png'})
 const act=id=>p.click('#fineRoot [data-action="'+id+'"]')
 const ready=()=>p.waitForFunction(()=>fine.ready()&&!fine.saving())
 const frames=()=>p.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve()))))
 const state=()=>p.evaluate(async()=>{
  const {revision,version,seconds,clips}=await api('fine',{action:'get'})
  return {revision,version,seconds,otherEnd:Math.max(0,...clips.filter(c=>c.track!=="V1").map(c=>c.at+c.duration)),clips:clips.filter(x=>x.track==='V1').map(({id,at,a,z,duration,transition,overlap})=>({id,at,a,z,duration,transition,overlap}))}
 })
 const change=async fn=>{
  const initial=await p.innerText('#feVersion')
  await fn()
  await p.waitForFunction(v=>fine.ready()&&$('feVersion').textContent!==v,initial)
  await frames()
 }
 const setup=async(n,transition)=>{
  await p.locator('[data-lane=V1] [data-clip]').nth(n).click()
  if(!await p.isVisible('#feTransition'))await act('clip')
  await change(()=>p.selectOption('#feTransition',transition))
 }
 const inspect=async ids=>p.evaluate(ids=>{
  const box=node=>{
   if(!node)return null
   const {left,right,width,top,height}=node.getBoundingClientRect()
   return {left,right,width,top,height}
  }
  const lane=t=>document.querySelector('[data-lane="'+t+'"]')
  const shot=(t,id)=>box(lane(t).querySelector('[data-clip="'+id+'"]'))
  const cut=id=>box(lane('V1').querySelector('[data-cut="'+id+'"]'))
  const number=node=>node?.valueAsNumber??null
  return {
   block:cut(ids[1]),next:cut(ids[2]),
   V1:ids.map(id=>shot('V1',id)),A1:ids.map(id=>shot('A1',id)),
   V2:box(lane('V2').querySelector('[data-clip]')),A2:box(lane('A2').querySelector('[data-clip]')),
   input:number($('feProp-overlap')),slider:number(document.querySelector('input[data-slider=overlap]')),
   guide:$('feTargetLine').hidden?null:box($('feTargetLine')).left,tip:$('feTip').hidden?'':$('feTip').textContent,
   version:$('feVersion').textContent,time:fine.view().time,end:$('feEnd').textContent,
   dirty:fine.dirty(),view:box($('feView'))
  }
 },ids)
 try{
  await p.goto(process.env.QA_URL)
  await p.waitForFunction(()=>document.documentElement.dataset.desktopReady==='1'&&db.jobs.length===3)
  await p.click('#fineMode');await ready()
  await setup(2,'dissolve')
  await setup(1,'wipe')
  await act('fit')
  await p.waitForFunction(()=>fine.view().settled)
  const project=await state(),ids=project.clips.map(c=>c.id)
  assert.deepEqual(project.clips.map(x=>x.duration),[3,3,3])
  assert.equal(project.clips[2].overlap,.5)
  const initial=await inspect(ids)
  assert(initial.block?.width>20)
  const el=p.locator('[data-lane=V1] [data-cut="'+ids[1]+'"]').first()
  const clickMark=writes.length
  await el.click({position:{x:initial.block.width*.28,y:initial.block.height*.53}})
  await frames()
  const click=await inspect(ids)
  check(near(click.time,project.clips[1].at+.25),'click: midpoint')
  check(clickMark===writes.length,'click: unexpected write')
  cases.push({name:'click',time:click.time,writes:writes.length-clickMark})
  const reset=async()=>{
   if((await state()).version!==project.version){
    await change(()=>act('undo'))
    assert.deepEqual((await state()).clips,project.clips,'restore isolated test case')
   }
   await act('fit')
   await el.click()
   await frames()
  }
  async function drag(name,seconds,{edge=false,cancel=false,zoom=false,locked=false}={}){
   if(!locked)await reset()
   if(zoom){await act('zoomIn');await frames()}
   const old=await state(),before=await inspect(ids),block=before.block,clip=old.clips[1]
   const pps=block.width/clip.overlap
   const max=Math.min(3,old.clips[0].duration,clip.duration-old.clips[2].overlap)
   const x=Math.round(block.left+(edge?2:block.width*.44)),y=Math.round(block.top+block.height*.52)
   const delta=Math.round(seconds*pps),base=writes.length,issues=failures.length
   const prefix=name==='left'?'':name+'-'
   const capture=name==='left'||name==='body'||name==='cancel'||name==='zoom'
   const test=(ok,msg)=>check(ok,name+': '+msg)
   const sample=async(dx,point)=>{
    await p.mouse.move(x+dx,y,{steps:6})
    await frames()
    const got=await inspect(ids)
    const overlap=locked?clip.overlap:Math.max(.05,Math.min(max,clip.overlap-dx/pps))
    const shift=(clip.overlap-overlap)*pps
    const matches=(a,b)=>near(a,b,1.6)
    test(matches(got.block?.right,block.right),point+' right edge moved')
    test(matches(got.block?.left,block.left+shift),point+' left edge missed pointer')
    test(matches(got.block?.width,overlap*pps),point+' block width')
    test(near(got.input,overlap,.006),point+' duration input')
    test(near(got.slider,overlap,.006),point+' duration slider')
    if(got.guide!=null)test(matches(got.guide,block.left+shift),point+' guide on wrong side')
    for(const lane of ['V1','A1']){
     for(const i of [1,2])if(before[lane][i]){
      test(matches(got[lane][i]?.left,before[lane][i].left+shift),point+' '+lane+' clip '+(i+1)+' position')
     }
    }
    if(before.next)test(matches(got.next?.left,before.next.left+shift),point+' subsequent transition')
    for(const k of ['V2','A2'])if(before[k])test(matches(got[k]?.left,before[k].left),point+' moved '+k)
    test(got.version===before.version&&writes.length===base,point+' saved while dragging')
    return {dx,overlap:round(overlap),shift:round(shift),got}
   }
   await p.mouse.move(x,y)
   if(capture)await shot(prefix+'before')
   await p.evaluate(()=>document.addEventListener('pointerdown',({target})=>{
    window.dragHit={classes:target.className,cut:target.closest('[data-cut]')?.dataset.cut,edge:target.dataset.edge}
   },{capture:true,once:true}))
   await p.mouse.down()
   const hit=await p.evaluate(()=>window.dragHit)
   test(hit.cut===clip.id,'hit target '+(hit.classes||hit.edge)+' instead of the transition')
   const middle=await sample(Math.round(delta*.5),'halfway')
   const held=await sample(delta,'held')
   if(capture)await shot(prefix+'held')
   test((await state()).revision===old.revision,'server revision changed before release')
   if(cancel)await p.keyboard.press('Escape')
   await p.mouse.up()
   await ready();await frames()
   const final=await state(),now=final.clips[1],after=await inspect(ids),edits=writes.slice(base)
   if(capture)await shot(prefix+'after')
   test(after.guide===null&&!after.tip,'orphaned guide or tooltip')
   if(cancel||locked){
    test(!edits.length&&final.revision===old.revision,'cancel or lock changed project')
    for(const [key,field] of [['block','left'],['block','right'],['next','left']]){
     test(near(before[key]?.[field],after[key]?.[field],1.1),'did not restore '+key+' '+field)
    }
    for(const key of ['input','slider','time'])test(near(before[key],after[key]),'did not restore '+key)
    for(const lane of ['V1','A1'])for(const i of [1,2]){
     test(near(before[lane][i]?.left,after[lane][i]?.left,1.1),'did not restore '+lane+' clip '+(i+1))
    }
   }else{
    const op=edits[0]?.ops?.[0]
    test(edits.length===1&&edits[0]?.action==='edit'&&edits[0].ops?.length===1&&op?.op==='set'&&op.id===clip.id,'expected one edit')
    test(near(op?.overlap,held.overlap,.006)&&near(now.overlap,held.overlap,.006),'incorrect committed duration')
    test(near(now.at+now.overlap,clip.at+clip.overlap),'committed right edge changed in sequence time')
    test(now.a===clip.a&&now.z===clip.z,'transition drag changed source trim')
    test(near(final.clips[2].at,old.clips[2].at+clip.overlap-held.overlap,.006),'incorrect following clip time')
    test(near(final.seconds,Math.max(old.otherEnd,old.clips[2].at+old.clips[2].duration+clip.overlap-held.overlap),.006),'incorrect sequence duration')
    test(near(after.input,now.overlap,.001)&&near(after.slider,now.overlap,.006),'post-release duration mismatch')
    test(near(after.block?.left,after.V1[1]?.left,1.1)&&near(after.block?.left,after.A1[1]?.left,1.1),'post-release linked tracks')
    if(now.overlap<=.051){
     test(await el.evaluate(n=>{
      const box=n.getBoundingClientRect()
      return document.elementFromPoint(box.left+box.width/2,box.top+box.height/2)?.closest('[data-cut]')===n
     }),'minimum block cannot receive midpoint click')
    }
   }
   const result={name,hit,pps:round(pps),before,middle,held,after,edits,old,final,issues:failures.slice(issues)}
   cases.push(result)
   fs.writeFileSync('transition-drag.json',JSON.stringify({cases,failures,errors},null,2))
   const shift=r=>round(r.block.left-block.left)
   console.log(name,JSON.stringify({pointerPx:delta,expectedPx:held.shift,shownPx:shift(held.got),target:held.overlap,
    input:held.got.input,slider:held.got.slider,saved:now.overlap,writes:edits.length,failures:result.issues.length}))
  }
  await drag('left',-.34,{edge:true})
  await drag('body',.21)
  await drag('cancel',-.31,{cancel:true})
  await drag('min',.84)
  await drag('max',-2.32,{edge:true})
  await drag('zoom',-.25,{zoom:true})
  await reset()
  for(const key of ['lockV1','lockA1']){
   await change(()=>act(key))
   await drag(key,-.3,{locked:true})
   await change(()=>act(key))
  }
  await setup(2,'cut')
  await setup(1,'cut')
  await act('fit')
  const timing=x=>[x.seconds,...x.clips.map(({at,a,z,duration})=>[at,a,z,duration])]
  const hardCut=timing(await state())
  assert.equal(hardCut[0],9)
  await setup(1,'squidSpinReveal')
  const reveal=await state()
  assert(reveal.clips[1].overlap>0&&near(reveal.seconds,9-reveal.clips[1].overlap,.001))
  await setup(1,'cut')
  const anchors={zoomPunch:14/60,inkWipe:.25,inkWipeDark:14/60,inkCurtain:1,whipLeft:.24,whipRight:.24,snapBlur:.32,glitchCut:.18,flashCut:.16,spinCut:.30}
  const assertCenter=(s,value,where)=>{
   const mid=(s.block.left+s.block.right)/2
   assert(near(s.V1[1].left,mid,.7)&&near(s.A1[1].left,mid,.7),where+' midpoint')
   assert(near(s.input,value,.001)&&near(s.slider,value,.001),where+' duration')
  }
  for(const [kind,duration] of Object.entries(anchors)){
   await setup(1,kind)
   const current=await state(),now=current.clips[1]
   assert.equal(now.transition,kind)
   assert(near(now.overlap,duration,1e-6),kind+' default')
   assert.deepEqual(timing(current),hardCut,kind+' changed hard cut timing')
   assertCenter(await inspect(ids),duration,kind)
  }
  await setup(1,'zoomPunch')
  await el.click()
  assert(near((await inspect(ids)).time,3))
  async function centerDrag(name,side,dx,{cancel=false,lock=false,zoom=false}={}){
   if(zoom)await act('zoomIn')
   if(lock)await change(()=>act('lockA1'))
   await frames()
   const old=await state(),before=await inspect(ids),block=before.block,duration=old.clips[1].overlap,base=writes.length
   const pps=before.V1[1].width/3
   const x=Math.round(side<0?block.left+2:block.right-2),y=Math.round(block.top+block.height/2)
   const expected=lock?duration:Math.max(.05,Math.min(3,duration+2*side*dx/pps))
   const geometry=(s,where,goal)=>{
    assertCenter(s,goal,name+' '+where)
    assert(near(s.block.width,goal*pps,1),name+' '+where+' width')
    for(const lane of ['V1','A1','V2','A2'])assert.deepEqual(s[lane],before[lane],name+' '+where+' shifted '+lane)
    assert.equal(s.end,before.end)
   }
   await p.mouse.move(x,y)
   if(name==='center-left')await shot('center-before')
   await p.mouse.down()
   await p.mouse.move(x+dx,y,{steps:8})
   await frames()
   const held=await inspect(ids)
   geometry(held,'held',expected)
   if(!lock)assert(near(held.guide,side<0?held.block.left:held.block.right,1))
   assert.equal(writes.length,base)
   assert.equal((await state()).revision,old.revision)
   if(name==='center-left')await shot('center-held')
   if(cancel)await p.keyboard.press('Escape')
   await p.mouse.up()
   await ready();await frames()
   const after=await inspect(ids),actual=await state(),want=cancel||lock?duration:expected
   if(name==='center-left')await shot('center-after')
   geometry(after,'after',want)
   assert.equal(writes.length-base,cancel||lock?0:1)
   assert.deepEqual(timing(actual),hardCut)
   assert(near(actual.clips[1].overlap,want,.0001))
   assert(!after.tip&&after.guide==null)
   cases.push({name,old,before,held,after,expected,writes:writes.slice(base)})
   if(lock)await change(()=>act('lockA1'))
   if(zoom)await act('fit')
   console.log(name,'target',round(expected),'committed',round(actual.clips[1].overlap))
  }
  await centerDrag('center-left',-1,-50)
  await centerDrag('center-right',1,39,{zoom:true})
  await centerDrag('center-cancel',-1,38,{cancel:true})
  await centerDrag('center-lock',1,30,{lock:true})
  await centerDrag('center-min',1,-160)
  await centerDrag('center-max',-1,-300)
  // A 3-second centered outgoing cut reserves 1.5 seconds from the preceding clip.
  await setup(2,'inkWipe')
  const setDuration=async duration=>{await p.fill('#feProp-overlap',String(duration));await change(()=>p.press('#feProp-overlap','Enter'))}
  await setDuration(3)
  await el.click()
  await change(()=>p.selectOption('#feTransition','iris'))
  assert(near(+(await p.getAttribute('#feProp-overlap','max')),1.5))
  await setDuration(1.5)
  const withIris=await state()
  assert(near(withIris.seconds,Math.max(7.5,withIris.otherEnd)))
  await change(()=>p.selectOption('#feTransition','splitOpen'))
  const withSplit=await state()
  assert(near(withSplit.seconds,Math.max(7.5,withSplit.otherEnd)))
  await change(()=>p.selectOption('#feTransition','flashCut'))
  assert.deepEqual(timing(await state()),hardCut)
  fs.writeFileSync('transition-drag.json',JSON.stringify({cases,failures,errors},null,2))
  console.log('PASS squid reveal, 10 centered defaults, both edges, cancel, lock, zoom, min/max and mixed-neighbor coverage')
  assert.deepEqual(errors,[])
  if(failures.length)throw Error(failures.length+' checks failed, see transition-drag.json. '+failures.slice(0,5).join(', '))
  console.log('PASS transition midpoint, live drag geometry, linked tracks, limit, Esc, single write, zoom, V1 and A1 locks')
 }catch(e){
  await shot('failure')
  fs.writeFileSync('transition-drag.json',JSON.stringify({cases,failures,errors,error:e.message},null,2))
  throw e
 }
}
;(async()=>{
 const browser=await chromium.launch({headless:true,channel:'msedge',args:['--mute-audio','--enable-gpu','--no-first-run','--disable-background-networking']})
 try{await test(browser)}finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})


