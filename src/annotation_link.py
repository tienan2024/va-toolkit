"""USB link supervisor for the tablet: device, app version, reverse ports and pairing code.

While the receiver runs, every tick checks the authorized USB tablet, re-creates the two
`adb reverse` ports when they are missing (cable replugged, tablet rebooted, adb server restarted)
and delivers the session pairing code to the tablet app over ADB. The app confirms delivery
through the broadcast result, so the toolbox knows the tablet holds the current code.
"""
from collections import deque
import re
import time

from PySide6.QtCore import QObject, QProcess, QTimer, Signal


PACKAGE = 'cn.field.penbridge'
PAIR_RECEIVER = PACKAGE + '/.PairReceiver'
PAIR_ACTION = PACKAGE + '.PAIR'
PORTS = (18765, 18767)
# FLAG_RECEIVER_FOREGROUND | FLAG_INCLUDE_STOPPED_PACKAGES: deliver at once, even before the app ran.
BROADCAST_FLAGS = '0x10000020'

PROBLEMS = {
    'adb_missing': 'ADB 未就绪',
    'adb_failed': 'ADB 无法读取设备',
    'none': '未检测到 USB 平板',
    'unauthorized': '平板尚未允许 USB 调试',
    'offline': '平板 ADB 离线',
    'multiple': '检测到多台平板',
    'app_missing': '平板未安装标注助手',
    'app_outdated': '平板上的标注助手需要更新',
    'reverse_failed': 'USB 通道建立失败',
    'pair_failed': '平板未确认配对码',
}


def usb_devices(output):
    """Parse `adb devices -l`; keep physical USB devices only."""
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


def reverse_ready(output):
    rules = {tuple(line.split()[-2:]) for line in output.splitlines() if len(line.split()) >= 2}
    return all((f'tcp:{port}', f'tcp:{port}') in rules for port in PORTS)


def installed_version(output):
    match = re.search(r'^package:cn\.field\.penbridge\s+versionCode:(\d+)', output, re.MULTILINE)
    return int(match[1]) if match else 0


def pair_acknowledged(output):
    """`am broadcast` prints the result code; PairReceiver sets 1 after storing the code."""
    match = re.search(r'Broadcast completed: result=(-?\d+)', output)
    return match is not None and match[1] == '1'


def server_restarted(output):
    return ('daemon not running' in output or 'daemon started successfully' in output
            or "doesn't match this client" in output)


class TabletLink(QObject):
    changed = Signal()
    event = Signal(str)

    INTERVAL = 2000
    STEP_TIMEOUT = 8000
    REPAIR_AFTER = 30

    def __init__(self, adb_path, required_version, parent=None):
        super().__init__(parent)
        self.adb_path = adb_path
        self.required_version = required_version
        self.process = QProcess(self)
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.process.finished.connect(self._finished)
        self.process.errorOccurred.connect(self._error)
        self.step_timer = QTimer(self, singleShot=True)
        self.step_timer.timeout.connect(self.process.kill)
        self.timer = QTimer(self, interval=self.INTERVAL)
        self.timer.timeout.connect(self.tick)
        self.callback = None
        self.token = ''
        self.preferred = ''
        self.paused = False
        self.restarts = deque(maxlen=8)
        self.reset()

    # State -----------------------------------------------------------------
    def reset(self):
        self.adb = None
        self.devices = {}
        self.serial = ''
        self.model = ''
        self.app_version = None
        self.reverse_ok = False
        self.paired_token = ''
        self.paired_at = 0.0
        self.problem = ''
        self.checked = False

    @property
    def running(self):
        return self.timer.isActive()

    @property
    def paired(self):
        return bool(self.token) and self.paired_token == self.token

    @property
    def adb_conflict(self):
        """Another adb version keeps restarting the server, which drops the reverse ports."""
        now = time.monotonic()
        return sum(1 for moment in self.restarts if now - moment < 90) >= 2

    def snapshot(self):
        return {
            'running': self.running, 'checked': self.checked, 'serial': self.serial, 'model': self.model,
            'devices': dict(self.devices), 'app_version': self.app_version, 'reverse_ok': self.reverse_ok,
            'paired': self.paired, 'problem': self.problem, 'adb_conflict': self.adb_conflict,
        }

    # Control ---------------------------------------------------------------
    def start(self, token):
        self.token = token
        self.paired_token = ''
        self.paused = False
        self.timer.start()
        self.tick()

    def stop(self):
        self.timer.stop()
        self.callback = None
        self.step_timer.stop()
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
            self.process.waitForFinished(1000)
        self.token = ''
        self.reset()
        self.changed.emit()

    def prefer(self, serial):
        if serial != self.preferred:
            self.preferred = serial
            self.repair()

    def repair(self):
        """Forget cached results so the next tick re-checks the app, ports and pairing."""
        self.app_version = None
        self.reverse_ok = False
        self.paired_token = ''
        self.tick()

    def pause(self):
        self.paused = True

    def resume(self):
        self.paused = False
        self.repair()

    # Steps -----------------------------------------------------------------
    def tick(self):
        if not self.running or self.paused or self.process.state() != QProcess.ProcessState.NotRunning:
            return
        adb = self.adb_path()
        if adb is None:
            self._settle('adb_missing')
            return
        self.adb = adb
        self._run(['devices', '-l'], self._devices)

    def _run(self, arguments, callback, timeout=None):
        self.callback = callback
        self.step_timer.start(timeout or self.STEP_TIMEOUT)
        self.process.start(str(self.adb), arguments)

    def _finished(self, code, status):
        self.step_timer.stop()
        output = bytes(self.process.readAllStandardOutput()).decode('utf-8', errors='replace')
        callback, self.callback = self.callback, None
        if callback is not None and self.running:
            callback(code if status == QProcess.ExitStatus.NormalExit else -1, output)

    def _error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.step_timer.stop()
            self.callback = None
            self._settle('adb_failed')

    def _settle(self, problem):
        changed = problem != self.problem or not self.checked
        self.problem = problem
        self.checked = True
        if changed and problem:
            self.event.emit('USB：' + PROBLEMS.get(problem, problem))
        self.changed.emit()

    def _devices(self, code, output):
        if server_restarted(output):
            self.restarts.append(time.monotonic())
            self.reverse_ok = False
        if code != 0:
            self._settle('adb_failed')
            return
        self.devices = usb_devices(output)
        ready = [serial for serial, (state, _) in self.devices.items() if state == 'device']
        if self.preferred in ready:
            serial = self.preferred
        else:
            serial = ready[0] if len(ready) == 1 else ''
        if serial != self.serial:
            self.serial = serial
            self.app_version = None
            self.reverse_ok = False
            self.paired_token = ''
            if serial:
                self.event.emit('USB：已连接平板 ' + (self.devices[serial][1] or serial))
        if not serial:
            states = {state for state, _ in self.devices.values()}
            self.model = ''
            self._settle('multiple' if len(ready) > 1 else 'unauthorized' if 'unauthorized' in states
                         else 'offline' if 'offline' in states else 'none')
            return
        self.model = self.devices[serial][1]
        if self.app_version is None:
            self._run(['-s', serial, 'shell', 'pm', 'list', 'packages', '--show-versioncode', PACKAGE], self._version)
        else:
            self._check_reverse()

    def _version(self, code, output):
        if code != 0:
            self._settle('adb_failed')
            return
        self.app_version = installed_version(output)
        self._check_reverse()

    def _check_reverse(self):
        # Listed on every tick: another adb client can remove the ports without restarting the server.
        self._run(['-s', self.serial, 'reverse', '--list'], self._listed)

    def _listed(self, code, output):
        if code == 0 and reverse_ready(output):
            self.reverse_ok = True
            self._pair()
            return
        if self.reverse_ok:
            self.event.emit('USB：通道已断开，正在自动恢复')
        self.reverse_ok = False
        self._sequence([['-s', self.serial, 'reverse', f'tcp:{port}', f'tcp:{port}'] for port in PORTS]
                       + [['-s', self.serial, 'reverse', '--list']], self._repaired)

    def _sequence(self, steps, done, output=''):
        if not steps:
            done(True, output)
            return

        def next_step(code, text):
            if code != 0 or text.startswith('error:') or text.startswith('Error:'):
                done(False, text)
            else:
                self._sequence(steps[1:], done, text)
        self._run(steps[0], next_step)

    def _repaired(self, ok, output):
        self.reverse_ok = ok and reverse_ready(output)
        if not self.reverse_ok:
            self._settle('reverse_failed')
            return
        self.event.emit('USB：已建立 18765 / 18767 两条通道')
        self.paired_token = ''  # A new USB session may follow a tablet reboot; deliver the code again.
        self._pair()

    def _pair(self):
        if not self.app_version:
            self._settle('app_missing')
            return
        if self.app_version < self.required_version:
            self._settle('app_outdated')
            return
        # Deliver again every 30 s, so a code cleared on the tablet comes back without user action.
        if self.paired and time.monotonic() - self.paired_at < self.REPAIR_AFTER:
            self._settle('')
            return
        self._run(['-s', self.serial, 'shell', 'am', 'broadcast', '-a', PAIR_ACTION, '-n', PAIR_RECEIVER,
                   '-f', BROADCAST_FLAGS, '--es', 'token', self.token], self._paired)

    def _paired(self, code, output):
        if code == 0 and pair_acknowledged(output):
            if not self.paired:
                self.event.emit('USB：已向平板下发本次配对码')
            self.paired_token = self.token
            self.paired_at = time.monotonic()
            self._settle('')
        else:
            self.app_version = None  # Re-check the app next time; it may have been removed.
            self._settle('pair_failed')
