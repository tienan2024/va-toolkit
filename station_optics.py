"""Solve optical setup values against the current station layout and its mates."""
import math

import numpy as np

from station_diagram import DiagramError, aiming, local_point, optical_angle
from station_focus import reference_surface
from station_mates import (align_axis, check_mates, mate_ports, move_assembly, pose, position,
                           rotate_about_axis, rotation, slider_bounds, slider_values)

EPSILON = 1e-8
DISTANCE_TOLERANCE = .05
ANGLE_TOLERANCE = .02


def _surface_plane(surface):
    if surface is None:
        return np.zeros(3), np.array((0., 0., 1.))
    return position(surface), rotation(surface)[:, 2]


def _direction(part):
    return rotation(part)[:, 2] * (1 if part.kind == 'backlight' else -1)


def _rotations_to_dot(axis, light, normal, target):
    # Resolve normal·R(axis, θ)·light = constant + a cosθ + b sinθ.
    constant = (axis @ light) * (axis @ normal)
    a = normal @ light - constant
    b = normal @ np.cross(axis, light)
    amplitude = math.hypot(a, b)
    if amplitude < EPSILON or abs(target-constant) > amplitude+EPSILON:
        return ()
    phase = math.atan2(b, a)
    delta = math.acos(np.clip((target-constant)/amplitude, -1, 1))
    return sorted(((angle+math.pi) % math.tau - math.pi for angle in (phase+delta, phase-delta)), key=abs)


def _set_angle(diagram, part, surface, models, parts, mate, degrees):
    ref, normal = _surface_plane(surface)
    light = _direction(part)
    height = (position(part)-ref) @ normal
    sign = -1 if height > EPSILON else 1 if height < -EPSILON else math.copysign(1, light @ normal)
    target = sign * math.sin(math.radians(degrees))
    if abs(light @ normal - target) < EPSILON:
        return diagram

    basis = rotation(part)
    if mate is None:
        tangent = light - normal * (light @ normal)
        if np.linalg.norm(tangent) < EPSILON:
            tangent = basis[:, 0] - normal * (basis[:, 0] @ normal)
        tangent /= np.linalg.norm(tangent)
        direction = normal * target + tangent * math.cos(math.radians(degrees))
        proposed = pose(part, position(part), align_axis(light, direction) @ basis)
        return move_assembly(diagram, proposed, models)

    plug, socket = mate_ports(mate, parts, models)
    if socket.motion == 'fixed':
        raise DiagramError('部件为固定配合。请先调节上游支架的角度。')
    axis = rotation(parts[mate.parent]) @ socket.axis
    candidates = _rotations_to_dot(axis, light, normal, target)
    if not candidates:
        raise DiagramError('当前安装轴转不到该角度。请调整支架角度或绕杆转角。')
    anchor = np.asarray(local_point(part, *plug.point))
    for delta in candidates:
        spin = rotate_about_axis(axis, delta)
        proposed = pose(part, anchor + spin @ (position(part)-anchor), spin @ basis)
        if degrees > 0.001 and aiming(proposed, surface) is None:
            continue
        return move_assembly(diagram, proposed, models)
    raise DiagramError('该角度超出当前安装位置可朝向料面的范围。请调整支架。')


def _distance_proposals(diagram, part, normal, delta, models, parts, mates):
    current = part
    while current.id in mates:
        mate = mates[current.id]
        parent = parts[mate.parent]
        plug, socket = mate_ports(mate, parts, models)
        axis = rotation(parent) @ socket.axis
        if socket.motion == 'slide' and abs(axis @ normal) > EPSILON:
            travel, _ = slider_values(current, parent, plug, socket)
            proposed = travel + delta/(axis @ normal)
            low, high = slider_bounds(socket, plug)
            if low <= proposed <= high:
                yield current, {'travel': proposed}, current.name
        elif socket.motion == 'plane':
            tangent = normal - axis * (normal @ axis)
            magnitude = tangent @ normal
            if magnitude > EPSILON:
                moved = pose(current, position(current) + tangent*(delta/magnitude), rotation(current))
                yield moved, {}, current.name
        current = parent
    if current.id == part.id or (current.kind in ('mount', 'guide') and
                                 not any(m.parent == current.id and parts[m.child].kind == 'material'
                                         for m in diagram.mates)):
        moved = pose(current, position(current)+delta*normal, rotation(current))
        yield moved, {}, current.name


def adjust_optics(diagram, ident, models, *, degrees=None, distance=None):
    """Change one parameter and return the checked assembly plus the moved component."""
    parts = {part.id: part for part in diagram.parts}
    part = parts[ident]
    mates = {mate.child: mate for mate in diagram.mates}
    surface = reference_surface(diagram.parts, diagram.focus)
    if degrees is not None:
        updated = _set_angle(diagram, part, surface, models, parts, mates.get(ident), degrees)
        moved = next(p for p in updated.parts if p.id == ident)
        if abs(90-optical_angle(moved, surface)-degrees) > ANGLE_TOLERANCE:
            raise DiagramError('当前配合下无法保持输入的安装角度。')
        check_mates(updated, models)
        return updated, part.name

    if distance is None or distance <= 0:
        raise DiagramError('请输入大于 0 的沿光轴距离。')
    ref, normal = _surface_plane(surface)
    incidence = _direction(part) @ normal
    height = (position(part)-ref) @ normal
    if abs(incidence) < EPSILON or height*incidence > EPSILON:
        raise DiagramError('请先设置朝向料面的安装角度，再调整沿光轴距离。')
    delta = -distance * incidence - height
    if abs(delta) < EPSILON:
        return diagram, part.name
    for proposed, options, name in _distance_proposals(diagram, part, normal, delta, models, parts, mates):
        try:
            updated = move_assembly(diagram, proposed, models, **options)
            check_mates(updated, models)
        except DiagramError:
            continue
        moved = next(p for p in updated.parts if p.id == ident)
        new_surface = reference_surface(updated.parts, updated.focus)
        if new_surface != surface:
            continue  # Do not move the workpiece to satisfy a camera adjustment.
        hit = aiming(moved, new_surface)
        if hit and abs(hit[1]-distance) <= DISTANCE_TOLERANCE:
            return updated, name
    raise DiagramError('目标距离超出当前光杆行程或支架安装范围。请调整支架位置或解除配合。')
