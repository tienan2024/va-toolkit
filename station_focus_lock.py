"""Keep optical axes on a shared target while solving mechanical travel."""
from dataclasses import dataclass, replace
import itertools
import math

import numpy as np

from station_diagram import DiagramError, FocusTarget, OPTICAL, aiming
from station_focus import FOCUS_TOLERANCE_MM, align_to_focus, hit_error, reference_surface, target_world
from station_mates import (check_mates, mate_ports, move_assembly, position, rotation, slider_bounds,
                           slider_values)
from station_optics import _direction, adjust_optics


@dataclass(frozen=True)
class Translation:
    part_id: str
    axes: np.ndarray
    travel: float | None = None
    bounds: tuple[float, float] | None = None


def _translation_joints(diagram, ident, models):
    parts = {p.id: p for p in diagram.parts}
    mates = {m.child: m for m in diagram.mates}
    current = parts[ident]
    while current.id in mates:
        mate = mates[current.id]
        parent = parts[mate.parent]
        plug, socket = mate_ports(mate, parts, models)
        basis = rotation(parent)
        if socket.motion == 'slide':
            travel, _ = slider_values(current, parent, plug, socket)
            axes = (basis @ socket.axis)[:, None]
            yield Translation(current.id, axes, travel, slider_bounds(socket, plug))
        elif socket.motion == 'plane':
            axes = basis[:, np.flatnonzero(np.asarray(socket.axis) == 0)]
            yield Translation(current.id, axes)
        current = parent
    if current.id == ident or current.kind in ('mount', 'guide'):
        model = models.get(current.model_id)
        if not (model and model.background):
            yield Translation(current.id, np.eye(3))


def _place_origin(diagram, ident, target_origin, models):
    parts = {p.id: p for p in diagram.parts}
    part = parts[ident]
    desired_shift = target_origin - position(part)
    if np.linalg.norm(desired_shift) < 1e-6:
        return diagram
    joints = list(_translation_joints(diagram, ident, models))
    surface_before = reference_surface(diagram.parts, diagram.focus)
    # Common assemblies use one slide plus a two-axis wall mount. Try the closest
    # joint first so a larger subassembly only moves when its travel is needed.
    combinations = itertools.chain(
        ((joint,) for joint in joints),
        (pair for pair in itertools.combinations(joints, 2) if sum(j.axes.shape[1] for j in pair) <= 3),
    )
    for combination in combinations:
        axes = np.column_stack([joint.axes for joint in combination])
        steps = np.linalg.lstsq(axes, desired_shift, rcond=None)[0]
        if np.linalg.norm(axes @ steps-desired_shift) > .01:
            continue
        offset = 0
        trial = diagram
        for joint in combination:
            part_now = next(p for p in trial.parts if p.id == joint.part_id)
            count = joint.axes.shape[1]
            step = steps[offset:offset+count]
            offset += count
            try:
                if joint.travel is not None:
                    low, high = joint.bounds
                    travel = joint.travel + step[0]
                    if travel < low-.001 or travel > high+.001:
                        break
                    trial = move_assembly(trial, part_now, models, travel=float(np.clip(travel, low, high)))
                else:
                    x, y, z = map(float, position(part_now) + joint.axes @ step)
                    trial = move_assembly(trial, replace(part_now, x=x, y=y, z=z), models)
            except DiagramError:
                break
        else:
            moved = next(p for p in trial.parts if p.id == ident)
            if (reference_surface(trial.parts, trial.focus) == surface_before
                    and np.linalg.norm(position(moved)-target_origin) <= .02):
                return trial
    raise DiagramError(f'「{part.name}」的当前配合行程无法同时满足焦点和输入值。请调整支架或解除该部件的焦点锁定。')


def verify_focus(diagram):
    surface = reference_surface(diagram.parts, diagram.focus)
    target = target_world(diagram.focus, surface)
    for part in diagram.parts:
        if part.id in diagram.focus_locked and hit_error(part, surface, target) > FOCUS_TOLERANCE_MM:
            raise DiagramError(f'「{part.name}」无法保持在共同焦点上。请调整支架、目标点或解除该部件的焦点锁定。')


def maintain_focus(diagram, models, *, preserve=None):
    if not diagram.focus_locked:
        return diagram
    updated = diagram
    for ident in diagram.focus_locked:
        if ident == preserve:
            continue
        surface = reference_surface(updated.parts, updated.focus)
        target = np.asarray(target_world(updated.focus, surface))
        part = next(p for p in updated.parts if p.id == ident)
        if hit_error(part, surface, target) <= FOCUS_TOLERANCE_MM:
            continue
        try:
            updated = align_to_focus(updated, models, selected=ident)
        except DiagramError:
            hit = aiming(part, surface)
            if hit is None:
                raise
            updated = _place_origin(updated, ident, target - _direction(part)*hit[1], models)
    check_mates(updated, models)
    verify_focus(updated)
    return updated


def lock_focus(diagram, models, selected=None):
    surface = reference_surface(diagram.parts, diagram.focus)
    target = diagram.focus or FocusTarget(surface.id if surface else None, 0, 0)
    locked = tuple(p.id for p in diagram.parts if p.kind in OPTICAL
                   and (selected is None or p.id == selected or p.id in diagram.focus_locked))
    return maintain_focus(replace(diagram, focus=target, focus_locked=locked), models)


def edit_at_focus(diagram, ident, models, key, value):
    """Treat the clicked optical dimension as a constraint about the common target.

    Do not align by rotation first: that would silently change the other reading.
    Commit the new lock only if the entire chain can realize the requested pose.
    """
    if key not in ('distance', 'degrees') or not math.isfinite(value) or value <= 0:
        raise DiagramError('请输入大于 0 的角度或距离。')
    if key == 'degrees' and value > 90:
        raise DiagramError('对料面角度不能超过 90°。')
    if key == 'distance' and value > 1_000_000:
        raise DiagramError('沿光轴距离不能超过 1 000 000 mm。')
    surface = reference_surface(diagram.parts, diagram.focus)
    part = next((p for p in diagram.parts if p.id == ident and p.kind in OPTICAL), None)
    if not part or not aiming(part, surface):
        raise DiagramError('请先选中朝向料面的相机或光源。')
    if ident not in diagram.focus_locked:
        focus = diagram.focus or FocusTarget(surface.id if surface else None, 0, 0)
        diagram = replace(diagram, focus=focus, focus_locked=(*diagram.focus_locked, ident))
    return edit_locked_optics(diagram, ident, models, key, value)


def edit_locked_optics(diagram, ident, models, key, value):
    surface = reference_surface(diagram.parts, diagram.focus)
    part = next(p for p in diagram.parts if p.id == ident)
    target = np.asarray(target_world(diagram.focus, surface))
    if key == 'degrees':
        if value <= 0.001:
            raise DiagramError('焦点锁定时，光轴需要与料面相交。请输入大于 0° 的角度。')
        distance = aiming(part, surface)[1]
        diagram, _ = adjust_optics(diagram, ident, models, degrees=value)
        part = next(p for p in diagram.parts if p.id == ident)
    else:
        if not math.isfinite(value) or value <= 0:
            raise DiagramError('请输入大于 0 的沿光轴距离。')
        distance = value
    placed = _place_origin(diagram, ident, target - _direction(part)*distance, models)
    updated = maintain_focus(placed, models, preserve=ident)
    moved = next(p for p in updated.parts if p.id == ident)
    hit = aiming(moved, surface)
    if (not hit or abs(hit[1]-distance) > .05 or not np.allclose(
            _direction(moved), _direction(part), rtol=0, atol=1e-5)):
        raise DiagramError('支架是共用的，无法同时保留该部件的输入参数和其他部件的焦点。')
    return updated
