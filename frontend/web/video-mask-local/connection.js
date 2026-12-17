export class LocalConnection {
  constructor(token) {this.token=token;this.sequence=0;this.pending=new Map();this.prepared=false;}
  async connect() {
    const socket=this.socket=new WebSocket('ws://127.0.0.1:56563');socket.binaryType='arraybuffer';
    return new Promise((resolve,reject)=>{
      const timeout=setTimeout(()=>{socket.close();reject(Error('local_motor_unavailable'));},8000);
      socket.onopen=()=>socket.send(JSON.stringify({type:'hello',token:this.token}));
      socket.onmessage=event=>{
        try {
          if(typeof event.data==='string') {
            const message=JSON.parse(event.data);
            if(message.type==='ready') {
              clearTimeout(timeout);this.device=message.device;this.rawInput=message.inputFormats?.includes('rgba8');this.packedFrames=message.packedFrames;resolve(this);return;
            }
            if(message.type==='error') {clearTimeout(timeout);const error=Error(message.code);reject(error);this.fail(error);return;}
            if(message.type!=='frame')throw Error('invalid_output_frame');
            this.metadata=message;return;
          }
          let payload=event.data,metadata=this.metadata;
          if(this.packedFrames&&payload instanceof ArrayBuffer) {
            if(payload.byteLength<4)throw Error('invalid_output_frame');
            const length=new DataView(payload).getUint32(0,true);
            if(length<2||length>8192||length+4>=payload.byteLength)throw Error('invalid_output_frame');
            metadata=JSON.parse(new TextDecoder().decode(new Uint8Array(payload,4,length)));
            payload=payload.slice(4+length);
          }
          const pending=this.pending.get(metadata?.sequence);
          if(!pending||metadata.type!=='frame')throw Error('frame_mismatch');
          this.pending.delete(metadata.sequence);this.metadata=null;clearTimeout(pending.timer);
          const buffer=payload instanceof ArrayBuffer?payload:null;
          pending.resolve({blob:buffer?new Blob([buffer]):payload,buffer,...metadata,
            inputMs:pending.inputMs,roundTripMs:performance.now()-pending.sentAt});
        }catch(error){clearTimeout(timeout);reject(error);this.fail(error);socket.close();}
      };
      socket.onerror=()=>{clearTimeout(timeout);reject(Error('local_motor_unavailable'));this.fail(Error('local_motor_unavailable'));};
      socket.onclose=()=>{clearTimeout(timeout);this.prepared=false;reject(Error('local_motor_disconnected'));this.fail(Error('local_motor_disconnected'));};
    });
  }
  fail(error) {
    const pending=[...this.pending.values()];this.pending.clear();this.metadata=null;
    for(const p of pending){clearTimeout(p.timer);p.reject(error);}this.onFailure?.(error);
  }
  async frame(canvas,prompts) {
    if(this.pending.size>=2||this.encoding||this.socket?.readyState!==WebSocket.OPEN)throw Error('local_motor_busy');
    const started=performance.now();this.encoding=true;let pixels;
    try{pixels=this.rawInput?canvas.getContext('2d').getImageData(0,0,1280,720).data.buffer:
      await new Promise(resolve=>canvas.toBlob(resolve,'image/png'));}finally{this.encoding=false;}
    if(!pixels)throw Error('source_unavailable');
    const sequence=++this.sequence;
    return new Promise((resolve,reject)=>{
      const timer=setTimeout(()=>{this.fail(Error('local_motor_timeout'));this.socket.close();},15000);
      this.pending.set(sequence,{sequence,resolve,reject,timer,inputMs:performance.now()-started,sentAt:performance.now()});
      try {
        const metadata=JSON.stringify({type:prompts?'prepare':'frame',sequence,format:this.rawInput?'rgba8':'png',...(prompts?{prompts}:{})});
        if(this.packedFrames&&pixels instanceof ArrayBuffer){
          const header=new TextEncoder().encode(metadata),packet=new Uint8Array(4+header.length+pixels.byteLength);
          new DataView(packet.buffer).setUint32(0,header.length,true);packet.set(header,4);packet.set(new Uint8Array(pixels),4+header.length);this.socket.send(packet);
        }else{this.socket.send(metadata);this.socket.send(pixels);}
      }catch(error){this.fail(error);}
    });
  }
  close(){this.prepared=false;this.onFailure=null;this.fail(Error('cancelled'));this.socket?.close();}
}

export const session={connection:null,owner:null};

export async function decodeFrame(result){
  if(result.format!=='rgba8')return createImageBitmap(result.blob);
  if(result.width!==1280||result.height!==720||result.blob.size!==1280*720*4)throw Error('invalid_output_frame');
  return createImageBitmap(new ImageData(new Uint8ClampedArray(result.buffer||await result.blob.arrayBuffer()),1280,720));
}
