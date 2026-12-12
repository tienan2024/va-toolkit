"""SolidWorks annotations for the installation view of the current assembly."""
import math

import numpy as np

from station_drawing_geometry import installation_marks


def apply_installation_marks(doc, view, diagram, models, station_to_sw, denominator):
    from win32com.client import VARIANT, dynamic
    import pythoncom
    from station_export import StationExportError, _note, _read

    transform = np.asarray(_read(view.ModelToViewTransform, 'ArrayData'))
    station_to_view = station_to_sw @ transform[:9].reshape(3, 3) * transform[12] / 1000
    origin = transform[9:11]
    bounds = _read(view, 'GetOutline')
    empty = VARIANT(pythoncom.VT_DISPATCH, None)

    def paper(point):
        return np.asarray(point) @ station_to_view[:, :2] + origin

    # Activate the sheet sketch. Its sketch API uses unscaled meters even
    # though dimension placements and notes use paper meters.
    doc.ActivateView('')
    sketch = doc.SketchManager

    def construct(first, second=None, auxiliary=True):
        sketch.AddToDB = True
        sketch.DisplayWhenAdded = False
        try:
            start = tuple(float(value) * denominator for value in first) + (0.,)
            if second is None:
                return sketch.CreatePoint(*start)
            end = tuple(float(value) * denominator for value in second) + (0.,)
            line = sketch.CreateLine(*start, *end)
            if line and auxiliary:
                line.ConstructionGeometry = True
            return line
        finally:
            sketch.DisplayWhenAdded = True
            sketch.AddToDB = False

    def dimension(nodes, api, position, expected, angular=False):
        doc.ClearSelection2(True)
        for index, node in enumerate(nodes):
            if not node or not node.Select4(index != 0, empty):
                raise StationExportError('无法选中安装图尺寸的参考点或轴线。')
        result = getattr(doc, api)(float(position[0]), float(position[1]), 0.)
        doc.ClearSelection2(True)
        if not result:
            raise StationExportError('SolidWorks 无法创建安装尺寸。')
        result = dynamic.Dispatch(result)
        value = _read(result.GetDimension2(0), 'SystemValue')
        if not math.isclose(value, expected, rel_tol=1e-5, abs_tol=1e-7):
            raise StationExportError(f'安装尺寸回读与画布不一致（{value:.5f} / {expected:.5f}）。')
        result.SetPrecision3(0 if angular else 1, -1, -1, -1)

    dimensions, angles, notes = installation_marks(diagram, models)
    point_cache = {}

    def point(location):
        key = tuple(np.round(location, 9))
        if key not in point_cache:
            point_cache[key] = construct(location)
        return point_cache[key]

    for mark in dimensions:
        a, b = (paper(mark.first), paper(mark.second))
        midpoint = (a+b)/2
        dx, dy = b-a
        if mark.axis == 'vertical' and abs(dy) > .0001:
            side = 1 if mark.lane == 'right' else -1
            edge = bounds[2] if side > 0 else bounds[0]
            location = (np.clip(edge + side * (.012+.007*mark.index), .020, .277), midpoint[1])
            dimension((point(a), point(b)), 'AddVerticalDimension2', location, abs(dy)*denominator)
        elif mark.axis == 'horizontal' and abs(dx) > .0001:
            y = min(.179, max(bounds[3]+.009, a[1]+.020, b[1]+.020)+.008*mark.index)
            dimension((point(a), point(b)), 'AddHorizontalDimension2', (midpoint[0], y), abs(dx)*denominator)
        elif mark.axis == 'aligned' and math.hypot(dx, dy) > .0001:
            side = 1 if dx >= 0 else -1
            offset = np.array((dy, -dx)) * side / math.hypot(dx, dy)
            span = (bounds[2]-midpoint[0]) if side > 0 else (midpoint[0]-bounds[0])
            location = midpoint + offset * min(.047, span+.012)
            line = construct(a, b)
            dimension((line,), 'AddDimension2', location, math.hypot(dx,dy)*denominator)

    for mark in angles:
        origin_point, emitter = paper(mark.vertex), paper(mark.axis)
        vector = emitter-origin_point
        length = np.linalg.norm(vector)
        if length < .0001:
            continue
        side = 1 if vector[0] >= 0 else -1
        material = next((part for part in diagram.parts if part.kind == 'material'), None)
        tangent = np.array((float(side), 0.))
        if material is not None:
            from station_diagram import rotate_point
            tangent = paper(np.asarray(mark.vertex) +
                            np.asarray(rotate_point(side, 0, 0, material.yaw, material.tilt, material.roll))) - origin_point
            if np.linalg.norm(tangent) < 1e-8:
                continue
            tangent /= np.linalg.norm(tangent)
            if tangent[0] * vector[0] < 0:
                tangent = -tangent
        ray = vector / length
        cos_angle = float(np.clip(ray @ tangent, -1., 1.))
        angle = math.acos(cos_angle)
        if not .01 < angle < math.pi-.01:
            continue
        # Keep the arc outside its optics and reach toward the original's left/right margins.
        distance = min(.049, origin_point[0]-.023, .274-origin_point[0], .184-origin_point[1])
        if distance <= .005:
            continue
        middle = ray + tangent
        location = origin_point + middle / np.linalg.norm(middle) * distance
        first = construct(origin_point, origin_point + tangent * (distance+.004))
        second = construct(origin_point, origin_point + ray * (distance+.004))
        dimension((first, second), 'AddDimension2', location, angle, angular=True)

    for label, anchor, lane, index in notes:
        x, y = map(float, paper(anchor))
        x_position = min(.213 if lane == 'cable' else .244, x+.014)
        y_position = min(.172, y+(.015 if lane == 'cable' else .009)+index*.006)
        annotation = _note(doc, label, x_position, y_position, .0026)
        if (annotation.SetLeader3(2, 0, True, False, False, False) != 0 or
                not annotation.SetLeaderAttachmentPointAtIndex(0, x, y, 0.)):
            raise StationExportError(f'无法创建「{label}」的引线。')
