"""Canvas callouts for mechanical references, optical distances and two-point measurements."""
from dataclasses import dataclass
import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainterPath, QPen

from station_diagram import MAX_COORD, OPTICAL, aiming, local_point, optical_angle, project, rotate_point
from station_focus import FOCUS_TOLERANCE_MM
from station_mates import mate_ports, ports_for, position, rotation, slider_values, target_on_port

OPTIC_INK = {'camera': '#174d78', 'bar': '#8a4a16', 'ring': '#8a4a16', 'backlight': '#8a4a16'}
MATE_INK = '#176b64'
MEASURE_INK = '#613a8a'
FOCUS_INK = '#983d68'


@dataclass(frozen=True)
class Mark:
    label: str
    owner: str
    point: tuple[float, float, float]
    color: str


@dataclass(frozen=True)
class Note:
    anchor: QPointF
    text: str
    ink: str
    offset: tuple
    priority: int
    field: str = ''


def optical_target(scene):
    """Allow editing through a bracket or rail only when it carries exactly one optic."""
    selected = scene.parts.get(scene.selected)
    if not selected:
        return None
    if selected.part.kind in OPTICAL:
        return selected.part
    if selected.part.kind not in ('mount', 'guide', 'base'):
        return None
    found = []
    for item in scene.parts.values():
        if item.part.kind not in OPTICAL:
            continue
        key = item.part.id
        while key in scene.mates:
            key = scene.mates[key].parent
            if key == scene.selected:
                found.append(item.part)
                break
    return found[0] if len(found) == 1 else None


def measurement_marks(scene):
    points = {}
    surface = scene.datum()
    for ident, item in scene.parts.items():
        if item.model and item.model.background and not scene.show_reference:
            continue
        part = item.part
        origin = part.x, part.y, part.z
        color = OPTIC_INK.get(part.kind, MATE_INK)
        label = ('镜头中心' if part.kind == 'camera' else '发光面中心' if part.kind in OPTICAL
                 else '料面中心' if part.kind == 'material' else '安装基准')
        points[ident, 'origin'] = Mark(label, part.name, origin, color)
        for key, port in ports_for(part, scene.models).items():
            points[ident, key] = Mark(port.label, part.name, local_point(part, *port.point), MATE_INK)
        result = aiming(part, surface)
        if result and max(map(abs, result[0])) <= MAX_COORD*2:
            points[ident, 'hit'] = Mark(surface_hit_label(result[0], surface), part.name, result[0], color)
    if scene.shows_focus():
        points[None, 'focus'] = Mark('共同焦点', surface.name if surface else 'Z=0 基准面',
                                     scene.focus_point(), FOCUS_INK)
    return points


def surface_hit_label(point, surface):
    if surface is None:
        return 'Z=0 基准面交点'
    x, y, _ = rotation(surface).T @ (np.asarray(point)-position(surface))
    return ('料面落点' if abs(x) <= surface.length/2 and abs(y) <= surface.width/2
            else '料面延伸面交点')


class Callouts:
    """Project physical points, then draw screen-sized annotation text and markers."""

    def __init__(self, painter, scene, rect):
        self.painter = painter
        self.view = scene.view
        self.transform = painter.worldTransform()
        self.area = scene.drawing_area(painter, rect).adjusted(7, 7, -7, -7)
        self.notes = []
        self.fields = {}
        self.reserved = []
        self.bodies = []
        self.selected_body = QRectF()
        for key, item in scene.parts.items():
            if item.model and item.model.background:
                continue
            body = self.transform.mapRect(item.sceneBoundingRect())
            if body.intersects(self.area):
                self.bodies.append(body)
                if key == scene.selected:
                    self.selected_body = body
        painter.save()
        painter.resetTransform()
        font = painter.font()
        font.setPixelSize(17 if scene.exporting else 13)
        painter.setFont(font)
        self.font = QFont(font)

    def draw_orientation(self):
        """Orthographic views have a physical scale. In axonometry each axis is foreshortened differently."""
        if self.area.width() < 240 or self.area.height() < 150:
            return
        p = self.painter
        font = QFont(self.font)
        font.setPixelSize(max(11, font.pixelSize() - 2))
        font.setBold(True)
        p.setFont(font)
        axes = zip('XYZ', ((1,0,0), (0,1,0), (0,0,1)), ('#905034', '#397665', '#37668e'))
        corner = QPointF(self.area.left()+35, self.area.bottom()-34)
        for name, vector, ink in axes:
            dx, dy = project(vector, self.view)
            if abs(dx)+abs(dy) < .01:
                continue
            tip = corner + QPointF(21*dx, 21*dy)
            p.setPen(QPen(QColor(ink), 1.7))
            p.drawLine(corner, tip)
            p.setBrush(QColor(ink))
            p.drawEllipse(tip, 1.8, 1.8)
            label = tip + QPointF(9*dx, 9*dy)
            p.drawText(QRectF(label.x()-7, label.y()-7, 14, 14), Qt.AlignmentFlag.AlignCenter, name)
        corner_width = 78
        if self.view != 'axon':
            pixels_per_mm = math.hypot(self.transform.m11(), self.transform.m12())
            wanted = 76 / pixels_per_mm
            decade = 10 ** math.floor(math.log10(wanted))
            mm = max(s * decade for s in (1, 2, 5) if s * decade <= wanted * (1+1e-9))
            length = mm * pixels_per_mm
            x, y = self.area.left()+83, self.area.bottom()-21
            p.setPen(QPen(QColor('#465a69'), 1.4))
            p.drawLine(QPointF(x, y), QPointF(x+length, y))
            for end in (x, x+length):
                p.drawLine(QPointF(end, y-4), QPointF(end, y+1))
            p.drawText(QRectF(x-12, y-24, length+24, 18), Qt.AlignmentFlag.AlignCenter, f'{mm:g} mm')
            corner_width = 100 + length
        self.reserved.append(QRectF(self.area.left(), self.area.bottom()-66, corner_width, 66))
        p.setFont(self.font)

    def screen(self, point):
        return self.transform.map(QPointF(*project(point, self.view)))

    def mark(self, point, color, radius=4):
        self.painter.setPen(QPen(QColor('#ffffff'), 1.4))
        self.painter.setBrush(QColor(color))
        self.painter.drawEllipse(self.screen(point), radius, radius)

    def crosshair(self, point):
        center = self.screen(point)
        p = self.painter
        p.setBrush(Qt.BrushStyle.NoBrush)
        for color, width in (('#ffffff', 3.6), (FOCUS_INK, 1.65)):
            p.setPen(QPen(QColor(color), width))
            p.drawEllipse(center, 6, 6)
            for dx, dy in ((1,0), (-1,0), (0,1), (0,-1)):
                p.drawLine(center + QPointF(4*dx,4*dy), center + QPointF(11*dx,11*dy))

    def line(self, a, b, color, *, dashed=False):
        self.painter.setPen(QPen(QColor(color), 1.4,
                                  Qt.PenStyle.DashLine if dashed else Qt.PenStyle.SolidLine))
        self.painter.drawLine(self.screen(a), self.screen(b))

    def badge(self, point, label, color, offset=(14, -21), *, priority=2, field=''):
        anchor = self.screen(point)
        if self.area.contains(anchor):
            self.notes.append(Note(anchor, label, color, offset, priority, field))

    def _place(self, note, width, height):
        if width > self.area.width() or height > self.area.height():
            return None
        anchor, body = note.anchor, self.selected_body
        # Put installation references to the left and optical dimensions to the right.
        # Try both sides near the edge of the sheet and move less important labels into free rows.
        preferred = -1 if note.ink == MATE_INK else 1
        if note.field == 'degrees':
            preferred = note.offset[0]
        best, best_cost = None, math.inf
        for side in (preferred, -preferred):
            near = anchor.x() + 24 if side > 0 else anchor.x() - 24 - width
            outside = near if body.isEmpty() else (
                max(near, body.right()+18) if side > 0 else min(near, body.left()-18-width))
            for start in (near, outside, near + side*68):
                x = min(max(start, self.area.left()), self.area.right()-width)
                for shift in (0, 1, -1, 2, -2, 3, -3):
                    top = anchor.y()+note.offset[1]+shift*(height+5)
                    y = min(max(top, self.area.top()), self.area.bottom()-height)
                    box = QRectF(x, y, width, height)
                    if box.contains(anchor) or any(box.adjusted(-4,-3,4,3).intersects(b) for b in self.reserved):
                        continue
                    edge_x = min(max(anchor.x(), box.left()), box.right())
                    distance = math.hypot(edge_x-anchor.x(), box.center().y()-anchor.y())
                    cost = distance + (38 if side != preferred else 0)
                    if cost >= best_cost:
                        continue
                    for obstacle in self.bodies:
                        overlap = box.intersected(obstacle)
                        if not overlap.isEmpty():
                            cost += 135 * overlap.width()*overlap.height() / (width*height)
                    if cost < best_cost:
                        best, best_cost = box, cost
        return best

    def finish(self):
        p = self.painter
        placed = []
        for note in sorted(self.notes, key=lambda n: n.priority):
            font = QFont(self.font)
            important = note.priority <= 1
            font.setWeight(QFont.Weight.DemiBold if important else QFont.Weight.Normal)
            if not important:
                font.setPixelSize(font.pixelSize() - 1)
            metrics = QFontMetricsF(font)
            text = metrics.elidedText(note.text, Qt.TextElideMode.ElideRight, max(1., self.area.width()-16))
            width = metrics.horizontalAdvance(text) + (16 if important else 12)
            if note.field:
                width = max(94., width + 14)
            box = self._place(note, width, metrics.height() + (9 if important else 5))
            if box is None:
                continue
            if note.field:
                self.fields[note.field] = box
            self.reserved.append(box)
            placed.append((note, box, font, text, important))

        # Paint leaders first so they never run across the printed text of neighbouring labels.
        for note, box, _, _, _ in placed:
            side = -1 if note.anchor.x() <= box.center().x() else 1
            edge = QPointF(box.left() if side < 0 else box.right(), box.center().y())
            elbow = edge + QPointF(7*side, 0)
            line = QColor(note.ink)
            line.setAlpha(160)
            p.setPen(QPen(line, 1.0))
            p.drawLine(note.anchor, elbow)
            p.drawLine(elbow, edge)
        for note, box, font, text, important in placed:
            p.setFont(font)
            ink = QColor(note.ink)
            border = QColor(ink)
            border.setAlpha(130 if important else 45)
            p.setPen(QPen(border, 1))
            p.setBrush(QColor('#fff7ee' if note.field else '#ffffff'))
            p.drawRoundedRect(box, 6 if note.field else 3, 6 if note.field else 3)
            p.setPen(ink)
            p.drawText(box.adjusted(0, 0, -13 if note.field else 0, 0), Qt.AlignmentFlag.AlignCenter, text)
            if note.field:
                # Small pencil, drawn in logical pixels so it scales with the display.
                tip = QPointF(box.right()-15, box.center().y()+3)
                p.setPen(QPen(ink, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
                p.drawLine(tip, tip+QPointF(6, -6))
                p.setPen(QPen(ink, 1))
                p.drawLine(tip+QPointF(-1, 1), tip+QPointF(0, 0))

    def angle(self, origin, hit, normal, tangent, color):
        ray = np.asarray(hit) - origin
        distance = np.linalg.norm(ray)
        axis = ray/distance
        baseline = axis - normal * (normal @ axis)
        magnitude = np.linalg.norm(baseline)
        baseline = baseline/magnitude if magnitude > 1e-8 else tangent
        radius = min(distance*.55, 68)
        endpoint = np.asarray(origin) + baseline*radius*1.22
        self.line(origin, endpoint, color, dashed=True)
        path = QPainterPath()
        for index, fraction in enumerate(np.linspace(0, 1, 17)):
            direction = baseline*(1-fraction) + axis*fraction
            point = np.asarray(origin) + direction*(radius/np.linalg.norm(direction))
            if index == 0:
                path.moveTo(self.screen(point))
            else:
                path.lineTo(self.screen(point))
        self.painter.setPen(QPen(QColor(color), 1.25))
        self.painter.setBrush(Qt.BrushStyle.NoBrush)
        self.painter.drawPath(path)


def _midpoint(a, b):
    return tuple((x+y)/2 for x, y in zip(a, b))


def _draw_optical(callouts, part, marks, surface, *, editable=False):
    origin = marks[part.id, 'origin']
    hit = marks.get((part.id, 'hit'))
    callouts.mark(origin.point, origin.color)
    if not editable:
        callouts.badge(origin.point, origin.label, origin.color)
    if not hit:
        return
    callouts.line(origin.point, hit.point, origin.color)
    callouts.mark(hit.point, origin.color)
    if not editable:
        callouts.badge(hit.point, hit.label, origin.color, (10, 8))
    angle = 90 - optical_angle(part, surface)
    if angle > .5 and callouts.view != 'top':
        normal = np.asarray((0, 0, 1) if surface is None else
                            rotate_point(0, 0, 1, surface.yaw, surface.tilt, surface.roll))
        tangent = np.asarray((1, 0, 0) if surface is None else
                             rotate_point(1, 0, 0, surface.yaw, surface.tilt, surface.roll))
        callouts.angle(hit.point, origin.point, normal, tangent, origin.color)
    distance = math.dist(origin.point, hit.point)
    mid = _midpoint(origin.point, hit.point)
    if editable:
        # Read true 3D values. The current projection only determines the label positions.
        below = callouts.screen(origin.point).y() > callouts.screen(hit.point).y()
        side = 1 if callouts.screen(origin.point).x() > callouts.screen(hit.point).x() else -1
        callouts.badge(hit.point, f'∠ {angle:.2f}°', origin.color, (side, 14 if below else -37),
                       priority=0, field='degrees')
        callouts.badge(mid, f'{distance:.2f} mm', origin.color, (0, -14), priority=0, field='distance')
    else:
        callouts.badge(mid, f'沿轴 {distance:.1f} mm · 对料面 {angle:.1f}°',
                       origin.color, (12, -13), priority=1)


def _draw_mate(callouts, scene, mate, *, preview):
    parts = {ident: item.part for ident, item in scene.parts.items()}
    plug, socket = mate_ports(mate, parts, scene.models)
    child, parent = parts[mate.child], parts[mate.parent]
    anchor = local_point(child, *plug.point)
    target = target_on_port(parent, socket, plug, np.asarray(anchor))
    if preview:
        callouts.line(anchor, target, MATE_INK, dashed=True)
        callouts.mark(target, MATE_INK, 6)
        callouts.badge(target, f'松开配合 · {socket.label}', MATE_INK, (11, 10), priority=0)
    elif socket.motion == 'slide':
        start = local_point(parent, *socket.point)
        # In front elevation a guide running into the screen projects to one
        # point. Three stacked travel labels there obscure the editable ray.
        if math.dist(project(start, callouts.view), project(anchor, callouts.view)) < .05:
            return
        travel, _ = slider_values(child, parent, plug, socket)
        callouts.line(start, anchor, MATE_INK)
        callouts.mark(start, MATE_INK)
        callouts.mark(anchor, MATE_INK)
        callouts.badge(start, '光杆起点', MATE_INK)
        callouts.badge(anchor, plug.label, MATE_INK)
        callouts.badge(_midpoint(start, anchor), f'沿杆 {travel:.1f} mm', MATE_INK, (8, -25), priority=1)
    else:
        callouts.mark(anchor, MATE_INK)
        callouts.badge(anchor, f'{plug.label} ↔ {socket.label}', MATE_INK)


def draw_callouts(scene, painter, rect):
    callouts = Callouts(painter, scene, rect)
    if not scene.exporting:
        scene.edit_regions = {}
    try:
        callouts.draw_orientation()
        if not (scene.dimensions or scene.measuring or scene.measure_points or scene.snap_target or scene.shows_focus()):
            return
        marks = measurement_marks(scene)
        selected = scene.parts.get(scene.selected)
        if selected and scene.dimensions and not scene.measuring:
            part = selected.part
            mate = scene.mates.get(part.id)
            optic = optical_target(scene)
            if optic:
                editing = not (scene.exporting or scene.picking_focus or scene.dragging_part)
                _draw_optical(callouts, optic, marks, scene.datum(), editable=editing)
            elif not mate:
                reference = marks.get((part.id, 'origin'))
                if reference:
                    callouts.mark(reference.point, reference.color)
                    coords = ' / '.join(f'{axis} {value:.1f}' for axis, value in zip('XYZ', reference.point))
                    callouts.badge(reference.point, coords, reference.color)
            if mate:
                _draw_mate(callouts, scene, mate, preview=False)
        if scene.snap_target and not scene.exporting:
            _draw_mate(callouts, scene, scene.snap_target, preview=True)
        if scene.measuring and not scene.exporting:
            for mark in marks.values():
                callouts.mark(mark.point, mark.color, 3)
        pair = [marks[key] for key in scene.measure_points if key in marks]
        for label, mark in zip(('A', 'B'), pair):
            callouts.mark(mark.point, MEASURE_INK, 5)
            callouts.badge(mark.point, f'{label} · {mark.label}', MEASURE_INK)
        if len(pair) == 2:
            a, b = (mark.point for mark in pair)
            callouts.line(a, b, MEASURE_INK)
            callouts.badge(_midpoint(a, b), f'A–B  {math.dist(a, b):.1f} mm', MEASURE_INK, (10, -13), priority=0)
        if scene.dimensions and not scene.measuring:
            for ident, item in scene.parts.items():
                if item.model is None:
                    origin = marks[ident, 'origin']
                    callouts.badge(origin.point, item.part.name, '#415669', priority=3)
        focus = marks.get((None, 'focus'))
        if focus:
            callouts.crosshair(focus.point)
            if scene.dimensions and not scene.measuring:
                label = '共同焦点'
                if surface_hit_label(focus.point, scene.datum()) == '料面延伸面交点':
                    label = '共同焦点 · 延伸面'
                callouts.badge(focus.point, label, FOCUS_INK, (16, 12), priority=1)
        callouts.finish()
        if callouts.fields:
            scene.edit_regions = {key: (optic.id, box) for key, box in callouts.fields.items()}
    finally:
        painter.restore()
