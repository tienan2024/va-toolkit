"""Per-user appearance preferences for the desktop toolbox."""
import os
from pathlib import Path
from resource_paths import RESOURCE_ROOT

from PySide6.QtCore import QSettings, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton,
                               QButtonGroup, QFrame, QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from engine import VERSION, PRODUCT_NAME
from guide_steps import TOURS
from theme import DEFAULT_THEME, THEME_NAMES


def appearance_settings():
    directory = Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'VTStudioToolbox'
    return QSettings(str(directory / 'appearance.ini'), QSettings.Format.IniFormat)


def saved_theme():
    value = appearance_settings().value('ui/theme', DEFAULT_THEME)
    return value if value in THEME_NAMES else DEFAULT_THEME


def save_preferences(**values):
    settings = appearance_settings()
    for key, value in values.items():
        settings.setValue('ui/' + key, value)
    settings.sync()
    if settings.status() != QSettings.Status.NoError:
        raise OSError(f'无法保存界面设置，请检查目录写入权限。\n{settings.fileName()}')


def guide_portrait(path, size):
    pixmap = QPixmap(path) if path else QPixmap()
    if pixmap.isNull():
        pixmap = QPixmap(str(RESOURCE_ROOT / 'assets' / 'guide.png'))
    # Keep the original full-length artwork on disk and frame the upper body in the dialog.
    if pixmap.height() > pixmap.width():
        pixmap = pixmap.copy(0, 0, pixmap.width(), pixmap.width())
    return pixmap.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)


def theme_preview(key):
    """Tiny toolbox window rendered at double resolution for high-DPI displays."""
    classic = key == 'classic'
    bar, accent, surface = ('#172332', '#b5531c', '#f0f3f7') if classic else ('#ffffff', '#5842b6', '#eeebfc')
    image = QPixmap(264, 128)
    image.setDevicePixelRatio(2)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)

    def rect(x, y, w, h, color, radius=2):
        painter.setBrush(QColor(color))
        painter.drawRoundedRect(x, y, w, h, radius, radius)

    rect(0, 0, 132, 64, '#d6dfe9', 5)
    rect(1, 1, 130, 62, surface, 4)
    rect(1, 1, 130, 14, bar, 4)
    rect(5, 4, 8, 8, accent)
    for i in range(4):
        rect(18 + i*23, 6, 18, 4, '#c1cfde' if classic else '#b1a8d6')
    rect(5, 19, 36, 40, '#ffffff')
    for i in range(4):
        rect(9, 23+i*9, 28, 5, accent if i == 0 else '#dce4ee')
    rect(45, 19, 82, 28, '#334356' if classic else '#3c3955')
    rect(70, 23, 32, 20, '#ffb87f' if classic else '#92e9d0')
    rect(98, 50, 29, 9, accent)
    painter.end()
    return QIcon(image)


class Switch(QCheckBox):
    def __init__(self, label, checked, accent):
        super().__init__()
        self.setAccessibleName(label)
        self.setToolTip(label)
        self.setFixedSize(42, 24)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.accent = accent
        self.setChecked(checked)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(self.accent if self.isChecked() else '#9ba9ba'))
        painter.drawRoundedRect(2, 2, 38, 20, 10, 10)
        painter.setBrush(Qt.GlobalColor.white)
        painter.drawEllipse(22 if self.isChecked() else 4, 4, 16, 16)
        if self.hasFocus():
            painter.setPen(QColor(self.accent))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(0, 0, 41, 23, 11, 11)


class UpdateSpinner(QWidget):
    def __init__(self, accent):
        super().__init__()
        self.setFixedSize(20, 20)
        self.accent = accent
        self.angle = 0
        self.timer = QTimer(self, interval=32)
        self.timer.timeout.connect(self.advance)

    def advance(self):
        self.angle = (self.angle + 12) % 360
        self.update()

    def set_busy(self, busy):
        self.setVisible(busy)
        if busy:
            self.timer.start()
        else:
            self.timer.stop()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor('#dce4ee'), 2))
        painter.drawEllipse(3, 3, 14, 14)
        pen = QPen(QColor(self.accent), 2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawArc(3, 3, 14, 14, -self.angle*16, 105*16)


class AppearanceDialog(QDialog):
    def __init__(self, current, parent):
        super().__init__(parent)
        self.setWindowTitle('系统设置')
        self.updates = parent.updates
        self.accent, soft = ('#ac4812', '#fff5ec') if current == 'classic' else ('#5842b6', '#f2efff')
        self.setMinimumWidth(744)
        self.setStyleSheet("""
            QDialog { background: #f3f5f8; }
            QFrame#Section { background: white; border: 1px solid #dce3eb; border-radius: 14px; }
            QLabel#SectionTitle { font-size: 16px; font-weight: 700; color: #1b2d42; }
            QLabel#Version { font-size: 14px; font-weight: 600; }
            QPushButton { border-radius: 8px; padding: 6px 12px; }
            QToolButton#Theme { padding: 10px; border-radius: 10px; background: white; border: 2px solid #e2e8ef; font-weight: 600; }
            QToolButton#Theme:hover { border-color: #afbdcc; }
            QToolButton#Theme:checked { background: SOFT; border-color: ACCENT; color: ACCENT; }
            QPushButton#Link { background: transparent; border: none; padding: 2px 3px; color: ACCENT; }
            QPushButton#Link:hover, QPushButton#Link:focus { background: SOFT; }
            QPushButton#Link:disabled { color: #93a1b3; }
        """.replace('ACCENT', self.accent).replace('SOFT', soft))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 16)
        layout.setSpacing(14)
        main = QHBoxLayout()
        main.setSpacing(14)
        layout.addLayout(main)
        left = QVBoxLayout()
        left.setSpacing(14)
        main.addLayout(left, 5)

        colors = self.section(left)
        colors.addWidget(self.label('界面配色', 'SectionTitle'))
        previews = QHBoxLayout()
        previews.setSpacing(12)
        colors.addLayout(previews)
        self.choices = {}
        self.themes = QButtonGroup(self)
        for key, name in THEME_NAMES.items():
            choice = QToolButton()
            choice.setObjectName('Theme')
            choice.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            choice.setText(name)
            choice.setIcon(theme_preview(key))
            choice.setIconSize(QSize(132, 64))
            choice.setCheckable(True)
            choice.setChecked(key == current)
            choice.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            self.themes.addButton(choice)
            self.choices[key] = choice
            previews.addWidget(choice)

        toolbar = self.section(left)
        heading = QHBoxLayout()
        heading.addWidget(self.label('顶部功能栏', 'SectionTitle'))
        heading.addStretch()
        self.reset = QPushButton('恢复默认顺序')
        self.reset.setObjectName('Link')
        self.reset.setCheckable(True)
        self.reset.toggled.connect(lambda on: self.reset.setText('撤销恢复' if on else '恢复默认顺序'))
        heading.addWidget(self.reset)
        toolbar.addLayout(heading)
        self.sorting = self.switch_row(toolbar, '长按拖动排序', parent.tools.sorting)
        self.sorting.setToolTip('按住工具约半秒后左右拖动，松开保存，Esc 取消。')
        self.motion = self.switch_row(toolbar, '拖动、引导与宠物动画', parent.tools.motion)

        guide = self.section(main, 4)
        header = QHBoxLayout()
        header.addWidget(self.label('引导与宠物', 'SectionTitle'))
        header.addStretch()
        restore = QPushButton('使用默认形象')
        restore.setObjectName('Link')
        restore.clicked.connect(lambda: self.set_portrait(''))
        header.addWidget(restore)
        guide.addLayout(header)
        self.portrait = QLabel()
        self.portrait.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.set_portrait(appearance_settings().value('ui/portrait', '', type=str))
        guide.addWidget(self.portrait, 1)
        change = QPushButton('更换形象')
        change.setToolTip('同时更换新手引导和桌面宠物的形象。透明 PNG 效果最佳。')
        change.setObjectName('Link')
        change.clicked.connect(self.choose_portrait)
        guide.addWidget(change, 0, Qt.AlignmentFlag.AlignHCenter)
        self.pet_enabled = self.switch_row(guide, '显示桌面宠物',
                                          appearance_settings().value('ui/petEnabled', True, type=bool))
        self.pet_enabled.setToolTip('宠物只能在工具箱内移动，最小化时一起隐藏。')
        replay_row = QHBoxLayout()
        self.guide_page = QComboBox()
        page_ids = {key: index for index, (key, _, _) in enumerate(TOURS)}
        for key in parent.tools.order:
            self.guide_page.addItem(parent.tools.buttons[key].text(), page_ids[key])
        self.guide_page.setCurrentIndex(self.guide_page.findData(parent.pages.currentIndex()))
        replay_row.addWidget(self.guide_page, 1)
        replay = QPushButton('重新引导')
        replay.clicked.connect(self.replay_guide)
        replay_row.addWidget(replay)
        guide.addLayout(replay_row)

        updates = self.section(layout)
        updates.setSpacing(8)
        row = QHBoxLayout()
        updates.addLayout(row)
        row.addWidget(self.label(f'{PRODUCT_NAME}   {VERSION}', 'Version'))
        row.addSpacing(8)
        self.spinner = UpdateSpinner(self.accent)
        row.addWidget(self.spinner)
        self.status = self.label('', 'Subtle')
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        row.addWidget(self.status, 1)
        self.check_button = QPushButton('检查更新')
        self.check_button.clicked.connect(lambda: self.updates.check(manual=True))
        row.addWidget(self.check_button)
        self.install_button = QPushButton('下载并安装')
        self.install_button.setObjectName('Primary')
        self.install_button.clicked.connect(self.updates.install)
        row.addWidget(self.install_button)
        self.restart_button = QPushButton('立即重启')
        self.restart_button.setObjectName('Primary')
        self.restart_button.clicked.connect(lambda: self.done(3))
        row.addWidget(self.restart_button)
        from update_ui import DownloadMeter
        self.download_meter = DownloadMeter(self.updates, self)
        updates.addWidget(self.download_meter)
        self.updates.changed.connect(self.refresh_update)
        self.refresh_update()

        from model_library_ui import LibraryPanel
        divider = QFrame()
        divider.setFixedHeight(1)
        divider.setStyleSheet('background: #e4e9f0; border: none;')
        updates.addWidget(divider)
        self.library_panel = LibraryPanel(parent.model_updates, self)
        updates.addWidget(self.library_panel)
        import glue_library
        ai_row = QHBoxLayout()
        title = QLabel('AI 缺陷生成')
        title.setObjectName('Version')
        ai_row.addWidget(title)
        ai_state = QLabel()
        ai_state.setObjectName('Subtle')
        ai_row.addWidget(ai_state, 1)
        ai_button = QPushButton('管理 AI 模块')
        ai_row.addWidget(ai_button)
        def refresh_ai():
            installed = glue_library.active_module()
            ai_state.setText('GPU · '+(installed.name if installed else '')+' 已安装' if installed
                             else '可选 · 训练、推理和初版权重')
        def manage_ai():
            parent.defect.ai.manage(parent=self)
            refresh_ai()
        ai_button.clicked.connect(manage_ai)
        refresh_ai()
        updates.addLayout(ai_row)

        actions = QHBoxLayout()
        intro = QPushButton('项目介绍 ↗')
        intro.setObjectName('Link')
        intro.clicked.connect(self.updates.open_intro)
        actions.addWidget(intro)
        actions.addStretch()
        cancel = QPushButton('取消')
        cancel.clicked.connect(self.reject)
        apply = QPushButton('应用')
        apply.setObjectName('Primary')
        apply.setDefault(True)
        apply.clicked.connect(self.accept)
        for button in (cancel, apply):
            button.setMinimumWidth(96)
            actions.addWidget(button)
        layout.addLayout(actions)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)

    @staticmethod
    def section(parent, stretch=0):
        frame = QFrame()
        frame.setObjectName('Section')
        parent.addWidget(frame, stretch)
        box = QVBoxLayout(frame)
        box.setContentsMargins(18, 14, 18, 14)
        box.setSpacing(12)
        return box

    @staticmethod
    def label(text, name):
        label = QLabel(text)
        label.setObjectName(name)
        return label

    def switch_row(self, layout, text, checked):
        row = QHBoxLayout()
        switch = Switch(text, checked, self.accent)
        row.addWidget(QLabel(text))
        row.addStretch()
        row.addWidget(switch)
        layout.addLayout(row)
        return switch

    def refresh_update(self):
        update = self.updates
        self.spinner.set_busy(update.busy and update.phase != 'downloading')
        self.check_button.setVisible(update.download is None and not update.can_restart())
        self.check_button.setEnabled(not update.busy and update.phase != 'installed')
        self.install_button.setVisible(update.can_install())
        self.restart_button.setVisible(update.can_restart())
        self.status.setToolTip(update.message)
        self.status.setText(update.message.split(' · ')[0] + '，请重试' if update.phase == 'failed' else update.message)
        self.status.setStyleSheet('color: #ae4116;' if update.phase == 'failed' else '')

    def selected_theme(self):
        return next(key for key, button in self.choices.items() if button.isChecked())

    def replay_guide(self):
        self.done(2)

    def choose_portrait(self):
        path, _ = QFileDialog.getOpenFileName(self, '选择引导形象', '', '图片 (*.png *.jpg *.jpeg *.bmp *.webp)')
        if path:
            if QPixmap(path).isNull():
                QMessageBox.warning(self, '引导形象', '无法读取这张图片，请选择其他文件。')
                return
            self.set_portrait(path)

    def set_portrait(self, path):
        self.portrait_path = path
        self.portrait.setPixmap(guide_portrait(path, 160))
