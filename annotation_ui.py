"""Tablet setup, receiver controls and input testing inside the toolbox."""
from collections import deque
from functools import partial
import os
from pathlib import Path
import re
import shutil

from PySide6.QtCore import QProcess, QSignalBlocker, Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QFrame, QGroupBox, QHBoxLayout, QInputDialog,
    QLabel, QPlainTextEdit, QPushButton, QTabWidget, QTextBrowser, QVBoxLayout, QWidget,
)
from annotation_receiver import AnnotationReceiver
from annotation_adb import managed_directory, prepare_adb, verified_adb


BRIDGE = Path(__file__).resolve().with_name('annotation_bridge')
APK = 'XiaomiPenBridge.apk'
APK_VERSION = '0.6.2'
APK_VERSION_CODE = 12
RECEIVER = 'windows/AnnotationHost.exe'


def find_adb():
    candidates = [Path(directory.strip('"')) / 'adb.exe' for directory in os.get_exec_path()]
    for name in ('ANDROID_HOME', 'ANDROID_SDK_ROOT'):
        if os.environ.get(name):
            candidates.append(Path(os.environ[name]) / 'platform-tools' / 'adb.exe')
    if os.environ.get('LOCALAPPDATA'):
        candidates.append(Path(os.environ['LOCALAPPDATA']) / 'Android/Sdk/platform-tools/adb.exe')
    return next((path for path in candidates if path.is_absolute() and path.is_file()), None)


def usb_devices(output):
    devices = {}
    for line in output.splitlines():
        fields = line.split()
        if len(fields) < 2 or fields[1] not in ('device', 'unauthorized', 'offline'):
            continue
        serial, state = fields[:2]
        if serial.startswith('emulator-') or not re.fullmatch(r'[A-Za-z0-9_.-]+', serial):
            continue
        if '_adb-tls-' in serial:
            continue
        model = next((field[6:].replace('_', ' ') for field in fields[2:] if field.startswith('model:')), '')
        devices[serial] = (state, model)
    return devices


class AdbSetup(QThread):
    prepared = Signal(bool, object)
    failed = Signal(str)

    def __init__(self, replace_apk, parent):
        super().__init__(parent)
        self.replace_apk = replace_apk

    def run(self):
        try:
            path = prepare_adb()
        except (OSError, RuntimeError) as exc:
            self.failed.emit(str(exc))
        else:
            self.prepared.emit(self.replace_apk, path)


class AnnotationPage(QWidget):
    def __init__(self):
        super().__init__()
        self.process = QProcess(self)
        self.process.setWorkingDirectory(str(BRIDGE))
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.process.finished.connect(self.process_finished)
        self.process.errorOccurred.connect(self.process_error)
        self.timeout = QTimer(self, singleShot=True)
        self.timeout.timeout.connect(self.process_timeout)
        self.callback = None
        self.timed_out = False
        self.busy = False
        self.on_receiver_ready = None
        self.receiver = AnnotationReceiver(BRIDGE / RECEIVER, self)
        self.receiver.paired.connect(self.receiver_ready)
        self.receiver.status.connect(self.receiver_status)
        self.receiver.event.connect(self.append_event)
        self.receiver.stopped.connect(self.receiver_stopped)
        self.adb_setup = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(14)
        cards = QHBoxLayout()
        cards.setSpacing(14)
        receiver = QGroupBox('Windows 接收')
        box = QVBoxLayout(receiver)
        pairing = QHBoxLayout()
        pairing.addWidget(QLabel('配对码'))
        self.pairing_code = ''
        self.active_display = None
        self.screen_options = ()
        self.selected_screen_ack = ''
        self.code = QLabel('—')
        self.code.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.code.setStyleSheet('font-size: 24px; font-weight: 700;')
        pairing.addWidget(self.code, 1)
        self.reveal = self.button(pairing, '显示', self.toggle_code)
        self.reveal.setEnabled(False)
        self.receiver_button = self.button(pairing, '启动接收', self.toggle_receiver)
        box.addLayout(pairing)
        self.control = QCheckBox('开启输入控制')
        self.control.setEnabled(False)
        self.control.setToolTip('允许平板输入控制 Windows 中当前焦点应用。')
        self.control.toggled.connect(lambda enabled: self.receiver.send('control' if enabled else 'observe'))
        box.addWidget(self.control)
        screen_row = QHBoxLayout()
        screen_row.addWidget(QLabel('目标屏幕'))
        self.screen_picker = QComboBox()
        self.screen_picker.addItem('自动识别 spacedesk', '')
        self.screen_picker.setEnabled(False)
        self.screen_picker.currentIndexChanged.connect(self.choose_screen)
        screen_row.addWidget(self.screen_picker, 1)
        box.addLayout(screen_row)
        self.connection = QLabel('接收已关闭')
        self.connection.setObjectName('Subtle')
        self.connection.setWordWrap(True)
        box.addWidget(self.connection)
        cards.addWidget(receiver, 1)
        tablet = QGroupBox('Android 平板')
        box = QVBoxLayout(tablet)
        self.adb_info = QLabel()
        self.adb_info.setObjectName('Subtle')
        self.adb_info.setTextFormat(Qt.TextFormat.PlainText)
        self.adb_info.setWordWrap(True)
        box.addWidget(self.adb_info)
        tools = QHBoxLayout()
        self.apk_button = self.button(tools, '保存 APK', self.save_apk)
        tools.addStretch()
        box.addLayout(tools)
        install_actions = QHBoxLayout()
        self.install_button = self.button(install_actions, '安装并连接', lambda: self.install(True), primary=True)
        self.reconnect_button = self.button(install_actions, '连接已安装平板', lambda: self.install(False))
        install_actions.addStretch()
        box.addLayout(install_actions)
        cards.addWidget(tablet, 1)
        layout.addLayout(cards)

        self.status = QLabel()
        self.status.setObjectName('Message')
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        test = QWidget()
        test_layout = QVBoxLayout(test)
        test_bar = QHBoxLayout()
        self.results = QLabel()
        test_bar.addWidget(self.results, 1)
        self.surface = InputSurface(self.results)
        self.locate_button = self.button(test_bar, '移到投屏屏幕', self.move_to_display)
        self.locate_button.setEnabled(False)
        self.button(test_bar, '清零', self.surface.reset)
        test_layout.addLayout(test_bar)
        test_layout.addWidget(self.surface, 1)
        self.tabs.addTab(test, '输入测试')

        diagnostics = QWidget()
        detail_layout = QVBoxLayout(diagnostics)
        self.report = QPlainTextEdit(readOnly=True)
        self.report.setMaximumHeight(148)
        self.report.setAccessibleName('连接与输入统计')
        self.details = QPlainTextEdit(readOnly=True)
        self.details.setMaximumBlockCount(100)
        self.details.setAccessibleName('输入与 USB 日志')
        detail_layout.addWidget(self.report)
        detail_layout.addWidget(self.details, 1)
        self.button(detail_layout, '复制诊断', self.copy_diagnostics)
        self.tabs.addTab(diagnostics, '连接诊断')

        guide = QTextBrowser()
        try:
            guide.setMarkdown((BRIDGE / 'README.md').read_text(encoding='utf-8'))
        except OSError:
            guide.setPlainText('缺少标注助手文件：README.md')
        self.tabs.addTab(guide, '使用说明')
        self.refresh_adb()
        missing = self.missing(APK, RECEIVER)
        self.message(missing or '接收默认仅观察。需要验证实际点按时，请开启输入控制。', error=bool(missing))

    @staticmethod
    def button(layout, title, callback, *, primary=False):
        button = QPushButton(title)
        if primary:
            button.setObjectName('Primary')
        button.clicked.connect(callback)
        layout.addWidget(button)
        return button

    @staticmethod
    def missing(*names):
        missing = [name for name in names if not (BRIDGE / name).is_file()]
        return '缺少标注助手文件：' + '、'.join(missing) if missing else ''

    def message(self, message, error=False):
        self.status.setText(message)
        self.status.setProperty('error', error)
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)

    def set_busy(self, busy):
        self.busy = busy
        for button in (self.receiver_button, self.install_button, self.reconnect_button):
            button.setEnabled(not busy)

    def is_busy(self):
        return self.busy or self.adb_setup is not None

    def finish(self, message, error=False):
        self.set_busy(False)
        self.message(message, error)

    def run(self, program, arguments, callback, timeout=15000):
        self.callback = callback
        self.timed_out = False
        self.timeout.start(timeout)
        self.process.start(str(program), arguments)

    def process_finished(self, code, status):
        self.timeout.stop()
        result = bytes(self.process.readAllStandardOutput()).decode('utf-8', errors='replace').strip()
        callback, self.callback = self.callback, None
        if self.timed_out:
            self.finish('操作超时。请检查平板提示或重新连接 USB。', True)
        elif callback is not None:
            callback(code if status == QProcess.ExitStatus.NormalExit else -1, result)

    def process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.callback = None
            self.timeout.stop()
            self.finish('无法启动 ' + Path(self.process.program()).name + '。' + self.process.errorString(), True)

    def process_timeout(self):
        self.timed_out = True
        self.process.kill()

    def toggle_receiver(self):
        if self.busy:
            return
        if self.receiver.ready:
            self.receiver.stop()
        else:
            self.start_receiver()

    def start_receiver(self, then=None):
        if self.receiver.ready:
            if then is not None:
                then()
            return
        missing = self.missing(RECEIVER)
        if missing:
            self.finish(missing, True)
            return
        self.on_receiver_ready = then
        self.set_busy(True)
        self.message('正在启动接收服务…')
        self.receiver.start()

    def receiver_ready(self, code):
        self.pairing_code = code
        self.code.setText('••••••••')
        self.reveal.setEnabled(True)
        self.receiver_button.setText('停止接收')
        self.control.setEnabled(True)
        self.connection.setText('等待平板连接')
        then, self.on_receiver_ready = self.on_receiver_ready, None
        if then is not None:
            then()
        else:
            self.finish('接收已启动，当前仅观察。点击「显示」查看本次配对码。')

    def toggle_code(self):
        visible = self.reveal.text() == '显示'
        self.code.setText(self.pairing_code if visible else '••••••••')
        self.reveal.setText('隐藏' if visible else '显示')

    def receiver_status(self, state):
        mode = '控制已开启' if state['control'] else '仅观察'
        self.connection.setText(mode + ' · ' + state['summary'])
        self.report.setPlainText(state['report'])
        self.active_display = state.get('display')
        self.locate_button.setEnabled(self.active_display is not None)
        screens = tuple((item['name'], item['width'], item['height'], item['spacedesk'])
                        for item in state.get('monitors', []))
        selected = state.get('selected', '')
        self.selected_screen_ack = selected
        if screens != self.screen_options or selected != self.screen_picker.currentData():
            self.screen_options = screens
            with QSignalBlocker(self.screen_picker):
                self.screen_picker.clear()
                self.screen_picker.addItem('自动识别 spacedesk', '')
                for i, (name, width, height, remote) in enumerate(screens, 1):
                    label = f'屏幕 {i} · {width} × {height}'
                    self.screen_picker.addItem(label + (' · spacedesk' if remote else ''), name)
                index = self.screen_picker.findData(selected)
                if index < 0:
                    self.screen_picker.addItem('原选屏幕已断开', selected)
                    index = self.screen_picker.count() - 1
                self.screen_picker.setCurrentIndex(index)
            self.screen_picker.setEnabled(bool(screens))

    def choose_screen(self):
        device = self.screen_picker.currentData()
        if self.receiver.ready and device is not None:
            self.receiver.send('screen ' + device)
            if self.active_display is not None:
                self.message('目标屏幕已更新，请在平板上点「重连并读取画面」。')

    def move_to_display(self):
        target = self.active_display
        if target is None:
            return
        screens = QApplication.screens()
        screen = next((s for s in screens if s.name() == target['name']), None)
        if screen is None:
            matches = [s for s in screens if (s.geometry().x(), s.geometry().y(),
                       round(s.geometry().width()*s.devicePixelRatio()), round(s.geometry().height()*s.devicePixelRatio()))
                       == (target['x'], target['y'], target['width'], target['height'])]
            screen = matches[0] if len(matches) == 1 else None
        if screen is None:
            self.message('无法定位投屏屏幕。请将工具箱拖到平板显示的屏幕上。', True)
            return
        window = self.window()
        available = screen.availableGeometry()
        if window.windowHandle():
            window.windowHandle().setScreen(screen)
        window.showNormal()
        window.resize(min(window.width(), available.width()), min(window.height(), available.height()))
        window.move(available.topLeft())

    def receiver_stopped(self, error):
        self.on_receiver_ready = None
        self.pairing_code = ''
        self.code.setText('—')
        self.reveal.setText('显示')
        self.reveal.setEnabled(False)
        self.control.setChecked(False)
        self.control.setEnabled(False)
        self.receiver_button.setText('启动接收')
        self.connection.setText('接收已关闭')
        self.screen_picker.setEnabled(False)
        self.screen_options = ()
        self.selected_screen_ack = ''
        self.active_display = None
        self.locate_button.setEnabled(False)
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.callback = None
            self.process.kill()
        self.finish(error or '接收已停止。', bool(error))

    def append_event(self, text):
        self.details.appendPlainText(text)

    def copy_diagnostics(self):
        QApplication.clipboard().setText(self.connection.text() + '\n' + self.report.toPlainText())
        self.message('已复制连接诊断。')

    def adb_path(self):
        return verified_adb(BRIDGE / 'platform-tools') or verified_adb(managed_directory()) or find_adb()

    def refresh_adb(self):
        adb = self.adb_path()
        if adb is None:
            message = 'ADB 会在连接时自动准备'
        elif adb.parent == BRIDGE / 'platform-tools':
            message = '工具箱自带的 ADB 已就绪'
        else:
            message = '本机 ADB 已就绪'
        self.adb_info.setText(message)
        self.adb_info.setToolTip(str(adb) if adb else '')

    def install(self, replace_apk=True):
        if self.is_busy():
            return
        missing = self.missing(APK, RECEIVER) if replace_apk else self.missing(RECEIVER)
        if missing:
            self.finish(missing, True)
            return
        adb = self.adb_path()
        if adb is None:
            self.set_busy(True)
            self.message('正在下载并准备 ADB，完成后继续连接平板…')
            job = self.adb_setup = AdbSetup(replace_apk, self)
            job.prepared.connect(self.check_devices)
            job.failed.connect(self.adb_failed)
            job.finished.connect(self.adb_setup_finished)
            job.start()
            return
        self.check_devices(replace_apk, adb)

    def adb_failed(self, error):
        self.finish(error, True)

    def adb_setup_finished(self):
        job, self.adb_setup = self.adb_setup, None
        job.deleteLater()
        self.refresh_adb()

    def check_devices(self, replace_apk, adb):
        self.set_busy(True)
        self.message('正在检查 USB 设备…')
        self.run(adb, ['devices', '-l'], partial(self.choose_device, adb, replace_apk))

    def choose_device(self, adb, replace_apk, code, output):
        if code != 0:
            self.append_event(output[-6000:])
            self.tabs.setCurrentIndex(1)
            self.finish('ADB 无法读取设备列表。请检查 Platform Tools 和 USB 连接。', True)
            return
        devices = usb_devices(output)
        ready = [(serial, model) for serial, (state, model) in devices.items() if state == 'device']
        if not ready:
            states = {state for state, _ in devices.values()}
            if 'unauthorized' in states:
                text = '平板尚未授权。请解锁平板，确认「允许 USB 调试」，然后重试。'
            elif 'offline' in states:
                text = '平板 ADB 已离线。请重新插入 USB 数据线后重试。'
            else:
                text = '未检测到 USB 平板。请连接数据线并开启 USB 调试。'
            self.finish(text, True)
            return
        serial = ready[0][0]
        if len(ready) > 1:
            labels = [f'{model} · {key}' if model else key for key, model in ready]
            label, accepted = QInputDialog.getItem(self, '选择平板', '请选择要安装的 USB 设备', labels, 0, False)
            if not accepted:
                self.finish('已取消安装。')
                return
            serial = ready[labels.index(label)][0]

        if replace_apk:
            self.connect_tablet(adb, serial, replace_apk=True)
        else:
            self.message('正在检查平板应用版本…')
            self.run(adb, ['-s', serial, 'shell', 'pm', 'list', 'packages', '--show-versioncode',
                           'cn.field.penbridge'], partial(self.tablet_version, adb, serial))

    def tablet_version(self, adb, serial, code, output):
        if code != 0:
            self.append_event(output[-6000:])
            self.finish('无法确认平板应用版本。请点击「安装并连接」。', True)
            return
        match = re.search(r'^package:cn\.field\.penbridge\s+versionCode:(\d+)', output, re.MULTILINE)
        self.connect_tablet(adb, serial, replace_apk=match is None or int(match[1]) < APK_VERSION_CODE)

    def connect_tablet(self, adb, serial, *, replace_apk):
        steps = deque()
        if replace_apk:
            missing = self.missing(APK)
            if missing:
                self.finish(missing, True)
                return
            steps.append(('正在安装 APK，请留意平板上的确认提示…', ['install', '-r', str(BRIDGE / APK)], 300000))
        for port in (18765, 18767):
            endpoint = f'tcp:{port}'
            steps.append((f'正在建立 USB 转发 {port}…', ['reverse', endpoint, endpoint], 15000))
        steps.append(('正在核对两条 USB 转发…', ['reverse', '--list'], 15000))
        steps.append(('正在打开平板标注助手…', ['shell', 'am', 'start', '-n', 'cn.field.penbridge/.MainActivity'], 15000))
        self.start_receiver(partial(self.next_usb_step, adb, serial, steps))

    def next_usb_step(self, adb, serial, steps, code=0, output='', *, check_reverse=False):
        if output:
            self.append_event(output[-6000:])
        if code != 0 or output.startswith('Error:'):
            self.tabs.setCurrentIndex(1)
            self.finish('安装或连接失败。请查看连接诊断和设备提示。', True)
        elif check_reverse and not {('tcp:18765',)*2, ('tcp:18767',)*2}.issubset(
                tuple(line.split()[-2:]) for line in output.splitlines()):
            self.finish('USB 转发不完整。请重新插线并点「连接已安装平板」。', True)
        elif steps:
            status, arguments, timeout = steps.popleft()
            self.message(status)
            self.run(adb, ['-s', serial, *arguments],
                     partial(self.next_usb_step, adb, serial, steps, check_reverse=arguments==['reverse','--list']), timeout)
        else:
            self.finish('两条 USB 转发已建立。请在平板上输入本页显示的配对码。')

    def save_apk(self):
        missing = self.missing(APK)
        if missing:
            self.message(missing, True)
            return
        path, _ = QFileDialog.getSaveFileName(self, '保存标注助手 APK', f'标注助手-{APK_VERSION}.apk', 'Android APK (*.apk)')
        if path:
            target = Path(path)
            if not target.suffix:
                target = target.with_suffix('.apk')
            try:
                shutil.copyfile(BRIDGE / APK, target)
            except OSError as exc:
                self.message(f'无法保存 APK：{exc}', True)
            else:
                self.message(f'已保存 APK：{target}')


class InputSurface(QFrame):
    def __init__(self, results):
        super().__init__()
        self.results = results
        self.setObjectName('PreviewFrame')
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumHeight(140)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.feedback = QLabel()
        self.feedback.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.feedback.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout.addWidget(self.feedback)
        self.reset()

    def reset(self):
        self.counts = [0, 0, 0, 0]
        self.update_counts('在这里测试点按、拖动、右键、滚轮和快捷键')

    def update_counts(self, detail):
        down, up, keys, wheels = self.counts
        self.results.setText(f'按下 {down}　抬起 {up}　按键 {keys}　滚轮 {wheels}')
        self.feedback.setText(detail)

    def mousePressEvent(self, event):
        self.setFocus()
        self.counts[0] += 1
        self.update_counts(f'{event.button().name} · 按下')

    def mouseDoubleClickEvent(self, event):
        self.counts[0] += 1
        self.update_counts('双击')

    def mouseReleaseEvent(self, event):
        self.counts[1] += 1
        self.update_counts(f'{event.button().name} · 抬起')

    def wheelEvent(self, event):
        self.counts[3] += 1
        self.update_counts('滚轮向上' if event.angleDelta().y() > 0 else '滚轮向下')
        event.accept()

    def keyPressEvent(self, event):
        self.counts[2] += 1
        self.update_counts('收到快捷键')
        event.accept()
