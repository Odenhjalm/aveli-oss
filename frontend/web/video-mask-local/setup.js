import {LocalConnection,session,decodeFrame} from './connection.js';

export async function openSetup(options={}) {
  if(document.getElementById('local-mask-setup')){options.onClose?.();return;}
  if(session.owner)throw Error('Avsluta bakgrundseffekten innan du gör en ny markering.');
  const dialog=document.createElement('dialog');dialog.id='local-mask-setup';
  dialog.style.cssText='max-width:920px;width:90vw;max-height:90vh;overflow:auto;border:1px solid #8f9da7;border-radius:16px;background:#17242c;color:white;font:16px system-ui;padding:20px;z-index:2147483647';
  dialog.innerHTML=`<h2 style="margin:0 0 12px">Förbered liveprov</h2>
    <p>Starta den lokala maskmotorn och klistra in parkoden. Kamerabilden bearbetas på din dator.</p>
    <label>Parkod <input type="password" autocomplete="off" style="width:320px;max-width:70%"></label>
    <button type="button" data-action="connect">Anslut och visa kamera</button>
    <label data-camera hidden>Kamera <select></select></label>
    <p role="status" aria-live="polite">Ingen kamera har startats.</p>
    <video muted playsinline style="width:100%;display:none"></video>
    <canvas width="1280" height="720" style="width:100%;display:none;touch-action:none;cursor:crosshair"></canvas>
    <p data-help hidden>Rita en ruta runt personen. Välj sedan Påse/papper och rita runt föremålet om du vill testa ett sådant. Bilden är ospeglad.</p>
    <div style="display:flex;gap:8px;flex-wrap:wrap">
    <button type="button" data-action="freeze" disabled>Frys bild för markering</button>
    <button type="button" data-action="person" disabled>Person</button>
    <button type="button" data-action="object" disabled>Påse/papper</button>
    <button type="button" data-action="clear" disabled>Ta bort föremål</button>
    <button type="button" data-action="prepare" disabled>Använd markeringarna</button>
    <button type="button" data-action="close">Stäng</button></div>`;
  if(options.production)dialog.querySelector('h2').textContent='Förbered lokal bakgrundseffekt';
  document.body.appendChild(dialog);dialog.showModal();
  const status=dialog.querySelector('[role=status]'),video=dialog.querySelector('video'),canvas=dialog.querySelector('canvas');
  const cameraChoice=dialog.querySelector('select');
  const source=document.createElement('canvas');source.width=1280;source.height=720;
  const buttons=Object.fromEntries([...dialog.querySelectorAll('button')].map(b=>[b.dataset.action,b]));
  let stream,connection,closed=false,saved=false,target=2,start=null,frozen=false;
  let generation=0,preparing=false,cameraChanging=false;
  const boxes=new Map();
  function clean(){if(closed)return;closed=true;generation++;stream?.getTracks().forEach(t=>t.stop());video.srcObject=null;if(!saved)connection?.close();dialog.remove();options.onClose?.();}
  dialog.addEventListener('cancel',event=>{event.preventDefault();clean();});buttons.close.onclick=clean;
  const error=e=>{
    const messages={local_motor_unavailable:'Kontrollera att maskmotorn är igång och tillåt lokal anslutning om webbläsaren frågar.',
      authentication_failed:'Parkoden stämmer inte. Kopiera koden från startkommandot igen.',
      already_connected:'Maskmotorn används i en annan flik. Stäng det testet först.',
      local_motor_disconnected:'Anslutningen till maskmotorn stängdes. Anslut igen.',
      local_motor_timeout:'Maskmotorn svarade inte i tid. Starta om den och försök igen.',
      invalid_selection:'Rita en tydlig ruta runt personen och en egen ruta runt föremålet.'};
    if(!closed)status.textContent=messages[e.message]||(e.name==='NotAllowedError'?'Tillåt kameran i webbläsaren och försök igen.':'Kunde inte förbereda bilden. Kontrollera kameran och starta om maskmotorn vid behov.');
  };
  buttons.connect.onclick=async()=>{
    if(closed||saved||preparing||cameraChanging)return;
    const attempt=++generation,current=()=>!closed&&attempt===generation;
    cameraChanging=true;buttons.connect.disabled=true;cameraChoice.disabled=true;buttons.freeze.disabled=true;buttons.prepare.disabled=true;
    frozen=false;start=null;boxes.clear();stream?.getTracks().forEach(t=>t.stop());stream=null;video.srcObject=null;
    try {
      session.connection?.close();session.connection=null;
      connection?.close();
      connection=new LocalConnection(dialog.querySelector('input').value.trim());
      await connection.connect();
      if(!current()){connection.close();return;}
      status.textContent='Ansluten. Håll upp föremålet och välj Frys bild.';
      const acquired=await navigator.mediaDevices.getUserMedia({video:{width:{ideal:1280},height:{ideal:720},frameRate:{ideal:24}},audio:false});
      if(!current()){acquired.getTracks().forEach(t=>t.stop());return;}
      stream=acquired;video.srcObject=stream;await video.play();
      if(!current())return;
      video.style.display='block';buttons.freeze.disabled=false;
      const devices=await navigator.mediaDevices.enumerateDevices();
      if(!current())return;
      cameraChoice.replaceChildren();
      for(const device of devices.filter(d=>d.kind==='videoinput')){
        const option=document.createElement('option');option.value=device.deviceId;option.textContent=device.label||'Kamera';cameraChoice.appendChild(option);
      }
      cameraChoice.value=stream.getVideoTracks()[0].getSettings().deviceId||'';dialog.querySelector('[data-camera]').hidden=false;
    }catch(e){if(current()){error(e);connection?.close();stream?.getTracks().forEach(t=>t.stop());stream=null;video.srcObject=null;buttons.freeze.disabled=true;buttons.connect.disabled=false;}}
    finally{if(current()){cameraChanging=false;cameraChoice.disabled=false;}}
  };
  cameraChoice.onchange=async()=>{
    if(closed||saved||preparing||cameraChanging)return;
    const attempt=++generation,current=()=>!closed&&attempt===generation;
    cameraChanging=true;cameraChoice.disabled=true;buttons.freeze.disabled=true;buttons.prepare.disabled=true;
    frozen=false;start=null;boxes.clear();stream?.getTracks().forEach(t=>t.stop());stream=null;video.srcObject=null;
    try{
      const acquired=await navigator.mediaDevices.getUserMedia({video:{deviceId:{exact:cameraChoice.value},width:{ideal:1280},height:{ideal:720}},audio:false});
      if(!current()){acquired.getTracks().forEach(t=>t.stop());return;}
      stream=acquired;video.srcObject=stream;await video.play();
      if(!current())return;
      video.style.display='block';canvas.style.display='none';buttons.freeze.disabled=false;
    }catch(e){if(current()){error(e);stream?.getTracks().forEach(t=>t.stop());stream=null;video.srcObject=null;}}
    finally{if(current()){cameraChanging=false;cameraChoice.disabled=false;}}
  };
  function draw(){const ctx=canvas.getContext('2d');ctx.drawImage(source,0,0);for(const [id,b]of boxes){ctx.strokeStyle=id===2?'#67e8f9':'#fbbf24';ctx.lineWidth=4;ctx.strokeRect(b[0],b[1],b[2]-b[0],b[3]-b[1]);}buttons.prepare.disabled=preparing||cameraChanging||!boxes.has(2);}
  buttons.freeze.onclick=()=>{if(closed||saved||preparing||cameraChanging||!stream)return;source.getContext('2d').drawImage(video,0,0,1280,720);frozen=true;boxes.clear();video.style.display='none';canvas.style.display='block';dialog.querySelector('[data-help]').hidden=false;for(const key of ['person','object','clear'])buttons[key].disabled=false;draw();};
  buttons.person.onclick=()=>{target=2;status.textContent='Rita runt hela personen, inklusive kläderna.';};
  buttons.object.onclick=()=>{target=1;status.textContent='Rita runt påsen eller papperet. Använd ett sammanhängande föremål utan hål.';};
  buttons.clear.onclick=()=>{boxes.delete(1);draw();};
  function point(event){const rect=canvas.getBoundingClientRect();return [Math.max(0,Math.min(1280,(event.clientX-rect.left)*1280/rect.width)),Math.max(0,Math.min(720,(event.clientY-rect.top)*720/rect.height))];}
  canvas.onpointerdown=event=>{if(!frozen||preparing||cameraChanging)return;start=point(event);canvas.setPointerCapture(event.pointerId);};
  canvas.onpointermove=event=>{if(!start)return;const end=point(event);boxes.set(target,[Math.min(start[0],end[0]),Math.min(start[1],end[1]),Math.max(start[0],end[0]),Math.max(start[1],end[1])]);draw();};
  canvas.onpointerup=()=>{const b=boxes.get(target);if(b&&(b[2]-b[0]<8||b[3]-b[1]<8))boxes.delete(target);start=null;draw();};
  buttons.prepare.onclick=async()=>{
    if(closed||saved||preparing||cameraChanging||!frozen||!boxes.has(2))return;
    const attempt=++generation,current=()=>!closed&&attempt===generation;
    const preparedConnection=connection,preparedStream=stream;
    const cameraId=preparedStream.getVideoTracks()[0].getSettings().deviceId;
    preparing=true;start=null;cameraChoice.disabled=true;
    for(const key of ['prepare','freeze','person','object','clear'])buttons[key].disabled=true;
    status.textContent='Förbereder maskeringen… håll kvar ungefär samma position.';
    try {
      const prompts=[...boxes].map(([id,box])=>({id,box}));
      const result=await preparedConnection.frame(source,prompts);
      if(!current())return;
      const bitmap=await decodeFrame(result);
      try {
        if(!current())return;
        if(preparedConnection.socket?.readyState!==WebSocket.OPEN)throw Error('local_motor_disconnected');
        if(preparedStream.getVideoTracks()[0].readyState!=='live')throw Error('source_unavailable');
        const ctx=canvas.getContext('2d');
        ctx.fillStyle='#102b34';ctx.fillRect(0,0,1280,720);ctx.drawImage(bitmap,0,0);
      }finally{bitmap.close();}
      preparedConnection.prepared=true;preparedConnection.cameraId=cameraId;session.connection=preparedConnection;saved=true;
      frozen=false;start=null;
      stream.getTracks().forEach(t=>t.stop());video.srcObject=null;
      for(const button of Object.values(buttons))button.disabled=true;buttons.close.disabled=false;
      cameraChoice.disabled=true;
      status.textContent='Klart. Kontrollera bilden, stäng rutan och välj bakgrundseffekt i appen. Gör en ny markering om personen eller föremålet tappas.';
      options.onPrepared?.();
      document.dispatchEvent(new CustomEvent('aveli-local-mask-ready'));
    }catch(e){if(current()){error(e);buttons.connect.disabled=false;}}
    finally{if(current()&&!saved){preparing=false;cameraChoice.disabled=false;buttons.freeze.disabled=!stream;for(const key of ['person','object','clear'])buttons[key].disabled=false;buttons.prepare.disabled=!boxes.has(2);}}
  };
}
