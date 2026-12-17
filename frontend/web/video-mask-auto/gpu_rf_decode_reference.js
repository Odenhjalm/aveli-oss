const WIDTH=1280,HEIGHT=720,PIXELS=WIDTH*HEIGHT,WORDS=PIXELS/4,MASKS=100*96*96;
export function selectQueries(logits,{scoreThreshold=.35,objectScoreThreshold=scoreThreshold,weakBookScoreThreshold=objectScoreThreshold}={}) {
  for(const threshold of [scoreThreshold,objectScoreThreshold,weakBookScoreThreshold]) if(!Number.isFinite(threshold)||threshold<0||threshold>1)throw Error('score threshold');
  if(!(logits instanceof Float32Array)||logits.length!==9100)throw Error('labels shape');
  const pairs=[];
  for(let index=0;index<logits.length;index++){
    const value=logits[index];if(!Number.isFinite(value))throw Error('labels finite');
    const e=Math.exp(value<0?value:-value),score=Math.fround(value<0?e/(1+e):1/(1+e));
    pairs.push({index,score});
  }
  pairs.sort((a,b)=>b.score-a.score||a.index-b.index);
  const selected=pairs.slice(0,100).filter(p=>p.score>(p.index%91===1?scoreThreshold:p.index%91===84?weakBookScoreThreshold:objectScoreThreshold)&&[1,44,47,77,84,88].includes(p.index%91));
  return{selected,queries:[...new Set(selected.map(p=>Math.floor(p.index/91)))]};
}
const SHADER=`
struct Axis { lo:u32, hi:u32, weight:f32, padding:f32 }
@group(0) @binding(0) var<storage,read> masks:array<f32>;
@group(0) @binding(1) var<storage,read> queries:array<u32>;
@group(0) @binding(2) var<storage,read> xs:array<Axis>;
@group(0) @binding(3) var<storage,read> ys:array<Axis>;
@group(0) @binding(4) var<storage,read_write> outputMasks:array<u32>;
@group(0) @binding(5) var<storage,read_write> invalid:atomic<u32>;
@compute @workgroup_size(256)
fn finiteScan(@builtin(global_invocation_id) id:vec3<u32>) {
  if(id.x<${MASKS}u&&(bitcast<u32>(masks[id.x])&0x7f800000u)==0x7f800000u){atomicOr(&invalid,1u);}
}
@compute @workgroup_size(64)
fn decode(@builtin(global_invocation_id) id:vec3<u32>) {
  let word=id.x;if(word>=${WORDS}u){return;}
  let base=queries[id.y]*9216u;var packed=0u;
  for(var channel=0u;channel<4u;channel++){
    let index=word*4u+channel;let x=xs[index%${WIDTH}u];let y=ys[index/${WIDTH}u];
    let top=masks[base+y.lo*96u+x.lo]*(1.0-x.weight)+masks[base+y.lo*96u+x.hi]*x.weight;
    let bottom=masks[base+y.hi*96u+x.lo]*(1.0-x.weight)+masks[base+y.hi*96u+x.hi]*x.weight;
    let value=top*(1.0-y.weight)+bottom*y.weight;
    packed=packed|(select(0u,1u,value>0.0)<<(channel*8u));
  }
  outputMasks[id.y*${WORDS}u+word]=packed;
}`;
export class GpuRfDecode {
  constructor(device){this.device=device;this.resources=[];this.capacity=0;this.active=null;this.closed=false;}
  buffer(size,usage){const b=this.device.createBuffer({size,usage});this.resources.push(b);return b;}
  static async create(device){const value=new GpuRfDecode(device);try{await value.initialize();return value;}catch(error){await value.destroy();throw error;}}
  async initialize(){
    const axis=size=>{const data=new ArrayBuffer(size*16),u=new Uint32Array(data),f=new Float32Array(data),scale=Math.fround(96/size);
      for(let i=0;i<size;i++){const p=Math.max(0,Math.fround(Math.fround((i+.5)*scale)-.5)),lo=Math.floor(p);u[i*4]=lo;u[i*4+1]=Math.min(lo+1,95);f[i*4+2]=p-lo;}
      const b=this.buffer(data.byteLength,GPUBufferUsage.STORAGE|GPUBufferUsage.COPY_DST);this.device.queue.writeBuffer(b,0,data);return b;};
    this.xs=axis(WIDTH);this.ys=axis(HEIGHT);this.queries=this.buffer(400,GPUBufferUsage.STORAGE|GPUBufferUsage.COPY_DST);
    this.invalid=this.buffer(4,GPUBufferUsage.STORAGE|GPUBufferUsage.COPY_DST|GPUBufferUsage.COPY_SRC);
    const module=this.device.createShaderModule({code:SHADER});
    this.scan=await this.device.createComputePipelineAsync({layout:'auto',compute:{module,entryPoint:'finiteScan'}});
    this.decode=await this.device.createComputePipelineAsync({layout:'auto',compute:{module,entryPoint:'decode'}});
  }
  async masks(tensor,labels,{currentAlphaTensor,scoreThreshold=.35,objectScoreThreshold=scoreThreshold,weakBookScoreThreshold=objectScoreThreshold}={}){
    if(this.closed||this.active)throw Error('decode unavailable');
    const pending=this.run(tensor,labels,currentAlphaTensor,{scoreThreshold,objectScoreThreshold,weakBookScoreThreshold});this.active=pending;
    try{return await pending;}finally{this.active=null;}
  }
  async run(tensor,labels,currentAlphaTensor,thresholds){
    if(tensor.type!=='float32'||tensor.dims.join(',')!=='1,100,96,96'||tensor.gpuBuffer.size<MASKS*4)throw Error('mask shape');
    const hasCurrent=currentAlphaTensor!==undefined;
    if(hasCurrent && (currentAlphaTensor?.type!=='bool'||currentAlphaTensor.location!=='gpu-buffer'||
      currentAlphaTensor.dims?.join(',')!=='1,1,720,1280'||!Number.isSafeInteger(currentAlphaTensor.gpuBuffer?.size)||
      currentAlphaTensor.gpuBuffer.size<PIXELS||!(currentAlphaTensor.gpuBuffer.usage&GPUBufferUsage.COPY_SRC)))throw Error('current alpha shape');
    const start=performance.now(),{selected,queries}=selectQueries(labels,thresholds),count=Math.max(1,queries.length),bytes=count*PIXELS;
    if(count>this.capacity){await this.device.queue.onSubmittedWorkDone();this.output?.destroy();this.staging?.destroy();
      this.output=this.device.createBuffer({size:bytes,usage:GPUBufferUsage.STORAGE|GPUBufferUsage.COPY_SRC});
      this.staging=this.device.createBuffer({size:bytes+PIXELS+4,usage:GPUBufferUsage.MAP_READ|GPUBufferUsage.COPY_DST});this.capacity=count;}
    const faultOffset=bytes+(hasCurrent?PIXELS:0);
    this.device.pushErrorScope('validation');let scope=true,mapped=false;
    try{
      this.device.queue.writeBuffer(this.queries,0,new Uint32Array(queries.length?queries:[0]));this.device.queue.writeBuffer(this.invalid,0,new Uint32Array([0]));
      const scanGroup=this.device.createBindGroup({layout:this.scan.getBindGroupLayout(0),entries:[{binding:0,resource:{buffer:tensor.gpuBuffer}},{binding:5,resource:{buffer:this.invalid}}]});
      const command=this.device.createCommandEncoder(),scan=command.beginComputePass();scan.setPipeline(this.scan);scan.setBindGroup(0,scanGroup);scan.dispatchWorkgroups(Math.ceil(MASKS/256));scan.end();
      if(queries.length){const group=this.device.createBindGroup({layout:this.decode.getBindGroupLayout(0),entries:[
        {binding:0,resource:{buffer:tensor.gpuBuffer}},{binding:1,resource:{buffer:this.queries}},{binding:2,resource:{buffer:this.xs}},
        {binding:3,resource:{buffer:this.ys}},{binding:4,resource:{buffer:this.output}}]});
        const pass=command.beginComputePass();pass.setPipeline(this.decode);pass.setBindGroup(0,group);pass.dispatchWorkgroups(Math.ceil(WORDS/64),queries.length);pass.end();
        command.copyBufferToBuffer(this.output,0,this.staging,0,queries.length*PIXELS);}
      if(hasCurrent)command.copyBufferToBuffer(currentAlphaTensor.gpuBuffer,0,this.staging,bytes,PIXELS);
      command.copyBufferToBuffer(this.invalid,0,this.staging,faultOffset,4);this.device.queue.submit([command.finish()]);
      const validation=this.device.popErrorScope();scope=false;
      const results=await Promise.allSettled([Promise.resolve().then(()=>this.staging.mapAsync(GPUMapMode.READ)),validation]);mapped=results[0].status==='fulfilled';
      const failure=results.find(x=>x.status==='rejected');if(failure)throw failure.reason;if(results[1].value)throw Error('GPU validation');
      const data=this.staging.getMappedRange();if(new Uint32Array(data,faultOffset,1)[0])throw Error('mask nonfinite');
      let currentAlpha;
      if(hasCurrent){
        currentAlpha=new Uint8Array(data,bytes,PIXELS).slice();
        for(let i=0;i<PIXELS;i++)if(currentAlpha[i]!==0&&currentAlpha[i]!==1)throw Error('current alpha value');
      }
      const masks=new Map(queries.map((query,i)=>[query,new Uint8Array(data,i*PIXELS,PIXELS).slice()]));
      return{currentAlpha,detections:selected.map(({index,score})=>({queryIndex:Math.floor(index/91),classId:index%91,score,width:WIDTH,height:HEIGHT,mask:masks.get(Math.floor(index/91)).slice()})),milliseconds:performance.now()-start,uniqueQueries:queries.length};
    }finally{if(scope)await this.device.popErrorScope().catch(()=>{});if(mapped)this.staging.unmap();}
  }
  async destroy(){this.closed=true;await this.active?.catch(()=>{});await this.device.queue.onSubmittedWorkDone().catch(()=>{});
    this.output?.destroy();this.staging?.destroy();for(const value of this.resources)value.destroy();this.resources=[];}
}
