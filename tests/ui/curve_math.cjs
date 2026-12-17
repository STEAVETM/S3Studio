// Run with node tests/ui/curve_math.cjs [staged application directory].
const assert=require('node:assert/strict')
const path=require('node:path')
const curves=require(path.resolve(process.argv[2]||path.join(__dirname,'../../src/ui/scripts'),'keyframes.js'))
const clip={a:8,z:18,speed:.7,effects:[{id:'blur',value:90,enabled:false}],keyframes:{
 speed:[{t:0,value:.5},{t:1,value:2}],
 'fx.blur.enabled':[{t:.2,value:0},{t:.5,value:1}],
 'fx.blur.value':[{t:.25,value:25},{t:.75,value:75}]
}}
assert.equal(curves.duration(clip),8)
assert.equal(curves.sourceAt(clip,.5),11.5)
assert.equal(curves.evaluate(clip,.499).effects[0].enabled,false)
const middle=curves.evaluate(clip,.1/(.9-.7)).effects[0]
assert.equal(middle.enabled,true)
assert(Math.abs(middle.value-50)<1e-12)
assert.equal(curves.evaluate(clip,0).effects[0].value,25)
assert.equal(curves.evaluate(clip,1).effects[0].value,75)
assert.equal(clip.effects[0].enabled,false)
assert.equal(clip.effects[0].value,90)
const still={...clip,keyframes:{}}
assert.equal(curves.evaluate(still,.1),still)
let points=[]
for(let i=0;i<100;i++)points=curves.put(points,(99-i)/100,.5+1.5*(i%7)/6)
assert.equal(curves.put(points,1,1),null)
assert.equal(curves.put(points,.36,2)[36].value,2)
assert.notEqual(points[36].value,2)
for(let n=1;n<=100;n++){
 const c={...clip,keyframes:{speed:points.slice(0,n)}}
 // Midpoint quadrature is exact on these linear 1% intervals.
 let source=clip.a
 for(let j=0;j<100;j++){
  const dt=curves.duration(c)/100
  source+=dt*curves.value(c,'speed',(j+.5)/100,1)
  assert(Math.abs(curves.sourceAt(c,(j+1)/100)-source)<1e-10)
 }
 assert(Math.abs(source-clip.z)<1e-10)
}
console.log('PASS 100 speed profiles, hold and step sampling, immutable preview, 100-key limit')
const base=Object.freeze({opacity:80,x:3,y:-4,scale:101,rotate:2})
const fxClip={duration:2,effects:[{id:'shake',enabled:true}],
 edgeIn:{kind:'dissolve',duration:.5},edgeOut:{kind:'dissolve',duration:.5},
 keyframes:{'fx.shake.value':[{t:0,value:0},{t:.5,value:100},{t:1,value:0}]}}
const pose=t=>curves.visualPose(curves.evaluate(fxClip,t/2),base,t)
// Single-clip transitions are composited separately from the clip's motion.
for(const t of [0,.125,1,1.75,2])assert.equal(pose(t).opacity,base.opacity)
assert.equal(pose(0).scale,101)
assert.equal(pose(1).scale,101*1.087)
for(let i=0;i<=60;i++)assert.deepEqual(pose(i/30),pose(2*i/60))
assert.deepEqual(curves.visualPose({duration:1,effects:[{id:'shake',enabled:true,value:0}]},base,.2),base)
assert.equal(curves.cropPath({cropLeft:25},1920,1080),'inset(0% 0% 0% 25%)')
assert.equal(curves.cropPath({cropTop:15,cropLeft:25},800,900),'inset(15% 25% 0% 37.5%)')
console.log('PASS composition, zero shake, edge timing separate from motion, deterministic seeks, source crop')
const sweep={duration:2,effects:[{id:'shake',enabled:true,value:80}],keyframes:{'fx.shake.frequency':[{t:0,value:5},{t:1,value:15}]}}
for(let i=0;i<=120;i++){
 const u=i/120,t=u*2,cycles=t*(5+5*u)
 const p=curves.visualPose(curves.evaluate(sweep,u),base,t)
 assert(Math.abs(p.rotate-(2+.64*Math.sin(2*Math.PI*7.1*cycles/10+.3)))<1e-10)
}
assert.deepEqual(curves.visualPose({duration:2,effects:[{id:'titlePop',value:0,enabled:true}]},base,.5),base)
assert.equal(curves.visualPose({duration:2,effects:[{id:'beatZoom',value:100,enabled:true}]},base,.5).scale,101*1.18)
console.log('PASS continuous frequency integral, beat zoom and zero-strength cover')
