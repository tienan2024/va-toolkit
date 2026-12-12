"""Installation drawing anchors in station coordinates (millimetres)."""
from dataclasses import dataclass, replace
import math

import numpy as np

from station_diagram import aiming, local_point

CABLE_NOTE = '上方需要预留50mm空间作为相机线缆出口'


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


def installation_marks(diagram, models):
    """Use the actual mounted axes and native part landmarks in the front projection."""
    parts = {part.id: part for part in diagram.parts}
    upstream = {mate.child: mate.parent for mate in diagram.mates}
    surface = next((part for part in diagram.parts if part.kind == 'material'), None)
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
            centre = ((detection_origin.x, detection_origin.y, camera.z)
                      if detection_origin else (camera.x, camera.y, camera.z))
            dimensions.append(Dimension('horizontal', centre, clamp, 'top', index * 2))
            if mount.model_id == 'cv1.bracket':
                # Center of the native CV1 slotted mounting hole, relative to the rod axis.
                hole = local_point(mount, -78, 0, 0)
                dimensions.append(Dimension('horizontal', clamp, hole, 'top', index * 2 + 1))
                notes.append(('M10孔位', hole, 'hole', index))
        notes.append((CABLE_NOTE if camera.model_id == 'cv1.camera' else '相机出线侧预留≥50mm',
                      top, 'cable', index))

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
            continue
        focus = aiming(part, surface)
        if focus is None:
            continue
        vertex = focus[0]
        # The example measures from the mounting axis along the light axis to the product.
        # Use the emitter face if there is no catalogue mounting axis.
        vector = np.array(local_point(part, 0, 0, 1)) - (part.x, part.y, part.z)
        mount = support(part)
        if mount and abs(vector[2]) > 1e-8:
            distance = (mount.z - vertex[2]) / vector[2]
        else:
            distance = float((np.asarray(clamp) - vertex) @ vector)
        endpoint = tuple(np.asarray(vertex) + vector * distance)
        if math.dist(vertex, endpoint) > .1:
            dimensions.append(Dimension('aligned', vertex, endpoint, 'outward'))
            angles.append(LightAngle(vertex, endpoint))

    if not cameras:
        for part in diagram.parts:
            if part.model_id == 'cv1.bracket':
                notes.append(('M10孔位', local_point(part, -78, 0, 0), 'hole', len(notes)))
    for part in diagram.parts:
        if (part.kind == 'base' and not part.model_id) or (part.kind in ('base', 'mount') and part.cad_file):
            notes.append(('底座固定采用 M10，孔位按安装件确认', (part.x, part.y, part.z), 'hole', len(notes)))
    return dimensions, angles, notes
