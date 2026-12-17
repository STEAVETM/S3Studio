/* Shared inspector and playback math. The time coordinate is always normalized
   output time. Keep the speed integral in sync with keyframes.py. */
;(() => {
'use strict'
const cache=new WeakMap()
const triggerDefaults={beatZoom:60,shake:25,flash:35,impact:75,rgbSplit:35,directionBlur:45,glow:40}
function pulse(points,u,span){
 const hit=points[segment(points,u)]
 if(!hit)return 0
 return hit.value*Math.min(1,Math.max(0,1-(u-hit.t)*span*60/10))**2
}
function segment(points,u){
 let lo=0,hi=points.length
 while(lo<hi){
  const mid=(lo+hi)>>>1
  if(points[mid].t<=u+1e-12)lo=mid+1
  else hi=mid
 }
 return lo-1
}
function sample(points,u,step=false){
 const i=segment(points,u)
 if(i<0)return points[0].value
 const a=points[i],b=points[i+1]
 if(!b||step||u<=a.t)return a.value
 return a.value+(b.value-a.value)*(u-a.t)/(b.t-a.t)
}
function value(c,name,u,fallback){
 const points=c.keyframes?.[name]
 if(points&&name.endsWith('.trigger'))return pulse(points,u,c.duration)
 return points?sample(points,u,name.endsWith('.enabled')):fallback
}
function integral(points,u){
 let sums=cache.get(points)
 if(!sums){
  sums=[points[0].t*points[0].value]
  for(let i=1;i<points.length;i++){
   const a=points[i-1],b=points[i]
   sums.push(sums[i-1]+.5*(b.t-a.t)*(a.value+b.value))
  }
  cache.set(points,sums)
 }
 const i=segment(points,u)
 if(i<0)return u*points[0].value
 const a=points[i],b=points[i+1],dt=u-a.t
 return sums[i]+dt*(a.value+(b?.t?dt*.5*(b.value-a.value)/(b.t-a.t):0))
}
const mean=c=>c.keyframes?.speed?integral(c.keyframes.speed,1):c.speed
const duration=c=>(c.z-c.a)/mean(c)
function sourceAt(c,u){
 if(u<=0)return c.reverse?c.z:c.a
 if(u>=1)return c.reverse?c.a:c.z
 const speed=c.keyframes?.speed
 const offset=(c.z-c.a)*(speed?integral(speed,u)/mean(c):u)
 return c.reverse?c.z-offset:c.a+offset
}
function evaluate(c,u){
 const curves=c.keyframes
 if(!curves)return c
 let result,fx
 for(const name in curves){
  if(!result)result={...c}
  if(name.startsWith('fx.')){
   if(!fx)result.effects=fx=c.effects.map(f=>({...f}))
   const [,id,field]=name.split('.'),f=fx.find(item=>item.id===id)
   if(f&&field!=='trigger')f[field]=field==='enabled'?!!sample(curves[name],u,true):sample(curves[name],u)
  }else result[name]=sample(curves[name],u)
 }
 if(fx)for(const f of fx){
  const points=curves['fx.'+f.id+'.trigger']
  if(points)f.value=(f.value??triggerDefaults[f.id])*(pulse(points,u,c.duration)/100)
 }
 return result||c
}
// Compose after evaluating keys, without writing the animated values back to
// the inspector. Motion phase uses elapsed *output* seconds.
function visualPose(c,base,seconds){
 if(!c.effects?.length)return base
 const local=Math.min(c.duration,Math.max(0,seconds))
 let p
 for(const fx of c.effects){
  if(!fx.enabled)continue
  if(fx.id==='beatZoom'||fx.id==='titlePop'){
   const s=(fx.value??(fx.id==='beatZoom'?60:75))/100
   if(!s)continue
   if(!p)p={...base}
   if(fx.id==='beatZoom')p.scale*=1+.18*s
   else{
    const t=local*.25/(fx.duration??.25)
    p.scale*=1+s*(.135*Math.max(0,1-t/.25)**3+.045*Math.exp(-(((t-.16)/.075)**2))+.015*local/c.duration)
   }
  }else if(fx.id==='shake'){
   const s=(fx.value??25)/100
   if(!s)continue
   if(!p)p={...base}
   const freq=c.keyframes?.['fx.shake.frequency']
   const cycles=freq?c.duration*integral(freq,local/c.duration):local*(fx.frequency??10)
   const w=2*Math.PI*cycles/10
   p.x+=3*s*(.64*Math.sin(8.3*w+.37)+.36*Math.sin(13.1*w+1.57))
   p.y+=2.6*s*(.67*Math.sin(10.7*w+1.11)+.33*Math.sin(6.2*w+.45))
   p.rotate+=.8*s*Math.sin(7.1*w+.3)
   p.scale*=1+.087*s
  }
 }
 return p||base
}
// object-fit: contain. Percentages refer to the visible source rectangle,
// not the black bars in the 16:9 monitor. Apply before flips and motion.
function cropPath(c,w,h){
 if(!(c.cropTop||c.cropRight||c.cropBottom||c.cropLeft)||!w||!h)return 'none'
 const r=w/h*9/16,sx=Math.min(1,r),sy=Math.min(1,1/r)
 const edge=(v,k)=>(50*(1-k)+(v||0)*k)+'%'
 return 'inset('+[edge(c.cropTop,sy),edge(c.cropRight,sx),edge(c.cropBottom,sy),edge(c.cropLeft,sx)].join(' ')+')'
}
function put(points,u,n){
 const updated=points.slice(),i=updated.findIndex(k=>Math.abs(k.t-u)<1e-6)
 if(i>=0)updated[i]={t:points[i].t,value:n}
 else if(points.length>=100)return null
 else updated.splice(segment(points,u)+1,0,{t:u,value:n})
 return updated
}
const api={value,sourceAt,evaluate,visualPose,cropPath,put,duration,mean,pulse}
if(typeof module!=='undefined'&&module.exports)module.exports=api
else window.S3Curves=api
})()
