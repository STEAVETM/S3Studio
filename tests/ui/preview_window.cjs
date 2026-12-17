// Keyboard, progress, task cancellation, playback and non-destructive edits.
const {chromium}=require(process.env.S3_PLAYWRIGHT||'playwright')
const assert=require('node:assert/strict')
;(async()=>{
 const browser=await chromium.launch({headless:true,channel:'msedge',
  args:['--mute-audio','--no-first-run','--disable-background-networking','--enable-gpu']})
 try{
  const p=await browser.newPage({viewport:{width:1440,height:900}})
  p.setDefaultTimeout(15000)
  const errors=[],manual=[]
  p.on('pageerror',e=>{console.error(e.stack);errors.push(e.message)})
  p.on('request',r=>{
   if(!r.url().endsWith('/action'))return
   const q=r.postDataJSON()
   if(q.op==='preview'&&q.action==='start'&&!q.auto)manual.push(q)
  })
  const click=a=>p.click('#fineRoot [data-action="'+a+'"]')
  const ready=()=>p.waitForFunction(()=>fine.ready()&&fine.view(true).settled&&!fine.saving())
  const complete=()=>p.waitForFunction(()=>!$('previewTask').hidden&&$('previewEta').textContent==='已完成'&&$('previewProgress').value>0)
  await p.addInitScript(()=>{
   const bridge=new EventTarget()
   window.qaScopes=[]
   bridge.postMessage=msg=>{if(msg.startsWith('preview:'))window.qaScopes.push(msg)}
   window.chrome??={}
   Object.defineProperty(window.chrome,'webview',{value:bridge})
   window.hostRun=()=>bridge.dispatchEvent(new MessageEvent('message',{data:'preview:run'}))
  })
  const scope=expected=>p.waitForFunction(s=>window.qaScopes.at(-1)===s,expected)
  await p.goto(process.env.QA_URL)
  await p.waitForFunction(()=>document.documentElement.dataset.desktopReady==='1'&&db.jobs.length===3)
  await p.click('#fineMode');await ready().catch(async e=>{
   console.error(await p.evaluate(()=>[window.qaScopes,$('toast').textContent,document.hasFocus(),typeof fine]))
   throw e
  })
  const revision=await p.evaluate(()=>fine.revision())
  await p.evaluate(()=>fine.control({time:0}))
  await click('fit');await click('zoomIn')
  await scope('preview:on')
  await p.focus('#feTC');await scope('preview:off')
  await p.evaluate(()=>hostRun())
  await p.keyboard.press('Control+Space');await p.keyboard.press('Control+Enter')
  assert.equal(manual.length,0)
  await p.press('#feTC','Escape')
  // VK_PROCESSKEY (229) still carries the physical Space code on some IMEs.
  await scope('preview:on')
  assert(await p.evaluate(()=>{
   const chord=repeat=>document.activeElement.dispatchEvent(new KeyboardEvent('keydown',{
    bubbles:true,cancelable:true,ctrlKey:true,key:'Process',keyCode:229,code:'Space',isComposing:true,repeat
   }))
   const handled=!chord(false)
   chord(true)
   hostRun()
   return handled
  }), 'the IME-marked Ctrl+Space was ignored')
  await p.waitForFunction(()=>$('previewProgress').value>0&&!$('previewTask').hidden)
  assert.equal(manual.length,1)
  assert.equal(manual[0].start,0)
  assert.equal(manual[0].end,270)
  assert(!await p.evaluate(()=>fine.view().playing))
  await p.click('#manage')
  await p.waitForSelector('#tasks[open] #previewTask')
  await scope('preview:off')
  await p.evaluate(()=>hostRun())
  await p.keyboard.press('Control+Space')
  await p.keyboard.press('Control+Enter')
  assert.equal(manual.length,1)
  const amount=await p.evaluate(()=>$('previewProgress').value)
  assert(await p.locator('#fePressure .feLoad-ready').count())
  if(await p.isVisible('#previewCancel')){
   await p.click('#previewCancel')
   await p.waitForFunction(()=>$('previewCancel').hidden)
   assert(await p.evaluate(()=>$('previewProgress').value)>=amount)
  }
  await p.locator('#tasks button').first().click()
  await click('prerender')
  await complete()
  const after=await p.evaluate(()=>[fine.revision(),$('previewProgress').value,
   parseFloat(document.querySelector('#fePressure .feLoad-ready').style.width)])
  assert.deepEqual(after,[revision,270,100])
  await scope('preview:on')
  for(const input of ['Control+Space','host']){
   await p.waitForTimeout(300)
   const prior=manual.length
   const sent=p.waitForRequest(r=>r.url().endsWith('/action')&&r.postDataJSON().op==='preview'&&r.postDataJSON().action==='start'&&!r.postDataJSON().auto)
   if(input==='host')await p.evaluate(()=>hostRun())
   else await p.keyboard.press(input)
   await sent
   await complete()
   assert.equal(manual.length,prior+1)
   assert(!await p.evaluate(()=>fine.view().playing))
  }
  await click('fit')
  assert.equal(await p.evaluate(()=>parseFloat(document.querySelector('#fePressure .feLoad-ready').style.width)),50)
  await p.evaluate(()=>fine.control({time:1.1}))
  await ready()
  await p.waitForTimeout(200)
  const log=await p.evaluate(async()=>{
   const c=document.querySelector('.fePreviewCache'),ticks=[]
   fine.control({transport:'play'})
   const start=performance.now()
   while(performance.now()-start<1100){
    await new Promise(requestAnimationFrame)
    const v=fine.view().time
    if(v!==ticks.at(-1)?.[0])ticks.push([v,!c.hidden])
   }
   fine.pause()
   return ticks
  })
  const hits=log.filter(x=>x[1]).length
  console.log('cached',hits,'of',log.length,'time',log.at(-1)[0])
  assert(hits>log.length*.6&&log.at(-1)[0]>1.75)
  await ready()
  assert(await p.locator('.fePreviewCache').isHidden())
  assert.deepEqual(await p.locator('#fePreviewScale option').evaluateAll(nodes=>nodes.map(n=>n.value)),['1','2','4','8'])
  await p.evaluate(()=>fine.control({time:0}))
  await click('zoomIn')
  await p.selectOption('#fePreviewScale','4')
  await p.waitForFunction(()=>!document.querySelector('#fePressure .feLoad-ready'))
  await Promise.all([
   p.waitForRequest(r=>r.url().endsWith('/action')&&r.postDataJSON().op==='preview'&&r.postDataJSON().action==='start'&&r.postDataJSON().divisor===4&&!r.postDataJSON().auto),
   p.keyboard.press('Control+Enter')
  ])
  await complete()
  assert.equal(manual.at(-1).divisor,4)
  await p.evaluate(()=>fine.control({time:1.1}));await ready()
  await p.evaluate(()=>fine.control({transport:'play'}))
  await p.waitForFunction(()=>document.querySelector('.fePreviewCache:not([hidden])')?.width===480)
  await p.evaluate(()=>fine.pause());await ready()
  await p.selectOption('#fePreviewScale','2')
  await p.waitForFunction(()=>parseFloat(document.querySelector('#fePressure .feLoad-ready')?.style.width)===100)
  await p.click('#deliver')
  await p.waitForSelector('#delivery[open]')
  assert.deepEqual(await p.locator('#renderResolution option').allTextContents(),['480p','720p','1080p'])
  assert.deepEqual(await p.locator('#renderFps option').allTextContents(),['30 fps','60 fps'])
  assert.equal(await p.inputValue('#renderResolution'),'1080')
  assert.equal(await p.inputValue('#renderFps'),'60')
  await p.selectOption('#renderResolution','480')
  await p.selectOption('#renderFps','30')
  await p.selectOption('#mask','off')
  assert.equal(await p.textContent('#startRender'),'导出')
  const fs=require('node:fs'),path=require('node:path')
  const fixture=process.env.QA_FIXTURE
  await p.click('#startRender')
  await p.waitForFunction(()=>!$('startRender').disabled)
  assert.equal(await p.evaluate(()=>db.render),null)
  const proposed=fs.readFileSync(path.join(fixture,'suggested.txt'),'utf8')
  assert.equal(path.dirname(proposed),path.join(fixture,'fixture'))
  assert.match(path.basename(proposed),/^样片 · 帧率转换_\d{8}-\d{6}_480p30\.mp4$/)
  await p.click('#startRender')
  await p.waitForFunction(()=>db.render?.status==='done'||db.render?.status==='error',null,{timeout:60000})
  assert.deepEqual(await p.evaluate(()=>[db.render.status,db.render.resolution,db.render.fps]),['done',480,30])
  assert((await p.textContent('#renderLabel')).includes('480p · 30 fps'))
  await p.locator('#delivery button').first().click()
  const saved=path.join(fixture,'我的成片.mp4')
  assert(fs.statSync(saved).size>0)
  assert.equal(await p.evaluate(()=>db.render.output),saved)
  assert.equal(await p.evaluate(async()=>(await api('folder',{moviesOnly:true})).folder),fixture)
  const profile=path.join(process.env.QA_FIXTURE,'testhome')
  assert.equal(process.env.S3STUDIO2_HOME,profile)
  fs.mkdirSync(profile,{recursive:true})
  const config=path.join(profile,'Preferences.json')
  const save=gb=>fs.writeFileSync(config,JSON.stringify({diskReserveGB:gb}))
  // Simulate a low drive by raising the threshold in this throwaway profile.
  const info=fs.statfsSync(profile)
  if(info.bavail*info.bsize<1024**4){
   save(1024)
   await p.waitForSelector('#diskWarning[open]')
   assert.match(await p.textContent('#diskMessage'),/1024 GB/)
   await p.click('#diskWarning button')
   await p.waitForTimeout(2400)
   assert(!await p.isVisible('#diskWarning'))
   save(8)
   await p.waitForFunction(()=>!storageEpisode)
   save(1024)
   await p.waitForSelector('#diskWarning[open]')
   save(8)
   await p.waitForFunction(()=>!$('diskWarning').open)
  }
  assert.equal(await p.evaluate(()=>fine.revision()),revision)
  assert.deepEqual(errors,[])
  console.log('PASS keyboard focus, visible range, task, partial progress, pause, resume, cached playback')
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
