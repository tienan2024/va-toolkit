"""System settings and background transfers for the optional SolidWorks model library."""
from hashlib import sha256
from queue import Empty, SimpleQueue
from threading import Event, Thread
from time import monotonic
from urllib.error import URLError

from PySide6.QtCore import QObject, QTimer, Qt, Signal
from PySide6.QtWidgets import (QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMessageBox,
                               QPushButton, QSizePolicy, QVBoxLayout, QWidget)

import model_library as library
from engine import VERSION
from station_cad import active_source
from update_service import UpdateError, version_tuple
from update_ui import DownloadMeter, DownloadStats, format_bytes


class LibraryController(QObject):
    """Owned by the toolbox so closing and reopening settings never interrupts a transfer."""
    changed = Signal()

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.queue = SimpleQueue()
        self.timer = QTimer(self, interval=150)
        self.timer.timeout.connect(self._drain)
        self.cancelled = Event()
        self.phase = 'idle'
        self.release = self.download = None
        self.checked_at = 0
        self.message = '文件损坏，请修复' if active_source().damaged else ''

    @property
    def transferring(self):
        return self.phase in ('downloading', 'verifying', 'cancelling')

    def local_label(self):
        source = active_source()
        if source.damaged:
            return '需要修复'
        installed = self.window.station.model_library
        if installed is None or 'cv1.camera' not in installed.models:
            return '未安装'
        return f'{source.version or "内置"} · {len(dict(installed.palette_models()))} 个模型'

    def _status(self, phase, message):
        self.phase, self.message = phase, message
        self.changed.emit()

    def _run(self, worker, result):
        def run():
            try:
                self.queue.put((result, worker()))
            except InterruptedError:
                self.queue.put(('cancelled', None))
            except UpdateError as exc:
                self.queue.put(('failed', str(exc)))
            except (URLError, TimeoutError, ConnectionError):
                self.queue.put(('failed', '连接模型库失败，请检查网络后重试。'))
            except OSError as exc:
                self.queue.put(('failed', f'模型文件读写失败 · {exc}'))
            except Exception as exc:
                self.queue.put(('failed', f'模型库校验失败 · {exc}'))

        self.timer.start()
        Thread(target=run, daemon=True).start()

    def check(self, automatic=False):
        if self.transferring or self.phase in ('checking', 'pending'):
            return
        if automatic and self.checked_at and monotonic() - self.checked_at < 300:
            return
        self.release = None
        self.checked_at = 0
        source = active_source()

        def compare():
            release = library.latest()
            matches = all(library.file_matches(source.folder / f, release.files[f]) for f in library.FILES)
            return release, matches

        self._status('checking', '正在检查模型库…')
        self._run(compare, 'checked')

    def _checked(self, release, matches):
        self.checked_at = monotonic()
        source = active_source()
        if version_tuple(VERSION) < version_tuple(release.minimum):
            self._status('incompatible', f'请先升级工具箱至 {release.minimum}')
        elif source.version and version_tuple(source.version) > version_tuple(release.version):
            self._status('current', '本地版本较新')
        elif matches and not source.damaged:
            self._status('current', f'已是最新 · {release.version}' if not source.version else '已是最新')
        else:
            self.release = release
            self._status('available', f'{release.version} · {format_bytes(release.size)}')

    def start(self, parent):
        if self.phase != 'available':
            return
        root = library.storage()
        key = library.saved_code(root)
        if sha256(key).hexdigest() != self.release.key_id:
            code, ok = QInputDialog.getText(
                parent, '下载工位模型库', '请输入共享下载码，验证后由当前 Windows 用户记住。',
                QLineEdit.EchoMode.Password)
            if not ok:
                return
            try:
                key = library.decode_code(code, self.release)
            except UpdateError as exc:
                QMessageBox.warning(parent, '工位模型库', str(exc))
                return
        self.start_install(key)

    def start_install(self, key):
        if self.phase != 'available':
            return
        release = self.release
        root = library.storage()
        self.cancelled.clear()

        def install():
            source = library.install(release, key, VERSION, root,
                                     lambda n, t: self.queue.put(('bytes', (n, t))),
                                     lambda: self.queue.put(('verifying', None)), self.cancelled.is_set)
            try:
                library.remember_code(root, key)
                return source, True
            except Exception:
                return source, False

        self.download = DownloadStats(release.size)
        self._status('downloading', f'正在下载 {release.version}')
        self._run(install, 'installed')

    def cancel(self):
        if self.phase == 'downloading':
            self.cancelled.set()
            self._status('cancelling', '正在取消…')

    def _installed(self, source, remembered):
        self.release = None
        try:
            activated = self.window.station.activate_library(source)
        except Exception as exc:
            from diagnostic_log import event
            event('station', 'model_activation_deferred', detail=str(exc))
            activated = False
        if activated:
            message = '已安装，可在工位示意图使用' if remembered else '已安装，下次更新需再输入下载码'
            self._status('current', message)
        else:
            self._status('pending', f'{source.version} 已安装，重开工具箱生效')
        self.window.statusBar().showMessage('工位模型库 · ' + self.message, 8000)

    def _drain(self):
        while True:
            try:
                kind, value = self.queue.get_nowait()
            except Empty:
                if self.phase == 'downloading':
                    self.download.observe(self.download.received, monotonic())
                    self.changed.emit()
                return
            if kind == 'bytes':
                self.download.observe(*value)
                continue
            if kind == 'verifying':
                self._status('verifying', '正在校验模型与装配依赖…')
                continue
            self.timer.stop()
            self.download = None
            if kind == 'checked':
                self._checked(*value)
            elif kind == 'installed':
                self._installed(*value)
            elif kind == 'cancelled':
                self._status('available', '已取消下载')
            else:
                self._status('failed', value)
                self.window.statusBar().showMessage(value, 8000)
            return


class LibraryPanel(QWidget):
    def __init__(self, controller, parent):
        super().__init__(parent)
        self.controller = controller
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        layout.addLayout(row)
        title = QLabel('工位模型库')
        title.setObjectName('Version')
        title.setToolTip('CV1 装配、相机组件、光杆、光源、原生零件和 A4 图框')
        row.addWidget(title)
        row.addSpacing(8)
        self.local = QLabel()
        row.addWidget(self.local)
        row.addSpacing(8)
        self.status = QLabel()
        self.status.setObjectName('Subtle')
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        row.addWidget(self.status, 1)
        self.check = QPushButton('检查模型更新')
        self.check.clicked.connect(lambda: controller.check())
        row.addWidget(self.check)
        self.action = QPushButton('下载模型库')
        self.action.setMinimumWidth(112)
        self.action.setObjectName('Primary')
        self.action.clicked.connect(lambda: controller.start(self))
        row.addWidget(self.action)
        self.cancel = QPushButton('取消下载')
        self.cancel.clicked.connect(controller.cancel)
        row.addWidget(self.cancel)
        self.meter = DownloadMeter(controller, self)
        self.meter.bar.setAccessibleName('工位模型库下载进度')
        layout.addWidget(self.meter)
        controller.changed.connect(self.refresh)
        self.refresh()

    def refresh(self):
        ctl = self.controller
        self.local.setText(ctl.local_label())
        self.status.setText(ctl.message if ctl.phase != 'failed' else ctl.message.split(' · ')[0])
        self.status.setToolTip(ctl.message)
        self.status.setStyleSheet('color: #ae4116;' if ctl.phase == 'failed' else '')
        self.check.setVisible(not ctl.transferring and ctl.phase != 'pending')
        self.check.setEnabled(ctl.phase != 'checking')
        self.check.setText('重试检查' if ctl.phase == 'failed' else '检查模型更新')
        if ctl.phase == 'available':
            source = active_source()
            repair = source.damaged or source.version == ctl.release.version
            self.action.setText('修复模型库' if repair else
                                '更新模型库' if 'cv1.camera' in ctl.window.station.models else '下载模型库')
        self.action.setVisible(ctl.phase == 'available')
        self.cancel.setVisible(ctl.phase in ('downloading', 'cancelling'))
        self.cancel.setEnabled(ctl.phase == 'downloading')
