// Same stereo gain for both channels. Bounded ring buffers and a monotonic
// queue keep lookahead independent of the length of the source recording.
class StudioLimiter extends AudioWorkletProcessor {
 static get parameterDescriptors(){
  return [{name:'ceiling',defaultValue:.70794578,minValue:0,maxValue:1,automationRate:'k-rate'}]
 }
 constructor(){
  super()
  this.delay=Math.round(sampleRate*.005)
  this.release=Math.exp(-1/(sampleRate*.08))
  this.reduction=0
  this.alive=true
  this.port.onmessage=()=>{this.alive=false}
  this.size=this.delay+2
  this.l=new Float32Array(this.size)
  this.r=new Float32Array(this.size)
  this.peaks=new Float32Array(this.size)
  this.at=new Float64Array(this.size)
  this.window=new Float32Array(this.delay)
  this.sum=0
  this.head=this.tail=this.time=0
 }
 process(inputs,outputs,params){
  const src=inputs[0],out=outputs[0],limit=params.ceiling[0]
  const n=this.size,left=src[0],right=src[1]||left
  let a=this.head,b=this.tail
  for(let i=0;i<out[0].length;i++){
   const t=this.time++,index=t%n,read=(index+2)%n
   const x=this.l[index]=left?left[i]:0,y=this.r[index]=right?right[i]:0
   const peak=Math.max(Math.abs(x),Math.abs(y))
   const need=peak>limit?1-limit/peak:0
   if(a!==b&&this.at[a]<=t-this.delay)a=(a+1)%n
   while(a!==b&&this.peaks[(b+n-1)%n]<=need)b=(b+n-1)%n
   this.peaks[b]=need;this.at[b]=t;b=(b+1)%n
   const win=t%this.delay
   this.sum+=this.peaks[a]-this.window[win]
   this.window[win]=this.peaks[a]
   this.reduction=Math.max(this.sum/this.delay,this.reduction*this.release)
   const gain=1-this.reduction
   out[0][i]=this.l[(read+1)%n]*gain
   out[1][i]=this.r[(read+1)%n]*gain
  }
  this.head=a;this.tail=b
  return this.alive
 }
}
registerProcessor('studio-limiter',StudioLimiter)
