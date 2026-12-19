"""Visual feedback for a validated rule operation. Never inject system mouse events."""
from PySide6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget
from appearance import appearance_settings


class ActionCursor(QWidget):
    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.hide()
        self.animation = QVariantAnimation(self)
        self.animation.setStartValue(0.)
        self.animation.setEndValue(1.)
        self.animation.setDuration(1050)
        self.animation.valueChanged.connect(self.update_frame)
        self.animation.finished.connect(self.advance)
        self.queue = []
        self.last = None

    def update_frame(self, value):
        self.fraction = value
        self.update()

    def play(self, actions):
        self.cancel()
        if not appearance_settings().value('ui/motion', True, type=bool) or not self.page.isVisible():
            return
        self.queue = list(actions)
        self.advance()

    def cancel(self):
        self.animation.stop()
        self.queue.clear()
        self.hide()

    def advance(self):
        if not self.queue or not self.page.isVisible():
            self.hide()
            return
        self.section, self.target, self.label = self.queue.pop(0)
        self.page.rule_scroll.ensureWidgetVisible(self.target, 12, 64)
        self.setGeometry(self.page.rect())
        self.start = self.last or QPointF(self.page.width() * .54, self.page.height() * .42)
        self.fraction = 0
        self.show()
        self.raise_()
        self.animation.start()

    def paintEvent(self, event):
        if self.size() != self.page.size():
            self.resize(self.page.size())
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = self.fraction
        p.setOpacity(min(1., (1.-t)*5))
        viewport = self.page.rule_scroll.viewport()
        visible = QRectF(self.mapFromGlobal(viewport.mapToGlobal(viewport.rect().topLeft())), viewport.size())
        def rect(widget):
            top = self.mapFromGlobal(widget.mapToGlobal(widget.rect().topLeft()))
            return QRectF(top, widget.size()).intersected(visible)
        target = rect(self.target)
        if target.isEmpty():
            p.end()
            return
        accent = QColor('#7350d4')
        p.setPen(QPen(accent, 2))
        p.setBrush(QColor(127, 93, 238, 23))
        p.drawRoundedRect(rect(self.section).adjusted(1, 1, -1, -1), 7, 7)
        end = target.center()
        u = QEasingCurve(QEasingCurve.Type.InOutCubic).valueForProgress(min(1., t / .65))
        pos = self.start * (1-u) + end*u + QPointF(0, -105*u*(1-u))
        self.last = pos
        if t > .6:
            radius = 6 + 75*(t-.6)
            p.drawEllipse(end, radius, radius)
        p.translate(pos)
        p.setBrush(accent)
        p.setPen(QPen(Qt.GlobalColor.white, 1.6))
        path = QPainterPath()
        for x, y in [(0,0), (4,24), (10,16), (21,14)]:
            path.lineTo(x, y)
        path.closeSubpath()
        p.drawPath(path)
        width = p.fontMetrics().horizontalAdvance(self.label)+20
        p.setPen(Qt.PenStyle.NoPen)
        x = 16 if pos.x()+width+16 < self.width() else -width-8
        y = 18 if pos.y()+43 < self.height() else -32
        box = QRectF(x, y, width, 25)
        p.drawRoundedRect(box, 9, 9)
        p.setPen(Qt.GlobalColor.white)
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, self.label)
        p.end()
