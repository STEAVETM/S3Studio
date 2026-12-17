// effects_check.py STAGE SCRATCH --gpu. Compare actual pixels on an
// accelerated Edge canvas with the reference used for paused inspection.
const {chromium}=require(process.env.S3_PLAYWRIGHT||'playwright')
const assert=require('node:assert/strict')
;(async()=>{
 const browser=await chromium.launch({headless:true,channel:'msedge',
  args:['--enable-gpu','--mute-audio','--no-first-run','--disable-background-networking']})
 try{
  const p=await browser.newPage({viewport:{width:1600,height:900}})
  p.setDefaultTimeout(12000)
  const errors=[]
  p.on('pageerror',e=>errors.push(e.message))
  p.on('console',m=>{if(/GL_INVALID|切换到软件合成/.test(m.text()))errors.push(m.text())})
  await p.goto(process.env.QA_URL)
  await p.waitForFunction(()=>document.documentElement.dataset.desktopReady==='1')
  await p.evaluate(()=>{
   const clips=[{effects:[{id:'impact',enabled:true}]}]
   S3Visual.prepare(clips,()=>{})
   S3PreviewFX.prepare(clips)
  })
  await p.waitForFunction(()=>S3PreviewFX.ready()&&S3Visual.rays()?.naturalWidth)
  const result=await p.evaluate(()=>{
   const w=640,h=360
   function make(live){
    const c=document.createElement('canvas');c.width=w;c.height=h
    return c.getContext('2d',{willReadFrequently:!live})
   }
   const base=make(false),cpu=make(false),tmp=make(false),gpu=make(true),scratch=make(true)
   for(let j=0;j<6;j++)for(let i=0;i<8;i++){
    base.fillStyle='hsl('+((i+8*j)*31%360)+' 80% '+(35+5*j)+'% / '+(j?1:i/8)+')'
    base.fillRect(80*i,60*j,80,60)
   }
   const cases=[
    {id:'rgbSplit',angle:31},{id:'impact'},{id:'directionBlur',angle:69},
    {id:'directionBlur',angle:0},{id:'glow'},{id:'chromaKey',r:130,g:230,b:25,value:24},
    {id:'shapeMask',rotation:24,inverse:1},{id:'watercolor'},{id:'pencil'},{id:'sharpen'}
   ]
   const out=[]
   for(const fx of cases){
    const {id,value=75}=fx
    for(const c of [gpu,cpu]){c.globalCompositeOperation='copy';c.drawImage(base.canvas,0,0)}
    if(id==='sharpen'){
     tmp.save();tmp.globalCompositeOperation='copy';tmp.filter='blur(0.5px)';tmp.drawImage(cpu.canvas,0,0);tmp.restore()
     const frame=cpu.getImageData(0,0,w,h),a=frame.data,b=tmp.getImageData(0,0,w,h).data
     for(let i=0;i<a.length;i++)if(i%4!==3)a[i]+=(a[i]-b[i])*value/40
     cpu.putImageData(frame,0,0)
    }else S3Visual.apply(cpu,tmp,w,h,fx,value,()=>{})
    if(!S3PreviewFX.apply(gpu,scratch,w,h,fx,value,id==='impact'?S3Visual.rays():null))throw Error(id)
    const a=cpu.getImageData(0,0,w,h).data,b=gpu.getImageData(0,0,w,h).data
    let err=0,alpha=0
    for(let i=0;i<a.length;i++){
     if(i%4===3)alpha+=Math.abs(a[i]-b[i])
     else err+=Math.abs(a[i]-b[i])*Math.min(a[i|3],b[i|3])/255
    }
    out.push([id,+(err/(w*h*3)).toFixed(3),+(alpha/(w*h)).toFixed(3)])
   }
   return out
  })
  console.log('RGB and alpha mean error in 8-bit levels',result)
  for(const [name,rgb,alpha] of result){
   assert(rgb<3&&alpha<1,name+' preview divergence '+rgb+' '+alpha)
  }
  assert.deepEqual(errors,[])
  assert(await p.evaluate(()=>{S3PreviewFX.release();return !S3PreviewFX.ready()}))
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
