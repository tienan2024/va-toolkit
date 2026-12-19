"""Reorder the visible tools without changing page identities or document state."""
from time import monotonic
from PySide6.QtCore import QEvent, Qt, QTimer, QVariantAnimation, QEasingCurve, QRectF, QPointF
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QApplication, QHBoxLayout, QWidget, QGraphicsOpacityEffect

from appearance import appearance_settings, save_preferences


class DragTile(QWidget):
    """Paint over the navigation bar, leaving the real mouse grab on the button."""
    def __init__(self, strip):
        super().__init__(strip.parentWidget())
        self.strip = strip
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hide()
        self.lift = QVariantAnimation(self, duration=220)
        self.lift.setStartValue(0.)
        self.lift.setEndValue(1.)
        self.lift.setEasingCurve(QEasingCurve.Type.OutBack)
        self.tilt = QVariantAnimation(self, duration=270)
        self.tilt.setEndValue(0.)
        self.tilt.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.land = QVariantAnimation(self, duration=185)
        self.land.setStartValue(0.)
        self.land.setEndValue(1.)
        self.land.setEasingCurve(QEasingCurve.Type.OutCubic)
        for anim in (self.lift, self.tilt, self.land):
            anim.valueChanged.connect(self.update_frame)
        self.land.finished.connect(self.clear)

    def update_frame(self, _):
        if self.landing and not self.isHidden():
            self.button.graphicsEffect().setOpacity(self.land.currentValue() ** 3)
        self.update()

    def clear(self):
        for anim in (self.land, self.lift, self.tilt):
            anim.stop()
        if not self.isHidden():
            self.hide()
            self.button.setGraphicsEffect(None)

    def start(self, button):
        self.clear()
        self.button = button
        self.setGeometry(self.parentWidget().rect())
        self.dark = self.window().property('vtTheme') == 'classic'
        self.x_pos = self.slot = button.x()
        self.last_time = monotonic()
        self.landing = False
        self.tilt.setStartValue(0.)
        self.tilt.setCurrentTime(0)
        self.icon = button.icon().pixmap(button.iconSize(), self.devicePixelRatioF())
        ink = QPainter(self.icon)
        ink.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
        ink.fillRect(self.icon.rect(), Qt.GlobalColor.white)
        ink.end()
        effect = QGraphicsOpacityEffect(button)
        effect.setOpacity(0.)
        button.setGraphicsEffect(effect)
        self.raise_()
        self.show()
        if self.strip.motion:
            self.lift.start()

    def follow(self, x):
        now = monotonic()
        dx = x - self.x_pos
        if self.strip.motion and dx:
            velocity = dx / max(.016, min(.065, now - self.last_time))
            angle = max(-3.0, min(3.0, velocity * .003))
            current = self.tilt.currentValue()
            self.tilt.stop()
            self.tilt.setStartValue(current * .45 + angle * .55)
            self.tilt.start()
        self.last_time = now
        self.x_pos = x
        self.update()

    def settle(self):
        if not self.strip.motion or not self.strip.isVisible():
            self.clear()
            return
        self.landing = True
        self.lift.stop()
        self.land.start()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.translate(self.strip.pos())
        b = self.button
        done = self.land.currentValue() if self.landing else 0.
        p.setOpacity(1 - done ** 3)
        height = self.lift.currentValue() * (1 - done) if self.strip.motion else 0.
        x = self.x_pos + (b.x() - self.x_pos) * done
        w, h = b.width(), b.height()
        rect = QRectF(self.slot, b.y(), w, h).adjusted(1, 1, -1, -1)
        if not self.landing:
            p.setPen(QPen(QColor('#af805e' if self.dark else '#b8abef'), 1, Qt.PenStyle.DashLine))
            p.setBrush(QColor('#302c2d' if self.dark else '#f3f0ff'))
            p.drawRoundedRect(rect, 8, 8)
        p.translate(x + w / 2, b.y() + h / 2 - 2.4 * height)
        p.rotate(self.tilt.currentValue() * (1 - done))
        p.scale(1 + .032 * height, 1 + .032 * height)
        face = QRectF(-w / 2, -h / 2, w, h)
        p.setPen(Qt.PenStyle.NoPen)
        for radius in (5, 3, 1):
            p.setBrush(QColor(10, 12, 28, round(17 * height)))
            p.drawRoundedRect(face.adjusted(-radius, -radius, radius, radius).translated(0, 3), 9, 9)
        gradient = QLinearGradient(face.topLeft(), face.bottomRight())
        gradient.setColorAt(0, QColor('#cf671f' if self.dark else '#7855cf'))
        gradient.setColorAt(1, QColor('#a64010' if self.dark else '#5036a5'))
        p.setBrush(gradient)
        p.setPen(QColor(255,255,255,75))
        p.drawRoundedRect(face, 8, 8)
        p.setFont(b.font())
        p.setPen(Qt.GlobalColor.white)
        icon_w = self.icon.deviceIndependentSize().width()
        x0 = -(icon_w + 5 + p.fontMetrics().horizontalAdvance(b.text())) / 2
        p.drawPixmap(QPointF(x0, -self.icon.deviceIndependentSize().height() / 2), self.icon)
        p.drawText(face.adjusted(x0 + w/2 + icon_w + 5,0,0,0),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, b.text())
        p.end()


class ToolStrip(QWidget):
    HOLD_MS = 480

    def __init__(self, buttons, parent):
        super().__init__(parent)
        self.setStyleSheet('ToolStrip { background: transparent; }')
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(0, 3, 0, 3)
        self.row.setSpacing(5)
        self.buttons = {button.property('navIcon'): button for button in buttons}
        self.default_order = list(self.buttons)
        settings = appearance_settings()
        self.sorting = settings.value('ui/sorting', True, type=bool)
        self.motion = settings.value('ui/motion', True, type=bool)
        stored = settings.value('ui/toolOrder', [])
        self.set_order(stored if isinstance(stored, list) else [])
        self.pressed = None
        self.dragging = False
        self.hold = QTimer(self, singleShot=True, interval=self.HOLD_MS)
        self.hold.timeout.connect(self._begin)
        self.slide = QVariantAnimation(self, duration=145)
        self.slide.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.slide.setStartValue(0.0)
        self.slide.setEndValue(1.0)
        self.slide.valueChanged.connect(self._animate_neighbors)
        self.tile = DragTile(self)
        for button in buttons:
            button.installEventFilter(self)
        self.window().installEventFilter(self)

    def set_order(self, keys):
        # Drop obsolete and duplicate keys. New tools join at the end on upgrade.
        self.order = list(dict.fromkeys(
            key for key in [*keys, *self.default_order] if isinstance(key, str) and key in self.buttons
        ))
        for index, key in enumerate(self.order):
            self.row.insertWidget(index, self.buttons[key])
        self.row.activate()
        for first, second in zip(self.order, self.order[1:]):
            QWidget.setTabOrder(self.buttons[first], self.buttons[second])

    def eventFilter(self, obj, event):
        kind = event.type()
        if self.pressed is not None:
            if (kind in (QEvent.Type.WindowDeactivate, QEvent.Type.Hide, QEvent.Type.UngrabMouse)
                    or (obj is self.window() and kind == QEvent.Type.Resize)):
                self._finish(False)
            elif kind == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
                self._finish(False)
                return True
            elif obj is self.pressed:
                if kind == QEvent.Type.MouseMove:
                    point = self.mapFromGlobal(event.globalPosition().toPoint())
                    if self.dragging:
                        self._drag_to(point.x())
                        return True
                    if (point - self.start).manhattanLength() > QApplication.startDragDistance():
                        self.hold.stop()
                elif kind == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
                    if self.dragging:
                        point = self.mapFromGlobal(event.globalPosition().toPoint())
                        self._drag_to(point.x())
                        self._finish(self.rect().adjusted(-12, -12, 12, 12).contains(point))
                        return True
                    self.hold.stop()
                    self.pressed = None

        if (kind == QEvent.Type.MouseButtonPress and self.sorting
                and event.button() == Qt.MouseButton.LeftButton and obj in self.buttons.values()):
            self.tile.clear()
            self.pressed = obj
            self.start = self.mapFromGlobal(event.globalPosition().toPoint())
            self.hold.start()
        return False

    def _begin(self):
        button = self.pressed
        if button is None or not button.isDown():
            return
        self.dragging = True
        self.proposed = self.order.copy()
        self.active = button.property('navIcon')
        self.original = {key: item.geometry() for key, item in self.buttons.items()}
        self.offset = self.start.x() - button.x()
        self.drag_x = button.x()
        self.row.setEnabled(False)
        button.setDown(False)
        button.setCursor(Qt.CursorShape.ClosedHandCursor)
        self.tile.start(button)

    def _drag_to(self, x):
        self.drag_x = max(0, min(self.width() - self.pressed.width(), x - self.offset))
        self.tile.follow(self.drag_x)
        # Compute real slot centers for differently sized buttons. Use the
        # unchanging geometry so moving neighbors cannot flip the insertion.
        center = self.drag_x + self.pressed.width() // 2
        others = [key for key in self.order if key != self.active]
        slots = [self.original[self.order[0]].x()]
        for key in others:
            slots.append(slots[-1] + self.original[key].width() + self.row.spacing())
        destination = min(range(len(slots)),
                          key=lambda index: abs(center - (slots[index] + self.pressed.width() // 2)))
        others.insert(destination, self.active)
        if others == self.proposed:
            return
        self.proposed = others
        self.tile.slot = slots[destination]
        self.slide.stop()
        self.positions = {}
        left = slots[0]
        for key in self.proposed:
            if key != self.active:
                self.positions[key] = (self.buttons[key].x(), left)
            left += self.original[key].width() + self.row.spacing()
        if self.motion:
            self.slide.start()
        else:
            self._animate_neighbors(1.0)

    def _animate_neighbors(self, fraction):
        for key, (start, end) in self.positions.items():
            self.buttons[key].move(round(start + (end - start) * fraction), self.original[key].y())

    def _finish(self, commit):
        self.hold.stop()
        button, self.pressed = self.pressed, None
        button.setDown(False)
        if not self.dragging:
            return
        self.dragging = False
        self.slide.stop()
        button.unsetCursor()
        self.row.setEnabled(True)
        if commit and self.proposed != self.order:
            try:
                save_preferences(toolOrder=self.proposed)
            except OSError as exc:
                self.window().statusBar().showMessage(str(exc), 5000)
            else:
                self.order = self.proposed
        self.set_order(self.order)
        self.tile.settle()
