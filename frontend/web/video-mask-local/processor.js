import {session,decodeFrame} from './connection.js';
import {LocalBackgroundBlur} from './background-blur.js';
export {openSetup} from './setup.js';

export const version='local-hybrid-complete-2026-10-19';
export function supportsBackgroundProcessors(){return !!HTMLCanvasElement.prototype.captureStream;}
export function BackgroundProcessor(options){return new LocalProcessor(options);}
export function localSetupState(){
  const connection=session.connection;
  const prepared=!!connection?.prepared&&connection.socket?.readyState===WebSocket.OPEN;
  return {prepared,device:prepared?connection.device||null:null};
}

class LocalProcessor {
  constructor(options){
    this.options=options;this.destroyed=false;this.generation=0;this.sequence=0;this.timer=null;
    this.inflight=new Set();this.lastCapture=0;this.lastRendered=0;
    this.transformer={cancelImageLoad:()=>this.cancelImage?.(),cancelObservationWaits:()=>{}};
  }
  async init({track,element}) {
    if(this.destroyed)throw Error('cancelled');
    const connection=session.connection;
    if(!localSetupState().prepared||session.owner)throw Error('Förbered den lokala bakgrundseffekten först.');
    const device=track.getSettings?.().deviceId;
    if(device&&connection.cameraId&&device!==connection.cameraId)throw Error('Välj samma kamera i förberedelsen som i appen och markera igen.');
    this.connection=connection;session.owner=this;
    this.source=element;this.rawTrack=track;
    this.canvas=document.createElement('canvas');this.canvas.width=1280;this.canvas.height=720;
    this.ctx=this.canvas.getContext('2d');this.ctx.fillStyle='#102b34';this.ctx.fillRect(0,0,1280,720);
    this.slots=Array.from({length:2},()=>{const snapshot=this.canvas.cloneNode();return {snapshot,context:snapshot.getContext('2d',{willReadFrequently:true}),busy:false};});
    this.outputStream=this.canvas.captureStream(0);this.processedTrack=this.outputStream.getVideoTracks()[0];
    this.connection.onFailure=()=>this.fail();
    this.onEnded=()=>this.fail();track.addEventListener('ended',this.onEnded);
    await this.configure(this.options);
    if(this.destroyed)throw Error('cancelled');
    await this.submit(this.slots[0]);
  }
  async configure(options){
    const generation=++this.generation;
    let image=null;
    if(options.mode==='virtual-background') {
      image=new Image();image.crossOrigin='anonymous';
      await new Promise((resolve,reject)=>{
        const timer=setTimeout(()=>{image.src='';reject(Error('aveli_background_image_timeout'));},8000);
        this.cancelImage=()=>{clearTimeout(timer);image.src='';reject(Error('cancelled'));};
        image.onload=()=>{clearTimeout(timer);resolve();};
        image.onerror=()=>{clearTimeout(timer);reject(Error('aveli_background_image_failed'));};image.src=options.imagePath;
      });
      this.cancelImage=null;
    }
    if(this.destroyed||generation!==this.generation)throw Error('cancelled');
    this.options=options;this.image=image;
  }
  async switchTo(options){await this.configure(options);}
  observe(kind,stage,reasonCode=null){
    this.options.onProcessingObservation?.({kind,stage,reasonCode,configurationGeneration:this.options.observationGeneration,
      mode:this.options.mode,occurredAtMs:performance.now(),frameSequence:this.sequence,maskSequence:this.sequence});
  }
  fail(){if(this.destroyed||this.failed)return;this.failed=true;clearTimeout(this.timer);this.observe('error','segmentation','segmentation_failed');this.processedTrack?.stop();this.connection?.close();}
  schedule(){
    clearTimeout(this.timer);
    if(this.destroyed||this.failed||!this.slots.some(s=>!s.busy))return;
    this.timer=setTimeout(()=>{
      const slot=this.slots.find(s=>!s.busy);
      if(slot&&!this.destroyed&&!this.failed)this.submit(slot).catch(()=>{});
    },Math.max(0,1000/(this.options.maxFps||24)-(performance.now()-this.lastCapture)));
  }
  submit(slot){
    slot.busy=true;this.lastCapture=performance.now();
    const task=this.process(slot);this.inflight.add(task);
    task.finally(()=>{slot.busy=false;this.inflight.delete(task);this.schedule();}).catch(()=>{});
    if(this.sequence>0)this.schedule();
    return task;
  }
  async process(slot){
    if(this.destroyed||this.failed)return;
    const started=performance.now(),generation=this.generation;
    try {
      slot.context.drawImage(this.source,0,0,1280,720);
      const captured=performance.now();
      const result=await this.connection.frame(slot.snapshot);
      if(this.destroyed)return;
      const received=performance.now();
      const bitmap=await decodeFrame(result);
      const decoded=performance.now();
      try {
        if(this.destroyed||generation!==this.generation||result.sequence<=this.lastRendered)return;
        this.lastRendered=result.sequence;
        if(this.options.mode==='disabled')this.ctx.drawImage(slot.snapshot,0,0);
        else {
          if(this.options.mode==='virtual-background'){
            const scale=Math.max(1280/this.image.width,720/this.image.height);
            const w=this.image.width*scale,h=this.image.height*scale;
            this.ctx.drawImage(this.image,(1280-w)/2,(720-h)/2,w,h);
          }else{
            this.backgroundBlur??=new LocalBackgroundBlur(1280,720);
            this.backgroundBlur.draw(this.ctx,slot.snapshot,bitmap,this.options.blurRadius);
          }
          this.ctx.drawImage(bitmap,0,0);
        }
        this.sequence++;this.processedTrack.requestFrame();this.observe('frame','output');
        window.__AveliLocalMaskFrame={sequence:this.sequence,processingMs:result.processingMs,totalMs:Math.round(performance.now()-started),
          captureMs:captured-started,inputMs:result.inputMs,roundTripMs:result.roundTripMs,decodeMs:decoded-received,drawMs:performance.now()-decoded};
      }finally{bitmap.close();}
    }catch(error){if(!this.destroyed){this.fail();throw error;}}
  }
  async destroy(){
    if(this.destroyed)return;
    this.destroyed=true;this.generation++;clearTimeout(this.timer);this.cancelImage?.();
    this.rawTrack?.removeEventListener('ended',this.onEnded);
    this.connection?.close();await Promise.allSettled([...this.inflight]);
    this.outputStream?.getTracks().forEach(track=>track.stop());
    if(session.owner===this){session.owner=null;session.connection=null;}
    if(this.canvas)this.canvas.width=this.canvas.height=1;
    this.slots?.forEach(({snapshot})=>{snapshot.width=snapshot.height=1;});
    this.backgroundBlur?.destroy();this.backgroundBlur=null;
    this.source=null;this.image=null;
  }
}
