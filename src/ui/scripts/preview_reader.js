// Playback only. No asynchronous callback is allowed to present a frame.
;(()=>{
'use strict'
const FPS=60,BLOCK=30,QUEUE=8,WORKERS=3,MAX_BYTES=24*1024*1024
function unpack(buffer,start){
 if(buffer.byteLength>MAX_BYTES)throw Error('Preview block too large')
 const view=new DataView(buffer),frames=new Map()
 for(let p=0;p<view.byteLength;){
  const frame=view.getUint32(p,true),size=view.getUint32(p+4,true)
  p+=8
  if(frame<start||frame>=start+BLOCK||frames.has(frame)||!size||p+size>view.byteLength)
   throw Error('Invalid preview block')
  frames.set(frame,new Blob([new Uint8Array(buffer,p,size)],{type:'image/jpeg'}))
  p+=size
 }
 return frames
}
function create(host,key,divisor=2){
 const canvas=document.createElement('canvas'),ctx=canvas.getContext('2d',{alpha:false})
 canvas.className='fePreviewCache'
 Object.assign(canvas.style,{position:'absolute',inset:'0',width:'100%',height:'100%',
  objectFit:'contain',pointerEvents:'none',zIndex:'4'})
 canvas.hidden=true
 host.insertBefore(canvas,host.querySelector('#feBox'))
 const blocks=new Map(),ready=new Map(),jobs=new Map()
 let revision=null,ranges=[],target=-1,shown=-1,closed=false
 const align=n=>n-n%BLOCK
 const wanted=n=>n>=target&&n<target+QUEUE
 function hide(){canvas.hidden=true;shown=-1}
 function discard(block){
  blocks.delete(block.start)
  block.request?.abort()
  block.frames.clear()
  for(const [n,image] of ready)if(align(n)===block.start){image.close();ready.delete(n)}
  if(shown>=0&&align(shown)===block.start)hide()
 }
 function reset(){
  hide()
  for(const block of blocks.values())discard(block)
  target=-1
 }
 // Track individual ready frames so a partially filled block can grow without
 // invalidating already decoded pictures. The block object is also its epoch.
 function coverage(start){
  let mask=0
  for(const [from,to] of ranges){
   const lo=Math.max(0,from-start),hi=Math.min(BLOCK,to-start)
   if(hi>lo)mask|=(1<<hi)-(1<<lo)
  }
  return mask
 }
 function sync(){
  if(target<0||closed)return
  const first=align(target),last=align(target+FPS-1)
  for(const b of blocks.values())if(b.start<first||b.start>last)discard(b)
  for(let start=first;start<=last;start+=BLOCK){
   const mask=coverage(start)
   let b=blocks.get(start)
   if(!mask){if(b)discard(b);continue}
   if(b&&(b.mask&~mask)){
    // A sliding window can evict one frame at a time. Preserve the rest.
    b.loaded&=mask
    for(const n of b.frames.keys())if(!(mask&(1<<(n-start)))){
     b.frames.delete(n)
     ready.get(n)?.close()
     ready.delete(n)
     if(shown===n)hide()
    }
   }
   if(!b){
    b={start,frames:new Map(),mask:0,loaded:0,retry:0}
    blocks.set(start,b)
   }
   if(b.mask!==mask){b.mask=mask;b.retry=0}
   if(!b.request&&b.loaded!==mask&&Date.now()>=b.retry)load(b)
  }
 }
 async function load(b){
  const controller=b.request=new AbortController(),mask=b.mask
  try{
   const query=new URLSearchParams({revision,block:b.start,key,divisor})
   const response=await fetch('/preview-block?'+query,{signal:controller.signal,cache:'no-store'})
   if(!response.ok||Number(response.headers?.get('Content-Length'))>MAX_BYTES)throw Error()
   const buffer=await response.arrayBuffer()
   if(controller.signal.aborted)return
   for(const [n,blob] of unpack(buffer,b.start)){
    const bit=1<<(n-b.start)
    if((b.mask&bit)&&!b.frames.has(n)){b.frames.set(n,blob);b.loaded|=bit}
   }
   decode()
  }catch{/* A miss always falls back to the real-time monitor. */}
  finally{
   b.request=null
   if(!controller.signal.aborted&&b.mask!==b.loaded){
    if(mask!==b.mask)load(b)
    else b.retry=Date.now()+400
   }
  }
 }
 async function decodeOne(b,n){
  jobs.set(n,b)
  const blob=b.frames.get(n)
  try{
   const picture=await createImageBitmap(blob)
   if(b.frames.get(n)===blob&&wanted(n))ready.set(n,picture)
   else picture.close()
  }catch{
   if(b.frames.get(n)===blob){
    b.frames.delete(n)
    b.loaded&=~(1<<(n-b.start))
    b.retry=Date.now()+400
   }
  }
  finally{jobs.delete(n);decode()}
 }
 function decode(){
  if(closed||target<0)return
  for(let n=target;n<target+QUEUE&&jobs.size<WORKERS;n++){
   if(ready.has(n)||jobs.has(n))continue
   const b=blocks.get(align(n))
   if(b?.frames.has(n))decodeOne(b,n)
  }
 }
 function update(id,available){
  if(closed)return
  if(id!==revision){reset();revision=id}
  ranges=available||[]
  sync()
  decode()
 }
 function prime(time){
  if(closed||!ctx||typeof createImageBitmap!=='function'||revision==null||!Number.isFinite(time)||time<0||time*FPS>0xffffffff)
   return -1
  const n=Math.floor(time*FPS+1e-8)
  if(n!==target){
   target=n
   for(const [i,image] of ready)if(!wanted(i)){image.close();ready.delete(i)}
  }
  sync()
  decode()
  return n
 }
 function show(time){
  const n=prime(time),image=ready.get(n)
  if(!image){hide();return false}
  if(shown===n)return true
  try{
   if(canvas.width!==image.width)canvas.width=image.width
   if(canvas.height!==image.height)canvas.height=image.height
   ctx.drawImage(image,0,0)
   shown=n
   canvas.hidden=false
   return true
  }catch{hide();return false}
 }
 function release(){
  closed=true
  reset()
  ranges=[]
  canvas.remove()
  canvas.width=canvas.height=0
 }
 return {update,prime,show,hide,release}
}
window.S3PreviewReader={create}
})()
