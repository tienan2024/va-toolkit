"""Positioning constraints used by the station editor. All lengths are millimetres."""
from dataclasses import dataclass, replace
import math

import numpy as np

from station_diagram import DiagramError, Mate, local_point, rotate_point, validate_diagram

SNAP_DISTANCE = 24
X, Y, Z = np.eye(3)


@dataclass(frozen=True)
class Port:
    label: str
    interface: str
    point: tuple[float, float, float]
    axis: tuple[float, float, float]
    motion: str = 'plug'
    limits: tuple[float, ...] = ()
    clearance: float = 0


def ports_for(part, models):
    model = models.get(part.model_id)
    if model:
        return model.ports
    if part.kind == 'base':
        return {'surface': Port('底座顶面', 'base', (0, 0, part.height), (0, 0, 1), 'plane',
                                (-part.length/2, part.length/2, -part.width/2, part.width/2))}
    if part.kind == 'mount':
        return {'foot': Port('支架底面', 'base', (0, 0, 0), (0, 0, 1)),
                'seat': Port('支架轴孔', 'guide-root', (0, 0, part.height), (0, 1, 0), 'fixed')}
    if part.kind == 'guide':
        end = (0, -part.width/2, 0)
        return {'root': Port('光杆固定端', 'guide-root', end, (0, 1, 0)),
                'axis': Port('光杆轴线', 'guide-axis', end, (0, 1, 0), 'slide', (0, part.width))}
    if part.kind in ('camera', 'bar'):
        return {'clamp': Port('夹座中心', 'guide-axis', (0, 0, part.height), (0, 1, 0))}
    return {}


def position(part):
    return np.asarray((part.x, part.y, part.z))


def rotation(part):
    return np.column_stack([rotate_point(*axis, part.yaw, part.tilt, part.roll) for axis in (X, Y, Z)])


def wrap(angle):
    wrapped = (angle + 180) % 360 - 180
    return 180.0 if wrapped == -180 and angle > 0 else wrapped


def pose(part, origin, basis):
    """Convert a rigid pose back to the closest equivalent angles shown in the editor."""
    horizontal = math.hypot(basis[0, 0], basis[1, 0])
    tilt = math.degrees(math.atan2(basis[2, 0], horizontal))
    if horizontal < 1e-8:
        yaw = part.yaw
        reference = rotation(replace(part, yaw=yaw, tilt=tilt, roll=0))
        lateral = reference.T @ basis
        roll = math.degrees(math.atan2(lateral[2, 1], lateral[1, 1]))
    else:
        yaw = math.degrees(math.atan2(basis[1, 0], basis[0, 0]))
        roll = math.degrees(math.atan2(basis[2, 1], basis[2, 2]))
    candidates = [(yaw, tilt, roll)]
    if part.model_id:
        candidates.append((wrap(yaw+180), wrap(180-tilt), wrap(roll+180)))
    previous = part.yaw, part.tilt, part.roll
    angles = min(candidates, key=lambda values: sum(wrap(a-b)**2 for a, b in zip(values, previous)))
    yaw, tilt, roll = (round(value, 7) for value in angles)
    x, y, z = (round(float(value), 7) for value in origin)
    return replace(part, x=x, y=y, z=z, yaw=yaw, tilt=tilt, roll=roll)


def align_axis(source, target):
    """Minimum rotation that aligns two unit axes, including opposite directions."""
    cross = np.cross(source, target)
    cosine = np.clip(source @ target, -1, 1)
    if cosine < -1 + 1e-9:
        axis = np.cross(source, np.eye(3)[int(np.argmin(np.abs(source)))])
        axis /= np.linalg.norm(axis)
        return 2*np.outer(axis, axis) - np.eye(3)
    x, y, z = cross
    skew = np.asarray(((0, -z, y), (z, 0, -x), (-y, x, 0)))
    return np.eye(3) + skew + (skew @ skew)/(1+cosine)


def rotate_about_axis(axis, angle):
    """Rodrigues rotation around an installed unit axis, with angle in radians."""
    x, y, z = axis
    skew = np.array(((0., -z, y), (z, 0., -x), (-y, x, 0.)))
    return np.eye(3) + math.sin(angle)*skew + (1-math.cos(angle))*(skew @ skew)


def slider_bounds(track, clamp):
    start, stop = track.limits
    return start+clamp.clearance, stop-clamp.clearance


def compatible(child, parent):
    return (child.motion == 'plug' and parent.motion != 'plug' and child.interface == parent.interface
            and (parent.motion != 'slide' or slider_bounds(parent, child)[0] <= slider_bounds(parent, child)[1]))


def target_on_port(part, parent, child, world_point, *, travel=None):
    basis = rotation(part)
    local = basis.T @ (world_point - position(part)) - parent.point
    axis = np.asarray(parent.axis)
    if parent.motion == 'plane':
        local -= np.dot(local, axis)*axis
        if parent.limits:
            indices = np.flatnonzero(axis == 0)
            low_x, high_x, low_y, high_y = parent.limits
            local[indices] = np.clip(local[indices], (low_x, low_y), (high_x, high_y))
    elif parent.motion == 'slide':
        distance = local @ axis if travel is None else travel
        local = axis*np.clip(distance, *slider_bounds(parent, child))
    else:
        local = np.zeros(3)
    return position(part) + basis @ (parent.point + local)


def solve_mate(part, parent, plug, socket, *, travel=None, twist=None):
    child_basis = rotation(part)
    parent_basis = rotation(parent)
    child_anchor = np.asarray(local_point(part, *plug.point))
    target = target_on_port(parent, socket, plug, child_anchor, travel=travel)
    if twist is None:
        basis = align_axis(child_basis @ plug.axis, parent_basis @ socket.axis) @ child_basis
    else:
        # Both shaft ports run along local +Y. Tilt is a rotation around that shaft.
        basis = parent_basis @ rotation(replace(part, yaw=0, tilt=twist, roll=0))
    return pose(part, target - basis @ plug.point, basis)


def mate_ports(mate, parts, models):
    child, parent = parts[mate.child], parts[mate.parent]
    plug = ports_for(child, models).get(mate.child_port)
    socket = ports_for(parent, models).get(mate.parent_port)
    if not plug or not socket or not compatible(plug, socket):
        raise DiagramError(f'「{child.name}」的安装点与「{parent.name}」不匹配。')
    return plug, socket


def check_mates(diagram, models):
    parts = {part.id: part for part in diagram.parts}
    for mate in diagram.mates:
        plug, socket = mate_ports(mate, parts, models)
        child, parent = parts[mate.child], parts[mate.parent]
        solved = solve_mate(child, parent, plug, socket)
        if math.dist(position(child), position(solved)) > 0.05 or not np.allclose(
                rotation(child), rotation(solved), rtol=0, atol=0.001):
            raise DiagramError(f'「{child.name}」的位置或方向超出已保存的配合。')


def nearest_mate(child, parts, mates, models, tolerance=SNAP_DISTANCE):
    """Rank compatible parents by the 3D correction needed at the attachment point."""
    parents = {mate.child: mate.parent for mate in mates}
    best, score = None, math.inf
    for parent in parts.values():
        current = parent.id
        while current in parents and current != child.id:
            current = parents[current]
        if current == child.id:
            continue
        for child_key, plug in ports_for(child, models).items():
            anchor = np.asarray(local_point(child, *plug.point))
            for parent_key, socket in ports_for(parent, models).items():
                if not compatible(plug, socket):
                    continue
                target = target_on_port(parent, socket, plug, anchor)
                gap = math.dist(anchor, target)
                if gap <= tolerance and gap < score:
                    best = Mate(child.id, child_key, parent.id, parent_key)
                    score = gap
    return best


def move_assembly(diagram, proposed, models, *, travel=None, twist=None):
    """Apply one edit atomically and move descendants by the same rigid transform."""
    validate_diagram(diagram)
    parts = {part.id: part for part in diagram.parts}
    previous = parts[proposed.id]
    children = {}
    for mate in diagram.mates:
        children.setdefault(mate.parent, []).append(mate.child)
        if mate.child == proposed.id:
            plug, socket = mate_ports(mate, parts, models)
            proposed = solve_mate(proposed, parts[mate.parent], plug, socket, travel=travel, twist=twist)
    parts[proposed.id] = proposed
    before = position(previous)
    after = position(proposed)
    delta = rotation(proposed) @ rotation(previous).T
    queue = list(children.get(proposed.id, ()))
    while queue:
        child_id = queue.pop()
        child = parts[child_id]
        parts[child_id] = pose(child, after + delta @ (position(child)-before), delta @ rotation(child))
        queue.extend(children.get(child_id, ()))
    return validate_diagram(replace(diagram, parts=tuple(parts.values())))


def slider_values(child, parent, plug, track):
    track_start = local_point(parent, *track.point)
    clamp_center = local_point(child, *plug.point)
    relative = rotation(parent).T @ rotation(child)
    twist = wrap(math.degrees(math.atan2(relative[2, 0], relative[0, 0])))
    axis = rotation(parent) @ track.axis
    travel = axis @ (np.asarray(clamp_center)-track_start)
    return float(travel), twist
