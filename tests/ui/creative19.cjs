// Run with effects_check.py STAGE SCRATCH --creative
const {chromium}=require(process.env.S3_PLAYWRIGHT||'playwright')
const assert=require('node:assert/strict')
;(async()=>{
 const browser=await chromium.launch({headless:true,channel:'msedge',args:['--mute-audio','--no-first-run','--disable-background-networking']})
 const p=await browser.newPage({viewport:{width:1540,height:880}})
 p.setDefaultTimeout(10000)
 let step='init'
 const errors=[]
 p.on('pageerror',error=>errors.push(error.stack||error.message))
 p.on('dialog',d=>d.accept())
 const act=id=>p.locator('#fineRoot [data-action="'+id+'"]').first().click()
 const ready=()=>p.waitForFunction(()=>fine.ready()&&fine.view(true).settled&&!fine.saving())
 const read=()=>p.evaluate(()=>api('fine',{action:'get'}))
 const change=async(name,fn)=>{
  step=name
  const v=await p.innerText('#feVersion')
  await fn()
  await p.waitForFunction(v=>$('feVersion').textContent!==v,v)
  await ready()
  return (await read()).clips.find(c=>c.track==='V1')
 }
 try{
  await p.goto(process.env.QA_URL)
  await p.waitForFunction(()=>document.documentElement.dataset.desktopReady==='1'&&db.jobs.length===3)
  await p.click('#fineMode')
  await ready()
  const main=(await read()).clips.find(c=>c.track==='V1')
  await p.locator('[data-lane="V1"] [data-clip="'+main.id+'"]').click()
  if(!await p.locator('#feReverse').isVisible())await act('speed')
  assert.equal((await change('reverse',()=>p.check('#feReverse'))).reverse,true)
  await p.waitForFunction(()=>Array.from(document.querySelectorAll('#fineRoot video')).some(v=>v.src.includes('reverse=')&&v.readyState>=2))
  await p.fill('#feTC','0.35');await p.press('#feTC','Enter')
  await ready()
  assert.equal((await change('resetSpeed',()=>act('resetSpeed'))).reverse,false)
  console.log('PASS reverse proxy ready, seek and reset')
  await act('effectLibrary')
  for(const id of ['flipH','flipV','watercolor','pencil','shapeMask']){
   const updated=await change('add '+id,async()=>{
    await p.fill('#feEffectSearch',id)
    await p.locator('#feEffectList [data-effect="'+id+'"][data-fx=add]').click()
   })
   assert(updated.effects.find(f=>f.id===id).enabled)
  }
  for(const prop of ['shape','inverse']){
   const clip=await change('set '+prop,()=>p.selectOption('[data-mask-mode="'+prop+'"]','1'))
   assert.equal(clip.effects.find(f=>f.id==='shapeMask')[prop],1)
  }
  console.log('PASS mirror, watercolor, pencil and mask controls')
  await act('projectBin')
  step='project rename'
  const row=p.locator('#feLibrary [data-asset]').first()
  const before=(await read()).hiddenCount
  const original=(await read()).clips
  const rename=async (target,menu,name)=>{
   await target.click({button:'right'})
   await p.click(menu)
   if(name)await p.fill('.s3Rename input',name)
   else await p.click('.s3Rename [data-reset]')
   await p.click('.s3Rename [value=save]')
  }
  const oldName=await row.locator('.feName').innerText()
  await rename(row,'#feMenu [data-menu=renameBin]','测试镜头 A')
  await row.getByText('测试镜头 A').waitFor()
  assert.deepEqual((await read()).clips,original)
  await rename(row,'#feMenu [data-menu=renameBin]')
  await p.waitForFunction(name=>document.querySelector('#feLibrary [data-asset] .feName').innerText===name,oldName)
  console.log('PASS project rename, reset and timeline references')
  step='project removal'
  await row.click({button:'right'})
  await p.click('#feMenu [data-menu=removeBin]')
  await p.click('.s3RemoveDialog button[value=remove]')
  await p.waitForFunction(async n=>(await api('fine',{action:'get'})).hiddenCount===n+1,before)
  await p.waitForFunction(()=>fine.ready()&&!fine.saving()&&document.querySelector('.feShot.feOffline'))
  await row.click({button:'right'})
  await p.click('#feMenu [data-menu=restoreBin]')
  await p.waitForFunction(async n=>(await api('fine',{action:'get'})).hiddenCount===n,before)
  console.log('PASS project bin context menu and restore')
  step='catalogue'
  await p.evaluate(()=>window.sharedLibrary.open())
  await p.locator('#shRoots [data-root]').filter({hasText:'creative'}).click()
  step='folder hierarchy'
  await p.waitForFunction(()=>document.querySelectorAll('#shRows [data-row]').length===2)
  const folder=name=>p.locator('#shRoots [data-root]').filter({hasText:name}).first()
  const toggle=name=>folder(name).locator('..').locator('[data-fold]')
  await toggle('项目素材').click()
  await toggle('03 封面').click()
  await folder('可编辑分层').click()
  await p.waitForFunction(()=>document.querySelector('#shContext').textContent.endsWith('可编辑分层'))
  assert.equal(await p.locator('#shRows [data-row]').count(),1)
  assert.equal(await folder('可编辑分层').evaluate(e=>e.parentElement.parentElement.parentElement.closest('.shChildren')!==null),true)
  await p.locator('#shRoots').screenshot({path:'tree.png'})
  const box=await p.locator('#shRoots').boundingBox()
  await p.screenshot({path:'folders-detail.png',clip:{x:box.x-8,y:box.y-37,width:box.width+16,height:box.height+43}})
  await p.screenshot({path:'folders.png'})
  await toggle('项目素材').click()
  assert.equal(await folder('可编辑分层').count(),0)
  await folder('creative').click()
  console.log('PASS hierarchy, subfolder filter, collapse, duplicate roots')
  step='catalogue rename'
  const item=p.locator('#shRows [data-row]').filter({hasText:'片段.mp4'}).first()
  await item.locator('[data-pick]').check()
  await rename(item,'#sharedLibrary .shMenu [data-rename]','新名 · B')
  const renamed=p.locator('#shRows [data-row]').filter({hasText:'新名 · B'}).first()
  await renamed.waitFor()
  assert(await renamed.locator('[data-pick]').isChecked())
  await rename(renamed,'#sharedLibrary .shMenu [data-rename]')
  await item.waitFor()
  console.log('PASS catalogue rename, retain check and restore')
  step='catalogue removal'
  await item.click({button:'right'})
  await p.locator('#sharedLibrary .shMenu button',{hasText:'从素材库移除'}).click()
  await p.click('.s3RemoveDialog button[value=remove]')
  await item.waitFor({state:'detached'})
  await p.check('#shRemoved')
  await item.click({button:'right'})
  await p.locator('#sharedLibrary .shMenu button',{hasText:'恢复到素材库'}).click()
  await item.waitFor({state:'detached'})
  await p.uncheck('#shRemoved')
  await item.waitFor()
  console.log('PASS shared catalogue context menu and restore')
  assert.deepEqual(errors,[])
 }catch(error){
  await p.screenshot({path:'creative-failure.png'}).catch(()=>{})
  console.error('CREATIVE',step,await p.locator('#toast').textContent().catch(()=>''),errors)
  throw error
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
