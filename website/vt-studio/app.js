import {initMotion} from './motion.js?v=2';

const get=(id)=>document.getElementById(id);
const stage=get('rig-stage'), canvas=get('rig-canvas');
const poster=stage.querySelector('.model-poster');
const posters={scan:['./rig-fallback.svg','相机扫描传送带上的标靶，并标出样例缺陷。'],explode:['./feature-explode.svg','展开的机器视觉工位，显示相机镜头、双侧条光、支架和传送带装配关系。'],measure:['./feature-measure.svg','从相机到料面的视野、取图区域和测量标线示意。']};
function showPoster(k){const [src,alt]=posters[k];if(poster.getAttribute('src')!==src)poster.src=src;poster.alt=alt;}
const modes={
  explode:{mode:'ASSEMBLE',caption:'工位装配演示',seq:'01 / ASSEMBLE',title:'先把相机、光源和料面对准。',body:'看横梁、相机支架和双侧条光如何装在一起。工位示意图支持调整光轴和安装位置，并导出安装图。',value:'相机 · 侧光 · 背光'},
  measure:{mode:'MEASURE',caption:'取图区域演示',seq:'02 / MEASURE',title:'看清实际拍到哪一块。',body:'用视野和 ROI 核对料面覆盖和取图范围。画面只做示意，实际位置和尺寸以现场成像、标定为准。',value:'示例 ROI 1700 × 1600 px'},
  scan:{mode:'SCAN',caption:'缺陷判定演示',seq:'03 / VALIDATE',title:'把缺陷找出来，再核对判定。',body:'光带扫过料面，标出样例缺陷的位置。现场要分开看算法检出、总判断与最终输出。',value:'样例：表面污点'},
};
let rig=null, turntable=null, turntableLoading=false, turntableReady=false, mode='scan', userPause=false, inView=true;
const prefers=matchMedia('(prefers-reduced-motion: reduce)');
const reset=get('reset-view'), pause=get('pause-rig'), tour=get('run-tour');
let tourTimer=0;
const modeButtons=[...document.querySelectorAll('.mode-controls [data-mode]')];
function chooseMode(next, announce=true){
  const m=modes[next]; if(!m)return;
  mode=next; stage.dataset.mode=mode; poster.alt=posters[mode][1];
  for(const [id,key] of [['stage-mode','mode'],['stage-data','caption'],['scene-kicker','seq'],['scene-title','title'],['scene-body','body'],['scene-value','value']])get(id).textContent=m[key];
  modeButtons.forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.mode===mode)));
  rig?.setMode?.(mode);
  if(!stage.classList.contains('rig-live')){
   if(turntable)turntable.setMode?.(mode);
   if(!turntableReady)showPoster(mode);
   if(announce)loadTurntable();
  }
  if(announce)window.dispatchEvent(new CustomEvent('va:mode',{detail:{mode}}));
}
function updateMotionState(){const off=userPause||!inView||document.hidden;rig?.setPaused?.(off);turntable?.setPaused?.(off);}
function stopTour(){
  clearTimeout(tourTimer);tourTimer=0;
  tour.setAttribute('aria-pressed','false');tour.textContent='三幕连播';
}
function startTour(){
  if(tourTimer){stopTour();return;}
  if(prefers.matches)return;
  tour.setAttribute('aria-pressed','true');tour.textContent='停止连播';
  const steps=['explode','measure','scan'];let i=0;
  function next(){if(i===steps.length){stopTour();return;}chooseMode(steps[i++]);tourTimer=window.setTimeout(next,2800);}
  next();
}
async function loadTurntable(){
  if(turntable||turntableLoading||stage.classList.contains('rig-live'))return;
  turntableLoading=true;
  try{
   const {attachTurntable}=await import('./rig-turntable.js');
   if(stage.classList.contains('rig-live'))return;
   turntable=attachTurntable(poster,{mode,reduced:prefers.matches});
   updateMotionState();
  }catch{}finally{turntableLoading=false;}
}
poster.addEventListener('va:turntableready',()=>{
 if(!turntable||stage.classList.contains('rig-live'))return;
 turntableReady=true;stage.classList.add('turntable-live');reset.disabled=false;pause.disabled=prefers.matches;
 get('rig-input').textContent='拖动切换模型角度';
});
poster.addEventListener('va:turntableerror',()=>{
 if(stage.classList.contains('rig-live'))return;
 turntable?.destroy?.();turntable=null;turntableReady=false;stage.classList.remove('turntable-live');showPoster(mode);
 reset.disabled=true;pause.disabled=true;get('rig-input').textContent='静态模型';
});
function fallback(){
  stage.classList.remove('rig-live');reset.disabled=true;pause.disabled=true;
  if(!turntableReady)showPoster(mode);
  get('rig-input').textContent='静态模型';
  if(!navigator.connection?.saveData){
   if('requestIdleCallback' in window)window.requestIdleCallback(()=>{if(inView)loadTurntable();},{timeout:1100});
   else window.setTimeout(()=>{if(inView)loadTurntable();},450);
  }
}
poster.addEventListener('pointerdown',()=>{if(!stage.classList.contains('rig-live'))loadTurntable();});
function showRig(){
  turntable?.destroy?.();turntable=null;turntableReady=false;stage.classList.remove('turntable-live');
  stage.classList.add('rig-live');reset.disabled=false;pause.disabled=prefers.matches;
  get('rig-input').textContent='拖动旋转模型';
}
canvas.addEventListener('va:rigrestored',()=>{if(rig){showRig();chooseMode(mode,false);updateMotionState();}});
prefers.addEventListener?.('change',()=>{rig?.setReduced?.(prefers.matches);turntable?.setReduced?.(prefers.matches);pause.disabled=(!stage.classList.contains('rig-live')&&!turntableReady)||prefers.matches;tour.disabled=prefers.matches;if(prefers.matches)stopTour();updateMotionState();});
tour.disabled=prefers.matches;tour.addEventListener('click',startTour);
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&tourTimer)stopTour();});
modeButtons.forEach(b=>{b.disabled=false;b.addEventListener('click',()=>{stopTour();chooseMode(b.dataset.mode);});});
reset.addEventListener('click',()=>{if(stage.classList.contains('rig-live'))rig?.reset?.();else turntable?.reset?.();});
pause.addEventListener('click',()=>{
  userPause=!userPause;pause.setAttribute('aria-pressed',String(userPause));pause.textContent=userPause?'恢复动效':'暂停动效';
  updateMotionState();
});
document.addEventListener('visibilitychange',()=>{if(document.hidden&&tourTimer)stopTour();updateMotionState();});
canvas.addEventListener('webglcontextlost',fallback);
if('IntersectionObserver' in window)new IntersectionObserver(([e])=>{inView=e.isIntersecting;updateMotionState();if(inView&&!stage.classList.contains('rig-live')&&canvas.dataset.renderer&&canvas.dataset.renderer!=='webgl'&&!navigator.connection?.saveData)loadTurntable();},{rootMargin:'40px'}).observe(stage);
(async ()=>{
  try {
    const {createRig}=await import('./rig.js');
    rig=createRig(canvas,{reduced:prefers.matches});
    if(!rig){fallback();return;}
    showRig();
    chooseMode(mode,false);updateMotionState();
  }catch{fallback();}
})();
try{initMotion();}catch{document.querySelectorAll('[data-reveal]').forEach(e=>e.removeAttribute('data-reveal'));}

const tools={
 station:{code:'STATION',title:'布置工位，先看安装空间。',detail:'调整相机与光源的角度、距离和位置，检查光轴与焦点，再导出安装图。',meta:['系统设置中可凭下载码安装工位模型库','原生工程图需要 SolidWorks'],illustration:'station',tag:'STATION LAYOUT',graphic:'相机 / 光源 / 料面'},
 camera:{code:'CAMERA',title:'算清视野，再改相机。',detail:'面阵看视野和 ROI；线扫按材料尺寸和触发参数规划取图。读写设备前可先对比当前参数。',meta:['离线计算不需要 MVS','连接相机需要本机 MVS'],img:'camera.png',alt:'VA Toolkit 相机参数界面'},
 image:{code:'ORIGIN',title:'固定原点，不拉伸图片。',detail:'批量裁边或补边，保持左上角像素对齐；需要时随图保留 XML 标注。',meta:['原图只读','按批次输出文件'],illustration:'image',tag:'CROP OR PAD',graphic:'左上角原点固定'},
 defect:{code:'SYNTHESIS',title:'把缺陷和标注一起做出来。',detail:'圈选真实 NG 素材迁移到同款 OK 图，或用独立 GPU 模块生成接头与胶滴。训练前先检查重复原图、可用标注和验证集。导出图片、变化掩膜和同名 VT XML。',meta:['灰度 / RGB','AI 生成需独立模块'],img:'defect.png',alt:'VA Toolkit 缺陷合成界面'},
 tablet:{code:'ANNOTATE',title:'用平板的笔，在电脑上标注。',detail:'把常用快捷键放到手边，用 Android 平板在电脑上的 VisionTrain 描边，减少来回切换。',meta:['Windows 接收端','Android 平板与 USB'],illustration:'tablet',tag:'TABLET INPUT',graphic:'笔触 / 多边形 / 快捷键'},
 script:{code:'VISIONMASTER',title:'改脚本，先看哪一位会变。',detail:'点开工具箱内的宠物，告诉她改哪路检测、哪条规则。跟随指针查看对应控件，核对 C# 差异和输出位后决定是否应用到 SOL 副本。',meta:['自然语言需要本机 Codex 和模型服务','支持离线导入修改单','写入副本需要 VM SDK'],img:'script.png',alt:'VA Toolkit VisionMaster 脚本生成与测试界面'},
 shipping:{code:'SHIPPING',title:'按工位理清设备和备料。',detail:'把工位挂到工控机，整理机柜和配件，导出 Excel 发货明细及按规格汇总的备料表。',meta:['Excel 明细','可复用工位预设'],img:'shipping.png',alt:'VA Toolkit 发货清单界面'},
};
const tabs=[...document.querySelectorAll('[role="tab"]')];
const narrow=matchMedia('(max-width: 760px)');
function tabOrientation(){document.querySelector('[role="tablist"]').setAttribute('aria-orientation',narrow.matches?'horizontal':'vertical');}
narrow.addEventListener?.('change',tabOrientation);tabOrientation();
function selectTool(tab,focus=false){
 const t=tools[tab.dataset.tool];
 tabs.forEach(b=>{const on=b===tab;b.tabIndex=on?0:-1;b.setAttribute('aria-selected',String(on));});
 get('tool-panel').setAttribute('aria-labelledby',tab.id);
 get('tool-code').textContent=t.code;get('tool-heading').textContent=t.title;get('tool-body').textContent=t.detail;
 get('tool-meta').replaceChildren(document.createTextNode(t.meta[0]),document.createElement('br'),document.createTextNode(t.meta[1]));
 const dst=get('tool-visual');
 if(t.img){
   const i=new Image(1800,1125);i.decoding='async';i.src='./'+t.img;i.alt=t.alt;
   i.addEventListener('error',()=>{if(!i.isConnected)return;const p=document.createElement('p');p.className='tool-placeholder';p.textContent='软件图暂不可用，功能说明仍可阅读。';i.replaceWith(p);},{once:true});
   dst.replaceChildren(i);get('visual-kind').textContent='界面示例 · 8.0.0';
   get('tool-original').href='./'+t.img;get('tool-original').hidden=false;
 } else {
   const panel=document.createElement('div');panel.className='tool-schematic';
   const geometry=document.createElement('div');geometry.className='schematic-geometry '+t.illustration;geometry.setAttribute('aria-hidden','true');
   const text=document.createElement('div');text.className='schematic-text';
   const tag=document.createElement('span'), graphic=document.createElement('strong');
   tag.textContent=t.tag;graphic.textContent=t.graphic;text.append(tag,graphic);panel.append(geometry,text);dst.replaceChildren(panel);
   get('visual-kind').textContent='功能示意';get('tool-original').hidden=true;
 }
 if(focus){tab.focus({preventScroll:true});if(narrow.matches)tab.parentNode.scrollLeft=Math.max(0,tab.offsetLeft-tab.parentNode.offsetLeft-15);}
}
tabs.forEach((tab,idx)=>{
 tab.disabled=false;tab.addEventListener('click',()=>selectTool(tab));
 tab.addEventListener('keydown',e=>{
   const next={ArrowDown:(idx+1)%tabs.length,ArrowRight:(idx+1)%tabs.length,ArrowUp:(idx+tabs.length-1)%tabs.length,ArrowLeft:(idx+tabs.length-1)%tabs.length,Home:0,End:tabs.length-1}[e.key];
   if(next===undefined)return;e.preventDefault();selectTool(tabs[next],true);
 });
});
const screen=get('sample-screen'),range=get('sample-range'),sampleButtons=[...document.querySelectorAll('[data-sample]')];
function moveDivider(n){const v=Math.min(100,Math.max(0,Math.round(n)));range.value=String(v);screen.style.setProperty('--cut',v+'%');get('sample-value').textContent=v+'%';}
range.disabled=false;range.addEventListener('input',()=>moveDivider(Number(range.value)));
function setSample(view){
 screen.dataset.view=view;
 range.disabled=view==='mask';
 sampleButtons.forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.sample===view)));
 get('sample-first').textContent=view==='mask'?'缺陷掩膜':'合成图';
 get('sample-second').textContent=view==='mask'?'':'底图';
}
sampleButtons.forEach(b=>{b.disabled=false;b.addEventListener('click',()=>setSample(b.dataset.sample));});
let swipe=null;
function fromPointer(e){const rect=screen.getBoundingClientRect();moveDivider((e.clientX-rect.left)/rect.width*100);}
screen.addEventListener('pointerdown',e=>{if(screen.dataset.view!=='compare'||!e.isPrimary||(e.pointerType==='mouse'&&e.button!==0))return;swipe={id:e.pointerId,x:e.clientX,y:e.clientY,drag:e.pointerType==='mouse'};if(swipe.drag){screen.setPointerCapture(e.pointerId);fromPointer(e);}});
screen.addEventListener('pointermove',e=>{if(!swipe||swipe.id!==e.pointerId)return;if(!swipe.drag){const dx=e.clientX-swipe.x,dy=e.clientY-swipe.y;if(Math.abs(dy)>9&&Math.abs(dy)>Math.abs(dx)){swipe=null;return;}if(Math.abs(dx)>8&&Math.abs(dx)>Math.abs(dy)){swipe.drag=true;screen.setPointerCapture(e.pointerId);}}if(swipe.drag)fromPointer(e);});
screen.addEventListener('pointerup',e=>{if(swipe?.id===e.pointerId){fromPointer(e);swipe=null;}});
screen.addEventListener('pointercancel',()=>{swipe=null;});
import('./optics.js').then(({initOptics})=>initOptics(get('optics-widget'))).catch(()=>{});

get('release-version').textContent=document.querySelector('.version').textContent.split(' · ')[0];
import('./samples.js?v=8.5.1').then(({initSamples})=>initSamples()).catch(()=>{
  document.querySelector('.sample-intro .sample-note').textContent='互动样本暂未加载。可拖动对比静态示例，或刷新页面重试。';
});
