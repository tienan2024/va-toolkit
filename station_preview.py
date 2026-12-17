"""Dimensioned model sheets and a true-scale X/Z projection of mounting slots.

All annotations take their measurements from the same station snapshot. The
SolidWorks bitmap is used for display only, never as a measurement source.
"""
from itertools import product
import math
import threading

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QFont, QGuiApplication, QImage, QPainter,
                           QPainterPath, QPen, QPolygonF)

from station_installation import (BACK, CABLE, FAR, HALF_WIDTH, NEAR, SLOT_LENGTH,
                                  SLOT_WIDTH, THREAD, TOE)

NAVY, INK, GREY, RULE = '#122D45', '#16344D', '#456278', '#C9D7E1'
TEAL, ORANGE, RED, BLUE = '#006C65', '#A65009', '#B32E30', '#135397'
PAPER, TINT = '#FFFFFF', '#EDF5F8'
WIDTH, HEIGHT = 2160, 1520
VIEW = QRectF(40, 136, 1296, 1060)
RIGHT = 1374


def _pair(xz):
    return '   '.join(f'{v:+.2f}' if abs(v) >= .005 else '0.00' for v in xz)


def _angle(mount):
    return round(math.degrees(math.atan2(mount.direction[1], mount.direction[0])), 2) % 360


def _color(ray):
    return BLUE if ray.kind == 'camera' else ORANGE


def _pen(color, width, dashed=False):
    pen = QPen(QColor(color), width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    if dashed:
        pen.setStyle(Qt.PenStyle.DashLine)
    return pen


def _line(p, a, b, color=RULE, width=2, dashed=False):
    p.setPen(_pen(color, width, dashed))
    p.drawLine(a, b)


def _text(p, x, y, value, size=26, color=INK, bold=False, limit=None):
    font = QFont('Microsoft YaHei UI')
    font.setPixelSize(size)
    font.setBold(bold)
    p.setFont(font)
    p.setPen(QColor(color))
    if limit is not None:
        value = p.fontMetrics().elidedText(value, Qt.TextElideMode.ElideRight, int(limit))
    p.drawText(QPointF(x, y), value)


def _dot(p, xy, radius, color, edge=PAPER, width=3):
    p.setBrush(QColor(color))
    p.setPen(_pen(edge, width))
    p.drawEllipse(xy, radius, radius)


def _badge(p, xy, value, color):
    radius = 23 if len(value) <= 2 else 29
    _dot(p, xy, radius, color)
    _text(p, 0, 0, '', 23, PAPER, True)
    p.drawText(QRectF(xy.x()-radius, xy.y()-radius, radius*2, radius*2),
               Qt.AlignmentFlag.AlignCenter, value)


def _focus(p, point):
    _dot(p, point, 12, PAPER, '#AA1856', 4)
    for v in (QPointF(21, 0), QPointF(0, 21)):
        _line(p, point-v, point+v, '#AA1856', 3)


def _row(p, y, text):
    p.fillRect(QRectF(RIGHT, y, 746, 60), TINT)
    _text(p, RIGHT+18, y+41, text, 28, NAVY, True)


def _frame(p, plan, title, orientation, height):
    p.fillRect(QRectF(0, 0, WIDTH, 105), NAVY)
    p.fillRect(QRectF(0, 0, 15, 105), '#20B7A2')
    _text(p, 45, 69, title, 43, PAPER, True)
    _text(p, 540, 67, plan.title, 31, '#DAEDF5', False, 780)
    _text(p, RIGHT, 65, orientation, 26, PAPER, True, 755)
    y = height - 284
    p.fillRect(QRectF(40, y, 2080, 160), TINT)
    space = plan.space
    has_camera = any(r.kind == 'camera' for r in plan.rays)
    _text(p, 64, y+49, '安装包络   X 宽 × Y 深 × Z 高', 27, TEAL, True)
    if space:
        size = ' × '.join(map(str, space.required))
        _text(p, 64, y+118, f'{size} mm' + ('   估算' if space.estimated else ''), 44, NAVY, True)
        for i, letter in enumerate('XYZ'):
            x = 817+i*430
            _text(p, x, y+49, f'{letter}  相对焦点 / mm', 25, GREY)
            # Round outward at both ends. The size is the rounded span, not
            # the difference of two independently rounded coordinates.
            a = math.floor((space.low[i]-plan.focus[i])*100+1e-6)/100
            b = math.ceil((space.high[i]-plan.focus[i])*100-1e-6)/100
            _text(p, x, y+111, f'{a:+.2f}  ～  {b:+.2f}', 29, INK, True)
    else:
        _text(p, 64, y+111, '缺少完整的安装件边界，无法确定空间', 30, RED, True)
    note = '含相机上方至少 50 mm 出线空间' if has_camera else '当前没有相机'
    _text(p, 46, y+210, note + '   ·   按当前安装姿态计算，不含机台、产品及滚筒。', 26, INK, True)
    _text(p, 46, y+258, '孔位按公称杆径沿槽中心线估算。实际制孔前复核端部余量、垫圈、工具空间和现场干涉。'
          if plan.mounts else '底座缺少已核准的槽孔几何，不推算螺孔位置。', 24, GREY)
    if plan.unknown:
        _text(p, RIGHT, y+255, '未计算槽孔   ' + '、'.join(plan.unknown), 23, RED, True, 750)


def _render(path, height, draw):
    app = QGuiApplication.instance()
    if app is None:
        if threading.current_thread() is not threading.main_thread():
            raise RuntimeError('绘制安装标注需要先初始化 Qt 图形环境。')
        # Direct calls of export_station outside the desktop application.
        from PySide6.QtWidgets import QApplication
        app = QApplication([])
    image = QImage(WIDTH, height, QImage.Format.Format_RGB32)
    if image.isNull():
        raise RuntimeError('无法创建安装标注图，请减少工位部件数量后重试。')
    image.fill(QColor(PAPER))
    p = QPainter(image)
    try:
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing |
                         QPainter.RenderHint.SmoothPixmapTransform)
        draw(p)
    finally:
        p.end()
    if not image.save(str(path), 'PNG'):
        raise OSError(f'无法写入安装标注图 {path.name}')


def _legend(p, plan):
    _row(p, 136, '光路     /     与检测面夹角、沿光轴距离')
    y = 251
    for ray in plan.rays:
        _badge(p, QPointF(RIGHT+25, y-10), ray.label, _color(ray))
        name = ray.name + (f'  ·  {ray.base}' if ray.base else '')
        _text(p, RIGHT+62, y, name, 25, INK, True, 294)
        _text(p, RIGHT+371, y, f'{ray.degrees:.2f}°', 26, _color(ray), True)
        dist = f'{ray.distance:.2f} mm' if ray.hit else '无交点'
        _text(p, RIGHT+529, y, dist, 26, _color(ray) if ray.hit else RED, True)
        y += 70
    if not plan.rays:
        _text(p, RIGHT+15, y, '没有相机或光源', 25, GREY)
        y += 70
    _text(p, RIGHT+3, y-6, '距离从镜头或发光面量至实际交点。十字为设定焦点。', 23, GREY)
    y += 33
    if not plan.mounts:
        _row(p, y, '安装基准')
        _text(p, RIGHT+12, y+118, '未识别可计算的 CV1 贴墙底座', 26, GREY)
        return
    _row(p, y, f'底座     /     M{THREAD:g} 槽孔中心线可调范围')
    y += 113
    _text(p, RIGHT+5, y, f'槽长 {SLOT_LENGTH:g} × 宽 {SLOT_WIDTH:g} mm    ·    距光杆轴心 {NEAR:g} ～ {FAR:g} mm',
          25, TEAL, True)
    y += 51
    _text(p, RIGHT+5, y, '基准为焦点在安装墙面的投影 O，以下均为 X / Z，单位 mm', 22, GREY)
    y += 49
    for x, t in [(0,'底座'),(90,'轴心距 O'),(250,'近端孔心'),(505,'远端孔心')]:
        _text(p, RIGHT+x, y, t, 23, GREY, True)
    for m in plan.mounts:
        y += 67
        _line(p, QPointF(RIGHT, y-44), QPointF(2120, y-44))
        c = RED if m.conflicts else TEAL
        _text(p, RIGHT+7, y, m.label, 25, c, True)
        _text(p, RIGHT+90, y, f'{math.hypot(*m.xz(plan.focus)):.2f}', 24, INK)
        for x, r in [(250, NEAR), (505, FAR)]:
            _text(p, RIGHT+x, y, _pair(m.xz(plan.focus, r)), 22, c, True, 242)
    y += 72
    issues = [m.label for m in plan.mounts if m.conflicts]
    _text(p, RIGHT+5, y, ('当前姿态疑似干涉   ' + '、'.join(issues)) if issues else
          '当前包络初筛未见干涉，旋转范围见《底座孔位图》。', 24,
          RED if issues else TEAL, True, 740)


def _pin(p, position, preferred, label, color, taken):
    # Search outside the crowded optical paths before placing a leader label.
    angle = math.atan2(preferred.y(), preferred.x())
    for radius in (56, 94, 138, 190, 256):
        for turn in (0, .48, -.48, 1., -1., 1.55, -1.55, 2.3, -2.3, math.pi):
            at = position + QPointF(math.cos(angle+turn), math.sin(angle+turn))*radius
            box = QRectF(at.x()-29, at.y()-29, 58, 58)
            if VIEW.adjusted(4, 4, -4, -4).contains(box) and not any(box.intersects(b) for b in taken):
                _line(p, position, at, PAPER, 6)
                _line(p, position, at, color, 3)
                _dot(p, position, 6, color)
                _badge(p, at, label, color)
                taken.append(box)
                return


def _iso_frame(plan, matrix, full):
    """Enlarge small assemblies within a large machine. Keep every measured
    part, all intersections and cable clearance inside the annotated view."""
    if matrix is None or not plan.space or not plan.rays:
        return full
    corners = list(product(*zip(plan.space.low, plan.space.high)))
    points = [*corners, plan.focus, *(r.hit for r in plan.rays if r.hit)]
    pixels = np.column_stack((points, np.ones(len(points)))) @ matrix
    low, high = pixels.min(axis=0), pixels.max(axis=0)
    size = np.array((full.width(), full.height()))
    zoom = min(1.6, min(size / np.maximum((high-low)*1.24, 1.)))
    if zoom <= 1:
        return full
    left = np.clip((low+high-size/zoom)/2, 0., size-size/zoom)
    return QRectF(*left, *(size/zoom))


def _model(p, plan, source, matrix, front):
    raw = QImage(str(source))
    if raw.isNull():
        raise OSError('无法读取模型预览。')
    crop = QRectF(raw.rect())
    if not front:
        crop = _iso_frame(plan, matrix, crop)
    scale = VIEW.width()/crop.width()
    target = QRectF(VIEW.left(), VIEW.top()+58, VIEW.width(), crop.height()*scale)
    p.drawImage(target, raw, crop)
    if matrix is None:
        _text(p, 50, 1180, '视图坐标不可用，请按右侧表格核对尺寸。', 26, RED, True)
        return

    def project(pt):
        bitmap = QPointF(*(np.array((*pt, 1.)) @ matrix))
        return target.topLeft()+(bitmap-crop.topLeft())*scale

    p.save()
    p.setClipRect(VIEW)
    pins, taken = [], []
    focus = project(plan.focus)
    taken.append(QRectF(focus.x()-32, focus.y()-32, 64, 64))
    for ray in plan.rays:
        color = _color(ray)
        origin = project(ray.origin)
        if ray.hit:
            end = project(ray.hit)
            _line(p, origin, end, '#CCFFFFFF', 6)
            _line(p, origin, end, color, 3, True)
        if ray.top:
            a = project(ray.top)
            b = project(np.asarray(ray.top)+(0., 0., CABLE))
            _line(p, a, b, BLUE, 4)
            for end in (a, b):
                _line(p, end-QPointF(12, 0), end+QPointF(12, 0), BLUE, 4)
            box = QRectF(min(1105, max(42, b.x()-104)), max(137, b.y()-56), 208, 48)
            if not any(box.intersects(rect) for rect in taken):
                p.fillRect(box, '#F0F7FF')
                _text(p, box.x()+10, box.y()+33, f'出线 ≥ {CABLE:g} mm', 25, BLUE, True)
                taken.append(box)
        side = -1 if origin.x() < focus.x() else 1
        pins.append((origin, QPointF(side, -.5 if ray.kind == 'camera' else .25), ray.label, color))
    for m in plan.mounts:
        a, b = project(m.at(NEAR)), project(m.at(FAR))
        c = RED if m.conflicts else TEAL
        _line(p, a, b, PAPER, 10)
        _line(p, a, b, c, 6, not front)
        _dot(p, a, 6, c)
        pins.append((b, b-a, m.label, c))
    for pt, *_ in pins:
        taken.append(QRectF(pt.x()-13, pt.y()-13, 26, 26))
    for pin in pins:
        _pin(p, *pin, taken)
    if plan.rays:
        _focus(p, focus)
    p.restore()
    caption = '绿色实线为槽孔中心线在正视图的投影' if front else '虚线为投影，包含被机台遮挡的光路和槽孔'
    if not plan.mounts:
        caption = '相机与光源按当前工位编号'
    _text(p, 46, 1176, caption + '    ·    以标注数值为准', 25, GREY)


def _annulus(pt, scale):
    ring = QPainterPath()
    for r in (FAR, NEAR):
        ring.addEllipse(pt, scale*r, scale*r)
    return ring


def _blocked(pt, scale, mask):
    # Each tested angle represents a one-degree sector in wall coordinates.
    result = QPainterPath()
    start = None
    for i, blocked in enumerate((*mask, False)):
        if blocked and start is None:
            start = i
        if not blocked and start is not None:
            a = start-.5
            stop = i-.5
            def circle(r):
                radius = r*scale
                return QRectF(pt.x()-radius, pt.y()-radius, 2*radius, 2*radius)
            result.arcMoveTo(circle(FAR), a)
            result.arcTo(circle(FAR), a, stop-a)
            result.arcTo(circle(NEAR), stop, a-stop)
            result.closeSubpath()
            start = None
    return result


def _plot(p, plan):
    pivots = [m.xz(plan.focus) for m in plan.mounts]
    margin = TOE + 12
    low = np.minimum(np.min(pivots, axis=0)-margin, -35)
    high = np.maximum(np.max(pivots, axis=0)+margin, 35)
    view = VIEW.adjusted(0, 0, 0, -104)
    scale = min((view.width()-134)/(high[0]-low[0]), (view.height()-88)/(high[1]-low[1]))
    center = (high+low)/2

    def project(xz):
        x, z = xz - center
        return view.center()+QPointF(x*scale, -z*scale)

    p.fillRect(view, '#F7FAFB')
    origin = project((0, 0))
    step = 10**math.floor(math.log10(100/scale))
    step *= next(i for i in (1, 2, 5, 10) if i*step*scale >= 75)
    for i in (0, 1):
        for n in range(math.ceil(low[i]/step), math.floor(high[i]/step)+1):
            value = n*step
            v = QPointF(0, 1) if i == 0 else QPointF(1, 0)
            a = project((value, low[1]) if i == 0 else (low[0], value))
            b = project((value, high[1]) if i == 0 else (high[0], value))
            _line(p, a, b, '#D8E4E9' if n else '#879EAC', 1.3 if n else 2.4, not n)
            at = a+v*24 if i == 0 else a-v*60
            _text(p, at.x()-15 if i == 0 else at.x(), at.y()+7, f'{value:g}', 19, GREY)
    # Paint inter-ring overlaps only for a common mounting plane. A red
    # sector is an independent test of ONE base rotating past fixed obstacles.
    rings = {}
    for m in plan.mounts:
        pt = project(m.xz(plan.focus))
        ring = _annulus(pt, scale)
        rings[m.label] = ring
        p.fillPath(ring, QColor('#BBE8E7'))
        p.strokePath(ring, _pen('#439C9A', 1.8, True))
    for m in plan.mounts:
        for other in m.overlap:
            if m.label < other:
                p.fillPath(rings[m.label].intersected(rings[other]), QColor('#F4CA7D'))
    for m in plan.mounts:
        pt = project(m.xz(plan.focus))
        p.fillPath(_blocked(pt, scale, m.blocked), QColor('#A6E84A46'))
        _line(p, origin, pt, GREY, 2, True)
    # The translucent silhouette includes the two ends of the support.
    for m in plan.mounts:
        pt = project(m.xz(plan.focus))
        p.save()
        p.translate(pt)
        p.rotate(-_angle(m))
        p.setBrush(QColor('#A7FFFFFF'))
        p.setPen(_pen('#6E8596', 2))
        p.drawRoundedRect(QRectF(-BACK*scale, -HALF_WIDTH*scale, (TOE+BACK)*scale,
                                 HALF_WIDTH*2*scale), min(12, BACK*scale), min(12, BACK*scale))
        p.restore()
    taken = [QRectF(origin.x()-28, origin.y()-28, 56, 56)]
    for m in plan.mounts:
        pt = project(m.xz(plan.focus))
        a, b = [project(m.xz(plan.focus, r)) for r in (NEAR, FAR)]
        c = RED if m.conflicts else NAVY
        _line(p, a, b, PAPER, SLOT_WIDTH*scale+2)
        _line(p, a, b, c, max(5, THREAD*scale))
        _line(p, a, b, '#73EADA', 3, True)
        _dot(p, a, 6, PAPER, c, 3)
        _dot(p, b, 6, PAPER, c, 3)
        _dot(p, pt, 12, PAPER, c, 4)
        _dot(p, pt, 4, c, c, 1)
        taken.append(QRectF(a, b).normalized().adjusted(-13, -13, 13, 13))
    for m in plan.mounts:
        pt = project(m.xz(plan.focus))
        _pin(p, pt, QPointF(0, -1), m.label, RED if m.conflicts else NAVY, taken)
    _focus(p, origin)
    _text(p, origin.x()+19, origin.y()-14, 'O', 24, '#AA1856', True)
    for x, color, text in [(45, NAVY, '当前槽孔'), (292, '#78CECA', '旋转候选'),
                           (540, '#F4CA7D', '同墙候选交叠'), (838, '#E97B73', '疑似干涉 / 越界')]:
        p.fillRect(QRectF(x, 1110, 42, 21), color)
        _text(p, x+56, 1131, text, 25, INK, True)
    _text(p, 46, 1184, '圆心为光杆轴心。旋转时保持该轴心不动，其余底座固定，每 1° 检查一次。', 25, GREY)


def _mount_table(p, plan):
    _row(p, 136, f'M{THREAD:g} 固定     /     槽孔长 {SLOT_LENGTH:g} × 宽 {SLOT_WIDTH:g} mm')
    _text(p, RIGHT+3, 243, f'孔心半径  R{NEAR:g} ～ R{FAR:g} mm     ·     沿中心线可调 {FAR-NEAR:g} mm',
          27, TEAL, True)
    _text(p, RIGHT+3, 291, 'O 为焦点在墙面的投影。坐标按 X、Z 顺序，正角逆时针。', 23, GREY)
    y = 328
    for m in plan.mounts:
        _line(p, QPointF(RIGHT, y), QPointF(2120, y))
        c = RED if m.conflicts else TEAL
        names = '、'.join(f'{r.label} {r.name}' for r in plan.rays if r.base == m.label)
        _text(p, RIGHT+4, y+45, f'{m.label}   {names or "贴墙底座"}', 26, c, True, 280)
        _text(p, RIGHT+300, y+45, f'轴心距 O  {math.hypot(*m.xz(plan.focus)):.2f}', 23, INK, True)
        _text(p, RIGHT+552, y+45, f'槽向 {_angle(m):.2f}°', 23, INK, True)
        _text(p, RIGHT+4, y+89, '光杆轴心    '+_pair(m.xz(plan.focus)), 24, INK)
        _text(p, RIGHT+415, y+89, f'墙面 ΔY   {m.pivot[1]-plan.focus[1]:+.2f}', 24, INK)
        _text(p, RIGHT+4, y+132, '近端   '+_pair(m.xz(plan.focus, NEAR)), 24, INK, True)
        _text(p, RIGHT+385, y+132, '远端   '+_pair(m.xz(plan.focus, FAR)), 24, INK, True)
        status = '当前疑似干涉  ' + '、'.join(m.conflicts) if m.conflicts else '当前包络未见干涉'
        _text(p, RIGHT+4, y+175, status, 22, c, True, 356)
        overlap = '候选交叠  ' + '、'.join(m.overlap) if m.overlap else '候选环无交叠'
        _text(p, RIGHT+385, y+175, overlap, 22, ORANGE if m.overlap else GREY, True, 353)
        y += 201
    _text(p, RIGHT+3, y+42, '仅在底座允许转动时参考圆环。交叠区域需协调孔位。', 23, GREY)


def save_mount_sheet(plan, path):
    """Export a separate coordinate drawing in the same directions as the canvas."""
    if not plan.mounts:
        raise ValueError('未识别可推算槽孔的底座。请使用贴墙安装的 CV1 底座。')
    height = HEIGHT + max(0, len(plan.mounts)-4)*201

    def draw(p):
        _frame(p, plan, '底座孔位图', '画布方向     X 向右  ·  Z 向上     /     mm', height)
        _plot(p, plan)
        _mount_table(p, plan)
    _render(path, height, draw)


def export_sheets(plan, folder, name, iso, iso_projection, front, front_projection, aisle):
    """Keep the original SW bitmaps for zooming, with labelled sheets at top level."""
    height = HEIGHT + max(0, len(plan.rays)-4)*70 + max(0, len(plan.mounts)-4)*67
    for source, transform, suffix in ((iso, iso_projection, ''), (front, front_projection, '_正视图')):
        def draw(p):
            view = '焦点正视图' if suffix else '工位轴测图'
            direction = '轴测投影     /     mm'
            if suffix:
                direction = ('机台开口侧     X 向左' if aisle else '正视投影     X 向右') + '  ·  Z 向上     /     mm'
            _frame(p, plan, view, direction, height)
            _model(p, plan, source, transform, bool(suffix))
            _legend(p, plan)
        _render(folder / f'{name}_模型预览{suffix}.png', height, draw)
    if plan.mounts:
        save_mount_sheet(plan, folder / f'{name}_底座孔位图.png')
