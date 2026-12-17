// Shared by the preview and the offline renderer. Only the stereo mid enters
// the speech estimator. Keep L-R intact, including during pauses in narration.
;(()=>{
let runtime
function init(module){
 const env={__assert_fail(){throw Error('RNNoise assertion')},emscripten_resize_heap:()=>0}
 const e=new WebAssembly.Instance(module,{env,wasi_snapshot_preview1:{fd_write:()=>0}}).exports
 e.emscripten_stack_init();e.__wasm_call_ctors()
 if(e.rnnoise_get_frame_size()!==480)throw Error('RNNoise frame size')
 return e
}
globalThis.S3Speech=class {
 static delay=960  // two frames of RNNoise lookahead at 48 kHz
 constructor(module){
  const e=this.e=runtime??=init(module)
  this.state=e.rnnoise_create(0)
  this.ptr=e.malloc(480*4)
  if(!this.ptr||!this.state){this.close();throw Error('RNNoise allocation')}
  this.samples=new Float32Array(e.memory.buffer,this.ptr,480)
  this.gate=0
 }
 process(){
  const data=this.samples
  for(let j=0;j<480;j++)data[j]*=32768
  const p=this.e.rnnoise_process_frame(this.state,this.ptr,this.ptr)
  const u=Math.max(0,Math.min(1,(p-.25)/.55))
  const target=Math.max(u*u*(3-2*u),this.gate*.91)
  const step=(target-this.gate)/480
  for(let j=0;j<480;j++)data[j]*=(this.gate+(j+1)*step)/32768
  this.gate=target
  return data
 }
 close(){
  if(this.state)this.e.rnnoise_destroy(this.state)
  if(this.ptr)this.e.free(this.ptr)
  this.ptr=this.state=0
 }
}
})()
