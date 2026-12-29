"""Extract labelled training crops from VT polygon files. Never move source images."""
from collections import Counter
import hashlib
from pathlib import Path
import xml.etree.ElementTree as ET

import numpy as np
from PIL import Image, ImageDraw

LABELS = {'glue': {'胶滴'}, 'joint': {'接头', '面层接头'}}


def _crop(gray, annotations, index, kind):
    """Normalize portrait strips to horizontal. Keep both sides to estimate the background."""
    height, width = gray.shape
    points = annotations[index][1]
    xs, ys = zip(*points)
    left, top, right, bottom = min(xs), min(ys), max(xs), max(ys)
    dx, dy = right-left, bottom-top
    cx, cy = (left+right)//2, (top+bottom)//2
    if min(dx, dy) < 2:
        return '太小'
    if kind == 'joint':
        if max(dx, dy) < 2*min(dx, dy):
            return '非长条'
        # Padding is needed only across the joint. The long axis may span the full image.
        vertical = dy > dx
        pad = max(3, min(dx, dy)//2)
        x, y, r, b = ((left-pad, top, right+pad, bottom) if vertical
                      else (left, top-pad, right, bottom+pad))
        if x < 0 or y < 0 or r > width or b > height:
            return '两侧背景不足'
    else:
        half = min(round(1.26*max(dx, dy)), cx, cy, height-cy, width-cx, 1024)
        if half < 4:
            return '太小'
        x, y, r, b = cx-half, cy-half, cx+half, cy+half
        vertical = False
    crop = gray[y:b, x:r]
    mask = Image.new('L', (r-x, b-y))
    avoid = Image.new('L', mask.size)
    for j, (_, polygon) in enumerate(annotations):
        ImageDraw.Draw(mask if j == index else avoid).polygon(
            [(px-x, py-y) for px, py in polygon], fill=255)
    if np.any(np.asarray(mask) & np.asarray(avoid)):
        return '标注重叠'
    if not mask.getbbox():
        return '空标注'
    # Bound both host memory and monitor thumbnails. Never retain the full camera frame.
    def compact(image, resample):
        if vertical:
            image = image.transpose(Image.Transpose.ROTATE_90)
        image.thumbnail((384, 192) if kind == 'joint' else (192, 192), resample)
        return np.array(image)
    return dict(center=(cx, cy), crop=compact(Image.fromarray(crop), Image.Resampling.BILINEAR),
                mask=compact(mask, Image.Resampling.NEAREST), avoid=compact(avoid, Image.Resampling.NEAREST))


def regions(folder, kind='glue', stats=None, *, seen=None):
    stats = Counter() if stats is None else stats
    seen = set() if seen is None else seen
    for xml in sorted(folder.glob('*.xml')):
        stats['XML'] += 1
        try:
            node = ET.parse(xml).getroot()
            items = node.find('_ItemsData')
            if items is None:
                raise ValueError('无标注列表')
            objects = [(obj.findtext('flags', '').strip(), obj) for obj in items]
            if not any(label in LABELS[kind] for label, obj in objects):
                stats['其他类别'] += 1
                continue
            name = Path(node.findtext('_ImagePath', '').replace('\\','/')).name
            path = folder / name
            if (path.stem != xml.stem or path.stem.endswith('_t') or not path.is_file()
                    or path.resolve().parent != folder.resolve()):
                stats['原图不匹配'] += 1
                continue
            with Image.open(path) as image:
                w, h = image.size
                annotations = []
                for label, obj in objects:
                    pts = [(round(float(pt.findtext('x'))), round(float(pt.findtext('y'))))
                           for pt in obj.find('_PolygonPoints')]
                    # VT permits vertices on the right/bottom image boundary.
                    if len(pts) < 3 or not all(0 <= x <= w and 0 <= y <= h for x,y in pts):
                        raise ValueError('多边形无效')
                    annotations.append((label, pts))
                gray = np.asarray(image.convert('L'))
            digest = hashlib.sha256(gray).hexdigest()
            if digest in seen:
                stats['重复原图'] += 1
                continue
            valid = []
            for i, (label, _) in enumerate(annotations):
                if label not in LABELS[kind]:
                    continue
                patch = _crop(gray, annotations, i, kind)
                if isinstance(patch, str):
                    stats[patch] += 1
                    continue
                valid.append(dict(id=path.stem[-8:]+'-'+str(i), file=path.name, group=digest,
                                  label=label, **patch))
            if valid:
                seen.add(digest)
                stats['有效原图'] += 1
                stats['有效标注'] += len(valid)
                yield from valid
        except (OSError, ValueError, TypeError, OverflowError, ET.ParseError):
            stats['损坏文件或标注'] += 1


def split(folders, kind):
    seen, stats = set(), Counter()
    rows = [row for folder in folders for row in regions(folder, kind, stats, seen=seen)]
    # Splitting by image hash keeps all annotations on one image in the same set.
    groups = sorted(seen)
    held = set(np.random.default_rng(901).choice(groups, max(1,round(len(groups)*.2)),
                                                 replace=False)) if len(groups) >= 2 else set()
    for row in rows:
        row['split'] = 'val' if row['group'] in held else 'train'
        stats[row['split']] += 1
    return rows, dict(stats)

if __name__ == '__main__':
    # Dataset checks run in a separate process and do not require torch or allocate VRAM.
    import argparse
    import json
    parser = argparse.ArgumentParser()
    parser.add_argument('src', type=Path)
    parser.add_argument('--kind', choices=LABELS, default='glue')
    args = parser.parse_args()
    _, counts = split([args.src], args.kind)
    print(json.dumps(counts, ensure_ascii=False), flush=True)
