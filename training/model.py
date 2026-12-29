"""Small flow matching model for local adhesive attenuation, no pretrained weights."""
import math
import torch
from torch import nn
import torch.nn.functional as F
def tensor(a):
    return torch.tensor(a,dtype=torch.float32)[None,None]/255

def field(r):
    # Estimate missing background with normalized convolution outside all annotations.
    def norm(a):
        return F.interpolate(tensor(a),size=(64,64),mode='bilinear',align_corners=False,antialias=True)
    source,mask,exclude=map(norm,(r['crop'],r['mask'],r['avoid']))
    axis=torch.arange(64).float()
    k=torch.exp(-.5*((axis[:,None]-axis)/7)**2)
    valid=1-F.max_pool2d(torch.maximum(mask,exclude),5,1,2)
    bg=(k@(valid*source)@k.T)/(k@valid@k.T).clamp_min(.001)
    depth=((bg+.004)/(source+.004)).log().clamp(0,.65)
    # Soften uncertain labels without imposing a hard polygon on the generated edge.
    soft=F.avg_pool2d(F.max_pool2d(mask,5,1,2),9,1,4)
    depth=F.avg_pool2d(depth*soft*(1-exclude),3,1,1)
    return F.avg_pool2d(torch.cat([mask,depth/.20],1),2)[0]

def joint_field(row):
    """Two channels: normalized strip mask and signed optical density.

    Estimate a different background for each column from the bands above and
    below the splice. This keeps printed substrate detail out of the target.
    """
    def norm(a):
        return F.interpolate(tensor(a), size=(64,64), mode='bilinear',
                             align_corners=False, antialias=True)
    src, mask, avoid = map(norm, (row['crop'], row['mask'], row['avoid']))
    valid = (torch.maximum(mask, avoid) < .05).float()
    def reference(section):
        values = src[:, :, section]
        weight = valid[:, :, section]
        mean = (values*weight).sum(2, keepdim=True) / weight.sum(2, keepdim=True).clamp_min(1)
        return torch.where(weight.sum(2, keepdim=True) > 1, mean, values.mean(2, keepdim=True))
    ramp = torch.linspace(0, 1, 32).view(1, 1, -1, 1)
    background = torch.lerp(reference(slice(0,14)), reference(slice(50,64)), ramp)
    shape = mask[:,:,16:48]
    density = ((background + .012)/(src[:,:,16:48]+.012)).log().clamp(-.7,1.2)
    density = F.avg_pool2d(density * shape * (1-avoid[:,:,16:48]),3,1,1)
    return torch.cat((shape, density/.38),1)[0]


class Flow(nn.Module):
    def __init__(self, joint=False):
        super().__init__()
        def block(a,b,stride=1):
            return nn.Sequential(nn.Conv2d(a,b,3,stride,1),nn.GroupNorm(4,b),nn.SiLU(),
                                 nn.Conv2d(b,b,3,1,1),nn.GroupNorm(4,b),nn.SiLU())
        self.start=block(5,16)
        self.down=block(16,32,2)
        self.low=block(32,48,2)
        self.up=block(80,32)
        self.final=nn.Sequential(block(48,16),nn.Conv2d(16,2,3,1,1))
        xy=torch.linspace(-1,1,32)
        self.register_buffer('coords',torch.stack(torch.meshgrid(xy,torch.linspace(-1,1,64) if joint else xy,indexing='ij'))[None])
    def forward(self,x,t):
        a=self.start(torch.cat([x,self.coords.expand(len(x),-1,-1,-1),t.expand(-1,1,*x.shape[-2:])],1))
        b=self.down(a)
        up=lambda y:F.interpolate(y,scale_factor=2,mode='nearest')
        c=self.up(torch.cat([b,up(self.low(b))],1))
        return self.final(torch.cat([a,up(c)],1))

def augment(bank,n):
    z=bank[torch.randint(len(bank),(n,),device=bank.device)]
    angle,scale,aspect,flip,gain=torch.rand(5,n,device=bank.device)
    if bank.shape[-1] == 64:
        # Flipping is valid for a strip. Full rotations turn a splice into a truncated blob.
        y = torch.where((flip < .5)[:,None,None,None], z.flip(-1), z)
        y = torch.where((angle < .5)[:,None,None,None], y.flip(-2), y)
        y[:,1] *= .9 + .2*gain[:,None,None]
        return y
    angle=angle*(2*math.pi)
    sx=(.86+.32*scale)*(.92+.16*aspect)
    sy=(.86+.32*scale)*torch.sign(flip-.5)
    a,b=angle.cos(),angle.sin()
    shift=torch.zeros_like(angle)
    transform=torch.stack([a*sx,-b*sx,shift,b*sy,a*sy,shift],1).view(n,2,3)
    grid=F.affine_grid(transform,z.size(),align_corners=False)
    y=F.grid_sample(z,grid,align_corners=False)
    y[:,1]*=(.85+.3*gain[:,None,None])
    return y

@torch.inference_mode()
def generate(net,seed,n=4,steps=20):
    device=net.coords.device
    gen=torch.Generator(device=device).manual_seed(seed)
    x=torch.randn(n,2,*net.coords.shape[-2:],device=device,generator=gen)
    for i in range(steps):
        t=torch.full((n,1,1,1),i/steps,device=device)
        # x1 prediction, integrated with v=(x1-x)/(1-t).
        x=x+(net(x,t)-x)/(steps-i)
    return x if x.shape[-1]==64 else x.clamp_min(0)

def attenuation(fields,side=128):
    shape,depth=fields.split(1,dim=1)
    gate=F.avg_pool2d(((shape-.18)/.45).clamp(0,1),3,1,1)
    if fields.shape[-1] == 64:
        # Soft edges hide the crop boundaries without fading the centre of the strip.
        gate = ((shape-.30)/.52).clamp(0,1)
        z = (depth*.38*gate).clamp(-.7,1.2)
        h,w = side
        z = F.interpolate(z,size=(h,w),mode='bicubic',align_corners=False)
        for axis, length in [(-2,h),(-1,w)]:
            pad = min(6, max(1, length//20))
            a = torch.arange(length, device=z.device)
            fade = (torch.minimum(a, length-1-a)/pad).clamp(0,1)
            z *= fade if axis == -1 else fade[:,None]
        return z.clamp(-.7,1.2)
    z=(depth*.2*gate).clamp(0,.65)
    return F.interpolate(z,size=(side,side),mode='bicubic',align_corners=False).clamp(0,.65)
