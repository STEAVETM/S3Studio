// Per-deck audio path. Reuse native nodes across frames and rebuild only
// when an effect is inserted, removed, enabled or disabled.
;(()=>{
'use strict'
const modules=new WeakMap()
const voices=new WeakMap()
function loadVoice(ctx){
 if(!voices.has(ctx))voices.set(ctx,(async()=>{
  if(ctx.sampleRate!==48000||!ctx.audioWorklet)throw Error('unavailable')
  const [module]=await Promise.all([
   fetch('/rnnoise.wasm').then(r=>{if(!r.ok)throw Error('model');return r.arrayBuffer()}).then(b=>WebAssembly.compile(b)),
   ctx.audioWorklet.addModule('/voice_worklet.js')
  ])
  return module
 })().catch(error=>{console.warn('Speech processor',error);window.toast?.('人声消除预览不可用，当前播放原声');return null}))
 return voices.get(ctx)
}
function load(ctx){
 if(!modules.has(ctx)){
  modules.set(ctx,ctx.audioWorklet?ctx.audioWorklet.addModule('/audio_limiter.js').then(()=>true,()=>false):Promise.resolve(false))
 }
 return modules.get(ctx)
}
const param=(p,v)=>{if(p.value!==Math.fround(v))p.value=v}
class Path {
 constructor(input,volume,output){
  this.ctx=input.context;this.input=input;this.volume=volume;this.output=output
  this.nodes=[];this.shape=-1;this.ready=false
  this.update([])
 }
 update(effects,master){
  this.current=effects
  let speech=null
  let hp=0,lp=0,width=100,limit=master?.enabled?master.value:null
  for(const f of effects||[]){
   if(!f.enabled)continue
   if(f.id==='vocalRemoval')speech=f.value??90
   if(f.id==='highPass')hp=f.value??120
   if(f.id==='lowPass')lp=f.value??12000
   if(f.id==='stereoWidth')width=f.value??100
   if(f.id==='limiter')limit=f.value??-3
  }
  if(speech!=null&&!this.loading){
   this.loading=loadVoice(this.ctx).then(model=>{
    this.model=model
    if(this.current&&model)this.update(this.current)
   })
  }
  const shape=(hp?1:0)|(lp?2:0)|(width!==100?4:0)|(limit!=null?(this.ready?16:8):0)|(speech!=null&&this.model?32:0)
  if(this.shape!==shape)this.route(shape)
  if(shape&32)param(this.voice.parameters.get('strength'),speech/100)
  if(hp)param(this.hp.frequency,hp)
  if(lp)param(this.lp.frequency,lp)
  if(shape&4){
   param(this.centre.gain,1-width/100)
   param(this.direct.gain,width/100)
  }
  if(limit!=null){
   const linear=10**(limit/20)
   if(shape&16)param(this.limit.parameters.get('ceiling'),linear)
   else{param(this.pre.gain,1/linear);param(this.post.gain,linear)}
  }
 }
 route(shape){
  this.disconnect()
  this.shape=shape
  const ctx=this.ctx,keep=n=>{this.nodes.push(n);return n}
  let tail=this.input
  const append=n=>{tail.connect(n);tail=n;return n}
  const filter=type=>{
   const f=keep(ctx.createBiquadFilter())
   f.type=type;f.Q.value=-3.01029995664
   return append(f)
  }
  if(shape&32){
   this.voice=append(keep(new AudioWorkletNode(ctx,'studio-voice-removal',{
    channelCount:2,channelCountMode:'explicit',outputChannelCount:[2],processorOptions:{module:this.model}
   })))
   this.voice.onprocessorerror=()=>{
    this.model=null
    if(this.current)this.update(this.current)
    window.toast?.('人声消除处理器已停用，当前播放原声')
   }
  }
  if(shape&1)this.hp=filter('highpass')
  if(shape&2)this.lp=filter('lowpass')
  if(shape&4){
   // Centre path is the arithmetic mean on mono downmix. Add the direct
   // stereo signal so that the M component stays constant for any width.
   const direct=this.direct=keep(ctx.createGain()),centre=this.centre=keep(ctx.createGain())
   centre.channelCountMode='explicit';centre.channelCount=1
   const merge=keep(ctx.createGain());merge.channelCountMode='explicit';merge.channelCount=2
   tail.connect(direct);tail.connect(centre)
   direct.connect(merge);centre.connect(merge);tail=merge
  }
  if(this.volume)append(this.volume)
  if(shape&16){
   this.limit=append(keep(new AudioWorkletNode(ctx,'studio-limiter',{
    channelCount:2,channelCountMode:'explicit',outputChannelCount:[2]
   })))
  }else if(shape&8){
   // Ceiling-safe fallback while the local processor initializes.
   this.pre=append(keep(ctx.createGain()))
   append(keep(ctx.createWaveShaper())).curve=new Float32Array([-1,0,1])
   this.post=append(keep(ctx.createGain()))
   load(ctx).then(ready=>{this.ready=ready})
  }
  tail.connect(this.output)
 }
 clear(){
  this.current=null;this.shape=-1
  this.disconnect()
 }
 disconnect(){
  this.voice?.port.postMessage('dispose')
  this.voice=null
  this.limit?.port.postMessage('dispose')
  this.input.disconnect();this.volume?.disconnect()
  for(const n of this.nodes)n.disconnect()
  this.nodes.length=0
  this.hp=this.lp=this.centre=this.direct=this.pre=this.post=this.limit=null
 }
}
window.S3Audio={Path,load,loadVoice}
})()
