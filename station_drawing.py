"""SolidWorks annotations for the installation view of the current assembly."""
import math

import numpy as np

from station_drawing_geometry import focus_rows, installation_marks


def _draw_focus_table(rows, paper, construct, note):
    """Use the free area left of the title block instead of crossing the focus with dimensions."""
    # All positions are paper metres. The native sketch and annotations remain editable
    # in SW and the DWG, including the letter identifying each optical path.
    columns = (.017, .030, .076, .104, .135)
    pitch, bottom = .006, .012
    top = bottom + pitch * (len(rows) + 1)
    for x in columns:
        construct((x, bottom), (x, top), auxiliary=False)
    for i in range(len(rows)+2):
        y = top - i*pitch
        construct((columns[0], y), (columns[-1], y), auxiliary=False)

    def write_row(i, values):
        for x, text in zip(columns, values):
            note(text, x+.0025, top-i*pitch-.0015, .0026)

    write_row(0, ('编号', '光学部件', '对料面角度', '沿光轴距离 / mm'))
    labels = []
    for i, row in enumerate(rows):
        letter = chr(ord('A') + i)
        name = row.name if len(row.name) <= 13 else row.name[:12] + '…'
        write_row(i+1, (letter, name, f'{row.angle:.2f}°', f'{row.distance:.2f}'))
        start, end = paper(row.start), paper(row.end)
        # A shallow angle may intersect the infinite product plane far outside
        # the drawing. Clip only the displayed segment, never the table values.
        delta = end - start
        fraction = 1.
        for base, step, low, high in zip(start, delta, (.021, .058), (.276, .184)):
            if abs(step) > 1.e-10:
                fraction = min(fraction, ((high if step > 0 else low) - base) / step)
        end = start + max(0., fraction) * delta
        ray = start - end
        if np.linalg.norm(ray) > .0001:
            construct(start, end)
        side = -1 if ray[0] < -.0001 else 1
        # Keep letters beside the ray, away from its tip and the common target.
        centre = end + ray * .68
        x, y = centre + (.003*side, .0015)
        while any(abs(x-xx) < .005 and abs(y-yy) < .005 for xx, yy in labels):
            x += .006*side
        labels.append((x, y))
        note(letter, float(x-.0009), float(y), .003)


def apply_installation_marks(doc, view, diagram, models, station_to_sw, denominator, *, focus_table=False):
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
        precision = 1
        if angular:
            degrees = math.degrees(expected)
            precision = 0 if math.isclose(degrees, round(degrees), abs_tol=1e-5) else 2
        result.SetPrecision3(precision, -1, -1, -1)

    # The slot sweeps an annulus about the actual guide axis. Dimension only
    # the lowest pair, as the four CV1 supports share the same slot profile.
    from station_installation import drilling_rings
    rings = sorted(drilling_rings(diagram), key=lambda r: r[0][2])
    for index, (pivot, near, far) in enumerate(rings):
        center = paper(pivot)
        for radius, side in ((near, 1), (far, -1)):
            sketch.AddToDB = True
            try:
                circle = sketch.CreateCircleByRadius(float(center[0]*denominator),
                                                     float(center[1]*denominator), 0., radius/1000.)
                if not circle:
                    raise StationExportError('无法创建底座槽孔的孔心范围圆。')
                circle.ConstructionGeometry = True
            finally:
                sketch.AddToDB = False
            if index == 0:
                where = (float(center[0]+side*.026), float(max(.050, center[1]-.021)))
                dimension((circle,), 'AddDiameterDimension2', where, 2 * radius / 1000.)

    rows = focus_rows(diagram) if focus_table else []
    dimensions, angles, notes = installation_marks(diagram, models, {row.ident for row in rows})
    if rows:
        _draw_focus_table(rows, paper, construct, lambda *args: _note(doc, *args))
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
            y = min(.191, max(bounds[3]+.009, a[1]+.017, b[1]+.017)+.008*mark.index)
            dimension((point(a), point(b)), 'AddHorizontalDimension2', (midpoint[0], y), abs(dx)*denominator)
        elif mark.axis == 'aligned' and math.hypot(dx, dy) > .0001:
            side = 1 if dx >= 0 else -1
            offset = np.array((dy, -dx)) * side / math.hypot(dx, dy)
            span = (bounds[2]-midpoint[0]) if side > 0 else (midpoint[0]-bounds[0])
            gap = min(.055, max(.018, span-.002))
            if dy < 0:
                gap = min(.026, gap)
            location = midpoint + offset * gap
            line = construct(a, b)
            dimension((line,), 'AddDimension2', location, math.hypot(dx,dy)*denominator)

    for mark in angles:
        origin_point, emitter = paper(mark.vertex), paper(mark.axis)
        vector = emitter-origin_point
        length = np.linalg.norm(vector)
        if length < .0001:
            continue
        side = 1 if vector[0] >= 0 else -1
        # The reference is the trace of the actual surface in the X/Z plane.
        # Its local X axis can point into the page after a 90° yaw.
        tangent = paper(np.asarray(mark.vertex) + mark.tangent) - origin_point
        tangent /= np.linalg.norm(tangent)
        if tangent @ vector < 0:
            tangent = -tangent
        ray = vector / length
        cos_angle = float(np.clip(ray @ tangent, -1., 1.))
        angle = math.acos(cos_angle)
        if not .01 < angle < math.pi-.01:
            continue
        # Keep angle arcs inside the vertical dimension lanes, away from the
        # mounting-hole/cable notes and the title block. Use the actual ray quadrant.
        horizontal_room = bounds[2]-origin_point[0] if side > 0 else origin_point[0]-bounds[0]
        vertical_room = (.168-origin_point[1]) if vector[1] > 0 else (origin_point[1]-.054)
        distance = min(.039 if vector[1] > 0 else .026, horizontal_room+.004,
                       origin_point[0]-.023, .274-origin_point[0], vertical_room)
        if distance <= .005:
            continue
        middle = ray + tangent
        location = origin_point + middle / np.linalg.norm(middle) * distance
        first = construct(origin_point, origin_point + tangent * (distance+.004))
        second = construct(origin_point, origin_point + ray * (distance+.004))
        dimension((first, second), 'AddDimension2', location, angle, angular=True)

    occupied = []
    for label, anchor, lane, index in notes:
        x, y = map(float, paper(anchor))
        # Route cable and hole leaders on opposite sides of the top dimensions.
        # Short installation notes can share a side but never the same row.
        if lane == 'cable':
            side, preferred = -1, max(y+.009, bounds[3]-.006)
        elif lane == 'hole':
            side, preferred = 1, max(y+.011, bounds[3]-.014)
        else:
            side, preferred = (-1 if x < (bounds[0]+bounds[2])/2 else 1), y-.014
        width = .003 + sum(.00265 if ord(c) > 127 else .00175 for c in label)
        if side < 0:
            x_position = max(.016, min(x-.020, bounds[0]-.005)-width)
        else:
            x_position = min(.280-width, max(x+.020, bounds[2]+.006))
        rows = (.054+i*.007 for i in range(19))
        free = [row for row in rows if all(s != side or abs(row-yy) > .006 for s, yy in occupied)]
        if not free:
            raise StationExportError('安装注释超出 A4 图面容量，请分工位出图。')
        y_position = min(free, key=lambda v: abs(v-preferred))
        occupied.append((side, y_position))
        annotation = _note(doc, label, x_position, y_position, .0026)
        if (annotation.SetLeader3(2, 0, True, False, False, False) != 0 or
                not annotation.SetLeaderAttachmentPointAtIndex(0, x, y, 0.)):
            raise StationExportError(f'无法创建「{label}」的引线。')
