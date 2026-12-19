"""Startup actions, non-blocking update checks and upgrade confirmation."""
from collections import deque
from math import ceil
import os
from pathlib import Path
from queue import Empty, SimpleQueue
import sys
from threading import Thread
from time import monotonic

from PySide6.QtCore import QObject, QTimer, QUrl, Signal, Qt, QVariantAnimation
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMessageBox, QProgressBar, QWidget
from diagnostic_log import event
from engine import VERSION
from first_launch import INTRO_URL, open_on_first_launch
from update_service import check_release, install_release, preferred_executable, start_executable


def format_bytes(value):
    if value >= 1_000_000:
        return f'{value / 1_000_000:.2f} MB'
    if value >= 1000:
        return f'{value / 1000:.1f} KB'
    return f'{int(value)} B'


class DownloadStats:
    """Two seconds of byte counters. Idle time counts, including network stalls."""
    def __init__(self, total):
        self.total = total
        self.received = 0
        self.samples = deque([(monotonic(), 0)])
        self.speed = 0.

    def observe(self, received, now):
        self.received = received
        self.samples.append((now, received))
        while len(self.samples) > 1 and self.samples[1][0] <= now - 2:
            self.samples.popleft()
        start, previous = self.samples[0]
        self.speed = (received - previous) / (now - start) if now - start >= .15 else 0.

    def remaining(self):
        if self.speed <= 0:
            return '剩余 --:--'
        seconds = ceil((self.total - self.received) / self.speed)
        minutes, seconds = divmod(seconds, 60)
        if minutes >= 60:
            return f'剩余 {minutes // 60} 时 {minutes % 60} 分'
        return f'剩余 {minutes:02}:{seconds:02}'


class DownloadMeter(QWidget):
    """Shared inline transfer strip for settings and the main window status bar."""
    def __init__(self, controller, parent):
        super().__init__(parent)
        self.controller = controller
        self.setStyleSheet('DownloadMeter { background: transparent; }')
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 2, 0, 2)
        row.setSpacing(12)
        self.bar = QProgressBar()
        self.bar.setRange(0, 10000)
        self.bar.setValue(0)
        self.bar.setAccessibleName('更新包下载进度')
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(8)
        self.bar.setMinimumWidth(110)
        row.addWidget(self.bar, 1)
        self.percent, self.amount, self.rate, self.eta = (QLabel() for _ in range(4))
        for label, width in ((self.percent, 46), (self.amount, 156), (self.rate, 94), (self.eta, 94)):
            label.setObjectName('Subtle')
            label.setMinimumWidth(width)
            label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            row.addWidget(label)
        self.percent.setStyleSheet('font-weight: 700;')
        self.slide = QVariantAnimation(self, duration=125)
        self.slide.valueChanged.connect(self.bar.setValue)
        controller.changed.connect(self.refresh)
        self.refresh()

    def refresh(self):
        controller = self.controller
        stats = controller.download
        self.setVisible(stats is not None)
        if stats is None:
            self.slide.stop()
            self.bar.setValue(0)
            return
        value = 10000 * stats.received // stats.total
        self.slide.stop()
        if (self.isVisible() and getattr(getattr(controller.window, 'tools', None), 'motion', True)
                and self.bar.value() < value < 10000):
            self.slide.setStartValue(self.bar.value())
            self.slide.setEndValue(value)
            self.slide.start()
        else:
            self.bar.setValue(value)
        self.percent.setText(f'{value // 100}%')
        self.amount.setText(f'{format_bytes(stats.received)} / {format_bytes(stats.total)}')
        self.amount.setToolTip(f'{stats.received:,} / {stats.total:,} 字节')
        transferring = controller.phase == 'downloading' and value < 10000
        self.rate.setVisible(transferring)
        self.eta.setVisible(transferring)
        if transferring:
            self.rate.setText(format_bytes(stats.speed) + '/s')
            self.eta.setText(stats.remaining())


class UpdateController(QObject):
    changed = Signal()

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.queue = SimpleQueue()
        self.timer = QTimer(self, interval=150)
        self.timer.timeout.connect(self._drain)
        self.busy = False
        self.settings_open = False
        self.manual = False
        self.phase = 'idle'
        self.message = ''
        self.release = None
        self.installed_executable = None
        self.restart_requested = False
        self.download = None
        self.meter = None

    def _status(self, phase, message):
        # Keep the current state on the controller even if settings is reopened.
        self.phase, self.message = phase, message
        self.changed.emit()

    def open_intro(self):
        if QDesktopServices.openUrl(QUrl(INTRO_URL)):
            return True
        self.window.statusBar().showMessage('无法打开项目介绍，请检查默认浏览器。', 5000)
        return False

    def startup(self):
        self.check()
        if getattr(sys, 'frozen', False):
            user_dir = Path(os.environ.get('LOCALAPPDATA') or Path.home())
            state_dir = user_dir / 'VTStudioToolbox' / 'first-launch'
            try:
                open_on_first_launch(sys.executable, VERSION, state_dir, self.open_intro)
            except (OSError, RuntimeError) as exc:
                event('updates', 'intro_failed', detail=str(exc))

    def _run(self, worker, success, title):
        self.busy = True

        def run():
            try:
                self.queue.put((success, worker()))
            except Exception as exc:
                self.queue.put(('error', (title, str(exc))))

        self.timer.start()
        Thread(target=run, daemon=True).start()

    def check(self, manual=False):
        if self.busy or self.phase == 'installed':
            return
        self.manual = manual
        self.release = None
        self._run(lambda: check_release(VERSION), 'release', '检查更新')
        self._status('checking', '正在检查更新…')

    def _drain(self):
        while True:
            try:
                kind, value = self.queue.get_nowait()
            except Empty:
                if self.phase == 'downloading' and self.download is not None:
                    # Tick while blocked on the network so the displayed speed falls to zero.
                    self.download.observe(self.download.received, monotonic())
                    self.changed.emit()
                return
            if kind == 'bytes':
                self.download.observe(*value)
                continue
            if kind == 'progress':
                self._status('installing', value)
                self.window.statusBar().showMessage(value)
                continue
            self.busy = False
            self.timer.stop()
            self.download = None
            if kind == 'error':
                title, detail = value
                event('updates', 'failed', title=title, detail=detail)
                self.window.statusBar().showMessage(f'{title}失败', 5000)
                self._status('failed', f'{title}失败 · {detail}')
                if not self.settings_open and title == '安装更新':
                    QMessageBox.warning(self.window, title, detail)
            elif kind == 'release':
                self.window.statusBar().clearMessage()
                if value:
                    self.release = value
                    message = f'发现新版 {value.version}'
                    if getattr(sys, 'frozen', False):
                        message += ' · ' + format_bytes(value.size)
                    else:
                        message += ' · 源码模式仅支持检查'
                    self._status('available', message)
                    if not self.settings_open and not self.manual:
                        self._offer(value)
                else:
                    self._status('current', '已是最新版本')
            elif kind == 'installed':
                self.installed_executable = Path(value)
                self._status('installed', '新版已安装，可立即重启或稍后打开')
                self.window.statusBar().showMessage('新版已安装，可在系统设置中立即重启。', 8000)
                if not self.settings_open:
                    self.offer_restart()

    def offer_restart(self):
        prompt = QMessageBox(self.window)
        prompt.setWindowTitle('新版已安装')
        prompt.setText(f'VA Toolkit {self.release.version} 已安装。')
        prompt.setInformativeText('立即重启会正常关闭当前窗口，再使用新版。也可以稍后自行重开。')
        now = prompt.addButton('立即重启', QMessageBox.ButtonRole.AcceptRole)
        later = prompt.addButton('稍后', QMessageBox.ButtonRole.RejectRole)
        prompt.setDefaultButton(later)
        prompt.setEscapeButton(later)

        def chosen(_):
            launch = prompt.clickedButton() is now
            prompt.deleteLater()
            if launch:
                QTimer.singleShot(0, self.restart)

        prompt.finished.connect(chosen)
        prompt.open()

    def can_restart(self):
        return self.phase == 'installed' and self.installed_executable is not None and not self.busy

    def restart(self):
        if not self.can_restart() or self.restart_requested:
            return
        self.restart_requested = True
        try:
            self.window.close()  # Honor the same busy and unsaved-work guards as ordinary exit.
        finally:
            self.restart_requested = False

    def launch_after_close_checks(self):
        if not self.restart_requested:
            return True
        try:
            target = preferred_executable(VERSION)
            if target is None or target != self.installed_executable:
                raise OSError('找不到刚安装的新版，或更新目录已变更。')
            start_executable(target)
        except OSError as exc:
            event('updates', 'restart_failed', detail=str(exc))
            self._status('installed', '未能启动新版，当前窗口已保留')
            QMessageBox.warning(self.window, '无法重启', f'{exc}\n当前版本仍可使用。')
            return False
        return True

    def _offer(self, release):
        prompt = QMessageBox(self.window)
        prompt.setWindowTitle('发现新版')
        prompt.setText(f'当前 {VERSION}，新版 {release.version}。')
        frozen = bool(getattr(sys, 'frozen', False))
        install = None
        if frozen:
            prompt.setInformativeText(f'更新包 {format_bytes(release.size)}。下载并校验后，重新打开工具箱生效。')
            install = prompt.addButton('下载并安装', QMessageBox.ButtonRole.AcceptRole)
        else:
            prompt.setInformativeText('源码运行模式可检查版本。在线安装适用于 Windows 便携版。')
        later = prompt.addButton('稍后', QMessageBox.ButtonRole.RejectRole)
        prompt.setDefaultButton(later)
        prompt.finished.connect(lambda _: self._chosen(prompt, install, release))
        prompt.open()

    def _chosen(self, prompt, install, release):
        if install is not None and prompt.clickedButton() is install and release is self.release:
            self.install()
        prompt.deleteLater()

    def can_install(self):
        return (self.phase == 'available' and self.release is not None
                and bool(getattr(sys, 'frozen', False)))

    def install(self):
        if self.busy or not self.can_install():
            return
        release = self.release
        current_dir = Path(sys.executable).resolve().parent

        def progress(text):
            self.queue.put(('progress', text))

        def received(count, timestamp):
            self.queue.put(('bytes', (count, timestamp)))

        if self.meter is None:
            self.meter = DownloadMeter(self, self.window.statusBar())
            self.meter.setMaximumWidth(720)
            self.window.statusBar().addPermanentWidget(self.meter)
        self.download = DownloadStats(release.size)
        self._run(lambda: install_release(release, current_dir, progress, on_download=received),
                  'installed', '安装更新')
        message = f'正在下载 {release.version}'
        self.window.statusBar().showMessage(message)
        self._status('downloading', message)
