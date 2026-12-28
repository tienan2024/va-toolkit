"""Interactive station sketch editor with a shared millimetre coordinate system."""
from dataclasses import replace
from functools import lru_cache
import math
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QMimeData, QPointF, QRectF, QSignalBlocker, QSize, QThread, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QDrag, QFont, QFontMetrics, QIcon, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout,
    QFrame, QGraphicsItem, QGraphicsScene,
    QGraphicsView, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QInputDialog, QMenu, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QStyle, QStyleOptionToolButton,
    QStylePainter, QToolButton, QVBoxLayout, QWidget,
)

from station_cad import ORIGINAL_LIGHTS, bundled_library, check_models, restore_light_mates
from station_diagram import (
    Diagram, DiagramError, FocusTarget, MAX_COORD, MAX_PARTS, MAX_SIZE, OPTICAL, PARTS, VIEW_LABELS,
    aiming, front_view, load_diagram, make_part, optical_angle, project,
    save_diagram, unproject,
)
from station_mates import (check_mates, mate_ports, move_assembly, nearest_mate, ports_for, slider_bounds,
                           slider_values, wrap)
from station_marks import draw_callouts, measurement_marks, optical_target, surface_hit_label
from station_focus import (FOCUS_TOLERANCE_MM, hit_error, pick_uv, plane_visibility,
                           reference_surface, surface_uv, target_world)
from station_focus_lock import edit_at_focus, edit_locked_optics, lock_focus, maintain_focus, verify_focus
from station_render import COLORS, VIEW_DEPTH, compose_parts, part_raster, part_thumbnail
from station_export import StationExportError, export_station, inspect_native_part
from station_optics import adjust_optics
from ui_controls import ModeStrip, unattended

MIME_PART = 'application/x-vt-station-part'
CARD_HEIGHT = 66
CARD_GAP = 6
SIZE_FIELDS = ('length', 'width', 'height')
POSE_FIELDS = ('x', 'y', 'z', 'yaw', 'tilt', 'roll')


def pen(color, width=1.0, style=Qt.PenStyle.SolidLine):
    result = QPen(QColor(color), width, style)
    result.setCosmetic(True)
    return result


def plane_point(point, view):
    return QPointF(*project(point, view))


class PartItem(QGraphicsItem):
    """Qt keeps selection and placement. The scene draws the parts together in depth order."""

    def __init__(self, part, view, model=None):
        super().__init__()
        self.view = view
        self.model = model
        self.raster = None
        self.part = part
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable)
        self.set_part(part)

    def set_part(self, part):
        geometry = (*SIZE_FIELDS, 'yaw', 'tilt', 'roll')
        if self.raster is None or any(getattr(self.part, k) != getattr(part, k) for k in geometry):
            self.prepareGeometryChange()
            self.raster = part_raster(part.kind, self.model, part.length, part.width, part.height,
                                      self.view, part.yaw, part.tilt, part.roll)
        self.part = part
        self.setPos(plane_point((part.x, part.y, part.z), self.view))
        self.depth = sum(value * axis for value, axis in zip((part.x, part.y, part.z), VIEW_DEPTH[self.view]))
        self.setZValue(self.depth)
        self.update()

    def boundingRect(self):
        return self.raster.bounds if self.raster is not None else QRectF()

    def paint(self, painter, option, widget=None):
        # StationScene composites this raster with the other parts to handle intersecting projections.
        pass


class StationScene(QGraphicsScene):
    def __init__(self, parent=None):
        super().__init__(-26000,-30000,52000,60000,parent)
        self.view = 'side'
        self.parts = {}
        self.mates = {}
        self.models = {}
        self.guides = True
        self.dimensions = True
        self.snap_target = None
        self.measuring = False
        self.measure_points = []
        self.selected = None
        self.exporting = False
        self.show_reference = True
        self.focus_target = None
        self.focus_target_locked = False
        self.picking_focus = False
        self.frame_key = None
        self.frame = None
        self.dragging_part = False
        self.edit_regions = {}

    def datum(self):
        return reference_surface((item.part for item in self.parts.values()), self.focus_target)

    def focus_point(self):
        return target_world(self.focus_target, self.datum())

    def shows_focus(self):
        return ((self.guides or self.dimensions or self.picking_focus or self.measuring)
                and any(item.part.kind in OPTICAL for item in self.parts.values()))

    def content_rect(self, include_reference=True):
        base = QRectF()
        items = list(self.parts.values())
        if not include_reference or not self.show_reference:
            items = [item for item in items if not (item.model and item.model.background)] or items
        for item in items:
            base = base.united(item.sceneBoundingRect())
        if base.isEmpty():
            base = QRectF(-245, -335, 490, 450)
        return base.adjusted(-52, -36, 52, 36)

    def drawing_area(self, painter, exposed):
        """Use the full visible sheet for layout even when Qt repaints a small dirty rectangle."""
        if self.exporting or not self.views():
            return painter.worldTransform().mapRect(exposed)
        return QRectF(self.views()[0].viewport().rect())

    def part_at(self, point):
        # Pick the same visible surface as the compositor, including through-holes.
        closest = reference = None
        best_depth = -math.inf
        for item in self.parts.values():
            local = point - item.pos()
            depth = item.raster.depth_at(local.x(), local.y())
            if not math.isfinite(depth):
                continue
            if item.model and item.model.background:
                if self.show_reference:
                    reference = item
            elif depth + item.depth >= best_depth:
                closest, best_depth = item, depth + item.depth
        return closest or reference

    def drawBackground(self, painter, rect):
        painter.fillRect(rect, QColor('#fbfcfd'))
        transform = painter.worldTransform()
        scale = math.hypot(transform.m11(), transform.m12())
        if scale <= 0:
            return
        self.draw_grid(painter, rect, scale)
        visible = transform.inverted()[0].mapRect(self.drawing_area(painter, rect))
        self.draw_assembly(painter, visible, scale)

    def draw_grid(self, painter, rect, scale):
        step = next((s for s in (5, 10, 25, 50, 100, 250, 500, 1000) if s * scale >= 37), 2000)
        # In the axonometric view the grid lies on the physical XY datum, with the
        # same projection as the geometry. In elevation the sheet shows X and Z.
        if self.view == 'axon':
            corners = (rect.topLeft(), rect.topRight(), rect.bottomLeft(), rect.bottomRight())
            xy = [unproject((p.x(), p.y()), 'axon', (0, 0, 0)) for p in corners]
            x0, x1 = min(p[0] for p in xy), max(p[0] for p in xy)
            y0, y1 = min(p[1] for p in xy), max(p[1] for p in xy)
            def point(x, y):
                return plane_point((x, y, 0), 'axon')
        else:
            x0, x1, y0, y1 = rect.left(), rect.right(), rect.top(), rect.bottom()
            point = QPointF
        for vertical, low, high in ((True, x0, x1), (False, y0, y1)):
            for i in range(math.ceil(low / step), math.floor(high / step) + 1):
                value = i * step
                color = '#c6d3da' if i == 0 else '#dee6eb' if i % 5 == 0 else '#edf1f4'
                painter.setPen(pen(color, .8, Qt.PenStyle.DashLine if not i else Qt.PenStyle.SolidLine))
                a, b = (point(value, y0), point(value, y1)) if vertical else (point(x0, value), point(x1, value))
                painter.drawLine(a, b)

    def draw_assembly(self, painter, visible, scale):
        layers, key = [], []
        bounds = QRectF()
        for item in self.parts.values():
            area = item.sceneBoundingRect()
            if not area.intersects(visible):
                continue
            active = item.part.id == self.selected and not self.exporting
            if item.model and item.model.background:
                if self.show_reference:
                    painter.save()
                    painter.setOpacity(.66 if active else .30)
                    painter.drawImage(area, item.raster.image)
                    painter.restore()
                continue
            position = item.pos()
            layers.append((item.raster, position, item.depth, active))
            key.append((item.raster, position.x(), position.y(), item.depth, active))
            bounds = bounds.united(area)
        if not layers:
            return
        source = bounds.intersected(visible)
        density = scale * painter.device().devicePixelRatioF()
        if self.dragging_part:
            # A moved support can invalidate most of the assembly's depth map.
            # Keep depth ordering while bounding intermediate raster work.
            density = min(density, math.sqrt(180_000 / max(1., source.width()*source.height())))
        else:
            density *= 1.6
        signature = tuple(key), source.getRect(), density
        if signature != self.frame_key:
            self.frame = compose_parts(layers, source, density)
            self.frame_key = signature
        target, image = self.frame
        painter.drawImage(target, image)

    def drawForeground(self, painter, rect):
        if self.guides:
            self.draw_aiming(painter)
        draw_callouts(self, painter, rect)

    def draw_aiming(self, painter):
        surface = self.datum()
        highlighted = optical_target(self)
        for ident, item in self.parts.items():
            part = item.part
            result = aiming(part, surface)
            if result is None:
                continue
            target, _ = result
            if max(map(abs,target)) > MAX_COORD*2:
                continue
            if part == highlighted and self.dimensions and not self.measuring:
                continue  # The selected dimension already draws this axis and its endpoints.
            origin, end = (plane_point(point,self.view) for point in ((part.x,part.y,part.z),target))
            strong = ident == self.selected and not self.exporting
            color = '#387191' if part.kind == 'camera' else '#a66e33'
            painter.setPen(pen(color, 1.7 if strong else 1.05, Qt.PenStyle.DashLine))
            painter.drawLine(origin,end)
            painter.drawLine(end+QPointF(-5,0),end+QPointF(5,0))
            painter.drawLine(end+QPointF(0,-5),end+QPointF(0,5))


@lru_cache(maxsize=16)
def part_swatch(color):
    pixmap = QPixmap(16, 16)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor(color))
    painter.setPen(QColor(color).darker(115))
    painter.drawRoundedRect(QRectF(3, 3, 10, 10), 2, 2)
    painter.end()
    return QIcon(pixmap)


class PaletteButton(QToolButton):
    def __init__(self, key, label, image, source=None):
        super().__init__()
        self.key = key
        self.press = None
        self.setObjectName('StationPart')
        self.setText(label)
        self.setAccessibleName('添加' + label)
        # Model names must never force a column wider than half of the viewport.
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(1)
        self.setFixedHeight(CARD_HEIGHT)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip('\n'.join(filter(None, (label, source, '点击添加，或拖入画布'))))
        # Prefer the part's name over a model prefix such as "SX-T30-300".
        prefix, _, name = label.partition(' ')
        self.caption = name if source and '-' in prefix and name else label
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        self.setIconSize(QSize(72, 36))
        thumbnail = image.scaled(144, 72, Qt.AspectRatioMode.KeepAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
        self.setIcon(QIcon(QPixmap.fromImage(thumbnail)))

    def paintEvent(self, event):
        option = QStyleOptionToolButton()
        self.initStyleOption(option)
        option.text = self.fontMetrics().elidedText(self.caption, Qt.TextElideMode.ElideRight,
                                                    max(0, self.width() - 10))
        painter = QStylePainter(self)
        painter.drawComplexControl(QStyle.ComplexControl.CC_ToolButton, option)
        painter.end()

    def mousePressEvent(self, event):
        self.press = event.position() if event.button()==Qt.MouseButton.LeftButton else None
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if (self.press is None or not event.buttons() & Qt.MouseButton.LeftButton or
                (event.position()-self.press).manhattanLength()<QApplication.startDragDistance()):
            super().mouseMoveEvent(event)
            return
        self.press = None
        self.setDown(False)
        data = QMimeData()
        data.setData(MIME_PART, self.key.encode('ascii'))
        drag = QDrag(self)
        drag.setMimeData(data)
        drag.exec(Qt.DropAction.CopyAction)


class OpticalInput(QLineEdit):
    """One temporary editor over the clicked label. Never bake it into exported images."""

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        if self.isVisible():
            self.hide()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.setModified(False)
            self.clearFocus()
            self.hide()
            return
        super().keyPressEvent(event)


class DiagramCanvas(QGraphicsView):
    moved = Signal(str, object, object)
    put_down = Signal(str)
    measure_click = Signal(object)
    cancel_measure = Signal()
    focus_position = Signal(object)
    cancel_focus_pick = Signal()
    dropped = Signal(str, object)
    remove_requested = Signal()
    zoom_changed = Signal()
    optical_input = Signal(str, str, str)

    def __init__(self, scene):
        super().__init__(scene)
        self.dragged = None
        self.drag_started = False
        self.pending_move = None
        self.drag_timer = QTimer(self)
        self.drag_timer.setInterval(25)
        self.drag_timer.setSingleShot(True)
        self.drag_timer.timeout.connect(self.flush_drag)
        self.pan_position = None
        self.target_press = None
        self.target_offset = QPointF()
        self.fit_reference = False
        self.setObjectName('StationCanvas')
        self.setAccessibleName('工位布置画布')
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        self.viewport().setMouseTracking(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.FullViewportUpdate)
        self.input = OpticalInput(self.viewport())
        self.input.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.input.setStyleSheet('QLineEdit { background: white; color: #713c10; border: 2px solid #c56519;'
                                 ' border-radius: 6px; padding: 0 3px; font-size: 13px; min-height: 0; }')
        self.input.setMaxLength(16)
        self.input.hide()
        self.input.editingFinished.connect(self.commit_dimension)
        self.editing = None

    def dimension_at(self, pos):
        scene = self.scene()
        if not scene.dimensions or scene.measuring or scene.picking_focus or self.dragged:
            return None
        for key, (ident, rect) in scene.edit_regions.items():
            if rect.contains(pos):
                optic = optical_target(scene)
                if optic and optic.id == ident:
                    return optic, key, rect
        return None

    def begin_dimension(self, part, key, rect):
        surface = self.scene().datum()
        hit = aiming(part, surface)
        if not hit:
            return
        value = 90 - optical_angle(part, surface) if key == 'degrees' else hit[1]
        self.editing = part.id, key
        self.input.setAccessibleName('对料面角度 / °' if key == 'degrees' else '沿光轴距离 / mm')
        self.input.setText(f'{value:.2f}')
        self.input.setGeometry(rect.toAlignedRect())
        self.input.show()
        self.input.setFocus()
        self.input.selectAll()

    def commit_dimension(self):
        editing, self.editing = self.editing, None
        changed = self.input.isModified()
        text = self.input.text()
        self.input.hide()
        if editing and changed:
            self.optical_input.emit(*editing, text)

    def fit(self):
        self.fit_geometry(include_reference=True)

    def focus_parts(self):
        self.fit_geometry(include_reference=False)

    def fit_geometry(self, include_reference):
        self.fit_reference = include_reference
        self.fitInView(self.scene().content_rect(include_reference), Qt.AspectRatioMode.KeepAspectRatio)
        self.zoom_changed.emit()

    def resizeEvent(self, event):
        if self.editing:
            self.commit_dimension()
        super().resizeEvent(event)
        if self.fit_reference is not None:
            self.fit_geometry(self.fit_reference)

    def zoom(self, factor):
        if self.editing:
            self.commit_dimension()
        self.fit_reference = None
        scale = self.transform().m11()
        desired = max(.025, min(8., scale*factor))
        self.scale(desired/scale, desired/scale)
        self.zoom_changed.emit()

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if delta:
            self.zoom(1.18**(delta/120))
        event.accept()

    def over_focus(self, pos):
        if not self.scene().shows_focus():
            return False
        mark = self.mapFromScene(plane_point(self.scene().focus_point(), self.scene().view))
        return math.hypot(mark.x()-pos.x(), mark.y()-pos.y()) <= 9

    def mousePressEvent(self, event):
        if self.editing:
            self.commit_dimension()
        if event.button() == Qt.MouseButton.LeftButton:
            dimension = self.dimension_at(event.position())
            if dimension:
                self.begin_dimension(*dimension)
                event.accept()
                return
        if event.button() == Qt.MouseButton.RightButton:
            self.pan_position = event.position()
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        self.setFocus()
        if self.scene().measuring:
            self.measure_click.emit(event.position().toPoint())
            event.accept()
            return
        point = self.mapToScene(event.position().toPoint())
        if self.scene().picking_focus:
            self.focus_position.emit(point)
            event.accept()
            return
        if self.over_focus(event.position()):
            self.target_press = event.position()
            self.target_offset = point - plane_point(self.scene().focus_point(), self.scene().view)
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        item = self.scene().part_at(point)
        if item is None:
            self.scene().clearSelection()
        else:
            active = self.scene().selectedItems()
            if active != [item]:
                self.scene().clearSelection()
                item.setSelected(True)
            self.dragged = item.part, point - item.pos()
            self.drag_started = False
        event.accept()

    def mouseMoveEvent(self, event):
        if self.pan_position is not None:
            self.fit_reference = None
            delta = event.position() - self.pan_position
            for bar, change in ((self.horizontalScrollBar(),delta.x()), (self.verticalScrollBar(),delta.y())):
                bar.setValue(bar.value()-round(change))
            self.pan_position = event.position()
        elif self.target_press is not None:
            if not self.scene().focus_target_locked and (
                    event.position()-self.target_press).manhattanLength() >= QApplication.startDragDistance():
                self.focus_position.emit(self.mapToScene(event.position().toPoint())-self.target_offset)
        elif self.dragged:
            self.drag_started = True
            self.scene().dragging_part = True
            part, offset = self.dragged
            target = self.mapToScene(event.position().toPoint())-offset
            self.pending_move = part.id, (target.x(),target.y()), (part.x,part.y,part.z)
            if not self.drag_timer.isActive():
                self.drag_timer.start()
        else:
            if not (self.scene().measuring or self.scene().picking_focus):
                if self.dimension_at(event.position()):
                    self.viewport().setCursor(Qt.CursorShape.IBeamCursor)
                elif self.over_focus(event.position()):
                    self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
                else:
                    self.viewport().unsetCursor()
            super().mouseMoveEvent(event)

    def flush_drag(self):
        if self.pending_move is not None:
            move, self.pending_move = self.pending_move, None
            self.moved.emit(*move)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton:
            self.pan_position = None
            if self.scene().measuring or self.scene().picking_focus:
                self.viewport().setCursor(Qt.CursorShape.CrossCursor)
            else:
                self.viewport().unsetCursor()
        elif event.button() == Qt.MouseButton.LeftButton:
            if self.target_press is not None:
                if (event.position()-self.target_press).manhattanLength() >= QApplication.startDragDistance():
                    self.focus_position.emit(self.mapToScene(event.position().toPoint())-self.target_offset)
                self.target_press = None
                self.viewport().unsetCursor()
            if self.dragged and self.drag_started:
                part, offset = self.dragged
                target = self.mapToScene(event.position().toPoint()) - offset
                self.pending_move = part.id, (target.x(), target.y()), (part.x, part.y, part.z)
                self.drag_timer.stop()
                self.flush_drag()
                self.scene().dragging_part = False
                self.put_down.emit(self.dragged[0].id)
            self.dragged = None
            self.drag_started = False
        event.accept()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape and self.scene().picking_focus:
            self.cancel_focus_pick.emit()
        elif event.key() == Qt.Key.Key_Escape and self.scene().measuring:
            self.cancel_measure.emit()
        elif event.key() == Qt.Key.Key_Delete and not self.scene().measuring:
            self.remove_requested.emit()
        else:
            super().keyPressEvent(event)

    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat(MIME_PART):
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        self.dragEnterEvent(event)

    def dropEvent(self, event):
        key = bytes(event.mimeData().data(MIME_PART)).decode('ascii', errors='ignore')
        if key:
            point = self.mapToScene(event.position().toPoint())
            self.dropped.emit(key, (point.x(), point.y()))
            event.acceptProposedAction()


class StationExportWorker(QThread):
    progress = Signal(str)
    outcome = Signal(str, str)

    def __init__(self, parent, destination, diagram, bindings, *, template_scale, pdf, focus_table=False):
        super().__init__(parent)
        self.destination = destination
        self.diagram = diagram
        self.bindings = bindings
        self.template_scale = template_scale
        self.focus_table = focus_table
        self.pdf = pdf

    def run(self):
        try:
            result = export_station(self.destination, self.diagram, self.progress.emit, self.bindings,
                                    template_scale=self.template_scale, pdf=self.pdf, focus_table=self.focus_table)
        except (OSError, StationExportError) as error:
            self.outcome.emit('', str(error))
        except Exception as error:
            self.outcome.emit('', f'SolidWorks 出图失败 · {error}')
        else:
            self.outcome.emit(str(result), '')


class StationReadWorker(QThread):
    outcome = Signal(object, str)

    def __init__(self, parent, sources):
        super().__init__(parent)
        self.sources = sources

    def run(self):
        try:
            models = {key: inspect_native_part(path, kind, config)
                      for key, (path, kind, config) in self.sources.items()}
        except Exception as error:
            self.outcome.emit(None, str(error))
        else:
            self.outcome.emit(models, '')


class StationDiagramPage(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName('StationDiagram')
        self.file_path = None
        self.saved = None
        self.export_worker = None
        self.read_worker = None
        self.import_bindings = {}
        self.focus_undo = None
        self.focus_locked = ()
        self.scene = StationScene(self)
        self.canvas = DiagramCanvas(self.scene)
        self.parts = QListWidget()
        self.parts.setAccessibleName('已摆放部件')
        self.parts.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.parts.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.title = QLineEdit()
        self.title.setMaxLength(80)
        self.title.setPlaceholderText('填写工位名称')
        self.message = QLabel()
        self.message.setObjectName('Message')
        self.message.setWordWrap(True)
        self.message.hide()
        catalog_error = None
        try:
            self.model_library = bundled_library()
        except DiagramError as error:
            self.model_library = None
            catalog_error = str(error)
        self.models = dict(self.model_library.models) if self.model_library else {}
        self.scene.models = self.models
        self._build()
        self.scene.selectionChanged.connect(self.selection_changed)
        self.parts.currentItemChanged.connect(self.select_from_list)
        self.canvas.moved.connect(self.move_part)
        self.canvas.put_down.connect(self.finish_move)
        self.canvas.measure_click.connect(self.pick_measurement)
        self.canvas.cancel_measure.connect(lambda: self.measure_button.setChecked(False))
        self.canvas.focus_position.connect(self.pick_focus_position)
        self.canvas.optical_input.connect(self.edit_canvas_optics)
        self.canvas.cancel_focus_pick.connect(lambda: self.focus_pick_action.setChecked(False))
        self.canvas.dropped.connect(self.add_part)
        self.canvas.remove_requested.connect(self.remove_part)
        self.canvas.zoom_changed.connect(self.set_zoom_label)
        if self.model_library:
            self.views.setCurrentIndex(self.views.findData('axon'))
        self._set_diagram(self.reference_diagram())
        if catalog_error:
            self.notify(catalog_error, True)

    @staticmethod
    def button(layout, label, handler, primary=False):
        button = QPushButton(label)
        if primary:
            button.setObjectName('Primary')
        button.clicked.connect(handler)
        layout.addWidget(button)
        return button

    @staticmethod
    def heading(text):
        label = QLabel(text)
        label.setObjectName('CameraSection')
        return label

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0,0,0,0)
        root.setSpacing(10)
        files = QHBoxLayout()
        files.addWidget(QLabel('工位名称'))
        files.addWidget(self.title,1)
        self.button(files, '新建', self.new)
        self.sample_button = self.button(files, '载入 CV1', self.load_sample)
        self.button(files, '打开…', self.open_file)
        self.button(files, '保存…', self.save_file)
        self.export_button = QPushButton('导出…')
        self.export_button.setObjectName('Primary')
        export_menu = QMenu(self.export_button)
        self.engineering_action = export_menu.addAction('按当前工位出图…', self.export_engineering)
        options = export_menu.addMenu('工程图选项')
        self.focus_table_action = options.addAction('光路角度和距离集中制表')
        self.focus_table_action.setCheckable(True)
        self.focus_table_action.setChecked(False)
        self.template_scale_action = options.addAction('沿用样图比例（1:20 起）')
        self.template_scale_action.setCheckable(True)
        self.template_scale_action.setChecked(True)
        self.pdf_action = options.addAction('同时导出矢量 PDF')
        self.pdf_action.setCheckable(True)
        export_menu.addSeparator()
        export_menu.addAction('导出当前画布 PNG…', self.export_file)
        export_menu.aboutToShow.connect(lambda: self.engineering_action.setEnabled(bool(self.scene.parts)))
        self.export_button.setMenu(export_menu)
        files.addWidget(self.export_button)
        root.addLayout(files)
        # 先把文件栏挂到页面。未设置父控件时显示按钮会弹出一个独立小窗。
        self.sample_button.setVisible('cv1.camera' in self.models)

        workspace = QHBoxLayout()
        workspace.setSpacing(12)
        root.addLayout(workspace,1)
        left = QFrame()
        left.setObjectName('Panel')
        left.setFixedWidth(252)
        palette = QVBoxLayout(left)
        palette.setContentsMargins(10,10,10,10)
        palette.setSpacing(6)
        palette.addWidget(self.heading('添加部件'))
        self.build_part_palette(palette)
        placement = QHBoxLayout()
        placement.setSpacing(7)
        self.snap = QCheckBox('网格吸附')
        self.snap.setToolTip('拖动时按 10 mm 网格吸附。')
        self.auto_mate = QCheckBox('自动配合')
        self.auto_mate.setChecked(True)
        self.auto_mate.setToolTip('拖到兼容安装面、轴孔或光杆附近，松开后建立配合。')
        placement.addWidget(self.snap)
        placement.addWidget(self.auto_mate)
        palette.addLayout(placement)
        palette.addSpacing(7)
        palette.addWidget(self.heading('部件列表'))
        self.parts.setObjectName('StationPartList')
        self.parts.setIconSize(QSize(14, 14))
        palette.addWidget(self.parts,1)
        workspace.addWidget(left)

        center = QVBoxLayout()
        center.setSpacing(6)
        workspace.addLayout(center,1)
        tools = QHBoxLayout()
        tools.setSpacing(6)
        self.views = ModeStrip()
        for key, label in VIEW_LABELS.items():
            self.views.addItem(label,key)
        self.views.currentIndexChanged.connect(self.change_view)
        tools.addWidget(self.views,1)
        self.reference_box = QCheckBox('机台')
        self.reference_box.setToolTip('显示传送带底座与墙')
        self.reference_box.setChecked(True)
        self.reference_box.toggled.connect(self.toggle_reference)
        tools.addWidget(self.reference_box)
        self.show_guides = QCheckBox('光轴')
        self.show_guides.setToolTip('显示相机和光源的朝向线')
        self.show_guides.setChecked(True)
        self.show_guides.toggled.connect(self.toggle_guides)
        tools.addWidget(self.show_guides)
        self.show_dimensions = QCheckBox('标注')
        self.show_dimensions.setChecked(True)
        self.show_dimensions.toggled.connect(self.toggle_dimensions)
        tools.addWidget(self.show_dimensions)
        self.measure_button = QPushButton('两点测距')
        self.measure_button.setObjectName('CanvasTool')
        self.measure_button.setCheckable(True)
        self.measure_button.toggled.connect(self.toggle_measurement)
        tools.addWidget(self.measure_button)
        self.button(tools,'全览',self.canvas.fit)
        center.addLayout(tools)
        self.build_focus_bar(center)
        center.addWidget(self.canvas,1)
        status = QHBoxLayout()
        self.canvas_hint = QLabel()
        self.canvas_hint.setObjectName('Subtle')
        status.addWidget(self.canvas_hint,1)
        self.count = QLabel()
        self.count.setObjectName('Subtle')
        status.addWidget(self.count)
        self.zoom_label = QLabel()
        self.zoom_label.setObjectName('Subtle')
        self.zoom_label.setMinimumWidth(46)
        status.addWidget(self.zoom_label)
        center.addLayout(status)

        right = QFrame()
        right.setObjectName('Panel')
        right.setFixedWidth(272)
        inspector = QVBoxLayout(right)
        inspector.setContentsMargins(12,10,12,10)
        inspector.setSpacing(8)
        inspector.addWidget(self.heading('部件属性'))
        self.inspector_note = QLabel('在画布或列表中选中部件')
        self.inspector_note.setObjectName('Subtle')
        inspector.addWidget(self.inspector_note)
        self.editor = QWidget()
        self.editor.setObjectName('StationInspector')
        self.inspector_scroll = QScrollArea()
        self.inspector_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.inspector_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.inspector_scroll.setWidgetResizable(True)
        self.inspector_scroll.setWidget(self.editor)
        editor = QVBoxLayout(self.editor)
        editor.setContentsMargins(0,0,0,0)
        editor.setSpacing(8)
        self.model_note = QLabel()
        self.model_note.setObjectName('Subtle')
        self.model_note.setWordWrap(True)
        editor.addWidget(self.model_note)
        self.part_name = QLineEdit()
        self.part_name.setMaxLength(48)
        self.part_name.setAccessibleName('部件名称')
        self.part_name.editingFinished.connect(self.rename_part)
        editor.addWidget(self.part_name)
        self.build_optics_panel(editor)
        self.aim_info = QLabel()
        self.aim_info.setWordWrap(True)
        self.aim_info.setObjectName('StationOptics')
        editor.addWidget(self.aim_info)
        self.build_mate_panel(editor)
        self.fields = {}
        for title, controls in (
            ('安装参考点 · mm', [('x','走料 X',-MAX_COORD,MAX_COORD), ('y','横向 Y',-MAX_COORD,MAX_COORD),
                                ('z','高度 Z',-MAX_COORD,MAX_COORD)]),
            ('外形尺寸 · mm', [('length','长度',1,MAX_SIZE),('width','宽度',1,MAX_SIZE),('height','厚度 / 高',1,MAX_SIZE)]),
            ('安装角度 · °', [('yaw','平面转角',-180,180), ('tilt','前后倾角',-90,90), ('roll','侧倾',-180,180)]),
        ):
            editor.addWidget(self.heading(title))
            grid = QGridLayout()
            grid.setSpacing(5)
            for index,(key,label,low,high) in enumerate(controls):
                field = QDoubleSpinBox()
                field.setDecimals(2)
                field.setRange(low,high)
                field.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
                # Shared spin-box styles reserve space for +/- buttons. These fields are direct entry only.
                field.setStyleSheet('QDoubleSpinBox { padding: 3px 5px; }')
                field.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
                field.setKeyboardTracking(False)
                field.valueChanged.connect(lambda value,name=key:self.edit_part(name,value))
                caption = QLabel(label)
                caption.setBuddy(field)
                grid.setColumnStretch(index, 1)
                grid.addWidget(caption, 0, index)
                grid.addWidget(field, 1, index)
                self.fields[key] = field
            editor.addLayout(grid)
        actions = QHBoxLayout()
        self.button(actions,'复制',self.duplicate_part)
        self.button(actions,'删除',self.remove_part)
        editor.addLayout(actions)
        editor.addStretch(1)
        inspector.addWidget(self.inspector_scroll, 1)
        workspace.addWidget(right)
        root.addWidget(self.message)

    def build_optics_panel(self, layout):
        self.optics_panel = QWidget()
        self.optics_panel.setObjectName('StationMountControls')
        form = QGridLayout(self.optics_panel)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(5)
        form.addWidget(self.heading('光学安装'), 0, 0, 1, 2)
        self.optics_fields = {}
        for column, (key, text, high, tooltip) in enumerate((
            ('degrees', '对料面角度 / °', 90, '与工程图一致。垂直于料面时为 90°。'),
            ('distance', '沿光轴距离 / mm', 1_000_000,
             '从镜头或发光面中心沿光轴量到料面。保持安装角度，优先使用光杆行程，必要时调整可移动支架。'),
        )):
            label = QLabel(text)
            field = QDoubleSpinBox()
            field.setAccessibleName(text)
            field.setToolTip(tooltip)
            field.setDecimals(2)
            field.setRange(0, high)
            field.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
            field.setProperty('vtNoButtons', True)
            field.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            field.setKeyboardTracking(False)
            field.valueChanged.connect(lambda value, name=key: self.edit_optics(name, value))
            if key == 'distance':
                field.setSpecialValueText('—')
            label.setBuddy(field)
            form.setColumnStretch(column, 1)
            form.addWidget(label, 1, column)
            form.addWidget(field, 2, column)
            self.optics_fields[key] = field
        layout.addWidget(self.optics_panel)

    def build_mate_panel(self, layout):
        self.mate_panel = QWidget()
        self.mate_panel.setObjectName('StationMountControls')
        group = QVBoxLayout(self.mate_panel)
        group.setContentsMargins(0, 0, 0, 0)
        group.setSpacing(5)
        group.addWidget(self.heading('装配配合'))
        self.mate_info = QLabel()
        self.mate_info.setWordWrap(True)
        self.mate_info.setObjectName('Subtle')
        group.addWidget(self.mate_info)
        self.track_controls = QWidget()
        self.track_controls.setObjectName('StationMountControls')
        track_layout = QGridLayout(self.track_controls)
        track_layout.setContentsMargins(0, 0, 0, 0)
        self.track_fields = {}
        for index, (key, label) in enumerate((('travel', '沿杆位置 / mm'), ('twist', '绕杆转角 / °'))):
            field = QDoubleSpinBox()
            field.setDecimals(2)
            field.setRange(-180, 180)
            field.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
            field.setKeyboardTracking(False)
            field.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            field.setStyleSheet('QDoubleSpinBox { padding: 3px 8px; }')
            field.valueChanged.connect(lambda value, name=key: self.edit_slider(name, value))
            caption = QLabel(label)
            caption.setBuddy(field)
            track_layout.addWidget(caption, 0, index)
            track_layout.addWidget(field, 1, index)
            self.track_fields[key] = field
        group.addWidget(self.track_controls)
        self.mate_actions = QWidget()
        self.mate_actions.setObjectName('StationMountControls')
        actions = QHBoxLayout(self.mate_actions)
        actions.setContentsMargins(0, 0, 0, 0)
        self.align_button = self.button(actions, '自动对齐', self.align_part)
        self.release_button = self.button(actions, '解除配合', self.release_mate)
        group.addWidget(self.mate_actions)
        layout.addWidget(self.mate_panel)

    def build_focus_bar(self, layout):
        self.focus_bar = QFrame()
        self.focus_bar.setObjectName('StationFocusBar')
        row = QHBoxLayout(self.focus_bar)
        row.setContentsMargins(8, 3, 6, 3)
        row.setSpacing(6)
        row.addWidget(self.heading('共同焦点'))
        self.target_button = QPushButton('产品中心')
        self.target_button.setAccessibleName('共同焦点位置')
        menu = QMenu(self.target_button)
        self.target_center_action = menu.addAction('产品中心', self.set_focus_center)
        self.target_hit_action = menu.addAction('采用所选光轴落点', self.use_selected_hit)
        self.focus_pick_action = menu.addAction('在料面上取点')
        self.focus_pick_action.setCheckable(True)
        self.focus_pick_action.toggled.connect(self.toggle_focus_pick)
        menu.addAction('输入料面坐标…', self.enter_focus_uv)
        menu.addSeparator()
        self.focus_unlock_action = menu.addAction('解除全部焦点锁定', lambda: self.unlock_focus())
        self.focus_undo_action = menu.addAction('撤销本次对准', self.undo_focus_alignment)
        self.target_button.setMenu(menu)
        row.addWidget(self.target_button)
        self.focus_status = QLabel()
        self.focus_status.setObjectName('StationFocusStatus')
        self.focus_status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        row.addWidget(self.focus_status, 1)
        self.focus_one = self.button(row, '对准所选', lambda: self.align_focus(False))
        self.focus_all = self.button(row, '全部对准', lambda: self.align_focus(True))
        self.focus_all.setObjectName('StationFocusAction')
        layout.addWidget(self.focus_bar)

    def build_part_palette(self, layout):
        modes = ModeStrip()
        modes.addItem('当前工位', 'station')
        modes.addItem('工位模型库', 'models')
        layout.addWidget(modes)
        self.stock_category = QComboBox()
        self._stock_categories()
        self.stock_category.hide()
        layout.addWidget(self.stock_category)
        self.stock_category.currentIndexChanged.connect(self.refresh_stock)
        panels = []
        for _ in range(2):
            panel = QWidget()
            panel.setObjectName('StationLibrary')
            buttons = QGridLayout(panel)
            buttons.setContentsMargins(0, 0, 0, 0)
            buttons.setSpacing(CARD_GAP)
            buttons.setAlignment(Qt.AlignmentFlag.AlignTop)
            buttons.setColumnStretch(0, 1)
            buttons.setColumnStretch(1, 1)
            scroll = QScrollArea(self)
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            scroll.verticalScrollBar().setSingleStep(CARD_HEIGHT + CARD_GAP)
            scroll.setWidget(panel)
            scroll.setVisible(not panels)
            layout.addWidget(scroll)
            panels.append(scroll)

        def show_group(index):
            if index == 1 and not self.model_palette_scroll.widget().layout().count():
                self.refresh_stock()
            self.stock_category.setVisible(index == 1 and self.stock_category.count() > 1)
            for group_index, panel in enumerate(panels):
                panel.setVisible(group_index == index)
            self.import_button.setVisible(index == 0)

        self.station_palette_scroll, self.model_palette_scroll = panels
        self.station_palette = panels[0].widget().layout()
        self._palette_signature = None
        self.import_button = self.button(layout, '读取 SolidWorks 部件…', self.import_native_file)
        self.palette_modes = modes
        modes.currentIndexChanged.connect(show_group)

    def _stock_categories(self):
        previous = self.stock_category.currentData()
        with QSignalBlocker(self.stock_category):
            self.stock_category.clear()
            self.stock_groups = {}
            if self.model_library:
                for key, model in self.model_library.palette_models():
                    self.stock_groups.setdefault(model.category or 'CV1', []).append(key)
                originals = [key for key in ORIGINAL_LIGHTS if key in self.models]
                if originals:
                    self.stock_groups['特殊光源装配'] = originals
                    self.stock_groups.setdefault('线光', [])[:0] = originals
            for category in self.stock_groups:
                self.stock_category.addItem(category, category)
            if previous:
                self.stock_category.setCurrentIndex(max(0, self.stock_category.findData(previous)))

    def activate_library(self, source):
        # Never replace a drawing with the CV1 sample or mix two versions during export.
        from station_cad import library_at, use_source
        if self.is_busy() or self.scene.dragging_part:
            return False
        library = library_at(source.folder)
        if library is None:
            return False
        external = {key: model for key, model in self.models.items()
                    if not self.model_library or key not in self.model_library.models}
        models = {**library.models, **external}
        diagram = self.diagram()
        check_models(diagram, models)
        check_mates(diagram, models)
        use_source(source)
        self.model_library = library
        self.models = self.scene.models = models
        for item in self.scene.parts.values():
            if item.part.model_id in library.models:
                item.prepareGeometryChange()
                item.model = models[item.part.model_id]
                item.raster = None
                item.set_part(item.part)
        self.scene.frame_key = None
        self.scene.invalidate()
        self.sample_button.setVisible('cv1.camera' in self.models)
        self._stock_categories()
        self.stock_category.setVisible(self.palette_modes.currentIndex() == 1 and self.stock_category.count() > 1)
        self.refresh_stock()
        self.refresh_station_palette()
        return True

    def refresh_stock(self):
        # Render only the chosen group, especially for long lists of light models.
        category = self.stock_category.currentData()
        entries = [(key, self.models[key].label, self.model_library.prototype(key))
                   for key in self.stock_groups.get(category, ())]
        self.fill_palette(self.model_palette_scroll, entries)
        self.model_palette_scroll.verticalScrollBar().setValue(0)

    def fit_palette_height(self, scroll):
        # Leave room for the placed parts list even on a short display.
        rows = 2 if self.height() < 600 else 3
        limit = rows * CARD_HEIGHT + (rows - 1) * CARD_GAP
        scroll.setFixedHeight(min(limit, scroll.widget().minimumHeight()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        for scroll in (self.station_palette_scroll, self.model_palette_scroll):
            self.fit_palette_height(scroll)

    def fill_palette(self, scroll, entries):
        panel = scroll.widget()
        layout = panel.layout()
        while layout.count():
            old = layout.takeAt(0).widget()
            old.hide()
            old.deleteLater()
        for index, (key, label, part) in enumerate(entries):
            model = self.models.get(part.model_id)
            image = part_thumbnail(part.kind, model, part.length, part.width, part.height)
            button = PaletteButton(key, label, image, model.source if model else None)
            button.clicked.connect(lambda _, ident=key: self.add_part(ident))
            layout.addWidget(button, index//2, index%2)
        if not entries:
            empty = QLabel('请在「系统设置」中下载工位模型库'
                           if scroll is self.model_palette_scroll else '当前工位还没有部件')
            empty.setWordWrap(True)
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setFixedHeight(CARD_HEIGHT)
            layout.addWidget(empty, 0, 0, 1, 2)

        # Newly inserted buttons are still hidden during a click handler. Qt's
        # sizeHint() can report zero until the next event, so count actual rows.
        rows = max(1, (len(entries) + 1) // 2)
        panel.setMinimumHeight(rows * CARD_HEIGHT + (rows - 1) * CARD_GAP)
        self.fit_palette_height(scroll)

    def refresh_station_palette(self):
        entries = {}
        for item in self.scene.parts.values():
            part = item.part
            key = part.model_id or (part.kind, part.length, part.width, part.height)
            if key not in entries:
                entries[key] = (f'placed:{part.id}', self.models[part.model_id].label
                                if part.model_id else part.name, part)
        # Adding another instance should keep the clicked button, focus and scroll
        # position. Replace the button if its source instance was removed.
        signature = tuple((key, ident, label, self.models.get(part.model_id))
                          for key, (ident, label, part) in entries.items())
        if signature != self._palette_signature:
            self.fill_palette(self.station_palette_scroll, entries.values())
            self._palette_signature = signature

    def diagram(self):
        return Diagram(self.title.text().strip() or '未命名工位',
                       tuple(item.part for item in self.scene.parts.values()), tuple(self.scene.mates.values()),
                       self.scene.focus_target, self.focus_locked)

    def has_unsaved_work(self):
        return self.diagram() != self.saved

    def _set_diagram(self, diagram, path=None):
        check_models(diagram, self.models)
        restored = restore_light_mates(diagram, self.models)
        if restored is not diagram:
            diagram = maintain_focus(restored, self.models)
        verify_focus(diagram)
        self.scene.mates = {mate.child: mate for mate in diagram.mates}
        self.scene.snap_target = None
        self.scene.measure_points.clear()
        self.scene.focus_target = diagram.focus
        self.focus_locked = diagram.focus_locked
        self.scene.focus_target_locked = bool(self.focus_locked)
        self.focus_undo = None
        self.focus_pick_action.setChecked(False)
        self.scene.parts.clear()
        self.scene.clear()
        self.parts.clear()
        self.title.setText(diagram.title)
        self.file_path = Path(path) if path else None
        self.scene.view = self.projection_for(diagram.parts)
        for part in diagram.parts:
            self.insert_part(part)
        self.refresh_station_palette()
        if diagram.parts:
            chosen = next((part for part in diagram.parts if part.kind == 'camera'), diagram.parts[0])
            self.scene.parts[chosen.id].setSelected(True)
        self.saved = diagram
        self.update_canvas_hint()
        self.selection_changed()
        QTimer.singleShot(0, self.canvas.focus_parts)

    def insert_part(self, part):
        model = self.models.get(part.model_id)
        graphic = PartItem(part, self.scene.view, model)
        self.scene.parts[part.id] = graphic
        self.scene.addItem(graphic)
        color = '#8e9eaa' if model and model.background else COLORS[part.kind]
        row = QListWidgetItem(part_swatch(color), part.name)
        row.setToolTip(f'{part.name}\n{model.source}' if model else part.name)
        row.setData(Qt.ItemDataRole.UserRole, part.id)
        self.parts.addItem(row)
        return graphic

    def add_part(self, key, point=None):
        placed = self.scene.parts.get(key.removeprefix('placed:')) if key.startswith('placed:') else None
        if not placed and not any(key in group for group in self.stock_groups.values()):
            return
        if len(self.scene.parts) >= MAX_PARTS:
            self.notify(f'最多可放置 {MAX_PARTS} 个部件。', True)
            return
        model = self.models.get(placed.part.model_id if placed else key)
        prototype = placed.part if placed else self.model_library.prototype(key)
        title = model.label if model else prototype.name
        default_origin = prototype.x, prototype.y, prototype.z
        index = 1
        names = {item.part.name for item in self.scene.parts.values()}
        while (name := title if index==1 else f'{title} {index}') in names:
            index += 1
        if point is None:
            x,y,z = default_origin
            kind = prototype.model_id or prototype.kind
            same_kind = sum((item.part.model_id or item.part.kind) == kind for item in self.scene.parts.values())
            origin = x+same_kind*30,y+same_kind*18,z
        else:
            origin = self.pos_from_mouse(point,default_origin)
        x, y, z = origin
        item = self.insert_part(replace(prototype, id=uuid4().hex, name=name, x=x, y=y, z=z))
        self.scene.clearSelection()
        item.setSelected(True)
        if point is not None and self.auto_mate.isChecked():
            mate = self.find_mate(item.part)
            if mate:
                self.apply_pose(item.part, mate)
        if not self.canvas.viewport().rect().contains(self.canvas.mapFromScene(item.pos())):
            self.canvas.fit_reference = None
            self.canvas.centerOn(item)
        self.update_canvas_hint()
        self.refresh_station_palette()
        self.refresh_front_view()
        if model and model.reference_mount:
            self.notify(f'{model.label} 使用示意支架，安装前请核对孔位、承载和光路。')
        else:
            self.message.hide()
        return item.part

    def active_item(self):
        return next(iter(self.scene.selectedItems()),None)

    def selection_changed(self):
        self.scene.edit_regions.clear()
        self.canvas.editing = None
        self.canvas.input.hide()
        item = self.active_item()
        self.scene.selected = item.part.id if item else None
        self.scene.invalidate()
        if item:
            for row in range(self.parts.count()):
                if self.parts.item(row).data(Qt.ItemDataRole.UserRole) == item.part.id:
                    with QSignalBlocker(self.parts):
                        self.parts.setCurrentRow(row)
                        self.parts.scrollToItem(self.parts.item(row))
                    break
            self.update_inspector(item.part, refill=True)
        else:
            with QSignalBlocker(self.parts):
                self.parts.setCurrentRow(-1)
        self.inspector_scroll.setVisible(bool(item))
        self.inspector_note.setVisible(not item)
        self.update_canvas_hint()

    def select_from_list(self,current,previous):
        if current:
            ident = current.data(Qt.ItemDataRole.UserRole)
            if ident in self.scene.parts and not self.scene.parts[ident].isSelected():
                model = self.scene.parts[ident].model
                if model and model.background and not self.scene.show_reference:
                    self.reference_box.setChecked(True)
                self.scene.clearSelection()
                self.scene.parts[ident].setSelected(True)

    def update_inspector(self,part,*,refill=False):
        mate = self.scene.mates.get(part.id)
        parts = {ident: item.part for ident, item in self.scene.parts.items()}
        plug, socket = mate_ports(mate, parts, self.models) if mate else (None, None)
        locked = socket and socket.motion in ('slide', 'fixed')
        dependents = [parts[link.child].name for link in self.scene.mates.values() if link.parent == part.id]
        ports = ports_for(part, self.models)
        has_plug = any(port.motion == 'plug' for port in ports.values())
        if refill:
            model = self.models.get(part.model_id)
            self.model_note.setVisible(model is not None)
            if model:
                self.model_note.setText(f'CAD · {model.label}')
                self.model_note.setToolTip(model.source)
            self.part_name.setText(part.name)
            for key,editor in self.fields.items():
                with QSignalBlocker(editor):
                    if key == 'tilt':
                        limit = 180 if model else 90
                        editor.setRange(-limit, limit)
                    if key in SIZE_FIELDS:
                        editor.setEnabled(not (model or mate or dependents))
                    if key in POSE_FIELDS:
                        editor.setEnabled(not locked)
                    if key not in ('yaw', 'tilt', 'roll'):
                        editor.setDecimals(3 if model else 2)
                    editor.setValue(getattr(part,key))
        self.mate_panel.setVisible(bool(ports))
        self.mate_actions.setVisible(has_plug)
        self.align_button.setVisible(not mate)
        self.release_button.setVisible(bool(mate))
        self.track_controls.setVisible(bool(socket and socket.motion == 'slide'))
        if mate:
            parent = parts[mate.parent]
            kind = {'plane': '贴面', 'fixed': '固定', 'slide': '同轴滑动'}[socket.motion]
            self.mate_info.setText(f'{kind} · {parent.name}\n{plug.label} → {socket.label}')
            if socket.motion == 'slide':
                travel, twist = slider_values(part, parent, plug, socket)
                for key, value in (('travel', travel), ('twist', twist)):
                    field = self.track_fields[key]
                    with QSignalBlocker(field):
                        if key == 'travel':
                            field.setRange(*slider_bounds(socket, plug))
                        field.setValue(value)
        elif dependents:
            self.mate_info.setText(f'{len(dependents)} 个部件跟随移动')
        else:
            self.mate_info.setText('尚未建立配合' if has_plug else '可配合的安装面')
        surface = self.scene.datum()
        result = aiming(part, surface)
        optical = part.kind in OPTICAL
        self.optics_panel.setVisible(optical)
        if optical:
            for key, value in (('degrees', 90-optical_angle(part, surface)),
                               ('distance', result[1] if result else 0)):
                field = self.optics_fields[key]
                if not field.hasFocus() or refill:
                    with QSignalBlocker(field):
                        field.setValue(value)
        if result:
            x, y, z = result[0]
            gap = math.dist(result[0], self.scene.focus_point())
            self.aim_info.setText(f'焦点偏差 <b>{gap:.2f} mm</b>'
                                  f'<br>{surface_hit_label(result[0],surface)}'
                                  f'<br>X {x:.1f} / Y {y:.1f} / Z {z:.1f} mm')
        elif part.kind in OPTICAL:
            self.aim_info.setText('朝向线未与参考料面相交')
        self.aim_info.setVisible(optical)

    def edit_canvas_optics(self, ident, key, text):
        optic = optical_target(self.scene)
        if not optic or optic.id != ident:
            return
        try:
            value = float(text.strip().replace('。', '.'))
        except ValueError:
            self.notify('请输入角度或距离的数值。', True)
            return
        before = self.diagram()
        try:
            updated = edit_at_focus(before, ident, self.models, key, value)
        except DiagramError as error:
            self.notify(str(error), True)
            return
        self.focus_undo = before, updated
        self.refresh_poses(updated)
        if self.canvas.fit_reference is not None:
            self.canvas.fit_geometry(self.canvas.fit_reference)
        self.notify(f'「{optic.name}」已对准共同焦点，角度和距离可继续在图中修改。')

    def edit_optics(self, key, value):
        item = self.active_item()
        if not item or item.part.kind not in OPTICAL:
            return
        try:
            before = self.diagram()
            locked = item.part.id in self.focus_locked
            if locked:
                diagram = edit_locked_optics(before, item.part.id, self.models, key, value)
                moved = item.part.name
            else:
                diagram, moved = adjust_optics(before, item.part.id, self.models, **{key: value})
                diagram = maintain_focus(diagram, self.models)
                edited = next(p for p in diagram.parts if p.id == item.part.id)
                surface = reference_surface(diagram.parts, diagram.focus)
                hit = aiming(edited, surface)
                actual = 90-optical_angle(edited, surface) if key == 'degrees' else hit[1] if hit else -1
                if abs(actual-value) > .05:
                    raise DiagramError(f'「{item.part.name}」与其他部件共用支架，无法同时保留输入值和锁定焦点。')
        except DiagramError as error:
            self.notify(str(error), True)
            self.update_inspector(item.part, refill=True)
            return
        if locked:
            supports_moved = any(old != new and old.kind in ('mount', 'guide')
                                 for old, new in zip(before.parts, diagram.parts))
            self.notify('已联动支架，光轴保持对准共同焦点。' if supports_moved else
                        '参数已应用，光轴保持对准共同焦点。')
        elif moved != item.part.name:
            self.notify(f'已通过「{moved}」调整距离，随支架安装的部件已同步移动。')
        else:
            self.message.hide()
        self.refresh_poses(diagram)

    def update_focus_panel(self):
        scene = self.scene
        optics = [item.part for item in scene.parts.values() if item.part.kind in OPTICAL]
        self.focus_bar.setVisible(bool(optics))
        if not optics:
            return
        surface = scene.datum()
        focus = scene.focus_target
        u, v = (focus.u, focus.v) if focus else (0., 0.)
        outside = surface and (abs(u) > surface.length/2 or abs(v) > surface.width/2)
        if outside:
            label = '料面延伸点'
        elif abs(u)+abs(v) < 1e-6:
            label = '产品中心' if surface else '基准原点'
        else:
            label = '自定料面点' if surface else '自定基准点'
        self.target_button.setText(label)
        frame_name = surface.name if surface else 'Z=0 基准面'
        self.target_button.setToolTip(f'{frame_name} · X {u:.2f} / Y {v:.2f} mm\n拖动画布靶心可移动目标。')
        active = self.active_item()
        optical = optical_target(scene)
        self.focus_one.setEnabled(optical is not None)
        locked_selection = optical and optical.id in self.focus_locked
        self.focus_one.setText('解锁所选' if locked_selection else '对准所选')
        self.focus_unlock_action.setEnabled(bool(self.focus_locked))
        self.focus_all.setEnabled(len(self.focus_locked) < len(optics))
        self.target_hit_action.setEnabled(optical is not None and aiming(optical, surface) is not None)
        self.target_center_action.setText('选中产品中心' if active and active.part.kind == 'material' else
                                         '产品中心' if surface or any(i.part.kind == 'material' for i in scene.parts.values())
                                         else '基准原点')
        target = scene.focus_point()
        errors = [(p.name, hit_error(p, surface, target)) for p in optics]
        aligned = sum(error <= FOCUS_TOLERANCE_MM for _, error in errors)
        self.focus_status.setText(f'{len(self.focus_locked)} / {len(optics)} 已锁定' if self.focus_locked else
                                  f'{aligned} / {len(optics)} 已对准')
        self.focus_status.setToolTip('\n'.join(f'{name}　{error:.2f} mm' if math.isfinite(error) else
                                              f'{name}　无料面交点' for name, error in errors))
        self.focus_undo_action.setEnabled(bool(self.focus_undo and self.diagram() == self.focus_undo[1]))

    def set_focus_uv(self, u, v, surface):
        u, v = round(float(u), 5), round(float(v), 5)
        if max(abs(u), abs(v)) > MAX_COORD:
            self.notify(f'目标点超出料面坐标范围 ±{MAX_COORD} mm。', True)
            return
        default = reference_surface((item.part for item in self.scene.parts.values()), None)
        target = (None if not self.focus_locked and surface == default and u == 0 and v == 0
                  else FocusTarget(surface.id if surface else None, u, v))
        try:
            updated = maintain_focus(replace(self.diagram(), focus=target), self.models)
        except DiagramError as error:
            self.notify(str(error), True)
            return
        self.message.hide()
        self.refresh_poses(updated)

    def set_focus_center(self):
        self.focus_pick_action.setChecked(False)
        item = self.active_item()
        surface = item.part if item and item.part.kind == 'material' else self.scene.datum()
        if surface is None:
            surface = reference_surface((item.part for item in self.scene.parts.values()), None)
        self.set_focus_uv(0, 0, surface)

    def use_selected_hit(self):
        self.focus_pick_action.setChecked(False)
        optic, surface = optical_target(self.scene), self.scene.datum()
        hit = aiming(optic, surface) if optic else None
        if hit:
            self.set_focus_uv(*surface_uv(hit[0], surface), surface)

    def enter_focus_uv(self):
        self.focus_pick_action.setChecked(False)
        surface, focus = self.scene.datum(), self.scene.focus_target
        dialog = QDialog(self)
        dialog.setWindowTitle('共同焦点 · ' + (surface.name if surface else 'Z=0 基准面'))
        form = QFormLayout(dialog)
        fields = []
        for label, value in zip(('料面 X / mm', '料面 Y / mm'), (focus.u, focus.v) if focus else (0., 0.)):
            field = QDoubleSpinBox(dialog)
            field.setDecimals(3)
            field.setRange(-MAX_COORD, MAX_COORD)
            field.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
            field.setValue(value)
            form.addRow(label, field)
            fields.append(field)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.set_focus_uv(fields[0].value(), fields[1].value(), surface)

    def toggle_focus_pick(self, enabled):
        self.scene.picking_focus = enabled
        if enabled:
            self.measure_button.setChecked(False)
            surface = self.scene.datum()
            if plane_visibility(surface, self.scene.view) < .1:
                # An edge-on surface hides one coordinate. Pick in its clearest view.
                key = max(('top', 'side', 'axon'), key=lambda view: plane_visibility(surface, view))
                self.views.setCurrentIndex(self.views.findData(key))
            self.canvas.viewport().setCursor(Qt.CursorShape.CrossCursor)
            self.canvas.setFocus()
        elif not self.scene.measuring:
            self.canvas.viewport().unsetCursor()
        self.update_canvas_hint()
        self.scene.invalidate()

    def pick_focus_position(self, point):
        scene = self.scene
        surface, focus = scene.datum(), scene.focus_target
        uv = pick_uv((point.x(), point.y()), surface, scene.view, (focus.u, focus.v) if focus else (0., 0.))
        # Snap to real optical hits and the product centre in a face-on view. An edge-on
        # projection may hide a large separation in depth, so keep its hidden coordinate.
        if plane_visibility(surface, scene.view) >= .1:
            references = [target_world(None, surface)]
            for item in scene.parts.values():
                result = aiming(item.part, surface)
                if result:
                    references.append(result[0])
            candidates = [(self.canvas.mapFromScene(plane_point(p,scene.view)), p) for p in references]
            cursor = self.canvas.mapFromScene(point)
            distance, nearest = min(((math.hypot(p.x()-cursor.x(), p.y()-cursor.y()), world)
                                     for p, world in candidates), key=lambda entry: entry[0])
            if distance <= 8:
                uv = surface_uv(nearest, surface)
        self.focus_pick_action.setChecked(False)
        self.set_focus_uv(*uv, surface)

    def align_focus(self, all_optics):
        optic = optical_target(self.scene)
        if not all_optics and not optic:
            return
        if not all_optics and optic.id in self.focus_locked:
            self.unlock_focus(optic.id)
            return
        self.focus_pick_action.setChecked(False)
        before = self.diagram()
        try:
            updated = lock_focus(before, self.models, None if all_optics else optic.id)
        except DiagramError as error:
            self.notify(str(error) + (' 本次整组保持原位。' if all_optics else ''), True)
            return
        self.notify('已锁定共同焦点。修改参数时会保持对准。')
        if updated != before:
            self.focus_undo = before, updated
            self.refresh_poses(updated)
        else:
            self.update_focus_panel()

    def unlock_focus(self, ident=None):
        diagram = self.diagram()
        locked = tuple(key for key in diagram.focus_locked if ident is not None and key != ident)
        self.refresh_poses(replace(diagram, focus_locked=locked))
        self.notify('已解除焦点锁定。')

    def undo_focus_alignment(self):
        if self.focus_undo and self.diagram() == self.focus_undo[1]:
            before, _ = self.focus_undo
            self.focus_undo = None
            self.message.hide()
            self.refresh_poses(before)

    def edit_part(self, field, value):
        item = self.active_item()
        if item and (field == 'name' or self.fields[field].isEnabled()):
            applied = self.apply_pose(replace(item.part, **{field: value}))
            if applied and (field == 'name' or field in SIZE_FIELDS):
                self.refresh_station_palette()

    def edit_slider(self, field, value):
        item = self.active_item()
        if item and item.part.id in self.scene.mates:
            self.apply_pose(item.part, **{field: value})

    def find_mate(self, part, *, manual=False):
        parts = {ident: item.part for ident, item in self.scene.parts.items()}
        if manual:
            return nearest_mate(part, parts, self.scene.mates.values(), self.models, tolerance=math.inf)
        return nearest_mate(part, parts, self.scene.mates.values(), self.models)

    def align_part(self):
        item = self.active_item()
        if item and item.part.id not in self.scene.mates:
            mate = self.find_mate(item.part, manual=True)
            if mate:
                self.apply_pose(item.part, mate)
            else:
                self.notify('请先添加可以配合的底座、支架或光杆。', True)

    def release_mate(self):
        item = self.active_item()
        if item and self.scene.mates.pop(item.part.id, None):
            self.update_inspector(item.part, refill=True)
            self.update_canvas_hint()
            self.scene.invalidate()

    def apply_pose(self, proposed, mate=None, *, interactive=False, **adjustment):
        before = self.diagram()
        if mate:
            before = replace(before, mates=(*before.mates, mate))
        try:
            edited = move_assembly(before, proposed, self.models, **adjustment)
            updated = maintain_focus(edited, self.models)
            if updated != edited and mate is None:
                self.check_pose_edit(before, proposed, edited, updated, adjustment)
        except DiagramError as error:
            self.notify(str(error), True)
            if not interactive:
                self.update_inspector(self.scene.parts[proposed.id].part, refill=True)
            return False
        if mate:
            self.message.hide()
        self.refresh_poses(updated, interactive=interactive)
        return True

    def check_pose_edit(self, before, proposed, edited, updated, adjustment):
        ident = proposed.id
        original = next(p for p in before.parts if p.id == ident)
        entered = next(p for p in edited.parts if p.id == ident)
        actual = next(p for p in updated.parts if p.id == ident)
        fields = [key for key in POSE_FIELDS if getattr(original, key) != getattr(proposed, key)]
        position_fields = {'x', 'y', 'z'}
        error = '当前配合无法同时保留这项调整和共同焦点。请调整光学安装参数，或解除焦点锁定。'
        for key in fields:
            delta = getattr(actual, key) - getattr(entered, key)
            if abs(delta if key in position_fields else wrap(delta)) > .05:
                raise DiagramError(error)
        if adjustment:
            mate = next(m for m in edited.mates if m.child == ident)
            values = []
            for diagram in (edited, updated):
                parts = {p.id: p for p in diagram.parts}
                plug, socket = mate_ports(mate, parts, self.models)
                values.append(slider_values(parts[ident], parts[mate.parent], plug, socket))
            for index, key in enumerate(('travel', 'twist')):
                delta = values[1][index] - values[0][index]
                if key in adjustment and abs(wrap(delta) if key == 'twist' else delta) > .05:
                    raise DiagramError(error)

    def refresh_poses(self, updated, *, interactive=False):
        self.scene.mates = {mate.child: mate for mate in updated.mates}
        self.scene.focus_target = updated.focus
        self.focus_locked = updated.focus_locked
        self.scene.focus_target_locked = bool(updated.focus_locked)
        for part in updated.parts:
            item = self.scene.parts[part.id]
            if part != item.part:
                item.set_part(part)
        if not interactive:
            active = self.active_item()
            if active:
                self.update_inspector(active.part, refill=True)
            self.update_canvas_hint()
        self.scene.invalidate()

    def rename_part(self):
        item = self.active_item()
        if item:
            name = self.part_name.text().strip()
            if not name or not name.isprintable():
                self.part_name.setText(item.part.name)
                return
            self.edit_part('name',name)
            row = self.parts.currentItem()
            row.setText(name)
            row.setToolTip(f'{name}\n{item.model.source}' if item.model else name)

    def pos_from_mouse(self, point, original):
        result = unproject(point,self.scene.view,original)
        fixed = 1 if self.scene.view in ('side', 'aisle') else 2
        return tuple(original[i] if i == fixed else round(max(-MAX_COORD,min(MAX_COORD,
                     round(value/10)*10 if self.snap.isChecked() else value)),2) for i,value in enumerate(result))

    def move_part(self, ident, point, original):
        item = self.scene.parts.get(ident)
        if item:
            x,y,z = self.pos_from_mouse(point,original)
            proposed = replace(item.part, x=x, y=y, z=z)
            moved = proposed == item.part or self.apply_pose(proposed, interactive=True)
            self.scene.snap_target = (self.find_mate(item.part) if moved and
                                      self.auto_mate.isChecked() and ident not in self.scene.mates else None)
            self.scene.invalidate()

    def finish_move(self, ident):
        mate = self.scene.snap_target
        self.scene.snap_target = None
        if mate and mate.child == ident and self.auto_mate.isChecked():
            self.apply_pose(self.scene.parts[ident].part, mate)
        else:
            self.refresh_poses(self.diagram())
        self.scene.invalidate()

    def duplicate_part(self):
        item = self.active_item()
        if not item or len(self.scene.parts)>=MAX_PARTS:
            return
        part = item.part
        copy_id = uuid4().hex
        x = part.x+25 if part.x<=MAX_COORD-25 else part.x-25
        duplicate = self.insert_part(replace(part,id=copy_id,name=part.name[:43]+' 副本',x=x))
        self.scene.clearSelection()
        duplicate.setSelected(True)
        self.update_canvas_hint()

    def remove_part(self):
        item = self.active_item()
        if not item:
            return
        if self.focus_locked and self.scene.focus_target.surface_id == item.part.id:
            self.notify('这个产品是锁定焦点的基准。请先切换到其他产品或解除焦点锁定。', True)
            return
        row = self.parts.currentRow()
        for child, mate in tuple(self.scene.mates.items()):
            if item.part.id in (mate.child, mate.parent):
                del self.scene.mates[child]
        self.scene.parts.pop(item.part.id)
        self.focus_locked = tuple(ident for ident in self.focus_locked if ident != item.part.id)
        self.scene.focus_target_locked = bool(self.focus_locked)
        if self.scene.focus_target and self.scene.focus_target.surface_id == item.part.id:
            self.scene.focus_target = None
        self.scene.removeItem(item)
        with QSignalBlocker(self.parts):
            self.parts.takeItem(row)
        self.selection_changed()
        self.update_canvas_hint()
        self.refresh_station_palette()
        self.refresh_front_view()

    def projection_for(self, parts):
        view = self.views.currentData()
        return front_view(parts) if view == 'side' else view

    def refresh_front_view(self):
        if self.scene.view != self.projection_for(item.part for item in self.scene.parts.values()):
            self.change_view(None)

    def change_view(self, _):
        chosen = self.scene.selected
        parts = self.diagram().parts
        self.scene.view = self.projection_for(parts)
        self.scene.parts.clear()
        self.scene.clear()
        with QSignalBlocker(self.parts):
            self.parts.clear()
            for part in parts:
                self.insert_part(part)
        if chosen in self.scene.parts:
            self.scene.parts[chosen].setSelected(True)
        self.update_canvas_hint()
        self.canvas.focus_parts()
        self.scene.invalidate()

    def update_canvas_hint(self):
        axis = {'side':'X 向右 / Z 向上',
                'aisle':'走道侧正视 · X 向左 / Z 向上',
                'top':'X 向右 / Y 向下 · 保持高度',
                'axon':'在 X/Y 平面拖动 · 保持高度'}[self.scene.view]
        self.count.setText(f'{len(self.scene.parts)} 部件 · {len(self.scene.mates)} 配合')
        self.reference_box.setVisible(any(item.model and item.model.background for item in self.scene.parts.values()))
        self.update_focus_panel()
        if self.scene.picking_focus:
            self.canvas_hint.setText('点击料面设置共同焦点，按 Esc 取消')
            self.canvas_hint.setToolTip('')
            return
        if self.scene.measuring:
            marks = measurement_marks(self.scene)
            pair = [marks[key] for key in self.scene.measure_points if key in marks]
            if len(pair) == 2:
                a, b = pair
                delta = ' / '.join(f'{v-u:+.1f}' for u,v in zip(a.point,b.point))
                self.canvas_hint.setText(f'A–B {math.dist(a.point, b.point):.1f} mm  ·  ΔX/Y/Z {delta}')
                self.canvas_hint.setToolTip(f'{a.owner} · {a.label} → {b.owner} · {b.label}')
            else:
                self.canvas_hint.setText('点击画布上的点作为 B' if pair else '点击画布上的点作为 A')
                self.canvas_hint.setToolTip(f'{pair[0].owner} · {pair[0].label}' if pair else '')
            return
        self.canvas_hint.setToolTip('')
        active = self.active_item()
        if active and active.model and active.model.reference_mount:
            self.canvas_hint.setText('示意支架 · 孔位和安装尺寸待核对')
            self.canvas_hint.setToolTip('支架为布置示意，安装前请核对孔位、承载和光路。')
        elif self.scene.dimensions and optical_target(self.scene):
            self.canvas_hint.setText('点图中数值按共同焦点调整 · 回车确认 / Esc 取消')
        else:
            self.canvas_hint.setText(axis+'   ·   右键平移 / 滚轮缩放')

    def set_zoom_label(self):
        self.zoom_label.setText(f'{self.canvas.transform().m11():.2f}×')

    def toggle_guides(self, enabled):
        self.scene.guides = enabled
        self.scene.invalidate()

    def toggle_reference(self, enabled):
        self.scene.show_reference = enabled
        active = self.active_item()
        if not enabled and active and active.model and active.model.background:
            self.scene.clearSelection()
        if self.canvas.fit_reference is True:
            self.canvas.fit()
        self.scene.invalidate()

    def toggle_dimensions(self, enabled):
        self.scene.dimensions = enabled
        self.scene.invalidate()

    def toggle_measurement(self, enabled):
        self.scene.measuring = enabled
        if enabled:
            self.focus_pick_action.setChecked(False)
            self.scene.measure_points.clear()
            self.canvas.setFocus()
            self.canvas.viewport().setCursor(Qt.CursorShape.CrossCursor)
        else:
            self.canvas.viewport().unsetCursor()
        self.update_canvas_hint()
        self.scene.invalidate()

    def pick_measurement(self, point):
        def screen_distance(mark):
            return (self.canvas.mapFromScene(plane_point(mark.point, self.scene.view))-point).manhattanLength()

        marks = measurement_marks(self.scene)
        picked = self.scene.measure_points
        original = marks.get(picked[0]) if len(picked) == 1 else None
        nearby = [(screen_distance(mark), key) for key, mark in marks.items()
                  if original is None or math.dist(mark.point, original.point) > .001]
        if not nearby:
            return
        nearby.sort(key=lambda candidate: (candidate[0], candidate[1][0] != self.scene.selected))
        nearest = nearby[0][0]
        if nearest > 14:
            return
        alternatives = {}
        for distance, key in nearby:
            if distance > min(14, nearest+2):
                break
            coordinates = tuple(round(v, 2) for v in marks[key].point)
            alternatives.setdefault(coordinates, key)
        if len(alternatives) > 1 and not unattended():
            menu = QMenu(self)
            for key in alternatives.values():
                mark = marks[key]
                menu.addAction(f'{mark.owner} · {mark.label}').setData(key)
            selected = menu.exec(self.canvas.viewport().mapToGlobal(point))
            if not selected:
                return
            match = tuple(selected.data())
        else:
            match = nearby[0][1]
        if len(picked) == 2:
            picked.clear()
        picked.append(match)
        self.update_canvas_hint()
        self.scene.invalidate()

    def showEvent(self,event):
        super().showEvent(event)
        if not hasattr(self,'first_view_fitted'):
            self.first_view_fitted = True
            QTimer.singleShot(0, self.canvas.focus_parts)

    def notify(self, text, error=False):
        self.message.setText(text)
        self.message.setProperty('error',error)
        self.message.style().unpolish(self.message)
        self.message.style().polish(self.message)
        self.message.show()

    def confirm_replace(self):
        if not self.has_unsaved_work() or unattended():
            return True
        return QMessageBox.question(self,'替换工位图','当前修改尚未保存，仍要替换？',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel)==QMessageBox.StandardButton.Yes

    def new(self):
        if self.confirm_replace():
            self._set_diagram(Diagram('未命名工位'))
            self.message.hide()

    def reference_diagram(self):
        return self.model_library.sample if self.model_library else Diagram('未命名工位')

    def load_sample(self):
        if self.model_library and self.confirm_replace():
            self._set_diagram(self.reference_diagram())
            self.message.hide()

    def open_file(self):
        if self.is_busy():
            return
        path,_ = QFileDialog.getOpenFileName(self,'打开工位图','','工位图 (*.json)')
        if path:
            try:
                diagram = load_diagram(path)
                if not self.confirm_replace():
                    return
                sources = {part.model_id: (part.cad_file, part.kind, part.cad_config)
                           for part in diagram.parts if part.cad_file}
                if sources:
                    start = self.diagram()

                    def apply(models):
                        if self.diagram() != start and not self.confirm_replace():
                            return
                        self.register_imports(models)
                        self.show_project(diagram, path)

                    self.read_native_models(sources, apply)
                else:
                    self.show_project(diagram, path)
            except (OSError,DiagramError) as error:
                self.notify(f'打开失败 · {error}',True)

    def restore_local_diagram(self, diagram):
        # External parts need their CAD bindings before the diagram can be edited.
        sources = {p.model_id: (p.cad_file, p.kind, p.cad_config)
                   for p in diagram.parts if p.cad_file}
        if not sources:
            self._set_diagram(diagram)
            return
        original = self.diagram()

        def loaded(models):
            if self.diagram() == original or self.confirm_replace():
                self.register_imports(models)
                self._set_diagram(diagram)
                self.notify('已恢复上次的工位图。')

        self.read_native_models(sources, loaded)

    def show_project(self, diagram, path):
        self._set_diagram(diagram, path)
        self.notify(f'已打开 {Path(path).name}')

    def import_native_file(self):
        if self.is_busy() or len(self.scene.parts) >= MAX_PARTS:
            return
        path, _ = QFileDialog.getOpenFileName(self, '读取 SolidWorks 部件', '',
                                              'SolidWorks 零件与子装配 (*.sldprt *.sldasm)')
        if not path:
            return
        kinds = {label: kind for kind, (label, _, _) in PARTS.items()}
        label, accepted = QInputDialog.getItem(self, '部件类型', '选择此模型的安装用途',
                                               list(kinds), 0, False)
        if not accepted:
            return
        kind = kinds[label]
        source = str(Path(path).resolve())
        key = 'local.' + uuid4().hex

        def apply(models):
            if len(self.scene.parts) >= MAX_PARTS:
                raise DiagramError(f'最多可放置 {MAX_PARTS} 个部件。')
            self.register_imports(models)
            model, config, _ = models[key]
            base = make_part(kind, model.label)
            self.scene.clearSelection()
            item = self.insert_part(replace(base, model_id=key, cad_file=source, cad_config=config,
                                            length=model.size[0], width=model.size[1], height=model.size[2]))
            item.setSelected(True)
            self.refresh_station_palette()
            self.update_canvas_hint()
            self.canvas.focus_parts()
            self.notify(f'已添加 {model.label}')

        self.read_native_models({key: (source, kind, '')}, apply)

    def register_imports(self, models):
        for key, (model, _, origin) in models.items():
            self.models[key] = model
            self.import_bindings[key] = tuple(origin)

    def read_native_models(self, sources, callback):
        worker = StationReadWorker(self, sources)
        self.read_worker = worker
        self.import_button.setEnabled(False)
        self.export_button.setEnabled(False)
        self.notify('正在读取 SolidWorks 模型…')

        def outcome(models, error):
            try:
                if error:
                    raise DiagramError(error)
                callback(models)
            except (OSError, DiagramError) as failure:
                self.notify(f'读取失败 · {failure}', True)

        def finished():
            self.read_worker = None
            self.import_button.setEnabled(True)
            self.export_button.setEnabled(True)

        worker.outcome.connect(outcome)
        worker.finished.connect(finished)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def save_to(self,path):
        diagram = self.diagram()
        check_mates(diagram, self.models)
        verify_focus(diagram)
        save_diagram(path,diagram)
        self.saved = diagram
        self.file_path = Path(path)

    def save_file(self):
        path,_ = QFileDialog.getSaveFileName(self,'保存工位图',str(self.file_path or '工位示意图.json'),'工位图 (*.json)')
        if path:
            try:
                target = Path(path)
                if not target.suffix:
                    target = target.with_suffix('.json')
                self.save_to(target)
                self.notify(f'已保存 {target.name}')
            except (OSError,DiagramError) as error:
                self.notify(f'保存失败 · {error}',True)

    def export_png(self,path):
        if not self.scene.parts:
            raise DiagramError('请先添加需要出图的部件。')
        diagram = self.diagram()
        image = QImage(1660,1050+32*len(diagram.parts),QImage.Format.Format_RGB32)
        image.fill(QColor('#ffffff'))
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setPen(QColor('#192d40'))
        font = QFont(self.font())
        font.setPixelSize(31)
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(QPointF(42,52),QFontMetrics(font).elidedText(diagram.title,Qt.TextElideMode.ElideRight,1550))
        font.setPixelSize(17)
        font.setBold(False)
        painter.setFont(font)
        label = '正视 X/Z（走道侧）' if self.scene.view == 'aisle' else VIEW_LABELS[self.scene.view]
        painter.drawText(QPointF(42,83),f'{label}   ·   mm   ·   '
                         f'{len(diagram.parts)} 部件   ·   {len(diagram.mates)} 配合')
        self.scene.exporting = True
        try:
            target = QRectF(42,105,1576,850)
            source = self.scene.content_rect(include_reference=False)
            aspect = target.width()/target.height()
            pad_x = max(0,(source.height()*aspect-source.width())/2)
            pad_y = max(0,(source.width()/aspect-source.height())/2)
            source.adjust(-pad_x,-pad_y,pad_x,pad_y)
            self.scene.render(painter,target,source,Qt.AspectRatioMode.KeepAspectRatio)
            self.export_dimensions(painter,diagram.parts)
        finally:
            self.scene.exporting = False
            painter.end()
        if not image.save(str(path),'PNG'):
            raise DiagramError('无法写入 PNG，请检查输出目录。')

    def export_dimensions(self,painter,parts):
        columns = (66, 401, 715, 1015, 1294)
        painter.fillRect(QRectF(42,974,1576,34),QColor('#e9eff3'))
        font = QFont(self.font())
        font.setPixelSize(17)
        painter.setFont(font)
        painter.setPen(QColor('#263b4c'))
        headings = ('部件', '安装点 X / Y / Z · mm', '长 / 宽 / 高 · mm', '平面 / 前后 / 侧倾 · °', '配合对象')
        for x, label in zip(columns, headings):
            painter.drawText(QPointF(x,997),label)
        for index, part in enumerate(parts):
            y = 1008+32*index
            if index%2:
                painter.fillRect(QRectF(42,y,1576,32),QColor('#f1f5f7'))
            painter.fillRect(QRectF(50,y+10,8,10),QColor(COLORS[part.kind]))
            mate = self.scene.mates.get(part.id)
            parent = self.scene.parts.get(mate.parent) if mate else None
            values = (
                QFontMetrics(font).elidedText(part.name,Qt.TextElideMode.ElideRight,325),
                ' / '.join(f'{v:.3f}'.rstrip('0').rstrip('.') for v in (part.x,part.y,part.z)),
                ' / '.join(f'{v:g}' for v in (part.length,part.width,part.height)),
                ' / '.join(f'{v:.4g}' for v in (part.yaw, part.tilt, part.roll)),
                QFontMetrics(font).elidedText(parent.part.name, Qt.TextElideMode.ElideRight, 310) if parent else '—',
            )
            for x, label in zip(columns,values):
                painter.drawText(QPointF(x,y+22),label)

    def export_file(self):
        path,_ = QFileDialog.getSaveFileName(self,'导出当前视图','工位示意图.png','PNG 图像 (*.png)')
        if path:
            try:
                target = Path(path)
                if not target.suffix:
                    target = target.with_suffix('.png')
                self.export_png(target)
                self.notify(f'已导出 {target.name}')
            except DiagramError as error:
                self.notify(str(error),True)

    def is_busy(self):
        return self.export_worker is not None or self.read_worker is not None

    def export_engineering(self):
        if self.is_busy():
            return
        diagram = self.diagram()
        if not diagram.parts:
            self.notify('请先在工位画布中摆放部件。', True)
            return
        destination = QFileDialog.getExistingDirectory(self, '选择安装工程图的输出目录')
        if not destination:
            return
        worker = StationExportWorker(self, destination, diagram, dict(self.import_bindings),
                                     focus_table=self.focus_table_action.isChecked(),
                                     template_scale=self.template_scale_action.isChecked(),
                                     pdf=self.pdf_action.isChecked())
        self.export_worker = worker
        self.export_button.setEnabled(False)
        self.notify('正在准备安装工程图…')
        worker.progress.connect(self.notify)
        worker.outcome.connect(self._engineering_outcome)
        worker.finished.connect(self._engineering_finished)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _engineering_outcome(self, folder, error):
        if error:
            self.notify(error, True)
        else:
            extra = '、PDF' if self.export_worker.pdf else ''
            self.notify(f'已导出装配、工程图、DWG{extra}、轴测图和正视图 · {folder}')

    def _engineering_finished(self):
        self.export_worker = None
        self.export_button.setEnabled(True)
