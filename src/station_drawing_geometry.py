"""Installation drawing anchors in station coordinates (millimetres)."""
from dataclasses import dataclass, replace
import math

import numpy as np

from station_diagram import OPTICAL, aiming, local_point, optical_angle, rotate_point
from station_focus import reference_surface, target_world

CABLE_NOTE = '上方需要预留50mm空间作为相机线缆出口'


def sheet_scale(width, height, template_scale=False):
    """Input is the SolidWorks outline in paper metres at 1:20, including its margin."""
    # Leave space above the view for two dimension lanes and below for the title block.
    needed = 20 * max(width / .181, height / .126)
    if template_scale:
        needed = max(20, needed)
    return next((s for s in (1, 2, 2.5, 4, 5, 8, 10, 15, 20, 25, 40, 50, 75, 100, 150, 200, 300, 500)
                 if s >= needed), math.ceil(needed))


def front_window(diagram, boxes, aisle_view):
    """Frame the target and all foreground components. SW world X/Y correspond to X/Z."""
    if not boxes or any(box is None or len(box) != 6 for box in boxes):
        return ()  # Unavailable component bounds: use SolidWorks fit-to-view.
    coords = np.asarray(boxes).reshape(-1, 3)
    if not np.isfinite(coords).all():
        return ()
    low, high = coords.min(axis=0), coords.max(axis=0)
    if any(p.kind in OPTICAL for p in diagram.parts):
        target = target_world(diagram.focus, reference_surface(diagram.parts, diagram.focus))
        focus = np.asarray((target[0], target[2], -target[1])) / 1000
        low, high = np.minimum(low, focus), np.maximum(high, focus)
        # Centre horizontally on the focus. Vertically the camera may need more room.
        span = max(focus[0]-low[0], high[0]-focus[0])
        low[0], high[0] = focus[0]-span, focus[0]+span
    margin = max(.005, max((high-low)[:2]) * .09)
    left, right = low[0]-margin, high[0]+margin
    # A wide SW window is centre-cropped by SaveBMP to 2160:1520. Leave
    # enough vertical span for the outermost bases to stay on the bitmap.
    extra = max(0., (right-left)*1520/2160 - (high[1]-low[1]+2*margin)) / 2
    if aisle_view:
        left, right = right, left
    z = (low[2]+high[2])/2
    return tuple(map(float, (left, low[1]-margin-extra, z, right, high[1]+margin+extra, z)))


@dataclass(frozen=True)
class Dimension:
    axis: str
    first: tuple
    second: tuple
    lane: str
    index: int = 0


@dataclass(frozen=True)
class LightAngle:
    vertex: tuple
    axis: tuple
    tangent: tuple = (1., 0., 0.)


@dataclass(frozen=True)
class FocusRow:
    ident: str
    name: str
    start: tuple
    end: tuple
    angle: float
    distance: float


def focus_rows(diagram):
    """Fit up to six rays below the main view, otherwise use individual dimensions."""
    # CV1 has prescribed mounting dimensions for its original unlocked lights.
    # Other stations can report optical measurements even before locking a ray.
    template = any(p.model_id == 'cv1.machine' for p in diagram.parts)
    surface = reference_surface(diagram.parts, diagram.focus)
    rows = []
    for part in diagram.parts:
        if part.kind not in OPTICAL or (template and part.id not in diagram.focus_locked):
            continue
        hit = aiming(part, surface)
        if not hit:
            continue
        rows.append(FocusRow(part.id, part.name.split(' · ')[0], (part.x, part.y, part.z),
                             hit[0], 90 - optical_angle(part, surface), hit[1]))
    return rows if len(rows) <= 6 else []


def installation_marks(diagram, models, tabulated=()):
    """Use the actual mounted axes and native part landmarks in the front projection."""
    parts = {part.id: part for part in diagram.parts}
    upstream = {mate.child: mate.parent for mate in diagram.mates}
    surface = reference_surface(diagram.parts, diagram.focus)
    detection_origin = surface
    machine = next((part for part in diagram.parts if part.model_id == 'cv1.machine'), None)
    if machine and (surface is None or upstream.get(surface.id) == machine.id):
        # The original CV1 view dimensions originate at the machine edge.
        # The green product drawn on that edge has an independent top surface.
        port = models[machine.model_id].ports['table']
        x, y, z = local_point(machine, *port.point)
        surface = replace(machine, x=x, y=y, z=z)
    datum_z = surface.z if surface else 0.
    dimensions, angles, notes = [], [], []

    def datum(point):
        # Follow the product top plane, including a tilted product in a custom station.
        if surface:
            normal = np.array(local_point(surface, 0, 0, 1)) - (surface.x, surface.y, surface.z)
            if abs(normal[2]) > 1e-8:
                z = surface.z - (normal[0] * (point[0] - surface.x) +
                                 normal[1] * (point[1] - surface.y)) / normal[2]
                return point[0], point[1], float(z)
        return point[0], point[1], datum_z

    def support(part):
        axis = parts.get(upstream.get(part.id))
        return parts.get(upstream.get(axis.id), axis) if axis else None

    def clip(part):
        model = models.get(part.model_id)
        port = model.ports.get('clamp') if model else None
        return local_point(part, *port.point) if port else (part.x, part.y, part.z)

    def silhouette(part, top):
        model = models.get(part.model_id)
        if model:
            # Only the sampled mesh bounds are needed here. The native geometry supplies the view.
            vertices = np.concatenate([tri.reshape(-1, 3) for _, tri in model.surfaces])
            basis = np.array([local_point(part, *axis) for axis in np.eye(3)]) - (part.x, part.y, part.z)
            stations = vertices @ basis + (part.x, part.y, part.z)
            extreme = np.max(stations[:, 2]) if top else np.min(stations[:, 2])
            # The farthest upper/lower face is normally flat. Use the center of that face's envelope.
            rim = stations[np.isclose(stations[:, 2], extreme, atol=.01)]
            low, high = rim.min(axis=0), rim.max(axis=0)
            return tuple((low + high) * .5)
        z = part.height if top else (0 if part.kind != 'backlight' else -part.height)
        return local_point(part, 0, 0, z)

    cameras = [part for part in diagram.parts if part.kind == 'camera']
    lights = [part for part in diagram.parts if part.kind in ('bar', 'ring', 'backlight')]
    for index, camera in enumerate(cameras):
        top = silhouette(camera, True)
        clamp = clip(camera)
        dimensions.append(Dimension('vertical', datum(top), top, 'left', index))
        mount = support(camera)
        if mount:
            rod = mount.x, mount.y, mount.z
            dimensions.append(Dimension('vertical', datum(rod), rod, 'right', index))
            # Use the focal X coordinate but start the extension above the light beams.
            focus_x = (target_world(diagram.focus, detection_origin)[0] if diagram.focus else
                       detection_origin.x if detection_origin else camera.x)
            centre = (focus_x, camera.y, camera.z)
            dimensions.append(Dimension('horizontal', centre, clamp, 'top', index * 2))
            if mount.model_id == 'cv1.bracket':
                # Center of the native CV1 slotted mounting hole, relative to the rod axis.
                hole = local_point(mount, -78, 0, 0)
                dimensions.append(Dimension('horizontal', clamp, hole, 'top', index * 2 + 1))
                notes.append(('M10孔位', hole, 'hole', index))
        notes.append((CABLE_NOTE if camera.model_id == 'cv1.camera' else '相机出线侧预留≥50mm',
                      top, 'cable', index))
        if camera.id in diagram.focus_locked and camera.id not in tabulated:
            hit = aiming(camera, detection_origin)
            if hit:
                angle = 90 - optical_angle(camera, detection_origin)
                notes.append((f'镜头 {hit[1]:.1f} mm / {angle:.1f}°',
                              (camera.x, camera.y, camera.z), 'optical', index))

    lower = 0
    for part in lights:
        clamp = clip(part)
        if clamp[2] < datum(clamp)[2]:
            # The template dimensions to the lower guide/clamp edge, not its screw heads.
            # This landmark was measured from the original CV1 edge in the native part.
            bottom = local_point(part, -7.4, 0., 74.8) if part.model_id == 'cv1.light' else silhouette(part, False)
            dimensions.append(Dimension('vertical', bottom, datum(bottom), 'left', lower))
            mount = support(part)
            if mount:
                rod = mount.x, mount.y, mount.z
                dimensions.append(Dimension('vertical', rod, datum(rod), 'right', lower))
            lower += 1
            if part.id not in diagram.focus_locked:
                continue
        if part.id in tabulated:
            continue
        # On a locked light the requested value is emitter-to-target. Unmodified CV1
        # drawings retain the template's separate mounting-axis-to-table convention.
        locked = part.id in diagram.focus_locked
        focus = aiming(part, detection_origin if locked else surface)
        if focus is None:
            continue
        vertex = focus[0]
        # The example measures from the mounting axis along the light axis to the product.
        # Use the emitter face if there is no catalogue mounting axis.
        vector = np.array(local_point(part, 0, 0, 1)) - (part.x, part.y, part.z)
        mount = support(part)
        if locked:
            endpoint = (part.x, part.y, part.z)
        elif mount and abs(vector[2]) > 1e-8:
            distance = (mount.z - vertex[2]) / vector[2]
            endpoint = tuple(np.asarray(vertex) + vector * distance)
        else:
            endpoint = (part.x, part.y, part.z)
        if math.dist(vertex, endpoint) > .1:
            # A front projection cannot carry the true length of an out-of-plane ray.
            # Label its 3D measurement rather than dimensioning a shortened projection.
            angle = 90 - optical_angle(part, detection_origin if locked else surface)
            plane = detection_origin if locked else surface
            normal = rotate_point(0, 0, 1, plane.yaw, plane.tilt, plane.roll) if plane else (0, 0, 1)
            if abs(vertex[1] - endpoint[1]) > .05 or abs(normal[1]) > 1e-6 or angle > 89.95:
                notes.append((f'光轴 {math.dist(vertex, endpoint):.1f} mm / {angle:.1f}°',
                              endpoint, 'optical', len(notes)))
                continue
            dimensions.append(Dimension('aligned', vertex, endpoint, 'outward'))
            angles.append(LightAngle(vertex, endpoint, (normal[2], 0., -normal[0])))

    if not cameras:
        for part in diagram.parts:
            if part.model_id == 'cv1.bracket':
                notes.append(('M10孔位', local_point(part, -78, 0, 0), 'hole', len(notes)))
    for part in diagram.parts:
        if (part.kind == 'base' and not part.model_id) or (part.kind in ('base', 'mount') and part.cad_file):
            notes.append(('底座固定采用 M10，孔位按安装件确认', (part.x, part.y, part.z), 'hole', len(notes)))
    return dimensions, angles, notes
