"""Render a dark web splice from the GPU's low-resolution optical-density field.

The model supplies the broad shading and part of the edge profile. The tape
geometry is explicit so a pale prediction cannot dissolve the splice boundary.
Coordinates are in the horizontal window. Rotate only after rendering.
"""
import numpy as np
from PIL import Image


STYLES = {
    'mixed': '混合形态',
    'strip': '连续整带',
    'lap': '错位搭接',
    'splice': '斜缝拼接',
    'fold': '折带',
    'tabs': '两端浅贴',
    'raw': '原始模型',
}
SHAPES = tuple(key for key in STYLES if key not in ('mixed', 'raw'))
DEFAULT_DARKNESS = 64


def resolve_style(style, seed, start_seed=0):
    if style not in STYLES:
        raise ValueError('未知的接头形态。')
    if style != 'mixed':
        return style
    # Shuffle once per group, independently of GPU sampling and placement.
    # A boundary swap avoids consecutive duplicates at the join of two groups.
    if seed < start_seed:  # The engine may supply a separately derived retry seed.
        start_seed = 0
    group, index = divmod(seed-start_seed, len(SHAPES))

    def order(key):
        return np.random.default_rng([key, start_seed, 851]).permutation(len(SHAPES))

    sequence = order(group)
    if group and sequence[0] == order(group-1)[-1]:
        sequence[0], sequence[1] = sequence[1], sequence[0]
    return SHAPES[sequence[index]]


def _grain(rng, w, h, sx, sy):
    grid = rng.standard_normal((max(2, h//sy), max(2, w//sx)), dtype=np.float32)
    return np.asarray(Image.fromarray(grid).resize((w, h), Image.Resampling.BILINEAR))


def _edge(distance, softness):
    # Positive inside. No Gaussian tails outside the narrow transition zone.
    p = np.clip(distance/softness + .5, 0, 1)
    return p*p*(3 - 2*p)


def transmission(depth, seed, style, darkness, *, span=False):
    """Return per-pixel transmission. A value of one leaves the OK image intact."""
    if not 1 <= darkness <= 95 or style not in SHAPES:
        raise ValueError('接头黑度或形态无效。')
    h, w = depth.shape
    rng = np.random.default_rng([seed, 851, 1])
    u = rng.uniform
    x = np.arange(w, dtype=np.float32)[None, :] + .5
    y = np.arange(h, dtype=np.float32)[:, None] + .5
    t = x / w
    # Ignore the worker's faded margins when estimating contrast. Retain
    # predicted density differences, including lighter patches within the tape.
    core = depth[h//5:h-h//5, w//10:w-w//10]
    mid = float(np.median(core))
    scale = max(.09, float(np.std(core))*1.6)
    shade = np.tanh((depth-mid)/scale)
    profile = np.mean(shade, axis=0, keepdims=True)
    pitch = u(-.19,.19)
    bow = u(-.10,.10)
    phase = u(0,2*np.pi)
    axis = .5 + pitch*(t-.5) + bow*(4*t*(1-t)-.5)
    axis += .024*profile + .011*np.sin(2*np.pi*t+phase)
    half = u(.285,.404) + .018*profile + u(-.045,.045)*(t-.5)
    cut = u(.32,.68)
    slope = float(rng.choice([-1.,1.]))*u(.16,.69)
    seam = x - w*cut - slope*(y-h*.5)
    edge = u(.85,1.65) * min(2.,max(1.,h/68))
    if style == 'lap':
        # Two strips overlap at a slanted join. Shift the centre on either side.
        overlap = u(.24,.65)*h
        offset = float(rng.choice([-1.,1.]))*u(.12,.24)
        half = .29 + .014*profile
        axis = .5 + .45*(axis-.5)
        left = _edge(half*h - abs(y-(axis-offset/2)*h),edge)*_edge(overlap/2-seam,edge)
        right = _edge(half*h - abs(y-(axis+offset/2)*h),edge)*_edge(overlap/2+seam,edge)
        alpha = np.maximum(left,right)
        shade = shade + .55*(right-left) + 3*left*right
    else:
        if style == 'fold':
            # Project a bent strip into two tapered runs joined at the crease.
            side = float(rng.choice([-1.,1.]))
            ramp = np.where(t<cut, t/cut, (1-t)/(1-cut))
            axis = .5 + .32*(axis-.5) + side*.38*(ramp-.5)
            half = .14 + .125*ramp + .012*profile
            shade = shade + 1.25*np.tanh(seam/max(1.,.045*h))
        axis = np.clip(axis, half+.006, 1-half-.006)
        wobble = _grain(rng,w,2,4,1)*min(1.5,h*.009)
        top = (axis-half)*h + wobble[:1]
        bottom = (axis+half)*h + wobble[1:]
        alpha = _edge(np.minimum(y-top,bottom-y),edge)
        if style == 'splice':
            # A lighter joining patch at a diagonal. Sometimes leave a narrow gap.
            gap = h*u(.07,.48)
            if w/h < 4:
                gap = min(w*.33,h*u(.28,.65))
            inside = _edge(gap/2-abs(seam),edge)
            alpha *= 1-u(.67,1.)*inside
            shade = shade + .64*np.sign(seam)
        elif style == 'tabs':
            start, end = w*u(.07,.21), w*u(.79,.94)
            tab = _edge(np.minimum(x-start,end-x)+u(-.14,.14)*(y-h*.5),edge)
            alpha *= .22 + .78*tab
    if not span:
        # A free strip has cut ends. A spanning strip runs out to the ROI edges.
        left, right = u(.0,.075,2)*w
        skew = u(-.29,.29,2).astype(np.float32)
        ends = np.minimum(x-left+skew[0]*(y-h*.5),w-x-right+skew[1]*(y-h*.5))
        alpha *= _edge(ends,edge)

    # Fine and coarse variations are applied within the physical support only.
    # Use one factor per pixel across all channels to retain RGB substrate colour.
    texture = .074*_grain(rng,w,h,4,8) + .036*_grain(rng,w,h,2,3)
    texture += .032*rng.standard_normal((h,w),dtype=np.float32)
    level = float(-np.log1p(-darkness/100))
    optical = level*np.clip(1 + .16*shade + texture + u(-.115,.115), .42, 2.0)
    return (1 - alpha*(-np.expm1(-optical))).astype(np.float32)
