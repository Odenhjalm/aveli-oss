import {checkedOptions, metadata, selectFromStatistics, OBJECT_CONTINUITY} from './association_policy.mjs';
import {checkedIdentity, coverageEligible, rankCausal} from './prior_rf.mjs';
export {checkedIdentity};
const same=(a,b)=>a.generation===b.generation&&a.frameSequence===b.frameSequence&&a.sourceTimeMs===b.sourceTimeMs;
function bufferShape(buffer,bytes,usage) {
  if (!buffer || !Number.isSafeInteger(buffer.size) || buffer.size < bytes || (buffer.usage&usage)!==usage) throw Error('Invalid borrowed GPU buffer');
}

export function shaderSources(options={}) {
  const {width:w,height:h,proximityRadius:radius}=checkedOptions(options),size=w*h,r=Math.min(radius,Math.max(w,h));
  if(size%4)throw Error('Four packed pixels required');
  const words=size/4,header=`const W:u32=${w}u; const H:u32=${h}u; const WORDS:u32=${words}u;
struct Params { queries:u32, pairs:u32, selected:u32, memories:u32 }
fn byteAt(word:u32,c:u32)->u32{return (word>>(c*8u))&255u;}
fn population(word:u32)->u32{return countOneBits(word);}
`;
  return {
    person:header+`
@group(0) @binding(0) var<storage,read> masks:array<u32>;
@group(0) @binding(1) var<storage,read> people:array<u32>;
@group(0) @binding(2) var<storage,read_write> person:array<u32>;
@group(0) @binding(3) var<storage,read_write> stats:array<atomic<u32>>;
@group(0) @binding(4) var<storage,read> current:array<u32>;
@group(0) @binding(5) var<uniform> p:Params;
@compute @workgroup_size(64) fn main(@builtin(global_invocation_id) id:vec3<u32>){
  if(id.x>=WORDS){return;} var value=0u; var invalid=current[id.x]&0xfefefefeu;
  for(var q=0u;q<p.queries;q++){let v=masks[q*WORDS+id.x];invalid|=v&0xfefefefeu;if(people[q]!=0u){value|=v;}}
  if(invalid!=0u){atomicOr(&stats[7u*p.queries+p.pairs],1u);}person[id.x]=value;
}`,
    dilation:header+`
@group(0) @binding(0) var<storage,read> source:array<u32>;
@group(0) @binding(1) var<storage,read_write> output:array<u32>;
fn sample(x:u32,y:u32)->u32{let i=y*W+x;return byteAt(source[i/4u],i%4u);}
fn dilate(index:u32,vertical:bool)->u32{
 let x=index%W;let y=index/W;var value=0u;
 for(var offset=-${r};offset<=${r};offset++){
  let xx=i32(x)+select(offset,0,vertical);let yy=i32(y)+select(0,offset,vertical);
  if(xx>=0&&xx<i32(W)&&yy>=0&&yy<i32(H)){value|=sample(u32(xx),u32(yy));}
 }return value;
}
@compute @workgroup_size(64) fn horizontal(@builtin(global_invocation_id) id:vec3<u32>){
 if(id.x>=WORDS){return;}var value=0u;for(var c=0u;c<4u;c++){value|=dilate(id.x*4u+c,false)<<(c*8u);}output[id.x]=value;
}
@compute @workgroup_size(64) fn vertical(@builtin(global_invocation_id) id:vec3<u32>){
 if(id.x>=WORDS){return;}var value=0u;for(var c=0u;c<4u;c++){value|=dilate(id.x*4u+c,true)<<(c*8u);}output[id.x]=value;
}`,
    statistics:header+`
@group(0) @binding(0) var<storage,read> masks:array<u32>;
@group(0) @binding(1) var<storage,read> current:array<u32>;
@group(0) @binding(2) var<storage,read> near:array<u32>;
@group(0) @binding(3) var<storage,read> pairs:array<vec2<u32>>;
@group(0) @binding(4) var<storage,read_write> stats:array<atomic<u32>>;
@group(0) @binding(5) var<uniform> p:Params;
@group(0) @binding(6) var<storage,read> person:array<u32>;
@group(0) @binding(7) var<storage,read> memory:array<u32>;
var<workgroup> personOverlap:array<u32,64>;var<workgroup> mem0:array<u32,64>;var<workgroup> mem1:array<u32,64>;var<workgroup> mem2:array<u32,64>;
var<workgroup> area:array<u32,64>;var<workgroup> added:array<u32,64>;var<workgroup> contact:array<u32,64>;
@compute @workgroup_size(64) fn counts(@builtin(local_invocation_index) local:u32,@builtin(workgroup_id) group:vec3<u32>){
 var a=0u;var n=0u;var c=0u;var o=0u;var k0=0u;var k1=0u;var k2=0u;
 for(var j=0u;j<4u;j++){let i=group.x*256u+local+j*64u;if(i<WORDS){let m=masks[group.y*WORDS+i];a+=population(m);n+=population(m&~current[i]);c+=population(m&near[i]);o+=population(m&person[i]);
  if(p.memories>0u){k0+=population(m&memory[i]);}if(p.memories>1u){k1+=population(m&memory[WORDS+i]);}if(p.memories>2u){k2+=population(m&memory[2u*WORDS+i]);}}}
 area[local]=a;added[local]=n;contact[local]=c;personOverlap[local]=o;mem0[local]=k0;mem1[local]=k1;mem2[local]=k2;workgroupBarrier();
 for(var stride=32u;stride>0u;stride/=2u){if(local<stride){area[local]+=area[local+stride];added[local]+=added[local+stride];contact[local]+=contact[local+stride];personOverlap[local]+=personOverlap[local+stride];mem0[local]+=mem0[local+stride];mem1[local]+=mem1[local+stride];mem2[local]+=mem2[local+stride];}workgroupBarrier();}
 if(local==0u){atomicAdd(&stats[group.y],area[0]);atomicAdd(&stats[p.queries+group.y],added[0]);atomicAdd(&stats[2u*p.queries+group.y],contact[0]);atomicAdd(&stats[3u*p.queries+group.y],personOverlap[0]);atomicAdd(&stats[4u*p.queries+group.y],mem0[0]);atomicAdd(&stats[5u*p.queries+group.y],mem1[0]);atomicAdd(&stats[6u*p.queries+group.y],mem2[0]);}
}
@compute @workgroup_size(64) fn intersections(@builtin(local_invocation_index) local:u32,@builtin(workgroup_id) group:vec3<u32>){
 var a=0u;let pair=pairs[group.y];for(var j=0u;j<4u;j++){let i=group.x*256u+local+j*64u;if(i<WORDS){a+=population(masks[pair.x*WORDS+i]&masks[pair.y*WORDS+i]);}}
 area[local]=a;workgroupBarrier();for(var stride=32u;stride>0u;stride/=2u){if(local<stride){area[local]+=area[local+stride];}workgroupBarrier();}
 if(local==0u){atomicAdd(&stats[7u*p.queries+group.y],area[0]);}
}
@compute @workgroup_size(64) fn personArea(@builtin(local_invocation_index) local:u32,@builtin(workgroup_id) group:vec3<u32>){
 var a=0u;for(var j=0u;j<4u;j++){let i=group.x*256u+local+j*64u;if(i<WORDS){a+=population(person[i]);}}
 area[local]=a;workgroupBarrier();for(var stride=32u;stride>0u;stride/=2u){if(local<stride){area[local]+=area[local+stride];}workgroupBarrier();}
 if(local==0u){atomicAdd(&stats[7u*p.queries+p.pairs+1u],area[0]);}
}`,
    causal:header+`
struct Causal { selected:u32, eligible:u32, chosen:u32, mode:u32 }
@group(0) @binding(0) var<storage,read> masks:array<u32>;
@group(0) @binding(1) var<storage,read> chosenSlots:array<u32>;
@group(0) @binding(2) var<storage,read> eligibleSlots:array<u32>;
@group(0) @binding(3) var<storage,read> prior:array<u32>;
@group(0) @binding(4) var<storage,read_write> base:array<u32>;
@group(0) @binding(5) var<storage,read_write> cstats:array<atomic<u32>>;
@group(0) @binding(6) var<uniform> c:Causal;
@group(0) @binding(7) var<storage,read> person:array<u32>;
@group(0) @binding(8) var<storage,read_write> output:array<u32>;
var<workgroup> first:array<u32,64>;var<workgroup> second:array<u32,64>;var<workgroup> third:array<u32,64>;
@compute @workgroup_size(64) fn baseUnion(@builtin(global_invocation_id) id:vec3<u32>){
 if(id.x>=WORDS){return;}var value=0u;for(var i=0u;i<c.selected;i++){value|=masks[chosenSlots[i]*WORDS+id.x];}base[id.x]=value;
}
@compute @workgroup_size(64) fn causalCounts(@builtin(local_invocation_index) local:u32,@builtin(workgroup_id) group:vec3<u32>){
 var a=0u;var b=0u;var d=0u;let k=group.y;
 for(var j=0u;j<4u;j++){let i=group.x*256u+local+j*64u;if(i<WORDS){let bw=base[i];let pw=prior[i];
  if(k==0u){a+=population(bw);b+=population(bw&pw);d+=population(person[i]);}
  else{let m=masks[eligibleSlots[k-1u]*WORDS+i]&~bw;a+=population(m);b+=population(m&pw);}}}
 first[local]=a;second[local]=b;third[local]=d;workgroupBarrier();
 for(var stride=32u;stride>0u;stride/=2u){if(local<stride){first[local]+=first[local+stride];second[local]+=second[local+stride];third[local]+=third[local+stride];}workgroupBarrier();}
 if(local==0u){if(k==0u){atomicAdd(&cstats[0],first[0]);atomicAdd(&cstats[1],second[0]);atomicAdd(&cstats[2],third[0]);}
  else{atomicAdd(&cstats[1u+2u*k],first[0]);atomicAdd(&cstats[2u+2u*k],second[0]);}}
}
@compute @workgroup_size(64) fn outputUnion(@builtin(global_invocation_id) id:vec3<u32>){
 if(id.x>=WORDS){return;}var value=base[id.x];if(c.mode!=0u){value|=masks[c.chosen*WORDS+id.x];}output[id.x]=value;
}`,
  };
}

export class GpuAssociation {
  constructor(device,options={}) {this.device=device;this.options=checkedOptions(options);this.size=this.options.width*this.options.height;if(this.size%4)throw Error('Invalid packed image shape');this.closed=false;this.epoch=0;this.active=null;this.lease=null;this.last=null;this.zeroPlane=null;}
  static async create(device,options={}) {const value=new GpuAssociation(device,options);try{await value.initialize();return value;}catch(error){await value.destroy();throw error;}}
  async initialize() {
    const source=shaderSources(this.options),make=async(key,entry='main')=>{
      const module=this.device.createShaderModule({code:source[key]});
      return this.device.createComputePipelineAsync({layout:'auto',compute:{module,entryPoint:entry}});
    };
    this.person=await make('person');this.horizontal=await make('dilation','horizontal');this.vertical=await make('dilation','vertical');
    this.counts=await make('statistics','counts');this.intersections=await make('statistics','intersections');this.personAreaPipeline=await make('statistics','personArea');
    this.baseUnion=await make('causal','baseUnion');this.causalCounts=await make('causal','causalCounts');this.outputUnion=await make('causal','outputUnion');
    this.zeroPlane=this.device.createBuffer({size:this.size,usage:GPUBufferUsage.STORAGE|GPUBufferUsage.COPY_DST});
    this.device.queue.writeBuffer(this.zeroPlane,0,new Uint8Array(this.size));
  }
  _available() {if(this.closed||this.active||this.lease)throw Error('Association is busy or closed');}
  _valid(epoch) {if(this.closed||epoch!==this.epoch)throw Error('Frame generation cancelled');}
  _track(job) {this.active=job;return job.finally(()=>{if(this.active===job)this.active=null;});}
  _newBuffer(owned,size,usage,data) {const b=this.device.createBuffer({size:Math.max(4,size),usage});owned.push(b);if(data)this.device.queue.writeBuffer(b,0,data);return b;}
  _pass(command,pipeline,entries,x,y=1) {const group=this.device.createBindGroup({layout:pipeline.getBindGroupLayout(0),entries:entries.map(([binding,buffer])=>({binding,resource:{buffer}}))});const pass=command.beginComputePass();pass.setPipeline(pipeline);pass.setBindGroup(0,group);pass.dispatchWorkgroups(x,y);pass.end();}
  async _read(command,staging,epoch,scope) {
    let mapped=false,popped=false;
    try {
      this.device.queue.submit([command.finish()]);const validation=this.device.popErrorScope();popped=true;
      const results=await Promise.allSettled([Promise.resolve().then(()=>staging.mapAsync(GPUMapMode.READ)),validation]);mapped=results[0].status==='fulfilled';
      const failed=results.find(x=>x.status==='rejected');if(failed)throw failed.reason;if(results[1].value)throw Error('GPU validation failed');
      this._valid(epoch);return staging.getMappedRange().slice(0);
    } finally {scope.popped=true;if(!popped)await this.device.popErrorScope().catch(()=>{});if(mapped)staging.unmap();}
  }
  async analyze({detections,queryIndices,maskBuffer,maskIdentity,priorInvalidBuffer,identity,memoryBuffer=null,memoryAreas=[],memoryClasses=[]}) {
    this._available();const id=checkedIdentity(identity);
    if(!Array.isArray(memoryAreas)||!Array.isArray(memoryClasses)||memoryAreas.length!==memoryClasses.length||memoryAreas.length>OBJECT_CONTINUITY.maxPlanes)throw Error('Invalid memory shape');
    for(const a of memoryAreas)if(!Number.isSafeInteger(a)||a<=0||a>this.size)throw Error('Invalid memory area');
    for(const c of memoryClasses)if(!OBJECT_CONTINUITY.classIds.includes(c))throw Error('Invalid memory class');
    if(memoryBuffer!==null)bufferShape(memoryBuffer,Math.max(1,memoryAreas.length)*this.size,GPUBufferUsage.STORAGE);
    else if(memoryAreas.length)throw Error('Memory area has no plane');
    if(this.last&&(id.generation<this.last.generation||(id.generation===this.last.generation&&(id.frameSequence<=this.last.frameSequence||id.sourceTimeMs<=this.last.sourceTimeMs))))throw Error('Stale or duplicate frame');
    const meta=metadata(detections.map(({mask,...d})=>d),this.options);
    if(!same(checkedIdentity(maskIdentity),id))throw Error('GPU mask belongs to another frame');
    if(!Array.isArray(queryIndices)||queryIndices.length!==meta.queries.length||queryIndices.some((q,i)=>q!==meta.queries[i]))throw Error('Unexpected query order');
    bufferShape(maskBuffer,Math.max(4,meta.queries.length*this.size),GPUBufferUsage.STORAGE);
    if(priorInvalidBuffer)bufferShape(priorInvalidBuffer,4,GPUBufferUsage.COPY_SRC);
    const epoch=this.epoch;this.last=id;
    const memory=memoryAreas.length?{buffer:memoryBuffer,areas:[...memoryAreas],classes:[...memoryClasses]}:null;
    return this._track(this._analyze(meta,maskBuffer,priorInvalidBuffer,id,epoch,memory));
  }
  async _analyze(meta,maskBuffer,priorInvalidBuffer,identity,epoch,memory=null) {
    const owned=[],q=meta.queries.length,p=meta.pairs.length,M=memory?memory.areas.length:0,faultIndex=7*q+p,statsBytes=(faultIndex+2)*4,scope={popped:false};let success=false,pushed=false;
    const make=(n,usage,data)=>this._newBuffer(owned,n,usage,data),S=GPUBufferUsage.STORAGE,C=GPUBufferUsage.COPY_DST;
    try {
      const current=this.zeroPlane;
      const flags=make(Math.max(1,q)*4,S|C,new Uint32Array(q?meta.queries.map((_,i)=>meta.people.has(i)?1:0):[0]));
      const person=make(this.size,S),horizontal=make(this.size,S),near=make(this.size,S);
      const stats=make(statsBytes,S|C|GPUBufferUsage.COPY_SRC),staging=make(statsBytes,GPUBufferUsage.MAP_READ|C);
      const pairs=make(Math.max(1,p)*8,S|C,new Uint32Array(p?meta.pairs.flat():[0,0]));
      const params=make(16,GPUBufferUsage.UNIFORM|C,new Uint32Array([q,p,0,M]));
      this.device.pushErrorScope('validation');pushed=true;const command=this.device.createCommandEncoder();command.clearBuffer(stats);
      if(priorInvalidBuffer)command.copyBufferToBuffer(priorInvalidBuffer,0,stats,faultIndex*4,4);
      const groups=Math.ceil(this.size/4/64),reduceGroups=Math.ceil(this.size/4/256);
      this._pass(command,this.person,[[0,maskBuffer],[1,flags],[2,person],[3,stats],[4,current],[5,params]],groups);
      this._pass(command,this.horizontal,[[0,person],[1,horizontal]],groups);
      this._pass(command,this.vertical,[[0,horizontal],[1,near]],groups);
      if(q)this._pass(command,this.counts,[[0,maskBuffer],[1,current],[2,near],[4,stats],[5,params],[6,person],[7,memory?memory.buffer:this.zeroPlane]],reduceGroups,q);
      if(p)this._pass(command,this.intersections,[[0,maskBuffer],[3,pairs],[4,stats],[5,params]],reduceGroups,p);
      this._pass(command,this.personAreaPipeline,[[4,stats],[5,params],[6,person]],reduceGroups);
      command.copyBufferToBuffer(stats,0,staging,0,statsBytes);
      const bytes=await this._read(command,staging,epoch,scope),values=new Uint32Array(bytes);
      if(values[faultIndex])throw Error('Invalid mask value or previous GPU error');
      const personArea=values[faultIndex+1];if(personArea>this.size)throw Error('Person area exceeds frame bounds');
      const slice=(k)=>Object.freeze(Array.from(values.slice(k*q,(k+1)*q)));
      const statistics=Object.freeze({area:slice(0),added:slice(1),contact:slice(2),personOverlap:slice(3),intersections:Object.freeze(Array.from(values.slice(7*q,7*q+p))),personArea,
        ...(M?{memoryOverlap:Object.freeze(Array.from({length:M},(_,k)=>slice(4+k))),memoryAreas:Object.freeze([...memory.areas]),memoryClasses:Object.freeze([...memory.classes])}:{})});
      for(const slot of meta.people)if(statistics.area[slot]>personArea)throw Error('Person union is smaller than one of its parts');
      if(M)for(let k=0;k<M;k++)for(let i=0;i<q;i++)if(statistics.memoryOverlap[k][i]>statistics.area[i]||statistics.memoryOverlap[k][i]>memory.areas[k])throw Error('Memory overlap exceeds set size');
      const selected=Object.freeze(selectFromStatistics(meta,statistics).map(d=>Object.freeze(d)));
      const weakPeople=Object.freeze(meta.weakPeople.map(w=>Object.freeze({slot:w.slot,queryIndex:w.queryIndex,score:w.score,area:statistics.area[w.slot],personOverlap:statistics.personOverlap[w.slot],contact:statistics.contact[w.slot]})));
      const state={meta,statistics,selected,weakPeople,identity,epoch,owned,maskBuffer,person,closed:false};
      const lease=Object.freeze({identity,statistics,selected,weakPeople,queries:Object.freeze([...meta.queries]),
        union:(chosen,options)=>this._unionLease(state,chosen,options),
        hold:options=>this._holdLease(state,options),
        close:()=>this._closeLease(state),
      });state.publicLease=lease;this.lease=state;success=true;return lease;
    } finally {if(pushed&&!scope.popped)await this.device.popErrorScope().catch(()=>{});if(!success){await this.device.queue.onSubmittedWorkDone().catch(()=>{});for(const b of owned)b.destroy();}}
  }
  async _unionLease(state,chosen,{identity,prior=null,priorReason='FIRST_VALID_FRAME',pending=null}={}) {
    this._valid(state.epoch);if(state.closed||this.lease!==state||this.active)throw Error('Mask lease unavailable');
    if(!same(checkedIdentity(identity),state.identity))throw Error('Frame mismatch during union');
    if(!Array.isArray(chosen)||chosen.length!==state.selected.length||chosen.some((d,i)=>d!==state.selected[i]))throw Error('Instance selection changed');
    if(prior!==null){
      bufferShape(prior.buffer,this.size,GPUBufferUsage.STORAGE);
      if(!Number.isSafeInteger(prior.area)||prior.area<0||prior.area>this.size)throw Error('Invalid prior area');
      const pid=checkedIdentity(prior.identity);
      if(pid.generation!==state.identity.generation||pid.frameSequence>=state.identity.frameSequence||pid.sourceTimeMs>=state.identity.sourceTimeMs)throw Error('Prior mask violates causality');
    }
    if(pending!==null)bufferShape(pending,this.size,GPUBufferUsage.COPY_DST);
    if(typeof priorReason!=='string')throw Error('Invalid reason');
    return this._track(this._union(state,chosen,prior,priorReason,pending));
  }
  async _holdLease(state,{identity,prior,pending=null}={}) {
    this._valid(state.epoch);if(state.closed||this.lease!==state||this.active)throw Error('Mask lease unavailable');
    if(!same(checkedIdentity(identity),state.identity))throw Error('Frame mismatch during hold');
    if(state.selected.length!==0)throw Error('Hold requires an empty strong selection');
    if(!prior)throw Error('Hold requires a prior mask');
    bufferShape(prior.buffer,this.size,GPUBufferUsage.STORAGE);
    if(!Number.isSafeInteger(prior.area)||prior.area<=0||prior.area>this.size)throw Error('Invalid prior area');
    const pid=checkedIdentity(prior.identity);
    if(pid.generation!==state.identity.generation||pid.frameSequence>=state.identity.frameSequence||pid.sourceTimeMs>=state.identity.sourceTimeMs)throw Error('Prior mask violates causality');
    if(pending!==null)bufferShape(pending,this.size,GPUBufferUsage.COPY_DST);
    return this._track(this._hold(state,prior,pending));
  }
  async _hold(state,prior,pending) {
    const owned=[],scope={popped:false};let pushed=false;
    try {
      const staging=this._newBuffer(owned,this.size,GPUBufferUsage.MAP_READ|GPUBufferUsage.COPY_DST);
      this.device.pushErrorScope('validation');pushed=true;const command=this.device.createCommandEncoder();
      if(pending)command.copyBufferToBuffer(prior.buffer,0,pending,0,this.size);
      command.copyBufferToBuffer(prior.buffer,0,staging,0,this.size);
      const data=await this._read(command,staging,state.epoch,scope);if(state.closed)throw Error('Mask lease closed during hold');
      const plane=new Uint8Array(data,0,this.size).slice();let area=0;for(let i=0;i<this.size;i++){const v=plane[i];if(v>1)throw Error('Held mask contains invalid values');area+=v;}
      if(area!==prior.area)throw Error('Held mask differs from the P area');
      return {identity:state.identity,rfSupport:plane,baseArea:0,outputArea:area,priorArea:prior.area,personArea:0,basePrior:0,
        correction:null,reason:'HELD_PRIOR',baseline:null,candidates:[],eligibleCount:0,held:true,objectSupports:[]};
    } finally {if(pushed&&!scope.popped)await this.device.popErrorScope().catch(()=>{});await this.device.queue.onSubmittedWorkDone().catch(()=>{});for(const b of owned)b.destroy();}
  }
  async _union(state,chosen,prior,priorReason,pending) {
    const owned=[],scope={popped:false};let pushed=false;
    const make=(n,u,d)=>this._newBuffer(owned,n,u,d),S=GPUBufferUsage.STORAGE,C=GPUBufferUsage.COPY_DST;
    const groups=Math.ceil(this.size/4/64),reduceGroups=Math.ceil(this.size/4/256);
    try {
      const slots=[...new Set(chosen.map(x=>x.slot))],personArea=state.statistics.personArea,priorArea=prior?prior.area:0;
      const objects=chosen.filter(x=>x.role==='object');
      const measurable=!!(prior&&priorArea>0&&personArea>0);
      const eligible=measurable?state.weakPeople.filter(w=>coverageEligible(w.personOverlap,personArea)):[];
      const E=eligible.length,cstatsBytes=Math.max(16,(3+2*E)*4);
      const chosenSlots=make(Math.max(1,slots.length)*4,S|C,new Uint32Array(slots.length?slots:[0]));
      const eligibleSlots=make(Math.max(1,E)*4,S|C,new Uint32Array(E?eligible.map(w=>w.slot):[0]));
      const params=make(16,GPUBufferUsage.UNIFORM|C,new Uint32Array([slots.length,E,0,0]));
      const base=make(this.size,S|GPUBufferUsage.COPY_SRC),cstats=make(cstatsBytes,S|C|GPUBufferUsage.COPY_SRC);
      const objectBytes=objects.length*this.size;
      const staging=make(this.size+cstatsBytes+objectBytes,GPUBufferUsage.MAP_READ|C);
      this.device.pushErrorScope('validation');pushed=true;let command=this.device.createCommandEncoder();command.clearBuffer(cstats);
      this._pass(command,this.baseUnion,[[0,state.maskBuffer],[1,chosenSlots],[4,base],[6,params]],groups);
      this._pass(command,this.causalCounts,[[0,state.maskBuffer],[2,eligibleSlots],[3,prior?prior.buffer:this.zeroPlane],[4,base],[5,cstats],[7,state.person]],reduceGroups,1+E);
      objects.forEach((object,j)=>{
        const slotBuffer=make(4,S|C,new Uint32Array([object.slot]));
        const objectParams=make(16,GPUBufferUsage.UNIFORM|C,new Uint32Array([1,0,0,0]));
        const plane=make(this.size,S|GPUBufferUsage.COPY_SRC);
        this._pass(command,this.baseUnion,[[0,state.maskBuffer],[1,slotBuffer],[4,plane],[6,objectParams]],groups);
        command.copyBufferToBuffer(plane,0,staging,this.size+cstatsBytes+j*this.size,this.size);
      });
      if(pending)command.copyBufferToBuffer(base,0,pending,0,this.size);
      command.copyBufferToBuffer(base,0,staging,0,this.size);command.copyBufferToBuffer(cstats,0,staging,this.size,cstatsBytes);
      const data=await this._read(command,staging,state.epoch,scope);if(state.closed)throw Error('Mask lease closed during union');
      let plane=new Uint8Array(data,0,this.size).slice();const counts=new Uint32Array(data,this.size,3+2*E);
      const objectSupports=objects.map((object,j)=>({slot:object.slot,queryIndex:object.queryIndex,classId:object.classId,score:object.score,area:object.area,association:object.association,
        memoryIndex:Number.isSafeInteger(object.memoryIndex)?object.memoryIndex:null,plane:new Uint8Array(data,this.size+cstatsBytes+j*this.size,this.size).slice()}));
      const baseArea=counts[0],basePrior=counts[1];
      if(baseArea>this.size||basePrior>baseArea||basePrior>priorArea||counts[2]!==personArea)throw Error('Causal statistics mismatch');
      const candidates=eligible.map((w,j)=>({slot:w.slot,queryIndex:w.queryIndex,score:w.score,area:w.area,personOverlap:w.personOverlap,extra:counts[3+2*j],extraPrior:counts[4+2*j]}));
      for(const c of candidates)if(c.extra>c.area||c.extraPrior>c.extra||c.extraPrior>priorArea)throw Error('Causal candidate statistics mismatch');
      const decision=prior?rankCausal({baseArea,basePrior,priorArea,strongArea:personArea,candidates}):{chosen:null,reason:priorReason,ranked:[],baseline:null};
      let outputArea=baseArea,correction=null,chosenSlot=null;
      if(decision.chosen){
        const c=decision.chosen;chosenSlot=c.slot;outputArea=baseArea+c.extra;
        correction={slot:c.slot,queryIndex:c.queryIndex,score:c.score,area:c.area,personOverlap:c.personOverlap,addedPixels:c.extra,addedPriorPixels:c.extraPrior,intersection:c.intersection,union:c.union,iou:c.intersection/c.union};
      }
      if(chosenSlot!==null){
        const chosenParams=make(16,GPUBufferUsage.UNIFORM|C,new Uint32Array([slots.length,E,chosenSlot,1]));
        const output=make(this.size,S|GPUBufferUsage.COPY_SRC),staging2=make(this.size,GPUBufferUsage.MAP_READ|C),scope2={popped:false};
        this.device.pushErrorScope('validation');command=this.device.createCommandEncoder();
        this._pass(command,this.outputUnion,[[0,state.maskBuffer],[4,base],[6,chosenParams],[8,output]],groups);
        if(pending)command.copyBufferToBuffer(output,0,pending,0,this.size);
        command.copyBufferToBuffer(output,0,staging2,0,this.size);
        let data2;try{data2=await this._read(command,staging2,state.epoch,scope2);}finally{if(!scope2.popped)await this.device.popErrorScope().catch(()=>{});}
        if(state.closed)throw Error('Mask lease closed during union');
        plane=new Uint8Array(data2,0,this.size).slice();
      }
      return {identity:state.identity,rfSupport:plane,objectSupports,baseArea,outputArea,priorArea,personArea,basePrior,
        correction,reason:decision.reason,baseline:decision.baseline?{...decision.baseline,iou:decision.baseline.union?decision.baseline.intersection/decision.baseline.union:null}:null,
        candidates:decision.ranked.map(c=>({slot:c.slot,queryIndex:c.queryIndex,score:c.score,area:c.area,personOverlap:c.personOverlap,addedPixels:c.extra,addedPriorPixels:c.extraPrior,intersection:c.intersection,union:c.union,iou:c.intersection/c.union})),
        eligibleCount:E};
    } finally {if(pushed&&!scope.popped)await this.device.popErrorScope().catch(()=>{});await this.device.queue.onSubmittedWorkDone().catch(()=>{});for(const b of owned)b.destroy();}
  }
  _closeLease(state) {if(state.closePromise)return state.closePromise;state.closed=true;state.closePromise=(async()=>{await this.active?.catch(()=>{});await this.device.queue.onSubmittedWorkDone().catch(()=>{});for(const b of state.owned)b.destroy();state.owned=[];if(this.lease===state)this.lease=null;})();return state.closePromise;}
  async invalidate() {this.epoch++;await this.active?.catch(()=>{});if(this.lease)await this._closeLease(this.lease);}
  async destroy() {this.closed=true;await this.invalidate();await this.device.queue.onSubmittedWorkDone().catch(()=>{});try{this.zeroPlane?.destroy();}catch(_){}this.zeroPlane=null;}
}
