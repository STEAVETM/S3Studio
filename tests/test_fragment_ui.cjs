// Isolated Edge fixture. No workspace, video files or running app required.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const {chromium} = require(process.env.S3_PLAYWRIGHT || 'playwright')
const ui = path.join(__dirname, '../src/ui')
const html = fs.readFileSync(path.join(ui, 'index.html'), 'utf8')
const section = (a, b) => {
  const i = html.indexOf(a), j = html.indexOf(b, i)
  assert(i >= 0 && j > i)
  return html.slice(i, j)
}

async function run() {
  const browser = await chromium.launch({channel:'msedge', headless:true,
    args:['--mute-audio','--no-first-run','--disable-background-networking']})
  try {
    const p = await browser.newPage({viewport:{width:1100,height:720}})
    const errors = []
    p.on('pageerror', e=>errors.push(e.message))
    p.on('dialog', d=>{ errors.push('native dialog'); d.dismiss() })
    p.setDefaultTimeout(5000)
    await p.setContent('<!doctype html><meta charset="utf-8">'+section('<style>', '<link')+
      '<div id="files"><button data-job="8">录像</button></div><select id="source"></select><div id="jobs"></div>'+
      section('<div id="recordingMenu"', '<dialog id="tasks"'))
    for (const file of ['studio','desktop','controls']) {
      await p.addStyleTag({path:path.join(ui, 'styles', file+'.css')})
    }
    await p.evaluate(()=>{
      const row={id:8,name:'测试录像.mp4',status:'已完成',meta:{archive:{status:'done'}}}
      Object.assign(window,{
        row,job:row,cur:{id:3},mode:'select',scope:8,selectionScope:8,removed:[{job:8},{job:9}],
        calls:[],plans:[],actions:[],headers:{},network:0,inRefresh:false,returnTime:{t:42},
        jobs:i=>i===8?row:null,$:id=>document.getElementById(id),tc:t=>String(t),esc:String,
        clamp:(x,l,h)=>Math.min(h,Math.max(l,x)),
        resetFilters:()=>calls.push('filters'),filterRecording:i=>{window.scope=i},
        suspendStrip:()=>calls.push('strip'),leaveSource:()=>calls.push('release'),
        refresh:(force,reset)=>calls.push(['refresh',force,reset,window.scope]),
        source:(job,t)=>calls.push(['source',job.id,t]),toast:s=>calls.push(s),
        fetch:(url,options)=>{
          const d=JSON.parse(options.body)
          actions.push(d)
          if(['retry','supplement','renameRecording'].includes(d.op))return Response.json({job:d.job})
          if(d.op==='fragmentProgress')return Response.json({active:true,progress:.625,stage:'正在写入'})
          return new Promise(resolve=>{
            const finish=result=>resolve(Response.json(result))
            if(d.op==='planFragmentRecording')plans.push(finish)
            else if(d.op==='fragmentRecording')window.complete=finish
            else throw Error('Unexpected operation '+d.op)
          })
        },
        plan:{name:'<test>.mp4',token:'valid',total:12,clips:4,saved:2,protected:1,parts:3,
          originalBytes:2**30,estimatedBytes:2**28,savedBytes:3*2**28,duration:2400,keptDuration:600}
      })
    })
    const shared=fs.readFileSync(path.join(ui,'scripts/shared.js'),'utf8')
    await p.addScriptTag({content:shared.slice(shared.indexOf('window.S3Rename='),shared.indexOf("dialog.id='sharedLibrary'"))})
    await p.addScriptTag({content:section('const pad=n=>','const esc=x=>')+
      section('async function api(', 'function bind(')+
      section('async function post(', 'let customWindow=')+
      section('const archiveStates=', 'function tasks()')+
      section("$('jobs').onclick=", "bind('archivePreferences'")+
      section('const recordingDialog=', 'async function confirmRecordingDelete(')})
    assert.deepEqual(await p.evaluate(()=>[...[.0001,.9999,1,13.533,59.9999,60,3599.9999,3600,3600.123].map(recordingTime),tc(13.533)]),
      ['00:01','00:01','00:01','00:14','01:00','01:00','01:00:00','01:00:00','01:00:01','00:13.533'])
    const menu=()=>p.click('[data-job="8"]',{button:'right'})
    const open=async()=>{await menu();await p.click('#recordingFragment')}
    const range=value=>p.check('#fragmentScope [value="'+value+'"]')
    const resolvePlan=(i,options={})=>p.evaluate(([i,options])=>plans[i]({...plan,...options}),[i,options])
    const confirm=async()=>{await p.check('#fragmentAck');await p.click('#fragmentConfirm')}
    const status=text=>p.waitForFunction(text=>$('fragmentStatus').textContent.includes(text),text)
    // Right-clicking a different recording must not dispatch the playing clip or change its filter.
    await p.evaluate(()=>{window.job={id:9};window.scope=9})
    await menu()
    assert(await p.isVisible('#recordingSupplement'))
    assert(await p.isVisible('#recordingReanalyze'))
    await p.click('#recordingReanalyze')
    assert(await p.isHidden('#recordingMenu'))
    await menu()
    await p.click('#recordingSupplement')
    for (const state of ['录制中','识别中','校准中','排队','等封装']) {
      await p.evaluate(s=>{row.status=s},state)
      await menu()
      assert(await p.isHidden('#recordingReanalyze'))
      assert(await p.isHidden('#recordingSupplement'))
      await p.keyboard.press('Escape')
    }
    await p.evaluate(()=>{row.status='错误'})
    await menu()
    assert(await p.isHidden('#recordingSupplement'))
    await p.keyboard.press('ArrowDown')
    assert.equal(await p.evaluate(()=>document.activeElement.id),'recordingRename')
    await p.keyboard.press('ArrowDown')
    assert.equal(await p.evaluate(()=>document.activeElement.id),'recordingReanalyze')
    await p.keyboard.press('Enter')
    await menu()
    await p.evaluate(()=>{row.status='排队'})
    await p.click('#recordingReanalyze')
    await p.evaluate(()=>{row.status='已完成';$('jobs').innerHTML=taskRow(row)})
    await p.click('[data-re="8"]')
    await p.waitForFunction(()=>calls.filter(c=>c[0]==='refresh').length===4)
    assert.deepEqual(await p.evaluate(()=>actions),['retry','supplement','retry','retry'].map(op=>({op,job:8})))
    await menu()
    await p.click('#recordingRename')
    await p.fill('.s3Rename input','   ')
    assert(await p.isDisabled('.s3Rename [value=save]'))
    await p.keyboard.press('Escape')
    await menu()
    await p.click('#recordingRename')
    await p.fill('.s3Rename input',' 雨天 <双杀> ')
    await p.keyboard.press('Enter')
    await p.waitForFunction(()=>actions.length===5)
    assert.deepEqual(await p.evaluate(()=>actions.at(-1)),{op:'renameRecording',job:8,previous:'测试录像.mp4',name:'雨天 <双杀>'})
    assert.deepEqual(await p.evaluate(()=>[job.id,scope]),[9,9])
    await p.evaluate(()=>{window.job=row;window.scope=8;calls.length=0;actions.length=0;$('jobs').replaceChildren()})
    console.log('PASS recording menu, independent retry and supplement, busy and stale state, keyboard and task parity')
    await p.evaluate(()=>{row.meta.fragment={}})
    await menu()
    assert(await p.isHidden('#recordingFragment'))
    await p.keyboard.press('Escape')
    await p.evaluate(()=>{delete row.meta.fragment})
    await open()
    await status('正在计算')
    assert(await p.isDisabled('#fragmentConfirm'))
    await p.keyboard.press('Escape')
    await open()
    await range('keep')
    await resolvePlan(2,{error:'暂无入选片段'})
    await status('暂无入选片段')
    await range('exceptSkipped')
    await resolvePlan(3)
    await resolvePlan(1,{token:'stale',clips:12})
    await resolvePlan(0,{error:'previous dialog'})
    assert.match(await p.innerText('#fragmentCounts'), /4 \/ 12/)
    assert.match(await p.innerText('#fragmentSaving'), /768 MB.*3 个分片/)
    assert.match(await p.innerText('#fragmentProtected'), /2 个.*1 个/)
    assert.equal(await p.innerText('#fragmentName'),'测试录像.mp4（<test>.mp4）')
    assert(await p.isDisabled('#fragmentConfirm'))
    await p.check('#fragmentAck')
    await range('all')
    assert(await p.isDisabled('#fragmentConfirm'))
    await resolvePlan(4)
    assert(!(await p.isChecked('#fragmentAck')))
    await confirm()
    await p.evaluate(()=>complete({error:'计划已过期'}))
    await status('计划已过期')
    assert(await p.isDisabled('#fragmentConfirm'))
    await range('keep')
    await resolvePlan(5,{token:'keep-only'})
    await confirm()
    await p.keyboard.press('Escape')
    await p.evaluate(()=>{$('fragmentConfirm').onclick()})
    await status('正在写入 · 62%')
    assert(await p.isVisible('#fragmentDialog'))
    assert(await p.isDisabled('#fragmentCancel'))
    assert(await p.isDisabled('[value="exceptSkipped"]'))
    assert.deepEqual(await p.evaluate(()=>actions.filter(x=>x.op==='fragmentRecording')),[
      {op:'fragmentRecording',job:8,scope:'all',token:'valid'},
      {op:'fragmentRecording',job:8,scope:'keep',token:'keep-only'}
    ])
    await p.evaluate(()=>complete({removed:[8],jobs:[11,12,13],parts:3,savedBytes:2**29}))
    await p.waitForFunction(()=>!$('fragmentDialog').open)
    assert.deepEqual(await p.evaluate(()=>[scope,selectionScope,removed,calls]),[
      0,0,[{job:9}],['strip','release',['source',8,42],'strip','release','filters',
        ['refresh',true,true,11],'已保存 3 个分片，实际节省 512 MB']
    ])
    assert.deepEqual(errors,[])
    console.log('PASS fragment menu, scopes, out-of-order plans, cancellation, confirmation, retry, progress and refresh')
  } finally { await browser.close() }
}
run().catch(e=>{console.error(e);process.exitCode=1})
