"""Interactive walkthroughs highlight the actual controls without executing commands."""
from PySide6.QtCore import QEasingCurve, QEvent, QPoint, QPropertyAnimation, QRect, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPolygon
from PySide6.QtWidgets import (
    QApplication, QFrame, QGraphicsView, QHBoxLayout, QLabel, QPushButton, QScrollArea, QTabWidget, QVBoxLayout, QWidget,
)

from appearance import appearance_settings, guide_portrait, save_preferences
from guide_steps import TOURS


class Walkthrough(QWidget):
    def __init__(self, window):
        super().__init__(window.centralWidget())
        self.hide()
        self.host = window
        self.enabled_for_startup = False
        self.pending = QTimer(self, singleShot=True)
        self.pending.timeout.connect(lambda: self.start(self.host.pages.currentIndex()))
        self.target_rect = QRect()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.panel = QFrame(self)
        self.panel.setObjectName('GuidePanel')
        self.panel.setFixedWidth(500)
        self.reflow = QTimer(self, singleShot=True)
        self.reflow.timeout.connect(self.position_panel)
        self.anchors = set()
        self.pointer = QPolygon()
        self.panel.setStyleSheet("""
            QFrame#GuidePanel { background: white; border: 2px solid #beaae0; border-radius: 18px; }
            QLabel { color: #27354c; background: transparent; }
            QLabel#GuideTitle { font-size: 18px; font-weight: 700; }
            QLabel#GuideCount { color: #6c5096; font-weight: 600; }
            QPushButton#Primary { background: #674d90; color: white; border: none; }
            QPushButton#Primary:hover { background: #503775; }
        """)
        row = QHBoxLayout(self.panel)
        row.setContentsMargins(12, 16, 18, 16)
        row.setSpacing(12)
        self.art = QLabel()
        self.art.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row.addWidget(self.art)
        column = QVBoxLayout()
        row.addLayout(column, 1)
        self.count = QLabel()
        self.count.setObjectName('GuideCount')
        self.title = QLabel()
        self.title.setObjectName('GuideTitle')
        self.body = QLabel()
        self.body.setWordWrap(True)
        for label in (self.count, self.title, self.body):
            column.addWidget(label)
        actions = QHBoxLayout()
        self.skip = QPushButton('跳过')
        self.back = QPushButton('上一步')
        self.forward = QPushButton('下一步')
        self.forward.setObjectName('Primary')
        self.skip.clicked.connect(self.finish)
        self.back.clicked.connect(lambda: self.step(-1))
        self.forward.clicked.connect(lambda: self.step(1))
        actions.addWidget(self.skip)
        actions.addStretch()
        actions.addWidget(self.back)
        actions.addWidget(self.forward)
        column.addLayout(actions)
        self.pulse = QVariantAnimation(self, duration=1450, loopCount=-1)
        self.pulse.setKeyValues([(0.0, 0.0), (0.5, 1.0), (1.0, 0.0)])
        self.pulse.valueChanged.connect(lambda _: self.update())
        self.enter = QPropertyAnimation(self.panel, b'pos', self)
        self.enter.setDuration(220)
        self.enter.setEasingCurve(QEasingCurve.Type.OutBack)

    def enable(self):
        self.enabled_for_startup = True
        if not self.isVisible():
            self.page_changed(self.host.pages.currentIndex())

    def page_changed(self, index):
        if self.isVisible():
            self.dismiss()
        self.pending.stop()
        if self.enabled_for_startup and 0 <= index < len(TOURS):
            self.pending.start(0)

    def replay(self, index, portrait=None):
        if not 0 <= index < len(TOURS):
            return
        # A preview from settings must not start a new receiver or USB session.
        tablet = self.host.annotation
        auto_start = tablet.auto_start
        try:
            if TOURS[index][0] == 'pen':
                tablet.auto_start = False
            self.host.select_page(index)
        finally:
            tablet.auto_start = auto_start
        self.pending.stop()
        self.start(index, manual=True, portrait=portrait)

    def start(self, index, manual=False, portrait=None):
        if self.isVisible() or not 0 <= index < len(TOURS) or index != self.host.pages.currentIndex():
            return
        tool, self.key, build_steps = TOURS[index]
        if not manual and appearance_settings().value('ui/' + self.key, False, type=bool):
            return
        page = self.host.pages.currentWidget()
        busy = getattr(page, 'is_busy', lambda: False)()
        if busy or QApplication.activeModalWidget():
            if manual:
                self.host.statusBar().showMessage('当前任务完成后可重新引导。', 4500)
            elif tool == 'pen' and busy:
                # On first entry the receiver starts asynchronously before the overlay.
                self.pending.start(300)
            return
        if portrait is None:
            portrait = appearance_settings().value('ui/portrait', '', type=str)
        self.art.setPixmap(guide_portrait(portrait, 156))
        # Snapshot navigation only. The tour never clicks a live business action.
        self.original_tabs = {}
        self.steps = build_steps(page)
        self.original_scroll = {}
        for target, _, _ in self.steps:
            for widget in self.ancestors(target):
                if isinstance(widget, QTabWidget):
                    self.original_tabs[widget] = widget.currentIndex()
                if isinstance(widget, (QScrollArea, QGraphicsView)):
                    for bar in (widget.verticalScrollBar(), widget.horizontalScrollBar()):
                        self.original_scroll[bar] = bar.value()
        self.index = 0
        self.previous_focus = QApplication.focusWidget()
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        self.setFocus()
        QApplication.instance().installEventFilter(self)
        self.step(0)

    def step(self, delta):
        self.index = max(0, self.index + delta)
        if self.index == len(self.steps):
            self.finish()
            return
        target, title, body = self.steps[self.index]
        self.count.setText(f'{self.host.page_title.text()}    ·    {self.index + 1} / {len(self.steps)}')
        self.title.setText(title)
        self.body.setText(body)
        self.back.setEnabled(self.index > 0)
        self.forward.setText('完成' if self.index + 1 == len(self.steps) else '下一步')
        chain = list(self.ancestors(target))
        self.anchors = set(chain)
        # Reveal the actual child, even on replay from another tab or a scrolled page.
        for tabs in reversed(chain):
            if tabs not in self.original_tabs:
                continue
            for i in range(tabs.count()):
                if tabs.widget(i) in self.anchors:
                    tabs.setCurrentIndex(i)
                    break
        self.panel.adjustSize()
        self.enter.stop()
        self.position_panel()
        self.reflow.start(0)
        if self.host.tools.motion and self.panel.isVisible():
            self.enter.setStartValue(self.panel.pos() + QPoint(0, 10))
            self.enter.setEndValue(self.panel.pos())
            self.enter.start()
            self.pulse.start()

    def ancestors(self, widget):
        while widget and widget != self.parentWidget():
            yield widget
            # Shipping card editors are children of a scene proxy, not the page.
            proxy = widget.graphicsProxyWidget() if widget.isWindow() else None
            if proxy and proxy.scene() and proxy.scene().views():
                widget = proxy.scene().views()[0].viewport()
            else:
                widget = widget.parentWidget()

    def bounds(self, widget):
        # The overlay and page are siblings. Map through their shared parent.
        origin = widget.mapTo(self.parentWidget(), QPoint()) - self.pos()
        return QRect(origin, widget.size())

    def position_panel(self):
        if not self.isVisible():
            return
        target = self.steps[self.index][0]
        proxy = target.window().graphicsProxyWidget()
        if proxy is not None:
            view = proxy.scene().views()[0]
            scene_rect = proxy.mapRectToScene(proxy.subWidgetRect(target))
            view.ensureVisible(scene_rect, 12, 12)
            viewport = self.bounds(view.viewport())
            region = view.mapFromScene(scene_rect).boundingRect().translated(viewport.topLeft())
            region = region.intersected(viewport).intersected(self.rect())
        else:
            for widget in self.ancestors(target.parentWidget()):
                if isinstance(widget, QScrollArea):
                    widget.ensureWidgetVisible(target, 8, 10)
            region = self.bounds(target).intersected(self.rect())
            for widget in self.ancestors(target.parentWidget()):
                region = region.intersected(self.bounds(widget))
        if not target.isVisible() or region.isEmpty():
            # A collapsed pane may stay hidden. Keep the controls reachable until
            # the next layout pass can locate the target, without a false highlight.
            self.enter.stop()
            self.panel.move(self.rect().center() - self.panel.rect().center())
            self.panel.show()
            self.target_rect = QRect()
            self.pointer.clear()
            self.update()
            return
        self.panel.show()
        self.target_rect = region.adjusted(-4, -4, 4, 4)
        destination, self.pointer = self.placement(self.target_rect)
        if self.enter.state() != QPropertyAnimation.State.Running or self.enter.endValue() != destination:
            self.enter.stop()
            self.panel.move(destination)
        self.update()

    def placement(self, box):
        """Prefer the open side of a column, keeping the pointer on the control."""
        room = self.rect().adjusted(14, 14, -14, -14)
        w, h = self.panel.width(), self.panel.height()
        center = box.center()
        x = max(room.left(), min(center.x() - w // 2, room.right() - w + 1))
        y = max(room.top(), min(center.y() - h // 2, room.bottom() - h + 1))
        gap = 18
        candidates = [
            (QPoint(box.right() + gap, y), QPoint(-1, 0)),
            (QPoint(box.left() - gap - w, y), QPoint(1, 0)),
            (QPoint(x, box.bottom() + gap), QPoint(0, -1)),
            (QPoint(x, box.top() - gap - h), QPoint(0, 1)),
        ]
        for pos, direction in candidates:
            panel = QRect(pos, self.panel.size())
            if not room.contains(panel):
                continue
            if direction.x():
                base = QPoint(panel.left() if direction.x() < 0 else panel.right(),
                              max(panel.top()+22, min(center.y(), panel.bottom()-22)))
                span = QPoint(0, 9)
            else:
                base = QPoint(max(panel.left()+22, min(center.x(), panel.right()-22)),
                              panel.top() if direction.y() < 0 else panel.bottom())
                span = QPoint(9, 0)
            return pos, QPolygon([base-span, base+direction*11, base+span])
        return QPoint(x, room.top() if center.y() > room.center().y() else room.bottom()-h), QPolygon()

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind in (QEvent.Type.Resize, QEvent.Type.Move, QEvent.Type.Show, QEvent.Type.LayoutRequest):
            if obj == self.parentWidget():
                self.setGeometry(obj.rect())
                self.reflow.start(0)
            elif obj in self.anchors:
                self.reflow.start(0)
        if kind == QEvent.Type.Shortcut and QApplication.activeWindow() == self.host:
            return True
        if kind == QEvent.Type.KeyPress and isinstance(obj, QWidget) and obj.window() == self.host:
            if event.key() == Qt.Key.Key_Escape:
                self.finish()
            elif event.key() in (Qt.Key.Key_Right, Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
                self.step(1)
            elif event.key() == Qt.Key.Key_Left:
                self.step(-1)
            return True
        return False

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.target_rect.contains(event.pos()):
            self.step(1)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        cutout = QPainterPath()
        cutout.addRect(self.rect())
        cutout.addRoundedRect(self.target_rect, 9, 9)
        painter.fillPath(cutout, QColor(12, 22, 40, 162))
        pulse = self.pulse.currentValue() if self.pulse.state() == QVariantAnimation.State.Running else 0
        painter.setPen(QPen(QColor('#ffbc68'), 2 + pulse * 2))
        painter.drawRoundedRect(self.target_rect, 9, 9)
        if self.pointer and self.enter.state() != QPropertyAnimation.State.Running:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor('#beaae0'))
            painter.drawPolygon(self.pointer)

    def finish(self):
        self.dismiss()
        try:
            save_preferences(**{self.key: True})
        except OSError as exc:
            self.host.statusBar().showMessage(str(exc), 5000)

    def dismiss(self):
        self.pending.stop()
        QApplication.instance().removeEventFilter(self)
        self.enter.stop()
        self.pulse.stop()
        self.reflow.stop()
        self.hide()
        for tabs, index in self.original_tabs.items():
            tabs.setCurrentIndex(index)
        # Canvas tab changes schedule a scroll reset, so restore after that reset.
        scroll = self.original_scroll
        def restore_scroll():
            if not self.isVisible():
                for bar, value in scroll.items():
                    bar.setValue(value)
        QTimer.singleShot(0, self, restore_scroll)
        if self.previous_focus and self.previous_focus.isVisible():
            self.previous_focus.setFocus()
