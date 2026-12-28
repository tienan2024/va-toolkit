"""Orthographic station rendering. Cached part images carry physical depth in mm."""
from dataclasses import dataclass
from functools import lru_cache
import math

import numpy as np
from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage

from station_diagram import project, rotate_point


COLORS = {
    'camera': '#315c84', 'bar': '#bb7122', 'ring': '#bb7122', 'backlight': '#ac7841',
    'material': '#318b77', 'roller': '#8e9bae', 'mount': '#716295',
    'guide': '#527e9a', 'base': '#647993',
}
VIEW_DEPTH = {'side': (0, -1, 0), 'aisle': (0, 1, 0), 'top': (0, 0, 1), 'axon': (.68, .86, .774)}


def _generic_mesh(kind, length, width, height):
    """Build adjustable schematic parts in the same local coordinates as their mounting points."""
    half_x, half_y = length / 2, width / 2
    low, high = (-height, 0) if kind in ('material', 'backlight') else (0, height)
    if kind in ('guide', 'roller'):
        center = 0 if kind == 'guide' else height / 2
        rings = [[(half_x * math.cos(a), y, center + height / 2 * math.sin(a))
                  for a in (i * math.tau / 32 for i in range(32))] for y in (-half_y, half_y)]
        near, far = rings
        faces = [near, far, *[(near[i-1], near[i], far[i], far[i-1]) for i in range(32)]]
    elif kind == 'ring':
        def ring(i, z, radius):
            angle = i * math.tau / 40
            return half_x * radius * math.cos(angle), half_y * radius * math.sin(angle), z

        faces = []
        for i in range(40):
            for z in (low, high):
                faces.append((ring(i, z, 1), ring(i+1, z, 1), ring(i+1, z, .57), ring(i, z, .57)))
            for radius in (.57, 1):
                faces.append((ring(i, low, radius), ring(i+1, low, radius),
                              ring(i+1, high, radius), ring(i, high, radius)))
    else:
        corners = [(x, y, z) for z in (low, high)
                   for x, y in ((-half_x, -half_y), (half_x, -half_y),
                                (half_x, half_y), (-half_x, half_y))]
        faces = [[corners[i] for i in indices] for indices in
                 ((0,1,2,3), (4,5,6,7), (0,1,5,4), (1,2,6,5), (2,3,7,6), (3,0,4,7))]
    triangles = [(face[0], face[i-1], face[i]) for face in faces for i in range(2, len(face))]
    return ((COLORS[kind], np.asarray(triangles, dtype=np.float32)),)


def _unit(vector):
    return vector / np.linalg.norm(vector)


def _image(rgba):
    height, width = rgba.shape[:2]
    return QImage(rgba.data, width, height, rgba.strides[0], QImage.Format.Format_RGBA8888).copy()


def _runs(lengths):
    """Expand run lengths into the source index and zero-based offset for each sample."""
    ends = np.cumsum(lengths)
    rows = np.repeat(np.arange(len(lengths)), lengths)
    offsets = np.arange(ends[-1]) - (ends - lengths)[rows]
    return rows, offsets


def _visible_faces(flat, depth, bounds, scale, width, height):
    """Scan convert the triangle spans. Even a long diagonal guide visits only its covered pixels."""
    xy = (flat - (bounds.left(), bounds.top())) * scale
    # Starting at the first covered pixel centre and excluding the last edge lets
    # adjacent triangles share an edge without leaving seams or double-painting it.
    order = np.argsort(xy[:, :, 1], axis=1)
    verts = np.take_along_axis(xy, order[:, :, None], axis=1)
    lo, mid, hi = verts[:, 0], verts[:, 1], verts[:, 2]
    row_start = np.clip(np.ceil(lo[:, 1] - .5).astype(int), 0, height)
    row_end = np.clip(np.ceil(hi[:, 1] - .5).astype(int), 0, height)
    ab, ac = xy[:, 1] - xy[:, 0], xy[:, 2] - xy[:, 0]
    area = ab[:, 0] * ac[:, 1] - ab[:, 1] * ac[:, 0]
    zb, zc = depth[:, 1] - depth[:, 0], depth[:, 2] - depth[:, 0]
    dz_dx = (zb * ac[:, 1] - zc * ab[:, 1]) / area
    dz_dy = (zc * ab[:, 0] - zb * ac[:, 0]) / area
    z_buffer = np.full(width * height, -np.inf, np.float32)
    face_at = np.full(width * height, -1, np.int32)
    for first in range(0, len(xy), 256):
        stop = min(first + 256, len(xy))
        row, offset = _runs(row_end[first:stop] - row_start[first:stop])
        if not len(row):
            continue
        face = row + first
        y = row_start[face] + offset
        yc = y + .5
        # Intersect both sides at this row: the long edge is always lo → hi.
        # The short edge switches at the middle vertex.
        lower_half = yc < mid[face, 1]
        short_a = np.where(lower_half[:, None], lo[face], mid[face])
        short_b = np.where(lower_half[:, None], mid[face], hi[face])
        long_x = lo[face, 0] + ((yc - lo[face, 1]) / (hi[face, 1] - lo[face, 1])
                                * (hi[face, 0] - lo[face, 0]))
        short_x = short_a[:, 0] + ((yc - short_a[:, 1]) / (short_b[:, 1] - short_a[:, 1])
                                   * (short_b[:, 0] - short_a[:, 0]))
        left = np.clip(np.ceil(np.minimum(long_x, short_x) - .5).astype(int), 0, width)
        right = np.clip(np.ceil(np.maximum(long_x, short_x) - .5).astype(int), 0, width)
        # A wide plate can cover the whole raster. Batch its spans so large models
        # cannot multiply the temporary memory requirement.
        counts = right - left
        ends = np.cumsum(counts)
        begin = 0
        while begin < len(face):
            limit = (ends[begin-1] if begin else 0) + 180_000
            end = int(np.searchsorted(ends, limit, side='right'))
            span, offset_x = _runs(counts[begin:end])
            span += begin
            begin = end
            if not len(span):
                continue
            ids = face[span]
            x = left[span] + offset_x
            pixels = y[span] * width + x
            z = (depth[ids, 0] + (x + .5 - xy[ids, 0, 0]) * dz_dx[ids]
                 + (yc[span] - xy[ids, 0, 1]) * dz_dy[ids]).astype(np.float32)
            np.maximum.at(z_buffer, pixels, z)
            front = z == z_buffer[pixels]
            face_at[pixels[front]] = ids[front]
    return z_buffer.reshape(height, width), face_at.reshape(height, width)


def _shade(faces, normals, colors, projection, depth_axis):
    """Give CAD faces a consistent studio light and pick out real creases and openings."""
    viewer = _unit(depth_axis)
    normals = normals / np.linalg.norm(normals, axis=1, keepdims=True)
    normals = np.where((normals @ viewer)[:, None] < 0, -normals, normals)
    light = _unit(.72 * viewer - .52 * _unit(projection[:, 0]) - .78 * _unit(projection[:, 1]))
    diffuse = np.maximum(0, normals @ light)
    highlight = np.maximum(0, normals @ _unit(viewer + light)) ** 18
    lit = np.clip(colors * (.69 + .38 * diffuse[:, None]) + 14 * highlight[:, None], 0, 255)
    valid = faces >= 0
    rgba = np.zeros((*faces.shape, 4), np.uint8)
    rgba[valid, :3] = lit[faces[valid]].astype(np.uint8)
    rgba[valid, 3] = 255
    edges = np.zeros_like(valid)
    for axis in (0, 1):
        near = (slice(1,None), slice(None)) if axis == 0 else (slice(None), slice(1,None))
        far = (slice(None,-1), slice(None)) if axis == 0 else (slice(None), slice(None,-1))
        a, b = faces[near], faces[far]
        ia, ib = np.nonzero((a >= 0) & (b >= 0) & (a != b))
        sharp = np.sum(normals[a[ia, ib]] * normals[b[ia, ib]], axis=1) < .74
        edges[near][ia[sharp], ib[sharp]] = True
        edges[near] |= (a >= 0) & (b < 0)
        edges[far] |= (b >= 0) & (a < 0)
    rgba[edges, :3] = (rgba[edges, :3] * .76).astype(np.uint8)
    return rgba


@dataclass(eq=False)
class PartRaster:
    bounds: QRectF
    scale: float
    depth: np.ndarray
    rgba: np.ndarray
    image: QImage

    def depth_at(self, x, y):
        ix = math.floor((x - self.bounds.left()) * self.scale)
        iy = math.floor((y - self.bounds.top()) * self.scale)
        if 0 <= ix < self.depth.shape[1] and 0 <= iy < self.depth.shape[0]:
            return float(self.depth[iy, ix])
        return -math.inf


@lru_cache(maxsize=24)
def part_raster(kind, model, length, width, height, view, yaw, tilt, roll):
    """Build the local depth and colour once. Moving a part never rasterizes its CAD anew."""
    return _rasterize(kind, model, length, width, height, view, yaw, tilt, roll, 1080)


@lru_cache(maxsize=48)
def part_thumbnail(kind, model, length, width, height):
    """Keep small card images separate so opening the library doesn't evict canvas depth buffers."""
    return _rasterize(kind, model, length, width, height, 'axon', 0, 0, 0, 160).image


def _rasterize(kind, model, length, width, height, view, yaw, tilt, roll, max_edge):
    axes = np.eye(3)
    rotation = np.asarray([rotate_point(*axis, yaw, tilt, roll) for axis in axes])
    projection = np.asarray([project(axis, view) for axis in axes])
    depth_axis = np.asarray(VIEW_DEPTH[view], dtype=float)
    surfaces = model.surfaces if model else _generic_mesh(kind, length, width, height)
    world = np.concatenate([triangles for _, triangles in surfaces]) @ rotation
    colors = np.concatenate([np.tile(tuple(bytes.fromhex(color[1:])), (len(triangles), 1))
                             for color, triangles in surfaces])
    flat = world @ projection
    ab, ac = flat[:, 1] - flat[:, 0], flat[:, 2] - flat[:, 0]
    visible = np.abs(ab[:, 0] * ac[:, 1] - ab[:, 1] * ac[:, 0]) > 1e-8
    lower, upper = flat.min(axis=(0, 1)), flat.max(axis=(0, 1))
    extent = upper - lower
    scale = min(6., max_edge / max(1., *extent))
    w, h = np.ceil(extent * scale).astype(int) + 4
    bounds = QRectF(*(lower - 2 / scale), w / scale, h / scale)
    if np.any(visible):
        flat, world = flat[visible], world[visible]
        z, faces = _visible_faces(flat, world @ depth_axis, bounds, scale, w, h)
        normals = np.cross(world[:, 1] - world[:, 0], world[:, 2] - world[:, 0])
        rgba = _shade(faces, normals, colors[visible], projection, depth_axis)
    else:
        # An open surface may be exactly edge-on in an orthographic view.
        z = np.full((h, w), -np.inf, np.float32)
        rgba = np.zeros((h, w, 4), np.uint8)
    return PartRaster(bounds, scale, z, rgba, _image(rgba))


def compose_parts(layers, source, pixel_scale):
    """Resolve overlaps per pixel in station depth, including holes and sliding attachments."""
    # Cap the buffer on large monitors and while zoomed. The source is already clipped
    # to the visible viewport, so distant parts never create oversized intermediate images.
    scale = min(pixel_scale, math.sqrt(2_800_000 / max(1., source.width() * source.height())))
    w = max(1, math.ceil(source.width() * scale))
    h = max(1, math.ceil(source.height() * scale))
    target = QRectF(source.left(), source.top(), w / scale, h / scale)
    depth = np.full((h, w), -np.inf, np.float32)
    rgba = np.zeros((h, w, 4), np.uint8)
    selected = np.zeros((h, w), dtype=bool)
    for raster, position, origin_depth, active in layers:
        bounds = raster.bounds.translated(position)
        x0 = max(0, math.floor((bounds.left() - target.left()) * scale))
        x1 = min(w, math.ceil((bounds.right() - target.left()) * scale))
        y0 = max(0, math.floor((bounds.top() - target.top()) * scale))
        y1 = min(h, math.ceil((bounds.bottom() - target.top()) * scale))
        if x1 <= x0 or y1 <= y0:
            continue
        x = target.left() - bounds.left() + (np.arange(x0, x1) + .5) / scale
        y = target.top() - bounds.top() + (np.arange(y0, y1) + .5) / scale
        ix = np.clip(np.floor(x * raster.scale).astype(int), 0, raster.depth.shape[1] - 1)
        iy = np.clip(np.floor(y * raster.scale).astype(int), 0, raster.depth.shape[0] - 1)
        sample = np.ix_(iy, ix)
        local_depth = raster.depth[sample]
        candidate = local_depth + origin_depth
        region = np.s_[y0:y1, x0:x1]
        front = np.isfinite(local_depth) & (candidate >= depth[region])
        np.copyto(depth[region], candidate, where=front)
        np.copyto(rgba[region], raster.rgba[sample], where=front[:, :, None])
        selected[region][front] = active
    if np.any(selected):
        # Outline only the selected pixels that are actually visible in the assembled station.
        # Do not outline the crop boundary when the user pans across a magnified surface.
        edge = np.zeros_like(selected)
        for shift in range(1, min(4, max(1, round(scale / pixel_scale * 2.6))) + 1):
            edge[shift:] |= selected[shift:] & ~selected[:-shift]
            edge[:-shift] |= selected[:-shift] & ~selected[shift:]
            edge[:, shift:] |= selected[:, shift:] & ~selected[:, :-shift]
            edge[:, :-shift] |= selected[:, :-shift] & ~selected[:, shift:]
        rgba[edge, :3] = (13, 103, 126)
    return target, _image(rgba)
