// A clicked control must not own the next editing shortcut. Native popups
// keep pointer and Tab/Enter navigation. Only text fields own typing keys.
window.S3Keys=(()=>{
 const typing=el=>!!(el?.isContentEditable||el?.matches?.(
  'textarea,input:not([type=button],[type=submit],[type=reset],[type=checkbox],[type=radio],[type=range],[type=color],[type=file],[type=image])'))
 const writing=e=>e.isComposing||e.keyCode===229||typing(e.target)
 function release(el){
  if(el!==document.activeElement||!el?.matches('input,select,button,summary')||typing(el))return
  const modal=el.closest('dialog[open]')
  if(modal)modal.focus({preventScroll:true})
  else el.blur()
 }
 // A scrubber or canvas may cancel the normal mousedown focus change.
 document.addEventListener('pointerdown',e=>{
  const old=document.activeElement
  if(!typing(old)||old.contains(e.target)||e.target.closest('label')?.control===old)return
  if(!typing(e.target))old.blur()
 },true)
 document.addEventListener('click',e=>{
  if(!e.detail)return
  const el=e.target.closest('button,summary,input[type=button]')
  if(el)setTimeout(()=>release(el),0)
 },true)
 // Don't blur selects on pointerdown/click, which closes native pickers.
 document.addEventListener('change',e=>{
  if(e.target.matches('select,input[type=range],input[type=checkbox],input[type=radio],input[type=color]'))
   setTimeout(()=>release(e.target),0)
 },true)
 function guard(e){
  if(writing(e))return
  if(e.key===' '||e.code==='Space'){
   e.preventDefault()
   if(e.type==='keydown')release(e.target)
  }else if(e.type==='keydown'&&(e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='a')e.preventDefault()
 }
 document.addEventListener('keydown',guard,true)
 document.addEventListener('keyup',guard,true)
 return {typing,writing}
})()
