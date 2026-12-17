import './voice_core.js'
class VoiceRemoval extends AudioWorkletProcessor {
 static get parameterDescriptors(){return [{name:'strength',defaultValue:.9,minValue:0,maxValue:1,automationRate:'k-rate'}]}
 constructor(options){
  super()
  if(sampleRate!==48000)throw Error('Voice removal requires 48 kHz')
  this.engine=new S3Speech(options.processorOptions.module)
  this.left=new Float32Array(S3Speech.delay+480)
  this.right=new Float32Array(this.left.length)
  this.speech=new Float32Array(480)
  this.pos=this.index=0
  this.port.onmessage=({data})=>{
   if(data==='dispose'){this.engine.close();this.done=true}
   if(data==='reset'){this.left.fill(0);this.right.fill(0);this.speech.fill(0);this.pos=this.index=0}
  }
 }
 process(inputs,outputs,params){
  if(this.done)return false
  const l=inputs[0][0],r=inputs[0][1]||l,out=outputs[0],mix=params.strength[0]
  for(let i=0;i<out[0].length;i++){
   const voice=this.speech[this.index]*mix
   out[0][i]=this.left[this.pos]-voice
   out[1][i]=this.right[this.pos]-voice
   const a=this.left[this.pos]=l?l[i]:0,b=this.right[this.pos]=r?r[i]:0
   this.engine.samples[this.index++]=(a+b)*.5
   if(++this.pos===this.left.length)this.pos=0
   if(this.index===480){this.index=0;this.speech.set(this.engine.process())}
  }
  return true
 }
}
registerProcessor('studio-voice-removal',VoiceRemoval)
