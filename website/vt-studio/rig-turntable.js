// Offline, WebGL-free view of the same procedural CV1 model. Ten azimuths per
// mode, plus a small delta-encoded scan loop. The vector poster stays intact
// until this browser has successfully decoded its first local WebP frame.
const modes=['scan','measure','explode'];
const wrap=n=>(n%10+10)%10;
export function attachTurntable(img,{mode='scan',reduced=false}={}){
  const win=img?.ownerDocument?.defaultView;
  if(!win?.Image||!img.parentElement)return null;
  if(!modes.includes(mode))mode='scan';
  let active=true,ready=false,paused=false,index=0,revision=0,drag=null;
  let display='',idle=0,effect=null,loopFailed=false;
  const cache=new Map(),listeners=[];
  const loc=name=>new URL('./turntable/'+name+'.webp',img.ownerDocument.baseURI).href;
  const emit=type=>img.dispatchEvent(new win.Event(type));
  function listen(type,fn){
    img.addEventListener(type,fn);listeners.push([type,fn]);
  }
  function load(name,priority='auto'){
    if(cache.has(name))return cache.get(name);
    const task=new Promise((resolve,reject)=>{
      const frame=new win.Image();
      frame.decoding='async';frame.fetchPriority=priority;
      frame.onload=async()=>{
        if(!frame.naturalWidth){reject();return}
        try{if(frame.decode)await frame.decode()}catch(_){reject();return}
        resolve(frame);
      };
      frame.onerror=reject;
      frame.src=loc(name);
    });
    cache.set(name,task);
    // Avoid keeping a full 360-degree image set in decoded memory.
    if(cache.size>6)cache.delete(cache.keys().next().value);
    task.catch(()=>{if(cache.get(name)===task)cache.delete(name)});
    return task;
  }
  function prefetch(a){
    if(!active||win.navigator?.connection?.saveData)return;
    load(mode+'-'+wrap(a),'low').catch(()=>{});
  }
  const canMove=()=>active&&!paused&&!reduced;
  const canSweep=()=>canMove()&&ready&&!loopFailed&&!drag&&mode==='scan'&&index===0;
  function stopIdle(){win.clearTimeout(idle);idle=0}
  function schedule(){
    stopIdle();
    if(!canSweep()||display==='scan-motion')return;
    const token=revision;
    idle=win.setTimeout(async()=>{
      if(!canSweep()||token!==revision)return;
      try{
        const frame=await load('scan-motion','low');
        if(!canSweep()||token!==revision)return;
        img.src=frame.src;display='scan-motion';
      }catch(_){loopFailed=true}
    },380);
  }
  async function show(enter=false){
    stopIdle();
    const token=++revision;
    const name=mode+'-'+index;
    if(display===name){schedule();return}
    try{
      const frame=await load(name);
      if(!active||revision!==token)return;
      img.src=frame.src;display=name;
      if(!ready){
        ready=true;
        img.draggable=false;img.style.touchAction='pan-y pinch-zoom';
        img.style.objectFit='contain';img.style.objectPosition='50% 32%';
        img.style.cursor='grab';
        listen('pointerdown',start);listen('pointermove',move);
        for(const type of ['pointerup','pointercancel','lostpointercapture'])listen(type,finish);
        emit('va:turntableready');
      }
      if(enter&&canMove()&&!drag&&img.animate){
        effect?.cancel();
        effect=img.animate([
          {transform:'translateY(1.6%) scale(.957)',opacity:.48},
          {transform:'translateY(-.3%) scale(1.006)',opacity:1,offset:.74},
          {transform:'none',opacity:1}
        ],{duration:384,easing:'cubic-bezier(.2,.76,.28,1)'});
      }
      schedule();
    }catch(_){
      if(!active||revision!==token)return;
      // A missing angle should not blank out the whole panel.
      if(index!==0){index=0;show(enter);return}
      emit('va:turntableerror');
    }
  }
  function start(e){
    if(drag||e.button!==0||!e.isPrimary)return;
    stopIdle();effect?.cancel();
    drag={id:e.pointerId,x:e.clientX,y:e.clientY,initial:index,locked:e.pointerType!=='touch'};
    if(drag.locked)img.setPointerCapture?.(e.pointerId);
    img.style.cursor='grabbing';
    prefetch(index-1);prefetch(index+1);
  }
  function move(e){
    if(!drag||drag.id!==e.pointerId)return;
    const dx=e.clientX-drag.x,dy=e.clientY-drag.y;
    if(!drag.locked){
      if(Math.abs(dx)<8||Math.abs(dy)>Math.abs(dx))return;
      drag.locked=true;img.setPointerCapture?.(e.pointerId);
    }
    const step=Math.max(24,Math.min(77,img.clientWidth/11));
    const next=wrap(drag.initial-Math.round(dx/step));
    if(next===index)return;
    const direction=wrap(next-index)<5?1:-1;
    index=next;show();prefetch(next+direction);
  }
  function finish(e){
    if(!drag||e.pointerId!==drag.id)return;
    drag=null;
    if(img.hasPointerCapture?.(e.pointerId))img.releasePointerCapture(e.pointerId);
    img.style.cursor='grab';schedule();
  }
  function updateMotion(){
    if(!active||!ready)return;
    if(!canMove()){
      effect?.cancel();stopIdle();
      if(display==='scan-motion')show();
    }else schedule();
  }
  show();
  return {
    setMode(next){
      if(!active||!modes.includes(next)||next===mode)return;
      mode=next;show(true);
    },
    reset(){
      if(!active)return;
      if(index!==0){index=0;show(true)}
    },
    setPaused(on){paused=!!on;updateMotion()},
    setReduced(on){reduced=!!on;updateMotion()},
    destroy(){
      active=false;revision++;stopIdle();effect?.cancel();
      for(const [type,fn] of listeners)img.removeEventListener(type,fn);
      if(drag&&img.hasPointerCapture?.(drag.id))img.releasePointerCapture(drag.id);
      drag=null;cache.clear();
    }
  };
}
