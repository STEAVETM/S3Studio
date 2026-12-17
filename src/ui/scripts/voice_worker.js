// Fixed-size float32 mono blocks via the anonymous pipes of the renderer.
import './voice_core.js'
const model=await WebAssembly.compile(await Deno.readFile(new URL('./rnnoise.wasm',import.meta.url)))
const engine=new S3Speech(model), pcm=new Float32Array(480*8), bytes=new Uint8Array(pcm.buffer)
try{
 outer:for(;;){
  let pos=0
  while(pos<bytes.length){
   const n=Deno.stdin.readSync(bytes.subarray(pos))
   if(n===null)break outer
   pos+=n
  }
  for(let i=0;i<pcm.length;i+=480){
   engine.samples.set(pcm.subarray(i,i+480))
   pcm.set(engine.process(),i)
  }
  for(let i=0;i<bytes.length;)i+=Deno.stdout.writeSync(bytes.subarray(i))
 }
}finally{engine.close()}
