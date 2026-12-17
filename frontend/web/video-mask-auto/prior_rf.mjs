import {OBJECT_CONTINUITY} from './association_policy.mjs';
export {OBJECT_CONTINUITY};
const WIDTH=1280,HEIGHT=720,PIXELS=WIDTH*HEIGHT;
export const CAUSAL_FOREGROUND=Object.freeze({scoreAbove:.05,scoreAtMost:.30,
  coverageNumerator:95,coverageDenominator:100,gainNumerator:1,gainDenominator:10,maxGapMs:250});
export const PERSON_HOLD=Object.freeze({maxHoldMs:250});

export function checkedIdentity(value) {
  if (!value || !Number.isSafeInteger(value.generation) || value.generation < 0 ||
      !Number.isSafeInteger(value.frameSequence) || value.frameSequence < 1 ||
      !Number.isFinite(value.sourceTimeMs) || value.sourceTimeMs < 0) throw Error('Invalid frame identity');
  return Object.freeze({generation:value.generation,frameSequence:value.frameSequence,sourceTimeMs:value.sourceTimeMs});
}
const same=(a,b)=>a.generation===b.generation&&a.frameSequence===b.frameSequence&&a.sourceTimeMs===b.sourceTimeMs;
const count=v=>{if(!Number.isSafeInteger(v)||v<0||v>PIXELS)throw RangeError('Invalid pixel count');return BigInt(v);};

export function coverageEligible(personOverlap,strongArea) {
  const o=count(personOverlap),s=count(strongArea);
  return s>0n&&BigInt(CAUSAL_FOREGROUND.coverageDenominator)*o>=BigInt(CAUSAL_FOREGROUND.coverageNumerator)*s;
}
export function enoughGain(ci,cu,bi,bu) {
  const [CI,CU,BI,BU]=[ci,cu,bi,bu].map(count);
  return CU>0n&&BU>0n&&BigInt(CAUSAL_FOREGROUND.gainDenominator)*(CI*BU-BI*CU)>=BigInt(CAUSAL_FOREGROUND.gainNumerator)*CU*BU;
}
export function compareFractions(a,b,c,d) {
  const v=count(a)*count(d)-count(c)*count(b);return v>0n?1:v<0n?-1:0;
}

export function rankCausal({baseArea,basePrior,priorArea,strongArea,candidates}) {
  for(const v of [baseArea,basePrior,priorArea,strongArea])count(v);
  if(basePrior>baseArea||basePrior>priorArea)throw RangeError('Intersection exceeds set size');
  const baseline={intersection:basePrior,union:baseArea+priorArea-basePrior};
  if(!Array.isArray(candidates))throw RangeError('Invalid candidates');
  if(strongArea===0||priorArea===0)return {chosen:null,reason:'EMPTY_STRONG_OR_PREVIOUS',ranked:[],baseline};
  const ranked=candidates.map(c=>{
    if(!Number.isSafeInteger(c.queryIndex)||!Number.isFinite(c.score)||!(c.score>CAUSAL_FOREGROUND.scoreAbove)||!(c.score<=CAUSAL_FOREGROUND.scoreAtMost))throw RangeError('Invalid weak candidate');
    if(!coverageEligible(c.personOverlap,strongArea))throw RangeError('Candidate has insufficient coverage');
    count(c.extra);count(c.extraPrior);if(c.extraPrior>c.extra)throw RangeError('Intersection exceeds the added area');
    const intersection=basePrior+c.extraPrior,union=baseArea+c.extra+priorArea-intersection;
    return {...c,intersection,union};
  });
  ranked.sort((x,y)=>compareFractions(y.intersection,y.union,x.intersection,x.union)||(y.score-x.score)||(x.queryIndex-y.queryIndex));
  if(!ranked.length)return {chosen:null,reason:'NO_IOU_GAIN_AT_LEAST_POINT10',ranked,baseline};
  const best=ranked[0];
  if(enoughGain(best.intersection,best.union,baseline.intersection,baseline.union))return {chosen:best,reason:'SELECTED_CURRENT_QUERY',ranked,baseline};
  return {chosen:null,reason:'NO_IOU_GAIN_AT_LEAST_POINT10',ranked,baseline};
}

export class ObjectMemory {
  constructor(){this.entries=[];}
  get size(){return this.entries.length;}
  eligible(identity){
    const id=checkedIdentity(identity),planes=[],reasons=[];
    for(let index=0;index<this.entries.length;index++){
      const e=this.entries[index];
      if(id.generation!==e.identity.generation){reasons.push('NEW_GENERATION');continue;}
      if(id.sourceTimeMs<=e.identity.sourceTimeMs)throw Error('object_memory_non_monotonic');
      if(id.sourceTimeMs-e.identity.sourceTimeMs>OBJECT_CONTINUITY.maxGapMs){reasons.push('MEMORY_GAP_OVER_250_MS');continue;}
      if(id.sourceTimeMs-e.chainStartMs>OBJECT_CONTINUITY.maxChainMs){reasons.push('MEMORY_CHAIN_EXPIRED');continue;}
      planes.push({index,plane:e.plane,area:e.area,classId:e.classId,chainStartMs:e.chainStartMs});
    }
    return {planes,reason:planes.length?null:(reasons[0]??'NO_MEMORY')};
  }
  remember(identity,objects,{verify=false}={}){
    const id=checkedIdentity(identity);
    if(!Array.isArray(objects))throw Error('object_memory_objects');
    for(const e of this.entries)if(id.generation<e.identity.generation||(id.generation===e.identity.generation&&id.sourceTimeMs<=e.identity.sourceTimeMs))throw Error('object_memory_non_monotonic');
    const next=[...this.entries],updated=new Set();let remembered=0;
    for(const o of objects){
      if(!(o.plane instanceof Uint8Array)||o.plane.length!==PIXELS)throw Error('object_memory_plane');
      if(!Number.isSafeInteger(o.area)||o.area<0||o.area>PIXELS)throw Error('object_memory_area');
      const area=o.area;
      if(verify){let counted=0;for(let i=0;i<PIXELS;i++){const v=o.plane[i];if(v>1)throw Error('object_memory_values');counted+=v;}if(counted!==area)throw Error('object_memory_area');}
      if(area===0)throw Error('object_memory_empty');
      if(!Number.isSafeInteger(o.classId)||!OBJECT_CONTINUITY.classIds.includes(o.classId))throw Error('object_memory_class');
      let target=null,strong=true;
      if(Number.isSafeInteger(o.continuedFrom)&&o.continuedFrom>=0&&o.continuedFrom<next.length&&!updated.has(o.continuedFrom)){target=o.continuedFrom;strong=false;}
      else{
        let bestOverlap=0;
        for(const [key,overlap] of Object.entries(o.overlaps??{})){
          const index=Number(key);if(!Number.isSafeInteger(index)||index<0||index>=next.length||updated.has(index))continue;
          if(!Number.isSafeInteger(overlap)||overlap<0)throw Error('object_memory_overlap');
          if(overlap>=OBJECT_CONTINUITY.minPixels&&(2*overlap>=area||2*overlap>=next[index].area)&&overlap>bestOverlap){target=index;bestOverlap=overlap;}
        }
      }
      if(area<OBJECT_CONTINUITY.minMemoryPixels)continue;
      const chainStartMs=(!strong&&target!==null)?next[target].chainStartMs:id.sourceTimeMs;
      const entry=Object.freeze({identity:id,plane:o.plane,area,classId:o.classId,chainStartMs});
      if(target!==null){next[target]=entry;updated.add(target);remembered++;continue;}
      if(next.length<OBJECT_CONTINUITY.maxPlanes){next.push(entry);updated.add(next.length-1);remembered++;continue;}
      let victim=-1,oldest=Infinity;
      for(let i=0;i<next.length;i++){if(updated.has(i))continue;if(next[i].identity.sourceTimeMs<oldest){oldest=next[i].identity.sourceTimeMs;victim=i;}}
      if(victim<0)continue;
      next[victim]=entry;updated.add(victim);remembered++;
    }
    this.entries=next.filter(e=>e.identity.generation===id.generation&&id.sourceTimeMs-e.identity.sourceTimeMs<=OBJECT_CONTINUITY.maxGapMs&&id.sourceTimeMs-e.chainStartMs<=OBJECT_CONTINUITY.maxChainMs);
    return remembered;
  }
  clear(){this.entries=[];}
}

export class PriorRf {
  constructor(device){this.device=device;this.planes=[];this._accepted=null;this._pending=null;this.closed=false;this.destroyPromise=null;this.clearedReason='FIRST_VALID_FRAME';}
  static async create(device){const value=new PriorRf(device);try{value.initialize();return value;}catch(error){await value.destroy();throw error;}}
  initialize(){
    for(let i=0;i<2;i++)this.planes.push(this.device.createBuffer({size:PIXELS,usage:GPUBufferUsage.STORAGE|GPUBufferUsage.COPY_DST|GPUBufferUsage.COPY_SRC}));
  }
  assertOpen(){if(this.closed)throw Error('prior_rf_closed');}
  get accepted(){return this._accepted;}
  get pending(){return this._pending;}
  get byteLength(){return PIXELS;}
  eligible(identity){
    this.assertOpen();const id=checkedIdentity(identity),p=this._accepted;
    if(!p)return {prior:null,reason:this.clearedReason};
    if(id.generation>p.identity.generation)return {prior:null,reason:'NEW_GENERATION'};
    if(id.generation<p.identity.generation||id.frameSequence<=p.identity.frameSequence||id.sourceTimeMs<=p.identity.sourceTimeMs)throw Error('prior_rf_non_monotonic');
    if(id.sourceTimeMs-p.identity.sourceTimeMs>CAUSAL_FOREGROUND.maxGapMs)return {prior:null,reason:'GAP_OVER_250_MS'};
    return {prior:p,reason:null};
  }
  pendingTarget(identity){
    this.assertOpen();const id=checkedIdentity(identity);
    if(this._pending)throw Error('prior_rf_pending_busy');
    const buffer=this.planes.find(b=>b!==this._accepted?.buffer);
    this._pending={identity:id,buffer,area:null};return buffer;
  }
  stage(identity,area){
    this.assertOpen();const id=checkedIdentity(identity);
    if(!this._pending||!same(this._pending.identity,id))throw Error('prior_rf_stage_identity');
    if(!Number.isSafeInteger(area)||area<0||area>PIXELS)throw Error('prior_rf_stage_area');
    this._pending.area=area;
  }
  commit(identity,{held=false}={}){
    this.assertOpen();const id=checkedIdentity(identity);
    if(!this._pending||!same(this._pending.identity,id)||this._pending.area===null)throw Error('prior_rf_commit_identity');
    if(held&&!this._accepted)throw Error('prior_rf_hold_without_prior');
    const freshSourceTimeMs=held?this._accepted.freshSourceTimeMs:id.sourceTimeMs;
    this._accepted=Object.freeze({identity:id,buffer:this._pending.buffer,area:this._pending.area,byteLength:PIXELS,freshSourceTimeMs,held});this._pending=null;
  }
  holdEligible(identity){
    const e=this.eligible(identity);if(!e.prior)return e;
    const id=checkedIdentity(identity);
    if(id.sourceTimeMs-e.prior.freshSourceTimeMs>PERSON_HOLD.maxHoldMs)return {prior:null,reason:'HOLD_EXPIRED'};
    if(e.prior.area===0)return {prior:null,reason:'HOLD_EMPTY_PRIOR'};
    return {prior:e.prior,reason:null};
  }
  discard(){this._pending=null;}
  clear(reason='reset'){
    this._pending=null;this._accepted=null;
    this.clearedReason={rejection:'RESTART_AFTER_REJECTION',failure:'RESTART_AFTER_REJECTION',generation:'NEW_GENERATION',reset:'RESET'}[reason]??'RESET';
  }
  destroy(){
    if(this.destroyPromise)return this.destroyPromise;this.closed=true;
    this.destroyPromise=(async()=>{this._pending=null;this._accepted=null;await this.device.queue.onSubmittedWorkDone().catch(()=>{});
      for(const b of this.planes)try{b.destroy();}catch(_){}this.planes=[];})();
    return this.destroyPromise;
  }
}
