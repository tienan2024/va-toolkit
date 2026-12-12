"""Per-user appearance preferences for the desktop toolbox."""
import os
from pathlib import Path

from PySide6.QtCore import QSettings, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QPushButton,
                               QRadioButton, QVBoxLayout)

from theme import DEFAULT_THEME, THEME_NAMES


def appearance_settings():
    directory = Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'VTStudioToolbox'
    return QSettings(str(directory / 'appearance.ini'), QSettings.Format.IniFormat)


def saved_theme():
    value = appearance_settings().value('ui/theme', DEFAULT_THEME)
    return value if value in THEME_NAMES else DEFAULT_THEME


def save_theme(key):
    settings = appearance_settings()
    settings.setValue('ui/theme', key)
    settings.sync()
    if settings.status() != QSettings.Status.NoError:
        raise OSError(f'无法保存界面设置，请检查目录写入权限。\n{settings.fileName()}')


def swatch(colors):
    pixmap = QPixmap(72, 22)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    for i, color in enumerate(colors):
        painter.setBrush(QColor(color))
        painter.drawRoundedRect(i * 24, 1, 21, 20, 4, 4)
    painter.end()
    return QIcon(pixmap)


class AppearanceDialog(QDialog):
    def __init__(self, current, parent):
        super().__init__(parent)
        self.setWindowTitle('系统设置')
        self.setMinimumWidth(360)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 18)
        layout.setSpacing(10)
        title = QLabel('界面配色')
        title.setObjectName('Title')
        layout.addWidget(title)
        self.choices = {}
        palettes = {'classic': ('#172332', '#b5531c', '#c1cfde'),
                    'optics': ('#242637', '#5842b6', '#92e9d0')}
        for key, name in THEME_NAMES.items():
            radio = QRadioButton(name)
            radio.setIcon(swatch(palettes[key]))
            radio.setIconSize(QSize(72, 22))
            radio.setMinimumHeight(40)
            radio.setChecked(key == current)
            layout.addWidget(radio)
            self.choices[key] = radio
        actions = QHBoxLayout()
        update = QPushButton('检查更新')
        update.clicked.connect(self.reject)
        update.clicked.connect(lambda: parent.updates.check(manual=True))
        actions.addWidget(update)
        actions.addStretch()
        cancel = QPushButton('取消')
        cancel.clicked.connect(self.reject)
        actions.addWidget(cancel)
        apply = QPushButton('应用')
        apply.setObjectName('Primary')
        apply.setDefault(True)
        apply.clicked.connect(self.accept)
        actions.addWidget(apply)
        layout.addSpacing(6)
        layout.addLayout(actions)

    def selected_theme(self):
        return next(key for key, button in self.choices.items() if button.isChecked())
