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
from glue_library import LOCAL, MODULE, WEIGHTS, bounded_read, active_module
from glue_contract import validate_weights, model_kind

INITIAL = (Path(sys.executable).parent.parent if getattr(sys,'frozen',False) else RESOURCE_ROOT/'outputs')/'initial'
DEFAULT_PYTHON = os.getenv('VA_CUDA_PYTHON','')


def worker_args(python,script):
    if not Path(python).is_file():
        raise SynthesisError('请在「训练与监看」中选择装有 CUDA 版 PyTorch 的 python.exe。')
    installed = active_module()
    if script not in ('infer.py','train.py','samples.py') or not installed:
        raise SynthesisError('请先在系统设置中下载或修复 AI 模块。')
    return [str(Path(python).resolve()),'-I','-B','-X','utf8',str(installed/script)]


class GlueJob:
    def __init__(self,python,weights,side,gain,*,kind='glue',length=512,vertical=False):
        self.kind = kind
        self.length = length
        self.vertical = vertical
        self.joint = kind == 'joint'
        self.python,self.weights,self.side,self.gain=python,Path(weights),side,gain
        self.proc=None

    def __enter__(self):
        if not 8<=self.side<=1024 or not .1<=self.gain<=3:
            raise SynthesisError('生成窗口或强度超出允许范围。')
        installed = active_module()
        if not installed or (self.joint and installed != MODULE):
            raise SynthesisError('请先离线安装 AI 模块 1.1.0。')
        source = installed / 'glue.safetensors' if self.weights == WEIGHTS else self.weights
        raw = bounded_read(source)
        if model_kind(raw) != self.kind:
            raise SynthesisError('模型类型不符，请重新选择胶滴或接头权重。')
        self.digest = validate_weights(raw)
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
        if self.joint:
            return dict(mode='ai-joint-v1',model_sha256=self.digest,device=self.device,
                        length_px=self.length,band_px=self.side,
                        orientation='vertical' if self.vertical else 'horizontal',
                        strength=self.gain,flow_steps=20)
        return dict(mode='ai-glue-v1',model_sha256=self.digest,device=self.device,
                    window_px=self.side,strength=self.gain,flow_steps=20)

    def dimensions(self):
        if not self.joint:
            return self.side, self.side
        if not 8 <= self.side <= 1024 or not 2*self.side <= self.length <= 8192:
            raise SynthesisError('接头长度应至少为带宽的 2 倍，最长 8192 px。')
        return (self.side, self.length) if self.vertical else (self.length, self.side)

    def allowed(self,base,s):
        width, height = self.dimensions()
        boxes=[pixel_roi(base.size,r) for r in (s.rois or [s.roi])]
        valid=[i for i,(l,t,r,b) in enumerate(boxes) if r-l >= width and b-t >= height]
        if not valid:
            raise SynthesisError(f'生成窗口 {width} × {height} px 放不进范围，请缩小窗口、调整方向或扩大选区。')
        return boxes,valid

    def make(self,base,s,seed):
        boxes,valid=self.allowed(base,s)
        rng=choice_stream(seed,'ai-glue')
        idx=rng.choice(valid)
        l,t,r,b=boxes[idx]
        width, height = self.dimensions()
        x,y = rng.randint(l,r-width),rng.randint(t,b-height)
        rect = (x,y,x+width,y+height)
        # The worker always generates a horizontal joint. Transpose once at placement.
        size = [self.side, self.length] if self.joint else self.side
        data = self.ask(json.dumps([seed,size]).encode())
        z = np.frombuffer(base64.b64decode(data['field']),dtype='<f4').reshape(self.side,-1)
        if z.shape != (self.side, self.length if self.joint else self.side):
            raise RuntimeError('GPU 返回的缺陷尺寸与请求不符。')
        if self.joint and self.vertical:
            z = z.T
        if not np.isfinite(z).all():
            raise RuntimeError('模型输出异常，请检查模型权重。')
        a=np.asarray(base.crop(rect))
        factor=np.exp(-self.gain*z)
        result=np.rint(a*(factor if a.ndim==2 else factor[:,:,None])).clip(0,255).astype('uint8')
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
