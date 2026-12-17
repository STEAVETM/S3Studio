/* An OBS recording grows in complete keyframe fragments. Keep the same HTMLMediaElement
   and append only complete samples. The index and all payloads refer to the same recording. */
;(()=>{
 const MP4=/\.(mp4|m4v|mov)$/i
 const pollMs=340, budget=64*1024*1024
 let session=null
 const bin=s=>Uint8Array.from(atob(s),c=>c.charCodeAt(0))
 const aborted=()=>new DOMException('Superseded','AbortError')
 function once(el,event,signal,fn){
  return new Promise((resolve,reject)=>{
   if(signal.aborted)return reject(aborted())
   const cleanup=()=>{
    clearTimeout(timer);el.removeEventListener(event,ok);el.removeEventListener('error',fail)
    signal.removeEventListener('abort',cancel)
   }
   const ok=()=>{cleanup();resolve()}
   const fail=()=>{cleanup();reject(Error('OBS '+event))}
   const cancel=()=>{cleanup();reject(aborted())}
   const timer=setTimeout(fail,6500)
   signal.addEventListener('abort',cancel,{once:true})
   el.addEventListener(event,ok,{once:true})
   el.addEventListener('error',fail,{once:true})
   try{fn?.()}catch(e){cleanup();reject(e)}
  })
 }
 function detach(){
  const s=session
  if(!s)return
  session=null
  clearTimeout(s.timer);s.controller.abort()
  if(s.sb?.updating&&s.ms.readyState==='open'){try{s.sb.abort()}catch{}}
  if(s.url)URL.revokeObjectURL(s.url)
  if(s.url&&s.el===v&&v.src===s.url)currentSrc=''
  s.pieces.clear()
 }
 const valid=s=>s===session&&s.el===v&&s.job===job?.id&&mode!=='fine'&&!closed
 const matches=j=>session&&valid(session)&&session.job===j.id
 function fallback(s){
  if(!valid(s))return
  const t=ready?v.currentTime:s.time,go=ready?!v.paused:s.go
  detach()
  source(job,t,go,true,true)
 }
 async function info(s,params){
  const r=await fetch('/fragments?'+new URLSearchParams({job:s.job,...params}),{headers,signal:s.signal})
  if(!valid(s))throw aborted()
  if(!r.ok)throw Error('fragment index '+r.status)
  return r.json()
 }
 function schedule(s,delay=pollMs){
  if(!valid(s))return
  clearTimeout(s.timer)
  if(s.busy){if(!delay)s.again=true;return}
  s.timer=setTimeout(()=>pump(s),delay)
 }
 function buffered(s,t,margin=.035){
  const b=s.sb.buffered
  for(let i=0;i<b.length;i++)if(t>=b.start(i)-.03&&t<b.end(i)-margin)return b.end(i)
  return 0
 }
 async function evict(s,now,need){
  // Remove whole, unrelated stretches first. Avoid trimming inside the active GOP.
  const b=s.sb,drop=[],known=[...s.pieces.values()]
  let total=known.reduce((n,p)=>n+p.bytes,0)+need
  const pinned=p=>p.start<=now+.5&&p.end>=now-.5
  for(const p of known.sort((x,y)=>Math.abs(now-y.start)-Math.abs(now-x.start))){
   if(pinned(p))continue
   if(p.end<now-10||p.start>now+19||total>budget){
    drop.push(p);total-=p.bytes
   }
  }
  if(!drop.length)return
  // A SourceBuffer removal also invalidates dependent frames up to the next RAP.
  const low=drop.filter(p=>p.end<now),high=drop.filter(p=>p.start>now)
  for(const group of [low,high]){
   if(!group.length)continue
   const a=Math.min(...group.map(p=>p.start)),z=Math.max(...group.map(p=>p.end))
   await once(b,'updateend',s.signal,()=>b.remove(Math.max(0,a-.0001),Math.max(.001,z-.0001)))
   for(const p of known)if(p.start>=a-.001&&p.end<=z+.001)s.pieces.delete(p.seq)
  }
 }
 async function append(s,item,limit,now){
  const {seq,dataSize:size,dataOffset:offset,start,end}=item
  if(s.pieces.has(seq)&&buffered(s,(start+end)/2))return
  if(!(size>0&&size<=96*1024*1024&&offset+size<=limit))throw Error('fragment size')
  await evict(s,now,size)
  const head=bin(item.header),payload=new Uint8Array(head.length+size)
  payload.set(head)
  const r=await fetch('/video?job='+s.job+'&limit='+limit+'&key='+key,{
   headers:{Range:'bytes='+offset+'-'+(offset+size-1)},signal:s.signal
  })
  if(r.status!==206||Number(r.headers.get('Content-Length'))!==size)throw Error('short OBS range')
  const reader=r.body.getReader()
  let pos=head.length
  while(pos<payload.length){
   const {value,done}=await reader.read()
   if(done)break
   payload.set(value,pos);pos+=value.byteLength
  }
  reader.releaseLock()
  if(pos!==payload.length||!valid(s))throw aborted()
  await once(s.sb,'updateend',s.signal,()=>s.sb.appendBuffer(payload))
  s.pieces.set(seq,{seq,start,end,bytes:size})
 }
 function latest(s,d){
  if(!d.supported||d.epoch!==s.epoch||d.duration<s.end-.05)return false
  s.last=d.last;s.end=d.duration
  if(s.ms.readyState==='open'&&s.ms.setLiveSeekableRange)s.ms.setLiveSeekableRange(0,s.end)
  if(ready&&Math.abs(videoSpan-s.end)>.001){
   videoSpan=s.end
   if(!drag&&!windowDrag)describe()
   else s.repaint=true
  }
  return true
 }
 async function fill(s,now,index){
  const edge=buffered(s,now)
  if(edge&&edge>Math.min(s.end-.07,now+11))return
  if(index?.expired)throw Error('live index expired')
  if(!index||index.segments?.[0]?.start>now+.05){
   // Use a time lookup for a discontinuous seek and an exclusive sequence cursor otherwise.
   let last
   for(const p of s.pieces.values())if(edge&&Math.abs(p.end-edge)<.12)last=p
   if(last&&last.seq>=s.last)return
   index=await info(s,last?{after:last.seq,count:3}:{time:now,count:4})
   if(index.expired||!latest(s,index))throw Error('source changed')
  }
  for(const item of index.segments){
   if(!valid(s))return
   if(s.started&&Math.abs(s.el.currentTime-now)>1.75)return
   if(item.start>now+14)break
   // On random access one leading fragment is useful for interleaved AAC and B-frames.
   if(edge&&item.end<now-.05)continue
   if(item.start>now+2&&[...s.pieces.values()].reduce((n,p)=>n+p.bytes,0)+item.dataSize>budget*.90)break
   await append(s,item,index.limit,now)
  }
 }
 async function pump(s){
  if(!valid(s)||s.busy)return
  s.busy=true;s.again=false
  try{
   if(s.finished&&s.ms.readyState==='ended'&&!s.el.seeking)return
   if(s.repaint&&!drag&&!windowDrag){s.repaint=false;describe()}
   if(!s.finished&&performance.now()-s.polled>260){
    s.polled=performance.now()
    const data=await info(s,{count:0})
    if(!latest(s,data)){
     // Hybrid MP4 replaces the prefix on soft-remux. Buffered pictures remain
     // valid until the normal seekable file is ready. Do not reload mid-frame.
     if(data.pending&&!data.complete)return
     if(!s.el.paused&&!s.el.seeking&&buffered(s,s.el.currentTime)>s.el.currentTime+.35){
      s.handoff=true
      return
     }
     return fallback(s)
    }
    if(data.complete||job.status==='已完成')s.finished=true
   }
   const now=clamp(s.el.currentTime,0,Math.max(0,s.end-.055))
   if(!drag)await fill(s,now)
   if(s.finished&&s.ms.readyState==='open'&&!s.sb.updating&&buffered(s,now)>s.end-.1){
    s.ms.endOfStream()
   }
   s.errors=0
  }catch(e){
   if(valid(s)&&e.name!=='AbortError'&&(s.el.error||++s.errors>1))fallback(s)
  }finally{
   s.busy=false
   if(valid(s)&&(!s.finished||s.again||s.ms.readyState!=='ended'))schedule(s,s.again?10:pollMs)
  }
 }
 function reuse(j,t,go){
  if(!matches(j)||!ready||!session.started)return false
  const s=session
  if(s.handoff)return false
  const at=t==null?Math.max(0,s.end-10):clamp(t,0,Math.max(0,s.end-.04))
  if(Math.abs(s.el.currentTime-at)>.014||s.el.seeking)jump(at,go)
  else if(go&&s.el.paused)play()
  else if(!go)s.el.pause()
  schedule(s,0)
  return true
 }
 async function start(j,t,go,id){
  if(!window.MediaSource||!MP4.test(j.name))return false
  const controller=new AbortController()
  const s=session={job:j.id,el:v,time:t,go,controller,signal:controller.signal,started:false,
    busy:true,end:0,pieces:new Map(),polled:0,errors:0}
  try{
   const init=await info(s,t==null?{count:5}:{time:Math.max(0,t),count:4})
   if(!valid(s)||id!==loadId)return true
   if(!init.supported||!init.last||!MediaSource.isTypeSupported(init.mime)){
    detach()
    if(init.pending||init.supported&&!init.last){loading=false;message('等待 OBS 写完当前分片…');return true}
    return false
   }
   s.epoch=init.epoch
   const ms=s.ms=new MediaSource()
   s.url=URL.createObjectURL(ms)
   v.onerror=null;v.onloadedmetadata=null
   await once(ms,'sourceopen',s.signal,()=>{s.el.preload='auto';s.el.src=s.url})
   const sb=s.sb=ms.addSourceBuffer(init.mime)
   sb.mode='segments'
   await once(sb,'updateend',s.signal,()=>sb.appendBuffer(bin(init.init.header)))
   ms.duration=Infinity
   latest(s,init)
   const target=clamp(t==null?s.end-10:t,0,Math.max(0,s.end-.05))
   await fill(s,target,init)
   if(!valid(s)||id!==loadId)return true
   if(s.el.readyState<1)await once(s.el,'loadedmetadata',s.signal)
   if(!valid(s))return true
   currentSrc=j.id+'-live';videoSpan=s.end;loading=false;ready=true
   s.started=true;s.busy=false
   for(const event of ['seeking','play','waiting'])s.el.addEventListener(event,()=>schedule(s,0),{signal:s.signal})
   s.el.addEventListener('error',()=>{if(valid(s))fallback(s)},{signal:s.signal})
   message('');describe();jump(target,go);$('big').hidden=!!go
   schedule(s,0)
   return true
  }catch(e){
   if(!valid(s))return true
   detach()
   return false
  }
 }
 function finalize(j){
  if(!matches(j)||!ready)return false
  schedule(session,0)
  return true
 }
 window.livePlayback={start,reuse,detach,finalize,
  active:()=>!!(session&&valid(session)&&session.started),
  atEdge:()=>!!(session&&valid(session)&&!session.finished&&whole&&!customWindow),
  epoch:()=>session?.epoch}
 window.addEventListener('pagehide',detach)
})()
