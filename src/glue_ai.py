"""GPU glue generation with the same image, ROI and annotation contract as engine."""
import base64
import json
import os
from pathlib import Path
import subprocess
import sys

import numpy as np
from PIL import Image

from engine import SCHEMA, VERSION, SynthesisError, choice_stream, pixel_roi
from resource_paths import RESOURCE_ROOT
from glue_library import LOCAL, MODULE, WEIGHTS, bounded_read, ready
from glue_contract import validate_weights

INITIAL = (Path(sys.executable).parent.parent if getattr(sys,'frozen',False) else RESOURCE_ROOT/'outputs')/'initial'
DEFAULT_PYTHON = os.getenv('VA_CUDA_PYTHON','')


def worker_args(python,script):
    if not Path(python).is_file():
        raise SynthesisError('请在「训练与监看」中选择装有 CUDA 版 PyTorch 的 python.exe。')
    if script not in ('infer.py','train.py') or not ready():
        raise SynthesisError('请先在系统设置中下载或修复 AI 模块。')
    return [str(Path(python).resolve()),'-I','-B','-X','utf8',str(MODULE/script)]


class GlueJob:
    def __init__(self,python,weights,side,gain):
        self.python,self.weights,self.side,self.gain=python,Path(weights),side,gain
        self.proc=None

    def __enter__(self):
        if not 8<=self.side<=1024 or not .1<=self.gain<=3:
            raise SynthesisError('胶滴窗口或浓度超出允许范围。')
        raw=bounded_read(self.weights)
        self.digest=validate_weights(raw)
        self.proc=subprocess.Popen(worker_args(self.python,'infer.py'),
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        try:
            self.device=self.ask(base64.b64encode(raw))['device']
        except BaseException:
            self.close()
            raise
        return self

    def ask(self,payload):
        self.proc.stdin.write(payload+b'\n')
        self.proc.stdin.flush()
        line=self.proc.stdout.readline()
        if not line:
            raise RuntimeError('GPU 进程异常退出，请检查 PyTorch、驱动和显存。')
        data=json.loads(line)
        if 'error' in data:
            raise RuntimeError('GPU 推理失败：'+data['error'])
        return data

    def close(self):
        if self.proc:
            try:
                self.proc.stdin.close()
                self.proc.wait(timeout=4)
            except (OSError,subprocess.TimeoutExpired):
                self.proc.kill()
                self.proc.wait()
            finally:
                self.proc.stdout.close()
                self.proc=None

    def __exit__(self,*args):
        self.close()

    def config(self):
        return dict(mode='ai-glue-v1',model_sha256=self.digest,device=self.device,
                    window_px=self.side,strength=self.gain,flow_steps=20)

    def allowed(self,base,s):
        boxes=[pixel_roi(base.size,r) for r in (s.rois or [s.roi])]
        valid=[i for i,(l,t,r,b) in enumerate(boxes) if min(r-l,b-t)>=self.side]
        if not valid:
            raise SynthesisError(f'生成窗口 {self.side} px 放不进范围，请缩小窗口或扩大框选区域。')
        return boxes,valid

    def make(self,base,s,seed):
        boxes,valid=self.allowed(base,s)
        rng=choice_stream(seed,'ai-glue')
        idx=rng.choice(valid)
        l,t,r,b=boxes[idx]
        side=self.side
        x,y=rng.randint(l,r-side),rng.randint(t,b-side)
        rect=(x,y,x+side,y+side)
        data=self.ask(json.dumps([seed,side]).encode())
        z=np.frombuffer(base64.b64decode(data['field']),dtype='<f4').reshape(side,side)
        if not np.isfinite(z).all():
            raise RuntimeError('模型输出异常，请检查模型权重。')
        a=np.asarray(base.crop(rect))
        factor=np.exp(-self.gain*z)
        result=np.rint(a*(factor if a.ndim==2 else factor[:,:,None])).astype('uint8')
        changed=result!=a
        if changed.ndim==3:
            changed=changed.any(axis=2)
        if not changed.any():
            raise SynthesisError('指定区域没有可见变化，请调整浓度或避开全黑背景。')
        output=base.copy()
        output.paste(Image.fromarray(result),(x,y))
        mask=Image.new('L',base.size)
        mask.paste(Image.fromarray(changed.astype('uint8')*255),(x,y))
        record=dict(schema=SCHEMA,tool_version=VERSION,synthetic=True,class_name=s.class_name,
                    image_size=list(base.size),image_mode=base.mode,seed=seed,**self.config(),
                    placement_xyxy=list(rect),bbox_xyxy=list(mask.getbbox()),bbox_convention='zero_based_half_open',
                    allowed_roi_xyxy=list(boxes[idx]),allowed_rois_xyxy=boxes,selected_roi_index=idx,
                    changed_pixel_count=int(changed.sum()),peak_mib=data['peak_mib'],
                    mask_definition='255 = pixel changed after 8-bit quantization; 0 = unchanged')
        return output,mask,record
