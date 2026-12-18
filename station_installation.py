"""Installation measurements in station millimetres, independent of screen projection.

The X/Z hole coordinates are wall coordinates relative to the optical target.
A slot is a line of centre positions in its current pose. Only *rotating the
bracket*, while keeping the guide in place, sweeps out the candidate annulus.
"""
from dataclasses import dataclass, replace
import math

import numpy as np

from station_diagram import OPTICAL, aiming, local_point, optical_angle, rotate_point
from station_focus import reference_surface, target_world

CABLE = 50.
# CV1 贴墙支架.SLDPRT: slot ends -108 and -48, width 11, corner radii 5.
# Nominal M10 shank. No allowance for tooling, washers or machining tolerance.
THREAD = 10.
SLOT_LENGTH, SLOT_WIDTH, MID_RADIUS = 60., 11., 78.
NEAR = MID_RADIUS - (SLOT_LENGTH - THREAD) / 2
FAR = MID_RADIUS + (SLOT_LENGTH - THREAD) / 2
CV1_FOOT = {'cv1.bracket': 0., 'cv1.short-rail': -200.}
# Enclosing rectangle viewed along the guide. The guide protrudes along Y.
TOE, BACK, HALF_WIDTH, DEPTH = 114., 19.25, 19.25, 73.
EPS = 1.e-6


@dataclass(frozen=True)
class Bounds:
    low: tuple
    high: tuple
    estimated: bool = False

    @property
    def required(self):
        # Never round an installation envelope inward due to display precision.
        return tuple(math.ceil(b-a-1.e-7) for a, b in zip(self.low, self.high))


@dataclass(frozen=True)
class Ray:
    ident: str
    label: str
    name: str
    kind: str
    origin: tuple
    hit: tuple | None
    degrees: float
    distance: float | None
    base: str | None
    top: tuple | None


@dataclass(frozen=True)
class Mount:
    ident: str
    label: str
    pivot: tuple
    direction: tuple
    normal_y: int
    # The two checks have different meanings. An overlap of two possible
    # screw locations alone does not prove collision of the mounted bases.
    overlap: tuple = ()
    conflicts: tuple = ()
    blocked: tuple = ()

    def at(self, radius):
        x, y, z = self.pivot
        return (x + self.direction[0]*radius, y, z + self.direction[1]*radius)

    def xz(self, focus, radius=0.):
        point = self.at(radius)
        return (point[0] - focus[0], point[2] - focus[2])

    @property
    def depth(self):
        y = self.pivot[1]
        return sorted((y, y + DEPTH*self.normal_y))


@dataclass(frozen=True)
class Installation:
    title: str
    focus: tuple
    rays: tuple
    mounts: tuple
    space: Bounds | None
    unknown: tuple


def _label(i):
    return chr(65+i) if i < 26 else f'P{i+1}'


def _mesh_bounds(part, models):
    """Fallback for a canvas-only export. The SW path supplies native solid extents."""
    model = models.get(part.model_id)
    if part.model_id and not model:
        return None
    if model:
        surfaces = model.surfaces
    else:
        from station_render import _generic_mesh
        surfaces = _generic_mesh(part.kind, part.length, part.width, part.height)
    points = np.concatenate([tri.reshape(-1, 3) for _, tri in surfaces])
    rotation = np.array([rotate_point(*v, part.yaw, part.tilt, part.roll) for v in np.eye(3)])
    points = points @ rotation + (part.x, part.y, part.z)
    return Bounds(tuple(points.min(axis=0)), tuple(points.max(axis=0)), True)


def _mount(part, label):
    # A custom part can have arbitrary geometry. Never transfer CV1 dimensions by name.
    if part.cad_file or part.model_id not in CV1_FOOT:
        return None
    normal = rotate_point(0, 1, 0, part.yaw, part.tilt, part.roll)
    if abs(normal[1]) < 1 - 1.e-10:
        return None
    pivot = local_point(part, 0., CV1_FOOT[part.model_id], 0.)
    x, _, z = rotate_point(-1, 0, 0, part.yaw, part.tilt, part.roll)
    return Mount(part.id, label, pivot, (x, z), 1 if normal[1] > 0 else -1)


def drilling_rings(diagram):
    """Pairs of allowable screw-centre radii in mm, before collision checks."""
    for part in diagram.parts:
        mount = _mount(part, part.name)
        if mount is not None:
            yield mount.pivot, NEAR, FAR


def _wall_obstacles(parent):
    """Check the known CV1 wall outline and conveyor plate in wall coordinates."""
    if not parent or parent.model_id != 'cv1.machine' or parent.cad_file:
        return []
    normal = rotate_point(0, 1, 0, parent.yaw, parent.tilt, parent.roll)
    if abs(normal[1]) < 1-1.e-10:
        return []
    u = rotate_point(1, 0, 0, parent.yaw, parent.tilt, parent.roll)
    axis = (u[0], u[2])
    wall = local_point(parent, 0., 0., -2.5)
    return [('墙边', (wall[0], wall[2]), axis, 500., 500., True),
            ('台板', (wall[0], wall[2]), axis, 500., 2.5, False)]


def _bracket_rect(pivot, direction):
    return np.asarray(pivot)[[0, 2]] + direction*((TOE-BACK)/2), (TOE+BACK)/2, HALF_WIDTH


def _collision_mask(mount, directions, obstacles):
    """2D oriented rectangles using the separating-axis theorem.

    Each direction is checked against the other components held at their
    CURRENT positions. The first row is exact, then one sample per degree.
    """
    side = directions[:, ::-1] * (-1, 1)
    centres, h, w = _bracket_rect(mount.pivot, directions)
    blocked = np.zeros(len(directions), dtype=bool)
    conflicts = []
    for name, point, axis, length, width, boundary in obstacles:
        u = np.asarray(axis)
        v = u[::-1] * (-1, 1)
        delta = centres - point
        cos, sin = abs(directions @ u), abs(directions @ v)
        along, across = abs(delta @ u), abs(delta @ v)
        if boundary:
            hit = ((along + h*cos + w*sin > length+EPS) |
                   (across + h*sin + w*cos > width+EPS))
        else:
            hit = ((along <= length + h*cos + w*sin + EPS) &
                   (across <= width + h*sin + w*cos + EPS) &
                   (abs(np.sum(delta*directions, axis=1)) <= h + length*cos + width*sin + EPS) &
                   (abs(np.sum(delta*side, axis=1)) <= w + length*sin + width*cos + EPS))
        if hit[0]:
            conflicts.append(name)
        blocked |= hit
    return tuple(conflicts), tuple(bool(x) for x in blocked[1:])


def _check_mount(m, mounts, parent, obstacles):
    nearby = _wall_obstacles(parent)
    overlap = []
    for other in mounts:
        if other.ident == m.ident:
            continue
        if abs(m.pivot[1]-other.pivot[1]) <= .05 and math.hypot(
                m.pivot[0]-other.pivot[0], m.pivot[2]-other.pivot[2]) <= 2*FAR + EPS:
            overlap.append(other.label)
        if min(m.depth[1], other.depth[1]) - max(m.depth[0], other.depth[0]) <= EPS:
            continue
        centre, h, w = _bracket_rect(other.pivot, np.array(other.direction))
        nearby.append((other.label, centre, other.direction, h, w, False))
    for name, bounds in obstacles:
        low, high = np.asarray(bounds.low), np.asarray(bounds.high)
        if min(m.depth[1], high[1]) - max(m.depth[0], low[1]) <= EPS:
            continue
        half = (high-low)/2
        nearby.append((name, ((low+high)/2)[[0, 2]], (1, 0), half[0], half[2], False))
    angles = np.deg2rad(np.arange(360))
    directions = np.vstack((m.direction, np.column_stack((np.cos(angles), np.sin(angles)))))
    conflicts, blocked = _collision_mask(m, directions, nearby)
    return replace(m, overlap=tuple(overlap), conflicts=conflicts, blocked=blocked)


def installation_plan(diagram, models=None, native_bounds=None):
    """Create one snapshot so both previews and the drilling layout use identical data."""
    surface = reference_surface(diagram.parts, diagram.focus)
    focus = target_world(diagram.focus, surface)
    parts = {p.id:p for p in diagram.parts}
    parent = {m.child:m.parent for m in diagram.mates}
    bodies = [p for p in diagram.parts if p.model_id != 'cv1.machine'
              and p.kind not in ('roller', 'material')]
    bounds = {}
    mounts, unknown = [], []
    for part in bodies:
        box = (native_bounds or {}).get(part.id) or _mesh_bounds(part, models or {})
        if box:
            bounds[part.id] = box
        if part.model_id in CV1_FOOT or part.kind in ('mount', 'base'):
            m = _mount(part, f'S{len(mounts)+1}')
            if m:
                mounts.append(m)
            else:
                unknown.append(part.name)

    by_part = {m.ident:m.label for m in mounts}
    def upstream_base(ident):
        visited = set()
        while ident and ident not in visited:
            if ident in by_part:
                return by_part[ident]
            visited.add(ident)
            ident = parent.get(ident)
        return None

    # The associated rod already passes through its own bracket. Its collar is
    # inside that bracket's checked envelope and must not count as a collision.
    obstacles = [(p.name, bounds[p.id]) for p in bodies if p.id in bounds and
                 p.id not in by_part and not ((p.model_id == 'cv1.rod' or (p.model_id or '').startswith('extra.rod-')) and upstream_base(p.id))]
    mounts = tuple(_check_mount(m, mounts, parts.get(parent.get(m.ident)), obstacles) for m in mounts)
    space = None
    if bounds and len(bounds) == len(bodies):
        low = np.min([b.low for b in bounds.values()], axis=0)
        high = np.max([b.high for b in bounds.values()], axis=0).astype(float)
        for p in bodies:
            if p.kind == 'camera':
                high[2] = max(high[2], bounds[p.id].high[2]+CABLE)
        space = Bounds(tuple(low), tuple(high), any(b.estimated for b in bounds.values()))

    # Keep A/B/... consistent with the drawing when only a subset is locked.
    from station_drawing_geometry import focus_rows
    order = {row.ident: i for i, row in enumerate(focus_rows(diagram))}
    optics = sorted((p for p in bodies if p.kind in OPTICAL),
                    key=lambda p: order.get(p.id, len(order)))
    rays = []
    for p in optics:
        aim = aiming(p, surface)
        top = None
        if p.kind == 'camera' and p.id in bounds:
            top = (p.x, p.y, bounds[p.id].high[2])
        rays.append(Ray(p.id, _label(len(rays)), p.name.split(' · ')[0], p.kind,
                        (p.x, p.y, p.z), aim[0] if aim else None, 90-optical_angle(p, surface),
                        aim[1] if aim else None, upstream_base(p.id), top))
    return Installation(diagram.title, focus, tuple(rays), mounts, space, tuple(unknown))
