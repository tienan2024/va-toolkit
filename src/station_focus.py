"""工位光轴的共同料面目标。全部运算使用三维毫米坐标，视图仅用于选点。"""
import math

import numpy as np

from station_diagram import DiagramError, OPTICAL, aiming, local_point, project, validate_diagram
from station_mates import (align_axis, check_mates, mate_ports, move_assembly, pose, position,
                           rotate_about_axis, rotation, slider_bounds, slider_values)

FOCUS_TOLERANCE_MM = .05


def reference_surface(parts, focus):
    """Legacy sketches use the first product. Explicit targets follow the chosen product."""
    if focus is None:
        return next((part for part in parts if part.kind == 'material'), None)
    return next((part for part in parts if part.id == focus.surface_id), None)


def target_world(focus, surface):
    u, v = (focus.u, focus.v) if focus else (0., 0.)
    return local_point(surface, u, v, 0.) if surface else (u, v, 0.)


def surface_uv(point, surface):
    if surface is None:
        return point[0], point[1]
    u, v, _ = rotation(surface).T @ (np.asarray(point) - position(surface))
    return float(u), float(v)


def _plane_projection(surface, view):
    basis = rotation(surface) if surface else np.eye(3)
    return np.column_stack([project(axis, view) for axis in basis.T[:2]])


def plane_visibility(surface, view):
    large, small = np.linalg.svd(_plane_projection(surface, view), compute_uv=False)
    return small / large


def pick_uv(point, surface, view, previous_uv):
    """At an edge-on view dragging changes only the visible component, preserving the hidden one."""
    basis = _plane_projection(surface, view)
    origin = project(position(surface) if surface else (0., 0., 0.), view)
    residual = np.asarray(point) - origin - basis @ previous_uv
    uv = previous_uv + np.linalg.lstsq(basis, residual, rcond=.1)[0]
    return tuple(map(float, uv))


def hit_error(part, surface, target):
    hit = aiming(part, surface)
    return math.dist(hit[0], target) if hit else math.inf


def _slide_to_target(part, parent, plug, socket, target, direction):
    basis = rotation(part)
    axis = rotation(parent) @ socket.axis
    clamp = np.asarray(local_point(part, *plug.point))
    origin_offset = position(part) - clamp
    to_target = target - clamp
    travel, _ = slider_values(part, parent, plug, socket)
    low, high = slider_bounds(socket, plug)
    # 夹座绕杆时，镜头或发光面中心也会转动。先把光线上一点投到光杆的法平面，
    # 旋转能将它带到目标的条件是两者到杆轴的距离相等。解出的正根就是实际光程。
    target_radial = to_target - axis * (to_target @ axis)
    offset_radial = origin_offset - axis * (origin_offset @ axis)
    ray_radial = direction - axis * (direction @ axis)
    a = ray_radial @ ray_radial
    b = offset_radial @ ray_radial
    c = offset_radial @ offset_radial - target_radial @ target_radial
    if a > 1e-12:
        discr = b*b - a*c
        distances = []
        if discr >= -1e-8:
            root = math.sqrt(max(0., discr))
            distances = [(-b-root)/a, (-b+root)/a]
    elif abs(np.linalg.norm(offset_radial) - np.linalg.norm(target_radial)) < 1e-6:
        # Parallel to the shaft. Preserve current travel if it points forwards.
        along = (to_target - origin_offset) @ axis
        distances = [(along + travel - s) / (direction @ axis) for s in (travel, low, high)]
    else:
        distances = []
    candidates, outside = [], []
    for distance in distances:
        if distance <= 1e-6:
            continue
        wanted = travel + (to_target - origin_offset - distance*direction) @ axis
        if not low-1e-5 <= wanted <= high+1e-5:
            outside.append(wanted)
            continue
        radial = offset_radial + distance*ray_radial
        angle = math.atan2(axis @ np.cross(radial, target_radial), radial @ target_radial)
        candidates.append((abs(angle), abs(wanted-travel), angle, wanted))
    if not candidates:
        if outside:
            nearest = min(outside, key=lambda value: abs(value-np.clip(value, low, high)))
            raise DiagramError(f'「{part.name}」需沿杆 {nearest:.1f} mm，可用行程为 {low:.1f}～{high:.1f} mm。')
        raise DiagramError(f'「{part.name}」绕当前光杆无法指向目标，请调整支架位置或目标点。')
    _, _, angle, wanted = min(candidates)
    spin = rotate_about_axis(axis, angle)
    origin = clamp + (wanted-travel)*axis + spin @ origin_offset
    return pose(part, origin, spin @ basis), wanted


def _aim_one(diagram, part, surface, target, parts, mate, models):
    basis = rotation(part)
    direction = basis[:, 2] if part.kind == 'backlight' else -basis[:, 2]
    ray = target - position(part)
    length = np.linalg.norm(ray)
    if length < 1e-6:
        raise DiagramError(f'「{part.name}」的光学中心与目标重合，请先调整安装高度。')
    travel = None
    if mate is None:
        # 自由部件保持光学中心不动，并采用最小转角保留原来的安装朝向。
        proposed = pose(part, position(part), align_axis(direction, ray/length) @ basis)
    else:
        parent = parts[mate.parent]
        plug, socket = mate_ports(mate, parts, models)
        if socket.motion == 'slide':
            proposed, travel = _slide_to_target(part, parent, plug, socket, target, direction)
        elif socket.motion == 'plane':
            normal = rotation(parent) @ socket.axis
            incidence = direction @ normal
            if abs(incidence) < 1e-9 or (ray @ normal)/incidence <= 0:
                raise DiagramError(f'「{part.name}」沿安装面移动无法指向目标，请调整安装方向。')
            offset = ray - direction * ((ray @ normal)/incidence)
            proposed = pose(part, position(part)+offset, basis)
        else:
            raise DiagramError(f'「{part.name}」已固定，请调整上游支架后再对准。')
    updated = move_assembly(diagram, proposed, models, travel=travel)
    moved = next(p for p in updated.parts if p.id == part.id)
    if hit_error(moved, surface, target) > FOCUS_TOLERANCE_MM:
        raise DiagramError(f'「{part.name}」在可用安装范围内无法落到目标点。')
    return updated


def align_to_focus(diagram, models, selected=None):
    """Return a verified replacement. On any unreachable target no part is committed."""
    validate_diagram(diagram)
    surface = reference_surface(diagram.parts, diagram.focus)
    target = np.asarray(target_world(diagram.focus, surface))
    optics = [part for part in diagram.parts if part.kind in OPTICAL and (selected is None or selected == part.id)]
    if not optics:
        raise DiagramError('请先选择相机或光源。')
    mates = {mate.child: mate for mate in diagram.mates}

    def ancestor_count(part):
        key, count = part.id, 0
        while key in mates:
            key, count = mates[key].parent, count+1
        return count

    updated = diagram
    for original in sorted(optics, key=ancestor_count):
        parts = {p.id: p for p in updated.parts}
        part = parts[original.id]
        if hit_error(part, surface, target) > FOCUS_TOLERANCE_MM:
            updated = _aim_one(updated, part, surface, target, parts, mates.get(part.id), models)
    check_mates(updated, models)
    final_surface = reference_surface(updated.parts, updated.focus)
    final_target = target_world(updated.focus, final_surface)
    requested = {p.id for p in optics}
    for p in updated.parts:
        if p.id in requested and hit_error(p, final_surface, final_target) > FOCUS_TOLERANCE_MM:
            raise DiagramError(f'装配联动改变了「{p.name}」的最终落点，请检查参考料面与支架的配合。')
    return updated
