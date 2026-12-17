import {GpuRfDecode as ReferenceDecoder} from './gpu_rf_decode_reference.js';
import {GpuAssociation,checkedIdentity} from './gpu_association.mjs';
import {OBJECT_CONTINUITY} from './association_policy.mjs';
const W=1280,H=720,SIZE=W*H,WORDS=SIZE/4,RAW=100*96*96,CLASSES=[1,44,47,77,84,88];
export function selectQueries(logits,{scoreThreshold=.35,objectScoreThreshold=scoreThreshold,weakBookScoreThreshold=objectScoreThreshold,weakPersonScoreThreshold=scoreThreshold}={}) {
  for(const threshold of [scoreThreshold,objectScoreThreshold,weakBookScoreThreshold,weakPersonScoreThreshold]) if(!Number.isFinite(threshold)||threshold<0||threshold>1)throw Error('score threshold');
  if(weakPersonScoreThreshold>scoreThreshold)throw Error('weak person threshold');
  if(!(logits instanceof Float32Array)||logits.length!==9100)throw Error('labels shape');
  const pairs=[];
  for(let index=0;index<logits.length;index++){
    const value=logits[index];if(!Number.isFinite(value))throw Error('labels finite');
    const e=Math.exp(value<0?value:-value),score=Math.fround(value<0?e/(1+e):1/(1+e));
    pairs.push({index,score});
  }
  pairs.sort((a,b)=>b.score-a.score||a.index-b.index);
  const selected=pairs.slice(0,100).filter(p=>{const c=p.index%91;if(!CLASSES.includes(c))return false;
    return p.score>(c===1?weakPersonScoreThreshold:c===84?weakBookScoreThreshold:objectScoreThreshold);});
  return{selected,queries:[...new Set(selected.map(p=>Math.floor(p.index/91)))]};
}
export class GpuRfDecode extends ReferenceDecoder {
  constructor(device,{maxObjects=3}={}){super(device);if(!Number.isSafeInteger(maxObjects)||maxObjects<0)throw RangeError('Invalid selection limit');this.associationOptions=Object.freeze({width:W,height:H,maxObjects});this.association=null;this.associationLease=null;this.decodedCapacity=0;this.decodedBuffer=null;this.destroyPromise=null;}
  static async create(device,options={}){const d=new GpuRfDecode(device,options);try{await d.initialize();return d;}catch(error){await d.destroy();throw error;}}
  async initialize(){await super.initialize();this.association=await GpuAssociation.create(this.device,this.associationOptions);}
  async masks(...args){if(this.associationLease)throw Error('decode lease active');return super.masks(...args);}
  async associate(tensor,labels,{currentAlphaTensor,identity,memory=null,scoreThreshold=.35,objectScoreThreshold=scoreThreshold,weakBookScoreThreshold=objectScoreThreshold,weakPersonScoreThreshold=scoreThreshold}={}){
    if(this.closed||this.active||this.associationLease)throw Error('decode unavailable');
    if(currentAlphaTensor!==undefined)throw Error('current alpha is not part of the causal port');
    if(memory!==null){
      if(!memory||!memory.buffer||!Array.isArray(memory.areas)||!Array.isArray(memory.classes)||memory.areas.length===0||memory.areas.length>OBJECT_CONTINUITY.maxPlanes||memory.areas.length!==memory.classes.length)throw Error('object memory shape');
      for(const a of memory.areas)if(!Number.isSafeInteger(a)||a<=0||a>SIZE)throw Error('object memory area');
    }
    const id=checkedIdentity(identity),pending=this.runAssociation(tensor,labels,id,{scoreThreshold,objectScoreThreshold,weakBookScoreThreshold,weakPersonScoreThreshold},memory);this.active=pending;
    try{return await pending;}finally{if(this.active===pending)this.active=null;}
  }
  async runAssociation(tensor,labels,identity,thresholds,memory=null){
    if(tensor?.type!=='float32'||tensor.location!=='gpu-buffer'||tensor.dims?.join(',')!=='1,100,96,96'||
       !Number.isSafeInteger(tensor.gpuBuffer?.size)||tensor.gpuBuffer.size<RAW*4||!(tensor.gpuBuffer.usage&GPUBufferUsage.STORAGE))throw Error('mask shape');
    const {selected,queries}=selectQueries(labels,thresholds),count=Math.max(1,queries.length);
    if(count>this.decodedCapacity){await this.device.queue.onSubmittedWorkDone();if(this.closed)throw Error('decode closed');this.decodedBuffer?.destroy();this.decodedBuffer=null;this.decodedCapacity=0;
      this.decodedBuffer=this.device.createBuffer({size:count*SIZE,usage:GPUBufferUsage.STORAGE|GPUBufferUsage.COPY_SRC});this.decodedCapacity=count;}
    let scope=false,inner=null,validation=null;
    try{
      this.device.pushErrorScope('validation');scope=true;
      this.device.queue.writeBuffer(this.queries,0,new Uint32Array(queries.length?queries:[0]));this.device.queue.writeBuffer(this.invalid,0,new Uint32Array([0]));
      const command=this.device.createCommandEncoder(),pass=command.beginComputePass();
      const scan=this.device.createBindGroup({layout:this.scan.getBindGroupLayout(0),entries:[{binding:0,resource:{buffer:tensor.gpuBuffer}},{binding:5,resource:{buffer:this.invalid}}]});
      pass.setPipeline(this.scan);pass.setBindGroup(0,scan);pass.dispatchWorkgroups(Math.ceil(RAW/256));pass.end();
      if(queries.length){const group=this.device.createBindGroup({layout:this.decode.getBindGroupLayout(0),entries:[
        {binding:0,resource:{buffer:tensor.gpuBuffer}},{binding:1,resource:{buffer:this.queries}},{binding:2,resource:{buffer:this.xs}},
        {binding:3,resource:{buffer:this.ys}},{binding:4,resource:{buffer:this.decodedBuffer}}]});
        const decode=command.beginComputePass();decode.setPipeline(this.decode);decode.setBindGroup(0,group);decode.dispatchWorkgroups(Math.ceil(WORDS/64),queries.length);decode.end();}
      this.device.queue.submit([command.finish()]);validation=this.device.popErrorScope();scope=false;
      const detections=selected.map(({index,score})=>{const classId=index%91;return {queryIndex:Math.floor(index/91),classId,score,width:W,height:H,weak:classId===1&&score<=thresholds.scoreThreshold};});
      const results=await Promise.allSettled([this.association.analyze({detections,queryIndices:queries,maskBuffer:this.decodedBuffer,maskIdentity:identity,
        priorInvalidBuffer:this.invalid,identity,memoryBuffer:memory?memory.buffer:null,memoryAreas:memory?memory.areas:[],memoryClasses:memory?memory.classes:[]}),validation]);
      if(results[0].status==='fulfilled')inner=results[0].value;
      const failure=results.find(x=>x.status==='rejected');if(failure)throw failure.reason;if(results[1].value)throw Error('decode GPU validation');if(this.closed)throw Error('decode closed');
      const state={closed:false,closing:null,inner};
      const close=()=>{if(state.closing)return state.closing;state.closed=true;state.closing=(async()=>{await inner.close();if(this.associationLease===state)this.associationLease=null;})();return state.closing;};
      this.associationLease=state;
      return Object.freeze({identity:inner.identity,statistics:inner.statistics,selected:inner.selected,weakPeople:inner.weakPeople,proposals:selected,queries,
        union:async(chosen,options)=>{if(state.closed||this.closed)throw Error('decode lease closed');const result=await inner.union(chosen,options);if(state.closed||this.closed)throw Error('decode lease closed');return result;},
        hold:async options=>{if(state.closed||this.closed)throw Error('decode lease closed');const result=await inner.hold(options);if(state.closed||this.closed)throw Error('decode lease closed');return result;},close});
    }catch(error){await inner?.close();throw error;}
    finally{if(scope)await this.device.popErrorScope().catch(()=>{});}
  }
  destroy(){if(this.destroyPromise)return this.destroyPromise;this.closed=true;this.destroyPromise=(async()=>{
    await this.active?.catch(()=>{});if(this.associationLease){const s=this.associationLease;s.closed=true;await s.inner.close();await s.closing?.catch(()=>{});this.associationLease=null;}
    await this.association?.destroy();this.association=null;await this.device.queue.onSubmittedWorkDone().catch(()=>{});
    this.decodedBuffer?.destroy();this.decodedBuffer=null;this.decodedCapacity=0;await super.destroy();
  })();return this.destroyPromise;}
}
