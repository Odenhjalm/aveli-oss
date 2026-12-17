import { GpuForegroundCutout } from './gpu_foreground_cutout.js';
const WIDTH = 1280, HEIGHT = 720, PIXELS = WIDTH * HEIGHT, WORDS = PIXELS / 4;

export function stabilityTiming(previous, current, hasHistory) {
  const dt = current - previous;
  return { history: hasHistory && Number.isFinite(dt) && dt > 0 && dt <= 250,
    limit: Number.isFinite(dt) && dt > 0 ? Math.floor(Math.min(1, dt * .006) * 255 + .5) : 0 };
}

export const STABILITY_SHADER = `
struct Parameters { history:u32, seed:u32, limit:u32, padding:u32 }
@group(0) @binding(0) var currentRgb:texture_2d<f32>;
@group(0) @binding(1) var previousRgb:texture_2d<f32>;
@group(0) @binding(2) var<storage,read> logits:array<f32>;
@group(0) @binding(3) var<storage,read> seedAlpha:array<u32>;
@group(0) @binding(4) var<storage,read> previousAlpha:array<u32>;
@group(0) @binding(5) var<storage,read_write> outputAlpha:array<u32>;
struct Observation { fault:atomic<u32>, previous:atomic<u32>, lost:atomic<u32>, movingLost:atomic<u32> }
@group(0) @binding(6) var<storage,read_write> invalid:Observation;
var<workgroup> groupCounts:array<vec3<u32>,64>;
@group(0) @binding(7) var<uniform> parameters:Parameters;
@group(0) @binding(8) var<storage,read> strongAlpha:array<u32>;
@group(0) @binding(9) var<storage,read> rfSeedAlpha:array<u32>;
fn byteAt(word:u32,offset:u32)->u32 { return (word >> (offset*8u)) & 255u; }
fn targetAt(index:u32)->u32 {
  if(parameters.seed!=0u) {
    let value=byteAt(seedAlpha[index/4u],index%4u);
    if(parameters.seed==2u) { if(value>1u) {atomicOr(&invalid.fault,1u);return 0u;} return value*255u; }
    return value;
  }
  let value=logits[index];
  if((bitcast<u32>(value)&0x7f800000u)==0x7f800000u) { atomicOr(&invalid.fault,1u); return 0u; }
  let probability=1.0/(1.0+exp(-clamp(value,-80.0,80.0)));
  let z=clamp((probability-0.30)/0.40,0.0,1.0);
  return u32(floor(z*z*(3.0-2.0*z)*255.0+0.5));
}
@compute @workgroup_size(64)
fn main(@builtin(global_invocation_id) id:vec3<u32>,@builtin(local_invocation_id) local:vec3<u32>) {
  let word=id.x;
  var packed=0u; var packedRaw=0u; var counts=vec3<u32>(0u);
  for(var channel=0u;channel<4u;channel++) {
    let index=word*4u+channel;
    var alphaValue=targetAt(index);
    let rawPositive=alphaValue>=128u;
    packedRaw=packedRaw|(select(0u,255u,rawPositive)<<(channel*8u));
    var strong=0u;
    if((parameters.padding&1u)!=0u) {
      strong=byteAt(strongAlpha[word],channel);
      if(strong>1u) {atomicOr(&invalid.fault,1u);strong=0u;}
    }
    var rf=0u;
    if((parameters.padding&2u)!=0u) {
      rf=byteAt(rfSeedAlpha[word],channel);
      if(rf>1u || (rf==1u && alphaValue!=255u)) {atomicOr(&invalid.fault,1u);rf=0u;}
    }
    if(parameters.history!=0u) {
      let position=vec2<i32>(i32(index%${WIDTH}u),i32(index/${WIDTH}u));
      var change=0u;
      for(var dy=-4;dy<=4;dy+=4) { for(var dx=-4;dx<=4;dx+=4) {
        let p=clamp(position+vec2<i32>(dx,dy),vec2<i32>(0),vec2<i32>(${WIDTH-1},${HEIGHT-1}));
        let current=vec3<i32>(round(textureLoad(currentRgb,p,0).rgb*255.0));
        let previous=vec3<i32>(round(textureLoad(previousRgb,p,0).rgb*255.0));
        let delta=abs(current-previous);
        change=max(change,u32(max(delta.x,max(delta.y,delta.z))));
      }}
      let previousPositive=byteAt(previousAlpha[word+${WORDS}u],channel)>=128u;
      if(previousPositive) {
        counts.x+=1u;
        if(!rawPositive) { counts.y+=1u; if(change>5u) { counts.z+=1u; } }
      }
      if(change<=5u) {
        let previous=i32(byteAt(previousAlpha[word],channel));
        if(!((strong==1u || rf==1u) && i32(alphaValue)>previous)) {
          alphaValue=u32(clamp(i32(alphaValue),max(0,previous-i32(parameters.limit)),min(255,previous+i32(parameters.limit))));
        }
      }
    }
    packed=packed|(alphaValue<<(channel*8u));
  }
  outputAlpha[word]=packed;
  outputAlpha[word+${WORDS}u]=packedRaw;
  groupCounts[local.x]=counts;
  workgroupBarrier();
  for(var stride=32u;stride>0u;stride=stride/2u) {
    if(local.x<stride) {groupCounts[local.x]+=groupCounts[local.x+stride];}
    workgroupBarrier();
  }
  if(local.x==0u) {
    atomicAdd(&invalid.previous,groupCounts[0].x);
    atomicAdd(&invalid.lost,groupCounts[0].y);
    atomicAdd(&invalid.movingLost,groupCounts[0].z);
  }
}`;

export class MaskStabilizer {
  constructor(ort) {
    this.ort=ort; this.resources=[]; this.state='starting';
    this.initializing=this.closing=this.active=null; this.clearHistory();
  }
  static async create(ort) {
    const filter=new MaskStabilizer(ort);
    try { await filter.initialize(); return filter; }
    catch(error) { await filter.destroy(); throw error; }
  }
  clearHistory() { this.pendingAcceptance=null; this.hasHistory=false; this.generation=null; this.sequence=0; this.sourceTimeMs=NaN; this.slot=0; }
  reset() { if(this.active) throw Error('automatic_mask_stability_busy'); this.clearHistory(); }
  assertOpen() { if(this.state==='closed') throw Error('automatic_mask_stability_closed'); }
  initialize() { return this.initializing ??= this.initializeGpu(); }
  async initializeGpu() {
    this.device=await this.ort.env.webgpu.device; this.assertOpen();
    const own=value=>{this.resources.push(value);return value;};
    const buffer=(size,usage)=>own(this.device.createBuffer({size,usage}));
    this.rgb=[0,1].map(()=>own(this.device.createTexture({size:[WIDTH,HEIGHT],format:'rgba8unorm',
      usage:GPUTextureUsage.COPY_DST|GPUTextureUsage.TEXTURE_BINDING|GPUTextureUsage.RENDER_ATTACHMENT})));
    this.alpha=[0,1].map(()=>buffer(PIXELS*2,GPUBufferUsage.STORAGE|GPUBufferUsage.COPY_SRC));
    this.seedBuffer=buffer(PIXELS,GPUBufferUsage.STORAGE|GPUBufferUsage.COPY_DST);
    this.rfSeedBuffer=buffer(PIXELS,GPUBufferUsage.STORAGE|GPUBufferUsage.COPY_DST);
    this.dummyLogits=buffer(4,GPUBufferUsage.STORAGE);
    this.invalid=buffer(16,GPUBufferUsage.STORAGE|GPUBufferUsage.COPY_DST|GPUBufferUsage.COPY_SRC);
    this.parameters=buffer(16,GPUBufferUsage.UNIFORM|GPUBufferUsage.COPY_DST);
    this.staging=buffer(16,GPUBufferUsage.COPY_DST|GPUBufferUsage.MAP_READ);
    const module=this.device.createShaderModule({code:STABILITY_SHADER});
    this.pipeline=await this.device.createComputePipelineAsync({layout:'auto',compute:{module,entryPoint:'main'}});
    this.assertOpen();this.cutout=await GpuForegroundCutout.create(this.device);
    this.assertOpen(); this.state='ready';
  }
  frame(bitmap, identity) {
    if(this.state!=='ready') return Promise.reject(Error('automatic_mask_stability_closed'));
    if(this.active||this.pendingAcceptance) return Promise.reject(Error('automatic_mask_stability_busy'));
    const pending=this.process(bitmap,identity);
    const tracked=pending.finally(()=>{if(this.active===tracked)this.active=null;});
    this.active=tracked; return tracked;
  }
  async process(bitmap,{logits,boolTensor,strongTensor,seedAlpha,rfSeedAlpha,seed=false,frameSequence,generation,sourceTimeMs,deferCommit=false,bankValidation}) {
    let scopeOpen=false,mapped=false;
    try {
      if(bankValidation!==undefined && (!bankValidation?.entry||typeof bankValidation.bank?.encodeCheck!=='function'))throw Error('automatic_mask_stability_bank');
      if(typeof deferCommit!=='boolean')throw Error('automatic_mask_stability_identity');
      if(bitmap.width!==WIDTH||bitmap.height!==HEIGHT||!Number.isSafeInteger(frameSequence)||frameSequence<1||
        !Number.isSafeInteger(generation)||generation<0||typeof seed!=='boolean'||typeof sourceTimeMs!=='number') {
        throw Error('automatic_mask_stability_identity');
      }
      if(this.generation===generation&&frameSequence<=this.sequence) throw Error('automatic_mask_stability_identity');
      const hasStrong=strongTensor!==undefined;
      if(hasStrong && (strongTensor?.type!=='bool'||strongTensor.dims?.join(',')!=='1,1,720,1280'||strongTensor.location!=='gpu-buffer'||
        !Number.isSafeInteger(strongTensor.gpuBuffer?.size)||strongTensor.gpuBuffer.size<PIXELS))throw Error('automatic_mask_stability_strong');
      const gpuBool=boolTensor!==undefined;
      if(gpuBool) {
        if(seed||boolTensor?.type!=='bool'||boolTensor.dims?.join(',')!=='1,1,720,1280'||boolTensor.location!=='gpu-buffer'||
          !Number.isSafeInteger(boolTensor.gpuBuffer?.size)||boolTensor.gpuBuffer.size<PIXELS)throw Error('automatic_mask_stability_bool');
      } else if(seed) {
        if(!(seedAlpha instanceof Uint8Array)||seedAlpha.length!==PIXELS) throw Error('automatic_mask_stability_seed');
        for(let i=0;i<PIXELS;i++)if(seedAlpha[i]!==0&&seedAlpha[i]!==255)throw Error('automatic_mask_stability_seed');
      } else if(logits?.type!=='float32'||logits.dims?.join(',')!=='1,1,720,1280'||logits.location!=='gpu-buffer') {
        throw Error('automatic_mask_stability_logits');
      }
      const hasRfSeed=rfSeedAlpha!==undefined;
      if(hasRfSeed) {
        if(!seed||gpuBool||hasStrong||!(rfSeedAlpha instanceof Uint8Array)||rfSeedAlpha.length!==PIXELS) throw Error('automatic_mask_stability_rf_seed');
        for(let i=0;i<PIXELS;i++) if(rfSeedAlpha[i]>1||(rfSeedAlpha[i]===1&&seedAlpha[i]!==255)) throw Error('automatic_mask_stability_rf_seed');
      }
      const inputBuffer=(seed||gpuBool)?this.dummyLogits:logits.gpuBuffer;
      if(!seed&&!gpuBool&&(!Number.isSafeInteger(inputBuffer?.size)||inputBuffer.size<PIXELS*4)) {
        throw Error('automatic_mask_stability_logits');
      }
      const began=performance.now();
      const {history,limit}=stabilityTiming(this.sourceTimeMs,sourceTimeMs,this.hasHistory&&this.generation===generation);
      const current=this.slot,previous=1-current;
      this.device.pushErrorScope('validation');scopeOpen=true;
      if(seed)this.device.queue.writeBuffer(this.seedBuffer,0,seedAlpha);
      if(hasRfSeed)this.device.queue.writeBuffer(this.rfSeedBuffer,0,rfSeedAlpha);
      this.device.queue.writeBuffer(this.parameters,0,new Uint32Array([Number(history),gpuBool?2:Number(seed),limit,Number(hasStrong)|(Number(hasRfSeed)<<1)]));
      this.device.queue.writeBuffer(this.invalid,0,new Uint32Array(4));
      this.device.queue.copyExternalImageToTexture({source:bitmap},{texture:this.rgb[current]},[WIDTH,HEIGHT]);
      const group=this.device.createBindGroup({layout:this.pipeline.getBindGroupLayout(0),entries:[
        {binding:0,resource:this.rgb[current].createView()},{binding:1,resource:this.rgb[previous].createView()},
        {binding:2,resource:{buffer:inputBuffer}},
        {binding:3,resource:{buffer:gpuBool?boolTensor.gpuBuffer:this.seedBuffer}},{binding:4,resource:{buffer:this.alpha[previous]}},
        {binding:5,resource:{buffer:this.alpha[current]}},{binding:6,resource:{buffer:this.invalid}},
        {binding:7,resource:{buffer:this.parameters}},{binding:8,resource:{buffer:hasStrong?strongTensor.gpuBuffer:this.seedBuffer}},
        {binding:9,resource:{buffer:this.rfSeedBuffer}}]});
      const encoder=this.device.createCommandEncoder(),pass=encoder.beginComputePass();
      pass.setPipeline(this.pipeline);pass.setBindGroup(0,group);pass.dispatchWorkgroups(Math.ceil(WORDS/64));pass.end();
      if(bankValidation)bankValidation.bank.encodeCheck(encoder,this.invalid,bankValidation.entry);
      this.cutout.encode(encoder,this.rgb[current],this.alpha[current]);
      encoder.copyBufferToBuffer(this.invalid,0,this.staging,0,16);
      this.device.queue.submit([encoder.finish()]);
      const validation=this.device.popErrorScope();scopeOpen=false;
      const completed=await Promise.allSettled([
        Promise.resolve().then(()=>this.staging.mapAsync(GPUMapMode.READ)),validation]);
      mapped=completed[0].status==='fulfilled';
      const failed=completed.find(value=>value.status==='rejected');if(failed)throw failed.reason;
      if(completed[1].value)throw Error('automatic_mask_stability_validation');
      const bytes=this.staging.getMappedRange();
      const measured=new Uint32Array(bytes,0,4);
      const invalid=measured[0];
      const previousPositivePixels=measured[1],lostPixels=measured[2],movingLostPixels=measured[3];
      if(previousPositivePixels>PIXELS||lostPixels>previousPositivePixels||movingLostPixels>lostPixels||
        (!history&&(previousPositivePixels!==0||lostPixels!==0||movingLostPixels!==0)))throw Error('automatic_mask_stability_statistics');
      const rawForegroundLoss=Object.freeze({history,generation,frameSequence,sourceTimeMs,
        previousPositivePixels,lostPixels,movingLostPixels});
      if((invalid&~2)!==0||(!bankValidation&&(invalid&2)!==0))throw Error('automatic_mask_stability_nonfinite');
      const memoryFinite=(invalid&2)===0;
      if(!memoryFinite&&!deferCommit)throw Error('gpu_bank_non_finite');
      this.assertOpen();
      const foreground=this.cutout.snapshot();
      this.pendingAcceptance={generation,frameSequence,sourceTimeMs,slot:previous};
      if(!deferCommit)this.acceptFrame({generation,frameSequence});
      return {foreground,generation,frameSequence,rawForegroundLoss,memoryFinite,memoryValidatedEntry:bankValidation?.entry,historyApplied:history,byteLimit:limit,milliseconds:performance.now()-began};
    } catch(error) {this.clearHistory();throw error;}
    finally {
      if(scopeOpen)await this.device.popErrorScope().catch(()=>{});
      if(mapped)this.staging.unmap();
    }
  }
  acceptFrame({generation,frameSequence}) {
    this.assertOpen(); const pending=this.pendingAcceptance;
    if(!pending||pending.generation!==generation||pending.frameSequence!==frameSequence) {
      throw Error('automatic_mask_stability_accept_identity');
    }
    this.hasHistory=true;this.generation=pending.generation;this.sequence=pending.frameSequence;
    this.sourceTimeMs=pending.sourceTimeMs;this.slot=pending.slot;this.pendingAcceptance=null;
  }
  discardFrame({generation,frameSequence}) {
    const pending=this.pendingAcceptance;
    if(!pending||pending.generation!==generation||pending.frameSequence!==frameSequence) {
      throw Error('automatic_mask_stability_discard_identity');
    }
    this.pendingAcceptance=null;
  }
  destroy() {
    if(this.closing)return this.closing;
    this.state='closed';
    this.closing=(async()=>{
      await this.initializing?.catch(()=>{});await this.active?.catch(()=>{});
      try{await this.device?.queue.onSubmittedWorkDone();}catch(_){}
      this.cutout?.destroy();this.cutout=null;
      for(const resource of this.resources)try{resource.destroy();}catch(_){}
      this.resources=[];this.rgb=this.alpha=null;this.seedBuffer=this.rfSeedBuffer=this.dummyLogits=this.invalid=this.parameters=this.staging=this.pipeline=null;
      this.clearHistory();this.ort=this.device=null;
    })();return this.closing;
  }
}
