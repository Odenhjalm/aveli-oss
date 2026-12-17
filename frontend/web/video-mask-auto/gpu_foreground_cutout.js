const WIDTH=1280,HEIGHT=720,PIXELS=WIDTH*HEIGHT;
const SHADER=`
@group(0) @binding(0) var rgb:texture_2d<f32>;
@group(0) @binding(1) var<storage,read> alpha:array<u32>;
@vertex fn vertex(@builtin(vertex_index) i:u32)->@builtin(position) vec4<f32>{
 let points=array<vec2<f32>,3>(vec2<f32>(-1.0,-1.0),vec2<f32>(3.0,-1.0),vec2<f32>(-1.0,3.0));
 return vec4<f32>(points[i],0.0,1.0);
}
@fragment fn fragment(@builtin(position) position:vec4<f32>)->@location(0) vec4<f32>{
 let p=vec2<u32>(position.xy);let index=p.y*${WIDTH}u+p.x;
 let a=f32((alpha[index/4u]>>((index%4u)*8u))&255u)/255.0;
 return vec4<f32>(textureLoad(rgb,vec2<i32>(p),0).rgb*a,a);
}`;
export class GpuForegroundCutout {
 constructor(device){this.device=device;this.closed=false;this.canvas=null;this.context=null;this.pipeline=null;}
 static async create(device){const value=new GpuForegroundCutout(device);try{await value.initialize();return value;}catch(error){value.destroy();throw error;}}
 async initialize(){
  this.canvas=new OffscreenCanvas(WIDTH,HEIGHT);this.context=this.canvas.getContext('webgpu');
  if(!this.context)throw Error('automatic_mask_cutout_unsupported');
  this.format=navigator.gpu.getPreferredCanvasFormat();
  this.context.configure({device:this.device,format:this.format,alphaMode:'premultiplied',usage:GPUTextureUsage.RENDER_ATTACHMENT|GPUTextureUsage.COPY_SRC});
  const module=this.device.createShaderModule({code:SHADER});
  const pipeline=await this.device.createRenderPipelineAsync({layout:'auto',vertex:{module,entryPoint:'vertex'},fragment:{module,entryPoint:'fragment',targets:[{format:this.format}]},primitive:{topology:'triangle-list'}});
  if(this.closed)throw Error('automatic_mask_cutout_closed');this.pipeline=pipeline;
 }
 encode(encoder,rgb,alpha){
  if(this.closed||!this.pipeline)throw Error('automatic_mask_cutout_closed');
  if(rgb?.width!==WIDTH||rgb.height!==HEIGHT||!Number.isSafeInteger(alpha?.size)||alpha.size<PIXELS)throw Error('automatic_mask_cutout_input');
  const group=this.device.createBindGroup({layout:this.pipeline.getBindGroupLayout(0),entries:[{binding:0,resource:rgb.createView()},{binding:1,resource:{buffer:alpha}}]});
  const pass=encoder.beginRenderPass({colorAttachments:[{view:this.context.getCurrentTexture().createView(),loadOp:'clear',clearValue:{r:0,g:0,b:0,a:0},storeOp:'store'}]});
  pass.setPipeline(this.pipeline);pass.setBindGroup(0,group);pass.draw(3);pass.end();
 }
 snapshot(){if(this.closed)throw Error('automatic_mask_cutout_closed');return this.canvas.transferToImageBitmap();}
 destroy(){if(this.closed)return;this.closed=true;try{this.context?.unconfigure();}catch(_){}if(this.canvas)this.canvas.width=this.canvas.height=1;this.canvas=this.context=this.pipeline=this.device=null;}
}
