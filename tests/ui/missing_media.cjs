// Run with effects_check.py STAGE SCRATCH --missing-media. Synthetic fixture only.
const {chromium}=require(process.env.S3_PLAYWRIGHT||'playwright')
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path')
;(async()=>{
 const browser=await chromium.launch({headless:true,channel:'msedge',args:['--mute-audio','--no-first-run','--disable-background-networking']})
 const p=await browser.newPage({viewport:{width:1500,height:860}})
 p.setDefaultTimeout(14000)
 const errors=[]
 p.on('pageerror',e=>errors.push(e.stack||e.message))
 p.on('dialog',async d=>{errors.push('unexpected native dialog');await d.dismiss()})
 const read=()=>p.evaluate(()=>api('fine',{action:'get'}))
 const ready=()=>p.waitForFunction(()=>fine.ready()&&fine.view(true).settled&&!fine.saving())
 const seek=async t=>{
  await p.fill('#feTC',String(t));await p.press('#feTC','Enter')
  await p.waitForFunction(t=>Math.abs(fine.view().time-t)<.001,t)
  await ready()
 }
 let phase='open'
 try{
  await p.goto(process.env.QA_URL)
  await p.waitForFunction(()=>document.documentElement.dataset.desktopReady==='1'&&db.jobs.length===3)
  await p.click('#fineMode');await ready()
  const original=await read(),main=original.clips.find(c=>c.track==='V1')
  const id=main.asset,row=p.locator('#feLibrary [data-asset="'+id+'"]')
  const missing=p.locator('[data-lane="V1"] [data-clip="'+main.id+'"].feOffline')
  const remove=async()=>{
   await row.click({button:'right'});await p.click('#feMenu [data-menu=removeBin]')
   await p.locator('dialog.s3RemoveDialog').waitFor()
   assert.match(await p.innerText('#s3RemoveMessage'),/1 个片段/)
  }
  phase='cancel'
  await remove()
  await p.locator('dialog.s3RemoveDialog').screenshot({path:'confirm.png'})
  await p.keyboard.press('Escape')
  await p.locator('dialog.s3RemoveDialog').waitFor({state:'detached'})
  assert.equal((await read()).hiddenCount,0)
  phase='remove'
  await remove();await p.click('.s3RemoveDialog [value=remove]')
  await missing.waitFor()
  await p.locator('#feMediaError.feOffline').waitFor()
  assert.match(await p.innerText('#feMediaError'),/素材缺失/)
  assert.equal(await p.locator('[data-lane="A1"] .feOffline').count(),1)
  assert.deepEqual((await read()).clips,original.clips)
  await p.screenshot({path:'removed.png'})
  phase='restore one'
  await p.locator('#feMediaError button').click()
  await p.click('#feDialog [data-action=restoreOne]')
  await missing.waitFor({state:'detached'});await ready()
  assert.deepEqual((await read()).clips,original.clips)
  console.log('PASS styled removal, Escape, V1 + A1 offline, monitor, restore, timeline unchanged')
  phase='move source'
  const folder=process.env.QA_FIXTURE
  assert.equal(path.dirname(folder),process.cwd())
  const file=path.join(folder,'插图.png')
  const moved=path.join(folder,'moved.png')
  await seek(2.6)
  const absent=p.locator('[data-lane=V2] .feShot.feOffline')
  fs.renameSync(file,moved)
  try{
   await absent.waitFor()
   await p.locator('#feMediaError.feOffline').waitFor()
   assert.match(await p.innerText('#feMediaError'),/插图/)
   await p.locator('#feMissing').click()
   await p.locator('#feDialog [data-action=relink]').waitFor()
   assert.match(await p.innerText('#feDialog'),/文件不存在/)
   await p.screenshot({path:'missing.png'})
   await p.keyboard.press('Escape')
  }finally{fs.renameSync(moved,file)}
  phase='automatic recovery'
  await absent.waitFor({state:'detached'});await ready()
  assert.deepEqual((await read()).clips,original.clips)
  assert.deepEqual(errors,[])
  console.log('PASS watched source, offline V2, relink command and automatic recovery')
 }catch(e){
  console.error(phase,errors)
  await p.screenshot({path:'failure.png'}).catch(()=>{})
  throw e
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
