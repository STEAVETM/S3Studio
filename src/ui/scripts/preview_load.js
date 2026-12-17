/* Timeline pressure is independent of playback speed. All intervals are half open. */
;(()=>{
'use strict'
const centered=new Set(['zoomPunch','inkWipe','inkWipeDark','whipLeft','whipRight','snapBlur','glitchCut',
 'flashCut','spinCut','squidSpin','inkCurtain'])
const expensive=new Set(['watercolor','pencil','sharpen','glow','directionBlur','rgbSplit','chromaKey','shapeMask','blur'])
const sampled=new Set(['flash','impact','pixelate','vignette','disconnectNotice','connectionErrorNotice','scheduleNotice'])
const grades=['low','medium','high','ready']
const rates=[60,30,20,15,12,10]
const transition=id=>centered.has(id)||['noiseDissolve','filmDissolve','squidSpinReveal'].includes(id)?7:2

// Convert normalized effect switches and ten-frame beat pulses to disjoint active spans.
function effectSpans(c,f,add,weight){
 const k=c.keyframes||{},prefix='fx.'+f.id+'.'
 const switches=k[prefix+'enabled'],pulses=k[prefix+'trigger']
 const at=u=>c.at+c.duration*u,end=c.at+c.duration
 let j=0
 function enabled(a,b){
  if(!pulses)return add(a,b,weight)
  while(j<pulses.length&&at(pulses[j].t)+10/60<=a)j++
  for(let i=j;i<pulses.length;i++){
   const p=pulses[i],t=at(p.t)
   if(t>=b)break
   if(p.value!==0)add(Math.max(a,t),Math.min(b,t+10/60,i+1<pulses.length?at(pulses[i+1].t):end),weight)
  }
 }
 if(!switches?.length){
  if(f.enabled!==false)enabled(c.at,end)
 }else switches.forEach((point,i)=>{
  // Match the playback curve: the first value extends back to the clip start.
  if(point.value)enabled(i?at(point.t):c.at,i+1<switches.length?at(switches[i+1].t):end)
 })
}
function estimate(project){
 const clips=project?.clips||[],assets=new Map((project?.assets||[]).map(a=>[a.id,a]))
 const muted=new Set(project?.muted||[])
 const duration=project?.seconds??clips.reduce((z,c)=>Math.max(z,c.at+c.duration),0)
 const events=new Map([[0,0],[duration,0]])
 function add(a,b,n){
  a=Math.max(0,a);b=Math.min(duration,b)
  if(!(a<b))return
  events.set(a,(events.get(a)||0)+n)
  events.set(b,(events.get(b)||0)-n)
 }
 for(const c of clips){
  const a=assets.get(c.asset),start=c.at,end=start+c.duration
  if(muted.has(c.track)||a?.offline||!c.duration)continue
  const visual=/^V\d+$/.test(c.track)||c.track==='S1'
  for(const f of c.effects||[]){
   if(!visual){
    if(f.id==='vocalRemoval')effectSpans(c,f,add,2)
   }else if(!['vocalRemoval','nameMask','highPass','lowPass','stereoWidth','limiter','masterLimiter'].includes(f.id)){
    const weight=expensive.has(f.id)?7:sampled.has(f.id)?4:2
    effectSpans(c,f,add,weight)
   }
  }
  if(!visual)continue
  const video=c.track!=='S1'&&a?.kind!=='image'&&!a?.caption
  let cost=video?2:1
  if(video){
   const [num,den=1]=String(a?.rate||'').split('/').map(Number)
   if(a?.width*a?.height>2560*1440)cost+=2
   if(num/den>61||c.reverse||c.speed>1.5||a?.vfr)cost+=2
   if(c.track!=='V1'||a?.alpha)cost++
  }
  if(c.keys?.length>1||Object.keys(c.keyframes||{}).some(k=>!k.startsWith('fx.')&&!['gain','fadeIn','fadeOut'].includes(k)))cost++
  if(c.hue||['brightness','contrast','saturation'].some(k=>c[k]!=null&&c[k]!==100))cost++
  add(start,end,cost)
  if(c.transition&&c.transition!=='cut'&&c.overlap>0&&c.transitionEnabled!==false){
   const left=start-(centered.has(c.transition)?c.overlap/2:0)
   add(left,left+c.overlap,transition(c.transition))
  }
  for(const e of [c.edgeIn,c.edgeOut]){
   if(!e||e.enabled===false||!e.duration)continue
   const left=e===c.edgeIn?start:Math.max(start,end-e.duration)
   add(left,Math.min(end,left+e.duration),transition(e.kind))
  }
 }
 // Sweep edit boundaries instead of allocating a frame array for the whole project.
 const points=[...events.keys()].sort((a,b)=>a-b),parts=[]
 let cost=0
 for(let i=0;i+1<points.length;i++){
  const a=points[i],b=points[i+1]
  cost+=events.get(a)
  const grade=cost>=7?2:cost>=3?1:0
  if(b-a<=1e-8)continue
  if(parts.at(-1)?.grade===grade)parts.at(-1).b=b
  else parts.push({a,b,grade})
 }
 return parts
}
function first(parts,t){
 let lo=0,hi=parts.length
 while(lo<hi){
  const i=(lo+hi)>>>1
  if(parts[i].b<=t+1e-9)lo=i+1
  else hi=i
 }
 return lo
}
function create(){
 let parts=[],tier=0,window=[],stable=0,cooldown=0,penalty=0
 function reset(){
  tier=0;window=[];stable=0;cooldown=0;penalty=0
 }
 function update(project){parts=estimate(project);reset()}
 function level(t){
  const p=parts[first(parts,t)]
  return p&&t>=p.a-1e-9?p.grade:0
 }
 function hot(start,end){
  for(let i=first(parts,start);i<parts.length&&parts[i].a<end;i++){
   const p=parts[i],a=Math.max(start,p.a),b=Math.min(end,p.b)
   if(p.grade===2&&a<b)return [a,b]
  }
  return null
 }
 function calibrate(time,cost){
  const index=first(parts,time),p=parts[index]
  if(!p||time<p.a||p.grade===2)return
  // Promote only the measured second of a long clip, never the entire timeline.
  const bucket=Math.floor(time)
  if(p.bucket!==bucket){p.bucket=bucket;p.slow=0;p.heavy=0}
  p.slow=cost>10?p.slow+1:Math.max(0,p.slow-1)
  p.heavy=cost>18?p.heavy+1:Math.max(0,p.heavy-1)
  const grade=p.heavy>=5?2:p.slow>=6?1:0
  if(grade<=p.grade)return
  const a=Math.max(bucket,p.a),b=Math.min(bucket+1,p.b),slice=[]
  if(p.a<a)slice.push({a:p.a,b:a,grade:p.grade})
  slice.push({...p,a,b,grade})
  if(b<p.b)slice.push({a:b,b:p.b,grade:p.grade})
  parts.splice(index,1,...slice)
 }
 function sample(time,delta,cost,cached){
  if(!Number.isFinite(cost)||cost<0||!Number.isFinite(delta)||delta<=0||delta>500)return
  if(!cached)calibrate(time,cost)
  const budget=1000/rates[tier]
  cooldown=Math.max(0,cooldown-delta)
  window.push({delta,cost})
  if(window.length<6)return
  // Discard one outlier per block. Judge delivery against the current target,
  // not against 60 Hz while intentionally presenting every second or third tick.
  const mean=key=>{
   const values=window.map(x=>x[key]).sort((a,b)=>a-b)
   return (values[0]+values[1]+values[2]+values[3]+values[4])/5
  }
  const work=mean('cost'),gap=mean('delta')
  window=[]
  if(work>budget*.9||gap>budget*1.26){
   if(tier<rates.length-1){
    tier++
    cooldown=1100+penalty
    penalty=Math.min(9000,penalty+1100)
   }
   stable=0
  }else if(tier&&gap<budget*1.13&&work<.68*1000/rates[tier-1]){
   stable+=gap*6
   if(stable>=1200&&!cooldown){tier--;stable=0}
  }else{
   stable=0
   if(!tier)penalty=Math.max(0,penalty-gap*6)
  }
 }
 function paint(host,start,span,ranges=[]){
  if(!host)return
  const end=start+span,bands=[]
  const push=(a,b,grade)=>{
   const last=bands.at(-1)
   if(last&&last.grade===grade&&Math.abs(last.b-a)<1e-8)last.b=b
   else if(a<b)bands.push({a,b,grade})
  }
  for(let i=first(parts,start);i<parts.length&&parts[i].a<end;i++){
   const p=parts[i]
   push(Math.max(start,p.a),Math.min(end,p.b),p.grade)
  }
  // Cache ranges are in 60 Hz frames, regardless of the current presentation rate.
  const tail=parts.at(-1)?.b||0
  for(const [a,b] of ranges)push(Math.max(start,a/60),Math.min(end,tail,b/60),3)
  const html=bands.map(({a,b,grade})=>'<i class="feLoad-'+grades[grade]+'" style="left:'+((a-start)*100/span)+'%;width:'+((b-a)*100/span)+'%"></i>').join('')
  if(host._pressure!==html){host.innerHTML=html;host._pressure=html}
 }
 return {update,paint,level,hot,sample,fps:()=>rates[tier],reset}
}
if(typeof module!=='undefined'&&module.exports)module.exports={create}
else window.S3PreviewLoad={create}
})()
