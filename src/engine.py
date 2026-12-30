"""Local, deterministic grayscale/RGB defect synthesis; no model or network required."""
from __future__ import annotations

import base64
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from io import BytesIO
import json
import math
from pathlib import Path
import random
import re
import shutil
from tempfile import NamedTemporaryFile, mkdtemp
from typing import Callable
import uuid

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from vt_file_menu import update_converted_annotations
from vt_xml import write_vt_xml
import glue_synthesis

VERSION = "8.5.1"
PRODUCT_NAME = "VA Toolkit"
PRODUCT_TITLE = PRODUCT_NAME + " · 视觉与自动化工具箱"
DEFAULT_OUTPUT_SUFFIX = "_制作缺陷"
MAX_OUTPUT_SUFFIX = 40
MAX_ROI_REGIONS = 64
MAX_TOTAL_SAMPLES = 100_000
SCHEMA = "vt-defect-lab/1"
MAX_PIXELS = 60_000_000
OVERSIZE_IMAGE = "图像超过 6000 万像素，请先裁成实际检测区域。"
MAX_RECIPE_BYTES = 340_000_000  # RGB PNG + L mask, base64 and JSON overhead.
Image.MAX_IMAGE_PIXELS = MAX_PIXELS


class SynthesisError(ValueError):
    pass


def open_image_header(path):
    """Open Pillow metadata without decoding pixels, using the same limit everywhere."""
    try:
        return Image.open(path)
    except Image.DecompressionBombError:
        raise SynthesisError(OVERSIZE_IMAGE) from None


def validate_image_header(source):
    if source.width * source.height > MAX_PIXELS:
        raise SynthesisError(OVERSIZE_IMAGE)
    if 'transparency' in source.info:
        raise SynthesisError("暂不支持透明图像，请先明确合成背景并保存为 L 或 RGB 副本。")
    if source.mode not in ('L', 'RGB', 'P'):
        raise SynthesisError(f"需要 8 位灰度 L 或每通道 8 位 RGB 图，当前为 {source.mode}。请先明确转换副本。")


def load_image(path: str | Path) -> Image.Image:
    """Preserve L/RGB; expand indexed images without discarding color or alpha."""
    with open_image_header(path) as source:
        validate_image_header(source)
        source.load()
        if source.mode == "P":
            rgb = np.asarray(source.convert("RGB"))
            if not (np.array_equal(rgb[..., 0], rgb[..., 1]) and
                    np.array_equal(rgb[..., 1], rgb[..., 2])):
                return source.convert("RGB")
            return source.convert("L")
        return source.copy()


def load_gray(path: str | Path) -> Image.Image:
    """Compatibility helper for callers that explicitly require grayscale."""
    image = load_image(path)
    if image.mode != "L":
        raise SynthesisError("此调用需要 8 位灰度图，当前为 RGB。")
    return image


@dataclass
class Asset:
    pixels: Image.Image
    mask: Image.Image
    reference_gray: float
    provenance: dict
    reference_rgb: tuple[float, float, float] | None = None


def extract_asset(image: Image.Image, points: list[tuple[float, float]],
                  source: str = "") -> Asset:
    if image.mode not in ("L", "RGB"):
        raise SynthesisError("缺陷素材需要 8 位灰度 L 或每通道 8 位 RGB 图。")
    if len(points) < 3:
        raise SynthesisError("请先画矩形，或至少点击三个顶点完成多边形。")
    if not all(math.isfinite(float(v)) for p in points for v in p):
        raise SynthesisError("选区坐标无效。")
    xy = [(max(0.0, min(float(x), image.width)),
           max(0.0, min(float(y), image.height))) for x, y in points]
    left, top = math.floor(min(p[0] for p in xy)), math.floor(min(p[1] for p in xy))
    right, bottom = math.ceil(max(p[0] for p in xy)), math.ceil(max(p[1] for p in xy))
    if right - left < 3 or bottom - top < 3:
        raise SynthesisError("缺陷选区过小，请重新圈选。")
    patch = image.crop((left, top, right, bottom))
    mask = Image.new("L", patch.size)
    ImageDraw.Draw(mask).polygon([(x-left, y-top) for x, y in xy], fill=255)
    if np.count_nonzero(np.asarray(mask)) < 4:
        raise SynthesisError("选区没有有效面积，请重新圈选。")
    reference, reference_rgb = _estimate_reference(image, patch, (left, top, right, bottom))
    return Asset(patch, mask, reference, {
        "source_ng": str(source), "source_size": list(image.size),
        "source_mode": image.mode,
        "source_polygon_xy": [[round(x, 3), round(y, 3)] for x, y in xy],
        "source_bbox_xyxy": [left, top, right, bottom],
    }, reference_rgb)


def _estimate_reference(image, patch, box):
    left, top, right, bottom = box
    margin = max(8, round(max(patch.size) * 0.12))
    context = (max(0, left-margin), max(0, top-margin),
               min(image.width, right+margin), min(image.height, bottom+margin))
    surrounding = np.asarray(image.crop(context))
    outside = np.ones(surrounding.shape[:2], dtype=bool)
    outside[top-context[1]:bottom-context[1], left-context[0]:right-context[0]] = False
    reference_rgb = None
    if image.mode == "RGB":
        samples = surrounding[outside] if outside.any() else np.asarray(patch).reshape(-1, 3)
        reference_rgb = tuple(float(max(1, v)) for v in np.percentile(samples, 65 if outside.any() else 90, axis=0))
        # Keep the old scalar field meaningful for the shared UI/manual override.
        gray_context = np.asarray(image.crop(context).convert("L"))
        gray_patch = np.asarray(patch.convert("L"))
        reference = float(np.percentile(gray_context[outside], 65)) if outside.any() else float(np.percentile(gray_patch, 90))
    else:
        reference = float(np.percentile(surrounding[outside], 65)) if outside.any() else float(np.percentile(np.asarray(patch), 90))
    return max(1.0, reference), reference_rgb


def convert_color_copies(items, mode, output_folder):
    """Convert imported images and their existing annotations as one set."""
    if mode not in ("L", "RGB"):
        raise SynthesisError("转换目标须为 8 位灰度或 24 位 RGB。")
    output = None
    converted_items = []
    annotation_pairs = []
    try:
        for row, path, asset in items:
            source = Path(path).resolve()
            try:
                original = load_image(source)
                if asset is not None and (list(original.size) != asset.provenance.get("source_size")
                                          or original.mode != asset.pixels.mode):
                    raise SynthesisError("原图尺寸或格式与已圈选素材不一致，请重新导入并圈选。")
                if original.mode == mode:
                    continue
                if output is None:
                    output = Path(mkdtemp(prefix=f"VT-{mode}-", dir=Path(output_folder).resolve()))
                target = output / f"{row + 1:04d}_{source.stem[:80]}.bmp"
                converted = original.convert(mode)
                if asset is not None:
                    box = tuple(asset.provenance["source_bbox_xyxy"])
                    patch = asset.pixels.convert(mode)
                    reference, reference_rgb = _estimate_reference(converted, patch, box)
                    provenance = dict(asset.provenance, source_ng=str(target), source_mode=mode,
                                      original_source_ng=asset.provenance.get("original_source_ng", str(source)),
                                      original_source_mode=asset.provenance.get("original_source_mode", original.mode))
                    asset = replace(asset, pixels=patch, reference_gray=reference,
                                    reference_rgb=reference_rgb, provenance=provenance)
                converted.save(target, format="BMP")
                xml = source.with_suffix(".xml")
                if xml.is_file():
                    shutil.copyfile(xml, target.with_suffix(".xml"))
                    annotation_pairs.append((source, target))
                converted_items.append((row, str(target), asset))
            except (OSError, ValueError, KeyError, TypeError) as exc:
                raise SynthesisError(f"「{source.name}」转换失败：{exc}") from exc
        if annotation_pairs:
            try:
                update_converted_annotations(annotation_pairs, output)
            except (OSError, ValueError) as exc:
                raise SynthesisError(f"无法同步转换后的 VT 标注：{exc}") from exc
    except BaseException:
        if output is not None:
            shutil.rmtree(output, ignore_errors=True)
        raise
    return converted_items


@dataclass
class Settings:
    mode: str = "darken"
    scale_min: float = 0.65
    scale_max: float = 1.10
    rotation: float = 12.0
    strength_min: float = 0.55
    strength_max: float = 0.95
    feather: float = 6.0
    reference_gray: float = 0.0  # zero = use donor context estimate
    samples_per_ok: int = 5
    seed: int = 20261026
    class_name: str = "脏污"
    roi: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0)
    total_samples: int = 0  # zero preserves the original per-OK count policy
    rois: tuple = ()  # Empty preserves legacy single-roi behavior.
    export_vt_xml: bool = True
    output_suffix: str = DEFAULT_OUTPUT_SUFFIX

    def validate(self):
        if type(self.export_vt_xml) is not bool:
            raise SynthesisError('VT XML导出选项须为布尔值。')
        normalize_output_suffix(self.output_suffix)
        if self.mode not in ("darken", "texture", "transmission", "glue_lora"):
            raise SynthesisError("不支持的合成方式。")
        numeric = [self.scale_min, self.scale_max, self.rotation, self.strength_min,
                   self.strength_max, self.feather, self.reference_gray, *self.roi]
        if not all(isinstance(n, (int, float)) and math.isfinite(n) for n in numeric):
            raise SynthesisError("参数必须为有限数值。")
        if not 0.02 <= self.scale_min <= self.scale_max <= 5:
            raise SynthesisError("缩放范围须满足 0.02 ≤ 最小值 ≤ 最大值 ≤ 5。")
        if not 0 < self.strength_min <= self.strength_max <= 1:
            raise SynthesisError("强度范围须满足 0 < 最小值 ≤ 最大值 ≤ 1。")
        if not 0 <= self.rotation <= 180 or not 0 <= self.feather <= 100:
            raise SynthesisError("旋转应为 0～180 度，羽化应为 0～100 像素。")
        if not 0 <= self.reference_gray <= 255:
            raise SynthesisError("背景灰度应为 0（自动）或 1～255。")
        if type(self.samples_per_ok) is not int or not 1 <= self.samples_per_ok <= 1000:
            raise SynthesisError("每张底图生成数量须为 1～1000 的整数。")
        if type(self.total_samples) is not int or not 0 <= self.total_samples <= MAX_TOTAL_SAMPLES:
            raise SynthesisError("本批总数应为1～100000的整数；0表示使用每张OK数量。")
        if type(self.seed) is not int or not 0 <= self.seed <= 2_147_483_647:
            raise SynthesisError("随机种子应为 0～2147483647 的整数。")
        if not isinstance(self.class_name, str) or not self.class_name.strip() or len(self.class_name) > 80:
            raise SynthesisError("请填写不超过 80 字的缺陷类别。")
        if self.export_vt_xml and any(ord(c)<32 for c in self.class_name):
            raise SynthesisError('VT XML类别名称不能包含控制字符。')
        if len(self.roi) != 4 or not 0 <= self.roi[0] < self.roi[2] <= 1 or not 0 <= self.roi[1] < self.roi[3] <= 1:
            raise SynthesisError("允许区域应为图像范围内的有效矩形。")
        if not isinstance(self.rois,(list,tuple)) or len(self.rois)>MAX_ROI_REGIONS:
            raise SynthesisError('每份素材最多设置64个允许范围。')
        for region in self.rois:
            if (not isinstance(region,(list,tuple)) or len(region)!=4 or
                    not all(isinstance(v,(int,float)) and math.isfinite(v) for v in region) or
                    not 0<=region[0]<region[2]<=1 or not 0<=region[1]<region[3]<=1):
                raise SynthesisError('多个允许范围须为0～1比例的有效矩形。')


def normalize_output_suffix(value: str) -> str:
    if not isinstance(value, str) or len(value) > MAX_OUTPUT_SUFFIX:
        raise SynthesisError(f"文件名后缀须为不超过 {MAX_OUTPUT_SUFFIX} 字的文本。")
    if re.search(r'[<>:"/\\|?*\x00-\x1f]', value):
        raise SynthesisError("文件名后缀不能含路径分隔符、Windows 文件名禁用字符或控制字符。")
    if not value.strip():
        return DEFAULT_OUTPUT_SUFFIX
    if value.endswith((" ", ".")):
        raise SynthesisError("文件名后缀不能以空格或句点结尾。")
    return value


def sample_output_paths(base_path: Path, sequence: int, settings: Settings) -> tuple[str, dict]:
    """Keep the BMP and every companion file on one common Windows-safe stem."""
    safe_stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", base_path.stem)[:80]
    suffix = normalize_output_suffix(settings.output_suffix)
    name = f"{safe_stem}_{sequence:06d}{suffix}"
    paths = {"image": f"images/{name}.bmp", "mask": f"masks/{name}.png",
             "annotation": f"annotations/{name}.json"}
    if settings.export_vt_xml:
        paths["vt_xml"] = f"images/{name}.xml"
    return name, paths


def generation_counts(num_ok: int, settings: Settings) -> list[int]:
    settings.validate()
    if type(num_ok) is not int or num_ok < 1:
        raise SynthesisError("请先导入至少一张真实OK底图。")
    if settings.total_samples:
        quotient,remainder=divmod(settings.total_samples,num_ok)
        return [quotient+(i<remainder) for i in range(num_ok)]
    return [settings.samples_per_ok]*num_ok


def settings_payload(settings: Settings):
    data=asdict(settings)
    if not settings.total_samples:
        data.pop('total_samples')  # Per-OK recipes keep the original Settings fields.
    if not settings.rois:
        data.pop('rois')
    if settings.export_vt_xml:
        data.pop('export_vt_xml')
    suffix = normalize_output_suffix(settings.output_suffix)
    if suffix == DEFAULT_OUTPUT_SUFFIX:
        data.pop('output_suffix')
    else:
        data['output_suffix'] = suffix
    return data


def pixel_roi(size: tuple[int, int], roi) -> tuple[int, int, int, int]:
    w, h = size
    return (math.floor(roi[0]*w), math.floor(roi[1]*h),
            math.ceil(roi[2]*w), math.ceil(roi[3]*h))


def _feather(mask: Image.Image, radius: float) -> np.ndarray:
    hard = np.asarray(mask, dtype=np.float32) / 255
    if radius == 0:
        return hard
    # Padding prevents Pillow's edge extension from leaving hard rectangular seams.
    pad = math.ceil(radius * 3) + 2
    padded = Image.new("L", (mask.width+2*pad, mask.height+2*pad))
    padded.paste(mask, (pad, pad))
    blurred = padded.filter(ImageFilter.GaussianBlur(radius)).crop((pad, pad, pad+mask.width, pad+mask.height))
    soft = np.clip((np.asarray(blurred, dtype=np.float32)/255 - 0.5)*2, 0, 1)
    return soft * hard


def choice_stream(seed: int, purpose: str) -> random.Random:
    """Generator for one choice in a sample ('donor', 'roi'), independent of the placement draws.

    Placement (scale, angle, strength, position) draws from random.Random(seed). Before 7.21.0 the donor
    and range shuffles reused that same seed, so the pick fixed the scale range: two donors with two
    ranges each only ever produced two of the four pairs. Python seeds str values through SHA-512, so
    these sequences repeat across runs and do not depend on PYTHONHASHSEED.
    """
    return random.Random(f'{seed}:{purpose}')


SAMPLE_RETRIES = 4


def with_retries(make, seed: int):
    """Run make(seed); if it raises SynthesisError, try up to SAMPLE_RETRIES seeds derived from seed.

    Before 7.21.0 one sample whose 80 draws all missed the range ended the whole batch, and a rerun with the
    same seed failed at the same sample again. The derived seeds are fixed for a given sample seed, so a
    batch stays repeatable. record["seed"] is the seed actually used; a retried record also carries
    sample_seed and seed_retries. When every seed fails, the first error is raised unchanged.
    """
    first = None
    for attempt in range(SAMPLE_RETRIES + 1):
        candidate = seed if attempt == 0 else choice_stream(seed, f'retry{attempt}').randrange(2_147_483_648)
        try:
            output, mask, record = make(candidate)
        except SynthesisError as exc:
            first = first or exc
            continue
        if attempt:
            record.update(sample_seed=seed, seed_retries=attempt)
        return output, mask, record
    raise first


def synthesize(base: Image.Image, asset: Asset, settings: Settings, seed: int):
    settings.validate()
    if settings.rois:
        order=list(enumerate(settings.rois));choice_stream(seed,'roi').shuffle(order)
        last_error=None
        for index,region in order:
            try:
                output,mask,record=synthesize(base,asset,replace(settings,roi=tuple(region),rois=()),seed)
            except SynthesisError as exc:
                last_error=exc;continue
            record.update(allowed_rois_xyxy=[list(pixel_roi(base.size,r)) for r in settings.rois],selected_roi_index=index)
            return output,mask,record
        raise SynthesisError(f'所有允许范围均无法放置有效缺陷。最后原因：{last_error}')
    if base.mode not in ("L", "RGB") or asset.pixels.mode not in ("L", "RGB"):
        raise SynthesisError("底图和素材需要 8 位灰度 L 或每通道 8 位 RGB 图。")
    if base.mode != asset.pixels.mode:
        raise SynthesisError(f"OK 底图模式 {base.mode} 与 NG 素材模式 {asset.pixels.mode} 不一致。请使用相同颜色模式的 OK/NG 图，分批处理灰度与 RGB。")
    if asset.mask.mode != "L" or asset.pixels.size != asset.mask.size:
        raise SynthesisError("素材掩膜必须为 L 模式，且与素材尺寸匹配。")
    if not math.isfinite(asset.reference_gray) or not 1 <= asset.reference_gray <= 255:
        raise SynthesisError("素材背景灰度无效。")
    if asset.reference_rgb is not None and (asset.pixels.mode != "RGB" or len(asset.reference_rgb) != 3 or
            not all(math.isfinite(v) and 1 <= v <= 255 for v in asset.reference_rgb)):
        raise SynthesisError("素材 RGB 背景值无效。")
    rng = random.Random(seed)
    roi = pixel_roi(base.size, settings.roi)
    region_w, region_h = roi[2]-roi[0], roi[3]-roi[1]
    fit_found = mask_survived = feather_survived = donor_signal = False
    smallest_patch = None
    for _ in range(80):
        scale = rng.uniform(settings.scale_min, settings.scale_max)
        angle = rng.uniform(-settings.rotation, settings.rotation)
        strength = rng.uniform(settings.strength_min, settings.strength_max)
        w, h = max(1, round(asset.pixels.width*scale)), max(1, round(asset.pixels.height*scale))
        # Bound allocation before resizing an arbitrarily oversized donor.
        rad = math.radians(angle)
        projected_w = abs(w*math.cos(rad))+abs(h*math.sin(rad))
        projected_h = abs(w*math.sin(rad))+abs(h*math.cos(rad))
        if projected_w > region_w+2 or projected_h > region_h+2:
            continue
        ref = settings.reference_gray or asset.reference_gray
        rgb_ref = ((ref, ref, ref) if settings.reference_gray or asset.reference_rgb is None
                   else asset.reference_rgb) if base.mode == "RGB" else None
        reference = np.asarray(rgb_ref, dtype=np.float32) if rgb_ref is not None else max(1, ref)
        patch = asset.pixels.resize((w, h), Image.Resampling.BICUBIC)
        mask = asset.mask.resize((w, h), Image.Resampling.NEAREST)
        fill = tuple(round(v) for v in rgb_ref) if rgb_ref is not None else round(ref)
        patch = patch.rotate(angle, Image.Resampling.BICUBIC, expand=True, fillcolor=fill)
        mask = mask.rotate(angle, Image.Resampling.NEAREST, expand=True, fillcolor=0)
        if patch.width > region_w or patch.height > region_h:
            continue
        fit_found = True
        if smallest_patch is None or min(patch.size) < min(smallest_patch):
            smallest_patch = patch.size
        x = rng.randint(roi[0], roi[2]-patch.width)
        y = rng.randint(roi[1], roi[3]-patch.height)
        rect = (x, y, x+patch.width, y+patch.height)
        original = np.asarray(base.crop(rect), dtype=np.float32)
        donor = np.asarray(patch, dtype=np.float32)
        hard = np.asarray(mask) > 0
        if not hard.any():
            continue
        mask_survived = True
        opacity = _feather(mask, settings.feather)
        active = opacity > 0
        if not active.any():
            continue
        feather_survived = True
        alpha = opacity * strength
        if base.mode == "RGB":
            alpha = alpha[..., None]
        if settings.mode == "darken":
            donor_signal |= bool(np.any(donor[active] < reference))
            transferred = original * np.clip(donor/reference, 0, 1)
        elif settings.mode == "texture":
            transferred = donor
        else:
            transferred = glue_synthesis.transmission(original, mask)
            if settings.mode == "glue_lora":
                transferred, model_info = glue_synthesis.refine(base, rect, mask, transferred, seed)
        result = np.rint(np.clip(original*(1-alpha)+transferred*alpha, 0, 255)).astype(np.uint8)
        changed = result != original.astype(np.uint8)
        if base.mode == "RGB":
            changed = np.any(changed, axis=2)
        if not changed.any():
            # A new random placement cannot repair an unusable model. Avoid 80 GPU reloads.
            if settings.mode == "glue_lora":
                raise RuntimeError("胶滴 LoRA 输出未改变像素，请增大圈选、降低羽化或更换种子。")
            continue
        ys, xs = np.nonzero(changed)
        bbox = [x+int(xs.min()), y+int(ys.min()), x+int(xs.max())+1, y+int(ys.max())+1]
        output = base.copy()
        output.paste(Image.fromarray(result), (x, y))
        full_mask = Image.new("L", base.size)
        full_mask.paste(Image.fromarray(changed.astype(np.uint8)*255), (x, y))
        record = {
            "schema": SCHEMA, "tool_version": VERSION, "synthetic": True,
            "class_name": settings.class_name.strip(), "image_size": list(base.size),
            "image_mode": base.mode, "seed": seed, "mode": settings.mode,
            "scale": scale, "angle_degrees": angle, "strength": strength,
            "feather_px": settings.feather, "reference_gray": ref,
            "placement_xyxy": list(rect), "bbox_xyxy": bbox,
            "bbox_convention": "zero_based_half_open",
            "allowed_roi_xyxy": list(roi), "changed_pixel_count": int(changed.sum()),
            "mask_definition": "255 = pixel changed after 8-bit quantization; 0 = unchanged",
            "source_defect": asset.provenance,
        }
        if settings.mode in ("transmission", "glue_lora"):
            record["glue_profile"] = "transmission-v1"
        if settings.mode == "glue_lora":
            record["glue_lora"] = model_info
        if rgb_ref is not None:
            record["reference_rgb"] = list(rgb_ref)
        return output, full_mask, record
    if not fit_found:
        raise SynthesisError(f"素材放不进 {region_w} × {region_h} px 的允许区域。"
                             "请扩大生成范围，或减小缩放和旋转范围。")
    source = f"圈选 {asset.pixels.width} × {asset.pixels.height} px"
    if not mask_survived:
        raise SynthesisError(f"{source}，掩膜在缩放或旋转后消失。请提高最小缩放或减小旋转角度。")
    transformed = f"{source}，尝试尺寸包含 {smallest_patch[0]} × {smallest_patch[1]} px"
    if not feather_survived:
        raise SynthesisError(f"{transformed}。缺陷过小或过细，{settings.feather:g} px 羽化抹掉了掩膜。"
                             "请先将羽化设为 0 再生成。")
    if settings.mode == "darken" and not donor_signal:
        raise SynthesisError(f"{source}，羽化后保留的素材像素未低于背景参考值。"
                             "请检查素材背景参考值，亮色缺陷可用纹理粘贴。")
    raise SynthesisError(f"{source}，掩膜仍有像素，但混合后未改变任何 8 位像素。"
                         "请增大强度或减小羽化，并检查所选 OK 区域与素材的实际反差。")


def _image_encode(im):
    buf = BytesIO()
    im.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _image_decode(value, modes=("L", "RGB")):
    encoded_limit = 245_000_000 if "RGB" in modes else 85_000_000
    if not isinstance(value, str) or len(value) > encoded_limit:
        raise SynthesisError("素材数据无效或过大。")
    data = base64.b64decode(value, validate=True)
    with Image.open(BytesIO(data)) as im:
        if im.mode not in modes or 'transparency' in im.info or im.width*im.height > MAX_PIXELS:
            raise SynthesisError("素材必须为 L/RGB、掩膜必须为 L，且不透明、不超过 6000 万像素。")
        return im.copy()


def asset_dict(asset: Asset):
    data = {"pixels_png": _image_encode(asset.pixels), "mask_png": _image_encode(asset.mask),
            "reference_gray": asset.reference_gray, "provenance": asset.provenance}
    if asset.reference_rgb is not None:
        data["reference_rgb"] = list(asset.reference_rgb)
    return data


def asset_from_dict(data):
    pixels, mask = _image_decode(data["pixels_png"]), _image_decode(data["mask_png"], ("L",))
    ref = float(data["reference_gray"])
    if pixels.size != mask.size or not np.any(np.asarray(mask)) or not math.isfinite(ref) or not 1 <= ref <= 255:
        raise SynthesisError("素材掩膜或背景灰度无效。")
    if not isinstance(data.get("provenance"), dict):
        raise SynthesisError("素材来源信息无效。")
    rgb = data.get("reference_rgb")
    if rgb is not None:
        if (pixels.mode != "RGB" or not isinstance(rgb, list) or len(rgb) != 3 or
                not all(isinstance(v, (int, float)) and math.isfinite(v) and 1 <= v <= 255 for v in rgb)):
            raise SynthesisError("素材 RGB 背景值无效。")
        rgb = tuple(float(v) for v in rgb)
    return Asset(pixels, mask, ref, data["provenance"], rgb)


def write_json(path, data):
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def write_recipe_bytes(path, encoded):
    if len(encoded) > MAX_RECIPE_BYTES:
        raise SynthesisError("配方超过 340 MB，请分池保存或缩小圈选素材。")
    path = Path(path)
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, suffix='.tmp', delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(encoded)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def save_recipe(path, asset, settings, ok_paths):
    settings.validate()
    data = {"schema": SCHEMA, "settings": settings_payload(settings),
            "asset": asset_dict(asset), "ok_paths": [str(p) for p in ok_paths]}
    write_recipe_bytes(path, json.dumps(data, ensure_ascii=False, indent=2).encode('utf-8'))


def load_recipe(path):
    path = Path(path)
    if path.stat().st_size > MAX_RECIPE_BYTES:
        raise SynthesisError("配方文件过大。")
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if data.get("schema") != SCHEMA:
        raise SynthesisError("配方版本不支持。")
    settings = Settings(**data["settings"])
    settings.validate()
    paths = data.get("ok_paths", [])
    if not isinstance(paths, list) or not all(isinstance(p, str) for p in paths):
        raise SynthesisError("配方中的底图列表无效。")
    return asset_from_dict(data["asset"]), settings, paths


def batch_output_root(output_root):
    root = Path(output_root).expanduser().resolve()
    if root.exists() and not root.is_dir():
        raise SynthesisError("输出位置需要是文件夹。")
    return root


def generate_batch(ok_paths: list[str], asset: Asset | None, settings: Settings,
                   output_root: str, progress: Callable | None = None,
                   cancelled: Callable | None = None, *, generator=None) -> dict:
    settings.validate()
    root = batch_output_root(output_root)
    if not ok_paths:
        raise SynthesisError("请先导入至少一张真实 OK 底图。")
    resolved = [Path(p).resolve() for p in ok_paths]
    if len(set(resolved)) != len(resolved):
        raise SynthesisError("底图列表包含重复文件，请移除重复项。")
    counts=generation_counts(len(resolved),settings)
    total=sum(counts)
    # Check source modes and fit before creating output, never substitute an NG image.
    for p,count in zip(resolved,counts):
        if not count:
            continue
        if cancelled and cancelled():
            return {"status": "cancelled", "completed": 0, "total": total, "run_dir": None}
        check = load_image(p)
        if generator is not None:
            generator.allowed(check,settings)
        else:
            with_retries(lambda seed: synthesize(check, asset, settings, seed), settings.seed)
    root.mkdir(parents=True, exist_ok=True)
    run = root / ("run_" + datetime.now().astimezone().strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:6])
    run.mkdir(exist_ok=False)
    for name in ("images", "masks", "annotations"):
        (run/name).mkdir()
    if generator is None:
        asset.pixels.save(run/"defect_asset.png")
        asset.mask.save(run/"defect_asset_mask.png")
        save_recipe(run/"recipe.json", asset, settings, [str(p) for p in resolved])
    else:
        write_json(run/"ai-settings.json",dict(**generator.config(),seed=settings.seed,
                   roi=settings.roi,rois=settings.rois,class_name=settings.class_name))
    done = 0
    summary = {"schema": SCHEMA, "tool_version": VERSION, "status": "running", "completed": 0,
               "total": total, "run_dir": str(run), "synthetic": True,
               "quantity_mode":"total" if settings.total_samples else "per_ok",
               "planned_ok_counts":[{"source_ok":str(p),"count":n} for p,n in zip(resolved,counts)],
               "retried_samples": 0,
               "note": "Training supplements. Masks/JSON are generic, not VT proprietary annotations."}
    write_json(run/"summary.json", summary)
    try:
        with (run/"manifest.jsonl").open("w", encoding="utf-8") as manifest:
            for base_path,count in zip(resolved,counts):
                if not count:
                    continue
                base = load_image(base_path)
                for _ in range(count):
                    if cancelled and cancelled():
                        summary["status"] = "cancelled"
                        return summary
                    sample_seed = settings.seed + done
                    def make(seed):
                        if generator is not None:
                            return generator.make(base,settings,seed)
                        return synthesize(base,asset,settings,seed)
                    output, mask, record = with_retries(make, sample_seed)
                    summary["retried_samples"] += "seed_retries" in record
                    name, paths = sample_output_paths(base_path, done + 1, settings)
                    record.update(source_ok=str(base_path), split_group=str(base_path), **paths)
                    output.save(run/record["image"], format="BMP")
                    mask.save(run/record["mask"], format="PNG")
                    if settings.export_vt_xml:
                        write_vt_xml(run/record["vt_xml"], run/record["image"], record, mask)
                    write_json(run/record["annotation"], record)
                    manifest.write(json.dumps(record, ensure_ascii=False)+"\n")
                    manifest.flush()
                    done += 1
                    summary["completed"] = done
                    if progress:
                        progress(done, total, name)
        summary["status"] = "complete"
        return summary
    except Exception as exc:
        summary["status"] = "failed"
        summary["error"] = str(exc)
        error = SynthesisError(f"批次生成失败，已完成 {done}/{total} 张。已完成数据保留于 {run}。原因：{exc}")
        error.run_dir, error.completed, error.total = str(run), done, total
        raise error from exc
    finally:
        summary["completed"] = done
        write_json(run/"summary.json", summary)
