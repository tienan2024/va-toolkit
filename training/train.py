"""Train a single-category field generator. All outputs are local."""
import argparse, base64, json, time, os
from pathlib import Path
import numpy as np
import torch
from safetensors.torch import save_file,load_file
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from samples import regions
from model import Flow,augment,field,generate,attenuation

def pack(a):
    return dict(w=a.shape[1],h=a.shape[0],data=base64.b64encode(a.astype(np.uint8).tobytes()).decode())

def write(folder,stats):
    tmp=folder/'state.tmp'
    tmp.write_text(json.dumps(stats),encoding='utf8')
    for attempt in range(10):
        try:
            os.replace(tmp,folder/'state.json')
            return
        except PermissionError:
            time.sleep(.05)
    raise PermissionError(tmp)

def run(src,steps,folder):
    torch.manual_seed(901)
    torch.set_num_threads(4)
    torch.backends.cudnn.allow_tf32=True
    if not torch.cuda.is_available():
        raise RuntimeError("未检测到 CUDA，请选择已安装 GPU 版 PyTorch 的 Python。")
    device='cuda'
    rows=list(regions(src))
    groups=list(dict.fromkeys(r['group'] for r in rows))
    if len(groups)<2:
        raise ValueError('至少需要两张不同原图，均含有效的「胶滴」多边形和同名 XML。')
    rng=np.random.default_rng(901)
    held=set(rng.choice(groups,max(1,round(len(groups)*.2)),replace=False))
    for r in rows:
        r['split']='val' if r['group'] in held else 'train'
    train,val=[torch.stack([field(r) for r in rows if r['split']==tag]).to(device) for tag in ['train','val']]
    print('train',len(train),'val',len(val),flush=True)
    net=Flow().to(device)
    opt=torch.optim.AdamW(net.parameters(),lr=.0014)
    sched=torch.optim.lr_scheduler.CosineAnnealingLR(opt,steps,eta_min=.00007)
    folder.mkdir(exist_ok=True,parents=True)
    details=[{k:r[k] for k in ['id','file','group','center','split']} for r in rows]
    (folder/'split.json').write_text(json.dumps(details,ensure_ascii=False,indent=2),encoding='utf8')
    samples=[dict(id=r['id'],split=r['split'],crop=pack(r['crop']),mask=pack(r['mask'])) for r in rows]
    (folder/'samples.json').write_text(json.dumps(samples),encoding='utf8')
    info=dict(device=torch.cuda.get_device_name() if device=='cuda' else 'CPU',steps=steps,
              params=sum(p.numel() for p in net.parameters()),train=len(train),val=len(val),
              history=[],snapshots=[],status='running',best=0,seed=1234)
    # Fixed evaluation noise and interpolation times for both splits
    def trial(bank):
        y=bank.repeat(8,1,1,1)
        t=torch.linspace(.05,.925,8,device=device).repeat_interleave(len(bank))[:,None,None,None]
        return torch.lerp(torch.randn_like(y),y,t),t,y
    tests=[trial(d) for d in (train,val)]
    def loss(pred,y):
        return ((pred-y).square()*(1+3*y[:,:1])).mean()
    best=float('inf')
    start=time.perf_counter()
    def record(step):
        nonlocal best
        with torch.no_grad():
            tr,va=[loss(net(x,t),y).item() for x,t,y in tests]
            if not np.isfinite(va+tr):raise ValueError('Non-finite loss')
            if step and va<best:
                best=va
                info['best']=step
                save_file(net.state_dict(),str(folder/'glue.safetensors'))
            if step%max(50,steps//12)==0 or step==steps:
                maps=attenuation(generate(net,info['seed']),96).cpu().numpy()[:,0]
                info['snapshots'].append(dict(step=step,maps=[pack(np.rint(m*255)) for m in maps]))
            info['history'].append(dict(step=step,train=tr,val=va))
            info['seconds']=round(time.perf_counter()-start,2)
            info['peak']=round(torch.cuda.max_memory_allocated()/2**20,1) if device=='cuda' else 0
            write(folder,info)
            if step%200==0: print(step,round(tr,5),round(va,5),info['seconds'],flush=True)
    try:
        record(0)
        for i in range(1,steps+1):
            y=augment(train,48)
            t=torch.rand(len(y),1,1,1,device=device)
            x=torch.lerp(torch.randn_like(y),y,t)
            score=loss(net(x,t),y)
            opt.zero_grad(set_to_none=True)
            score.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(),1.)
            opt.step()
            sched.step()
            if i%50==0 or i==steps:record(i)
        net.load_state_dict(load_file(str(folder/'glue.safetensors'),device=device))
        net.eval()
        maps=attenuation(generate(net,info['seed']),96).cpu().numpy()[:,0]
        info['chosen']=[pack(np.rint(m*255)) for m in maps]
        info['status']='done'
        print('Best step',info['best'],'peak allocated MiB',info['peak'],flush=True)
    except BaseException:
        info['status']='stopped'
        raise
    finally:
        write(folder,info)
        (folder/'metrics.json').write_text(json.dumps({k:v for k,v in info.items() if k not in ('snapshots','chosen')},indent=2))
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('src',type=Path)
    p.add_argument('--steps',type=int,default=2400)
    p.add_argument('--out',type=Path,required=True)
    args=p.parse_args()
    run(args.src,args.steps,args.out)
