// S3 Studio local addition, revised 2026-12-19 (GPLv3).
// GPL-3.0, local marker sink for s3si.ts shell-v0.10.1. No uploader or name records.
import {join} from "node:path";
import {LivePipeline} from "./live_next/pipeline.ts";
import {hasBacking} from "./live_next/feed_hint.ts";
const [input, start, duration, rate] = Deno.args;
const file = input === "@obs" ? undefined : input;
const root = import.meta.dirname!;
const send = (obj:unknown) => console.log(JSON.stringify(obj));
let hint=false, nextHint=-1;
const pipeline = await LivePipeline.create({
  markerInput: input === "@packed" ? "packed" : "standard",
  file, device: file ? undefined : "OBS Virtual Camera", realtime:!file,
  start: Number(start)||undefined, duration:Number(duration)||undefined,
  fps:Number(rate)||10, models:join(root,"models_b4"), recognitionModels:join(root,"recognition","models"),
  contextModel:join(root,"detect","models","context_mnv3s_512.onnx"),
  contextCalibration:join(root,"detect","models","context_small_calibration.json"),
  hmm:join(root,"temporal","models","hmm.json"),teamModels:join(root,"models_b4"),
  autoLayout:true,uiLang:"auto",roster:null,eventHistoryLimit:200,specialHud:false,
  onFeedFrame:(feed,t)=>{
    if(t>=nextHint && hasBacking(feed.data,feed.width,feed.height)){
      hint=true;nextHint=t+.35;
    }
  },
  log:()=>{}
});
let prev=-1, prevMap=false;
const origin=performance.now();
for await(const {state:s,events} of pipeline.run()){
  const inMap = s.signals?.map_open === true;
  if(inMap !== prevMap || hint || events.length || s.t-prev>=0.45 || prev<0){
    send({t:s.t,hint,inMap,age: file?0:(performance.now()-origin)*.001-s.t, fps:s.effective_fps, drops:s.capture_dropped_frames,
      events:events.filter(e=>["session_start","session_end","kill","assist","wipeout"].includes(e.type)).map(e=>({
        k:e.type,t:e.t,b:"battle_id" in e ? e.battle_id:0,side:"side" in e ? e.side:undefined
      }))});
    hint=false;prev=s.t;prevMap=inMap;
  }
}
send({done:true});
Deno.exit(0);
