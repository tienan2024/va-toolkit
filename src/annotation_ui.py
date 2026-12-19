"""Tablet annotation page: receiver, automatic USB link, calibration and end-to-end input test.

The chain from tablet to Windows has six stages. Each is shown with its live state, and the page
always names the one next action. USB ports and the pairing code are maintained automatically.
"""
from functools import partial
import math
import os
from pathlib import Path
from resource_paths import RESOURCE_ROOT
import random
import re
import shutil

from PySide6.QtCore import QPointF, QProcess, QSettings, QSignalBlocker, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QInputDialog, QLabel,
    QMessageBox, QPlainTextEdit, QPushButton, QTabWidget, QTextBrowser, QVBoxLayout, QWidget,
)
from annotation_adb import managed_directory, prepare_adb, verified_adb
from annotation_calibration import CalibrationWindow, format_mapping, parse_mapping
from annotation_link import PACKAGE, PROBLEMS, TabletLink, usb_devices  # noqa: F401 (usb_devices re-exported)
from annotation_receiver import AnnotationReceiver


BRIDGE = RESOURCE_ROOT / 'annotation_bridge'
APK = 'XiaomiPenBridge.apk'
APK_VERSION = '0.8.1'
APK_VERSION_CODE = 15
RECEIVER = 'windows/AnnotationHost.exe'
MODES = (('auto', '平板接管时自动控制（推荐）'), ('observe', '仅观察（平板操作不执行）'))
STEP_TITLES = ('接收服务', '平板 USB', '标注助手', 'USB 通道与配对', '画布接管', '输入控制')
LEVEL_COLORS = {'ok': '#2f8f5b', 'wait': '#c98a1b', 'error': '#c4462b', 'off': '#9aa5b1'}
RECENT_DENIAL_MS = 8000


def annotation_settings():
    directory = Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'VTStudioToolbox'
    return QSettings(str(directory / 'annotation.ini'), QSettings.Format.IniFormat)


def setting_name(key):
    return 'calibration/' + re.sub(r'[^A-Za-z0-9]', '_', key)


def find_adb():
    candidates = [Path(directory.strip('"')) / 'adb.exe' for directory in os.get_exec_path()]
    for name in ('ANDROID_HOME', 'ANDROID_SDK_ROOT'):
        if os.environ.get(name):
            candidates.append(Path(os.environ[name]) / 'platform-tools' / 'adb.exe')
    if os.environ.get('LOCALAPPDATA'):
        candidates.append(Path(os.environ['LOCALAPPDATA']) / 'Android/Sdk/platform-tools/adb.exe')
    return next((path for path in candidates if path.is_absolute() and path.is_file()), None)


def recent_denial(state):
    denial = state.get('denial') or {}
    return denial if denial.get('age', RECENT_DENIAL_MS) < RECENT_DENIAL_MS else {}


USB_GUIDANCE = {
    'adb_missing': ('ADB 尚未就绪。点击「安装标注助手」会自动准备 ADB。', True),
    'adb_failed': ('ADB 暂时无法读取设备，正在重试。', True),
    'none': ('用数据线连接平板，并在平板「开发者选项」中开启 USB 调试。', True),
    'unauthorized': ('在平板上确认「允许 USB 调试」，建议勾选「始终允许」。', True),
    'offline': ('平板 ADB 离线，请重新插拔数据线。', True),
    'multiple': ('检测到多台平板，请在右侧「设备」中选择一台。', True),
    'app_missing': ('平板未安装标注助手，点击「安装标注助手」。', True),
    'app_outdated': ('平板上的标注助手版本较旧，点击「更新标注助手」。', True),
    'reverse_failed': ('USB 通道建立失败，正在重试；持续失败时请重新插拔数据线。', True),
    'pair_failed': ('平板未确认配对码。请在平板打开一次「标注助手」，然后点「重新配对」。', True),
}


def spacedesk_in_front(dumpsys_window):
    """Whether the spacedesk viewer has the tablet's focus, read from `dumpsys window` output."""
    return any('ph.spacedesk' in line for line in dumpsys_window.splitlines()
               if 'mCurrentFocus' in line or 'mFocusedApp' in line)


def next_step(receiver_ready, link, state, mode):
    """The single next action for the user, and whether it describes a problem."""
    if not receiver_ready:
        return '接收服务未运行，点击「启动接收」。', True
    session = state.get('session')
    # The receiver reports the spacedesk viewer: 'lost' means it dropped during this run, so the tablet shows
    # a frozen frame and auto mode pauses input; 'off' means none is connected.
    viewer = state.get('spacedesk', '')
    if session:
        if viewer == 'lost':
            return ('电脑上的 spacedesk 已断开：平板画面停在旧画面，平板输入已暂停。'
                    '请在平板的 spacedesk 中重新连接，再点浮钮「恢复接管」。'), True
        if state.get('calibrating'):
            return '正在校准：在平板上依次点击电脑画面中的十字中心。', False
        if mode == 'observe':
            return '平板已接管，但当前为「仅观察」，平板操作不会执行。需要标注时把「输入控制」改为自动。', True
        if viewer == 'off':
            return '平板已接管，但电脑上未检测到 spacedesk 连接。如果平板画面不动，请在 spacedesk 中重新连接。', True
        if session.get('mapping') == 'calibrated':
            return '已就绪：平板操作会直接控制电脑，画面已校准。', False
        return '已就绪：平板操作会直接控制电脑。点位有偏差时点「校准画面」。', False
    denial = recent_denial(state)
    if denial.get('reason') == 'display':
        return '平板已连上，但无法确定投屏屏幕：' + denial.get('message', ''), True
    if denial.get('reason') in ('token', 'locked'):
        return '平板使用了旧的配对码，正在通过 USB 重新下发…', True
    if link.get('running'):
        if link.get('adb_conflict'):
            return '另一个程序在使用不同版本的 ADB（如手机助手），会反复断开 USB 通道。请关闭该程序。', True
        problem = link.get('problem', '')
        if problem in USB_GUIDANCE:
            return USB_GUIDANCE[problem]
        if not link.get('checked'):
            return '正在检查 USB 平板…', False
        if link.get('paired'):
            if viewer == 'lost':
                return '电脑上的 spacedesk 已断开，平板画面不再更新。请在平板的 spacedesk 中重新连接，再点浮钮「恢复接管」。', True
            if viewer == 'off':
                return '平板已就绪。先在平板用 spacedesk 连接电脑，再在标注助手点「启动透明画布接管」。', False
            return '平板已就绪。在平板点「启动透明画布接管」，连好 spacedesk 后点浮钮「恢复接管」。', False
        return '正在建立 USB 通道并向平板下发配对码…', False
    return '接收已启动。用 USB 连接平板后会自动配对；也可在平板手动填写本页配对码。', False


def chain_states(receiver_ready, link, state, mode):
    """(level, detail) for the six stages shown at the top of the page."""
    if not receiver_ready:
        return [('error', '未运行')] + [('off', '等待上一步')] * 5
    steps = [('ok', '运行中')]
    problem = link.get('problem', '') if link.get('running') else ''
    serial = link.get('serial', '')
    version = link.get('app_version')
    if not link.get('running'):
        steps += [('off', '未监测')] * 3
    elif problem in ('adb_missing', 'adb_failed', 'none', 'unauthorized', 'offline', 'multiple'):
        steps += [('error', PROBLEMS[problem]), ('off', '—'), ('off', '—')]
    elif not serial:
        steps += [('wait', '检查中'), ('off', '—'), ('off', '—')]
    else:
        steps.append(('ok', link.get('model') or serial))
        if version is None:
            steps += [('wait', '检查中'), ('off', '—')]
        elif problem in ('app_missing', 'app_outdated'):
            steps += [('error', '未安装' if problem == 'app_missing' else f'需更新（当前 {version}）'), ('off', '—')]
        else:
            steps.append(('ok', f'已安装 · {version}'))
            if problem in ('reverse_failed', 'pair_failed'):
                steps.append(('error', PROBLEMS[problem]))
            elif link.get('paired'):
                steps.append(('ok', '通道正常 · 已配对'))
            else:
                steps.append(('wait', '正在建立'))
    session = state.get('session')
    denial = recent_denial(state)
    if session:
        steps.append(('ok', f"{session.get('displayWidth')}×{session.get('displayHeight')} · {session.get('reason', '')}"))
    elif denial.get('reason') == 'display':
        steps.append(('error', '无法确定投屏屏幕'))
    elif denial.get('reason') in ('token', 'locked'):
        steps.append(('error', '配对码已失效'))
    else:
        waiting = state.get('spacedesk') in ('off', 'lost')
        steps.append(('wait', '等待 spacedesk 连接' if waiting else '等待平板开始接管'))
    if session and state.get('spacedesk') == 'lost':
        steps.append(('error', 'spacedesk 已断开，暂停执行'))
    elif state.get('calibrating'):
        steps.append(('wait', '校准中，不执行'))
    elif mode == 'observe':
        steps.append(('off', '仅观察'))
    elif state.get('control'):
        steps.append(('ok', '已开启'))
    else:
        steps.append(('wait', '接管后自动开启'))
    return steps


class AdbSetup(QThread):
    prepared = Signal(object)
    failed = Signal(str)

    def run(self):
        try:
            path = prepare_adb()
        except (OSError, RuntimeError) as exc:
            self.failed.emit(str(exc))
        else:
            self.prepared.emit(path)


class Step(QFrame):
    def __init__(self, index, title):
        super().__init__()
        self.setObjectName('Panel')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 7, 10, 8)
        layout.setSpacing(2)
        head = QHBoxLayout()
        head.setSpacing(6)
        self.dot = QLabel('●')
        head.addWidget(self.dot)
        name = QLabel(f'{index}  {title}')
        name.setStyleSheet('font-weight: 600;')
        head.addWidget(name, 1)
        layout.addLayout(head)
        self.detail = QLabel('—')
        self.detail.setObjectName('Subtle')
        self.detail.setWordWrap(True)
        layout.addWidget(self.detail)
        self.level = ''
        self.set_state('off', '—')

    def set_state(self, level, detail):
        if (level, detail) == (self.level, self.detail.text()):
            return
        self.level = level
        self.dot.setStyleSheet(f'color: {LEVEL_COLORS[level]}; font-size: 13px;')
        self.detail.setText(detail)


class AnnotationPage(QWidget):
    def __init__(self):
        super().__init__()
        self.settings = annotation_settings()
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
        self.receiver.calibration.connect(self.calibration_point)
        self.receiver.stopped.connect(self.receiver_stopped)
        self.link = TabletLink(self.adb_path, APK_VERSION_CODE, self)
        self.link.changed.connect(self.refresh)
        self.link.event.connect(self.append_event)
        self.adb_setup = None
        self.auto_start = True
        self.auto_usb = True
        self.started_once = False
        self.state = {}
        self.pairing_code = ''
        self.active_display = None
        self.screen_options = ()
        self.selected_screen_ack = ''
        self.calibrator = None
        self.denials_seen = 0
        self.notice = None
        self.build()
        self.refresh_adb()
        missing = self.missing(APK, RECEIVER)
        if missing:
            self.notify(missing, True)
        self.refresh()

    # Layout -------------------------------------------------------------------
    def build(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(12)
        chain = QHBoxLayout()
        chain.setSpacing(8)
        self.steps = [Step(index, title) for index, title in enumerate(STEP_TITLES, 1)]
        for step in self.steps:
            chain.addWidget(step, 1)
        layout.addLayout(chain)
        self.status = QLabel()
        self.status.setObjectName('Message')
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        cards = QHBoxLayout()
        cards.setSpacing(14)
        receiver = QGroupBox('电脑接收')
        box = QVBoxLayout(receiver)
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        grid.addWidget(QLabel('输入控制'), 0, 0)
        self.control_mode = QComboBox()
        for key, label in MODES:
            self.control_mode.addItem(label, key)
        saved = self.settings.value('control/mode', 'auto')
        self.control_mode.setCurrentIndex(max(0, self.control_mode.findData(saved)))
        self.control_mode.setToolTip('自动：平板开始接管时执行平板输入，暂停或断开后立即停止。')
        self.control_mode.currentIndexChanged.connect(self.choose_mode)
        grid.addWidget(self.control_mode, 0, 1, 1, 2)
        grid.addWidget(QLabel('目标屏幕'), 1, 0)
        self.screen_picker = QComboBox()
        self.screen_picker.addItem('自动识别 spacedesk', '')
        self.screen_picker.setEnabled(False)
        self.screen_picker.currentIndexChanged.connect(self.choose_screen)
        grid.addWidget(self.screen_picker, 1, 1, 1, 2)
        grid.addWidget(QLabel('画面映射'), 2, 0)
        self.mapping_label = QLabel('等待平板接管')
        self.mapping_label.setObjectName('Subtle')
        grid.addWidget(self.mapping_label, 2, 1)
        mapping_actions = QHBoxLayout()
        self.calibrate_button = self.button(mapping_actions, '校准画面', self.calibrate)
        self.clear_button = self.button(mapping_actions, '清除校准', self.clear_calibration)
        grid.addLayout(mapping_actions, 2, 2)
        grid.setColumnStretch(1, 1)
        box.addLayout(grid)
        actions = QHBoxLayout()
        self.locate_button = self.button(actions, '移到投屏屏幕', self.move_to_display)
        actions.addStretch()
        self.receiver_button = self.button(actions, '启动接收', self.toggle_receiver)
        box.addLayout(actions)
        self.connection = QLabel('接收已关闭')
        self.connection.setObjectName('Subtle')
        self.connection.setWordWrap(True)
        box.addWidget(self.connection)
        self.privilege = QLabel('工具箱未以管理员身份运行：若 VT 以管理员身份运行，Windows 会拦截平板输入，请同样以管理员身份运行工具箱。')
        self.privilege.setObjectName('Subtle')
        self.privilege.setWordWrap(True)
        self.privilege.setVisible(False)
        box.addWidget(self.privilege)
        cards.addWidget(receiver, 1)

        tablet = QGroupBox('Android 平板')
        box = QVBoxLayout(tablet)
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        grid.addWidget(QLabel('设备'), 0, 0)
        self.device_label = QLabel('—')
        grid.addWidget(self.device_label, 0, 1)
        self.device_picker = QComboBox()
        self.device_picker.setVisible(False)
        self.device_picker.currentIndexChanged.connect(self.choose_device_preference)
        grid.addWidget(self.device_picker, 0, 2)
        grid.addWidget(QLabel('标注助手'), 1, 0)
        self.app_label = QLabel('—')
        grid.addWidget(self.app_label, 1, 1, 1, 2)
        grid.addWidget(QLabel('配对码'), 2, 0)
        self.code = QLabel('—')
        self.code.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.code.setStyleSheet('font-size: 18px; font-weight: 700;')
        self.code.setToolTip('通过 USB 自动下发到平板，通常无需手动填写。')
        grid.addWidget(self.code, 2, 1)
        self.reveal = QPushButton('显示')
        self.reveal.clicked.connect(self.toggle_code)
        self.reveal.setEnabled(False)
        grid.addWidget(self.reveal, 2, 2)
        grid.setColumnStretch(1, 1)
        box.addLayout(grid)
        tools = QHBoxLayout()
        self.install_button = self.button(tools, '安装标注助手', self.install)
        self.repair_button = self.button(tools, '重新配对', self.repair)
        tools.addStretch()
        self.apk_button = self.button(tools, '保存 APK', self.save_apk)
        box.addLayout(tools)
        self.adb_info = QLabel()
        self.adb_info.setObjectName('Subtle')
        self.adb_info.setTextFormat(Qt.TextFormat.PlainText)
        self.adb_info.setWordWrap(True)
        box.addWidget(self.adb_info)
        cards.addWidget(tablet, 1)
        layout.addLayout(cards)

        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        test = QWidget()
        test_layout = QVBoxLayout(test)
        test_bar = QHBoxLayout()
        self.results = QLabel()
        test_bar.addWidget(self.results, 1)
        self.surface = InputSurface(self.results)
        self.button(test_bar, '清零', self.surface.reset)
        test_layout.addLayout(test_bar)
        test_layout.addWidget(self.surface, 1)
        self.tabs.addTab(test, '输入测试')

        diagnostics = QWidget()
        detail_layout = QVBoxLayout(diagnostics)
        self.report = QPlainTextEdit(readOnly=True)
        self.report.setMaximumHeight(168)
        self.report.setAccessibleName('连接与输入统计')
        self.details = QPlainTextEdit(readOnly=True)
        self.details.setMaximumBlockCount(200)
        self.details.setAccessibleName('输入与 USB 日志')
        detail_layout.addWidget(QLabel('连接与输入统计'))
        detail_layout.addWidget(self.report)
        detail_layout.addWidget(QLabel('输入与 USB 日志'))
        detail_layout.addWidget(self.details, 1)
        self.button(detail_layout, '复制诊断', self.copy_diagnostics)
        self.tabs.addTab(diagnostics, '连接诊断')

        guide = QTextBrowser()
        try:
            guide.setMarkdown((BRIDGE / 'README.md').read_text(encoding='utf-8'))
        except OSError:
            guide.setPlainText('缺少标注助手文件：README.md')
        self.tabs.addTab(guide, '使用说明')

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

    # Messages -----------------------------------------------------------------
    def message(self, message, error=False):
        self.status.setText(message)
        self.status.setProperty('error', error)
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)

    def notify(self, message, error=False, seconds=8):
        """Show an operation result for a while, then return to the live next-step guidance."""
        self.notice = (message, error)
        self.message(message, error)
        QTimer.singleShot(seconds * 1000, partial(self.expire_notice, self.notice))

    def expire_notice(self, notice):
        if self.notice is notice:
            self.notice = None
            self.refresh()

    def set_busy(self, busy):
        self.busy = busy
        for button in (self.receiver_button, self.install_button, self.repair_button):
            button.setEnabled(not busy)

    def is_busy(self):
        return self.busy or self.adb_setup is not None

    def finish(self, message, error=False):
        self.set_busy(False)
        if self.link.paused:
            self.link.resume()
        self.notify(message, error)

    # Live state ---------------------------------------------------------------
    def mode(self):
        return self.control_mode.currentData() or 'auto'

    def refresh(self):
        ready = self.receiver.ready
        link = self.link.snapshot()
        state = self.state if ready else {}
        for step, (level, detail) in zip(self.steps, chain_states(ready, link, state, self.mode())):
            step.set_state(level, detail)
        if self.notice is None:
            self.message(*next_step(ready, link, state, self.mode()))
        session = state.get('session')
        if session:
            mapping = session.get('mapping')
            if mapping == 'calibrated':
                stored = self.stored_calibration(session.get('key', ''))
                text = '已校准' + (f'（平均偏差 {stored[1]:.1f} px）' if stored else '')
            elif mapping == 'fit':
                text = '按平板屏幕自动适配' + ('（铺满）' if session.get('fit') == 'stretch' else '（等比例）')
            else:
                text = '平板侧换算（旧版标注助手）'
            self.mapping_label.setText(text)
        else:
            self.mapping_label.setText('等待平板接管' if ready else '—')
        self.calibrate_button.setEnabled(bool(session) and self.calibrator is None and self.active_display is not None)
        self.clear_button.setEnabled(bool(session) and session.get('mapping') == 'calibrated')
        self.locate_button.setEnabled(self.active_display is not None)
        serial, model = link.get('serial'), link.get('model')
        self.device_label.setText(f'{model} · {serial}' if serial and model else serial or '—')
        ready_devices = [(key, value[1]) for key, value in link.get('devices', {}).items() if value[0] == 'device']
        self.device_picker.setVisible(len(ready_devices) > 1)
        if len(ready_devices) > 1:
            options = [(f'{name} · {key}' if name else key, key) for key, name in ready_devices]
            current = [(self.device_picker.itemText(i), self.device_picker.itemData(i)) for i in range(self.device_picker.count())]
            if options != current[1:]:
                with QSignalBlocker(self.device_picker):
                    self.device_picker.clear()
                    self.device_picker.addItem('请选择平板', '')
                    for label, key in options:
                        self.device_picker.addItem(label, key)
                    self.device_picker.setCurrentIndex(max(0, self.device_picker.findData(self.link.preferred)))
        version = link.get('app_version')
        if not serial:
            self.app_label.setText('—')
        elif version is None:
            self.app_label.setText('检查中…')
        elif version == 0:
            self.app_label.setText('未安装')
        elif version < APK_VERSION_CODE:
            self.app_label.setText(f'需要更新（平板 {version}，随附 {APK_VERSION_CODE} · {APK_VERSION}）')
        else:
            self.app_label.setText(f'已安装 · 版本 {version}')
        self.install_button.setText('更新标注助手' if version and version < APK_VERSION_CODE else '重新安装标注助手' if version else '安装标注助手')
        for button, highlighted in ((self.receiver_button, not ready),
                                    (self.install_button, ready and bool(serial) and version is not None and version < APK_VERSION_CODE)):
            name = 'Primary' if highlighted else ''
            if button.objectName() != name:
                button.setObjectName(name)
                button.style().unpolish(button)
                button.style().polish(button)
        self.privilege.setVisible(ready and not self.receiver.elevated)

    def receiver_status(self, state):
        previous = self.state.get('session') if self.state else None
        self.state = state
        mode_name = {'auto': '接管时自动控制', 'observe': '仅观察', 'control': '始终控制'}.get(state.get('mode'), '')
        self.connection.setText(('控制已开启' if state.get('control') else '控制未开启') + ' · ' + mode_name + ' · ' + state.get('summary', ''))
        self.report.setPlainText(state.get('report', ''))
        self.active_display = state.get('display')
        screens = tuple((item['name'], item['width'], item['height'], item['spacedesk'], item.get('primary', False))
                        for item in state.get('monitors', []))
        selected = state.get('selected', '')
        self.selected_screen_ack = selected
        if screens != self.screen_options or selected != self.screen_picker.currentData():
            self.screen_options = screens
            with QSignalBlocker(self.screen_picker):
                self.screen_picker.clear()
                self.screen_picker.addItem('自动识别 spacedesk', '')
                for i, (name, width, height, remote, primary) in enumerate(screens, 1):
                    label = f'屏幕 {i} · {width} × {height}' + (' · spacedesk' if remote else '') + (' · 主屏幕' if primary else '')
                    self.screen_picker.addItem(label, name)
                index = self.screen_picker.findData(selected)
                if index < 0:
                    self.screen_picker.addItem('原选屏幕已断开', selected)
                    index = self.screen_picker.count() - 1
                self.screen_picker.setCurrentIndex(index)
            self.screen_picker.setEnabled(bool(screens))
        denial = state.get('denial') or {}
        count = denial.get('count', 0)
        if count > self.denials_seen:
            self.denials_seen = count
            if denial.get('reason') in ('token', 'locked'):
                # The tablet holds an old code: deliver the current one again and lift the lockout.
                self.receiver.send('unlock')
                self.link.repair()
        session = state.get('session')
        if session and not previous:
            self.append_event('画布已接管：' + session.get('reason', ''))
        if previous and not session and self.calibrator is not None:
            self.calibrator.note = '平板已断开，校准暂停；恢复接管后继续点击十字'
            self.calibrator.update()
        self.refresh()

    # Receiver -----------------------------------------------------------------
    def showEvent(self, event):
        super().showEvent(event)
        if self.auto_start and not self.started_once:
            self.started_once = True
            QTimer.singleShot(0, self.start_receiver)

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
        if self.receiver.process is not None:
            if then is not None:
                self.on_receiver_ready = then  # Still starting; receiver_ready continues with it.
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
        self.reveal.setText('显示')
        self.reveal.setEnabled(True)
        self.receiver_button.setText('停止接收')
        self.screen_picker.setEnabled(True)
        self.receiver.send(self.mode())
        self.send_calibrations()
        if self.auto_usb:
            self.link.start(code)
        then, self.on_receiver_ready = self.on_receiver_ready, None
        self.set_busy(False)
        if then is not None:
            then()
        self.refresh()

    def receiver_stopped(self, error):
        self.on_receiver_ready = None
        self.link.stop()
        if self.calibrator is not None:
            self.calibrator.close()
        self.pairing_code = ''
        self.state = {}
        self.code.setText('—')
        self.reveal.setText('显示')
        self.reveal.setEnabled(False)
        self.receiver_button.setText('启动接收')
        self.connection.setText('接收已关闭')
        self.screen_picker.setEnabled(False)
        self.screen_options = ()
        self.selected_screen_ack = ''
        self.active_display = None
        self.denials_seen = 0
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.callback = None
            self.process.kill()
        self.set_busy(False)
        if error:
            self.notify(error, True, 20)
        else:
            self.refresh()

    def toggle_code(self):
        visible = self.reveal.text() == '显示'
        self.code.setText(self.pairing_code if visible else '••••••••')
        self.reveal.setText('隐藏' if visible else '显示')

    def choose_mode(self):
        mode = self.mode()
        self.settings.setValue('control/mode', mode)
        self.receiver.send(mode)
        self.refresh()

    def choose_screen(self):
        device = self.screen_picker.currentData()
        if self.receiver.ready and device is not None:
            self.receiver.send('screen ' + device)
            if self.state.get('session'):
                self.notify('目标屏幕已更新，平板会自动重新连接并读取画面。')

    def screen_for(self, display):
        screens = QApplication.screens()
        screen = next((s for s in screens if s.name() == display['name']), None)
        if screen is None:
            matches = [s for s in screens if (s.geometry().x(), s.geometry().y(),
                       round(s.geometry().width() * s.devicePixelRatio()), round(s.geometry().height() * s.devicePixelRatio()))
                       == (display['x'], display['y'], display['width'], display['height'])]
            screen = matches[0] if len(matches) == 1 else None
        return screen

    def move_to_display(self):
        target = self.active_display
        if target is None:
            return
        screen = self.screen_for(target)
        if screen is None:
            self.notify('无法定位投屏屏幕。请将工具箱拖到平板显示的屏幕上。', True)
            return
        window = self.window()
        available = screen.availableGeometry()
        if window.windowHandle():
            window.windowHandle().setScreen(screen)
        window.showNormal()
        window.resize(min(window.width(), available.width()), min(window.height(), available.height()))
        window.move(available.topLeft())

    # Calibration --------------------------------------------------------------
    def stored_calibration(self, key):
        value = self.settings.value(setting_name(key), '')
        try:
            saved_key, mapping, mean = str(value).split(';')
            parsed = parse_mapping(mapping)
            return (parsed, float(mean)) if saved_key == key and parsed else None
        except ValueError:
            return None

    def send_calibrations(self):
        self.settings.beginGroup('calibration')
        names = self.settings.childKeys()
        self.settings.endGroup()
        for name in names:
            value = str(self.settings.value('calibration/' + name, ''))
            key = value.split(';', 1)[0]
            stored = self.stored_calibration(key)
            if stored:
                self.receiver.send(f'mapping {key} {format_mapping(stored[0])}')

    def calibrate(self):
        session, display = self.state.get('session'), self.active_display
        if not session or display is None or self.calibrator is not None:
            return
        screen = self.screen_for(display)
        if screen is None:
            self.notify('无法定位投屏屏幕，请先在「目标屏幕」中指定。', True)
            return
        window = CalibrationWindow(screen, session['key'], (session['displayWidth'], session['displayHeight']))
        window.finished.connect(self.calibration_finished)
        self.calibrator = window
        self.receiver.send('calibrate begin')
        window.show()
        window.raise_()
        window.activateWindow()
        self.refresh()

    def calibration_point(self, item):
        if self.calibrator is not None:
            self.calibrator.add_point(float(item.get('u', 0)), float(item.get('v', 0)), item.get('key', ''))

    def calibration_finished(self, result):
        self.calibrator = None
        self.receiver.send('calibrate end')
        if result:
            key = result['key']
            self.settings.setValue(setting_name(key), f"{key};{format_mapping(result['mapping'])};{result['mean']:.2f}")
            self.receiver.send(f"mapping {key} {format_mapping(result['mapping'])}")
            self.notify(f"画面校准完成：平均偏差 {result['mean']:.1f} px，验证偏差 {result['check']:.1f} px。")
        else:
            self.notify('已退出画面校准，沿用原来的映射。')

    def clear_calibration(self):
        session = self.state.get('session')
        if not session:
            return
        key = session['key']
        self.settings.remove(setting_name(key))
        self.receiver.send(f'mapping {key} none')
        self.notify('已清除校准，改用按平板屏幕自动适配。')

    # USB ----------------------------------------------------------------------
    def adb_path(self):
        return verified_adb(BRIDGE / 'platform-tools') or verified_adb(managed_directory()) or find_adb()

    def refresh_adb(self):
        adb = self.adb_path()
        if adb is None:
            message = 'ADB 会在安装时自动准备'
        elif adb.parent == BRIDGE / 'platform-tools':
            message = '使用工具箱自带的 ADB；USB 通道和配对码自动维护'
        else:
            message = '使用本机 ADB；USB 通道和配对码自动维护'
        self.adb_info.setText(message)
        self.adb_info.setToolTip(str(adb) if adb else '')

    def choose_device_preference(self):
        serial = self.device_picker.currentData()
        if serial:
            self.link.prefer(serial)

    def repair(self):
        if not self.receiver.ready:
            self.start_receiver()
            return
        self.receiver.send('unlock')
        if not self.link.running and self.auto_usb:
            self.link.start(self.pairing_code)
        self.link.repair()
        self.notify('正在重新检查 USB 通道并下发配对码…')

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

    def install(self):
        if self.is_busy():
            return
        missing = self.missing(APK, RECEIVER)
        if missing:
            self.finish(missing, True)
            return
        self.start_receiver(self.prepare_install)

    def prepare_install(self):
        adb = self.adb_path()
        if adb is None:
            self.set_busy(True)
            self.message('正在下载并准备 ADB，完成后继续安装…')
            job = self.adb_setup = AdbSetup(self)
            job.prepared.connect(self.check_devices)
            job.failed.connect(lambda error: self.finish(error, True))
            job.finished.connect(self.adb_setup_finished)
            job.start()
            return
        self.check_devices(adb)

    def adb_setup_finished(self):
        job, self.adb_setup = self.adb_setup, None
        job.deleteLater()
        self.refresh_adb()

    def check_devices(self, adb):
        self.set_busy(True)
        self.link.pause()
        self.message('正在检查 USB 设备…')
        self.run(adb, ['devices', '-l'], partial(self.choose_device, adb))

    def choose_device(self, adb, code, output):
        if code != 0:
            self.append_event(output[-6000:])
            self.tabs.setCurrentIndex(1)
            self.finish('ADB 无法读取设备列表。请检查 USB 连接后重试。', True)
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
        serials = [serial for serial, _ in ready]
        serial = self.link.preferred if self.link.preferred in serials else ready[0][0]
        if len(ready) > 1 and self.link.preferred not in serials:
            labels = [f'{model} · {key}' if model else key for key, model in ready]
            label, accepted = QInputDialog.getItem(self, '选择平板', '请选择要安装的 USB 设备', labels, 0, False)
            if not accepted:
                self.finish('已取消安装。')
                return
            serial = ready[labels.index(label)][0]
        self.link.preferred = serial
        self.install_apk(adb, serial)

    def install_apk(self, adb, serial, retried=False):
        self.message('正在安装标注助手，请留意平板上的确认提示…')
        self.run(adb, ['-s', serial, 'install', '-r', str(BRIDGE / APK)],
                 partial(self.installed, adb, serial, retried), 300000)

    def installed(self, adb, serial, retried, code, output):
        if output:
            self.append_event(output[-3000:])
        if not retried and ('INSTALL_FAILED_UPDATE_INCOMPATIBLE' in output or 'signatures do not match' in output):
            answer = QMessageBox.question(
                self, '需要卸载旧版标注助手',
                '平板上的标注助手由旧的签名构建，无法直接覆盖安装。\n\n'
                '卸载后重新安装只会清除平板上的配对码、按钮映射等设置，新的配对码会通过 USB 自动下发。是否继续？')
            if answer != QMessageBox.StandardButton.Yes:
                self.finish('已取消安装。旧版标注助手保持不变。')
                return
            self.message('正在卸载旧版标注助手…')
            self.run(adb, ['-s', serial, 'uninstall', PACKAGE], partial(self.uninstalled, adb, serial))
            return
        if code != 0 or 'Success' not in output:
            self.tabs.setCurrentIndex(1)
            self.finish('安装失败。请查看连接诊断中的 ADB 输出和平板提示。', True)
            return
        self.message('安装完成，正在检查平板当前画面…')
        self.run(adb, ['-s', serial, 'shell', 'dumpsys', 'window'], partial(self.focus_checked, adb, serial))

    def focus_checked(self, adb, serial, code, output):
        # Opening the helper sends spacedesk to the background, where it can lose its stream and then keep
        # showing the last frame. A spacedesk session in front stays there; the user opens the helper.
        if code == 0 and spacedesk_in_front(output):
            self.finish(f'已安装标注助手 {APK_VERSION}。平板仍显示 spacedesk 画面；需要接管时在平板打开「标注助手」，'
                        '点「启动透明画布接管」。')
            return
        self.message('安装完成，正在打开平板上的标注助手…')
        self.run(adb, ['-s', serial, 'shell', 'am', 'start', '-n', PACKAGE + '/.MainActivity'], self.opened)

    def uninstalled(self, adb, serial, code, output):
        if output:
            self.append_event(output[-2000:])
        if code != 0 or 'Success' not in output:
            self.finish('卸载旧版标注助手失败，请在平板上手动卸载后重试。', True)
            return
        self.install_apk(adb, serial, retried=True)

    def opened(self, code, output):
        if output:
            self.append_event(output[-2000:])
        self.finish(f'已安装标注助手 {APK_VERSION}。USB 通道和配对码会自动完成。')

    def save_apk(self):
        missing = self.missing(APK)
        if missing:
            self.notify(missing, True)
            return
        path, _ = QFileDialog.getSaveFileName(self, '保存标注助手 APK', f'标注助手-{APK_VERSION}.apk', 'Android APK (*.apk)')
        if path:
            target = Path(path)
            if not target.suffix:
                target = target.with_suffix('.apk')
            try:
                shutil.copyfile(BRIDGE / APK, target)
            except OSError as exc:
                self.notify(f'无法保存 APK：{exc}', True)
            else:
                self.notify(f'已保存 APK：{target}')

    # Diagnostics --------------------------------------------------------------
    def append_event(self, text):
        self.details.appendPlainText(text)

    def copy_diagnostics(self):
        link = self.link.snapshot()
        lines = [
            '下一步：' + self.status.text(),
            *[f'{index}. {title}：{step.detail.text()}' for index, (title, step) in enumerate(zip(STEP_TITLES, self.steps), 1)],
            self.connection.text(),
            f"USB：设备 {link['serial'] or '—'} · 版本 {link['app_version']} · 通道 {'正常' if link['reverse_ok'] else '未建立'}"
            f" · 配对 {'已确认' if link['paired'] else '未确认'} · ADB 冲突 {'是' if link['adb_conflict'] else '否'}",
            self.report.toPlainText(),
        ]
        QApplication.clipboard().setText('\n'.join(lines))
        self.notify('已复制连接诊断（不含配对码）。')


class InputSurface(QFrame):
    """End-to-end check: tap the target on the tablet and see where Windows delivered the click."""

    def __init__(self, results):
        super().__init__()
        self.results = results
        self.setObjectName('PreviewFrame')
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumHeight(160)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)
        self.setStyleSheet('QFrame#PreviewFrame { background: #ffffff; border: 1px solid #d1dae5; border-radius: 6px; }')
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        self.feedback = QLabel()
        self.feedback.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.feedback.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout.addWidget(self.feedback)
        self.target = (0.5, 0.55)
        self.press = None
        self.reset()

    def reset(self):
        self.counts = [0, 0, 0, 0]
        self.offsets = []
        self.press = None
        self.target = (0.5, 0.55)
        self.update_counts('用平板点击圆形目标的中心，也可测试拖动、右键、滚轮和快捷键')
        self.update()

    def update_counts(self, detail):
        down, up, keys, wheels = self.counts
        text = f'按下 {down}　抬起 {up}　按键 {keys}　滚轮 {wheels}'
        if self.offsets:
            text += f'　平均落点偏差 {sum(self.offsets) / len(self.offsets):.0f} px（{len(self.offsets)} 次）'
        self.results.setText(text)
        self.feedback.setText(detail)

    def target_point(self):
        return QPointF(self.target[0] * self.width(), self.target[1] * self.height())

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        point = self.target_point()
        painter.setPen(QPen(QColor('#b5531c'), 2))
        painter.drawEllipse(point, 18, 18)
        painter.drawLine(QPointF(point.x() - 26, point.y()), QPointF(point.x() + 26, point.y()))
        painter.drawLine(QPointF(point.x(), point.y() - 26), QPointF(point.x(), point.y() + 26))
        if self.press is not None:
            painter.setPen(QPen(QColor('#2f8f5b'), 2))
            painter.drawEllipse(self.press, 5, 5)
        painter.end()

    def mousePressEvent(self, event):
        self.setFocus()
        self.counts[0] += 1
        position = event.position()
        target = self.target_point()
        offset = math.hypot(position.x() - target.x(), position.y() - target.y()) * self.devicePixelRatioF()
        self.press = position
        detail = f'{event.button().name} · 按下'
        if event.button() == Qt.MouseButton.LeftButton:
            self.offsets.append(offset)
            detail += f' · 距目标中心 {offset:.0f} px'
            self.target = (random.uniform(0.12, 0.88), random.uniform(0.3, 0.85))
        self.update_counts(detail)
        self.update()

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
