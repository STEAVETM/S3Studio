// effects_check.py STAGE SCRATCH --frames. Gate an overlay and an effect
// separately to verify a seek never publishes an incomplete presentation.
const {chromium}=require(process.env.S3_PLAYWRIGHT||'playwright')
const assert=require('node:assert/strict')
;(async()=>{
 const browser=await chromium.launch({headless:true,channel:'msedge',args:['--mute-audio','--no-first-run','--disable-background-networking']})
 try{
  const p=await browser.newPage({viewport:{width:1600,height:900}})
  const errors=[]
  p.on('pageerror',e=>errors.push(e.message))
  p.setDefaultTimeout(9000)
  const ready=()=>p.waitForFunction(()=>fine.ready()&&fine.view(true).settled)
  const act=action=>p.click('#fineRoot [data-action="'+action+'"]')
  const seek=time=>p.evaluate(time=>fine.control({time,transport:'pause'}),time)
  const screenshot=name=>p.locator('#feOutput').screenshot({path:'frame-'+name+'.png'})
  const pixels=()=>p.evaluate(()=>[...document.querySelectorAll('#feOverlayLayer .feFxFrame')].map(c=>{
   let hash=0
   for(const v of c.getContext('2d').getImageData(0,0,c.width,c.height).data)hash=((hash*31)|0)+v
   return [hash,c.style.transform,c.style.clipPath,c.parentElement.style.opacity,c.width,c.height]
  }))
  await p.goto(process.env.QA_URL)
  await p.waitForFunction(()=>document.documentElement.dataset.desktopReady==='1'&&db.jobs.length===3)
  await p.click('#fineMode');await ready()
  const version=await p.evaluate(()=>fine.revision())
  await act('fit')
  assert(!await p.locator('#feHead').evaluate(h=>h.classList.contains('feFrameStep')))
  await seek(0)
  for(let i=0;i<4;i++)await act('zoomIn')
  const geom=async()=>p.evaluate(()=>{
   const h=$('feHead'),r=$('feView').getBoundingClientRect(),head=h.getBoundingClientRect()
   const labels=Array.from($('feScale').querySelectorAll('time'),t=>t.textContent).filter(Boolean)
   return {x:head.left-r.left,width:r.width,lead:parseFloat(getComputedStyle(h,'::after').width),
    label:$('feClock').textContent,range:$('feSpan').textContent,labels,time:fine.view().time}
  })
  const x=await p.locator('#feScale').boundingBox()
  await p.mouse.click(x.x+x.width*12.45/33.75,x.y+9);await ready()
  const first=await geom()
  const near=(a,b,d=.00001)=>assert(Math.abs(a-b)<d,JSON.stringify([a,b,d]))
  near(first.time,12/60)
  near(first.x,x.width*12/33.75,.1);near(first.lead,x.width/33.75,.1)
  assert(first.label==='00:00:00:12'&&first.labels.length>2&&first.labels.every(t=>/^\d+:\d\d:[0-5]\d$/.test(t))&&!first.range.includes('.'),JSON.stringify(first))
  await p.keyboard.press('ArrowRight');await ready()
  const second=await geom()
  near(second.x-first.x,first.lead,.1);near(second.time,13/60)
  await act('zoomIn')
  near((await geom()).lead,first.lead*2,.1)
  await p.screenshot({path:'frame-ruler.png'})
  await p.setViewportSize({width:1152,height:640})
  await p.waitForTimeout(250)
  const smaller=await geom()
  near(smaller.lead,smaller.width/16.875,.1)
  const overflow=await p.evaluate(()=>['feSourceTC','feMarkA','feMarkZ','feTC'].map(id=>[id,$(id).scrollWidth-$(id).clientWidth]))
  assert(overflow.every(([,x])=>x<=1),JSON.stringify(overflow))
  await p.keyboard.press('ArrowLeft');await ready()
  near((await geom()).time,12/60)
  assert.equal(await p.evaluate(()=>fine.revision()),version)
  console.log('PASS click, forward/back, position, one-frame width, zoom, resize, timecodes and unchanged history',JSON.stringify(first))
  await p.setViewportSize({width:1600,height:900})
  await p.evaluate(async()=>{
   const state=await api('fine',{action:'get'})
   const img=state.clips.find(c=>c.track==='V2'&&Math.abs(c.at-2.4)<.001)
   const shots=state.clips.filter(c=>c.track==='V1')
   const effects=[{id:'vignette',enabled:true,value:25},{id:'glow',enabled:true,value:15}]
   const ops=[{op:'set',id:shots[0].id,effects},
     {op:'set',id:shots[1].id,transition:'inkWipe',overlap:.3,effects:[...effects,{id:'impact',enabled:true,value:70}]}]
   for(let i=3;i<=5;i++)ops.push({op:'add',track:'V'+i,asset:img.asset,at:2.4,z:1.2,
    effects:[{id:'blur',enabled:true,value:12}],
    keyframes:{scale:[{t:0,value:17},{t:1,value:32}],x:[{t:0,value:20*i-80},{t:1,value:20*i-82}]}})
   const r=await api('fine',{action:'edit',title:'multi-layer step QA',revision:state.revision,ops})
   if(!r.clips)throw Error('test setup failed')
   fine.close()
   const decode=HTMLImageElement.prototype.decode
   const slowImage=new Promise(resolve=>window.releaseImage=resolve)
   const slowMask=new Promise(resolve=>window.releaseMask=resolve)
   HTMLImageElement.prototype.decode=async function(){
    const url=this.src
    await decode.call(this)
    if(url.includes('deck=program7')){window.imageReady=true;await slowImage}
    if(url.endsWith('/hit-rays.png')){window.maskReady=true;await slowMask}
   }
   await fine.open()
  })
  await ready()
  const before=await screenshot('before')
  await seek(2.65)
  await p.waitForFunction(()=>window.imageReady&&window.maskReady)
  await p.waitForTimeout(160)
  assert(!await p.evaluate(()=>fine.view().settled))
  assert(before.equals(await screenshot('waiting-image')),'incomplete layers flashed before V5 decoded')
  await p.evaluate(()=>releaseImage());await ready()
  const full=await screenshot('stack')
  const decoded=await pixels()
  assert(!before.equals(full))
  assert.equal(await p.locator('#feOverlayLayer .fePicture[style*="visibility: visible"]').count(),4)
  await seek(2.98333333333);await ready()
  const ink=await screenshot('ink')
  await seek(3.1);await p.waitForTimeout(160)
  assert(!await p.evaluate(()=>fine.view().settled))
  assert(ink.equals(await screenshot('waiting-mask')),'transition cleared while waiting for impact')
  await p.evaluate(()=>releaseMask());await ready()
  assert(!ink.equals(await screenshot('impact')))
  console.log('PASS five-layer frame held pixel-for-pixel with delayed PNG and delayed mask across transition')
  await seek(2.65);await ready()
  assert.deepEqual(await pixels(),decoded)
  assert(full.equals(await screenshot('reverse')))
  await p.evaluate(()=>{
   for(let i=0;i<15;i++)fine.control({time:i%2?4.67:2.85,transport:'pause'})
   fine.control({time:2.65,transport:'pause'})
  })
  await ready();await p.waitForTimeout(220);await ready()
  assert.deepEqual(await pixels(),decoded)
  assert(full.equals(await screenshot('burst')),'stale seek painted after newest frame')
  assert.deepEqual(errors,[])
  console.log('PASS burst and reverse seeks restore identical finished frame')
  // Hidden Chromium decoders may keep a stale playback-quality counter.
  // Verify image content advances while it stays frozen, including an
  // interval with zero-strength impact that must run on the native path.
  await p.evaluate(async()=>{
   const state=await api('fine',{action:'get'}),first=state.clips.find(c=>c.track==='V1')
   const next=await api('fine',{action:'edit',title:'test sampled clock',revision:state.revision,ops:[
    {op:'set',id:first.id,effects:[{id:'impact',enabled:true,value:0}],
     keyframes:{'fx.impact.value':[{t:0,value:0},{t:.15,value:0},{t:.16,value:45},{t:1,value:45}]}}
   ]})
   if(!next.clips)throw Error('clock fixture failed')
   HTMLVideoElement.prototype.getVideoPlaybackQuality=()=>({totalVideoFrames:7,droppedVideoFrames:0})
   fine.close();await fine.open()
  })
  await ready();await seek(.2);await ready()
  const clock=await p.evaluate(async()=>{
   const sample=document.createElement('canvas').getContext('2d',{willReadFrequently:true})
   sample.canvas.width=24;sample.canvas.height=16
   const seen=new Set(),start=performance.now()
   let direct=0
   fine.control({time:.2,transport:'play'})
   while(performance.now()-start<4500&&fine.view().time<1.65){
    await new Promise(requestAnimationFrame)
    const t=fine.view().time
    const deck=document.querySelector('#feMainLayer .fePicture[style*="visibility: visible"]')
    // The ahead buffer can take over during this test. Sample the presented
    // canvas, never a deck hidden beneath the prerendered frame.
    const fx=document.querySelector('#feOutput .fePreviewCache:not([hidden])')||deck?.querySelector('canvas.feFxFrame')
    if(t<.44&&!deck?.querySelector('canvas.feFxFrame')&&deck?.querySelector('video')?.style.visibility!=='hidden')direct++
    if(t<.52||!fx)continue
    sample.drawImage(fx,0,0,24,16)
    let hash=0
    for(const v of sample.getImageData(0,0,24,16).data)hash=Math.imul(hash,31)+v
    seen.add(hash)
   }
   fine.control({transport:'pause'})
   return {direct,unique:seen.size}
  })
  assert(clock.direct>0&&clock.unique>=15,JSON.stringify(clock))
  assert.deepEqual(errors,[])
  console.log('PASS native zero-strength and changing sampled frames with constant decode counter',clock)
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
