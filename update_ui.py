"""Non-blocking update checks and explicit portable upgrade confirmation."""
from pathlib import Path
from queue import Empty, SimpleQueue
import sys
from threading import Thread

from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QMessageBox
from diagnostic_log import event
from engine import VERSION
from update_service import check_release, install_release


class UpdateController(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.queue = SimpleQueue()
        self.timer = QTimer(self, interval=150)
        self.timer.timeout.connect(self._drain)
        self.busy = False
        self.manual = False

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
        if self.busy:
            if manual:
                self.manual = True
                self.window.statusBar().showMessage('正在检查或下载工具箱更新…', 4000)
            return
        self.manual = manual
        if manual:
            self.window.statusBar().showMessage('正在检查工具箱版本…')
        self._run(lambda: check_release(VERSION), 'release', '检查更新')

    def _drain(self):
        while True:
            try:
                kind, value = self.queue.get_nowait()
            except Empty:
                return
            if kind == 'progress':
                self.window.statusBar().showMessage(value)
                continue
            self.busy = False
            self.timer.stop()
            if kind == 'error':
                title, detail = value
                event('updates', 'failed', title=title, detail=detail)
                self.window.statusBar().showMessage(f'{title}失败', 5000)
                if self.manual or title == '安装更新':
                    QMessageBox.warning(self.window, title, detail)
            elif kind == 'release':
                self.window.statusBar().clearMessage()
                if value:
                    self._offer(value)
                elif self.manual:
                    QMessageBox.information(self.window, '检查更新', f'当前 {VERSION} 已是最新正式版本。')
            elif kind == 'installed':
                self.window.statusBar().showMessage('新版已安装，下次启动时使用。', 8000)
                QMessageBox.information(self.window, '新版已安装',
                                        '请保存当前工作，正常关闭并重新打开工具箱以使用新版。')

    def _offer(self, release):
        prompt = QMessageBox(self.window)
        prompt.setWindowTitle('发现新版')
        prompt.setText(f'当前 {VERSION}，新版 {release.version}。')
        frozen = bool(getattr(sys, 'frozen', False))
        install = None
        if frozen:
            prompt.setInformativeText('升级包会下载到本机并校验，关闭并重新打开工具箱后生效。')
            install = prompt.addButton('下载并安装', QMessageBox.ButtonRole.AcceptRole)
        else:
            prompt.setInformativeText('源码运行模式可检查版本。在线安装适用于 Windows 便携版。')
        later = prompt.addButton('稍后', QMessageBox.ButtonRole.RejectRole)
        prompt.setDefaultButton(later)
        prompt.finished.connect(lambda _: self._chosen(prompt, install, release))
        prompt.open()

    def _chosen(self, prompt, install, release):
        if install is not None and prompt.clickedButton() is install and not self.busy:
            current_dir = Path(sys.executable).resolve().parent
            def progress(text):
                self.queue.put(('progress', text))
            self._run(lambda: install_release(release, current_dir, progress), 'installed', '安装更新')
        prompt.deleteLater()
