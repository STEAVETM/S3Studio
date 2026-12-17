// Use effects_check.py STAGE SCRATCH --start-audio. Capture live Web Audio
// before the muted device to exercise the real HTMLMediaElement signal path.
const {chromium}=require(process.env.S3_PLAYWRIGHT||'playwright')
const assert=require('node:assert/strict')
;(async()=>{
 const browser=await chromium.launch({headless:true,channel:'msedge',args:['--mute-audio','--disable-background-networking','--no-first-run']})
 try{
  const page=await browser.newPage({viewport:{width:1600,height:900}})
  const errors=[]
  page.on('pageerror',e=>errors.push(e.message))
  await page.addInitScript(()=>{
   window.meters=[]
   const create=AudioContext.prototype.createAnalyser
   AudioContext.prototype.createAnalyser=function(){
    const meter=create.call(this)
    meters.push(meter);return meter
   }
   const source=AudioContext.prototype.createMediaElementSource
   window.inputs=[]
   AudioContext.prototype.createMediaElementSource=function(media){
    const node=source.call(this,media)
    inputs.push(media)
    return node
   }
  })
  await page.goto(process.env.QA_URL)
  await page.waitForFunction(()=>document.documentElement.dataset.desktopReady==='1')
  await page.click('#fineMode')
  await page.waitForFunction(()=>fine.ready()&&fine.view().settled)
  const stats=await page.evaluate(async()=>{
   const wait=ms=>new Promise(ok=>setTimeout(ok,ms))
   const playing=()=>inputs.filter(m=>m.getAttribute('src')&&!m.paused)
   function sample(){
    const meter=meters[0],samples=new Float32Array(meter.fftSize)
    meter.getFloatTimeDomainData(samples)
    const peak=samples.reduce((a,x)=>Math.max(a,Math.abs(x)),0)
    return {t:+fine.view().time.toFixed(2),vol:playing().map(m=>[m.tagName,m.volume]),peak:+peak.toFixed(5)}
   }
   fine.control({time:0,transport:'play'})
   const early=[],again=[]
   for(let i=0;i<18;i++){await wait(65);early.push(sample())}
   const levels=playing().map(m=>m.volume)
   fine.control({time:0,transport:'pause'})
   for(let i=0;i<100&&!fine.view(true).settled;i++)await wait(20)
   fine.control({time:0,transport:'play'})
   for(let i=0;i<13;i++){await wait(65);again.push(sample())}
   fine.control({transport:'pause'})
   return {early,again,levels}
  })
  console.log(JSON.stringify({early:stats.early.filter((_,i)=>i%4===0),levels:stats.levels,replay:stats.again[6],errors}))
  assert.equal(errors.length,0)
  assert(stats.early.some(x=>x.t>.2&&x.peak>.001),'opening audio missing')
  assert(stats.levels.length>=2&&stats.levels.every(g=>g===1),'residual media element attenuation')
  assert(stats.again.some(x=>x.t>.2&&x.peak>.001),'no sound after seeking to start')
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
