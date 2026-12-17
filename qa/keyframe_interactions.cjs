// Standalone, silent UI regression. Use effects_check.py STAGE SCRATCH --keyframes.
// All edits go through the workbench. Only api('fine', {action:'get'}) is used for readback.
const fs=require('node:fs')
const assert=require('node:assert/strict')
const {chromium}=require(process.env.S3_PLAYWRIGHT||'playwright')
const near=(value,target,tolerance=.002)=>{
 assert(Number.isFinite(value)&&Math.abs(value-target)<=tolerance,
  'expected '+target+' ± '+tolerance+', got '+value)
}
const edits=[],errors=[],checks=[],images={}
const curve=(clip,name)=>clip.keyframes?.[name]||[]
function expectCurve(clip,name,points){
 const keys=curve(clip,name)
 assert.equal(keys.length,points.length,name+' '+JSON.stringify(keys))
 points.forEach(([t,value],i)=>{
  near(keys[i].t,t)
  near(keys[i].value,value)
 })
}
let step='launch'
async function run(browser){
 const page=await browser.newPage({viewport:{width:1600,height:900}})
 page.setDefaultTimeout(6500)
 page.on('pageerror',e=>errors.push(e.message))
 page.on('request',r=>{
  if(!r.url().endsWith('/action'))return
  const d=r.postDataJSON()
  if(d.op==='fine'&&d.action==='edit')edits.push({title:d.title,ops:d.ops})
 })
 const report=()=>fs.writeFileSync('keyframes.json',JSON.stringify({step,checks,edits,images,errors},null,2))
 const pass=label=>{checks.push(label);console.log('PASS',label);report()}
 const shot=label=>page.screenshot({path:'keyframes-'+label+'.png'})
 const frame=()=>page.evaluate(()=>new Promise(ok=>requestAnimationFrame(()=>requestAnimationFrame(()=>ok()))))
 const ready=async()=>{
  await page.waitForFunction(()=>fine.ready()&&fine.view().settled&&!fine.saving())
  await frame()
 }
 const state=()=>page.evaluate(()=>api('fine',{action:'get'}))
 let id
 const read=async()=>(await state()).clips.find(c=>c.id===id)
 const control=action=>page.locator('#fineRoot [data-action="'+action+'"]').first()
 const act=action=>control(action).click()
 const marker=name=>page.locator('#feInspector [data-animate="'+name+'"]').first()
 const input=(name,type='number')=>{
  const attr=type==='number'?'data-prop':'data-slider'
  const match=/^fx\.(\w+)\.value$/.exec(name)
  const s='#feInspector input[type="'+type+'"]'
  return page.locator(s+'['+attr+'="'+name+'"]'+(match?', '+s+'[data-strength="'+match[1]+'"]':'')).first()
 }
 const value=async name=>Number(await input(name).inputValue())
 const rail=page.locator('#feKeyRail i[data-key]')
 const effect=(name,action)=>page.locator('#fineRoot [data-effect="'+name+'"][data-fx="'+action+'"]').first()
 const goto=async seconds=>{
  await page.fill('#feTC',String(seconds))
  await page.press('#feTC','Enter')
  await page.waitForFunction(t=>Math.abs(fine.view().time-t)<.002,seconds)
  await ready()
 }
 const one=async(label,action,{history=false}={})=>{
  step=label
  const before=await page.innerText('#feVersion'),count=edits.length
  await action()
  await page.waitForFunction(v=>fine.ready()&&$('feVersion').textContent!==v,before)
  await ready()
  assert.equal(edits.length-count,history?0:1,label+' must commit once')
 }
 const noWrite=async(label,action)=>{
  step=label
  const before=(await state()).revision,count=edits.length
  await action()
  await ready()
  assert.equal(edits.length,count,label+' unexpectedly submitted an edit')
  assert.equal((await state()).revision,before,label+' unexpectedly changed the revision')
 }
 const activate=name=>one('activate '+name,()=>marker(name).click())
 const write=(name,n)=>one('set '+name+' to '+n,async()=>{
  await input(name).fill(String(n));await input(name).press('Enter')
 })
 const requireMarkers=async names=>{
  for(const name of names){
   assert(await marker(name).isVisible(),'missing animation control for '+name)
   assert(await marker(name).isEnabled(),'disabled animation control for '+name)
  }
 }
 const addEffect=async name=>{
  await act('effectLibrary')
  await page.fill('#feEffectSearch',name)
  await one('add effect '+name,()=>effect(name,'add').click())
 }
 // Compare pixels from the actual program monitor, including the browser's CSS filters.
 const measure=async label=>{
  await ready()
  const pixels=await page.locator('#feOutput').screenshot()
  images[label]=await page.evaluate(async base64=>{
   const bytes=Uint8Array.from(atob(base64),x=>x.charCodeAt(0))
   const bmp=await createImageBitmap(new Blob([bytes],{type:'image/png'}))
   const w=bmp.width,h=bmp.height,ctx=new OffscreenCanvas(w,h).getContext('2d')
   ctx.drawImage(bmp,0,0);bmp.close()
   const rgba=ctx.getImageData(0,0,w,h).data
   let sum=0,chroma=0,edge=0
   for(let i=0;i<rgba.length;i+=4){
    const r=rgba[i],g=rgba[i+1],b=rgba[i+2]
    sum+=(r+g+b)/3;chroma+=Math.max(r,g,b)-Math.min(r,g,b)
    if(i>=4&&i%(4*w))edge+=Math.abs(g-rgba[i-3])
   }
   return {mean:sum/(w*h),chroma:chroma/(w*h),edge:edge/(w*h)}
  },pixels.toString('base64'))
  return images[label]
 }
 const moveKey=async cancel=>{
  const key=rail.nth(1),track=page.locator('#feKeyRail')
  await key.scrollIntoViewIfNeeded()
  const start=await key.boundingBox(),box=await track.boundingBox()
  const x=Math.round(start.x+start.width/2),y=Math.round(start.y+start.height/2),dx=Math.round(box.width*.1)
  const previous=await read(),count=edits.length
  await page.mouse.move(x,y);await page.mouse.down()
  await page.mouse.move(x+dx,y,{steps:10});await frame()
  const held=await key.boundingBox()
  near(held.x-start.x,dx,2.5)
  assert.equal(edits.length,count,'pointermove must not save the key')
  assert.deepEqual((await read()).keyframes,previous.keyframes)
  await shot(cancel?'cancel-held':'drag-held')
  if(cancel){
   await page.keyboard.press('Escape');await page.mouse.up();await ready()
   near((await key.boundingBox()).x,start.x,1.5)
   assert.equal(edits.length,count)
   assert.deepEqual((await read()).keyframes,previous.keyframes)
  }else{
   await one('drag key release',()=>page.mouse.up())
   const after=await read(),a=curve(after,'brightness'),b=curve(previous,'brightness')
   assert.equal(a.length,3)
   near(a[1].t,b[1].t+dx/box.width,.009)
   near(a[1].value,b[1].value)
   assert.deepEqual([a[0],a[2]],[b[0],b[2]])
   await shot('drag-released')
  }
 }
 try{
  await page.goto(process.env.QA_URL)
  await page.waitForFunction(()=>document.documentElement.dataset.desktopReady==='1'&&db.jobs.length===3)
  await page.click('#fineMode')
  await ready()
  const initial=(await state()).clips.find(c=>c.track==='V1')
  id=initial.id
  near(initial.at,0);near(initial.duration,3)
  await page.click('#deliver');await page.selectOption('#mask','off');await page.keyboard.press('Escape')
  // The fixture's independent V2 image/video layer would hide the first V1 picture.
  await one('hide overlay',()=>act('muteV2'))
  await page.locator('[data-lane=V1] [data-clip]').first().click()
  await act('color')
  await requireMarkers(['brightness','contrast','saturation','hue'])
  await goto(1.5)
  const raw=await measure('raw')
  assert(raw.mean>30&&raw.chroma>30,'fixture should show color bars')
  await goto(.6)
  await activate('brightness')
  expectCurve(await read(),'brightness',[[.2,100]])
  await write('brightness',60)
  await goto(2.4)
  await write('brightness',120)
  expectCurve(await read(),'brightness',[[.2,60],[.8,120]])
  await noWrite('select existing key',()=>marker('brightness').click())
  await goto(1.5)
  near(await value('brightness'),90,.15)
  const graded=await measure('graded')
  near(graded.mean/raw.mean,.9,.04)
  await noWrite('previous key',()=>act('prevKey'))
  near(await page.evaluate(()=>fine.view().time),.6)
  await noWrite('next key',()=>act('nextKey'))
  near(await page.evaluate(()=>fine.view().time),2.4)
  await goto(1.5)
  await one('explicit middle key',()=>act('addKey'))
  expectCurve(await read(),'brightness',[[.2,60],[.5,90],[.8,120]])
  assert.equal(await rail.count(),3)
  pass('numeric auto-key, linear brightness in monitor pixels, previous/next and explicit add')

  step='slider live draft'
  const slider=input('brightness','range')
  await slider.scrollIntoViewIfNeeded()
  const b=await slider.boundingBox(),count=edits.length
  await page.mouse.move(b.x+7+(b.width-14)*.45,b.y+b.height/2)
  await page.mouse.down()
  await page.mouse.move(b.x+b.width*.78,b.y+b.height/2,{steps:14})
  await frame()
  const adjusted=await value('brightness')
  assert(adjusted>125)
  assert.equal(edits.length,count)
  expectCurve(await read(),'brightness',[[.2,60],[.5,90],[.8,120]])
  await one('slider release',()=>page.mouse.up())
  expectCurve(await read(),'brightness',[[.2,60],[.5,adjusted],[.8,120]])
  step='Escape during drag'
  await moveKey(true)
  await moveKey(false)
  const brightness=curve(await read(),'brightness')
  await one('undo moved key',()=>act('undo'),{history:true})
  near(curve(await read(),'brightness')[1].t,.5)
  await one('redo moved key',()=>act('redo'),{history:true})
  assert.deepEqual(curve(await read(),'brightness'),brightness)
  pass('slider draft, drag preview, Escape, single write per release, undo and redo')

  await goto(.6)
  await activate('contrast')
  await write('contrast',77)
  await goto(2.4)
  await write('contrast',133)
  await goto(1.5)
  near(await value('contrast'),105,.15)
  await goto(2.4)
  await one('remove second contrast key',()=>act('delKey'))
  await goto(.6)
  await one('remove final contrast key',()=>act('delKey'))
  const flat=await read()
  assert.equal(curve(flat,'contrast').length,0)
  near(flat.contrast,77)
  assert.deepEqual(curve(flat,'brightness'),brightness)
  await act('motion')
  await requireMarkers(['x','y','scale','opacity','rotate'])
  await goto(.6);await activate('x');await write('x',8)
  await goto(2.4);await write('x',28)
  await goto(1.5);await activate('y');await write('y',-8)
  near(await value('x'),18,.1);near(await value('y'),-8,.1)
  const motion=await read()
  expectCurve(motion,'x',[[.2,8],[.8,28]])
  expectCurve(motion,'y',[[.5,-8]])
  assert.deepEqual(motion.keys,initial.keys,'independent motion should not rewrite the linked track')
  assert.deepEqual(curve(motion,'brightness'),brightness)
  await shot('motion')
  pass('independent color and x/y curves, removing last key keeps static value, linked motion retained')

  await act('sound')
  await requireMarkers(['gain','fadeIn','fadeOut'])
  await goto(.6);await activate('gain');await write('gain',-12)
  await goto(2.4);await write('gain',0)
  await goto(1.5);near(await value('gain'),-6,.1)
  await activate('fadeIn');await write('fadeIn',.3)
  expectCurve(await read(),'gain',[[.2,-12],[.8,0]])
  expectCurve(await read(),'fadeIn',[[.5,.3]])
  await shot('audio')
  assert(await page.locator('[data-lane="A1"] [data-clip="'+id+'"] .feLevelHit').count())
  await noWrite('jump from audio marker',()=>page.locator('[data-lane="A1"] [data-clip="'+id+'"] [data-channels="gain"]').first().click())
  near(await page.evaluate(()=>fine.view().time),.6)
  assert.equal(await page.inputValue('#feKeyTrack'),'gain')
  await noWrite('jump from video marker',()=>page.locator('[data-lane="V1"] [data-clip="'+id+'"] [data-channels*="brightness"]').first().click())
  near(await page.evaluate(()=>fine.view().time),.6)
  assert.equal(await page.inputValue('#feKeyTrack'),'brightness')
  pass('linked source audio gain and fade are independent')

  await goto(1.2)
  const sharp=await measure('sharp')
  await addEffect('blur')
  await requireMarkers(['fx.blur.value','fx.blur.enabled'])
  await goto(.6);await activate('fx.blur.value');await write('fx.blur.value',20)
  await goto(2.4);await write('fx.blur.value',80)
  await goto(1.5);near(await value('fx.blur.value'),50,.2)
  await goto(.6);await activate('fx.blur.enabled')
  await goto(1.5)
  await one('animated bypass',()=>effect('blur','bypass').click())
  await goto(2.4)
  await one('animated enable',()=>effect('blur','enable').click())
  const blur=await read()
  expectCurve(blur,'fx.blur.value',[[.2,20],[.8,80]])
  expectCurve(blur,'fx.blur.enabled',[[.2,1],[.5,0],[.8,1]])
  await goto(1.2)
  assert(await effect('blur','bypass').isVisible())
  assert((await measure('blurred')).edge<sharp.edge*.96,'blur must change the program picture')
  await goto(1.8)
  assert(await effect('blur','enable').isVisible())
  assert(await page.locator('[data-info="blur"] + .feFxState.feFxOff').isVisible())
  await shot('stepped-bypass')
  await addEffect('sepia')
  await goto(.6);await activate('fx.sepia.enabled')
  await goto(2.4)
  await one('sepia step off',()=>effect('sepia','bypass').click())
  expectCurve(await read(),'fx.sepia.enabled',[[.2,1],[.8,0]])
  await goto(1.8)
  const filtered=await measure('sepia')
  await goto(2.55)
  const restored=await measure('color');assert(restored.chroma>20&&restored.chroma>filtered.chroma*1.2,'sepia step restores chroma')
  await one('remove animated blur',()=>effect('blur','remove').click())
  const cleaned=await read()
  assert.equal(curve(cleaned,'fx.blur.value').length+curve(cleaned,'fx.blur.enabled').length,0)
  expectCurve(cleaned,'fx.sepia.enabled',[[.2,1],[.8,0]])
  pass('effect strength, stepped toggles, actual blur and sepia preview, removal cleans both curves')

  await act('speed')
  await requireMarkers(['speed'])
  await goto(.6);await activate('speed')
  await goto(2.4);await write('speed',1.5)
  const timed=await read()
  expectCurve(timed,'speed',[[.2,1],[.8,1.5]])
  near(timed.duration,2.4,.005)
  near((await state()).clips.filter(c=>c.track==='V1')[1].at,2.4,.005)
  await goto(1.2);near(await value('speed'),1.25,.01)
  await shot('speed')
  await page.click('#cutMode');await page.click('#fineMode');await ready()
  assert.deepEqual((await read()).keyframes,timed.keyframes)
  assert.deepEqual(errors,[])
  pass('speed integral, ripple, close and reopen readback')
 }catch(e){
  report()
  console.error('Failed during',step,errors)
  await shot('failure')
  throw e
 }
}
;(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true,args:['--mute-audio','--enable-gpu','--disable-background-networking','--no-first-run']})
 try{await run(browser)}finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
