// One shared WebGL surface for the program monitor. Only playback uses this
// path. Preserve the order of Canvas filters, masks and sampled effects by
// feeding each result back to its own deck before the next operation.
;(()=>{
'use strict'
const modes={impact:1,rgbSplit:2,directionBlur:3,glow:4,sharpen:5,shapeMask:6,chromaKey:7,watercolor:8,pencil:9,vignette:10}
const vertex=`#version 300 es
void main(){
 vec2 p=vec2((gl_VertexID<<1)&2,gl_VertexID&2);
 gl_Position=vec4(p*2.-1.,0.,1.);
}`
const fragment=`#version 300 es
precision highp float;
precision highp int;
uniform sampler2D src,aux;
uniform int mode;
uniform float s;
uniform vec4 a,b;
out vec4 pixel;
vec3 straight(vec4 v){return v.rgb/max(1./255.,v.a);}
ivec2 mirror(ivec2 p,ivec2 size){
 ivec2 edge=max(size-1,ivec2(1));
 return min(size-1,edge-abs(abs(p)%(2*edge)-edge));
}
vec3 readAt(ivec2 p,ivec2 size){
 return straight(texelFetch(src,mirror(p,size),0));
}
float paper(ivec2 p){
 int i=(p.x&255)+((p.y&255)<<8);
 int n=(i*25173+13849)&65535;
 n=((n^(n>>7))*17431)&65535;
 int h=abs(((2*p.x+3*p.y+(n&3))&15)-8);
 int v=abs(((3*p.x-2*p.y+((n>>2)&3))&31)-16);
 return floor(float((n>>8)-128)/5.)+float((4-h)*4+(8-v));
}
void main(){
 ivec2 size=textureSize(src,0);
 ivec2 p=ivec2(gl_FragCoord.xy);
 p.y=size.y-1-p.y;
 vec4 current=texelFetch(src,p,0);
 vec3 c=straight(current);
 float alpha=current.a;
 if(mode==1){
  c+=vec3(.24*s*texture(aux,(vec2(p)+.5)/vec2(size)).r);
 }else if(mode==2){
  ivec2 offset=ivec2(a.xy);
  c.r=readAt(p+offset,size).r;
  c.b=readAt(p-offset,size).b;
 }else if(mode==3){
  int steps=int(a.z);
  if(steps>0){
   vec3 sum=vec3(0.);
   for(int k=-steps;k<=steps;k++){
    ivec2 d=ivec2(floor(a.xy*float(k)/float(steps)+.5));
    sum+=readAt(p+d,size);
   }
   c=sum/float(2*steps+1);
  }
 }else if(mode==10){
  vec2 uv=(vec2(p)+.5)*2./vec2(size)-1.;
  float radius2=dot(uv,uv);
  c*=1.-.25*s*radius2*radius2;
 }else if(mode==6){
  vec2 d=vec2(p)+.5-a.xy;
  vec2 uv=abs(mat2(b.x,-b.y,b.y,b.x)*d/a.zw);
  float dist=b.z>.5?max(uv.x,uv.y):length(uv);
  float k=smoothstep(0.,1.,.5+(1.-dist)*abs(b.w));
  alpha*=1.-s*(b.w<0.?k:1.-k);
 }else if(mode==7){
  vec3 delta=255.*c-a.rgb;
  float total=dot(delta,vec3(1.));
  vec3 key=a.rgb-vec3(dot(a.rgb,vec3(1./3.)));
  float norm=dot(key,key);
  float d=sqrt(max(0.,dot(delta,delta)-min(.27,norm/9600.)*total*total))-s*360.;
  if(d<=0.)alpha=0.;
  else if(d<a.w+40.){
   if(d<a.w)alpha*=smoothstep(0.,a.w,d);
   if(norm>1.)c-=key*(max(0.,dot(c,key))*b.x/norm*(1.-d/(a.w+40.)));
  }
 }else{
  vec3 soft=straight(texelFetch(aux,p,0));
  if(mode==4)c+=(1.-c)*soft*s*.5;
  if(mode==5)c+=(c-soft)*s*2.5;
  if(mode==8||mode==9){
   vec3 luma=vec3(.299,.587,.114)*255.;
   float l=dot(c,luma),m=dot(soft,luma);
   vec3 ink;
   if(mode==9){
    float lead=min(255.,255.*min(255.,l+4.)/min(255.,m+4.));
    float shade=42.-.52*(255.-lead)-.20*l+paper(p)*(1.-l/255.);
    ink=1.03*mix(c,soft,.2)+shade/255.;
   }else{
    vec3 v=mix(c,soft,.68)*255.;
    ink=(min(vec3(255.),.4*v+13.2*floor(v/22.+.5)+10.)-max(0.,m-l))/255.;
   }
   c=mix(c,clamp(ink,0.,1.),s);
  }
 }
 pixel=vec4(clamp(c,0.,1.)*alpha,alpha);
}`

let renderer,failed=false,idle=0
function create(){
 const canvas=document.createElement('canvas')
 const gl=canvas.getContext('webgl2',{antialias:false,depth:false,stencil:false,failIfMajorPerformanceCaveat:true})
 if(!gl)return null
 canvas.onwebglcontextlost=()=>{failed=true}
 const program=gl.createProgram()
 for(const [type,code] of [[gl.VERTEX_SHADER,vertex],[gl.FRAGMENT_SHADER,fragment]]){
  const shader=gl.createShader(type)
  gl.shaderSource(shader,code);gl.compileShader(shader);gl.attachShader(program,shader);gl.deleteShader(shader)
 }
 gl.linkProgram(program)
 if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(program))
 gl.useProgram(program)
 gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL,true)
 gl.disable(gl.DITHER)
 const loc=name=>gl.getUniformLocation(program,name)
 const mode=loc('mode'),amount=loc('s'),a=loc('a'),b=loc('b')
 gl.uniform1i(loc('src'),0)
 gl.uniform1i(loc('aux'),1)
 for(let i=0;i<2;i++){
  gl.activeTexture(gl.TEXTURE0+i)
  gl.bindTexture(gl.TEXTURE_2D,gl.createTexture())
  for(const key of [gl.TEXTURE_MIN_FILTER,gl.TEXTURE_MAG_FILTER])gl.texParameteri(gl.TEXTURE_2D,key,gl.LINEAR)
  for(const key of [gl.TEXTURE_WRAP_S,gl.TEXTURE_WRAP_T])gl.texParameteri(gl.TEXTURE_2D,key,gl.CLAMP_TO_EDGE)
  gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,1,1,0,gl.RGBA,gl.UNSIGNED_BYTE,null)
 }
 gl.viewport(0,0,1,1)
 gl.uniform1i(mode,2)
 gl.drawArrays(gl.TRIANGLES,0,3)
 function upload(unit,image){
  gl.activeTexture(gl.TEXTURE0+unit)
  gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,image)
 }
 function draw(ctx,tmp,w,h,fx,value,rays){
  const id=fx.id,s=value/100
  if(canvas.width!==w||canvas.height!==h){canvas.width=w;canvas.height=h;gl.viewport(0,0,w,h)}
  gl.uniform1i(mode,modes[id])
  gl.uniform1f(amount,s)
  if(id==='directionBlur'||id==='rgbSplit'){
   const angle=fx.angle??0,rad=angle*Math.PI/180
   const dx=Math.cos(rad),dy=Math.sin(rad)
   if(id==='rgbSplit')gl.uniform4f(a,Math.round(.015*s*w*dx),Math.round(.015*s*w*dy),0,0)
   else{
    const r=Math.round(36*s*h/1080)
    gl.uniform4f(a,r*dx,r*dy,!angle||angle===180?r:Math.min(r,8),0)
   }
  }else if(id==='shapeMask'){
   const angle=(fx.rotation||0)*Math.PI/180,rx=w*(fx.sizeX??50)/200,ry=h*(fx.sizeY??60)/200
   const small=Math.min(rx,ry),factor=small/Math.max(1,small*(fx.feather??4)*.02)
   gl.uniform4f(a,w*(fx.centerX??50)/100,h*(fx.centerY??50)/100,rx,ry)
   gl.uniform4f(b,Math.cos(angle),Math.sin(angle),fx.shape??0,fx.inverse>=.5?-factor:factor)
  }else if(id==='chromaKey'){
   gl.uniform4f(a,fx.r??0,fx.g??255,fx.b??0,(fx.softness??15)*2.55)
   gl.uniform4f(b,(fx.spill??65)/100,0,0,0)
  }else if(id!=='vignette'){
   const scale=Math.min(w/1920,h/1080)
   const radius=id==='impact'?0:id==='glow'?(fx.radius??12)*s*h/1080:
    id==='sharpen'?1.5*scale:Math.max(.45,(fx.detail??5)*1.9*scale)
   if(tmp.canvas.width!==w||tmp.canvas.height!==h){tmp.canvas.width=w;tmp.canvas.height=h}
   tmp.save();tmp.globalCompositeOperation='copy'
   tmp.filter=radius?'blur('+radius+'px)':'none'
   tmp.drawImage(rays||ctx.canvas,0,0,w,h)
   tmp.restore()
   upload(1,tmp.canvas)
  }
  upload(0,ctx.canvas)
  gl.drawArrays(gl.TRIANGLES,0,3)
  if(gl.isContextLost())return false
  ctx.save();ctx.globalCompositeOperation='copy';ctx.filter='none'
  ctx.drawImage(canvas,0,0);ctx.restore()
  return true
 }
 // Prime the Canvas -> GL -> Canvas copies as well as the program. Some
 // drivers compile the interop shaders on the first real texture transfer.
 const first=document.createElement('canvas').getContext('2d')
 const tmp=document.createElement('canvas').getContext('2d')
 first.canvas.width=960;first.canvas.height=540;first.fillRect(0,0,960,540)
 draw(first,tmp,960,540,{id:'glow'},40)
 first.canvas.width=tmp.canvas.width=0
 return {draw,release(){canvas.onwebglcontextlost=null;gl.getExtension('WEBGL_lose_context')?.loseContext()}}
}
function disable(e){
 failed=true
 console.warn('精剪预览已切换到软件合成',e)
}
function prepare(clips){
 if(renderer||failed||idle||!window.requestIdleCallback||!clips.some(c=>c.effects?.some(f=>modes[f.id]&&
  (f.enabled||c.keyframes?.['fx.'+f.id+'.enabled']))))return
 idle=requestIdleCallback(()=>{
  idle=0
  try{renderer=create();failed=!renderer}catch(e){disable(e)}
 },{timeout:500})
}
function apply(ctx,tmp,w,h,fx,value,rays){
 if(!renderer||failed||!modes[fx.id]||(!value&&fx.id!=='chromaKey')||(fx.id==='impact'&&!rays?.naturalWidth))return false
 try{return renderer.draw(ctx,tmp,w,h,fx,value,rays)}catch(e){disable(e);return false}
}
function release(){
 if(idle)cancelIdleCallback(idle)
 idle=0;renderer?.release();renderer=null;failed=false
}
window.S3PreviewFX={prepare,apply,release,ready:()=>!!renderer&&!failed,needsShader:fx=>fx.enabled&&!!modes[fx.id]}
})()
