"""Local glue synthesis. The recipe never specifies a Python executable or a model path."""
from functools import lru_cache
from hashlib import sha256
import math
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image, ImageFilter

from resource_paths import RESOURCE_ROOT


def transmission(original, mask):
    """Use the NG outline only. Attenuate the actual background, including its fibers."""
    x0, y0, x1, y1 = mask.getbbox()
    radius = 0.18 * min(x1 - x0, y1 - y0)
    # Masks are tight crops. Extend with black so the blur doesn't replicate edge pixels.
    pad = math.ceil(3 * radius) + 2
    padded = Image.new("L", (mask.width + 2 * pad, mask.height + 2 * pad))
    padded.paste(mask, (pad, pad))
    soft = padded.filter(ImageFilter.GaussianBlur(radius))
    field = np.asarray(soft.crop((pad, pad, pad + mask.width, pad + mask.height)), np.float32)
    density = np.clip((field / 255 - .42) / .58, 0, 1) * (np.asarray(mask) > 0)
    if original.ndim == 3:
        density = density[..., None]
    return np.rint(original * np.exp(-.245 * density))


def local_runtime():
    """Only a local operator may opt into running a separate, trusted environment."""
    home = Path(os.environ.get("VA_GLUE_HOME", ""))
    if not home.is_absolute():
        raise RuntimeError("请先选择可信的本机胶滴模型目录，或改用「胶滴透光率」。")
    for item in (".venv/Scripts/python.exe", "sd15-inpaint/model_index.json",
                 "lora01/selected/adapter_config.json", "lora01/selected/adapter_model.safetensors"):
        if not (home / item).is_file():
            raise RuntimeError(f"胶滴运行环境缺少 {item}，请重新选择模型目录。")
    return home


@lru_cache(maxsize=2)
def _infer(home, adapter_digest, side, pixels, support, seed):
    """Cache a repeated preview or batch preflight. Keep torch out of the desktop process."""
    with TemporaryDirectory(prefix="va-glue-") as tmp:
        folder = Path(tmp)
        Image.frombytes("L", (side, side), pixels).save(folder / "base.png")
        Image.frombytes("L", (side, side), support).save(folder / "mask.png")
        worker = RESOURCE_ROOT / "assets" / "glue_worker.py"
        args = [str(home / ".venv/Scripts/python.exe"), "-I", "-X", "utf8", str(worker),
                str(home), str(folder), str(seed), adapter_digest]
        try:
            run = subprocess.run(args, cwd=tmp, capture_output=True, timeout=180,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("胶滴模型推理超时，请检查 GPU 使用情况。") from exc
        if run.returncode:
            tail = run.stderr.decode("utf-8", "replace").strip().splitlines()
            detail = tail[-1][:200] if tail else str(run.returncode)
            raise RuntimeError(f"本机胶滴 LoRA 未生成图片，{detail}")
        with Image.open(folder / "result.png") as out:
            if out.size != (side, side) or out.mode != "L":
                raise RuntimeError("胶滴模型返回的图像尺寸或颜色模式错误。")
            return out.copy()


def refine(base, rect, mask, initial, seed):
    """Provide square local context. Only the masked patch can return to the image."""
    if base.mode != "L":
        raise RuntimeError("胶滴 LoRA 仅适用于 8 位灰度图。彩色底图请用「胶滴透光率」。")
    home = local_runtime()
    if max(mask.size) > 1024:
        raise RuntimeError("胶滴 LoRA 适用于局部缺陷，请将素材缩小至 1024 像素以内。")
    side = min(1024, max(256, 3 * max(mask.size)))
    x0, y0, x1, y1 = rect
    left = max(0, min((x0 + x1 - side) // 2, base.width - side))
    top = max(0, min((y0 + y1 - side) // 2, base.height - side))
    area = base.crop((left, top, left + side, top + side))
    # Edge padding avoids black bands when the entire OK image is smaller than the crop.
    if min(base.size) < side:
        raw = np.asarray(base.crop((left, top, min(left + side, base.width), min(top + side, base.height))))
        area = Image.fromarray(np.pad(raw, ((0, side - raw.shape[0]), (0, side - raw.shape[1])), mode="edge"))
    xy = (x0 - left, y0 - top)
    area.paste(Image.fromarray(initial.astype(np.uint8)), xy)
    stencil = Image.new("L", area.size)
    stencil.paste(mask, xy)
    adapter = home / "lora01/selected/adapter_model.safetensors"
    digest = sha256(adapter.read_bytes()).hexdigest()
    out = _infer(home, digest, side, area.tobytes(), stencil.tobytes(), seed)
    tile = out.crop((*xy, x1 - left, y1 - top))
    return np.asarray(tile, np.float32), {"adapter_sha256": digest, "context_px": side,
                                         "steps": 34, "strength": .34, "guidance": 3.0}
