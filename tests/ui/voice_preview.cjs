// OfflineAudioContext never opens a speaker. Compare against the renderer's
// compensated PCM when a synthesized test input and reference are supplied.
const {chromium}=require(process.env.S3_PLAYWRIGHT||'playwright')
const fs=require('fs'),path=require('path'),assert=require('node:assert/strict')
const base=path.resolve(__dirname,'../../src')
;(async()=>{
 const browser=await chromium.launch({headless:true,channel:'msedge',args:['--mute-audio','--disable-background-networking','--disable-gpu']})
 const server=require('node:http').createServer((req,res)=>{
  const file=req.url.slice(1)
  if(file==='favicon.ico'){res.statusCode=204;return res.end()}
  if(!file){
   res.setHeader('Content-Security-Policy',"default-src 'self'; script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval'")
   res.setHeader('Content-Type','text/html')
   return res.end('<script src="/audio_fx.js"></script>')
  }
  if(['dry.f32','wet.f32'].includes(file)&&process.argv[2])return res.end(fs.readFileSync(path.resolve(process.argv[2],file)))
  if(!['audio_fx.js','voice_worklet.js','voice_core.js','rnnoise.wasm'].includes(file)){res.statusCode=404;return res.end()}
  res.setHeader('Content-Type',file.endsWith('.js')?'text/javascript':'application/wasm')
  res.end(fs.readFileSync(path.join(base,file.endsWith('.js')?'ui/scripts':'assets',file)))
 })
 try{
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve))
  const origin='http://127.0.0.1:'+server.address().port
  const p=await browser.newPage(), errors=[]
  p.on('pageerror',e=>errors.push(e.message))
  p.on('response',r=>{if(!r.ok())errors.push([r.status(),new URL(r.url()).pathname])})
  p.on('console',m=>console.log(m.text()))
  p.on('requestfailed',r=>console.log(r.url(),r.failure()))
  await p.goto(origin)
  const result=await p.evaluate(async reference=>{
   const pcm=async name=>new Float32Array(await (await fetch('/'+name+'.f32')).arrayBuffer())
   const dry=reference?await pcm('dry'):Float32Array.from({length:96200},(_,i)=>(i%2?1:-1)*.3*Math.sin(Math.floor(i/2)*.165))
   const wet=reference?await pcm('wet'):dry
   const len=dry.length/2, delay=1440
   const ctx=new OfflineAudioContext(2,len+delay,48000),inNode=ctx.createBufferSource()
   const buf=inNode.buffer=ctx.createBuffer(2,len,48000)
   for(let c=0;c<2;c++)for(let i=0,data=buf.getChannelData(c);i<len;i++)data[i]=dry[2*i+c]
   const route=new S3Audio.Path(inNode,null,ctx.destination)
   route.update([{id:'vocalRemoval',enabled:true,value:90}])
   await route.loading
   if(!route.voice)throw Error('Worklet not loaded')
   inNode.start()
   const output=await ctx.startRendering()
   let peak=0,early=0
   for(let c=0;c<2;c++){
    const data=output.getChannelData(c)
    for(let i=0;i<delay;i++)early=Math.max(early,Math.abs(data[i]))
    for(let i=0;i<len;i++)peak=Math.max(peak,Math.abs(data[i+delay]-wet[2*i+c]))
   }
   route.update([{id:'vocalRemoval',enabled:false}])
   return {peak,early,disabled:!route.voice,len}
  },!!process.argv[2])
  console.log(result,errors)
  assert.equal(result.disabled,true);assert(result.peak<.00001);assert.equal(result.early,0);assert.deepEqual(errors,[])
 }finally{server.close();await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
