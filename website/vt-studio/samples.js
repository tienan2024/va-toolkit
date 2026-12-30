import {fields} from './fields.js?v=8.5.1';

const WIDTH = 960, HEIGHT = 580;
const byId = id => document.getElementById(id);
function sheet() {
  const canvas = document.createElement('canvas');
  canvas.width = WIDTH;
  canvas.height = HEIGHT;
  return canvas.getContext('2d', {willReadFrequently:true});
}

// Fixed synthetic nonwoven sheet. Slider and sample changes never regenerate the background.
function material() {
  let state = 917;
  const rand = () => (state = Math.imul(state, 16807) >>> 0) / 4294967296;
  const c = sheet();
  const pixels = c.createImageData(WIDTH, HEIGHT);
  for (let x=0; x<WIDTH; x++) {
    const light = 184 + 8*Math.cos(x/81) + 3*Math.sin(x/13) + 5*rand();
    for (let y=0; y<HEIGHT; y++) {
      const v = light + (rand()+rand()-1)*26 + 3*Math.cos(y/41+x/24);
      const i = (y*WIDTH+x)*4;
      pixels.data[i] = pixels.data[i+1] = pixels.data[i+2] = v;
      pixels.data[i+3] = 255;
    }
  }
  c.putImageData(pixels,0,0);
  for (let i=0; i<29000; i++) {
    const x = rand()*WIDTH, y = rand()*HEIGHT, dx = rand()*26-13;
    c.strokeStyle = rand() < .6 ? '#ffffff2d' : '#00000012';
    c.beginPath();
    c.moveTo(x,y);
    c.quadraticCurveTo(x+dx*.45+rand()*8-4,y+9,x+dx,y+2+rand()*21);
    c.stroke();
  }
  for (const edge of [1,-1]) {
    c.save();
    if (edge<0) {c.translate(WIDTH,0); c.scale(-1,1);}
    for (let n=0;n<2;n++) {
      for (let y=-8; y<HEIGHT+8; y+=18) {
        const x=54+n*18+16*Math.sin(y/HEIGHT*Math.PI);
        for (const offset of [2,0]) {
          c.fillStyle = offset ? '#ffffff86':'#00000039';
          c.beginPath();
          c.ellipse(x+offset,y+offset+n*8,4,6,.5,0,2*Math.PI);
          c.fill();
        }
      }
    }
    c.restore();
  }
  return c;
}

// Precomputed using the desktop generator on a uniform level of 150.
// The web demo uses a relative transmission factor. It does not run the network.
function readField(kind,index) {
  const w = kind==='joint' ? 384 : 64;
  const bytes=atob(fields[kind][index]);
  const c=sheet();
  c.canvas.width=w;
  c.canvas.height=bytes.length/w;
  const patch=c.createImageData(w,c.canvas.height);
  for (let i=0;i<bytes.length;i++) {
    patch.data[4*i]=patch.data[4*i+1]=patch.data[4*i+2]=bytes.charCodeAt(i);
    patch.data[4*i+3]=255;
  }
  c.putImageData(patch,0,0);
  const field=sheet();
  field.fillStyle='rgb(150,150,150)';
  field.fillRect(0,0,WIDTH,HEIGHT);
  const [width,height]=kind==='joint' ? [720,108] : [370,370];
  field.drawImage(c.canvas,(WIDTH-width)/2,(HEIGHT-height)/2,width,height);
  return field.getImageData(0,0,WIDTH,HEIGHT).data;
}

export function initSamples() {
  const base=material(), view=sheet(), mask=sheet();
  const original=base.getImageData(0,0,WIDTH,HEIGHT);
  const blend=view.createImageData(WIDTH,HEIGHT);
  const diff=mask.createImageData(WIDTH,HEIGHT);
  const gain=byId('field-gain'), cycle=byId('cycle-field');
  const types=[...document.querySelectorAll('[data-field]')];
  // Keep visible canvases in place so dragging never encodes a large PNG.
  for (const [name,ctx] of [['base',base],['ng',view],['mask',mask]]) {
    const fallback=document.querySelector('.sample-'+name);
    ctx.canvas.className=fallback.className;
    ctx.canvas.setAttribute('role','img');
    ctx.canvas.setAttribute('aria-label',fallback.alt);
    fallback.replaceWith(ctx.canvas);
  }
  const styles=['连续整带','错位搭接','斜缝拼接','折带','两端浅贴'];
  let kind='joint', index=0, map, pending;
  function draw() {
    pending=null;
    let changed=0;
    const strength=Number(gain.value)/100;
    const table=Array.from({length:256},(_,v)=>Math.pow(v/150,strength));
    for (let i=0;i<original.data.length;i+=4) {
      const v=original.data[i];
      blend.data[i]=blend.data[i+1]=blend.data[i+2]=Math.round(v*table[map[i]]);
      blend.data[i+3]=diff.data[i+3]=255;
      const hit=blend.data[i]!==v;
      if (hit) changed++;
      diff.data[i]=diff.data[i+1]=diff.data[i+2]=hit ? 255 : 0;
    }
    view.putImageData(blend,0,0);
    mask.putImageData(diff,0,0);
    byId('changed-count').textContent=changed.toLocaleString('en-US')+' px';
  }
  function update() {
    map=readField(kind,index);
    byId('sample-first').dataset.style=kind==='joint' ? styles[index] : '胶滴';
    byId('field-no').textContent='0'+(index+1)+' / 0'+fields[kind].length;
    for (const b of types) b.setAttribute('aria-pressed',String(b.dataset.field===kind));
    draw();
  }
  function showChange() {
    byId('gain-value').textContent=(Number(gain.value)/100).toFixed(2)+' ×';
    if (!pending) pending=requestAnimationFrame(draw);
  }
  types.forEach(b=>{
    b.disabled=false;
    b.addEventListener('click',()=>{kind=b.dataset.field; index=0; update();});
  });
  gain.disabled=cycle.disabled=false;
  gain.addEventListener('input',showChange);
  cycle.addEventListener('click',()=>{index=(index+1)%fields[kind].length; update();});
  update();
}
