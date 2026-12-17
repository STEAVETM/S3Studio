// Clip filters run in source space. A centred cut only requests a composite
// during the short window around that cut. No frame history or random state.
;(()=>{
'use strict'
const notices={scheduleNotice:'schedule-notice',disconnectNotice:'disconnect-notice',connectionErrorNotice:'connection-error-notice'}
const mattes={inkWipe:'ink-map',inkWipeDark:'ink-map',squidSpin:'squid-spin',squidSpinReveal:'squid-spin',inkCurtain:'ink-curtain'}
const paired=new Set(['squidSpinReveal','filmDissolve','noiseDissolve','wipeDiagonal','blinds','checker',
 'radial','diamond','boxIris','splitVertical','pushUp','pushDown'])
const resources={...notices,...mattes,impact:'hit-rays'}
const sampled=new Set(['watercolor','pencil','shapeMask','chromaKey','blur','pixelate','vignette','sharpen','impact','flash','rgbSplit','glow','directionBlur','letterbox',...Object.keys(notices)])
const surface=()=>document.createElement('canvas').getContext('2d',{willReadFrequently:true})
const fit=(ctx,w,h)=>{
 if(ctx.canvas.width!==w||ctx.canvas.height!==h){ctx.canvas.width=w;ctx.canvas.height=h}
 return ctx
}
const masks=new Map()
function load(name,refresh){
 let a=masks.get(name)
 if(!a){
  const image=new Image()
  a={image,state:'pending'};masks.set(name,a)
  const finish=state=>{
   if(masks.get(name)!==a)return
   a.state=state;refresh()
  }
  image.src='/'+name+'.png'
  image.decode().then(()=>finish('ready'),()=>finish('error'))
 }
 return a
}
function prepare(effects,refresh){
 for(const c of effects){
  for(const kind of [c.transition,c.edgeIn?.kind,c.edgeOut?.kind])if(mattes[kind])load(mattes[kind],refresh)
  for(const f of c.effects||[]){
   if(resources[f.id]&&(f.enabled||c.keyframes?.['fx.'+f.id+'.enabled']?.some(k=>k.value)))load(resources[f.id],refresh)
  }
 }
}
function dependency(name,refresh){return load(name,refresh).state}
function mask(name,w,h,refresh){
 const a=load(name,refresh)
 if(!a.image.naturalWidth)return null
 if(a.w!==w||a.h!==h){
  const ctx=fit(surface(),w,h)
  ctx.drawImage(a.image,0,0,w,h)
  const pixels=ctx.getImageData(0,0,w,h).data
  const bytes=new Uint8Array(w*h)
  for(let i=0;i<bytes.length;i++)bytes[i]=pixels[4*i]
  a.bytes=bytes;a.w=w;a.h=h
 }
 return a.bytes
}
function mirror(x,n){
 if(n<2)return 0
 const size=2*(n-1)
 x=Math.abs(x)%size
 return x>=n?size-x:x
}
function rgb(ctx,w,h,s,angle){
 const rad=angle*Math.PI/180
 const dx=Math.round(.015*s*w*Math.cos(rad)),dy=Math.round(.015*s*w*Math.sin(rad))
 if(!dx&&!dy)return
 const frame=ctx.getImageData(0,0,w,h),a=frame.data,b=new Uint8ClampedArray(a)
 for(let y=0;y<h;y++){
  const r=w*mirror(y+dy,h),blue=w*mirror(y-dy,h)
  for(let x=0,i=4*w*y;x<w;x++,i+=4){
   a[i]=b[4*(r+mirror(x+dx,w))]
   a[i+2]=b[4*(blue+mirror(x-dx,w))+2]
  }
 }
 ctx.putImageData(frame,0,0)
}
function blurLine(ctx,w,h,r,angle=0,shift=0){
 // Sliding sum for the common horizontal smear; rotate the sample direction
 // for tilted kernels. Pixels outside the source reflect back into the image.
 const radius=Math.round(r)
 if(!radius&&!shift)return
 const frame=ctx.getImageData(0,0,w,h),a=frame.data,b=new Uint8ClampedArray(a)
 if(!angle||angle===180){
  const n=2*radius+1,k=Math.round(shift)
  for(let row=0;row<a.length;row+=4*w){
   let red=0,green=0,blue=0
   for(let p=-radius-k;p<=radius-k;p++){
    const j=row+4*mirror(p,w)
    red+=b[j];green+=b[j+1];blue+=b[j+2]
   }
   for(let x=0,i=row;x<w;x++,i+=4){
    a[i]=red/n;a[i+1]=green/n;a[i+2]=blue/n
    const j=row+4*mirror(x-k-radius,w),l=row+4*mirror(x-k+radius+1,w)
    red+=b[l]-b[j];green+=b[l+1]-b[j+1];blue+=b[l+2]-b[j+2]
   }
  }
 }else{
  const rad=angle*Math.PI/180,dx=Math.cos(rad),dy=Math.sin(rad)
  const steps=Math.min(radius,8),n=2*steps+1
  const xx=[],yy=[]
  for(let k=-steps;k<=steps;k++){
   const d=k*radius/steps
   const xs=new Int32Array(w),ys=new Int32Array(h)
   for(let x=0;x<w;x++)xs[x]=4*mirror(x+Math.round(dx*d),w)
   for(let y=0;y<h;y++)ys[y]=4*w*mirror(y+Math.round(dy*d),h)
   xx.push(xs);yy.push(ys)
  }
  for(let y=0;y<h;y++)for(let x=0,i=4*w*y;x<w;x++,i+=4){
   let red=0,green=0,blue=0
   for(let k=0;k<n;k++){
    const j=xx[k][x]+yy[k][y]
    red+=b[j];green+=b[j+1];blue+=b[j+2]
   }
   a[i]=red/n;a[i+1]=green/n;a[i+2]=blue/n
  }
 }
 ctx.putImageData(frame,0,0)
}
function white(ctx,w,h,amount){
 ctx.save();ctx.globalCompositeOperation='source-atop';ctx.fillStyle='rgba(255,255,255,'+amount+')';ctx.fillRect(0,0,w,h);ctx.restore()
}
// Like _chroma in render_video.py, operate on unassociated colour before grading.
function chroma(a,fx,tolerance=32){
 const r=fx.r??0,g=fx.g??255,b=fx.b??0,mean=(r+g+b)/3
 const xr=r-mean,xg=g-mean,xb=b-mean,norm=xr*xr+xg*xg+xb*xb
 const discount=Math.min(.27,norm/9600),low=tolerance*3.6,width=(fx.softness??15)*2.55
 const spill=norm>1?(fx.spill??65)/(100*norm):0
 for(let i=0;i<a.length;i+=4){
  if(!a[i+3])continue
  const dr=a[i]-r,dg=a[i+1]-g,db=a[i+2]-b,sum=dr+dg+db
  const d2=dr*dr+dg*dg+db*db-discount*sum*sum
  if(d2<=low*low){a[i+3]=0;continue}
  if(d2>=(low+width+40)**2)continue
  const distance=Math.sqrt(d2)-low
  if(distance<width){
   const t=distance/width
   a[i+3]*=t*t*(3-2*t)
  }
  if(spill){
   const factor=Math.max(0,a[i]*xr+a[i+1]*xg+a[i+2]*xb)*spill*(1-distance/(width+40))
   a[i]-=factor*xr;a[i+1]-=factor*xg;a[i+2]-=factor*xb
  }
 }
}
function shapeMask(ctx,w,h,p,mix){
 const frame=ctx.getImageData(0,0,w,h),a=frame.data
 const angle=(p.rotation||0)*Math.PI/180,c=Math.cos(angle),s=Math.sin(angle)
 const rx=w*(p.sizeX??50)/200,ry=h*(p.sizeY??60)/200
 const left=w*(p.centerX??50)/100,top=h*(p.centerY??50)/100
 const factor=Math.min(rx,ry)/Math.max(1,Math.min(rx,ry)*(p.feather??4)*.02)
 for(let y=0,i=3;y<h;y++){
  const dy=y+.5-top
  for(let x=0;x<w;x++,i+=4){
   const dx=x+.5-left,u=(dx*c+dy*s)/rx,v=(dy*c-dx*s)/ry
   const d=p.shape>=.5?Math.max(Math.abs(u),Math.abs(v)):Math.sqrt(u*u+v*v)
   let k=Math.min(1,Math.max(0,.5+(1-d)*factor))
   k=k*k*(3-2*k)
   a[i]*=1-mix*(p.inverse>=.5?k:1-k)
  }
 }
 ctx.putImageData(frame,0,0)
}
// Match _pencil_grain in render_video.py. Two crossing sets of strokes
// share fixed paper coordinates, including when seeking backwards.
let paperGrain
function pencilGrain(){
 if(paperGrain)return paperGrain
 const tile=new Int8Array(256*256)
 for(let i=0;i<tile.length;i++){
  const x=i&255,y=i>>8
  let n=(i*25173+13849)&65535
  n=((n^(n>>7))*17431)&65535
  const a=Math.abs(((2*x+3*y+(n&3))&15)-8),b=Math.abs(((3*x-2*y+((n>>2)&3))&31)-16)
  tile[i]=Math.floor(((n>>8)-128)/5)+(4-a)*4+(8-b)
 }
 return paperGrain=tile
}
function illustrate(ctx,tmp,w,h,fx,mix){
 const frame=ctx.getImageData(0,0,w,h),a=frame.data,pencil=fx.id==='pencil'
 const grain=pencil&&pencilGrain()
 fit(tmp,w,h);tmp.save();tmp.globalCompositeOperation='copy'
 tmp.filter='blur('+Math.max(.45,(fx.detail??5)*1.9*Math.min(w/1920,h/1080))+'px)'
 tmp.drawImage(ctx.canvas,0,0);tmp.restore()
 const b=tmp.getImageData(0,0,w,h).data
 for(let i=0;i<a.length;i+=4){
  const l=.299*a[i]+.587*a[i+1]+.114*a[i+2],m=.299*b[i]+.587*b[i+1]+.114*b[i+2]
  if(pencil){
   const paper=Math.min(255,255*Math.min(255,l+4)/Math.min(255,m+4))
   const px=i/4,texture=grain[((Math.floor(px/w)&255)<<8)+(px%w&255)]
   const shade=42-.52*(255-paper)-.20*l+texture*(1-l/255)
   for(let j=i;j<i+3;j++){
    const color=Math.max(0,Math.min(255,1.03*(.8*a[j]+.2*b[j])+shade))
    a[j]+=(color-a[j])*mix
   }
  }else{
   const edge=Math.max(0,m-l)
   for(let j=i;j<i+3;j++){
    const v=.68*b[j]+.32*a[j],wash=Math.min(255,.4*v+13.2*Math.round(v/22)+10)
    a[j]+=(Math.max(0,wash-edge)-a[j])*mix
   }
  }
 }
 ctx.putImageData(frame,0,0)
}
function apply(ctx,tmp,w,h,fx,value,refresh,bars=0){
 const s=value/100,id=fx.id
 if(id==='chromaKey'){
  const frame=ctx.getImageData(0,0,w,h)
  chroma(frame.data,fx,value)
  ctx.putImageData(frame,0,0)
  return true
 }
 if(!s)return true
 if(id==='shapeMask'){shapeMask(ctx,w,h,fx,s);return true}
 if(id==='watercolor'||id==='pencil'){illustrate(ctx,tmp,w,h,fx,s);return true}
 if(notices[id]){
  const art=load(notices[id],refresh)
  if(art.state!=='ready')return false
  const scale=Math.min(w/1920,h/1080)*(fx.scale??100)/100
  ctx.save();ctx.globalCompositeOperation='source-atop';ctx.globalAlpha=s
  if(bars){ctx.beginPath();ctx.rect(0,bars,w,h-2*bars);ctx.clip()}
  ctx.drawImage(art.image,w/2-960*scale,h*(.5+(fx.offsetY??0)/100)-540*scale,1920*scale,1080*scale)
  ctx.restore()
 }else if(id==='rgbSplit')rgb(ctx,w,h,s,fx.angle??0)
 else if(id==='directionBlur')blurLine(ctx,w,h,36*s*h/1080,fx.angle??0)
 else if(id==='flash')white(ctx,w,h,s*.9)
 else if(id==='letterbox'){
  const n=Math.round(h*.2*s)
  ctx.save();ctx.globalCompositeOperation='source-atop';ctx.fillStyle='#000'
  ctx.fillRect(0,0,w,n);ctx.fillRect(0,h-n,w,n);ctx.restore()
 }else if(id==='impact'||id==='glow'){
  const rays=id==='impact'&&mask('hit-rays',w,h,refresh)
  if(id==='impact'&&!rays)return false
  const frame=ctx.getImageData(0,0,w,h),a=frame.data
  if(rays){
   for(let i=0,j=0;i<a.length;i+=4,j++){
    const v=.24*s*rays[j];a[i]+=v;a[i+1]+=v;a[i+2]+=v
   }
  }else{
   fit(tmp,w,h);tmp.save();tmp.globalCompositeOperation='copy'
   tmp.filter='blur('+((fx.radius??12)*s*h/1080)+'px)'
   tmp.drawImage(ctx.canvas,0,0);tmp.restore()
   const blurred=tmp.getImageData(0,0,w,h).data
   for(let i=0;i<a.length;i+=4)for(let j=i;j<i+3;j++)a[j]+=(255-a[j])*blurred[j]*s/510
  }
  ctx.putImageData(frame,0,0)
 }
 return true
}
function ink(ctx,w,h,reverse,p,refresh){
 const map=mask('ink-map',w,h,refresh)
 if(!map)return false
 const frame=ctx.createImageData(w,h),pixels=frame.data
 for(let y=0;y<h;y++)for(let x=0,i=y*w*4;x<w;x++,i+=4){
  const v=map[y*w+(reverse?w-1-x:x)]/255
  if(p<1?v< p-.01:v>p-1){
   pixels[i]=reverse?16:87;pixels[i+1]=reverse?15:44;pixels[i+2]=reverse?23:229
  }else if(p<1?v<p+.055:v>p-1.05){
   pixels[i]=233;pixels[i+1]=255;pixels[i+2]=10
  }else continue
  pixels[i+3]=255
 }
 ctx.putImageData(frame,0,0)
 return true
}
// Matte animations are continuous: a new mask is rasterized at output size
// for each frame. No atlas blending or video/memory-backed frame queue.
function matte(ctx,w,h,kind,u,refresh){
 const art=load(mattes[kind],refresh)
 if(art.state!=='ready')return false
 const p=kind==='squidSpinReveal' ? .90*u**1.72 : Math.min(u,1-u)*2
 ctx.save();ctx.clearRect(0,0,w,h);ctx.globalCompositeOperation='source-over'
 if(kind==='squidSpin'||kind==='squidSpinReveal'){
  ctx.globalAlpha=Math.min(1,p/.34)**1.5
  ctx.fillStyle='#000';ctx.fillRect(0,0,w,h)
  if(p>0&&p<.90){
   const zoom=(1-p/.90)**1.2*(1.35+2.1*Math.max(0,1-p/.45)**2)
   ctx.globalAlpha=1;ctx.globalCompositeOperation='destination-out'
   ctx.translate(w/2,h/2);ctx.scale(w/1920,h/1080)
   ctx.rotate(2*Math.PI*(kind==='squidSpinReveal'||u<.5?1:-1)*(p-.5))
   ctx.scale(zoom,zoom);ctx.drawImage(art.image,-960,-540)
  }
 }else if(p>.055){
  if(p<.90){
   const base=(p-.055)/.845*1.16-.08,top=u<.5?0:h
   ctx.beginPath();ctx.moveTo(0,top)
   for(let x=0;x<=w;x++){
    const b=base-.065*Math.sin(2*Math.PI*(4.35*x/w+.06))
    ctx.lineTo(x,(u<.5?b:1-b)*h)
   }
   ctx.lineTo(w,top);ctx.closePath();ctx.clip()
  }
  ctx.drawImage(art.image,0,0,w,h)
 }
 ctx.restore()
 return true
}
let field=null,linear=null,srgb=null
function revealMap(kind,w,h){
 if(field&&field.kind===kind&&field.w===w&&field.h===h)return field
 const n=w*h,arrival=new Float32Array(n)
 const aa={wipeDiagonal:.5*Math.hypot(1/w,1/h),blinds:12/h,checker:8/w,
  radial:1/(Math.PI*h),diamond:Math.hypot(1/w,1/h),boxIris:2/h,splitVertical:2/h,noiseDissolve:0}[kind]
 for(let j=0;j<h;j++)for(let i=0,k=j*w;i<w;i++,k++){
  const x=(i+.5)/w,y=(j+.5)/h
  switch(kind){
   case 'noiseDissolve':{
    let a=Math.floor((2*i+1)*480/w)+Math.floor((2*j+1)*270/h)*960
    a=Math.imul(a^(a>>>16),0x7feb352d)
    a=Math.imul(a^(a>>>15),0x846ca68b)
    arrival[k]=((a^(a>>>16))>>>8)/16777216
    break
   }
   case 'wipeDiagonal':arrival[k]=(x+y)*.5;break
   case 'blinds':arrival[k]=(12*y)%1;break
   case 'checker':arrival[k]=((Math.floor(x*16)+Math.floor(y*9))%2+(16*x)%1)*.5;break
   case 'radial':arrival[k]=(Math.atan2(x-.5,(.5-y)*h/w)/(2*Math.PI)+1)%1;break
   case 'diamond':arrival[k]=Math.abs(x-.5)+Math.abs(y-.5);break
   case 'boxIris':arrival[k]=Math.max(Math.abs(2*x-1),Math.abs(2*y-1));break
   case 'splitVertical':arrival[k]=Math.abs(2*y-1);break
  }
 }
 return field={kind,w,h,arrival,aa}
}
function film(a,b,t){
 if(!linear){
  linear=Uint16Array.from({length:256},(_,i)=>{
   const s=i/255
   return Math.round(65535*(s<=.04045?s/12.92:((s+.055)/1.055)**2.4))
  })
  srgb=Uint8ClampedArray.from({length:65536},(_,i)=>{
   const l=i/65535
   return 255*(l<=.0031308?l*12.92:1.055*l**(1/2.4)-.055)
  })
 }
 for(let i=0;i<a.length;i+=4)for(let j=i;j<i+3;j++){
  a[j]=srgb[Math.round((1-t)*linear[a[j]]+t*linear[b[j]])]
 }
}
// Both primary canvases have already received grade, crop, pose and their
// own edge effects. A null side supplies opaque black for stand-alone edges.
function pair(ctx,left,right,w,h,kind,u,refresh){
 if(!paired.has(kind))return false
 const t=Math.min(1,Math.max(0,u))
 ctx.save()
 ctx.globalAlpha=1;ctx.globalCompositeOperation='source-over'
 ctx.fillStyle='black';ctx.fillRect(0,0,w,h)
 if(t===0||t===1){
  const src=t?right:left
  if(src)ctx.drawImage(src,0,0,w,h)
 }else if(kind==='pushUp'||kind==='pushDown'){
  const sign=kind==='pushUp'?-1:1,dy=Math.round(t*h)
  if(left)ctx.drawImage(left,0,sign*dy,w,h)
  if(right)ctx.drawImage(right,0,sign*(dy-h),w,h)
 }else if(kind==='squidSpinReveal'){
  if(left)ctx.drawImage(left,0,0,w,h)
  const mask=fit(plate||(plate=surface()),w,h)
  if(!matte(mask,w,h,kind,t,refresh)){ctx.restore();return false}
  if(right){
   mask.save();mask.globalCompositeOperation='source-in'
   mask.drawImage(right,0,0,w,h);mask.restore()
  }
  ctx.drawImage(mask.canvas,0,0)
 }else{
  const pixels=src=>(src?.getContext('2d')||ctx).getImageData(0,0,w,h)
  const frame=pixels(left),a=frame.data,b=pixels(right).data
  if(kind==='filmDissolve')film(a,b,t)
  else{
   const {arrival,aa}=revealMap(kind,w,h)
   const dst=new Uint32Array(a.buffer),next=new Uint32Array(b.buffer)
   for(let k=0,i=0;k<arrival.length;k++,i+=4){
    const d=t-arrival[k]
    if(!aa){if(d>0)dst[k]=next[k];continue}
    if(d<=-.5*aa)continue
    if(d>=.5*aa){dst[k]=next[k];continue}
    const s=d/aa+.5
    for(let j=i;j<i+3;j++)a[j]+=(b[j]-a[j])*s
   }
  }
  ctx.putImageData(frame,0,0)
 }
 ctx.restore()
 return true
}
function centred(ctx,src,w,h,kind,u,refresh){
 if(kind==='inkWipe'||kind==='inkWipeDark')return ink(ctx,w,h,kind==='inkWipeDark',u*2,refresh)
 if(mattes[kind])return matte(ctx,w,h,kind,u,refresh)
 const a=1-Math.abs(2*u-1),m=a*a*(3-2*a)
 ctx.save()
 ctx.globalCompositeOperation='source-over';ctx.fillStyle='black';ctx.fillRect(0,0,w,h)
 if(kind==='zoomPunch'){
  ctx.globalCompositeOperation='lighter';ctx.globalAlpha=(1+.019*m)/7
  for(let i=0;i<7;i++){
   const z=1+(.02+i*.16/6)*m
   ctx.drawImage(src,w*.5*(1-z),h*.54*(1-z),w*z,h*z)
  }
 }else if(kind==='spinCut'){
  ctx.translate(w/2,h/2);ctx.rotate((u<.5?1:-1)*Math.PI/4*m)
  ctx.scale(1+1.7*m,1+1.7*m);ctx.drawImage(src,-w/2,-h/2)
 }else if(kind==='snapBlur'){
  const r=40*m*h/1080
  // Draw a mirrored border into the blur to avoid dark seams.
  ctx.filter='blur('+r+'px)'
  const pad=padding||(padding=surface()),n=Math.ceil(3*r)
  fit(pad,w+2*n,h+2*n);pad.save();pad.translate(n,n)
  for(const x of [-1,0,1])for(const y of [-1,0,1]){
   pad.save();pad.translate(x===1?2*w:0,y===1?2*h:0);pad.scale(x?-1:1,y?-1:1)
   pad.drawImage(src,0,0);pad.restore()
  }
  pad.restore();ctx.drawImage(pad.canvas,-n,-n)
 }else if(kind==='glitchCut'){
  const shot=src.getContext('2d').getImageData(0,0,w,h),out=ctx.createImageData(w,h)
  const s=new Uint32Array(shot.data.buffer),d=new Uint32Array(out.data.buffer)
  for(let j=0;j<18;j++){
   const dx=Math.round(.07*m*Math.sin(13*j+Math.floor(10*u)*4)*w)
   for(let y=Math.round(h*j/18);y<Math.round(h*(j+1)/18);y++){
    for(let x=0;x<w;x++)d[y*w+x]=s[y*w+mirror(x-dx,w)]
   }
  }
  ctx.putImageData(out,0,0);rgb(ctx,w,h,m,0)
 }else{
  ctx.drawImage(src,0,0)
  if(kind==='flashCut')white(ctx,w,h,.95*m)
  else blurLine(ctx,w,h,.06*m*w,0,((kind==='whipLeft')===(u<.5)?-1:1)*.24*m*w)
 }
 ctx.restore()
 return true
}
// A clip edge supplies the missing side with opaque black. Overlays restore
// their original alpha after the transition so adjacent layers stay intact.
function edge(ctx,src,w,h,{kind,u,incoming,center},refresh,layer=false){
 const visible=incoming===(u>=.5)
 const split=Math.round(w*u),rows=Math.round(h*u)
 ctx.save()
 if(layer){
  const rgb=fit(flatten||(flatten=surface()),w,h)
  const frame=src.getContext('2d').getImageData(0,0,w,h)
  for(let i=3;i<frame.data.length;i+=4)frame.data[i]=255
  rgb.putImageData(frame,0,0)
 }
 const base=layer?flatten.canvas:src
 ctx.globalCompositeOperation='source-over';ctx.fillStyle='black';ctx.fillRect(0,0,w,h)
 if(paired.has(kind)){
  pair(ctx,incoming?null:base,incoming?base:null,w,h,kind,u,refresh)
 }else if(center){
  if(mattes[kind]){
   if(visible)ctx.drawImage(base,0,0)
   const mask=fit(plate||(plate=surface()),w,h)
   if(centred(mask,null,w,h,kind,u,refresh))ctx.drawImage(mask.canvas,0,0)
  }else{
   if(!visible){
    const black=fit(plate||(plate=surface()),w,h)
    black.fillStyle='black';black.fillRect(0,0,w,h)
   }
   centred(ctx,visible?base:plate.canvas,w,h,kind,u,refresh)
  }
 }else if(kind==='dissolve'){
  ctx.globalAlpha=incoming?u:1-u;ctx.drawImage(base,0,0)
 }else if(kind==='dip'||kind==='dipWhite'){
  if(visible)ctx.drawImage(base,0,0)
  ctx.globalAlpha=1-Math.abs(2*u-1);ctx.fillStyle=kind==='dipWhite'?'white':'black';ctx.fillRect(0,0,w,h)
 }else if(kind==='pushLeft'||kind==='pushRight'){
  ctx.drawImage(base,(kind==='pushLeft'?-1:1)*(split-(incoming?w:0)),0)
 }else{
  ctx.save();ctx.beginPath()
  if(!incoming)ctx.rect(0,0,w,h)
  if(kind==='iris')ctx.arc(w/2,h/2,Math.hypot(w,h)*u/2,0,Math.PI*2)
  else if(kind==='wipeUp'||kind==='wipeDown')ctx.rect(0,kind==='wipeUp'?h-rows:0,w,rows)
  else ctx.rect(kind==='wipeLeft'?w-split:kind==='splitOpen'?Math.floor((w-split)/2):0,0,split,h)
  ctx.clip('evenodd');ctx.drawImage(base,0,0);ctx.restore()
 }
 if(layer){ctx.globalAlpha=1;ctx.globalCompositeOperation='destination-in';ctx.drawImage(src,0,0)}
 ctx.restore()
}
let padding=null,flatten=null,plate=null
window.S3Visual={sampled,prepare,dependency,resources,mattes,notices,fit,surface,apply,centred,edge,paired,pair,rays:()=>masks.get('hit-rays')?.image,release(){masks.clear();padding=flatten=plate=field=null}}
})()
