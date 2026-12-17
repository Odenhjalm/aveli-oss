import { MaskStabilizer } from './mask_stabilizer.js';
import { GpuRfDecode } from './gpu_rf_decode.js';
import { verifiedAsset } from './assets.js';
import { GpuInput } from './gpu_input.js';
import { PriorRf, PERSON_HOLD, ObjectMemory, OBJECT_CONTINUITY } from './prior_rf.mjs';
export { PERSON_HOLD, OBJECT_CONTINUITY };

const WIDTH=1280, HEIGHT=720, PIXELS=WIDTH*HEIGHT;
export const RF_POLICY=Object.freeze({scoreThreshold:.25,objectScoreThreshold:.05,
  weakBookScoreThreshold:.05,weakPersonScoreThreshold:.05,maxObjects:3});
const dispose=tensor=>{try{tensor?.dispose();}catch(_){}};
const same=(a,b)=>a?.generation===b.generation&&a.frameSequence===b.frameSequence&&a.sourceTimeMs===b.sourceTimeMs;

const sigmoid=v=>1/(1+Math.exp(-Math.max(-80,Math.min(80,v))));
const r3=v=>Number.isFinite(v)?Math.round(v*1000)/1000:null;
export function frameLog(labels,lease,union,loss,profile){
  try{
    const queries=Array.isArray(lease?.queries)?lease.queries:[],st=lease?.statistics??{};
    const stat=(key,q)=>{const s=queries.indexOf(q);return s<0||!Array.isArray(st[key])?null:st[key][s];};
    const selected=(lease?.selected??[]).map(d=>({q:d.queryIndex,c:d.classId,s:r3(d.score),a:Number.isFinite(d.area)?d.area:null,role:d.role??null,contact:Number.isFinite(d.contactPixels)?d.contactPixels:null,oc:d.association==='object-continuity'}));
    const chosen=new Set(selected.map(d=>d.q));const books=[],top=[];
    if(labels instanceof Float32Array&&labels.length===9100){
      for(let q=0;q<100;q++){
        let best=-Infinity,bc=-1;for(let c=0;c<91;c++){const v=labels[q*91+c];if(v>best){best=v;bc=c;}}
        const p=sigmoid(best);if(p>.05)top.push({q,c:bc,s:r3(p)});
        const pb=sigmoid(labels[q*91+84]);if(pb>.03)books.push({q,s:r3(pb),a:stat('area',q),overlap:stat('personOverlap',q),contact:stat('contact',q),sel:chosen.has(q)});
      }
      top.sort((x,y)=>y.s-x.s||x.q-y.q);books.sort((x,y)=>y.s-x.s||x.q-y.q);
    }
    const weak=(lease?.weakPeople??[]).map(w=>({q:w.queryIndex,s:r3(w.score),a:w.area??null,overlap:w.personOverlap??null})).sort((x,y)=>y.s-x.s||x.q-y.q).slice(0,3);
    const c=union?.correction;
    return {selected,weak,books:books.slice(0,4),top:top.slice(0,8),
      causal:{reason:union?.reason??null,held:union?.held===true,output:union?.outputArea??null,base:union?.baseArea??null,person:union?.personArea??null,prior:union?.priorArea??null,
        correction:c?{q:c.queryIndex,s:r3(c.score),added:c.addedPixels??null,iou:r3(c.iou)}:null},
      loss:loss?{history:!!loss.history,previous:loss.previousPositivePixels??null,lost:loss.lostPixels??null,moving:loss.movingLostPixels??null}:null,
      profile:Object.fromEntries(Object.entries(profile??{}).map(([k,v])=>[k,r3(v)]))};
  }catch(_){return {error:'log_failed'};}
}

export class AutomaticMaskRuntime {
  constructor(){
    this.sessions={};this.urls=[];this.closed=false;this.ready=false;this.lastAttempt=null;
    this.lastAcceptedHeld=false;this.objectMemory=new ObjectMemory();this.memoryBuffer=null;this.device=null;
    this.initializePromise=this.closePromise=this.releasePromise=this.activeFrame=null;
  }
  assertOpen(){if(this.closed)throw Error('automatic_mask_closed');}
  reset(){
    this.assertOpen();if(this.activeFrame)throw Error('automatic_mask_busy');
    this.stabilizer?.reset();this.priorRf?.clear('reset');this.objectMemory.clear();
    this.lastAcceptedHeld=false;
  }
  initialize(){
    if(this.closed)return Promise.reject(Error('automatic_mask_closed'));
    if(!this.initializePromise)this.initializePromise=this.initializeModels().catch(async error=>{
      this.closed=true;await this.releaseResources().catch(()=>{});throw error;
    });
    return this.initializePromise;
  }
  async initializeModels(){
    if(!navigator.gpu)throw Error('automatic_mask_webgpu_required');
    this.abortController=new AbortController();
    const asset=async name=>{this.assertOpen();const value=await verifiedAsset(name,{signal:this.abortController.signal});this.assertOpen();return value.data;};
    const blobUrl=(data,type)=>{this.assertOpen();const url=URL.createObjectURL(new Blob([data],{type}));this.urls.push(url);return url;};
    this.ort=await import(blobUrl(await asset('runtime'),'text/javascript'));this.assertOpen();
    this.ort.env.wasm.numThreads=1;this.ort.env.wasm.proxy=false;
    this.ort.env.wasm.wasmPaths={mjs:blobUrl(await asset('wasmLoader'),'text/javascript'),wasm:blobUrl(await asset('wasm'),'application/wasm')};
    this.ort.env.logLevel='error';
    this.sessions.detector=await this.ort.InferenceSession.create(await asset('detector'),{
      executionProviders:['webgpu'],graphOptimizationLevel:'all',logSeverityLevel:3,
      preferredOutputLocation:'gpu-buffer',
    });this.assertOpen();
    this.gpuInput=await GpuInput.create(this.ort,{sizes:[384],willReadFrequently:true});this.assertOpen();
    this.stabilizer=await MaskStabilizer.create(this.ort);this.assertOpen();
    const device=await this.ort.env.webgpu.device;this.assertOpen();
    this.rfDecoder=await GpuRfDecode.create(device,{maxObjects:RF_POLICY.maxObjects});this.assertOpen();
    this.priorRf=await PriorRf.create(device);
    this.device=device;this.memoryBuffer=device.createBuffer({size:OBJECT_CONTINUITY.maxPlanes*PIXELS,usage:GPUBufferUsage.STORAGE|GPUBufferUsage.COPY_DST});
    this.assertOpen();this.ready=true;
  }
  frame(bitmap,identity){
    if(this.closed||!this.ready)return Promise.reject(Error('automatic_mask_not_ready'));
    if(this.activeFrame)return Promise.reject(Error('automatic_mask_busy'));
    const pending=this.processFrame(bitmap,identity);
    const tracked=pending.finally(()=>{if(this.activeFrame===tracked)this.activeFrame=null;});
    this.activeFrame=tracked;return tracked;
  }
  checkedIdentity(bitmap,identity){
    const {generation,frameSequence,sourceTimeMs,captureId,preparedIdentity,preparedBitmap}=identity||{};
    if(!Number.isSafeInteger(generation)||generation<0||!Number.isSafeInteger(frameSequence)||frameSequence<1||
       !Number.isSafeInteger(captureId)||captureId<1||!Number.isFinite(sourceTimeMs)||sourceTimeMs<0)throw Error('automatic_mask_frame_identity');
    if(bitmap?.width!==WIDTH||bitmap?.height!==HEIGHT)throw Error('automatic_mask_input_shape');
    if(preparedBitmap?.width!==1024||preparedBitmap?.height!==1024||preparedIdentity?.captureId!==captureId||
       preparedIdentity.generation!==generation||preparedIdentity.sourceTimeMs!==sourceTimeMs)throw Error('automatic_mask_prepared_identity');
    const last=this.lastAttempt;
    if(last&&(generation<last.generation||(generation===last.generation&&
      (frameSequence<=last.frameSequence||sourceTimeMs<=last.sourceTimeMs||captureId<=last.captureId))))throw Error('automatic_mask_stale_identity');
    return Object.freeze({generation,frameSequence,sourceTimeMs,captureId});
  }
  async processFrame(bitmap,identity){
    let id;
    try{id=this.checkedIdentity(bitmap,identity);}catch(error){this.priorRf?.clear('rejection');this.objectMemory.clear();throw error;}
    if(this.lastAttempt&&id.generation!==this.lastAttempt.generation){this.stabilizer.reset();this.priorRf.clear('generation');this.objectMemory.clear();this.lastAcceptedHeld=false;}
    this.lastAttempt=id;
    const started=performance.now(),profile={},owned=new Set();
    let lease=null,filtered=null,accepted=false,transferred=false,committed=false,failed=false;
    const own=x=>{owned.add(x);return x;};
    try{
      const pre=performance.now();const input=own(this.gpuInput.tensor(bitmap,384));profile.detectorPreprocess=performance.now()-pre;
      const run=performance.now();const values=await this.sessions.detector.run({input});
      Object.values(values).forEach(own);profile.detectorRun=performance.now()-run;this.assertOpen();
      if(values.labels?.type!=='float32'||values.labels.dims?.join(',')!=='1,100,91'||
         values.masks?.type!=='float32'||values.masks.dims?.join(',')!=='1,100,96,96'||values.masks.location!=='gpu-buffer')throw Error('automatic_mask_detector_output');
      const read=performance.now();const labels=await values.labels.getData();profile.detectorReadback=performance.now()-read;this.assertOpen();
      if(!(labels instanceof Float32Array)||labels.length!==9100)throw Error('automatic_mask_detector_output');
      const post=performance.now();
      const memory=this.objectMemory.eligible(id);
      memory.planes.forEach((m,k)=>this.device.queue.writeBuffer(this.memoryBuffer,k*PIXELS,m.plane));
      lease=await this.rfDecoder.associate(values.masks,labels,{identity:id,
        memory:memory.planes.length?{buffer:this.memoryBuffer,areas:memory.planes.map(m=>m.area),classes:memory.planes.map(m=>m.classId)}:null,
        scoreThreshold:RF_POLICY.scoreThreshold,objectScoreThreshold:RF_POLICY.objectScoreThreshold,
        weakBookScoreThreshold:RF_POLICY.weakBookScoreThreshold,weakPersonScoreThreshold:RF_POLICY.weakPersonScoreThreshold});
      this.assertOpen();if(!same(lease.identity,id))throw Error('automatic_mask_association_identity');
      profile.detectorPostprocess=performance.now()-post;
      const selectedCount=lease.selected.length,unionStarted=performance.now();
      const {prior,reason:priorReason}=this.priorRf.eligible(id);
      const pending=this.priorRf.pendingTarget(id);
      let union=null,hold=null;
      if(selectedCount===0){hold=this.priorRf.holdEligible(id);if(hold.prior)union=await lease.hold({identity:id,prior:hold.prior,pending});}
      if(!union)union=await lease.union(lease.selected,{identity:id,prior,priorReason:priorReason??'PRIOR_AVAILABLE',pending});
      this.assertOpen();if(!same(union.identity,id))throw Error('automatic_mask_union_identity');
      if(!Array.isArray(union.objectSupports))throw Error('automatic_mask_object_support_shape');
      for(const o of union.objectSupports)if(!(o.plane instanceof Uint8Array)||o.plane.length!==PIXELS)throw Error('automatic_mask_object_support_shape');
      profile.rfGpuUnionReadback=performance.now()-unionStarted;
      if(!(union.rfSupport instanceof Uint8Array)||union.rfSupport.length!==PIXELS||!Number.isSafeInteger(union.outputArea))throw Error('automatic_mask_union_shape');
      const seedAlpha=new Uint8Array(PIXELS),scale=performance.now();let area=0;
      for(let i=0;i<PIXELS;i++){const v=union.rfSupport[i];if(v>1)throw Error('automatic_mask_union_values');area+=v;seedAlpha[i]=v*255;}
      if(area!==union.outputArea)throw Error('automatic_mask_union_area');
      if(area===0)throw Error('automatic_mask_foreground_missing');
      profile.foregroundScale=performance.now()-scale;
      this.priorRf.stage(id,area);
      const leaseSnapshot={selected:lease.selected,weakPeople:lease.weakPeople,statistics:lease.statistics,queries:lease.queries};
      await lease.close();lease=null;this.assertOpen();
      if(this.lastAcceptedHeld&&union.held!==true){this.stabilizer.reset();this.lastAcceptedHeld=false;}
      filtered=await this.stabilizer.frame(bitmap,{seed:true,seedAlpha,rfSeedAlpha:union.rfSupport,
        generation:id.generation,frameSequence:id.frameSequence,sourceTimeMs:id.sourceTimeMs,deferCommit:true});
      this.assertOpen();
      const loss=filtered.rawForegroundLoss;
      if(filtered.generation!==id.generation||filtered.frameSequence!==id.frameSequence||
         !same(loss,id)||filtered.foreground?.width!==WIDTH||filtered.foreground?.height!==HEIGHT||filtered.memoryFinite!==true)throw Error('automatic_mask_filter_output');
      profile.stability=filtered.milliseconds;
      const continued=leaseSnapshot.selected.filter(d=>d.association==='object-continuity');
      const result={foreground:filtered.foreground,...id,inferenceMs:performance.now()-started,
        trackCount:0,selectedInstanceCount:selectedCount,profile,log:frameLog(labels,leaseSnapshot,union,loss,profile),
        discovery:{mode:'current-rf-causal-foreground',executed:true,sourceTimeMs:id.sourceTimeMs,
          reason:{currentFrame:true},rawForegroundLoss:loss,
          causal:{reason:union.reason,correction:union.correction,baseArea:union.baseArea,outputArea:union.outputArea,
            priorArea:union.priorArea,personArea:union.personArea,eligibleCount:union.eligibleCount,baseline:union.baseline,
            held:union.held===true,holdReason:hold?(hold.prior?null:hold.reason):null,
            objectContinuity:{eligible:memory.planes.length,reason:memory.reason,used:continued.length,
              continued:continued.map(d=>({queryIndex:d.queryIndex,classId:d.classId,score:d.score,area:d.area,memoryIndex:d.memoryIndex})),
              planes:memory.planes.map(m=>({classId:m.classId,area:m.area}))}}}};
      this.assertOpen();this.stabilizer.acceptFrame(id);accepted=true;
      this.lastAcceptedHeld=union.held===true;
      this.priorRf.commit(id,{held:union.held===true});committed=true;
      if(union.objectSupports.length){
        const overlapFor=slot=>Object.fromEntries(memory.planes.map((m,k)=>[m.index,leaseSnapshot.statistics?.memoryOverlap?.[k]?.[slot]??0]));
        this.objectMemory.remember(id,union.objectSupports.map(o=>({plane:o.plane,area:o.area,classId:o.classId,
          continuedFrom:Number.isSafeInteger(o.memoryIndex)&&memory.planes[o.memoryIndex]?memory.planes[o.memoryIndex].index:null,overlaps:overlapFor(o.slot)})));
      }
      transferred=true;return result;
    }catch(error){failed=true;throw error;}
    finally{
      try{if(lease)await lease.close();}
      finally{
        try{
          if(filtered&&!accepted)this.stabilizer.discardFrame(id);
        }finally{
          try{if(filtered&&!transferred)filtered.foreground?.close();}
          finally{
            try{if(!committed){this.priorRf?.discard();if(failed){this.priorRf?.clear('failure');this.objectMemory.clear();}}}
            finally{for(const value of owned)dispose(value);}
          }
        }
      }
    }
  }
  releaseResources(){
    if(this.releasePromise)return this.releasePromise;
    this.releasePromise=(async()=>{
      this.ready=false;const errors=[];
      for(const name of ['rfDecoder','priorRf','stabilizer','gpuInput']){
        try{await this[name]?.destroy();}catch(error){errors.push(error);}finally{this[name]=null;}
      }
      try{this.memoryBuffer?.destroy();}catch(error){errors.push(error);}finally{this.memoryBuffer=null;this.objectMemory.clear();}
      const sessions=Object.values(this.sessions);this.sessions={};
      const released=await Promise.allSettled(sessions.map(session=>Promise.resolve().then(()=>session.release())));
      for(const value of released)if(value.status==='rejected')errors.push(value.reason);
      for(const url of this.urls)URL.revokeObjectURL(url);this.urls=[];this.ort=null;
      if(errors.length)throw errors[0];
    })();return this.releasePromise;
  }
  close(){
    if(this.closePromise)return this.closePromise;
    this.closed=true;this.ready=false;this.abortController?.abort();
    this.closePromise=(async()=>{
      await this.initializePromise?.catch(()=>{});await this.activeFrame?.catch(()=>{});await this.releaseResources();
    })();return this.closePromise;
  }
}
