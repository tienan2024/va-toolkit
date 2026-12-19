"""Desktop companion for the script workspace. No second model session or SOL writer."""
import math
from resource_paths import RESOURCE_ROOT
import time

import numpy as np
from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, QSize, Qt, QTimer, QSignalBlocker
from PySide6.QtGui import (QBitmap, QColor, QFont, QGuiApplication, QImage, QKeySequence,
                           QPainter, QPainterPath, QPen, QPixmap, QRadialGradient, QShortcut)
from PySide6.QtWidgets import (QApplication, QFileDialog, QFrame, QGraphicsDropShadowEffect, QHBoxLayout,
                               QLabel, QMenu, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget)

from appearance import appearance_settings, save_preferences

FLAGS = (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint |
         Qt.WindowType.NoDropShadowWindowHint)
SIZES = {'小': 134, '标准': 186, '大': 248}


def portrait(path):
    """Use the full figure. Only mask paper connected to the outside of the built-in art."""
    art = QPixmap(path) if path else QPixmap()
    if not art.isNull():
        return art.scaled(680, 850, Qt.AspectRatioMode.KeepAspectRatio,
                          Qt.TransformationMode.SmoothTransformation)
    art = QPixmap(str(RESOURCE_ROOT / 'assets' / 'guide.png'))
    if art.isNull() or art.hasAlphaChannel():
        return art
    # White clothes must stay opaque. Qt floods inward from the corners of
    # this high-contrast silhouette instead of removing every white pixel.
    gray = art.toImage().convertToFormat(QImage.Format.Format_Grayscale8)
    pixels = np.frombuffer(gray.bits(), dtype=np.uint8).reshape(gray.height(), gray.bytesPerLine())
    pixels[:] = np.where(pixels > 232, 255, 0)
    art.setMask(QBitmap.fromImage(gray.createHeuristicMask()))
    return art


def clamped(point, size, area):
    x = min(point.x(), area.right()+1-size.width())
    y = min(point.y(), area.bottom()+1-size.height())
    return QPoint(max(area.left(), x), max(area.top(), y))


def panel_origin(pet, size, area):
    """Keep the small window next to the figure, including on negative-coordinate monitors."""
    choices = [
        QPoint(pet.left()-size.width()+4, pet.bottom()-size.height()+1),
        QPoint(pet.right()-3, pet.bottom()-size.height()+1),
        QPoint(pet.center().x()-size.width()//2, pet.top()-size.height()),
        QPoint(pet.center().x()-size.width()//2, pet.bottom()+1),
    ]
    # Prefer either side. Fall back to above/below on a narrow monitor.
    for pos in choices:
        if pos.x() >= area.left() and pos.x()+size.width() <= area.right()+1:
            point = clamped(pos, size, area)
            if not pet.adjusted(6, 0, -6, 0).intersects(QRect(point, size)):
                return point
    return min((clamped(p, size, area) for p in choices),
               key=lambda p: pet.intersected(QRect(p, size)).width() *
                             pet.intersected(QRect(p, size)).height())


class PetDialog(QWidget):
    """Small editor, with one shared draft and the same pending review as the main tab."""
    def __init__(self, pet):
        super().__init__(pet, FLAGS)
        self.pet, self.assistant = pet, pet.assistant
        self.setWindowTitle('VA Toolkit · 桌面宠物')
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.setFixedWidth(352)
        self.setStyleSheet("""
            QWidget {font: 13px 'Microsoft YaHei UI'; color:#253047;}
            QFrame#Card {background:#fdfdff;border:1px solid #dad8ec;border-radius:18px;}
            QLabel {background:transparent; border:none;}
            QLabel#Title {font-weight:700;font-size:16px;color:#282440;}
            QLabel#Note {font-size:12px;color:#686684;}
            QLabel#Target {color:#6247ab;font-weight:600;}
            QPushButton {border:0;border-radius:9px;padding:7px 11px;background:#f0eff9;color:#494568;}
            QPushButton:hover {background:#e7e3f6;}
            QPushButton#Main {background:#644bb6;color:#fff;font-weight:600;}
            QPushButton#Main:hover {background:#533b9f;}
            QPushButton#Stop {background:#fce8e4;color:#963526;}
            QPushButton#Close {padding:0;font-size:19px;background:transparent;color:#746f8c;}
            QPushButton#Close:hover {background:#efedf7;}
            QPushButton:disabled {background:#ebeaf3;color:#9391a8;}
            QPlainTextEdit {background:white;border:1px solid #d9d7e8;border-radius:10px;padding:7px;
                            font-size:14px;selection-background-color:#7155bc;}
            QPlainTextEdit:focus {border-color:#8e76d2;}
        """)
        shell = QVBoxLayout(self)
        shell.setContentsMargins(14, 12, 14, 17)
        card = QFrame()
        card.setObjectName('Card')
        shadow = QGraphicsDropShadowEffect(card)
        shadow.setColor(QColor(41, 30, 85, 46))
        shadow.setBlurRadius(22)
        shadow.setOffset(0, 4)
        card.setGraphicsEffect(shadow)
        shell.addWidget(card)
        box = QVBoxLayout(card)
        box.setContentsMargins(16, 12, 16, 16)
        box.setSpacing(9)
        row = QHBoxLayout()
        title = QLabel('✦  脚本助手')
        title.setObjectName('Title')
        row.addWidget(title, 1)
        self.import_button = QPushButton('导入修改单')
        self.import_button.setStyleSheet('QPushButton {background:transparent;color:#614ab0;padding:4px;}'
                                         'QPushButton:hover {background:#efedf7;}')
        self.import_button.setToolTip('离线检查已有的脚本修改单')
        self.import_button.clicked.connect(self.import_review)
        row.addWidget(self.import_button)
        self.collapse = QPushButton('×')
        self.collapse.setObjectName('Close')
        self.collapse.setAccessibleName('收起对话')
        self.collapse.setToolTip('收起对话  Esc')
        self.collapse.setFixedSize(26, 26)
        self.collapse.clicked.connect(self.hide)
        row.addWidget(self.collapse)
        box.addLayout(row)
        self.target = QLabel()
        self.target.setObjectName('Target')
        self.target.setTextFormat(Qt.TextFormat.PlainText)
        box.addWidget(self.target)
        self.message = QLabel()
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        self.message.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.addWidget(self.message)
        self.edit = QPlainTextEdit()
        self.edit.setFixedHeight(78)
        self.edit.setTabChangesFocus(True)
        self.edit.setAccessibleName('脚本修改要求')
        self.edit.setPlaceholderText('想怎么改？例如，只把内装检测的“折角”归到污点。')
        self.edit.setPlainText(self.assistant.prompt.toPlainText())
        self.edit.textChanged.connect(self.to_workspace)
        self.assistant.prompt.textChanged.connect(self.from_workspace)
        box.addWidget(self.edit)
        self.note = QLabel('需求和判定规则将发给模型服务，请勿填写密码。')
        self.note.setObjectName('Note')
        self.note.setWordWrap(True)
        box.addWidget(self.note)
        actions = QHBoxLayout()
        self.open = QPushButton('查看脚本')
        self.open.clicked.connect(self.open_or_undo)
        actions.addWidget(self.open)
        actions.addStretch()
        self.stop = QPushButton('停止')
        self.stop.setObjectName('Stop')
        self.stop.clicked.connect(self.stop_work)
        actions.addWidget(self.stop)
        self.primary = QPushButton()
        self.primary.setObjectName('Main')
        self.primary.clicked.connect(self.submit)
        actions.addWidget(self.primary)
        box.addLayout(actions)
        for key, fn in (('Escape', self.hide), ('Ctrl+Return', self.submit), ('Ctrl+Enter', self.submit)):
            QShortcut(QKeySequence(key), self, activated=fn)

    def to_workspace(self):
        a = self.assistant
        if a.job is None and a.candidate is None and self.edit.toPlainText() != a.prompt.toPlainText():
            a.prompt.setPlainText(self.edit.toPlainText())

    def from_workspace(self):
        text = self.assistant.prompt.toPlainText()
        if text != self.edit.toPlainText():
            with QSignalBlocker(self.edit):
                self.edit.setPlainText(text)

    def refresh(self):
        a = self.assistant
        busy, review = a.job is not None, a.candidate is not None
        target = a.title.text().partition('·')[2].strip() or '当前产品'
        self.target.setText(self.target.fontMetrics().elidedText(target, Qt.TextElideMode.ElideMiddle, 282))
        self.target.setToolTip(target)
        self.stop.setVisible(busy)
        self.stop.setEnabled(busy and not a.job.cancel.is_set())
        self.open.setVisible(not review or busy)
        self.open.setText('撤回修改' if a.undo_pair and not busy else '查看脚本')
        self.primary.setVisible(not busy)
        self.import_button.setVisible(not (busy or review))
        self.import_button.setEnabled(not a.page.is_busy())
        self.primary.setText('查看修改  ↗' if review else '交给 Codex')
        self.primary.setToolTip('在工具箱中核对差异后采用' if review else '发送  Ctrl+Enter')
        self.edit.setVisible(not (busy or review))
        self.note.setVisible(not (busy or review))
        if busy:
            line = a.status.text()
        elif review:
            result = a.candidate
            line = result['changes'][0]
            if len(result['changes']) > 1:
                line += f" 等 {len(result['changes'])} 项改动"
            line += f"\n{result['tests']['passed']} 项离线测试通过，等待你确认。"
        elif a.problem:
            line = ' '.join(a.problem.split())
        elif a.display_mode == 'adopted':
            line = '已更新表单，尚未写入 SOL。'
        else:
            line = ''
        self.message.setText(line if len(line) <= 94 else line[:91]+'…')
        self.message.setVisible(bool(line))
        self.message.setToolTip(line)
        self.layout().activate()
        self.adjustSize()
        self.place()

    def place(self):
        self.move(panel_origin(self.pet.geometry(), self.size(), self.pet.screen_area()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # Wrapped text can change the final height one layout pass after show().
        if self.isVisible():
            self.place()

    def open_or_undo(self):
        if self.assistant.undo_pair and not self.assistant.job:
            self.assistant.revert()
            self.refresh()
        else:
            self.view_workspace()

    def view_workspace(self):
        self.hide()
        self.pet.workspace(activate=True)

    def import_review(self):
        path, _ = QFileDialog.getOpenFileName(self, '导入脚本修改单', '', '修改单 (*.json)')
        if path:
            self.pet.workspace(activate=False)
            self.assistant.open_review_file(path)

    def stop_work(self):
        if self.assistant.job and not self.assistant.job.cancel.is_set():
            self.assistant.ask_or_stop()

    def submit(self):
        a = self.assistant
        if a.job:
            return
        if a.candidate is not None:
            self.view_workspace()
            return
        if not 1 <= len(self.edit.toPlainText().strip()) <= 2000:
            self.message.setText('请用 1～2000 字说明要改哪条规则。')
            self.message.show()
            self.edit.setFocus()
            self.adjustSize()
            self.place()
            return
        if a.page.is_busy():
            self.message.setText('请等当前脚本测试或 SOL 操作结束。')
            self.message.show()
            self.adjustSize()
            self.place()
            return
        self.pet.workspace(activate=False)
        a.ask_or_stop()

    def hideEvent(self, event):
        super().hideEvent(event)
        self.pet.update()


class DesktopPet(QWidget):
    """A floating tool window owned by, and always confined to, the toolbox."""
    def __init__(self, host):
        super().__init__(host, FLAGS | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.available = False
        self.offset = None
        host.installEventFilter(self)
        self.host, self.assistant = host, host.script.assistant
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.setWindowTitle('VA Toolkit · 桌面宠物')
        self.setAccessibleName('桌面宠物，单击展开，拖动移动，右键设置')
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.origin = self.press = None
        self.dragging = self.hovered = False
        self.motion = False
        self.art = QPixmap()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update)
        self.panel = PetDialog(self)
        self.assistant.activityChanged.connect(self.changed)
        app = QApplication.instance()
        app.screenRemoved.connect(self.relocate)
        app.screenAdded.connect(self.watch_screen)
        for screen in app.screens():
            self.watch_screen(screen)
        self.born = time.monotonic()

    def watch_screen(self, screen):
        screen.availableGeometryChanged.connect(self.relocate)

    def screen_area(self, point=None):
        return QRect(self.host.mapToGlobal(QPoint()), self.host.size()).adjusted(4, 4, -4, -4)

    def set_available(self, enabled):
        self.available = enabled
        self.follow_host()

    def eventFilter(self, obj, event):
        if obj is self.host and event.type() in (QEvent.Type.Show, QEvent.Type.Hide, QEvent.Type.Move,
                                                QEvent.Type.Resize, QEvent.Type.WindowStateChange):
            self.follow_host()
        return super().eventFilter(obj, event)

    def follow_host(self):
        if not self.available or not self.host.isVisible() or self.host.isMinimized():
            self.hide()
            return
        area = self.screen_area()
        if self.offset is None:
            self.reset_position(save=False)
        self.move(clamped(area.topLeft()+self.offset, self.size(), area))
        self.show()
        self.panel.place()

    def configure(self):
        settings = appearance_settings()
        self.motion = settings.value('ui/motion', True, type=bool)
        height = settings.value('ui/petHeight', SIZES['标准'], type=int)
        if height not in SIZES.values():
            height = SIZES['标准']
        self.height_choice = height
        self.art = portrait(settings.value('ui/portrait', '', type=str))
        self.art_size = self.art.size().scaled(QSize(height, height), Qt.AspectRatioMode.KeepAspectRatio)
        # Area resampling keeps fine lines intact at desktop-pet size. Keep
        # two physical samples per logical pixel for high-DPI monitors.
        self.art = self.art.scaled(self.art_size*2, Qt.AspectRatioMode.KeepAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)
        self.setFixedSize(max(124, self.art_size.width()+16), height+46)
        pos = settings.value('ui/petPosition')
        if not isinstance(pos, QPoint) or not QGuiApplication.screenAt(pos+self.rect().center()):
            self.reset_position(save=False)
        else:
            self.move(clamped(pos, self.size(), self.screen_area(pos+self.rect().center())))
        self.offset = self.pos() - self.screen_area().topLeft()
        self.changed()

    def remember(self, **values):
        try:
            save_preferences(**values)
        except OSError as exc:
            self.host.statusBar().showMessage(str(exc), 5000)

    def reset_position(self, save=True):
        area = self.screen_area()
        self.move(clamped(area.bottomRight()-QPoint(self.width()+23, self.height()+18), self.size(), area))
        self.offset = self.pos() - area.topLeft()
        self.panel.place()
        if save:
            self.remember(petPosition=self.pos())

    def relocate(self, *_):
        if not self.isVisible():
            return
        self.move(clamped(self.pos(), self.size(), self.screen_area()))
        self.panel.place()

    def changed(self):
        if self.panel.isVisible():
            self.panel.refresh()
        if self.motion and self.isVisible():
            speed = 42 if self.assistant.job or self.hovered else 80
            if not self.timer.isActive() or self.timer.interval() != speed:
                self.timer.start(speed)
        else:
            self.timer.stop()
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        self.changed()

    def hideEvent(self, event):
        self.timer.stop()
        self.panel.hide()
        self.press = None
        self.dragging = self.hovered = False
        super().hideEvent(event)

    def shutdown(self):
        self.available = False
        self.host.removeEventFilter(self)
        self.hide()
        self.deleteLater()

    def open_dialog(self):
        if not self.isVisible():
            return
        self.panel.refresh()
        self.panel.show()
        self.panel.raise_()
        self.panel.activateWindow()
        if self.panel.edit.isVisible():
            self.panel.edit.setFocus(Qt.FocusReason.MouseFocusReason)
        self.update()

    def workspace(self, activate):
        host = self.host
        if host.guide.isVisible():
            host.guide.dismiss()
        host.select_page(2)
        # Direct user navigation takes precedence over a pending first-use tour.
        host.guide.pending.stop()
        host.script.tabs.setCurrentIndex(0)
        if activate:
            host.setWindowState(host.windowState() & ~Qt.WindowState.WindowMinimized)
            host.show()
            host.raise_()
            host.activateWindow()
            self.assistant.show_changes()

    def enterEvent(self, event):
        self.hovered = True
        self.changed()

    def leaveEvent(self, event):
        self.hovered = False
        self.changed()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.press = event.globalPosition().toPoint()
            self.origin = self.pos()
            self.dragging = False
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.press is None or not event.buttons() & Qt.MouseButton.LeftButton:
            return
        mouse = event.globalPosition().toPoint()
        delta = mouse-self.press
        if not self.dragging and delta.manhattanLength() < QApplication.startDragDistance():
            return
        self.dragging = True
        self.setCursor(Qt.CursorShape.ClosedHandCursor)
        self.move(clamped(self.origin+delta, self.size(), self.screen_area(mouse)))
        self.offset = self.pos() - self.screen_area().topLeft()
        if self.panel.isVisible():
            self.panel.place()
        self.update()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or self.press is None:
            return
        self.press = None
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        if self.dragging:
            self.remember(petPosition=self.pos())
        elif self.panel.isVisible():
            self.panel.hide()
        else:
            self.open_dialog()
        self.dragging = False
        self.update()

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        talk = menu.addAction('收起对话' if self.panel.isVisible() else '展开对话')
        view = menu.addAction('查看脚本修改' if self.assistant.candidate else '查看脚本')
        install = menu.addAction('安装 Codex 技能')
        sizes = menu.addMenu('宠物大小')
        actions = {}
        for title, height in SIZES.items():
            item = sizes.addAction(title)
            item.setCheckable(True)
            item.setChecked(height == self.height_choice)
            actions[item] = height
        reset = menu.addAction('移回右下角')
        menu.addSeparator()
        hide = menu.addAction('隐藏桌面宠物')
        choice = menu.exec(event.globalPos())
        if choice == talk:
            self.panel.hide() if self.panel.isVisible() else self.open_dialog()
        elif choice == view:
            self.panel.view_workspace()
        elif choice == install:
            from assistant_skill import install_skill
            try:
                install_skill()
                self.host.statusBar().showMessage('已安装 va-toolkit，可在新 Codex 会话中使用。', 7000)
            except (OSError, ValueError) as exc:
                self.host.statusBar().showMessage(str(exc), 7000)
        elif choice in actions:
            self.remember(petHeight=actions[choice])
            self.configure()
        elif choice == reset:
            self.reset_position()
        elif choice == hide:
            self.remember(petEnabled=False)
            self.set_available(False)
        menu.deleteLater()

    def badge(self):
        a = self.assistant
        if a.job is not None:
            if a.job.cancel.is_set():
                return '正在停止', '#565470'
            return ('读取规则','思考中','核对规则','生成代码','离线测试','整理结果')[min(a.phase_index,5)], '#6649b1'
        if a.candidate is not None:
            return '查看修改', '#247964'
        if a.problem:
            return '查看提示', '#a54c29'
        if self.hovered and not self.panel.isVisible():
            return '找我改脚本', '#433761'
        return '', ''

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        t = time.monotonic()-self.born if self.motion else 0
        busy = self.assistant.job is not None
        cx, base = self.width()/2, self.height()-9
        bounce = math.sin(t*(4.4 if busy else 2.2)) * (3 if busy else 2)
        lift = 5 + bounce + (3 if self.hovered and self.motion else 0)
        shadow = QRadialGradient(0, 0, 1)
        shadow.setColorAt(0, QColor(52, 36, 95, 90))
        shadow.setColorAt(1, QColor(65, 49, 103, 0))
        p.save()
        p.translate(cx, base)
        p.scale(cx*.69-lift, 7)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(shadow)
        p.drawEllipse(QRectF(-1, -1, 2, 2))
        p.restore()
        p.save()
        p.translate(cx, base-lift)
        if self.dragging and self.motion:
            p.rotate(3)
        w, h = self.art_size.width(), self.art_size.height()
        shape = QRectF(-w/2, -h, w, h)
        if not self.art.hasAlphaChannel():
            path = QPainterPath()
            path.addRoundedRect(shape, 22, 22)
            p.setClipPath(path)
        p.drawPixmap(shape, self.art, QRectF(self.art.rect()))
        p.restore()
        label, color = self.badge()
        if label:
            font = QFont('Microsoft YaHei UI')
            font.setPixelSize(12)
            font.setWeight(QFont.Weight.DemiBold)
            p.setFont(font)
            width = p.fontMetrics().horizontalAdvance(label)+36
            x = cx-width/2
            p.setBrush(QColor(color))
            p.setPen(QPen(QColor(255,255,255,210), 1))
            p.drawRoundedRect(QRectF(x, 1, width, 24), 12, 12)
            p.setPen(QPen(Qt.GlobalColor.white, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            if busy:
                p.drawArc(QRectF(x+10, 8, 10, 10), int(-t*220*16), 248*16)
            elif self.assistant.candidate is not None:
                p.drawLine(QPoint(int(x)+10,13), QPoint(int(x)+14,16))
                p.drawLine(QPoint(int(x)+14,16), QPoint(int(x)+20,10))
            else:
                p.drawText(QRectF(x+6, 0, 18, 25), Qt.AlignmentFlag.AlignCenter,
                           '!' if self.assistant.problem else '✦')
            p.drawText(QRectF(x+24, 0, width-33, 25), Qt.AlignmentFlag.AlignCenter, label)
        p.end()
