"""Isolated CUDA worker. Receive seeds, send only local optical depth arrays."""
import base64
import json
import sys
from pathlib import Path

def reply(**record):
    print(json.dumps(record),flush=True)

def main():
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    import torch
    from safetensors.torch import load
    from model import Flow, generate, attenuation
    if not torch.cuda.is_available():
        raise RuntimeError("当前环境不支持 CUDA。请在训练面板选择 GPU 版 PyTorch 环境。")
    # Receive the exact verified weight bytes used for this batch.
    weights=base64.b64decode(sys.stdin.buffer.readline(),validate=False)
    tensors=load(weights)
    joint=tensors['coords'].shape[-1] == 64
    net=Flow(joint=joint)
    net.load_state_dict(tensors,strict=True)
    net.to('cuda').eval()
    reply(device=torch.cuda.get_device_name())
    with torch.inference_mode():
        for line in sys.stdin.buffer:
            seed,side=json.loads(line)
            if joint:
                if not (isinstance(side,list) and len(side)==2 and 8<=side[0]<=1024
                        and 2*side[0]<=side[1]<=8192):
                    raise ValueError('接头尺寸超出范围。')
            elif not 8<=side<=1024:
                raise ValueError('生成窗口需要 8 到 1024 像素。')
            z=attenuation(generate(net,seed,1),side)[0,0].cpu().numpy()
            reply(field=base64.b64encode(z.tobytes()).decode('ascii'),
                  peak_mib=round(torch.cuda.max_memory_allocated()/2**20,2))

if __name__=='__main__':
    try:
        main()
    except Exception as exc:
        reply(error=str(exc))
        sys.exit(1)
