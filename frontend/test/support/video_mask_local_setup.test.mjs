import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import vm from 'node:vm';

const source=await readFile(new URL('../../web/video-mask-local/setup.js',import.meta.url),'utf8');
function deferred(){
  let resolve,reject;
  const promise=new Promise((yes,no)=>{resolve=yes;reject=no;});
  return {promise,resolve,reject};
}
function camera(id){
  const track={readyState:'live',stops:0,getSettings:()=>({deviceId:id}),
    stop(){this.stops++;this.readyState='ended';}};
  return {track,getTracks:()=>[track],getVideoTracks:()=>[track]};
}
function fixture({frameBarrier,decodeBarrier,secondCameraBarrier,failDraw=false}={}){
  const session={connection:null,owner:null};
  const cameras=[camera('camera-one'),camera('camera-two')],connections=[],events=[];
  const counts={captures:0,frames:0,decodes:0,bitmapCloses:0,previewDraws:0,prepared:0,closed:0};
  const bitmap={bitmap:true,close(){counts.bitmapCloses++;}};
  let currentDialog;
  function canvas(){
    return {style:{},getContext:()=>({
      drawImage(image){if(image.bitmap){counts.previewDraws++;if(failDraw)throw Error('draw failed');}},
      fillRect(){},strokeRect(){},
    }),getBoundingClientRect:()=>({left:0,top:0,width:1280,height:720}),setPointerCapture(){}};
  }
  function dialog(){
    const buttons=Object.fromEntries(['connect','freeze','person','object','clear','prepare','close']
      .map(action=>[action,{dataset:{action},disabled:action!=='connect'&&action!=='close'}]));
    const nodes={
      'h2':{},'[role=status]':{},'video':{style:{},play:async()=>{}},
      'canvas':canvas(),'input':{value:'test-pairing-code'},
      'select':{value:'',appendChild(){},replaceChildren(){}},
      '[data-camera]':{},'[data-help]':{},
    };
    return {style:{},buttons,nodes,showModal(){},
      addEventListener(name,handler){this[name]=handler;},
      querySelector:name=>nodes[name],querySelectorAll:()=>Object.values(buttons),
      remove(){if(currentDialog===this)currentDialog=null;},
    };
  }
  class LocalConnection{
    constructor(){connections.push(this);this.socket={readyState:1};this.prepared=false;this.closed=0;}
    async connect(){return this;}
    async frame(_source,prompts){
      counts.frames++;this.prompts=JSON.parse(JSON.stringify(prompts));
      return frameBarrier?await frameBarrier.promise:{};
    }
    close(){this.closed++;this.socket.readyState=3;this.prepared=false;}
  }
  const context=vm.createContext({
    LocalConnection,session,
    decodeFrame:async()=>{counts.decodes++;if(decodeBarrier)await decodeBarrier.promise;return bitmap;},
    WebSocket:{OPEN:1},
    CustomEvent:class{constructor(type){this.type=type;}},
    document:{
      getElementById:id=>id==='local-mask-setup'?currentDialog:null,
      body:{appendChild(node){currentDialog=node;}},
      createElement:kind=>kind==='dialog'?dialog():kind==='canvas'?canvas():{},
      dispatchEvent:event=>events.push(event.type),
    },
    navigator:{mediaDevices:{
      getUserMedia:async()=>{
        const index=counts.captures++;
        if(index===1&&secondCameraBarrier)return await secondCameraBarrier.promise;
        return cameras[index]||camera('extra-camera');
      },
      enumerateDevices:async()=>[
        {kind:'videoinput',deviceId:'camera-one'},{kind:'videoinput',deviceId:'camera-two'},
      ],
    }},
  });
  vm.runInContext(source.replace(/^import .*;\n/,'').replace('export async function','async function'),context);
  return {session,cameras,connections,events,counts,bitmap,
    get dialog(){return currentDialog;},
    async open(){
      await context.openSetup({production:true,onPrepared(){counts.prepared++;},onClose(){counts.closed++;}});
      return currentDialog;
    },
    async connect(){await currentDialog.buttons.connect.onclick();},
    mark(){
      currentDialog.buttons.freeze.onclick();
      const surface=currentDialog.nodes.canvas;
      surface.onpointerdown({clientX:100,clientY:100,pointerId:1});
      surface.onpointermove({clientX:600,clientY:650});
      surface.onpointerup();
    },
  };
}
async function until(predicate){
  for(let i=0;i<30;i++){if(predicate())return;await Promise.resolve();}
  assert.fail('Expected asynchronous boundary was not reached');
}

test('closing during decode discards the old result and preserves a later session',async()=>{
  const decoding=deferred(),f=fixture({decodeBarrier:decoding});
  const first=await f.open();await f.connect();f.mark();
  const preparing=first.buttons.prepare.onclick();
  await until(()=>f.counts.decodes===1);
  first.buttons.close.onclick();
  const replacement={prepared:true,identity:'later-session'};
  f.session.connection=replacement;
  decoding.resolve();await preparing;
  assert.equal(f.session.connection,replacement);
  assert.equal(f.connections[0].prepared,false);
  assert.equal(f.connections[0].socket.readyState,3);
  assert.equal(f.cameras[0].track.readyState,'ended');
  assert.equal(f.counts.bitmapCloses,1);
  assert.equal(f.counts.previewDraws,0);
  assert.equal(f.counts.prepared,0);
  assert.equal(f.counts.closed,1);
  assert.deepEqual(f.events,[]);
  assert.equal(f.dialog,null);
});

test('closing before a helper frame arrives never decodes or publishes it',async()=>{
  const framing=deferred(),f=fixture({frameBarrier:framing});
  const opened=await f.open();await f.connect();f.mark();
  const preparing=opened.buttons.prepare.onclick();
  opened.buttons.close.onclick();framing.resolve({});await preparing;
  assert.equal(f.counts.decodes,0);
  assert.equal(f.counts.prepared,0);
  assert.equal(f.session.connection,null);
  assert.equal(f.cameras[0].track.readyState,'ended');
});

test('prepare locks camera replacement and commits the camera used for the mask',async()=>{
  const framing=deferred(),f=fixture({frameBarrier:framing});
  const opened=await f.open();await f.connect();f.mark();
  const preparing=opened.buttons.prepare.onclick();
  assert.equal(opened.nodes.select.disabled,true);
  opened.nodes.select.value='camera-two';
  await opened.nodes.select.onchange();
  await opened.buttons.connect.onclick();
  opened.buttons.freeze.onclick();
  assert.equal(f.counts.captures,1);
  assert.equal(f.counts.frames,1);
  framing.resolve({});await preparing;
  assert.equal(f.session.connection,f.connections[0]);
  assert.equal(f.session.connection.cameraId,'camera-one');
  assert.equal(f.session.connection.prepared,true);
  assert.equal(f.counts.prepared,1);
  assert.equal(f.counts.bitmapCloses,1);
  assert.equal(f.cameras[0].track.readyState,'ended');
  assert.deepEqual(f.events,['aveli-local-mask-ready']);
  opened.buttons.close.onclick();
  assert.equal(f.session.connection.socket.readyState,1,'successful preparation remains paired after closing');
});

test('camera replacement immediately invalidates the old selection and closes late tracks',async()=>{
  const replacing=deferred(),f=fixture({secondCameraBarrier:replacing});
  const opened=await f.open();await f.connect();f.mark();
  opened.nodes.select.value='camera-two';
  const changing=opened.nodes.select.onchange();
  assert.equal(opened.buttons.prepare.disabled,true);
  await opened.buttons.prepare.onclick();
  assert.equal(f.counts.frames,0);
  assert.equal(f.cameras[0].track.readyState,'ended');
  opened.buttons.close.onclick();
  replacing.resolve(f.cameras[1]);await changing;
  assert.equal(f.cameras[1].track.readyState,'ended');
  assert.equal(f.session.connection,null);
  assert.equal(f.counts.prepared,0);
  assert.equal(f.connections[0].socket.readyState,3);
});

test('a replacement camera requires a fresh selection before prepare',async()=>{
  const f=fixture(),opened=await f.open();await f.connect();f.mark();
  opened.nodes.select.value='camera-two';await opened.nodes.select.onchange();
  await opened.buttons.prepare.onclick();
  assert.equal(f.counts.frames,0);
  f.mark();await opened.buttons.prepare.onclick();
  assert.equal(f.session.connection.cameraId,'camera-two');
  assert.equal(f.counts.prepared,1);
  assert.equal(f.cameras[0].track.readyState,'ended');
  assert.equal(f.cameras[1].track.readyState,'ended');
  opened.buttons.close.onclick();
});

test('socket loss while decoding closes the bitmap and cannot mark the connection prepared',async()=>{
  const decoding=deferred(),f=fixture({decodeBarrier:decoding});
  const opened=await f.open();await f.connect();f.mark();
  const preparing=opened.buttons.prepare.onclick();
  await until(()=>f.counts.decodes===1);
  f.connections[0].close();decoding.resolve();await preparing;
  assert.equal(f.counts.bitmapCloses,1);
  assert.equal(f.counts.prepared,0);
  assert.equal(f.counts.previewDraws,0);
  assert.equal(f.session.connection,null);
  opened.buttons.close.onclick();
  assert.equal(f.cameras[0].track.readyState,'ended');
});

test('a failed preview draw releases its bitmap without committing the session',async()=>{
  const f=fixture({failDraw:true}),opened=await f.open();await f.connect();f.mark();
  await opened.buttons.prepare.onclick();
  assert.equal(f.counts.bitmapCloses,1);
  assert.equal(f.counts.prepared,0);
  assert.equal(f.session.connection,null);
  opened.buttons.close.onclick();
  assert.equal(f.cameras[0].track.readyState,'ended');
});
