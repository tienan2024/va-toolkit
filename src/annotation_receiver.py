"""Private subprocess channel for the desktop annotation receiver."""
import json
from queue import Empty, Queue
import subprocess
from threading import Thread

from PySide6.QtCore import QObject, QTimer, Signal


def read_output(stream, messages):
    with stream:
        for line in stream:
            try:
                messages.put(json.loads(line))
            except (ValueError, UnicodeError):
                continue
    messages.put(None)


class AnnotationReceiver(QObject):
    paired = Signal(str)
    status = Signal(dict)
    event = Signal(str)
    calibration = Signal(dict)
    stopped = Signal(str)

    def __init__(self, executable, parent=None):
        super().__init__(parent)
        self.executable = executable
        self.package_probe = False
        self.probe_ports = None
        self.process = None
        self.messages = Queue()
        self.delivery = QTimer(self, interval=35)
        self.delivery.timeout.connect(self.deliver_messages)
        self.poll = QTimer(self, interval=400)
        self.poll.timeout.connect(self.request_status)
        self.deadline = QTimer(self, interval=7000, singleShot=True)
        self.deadline.timeout.connect(self.startup_timeout)
        self.failure = ''
        self.ready = False
        self.elevated = False
        self.waiting_for_status = False

    def start(self):
        if self.process is not None:
            return
        self.failure = ''
        self.messages = Queue()
        self.probe_ports = None
        command = [str(self.executable)]
        if self.package_probe:
            command.append('--package-probe')
        try:
            # .NET Framework console streams need synchronous inherited
            # handles. QProcess uses overlapped named pipes on Windows.
            self.process = subprocess.Popen(
                command, cwd=self.executable.parent, stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW,
            )
        except OSError:
            self.finished('无法启动接收服务。请检查 .NET Framework 4.x 和便携包文件。')
            return
        Thread(target=read_output, args=(self.process.stdout, self.messages), daemon=True).start()
        self.deadline.start()
        self.delivery.start()

    def send(self, command):
        if self.process is not None and self.process.poll() is None:
            try:
                self.process.stdin.write((command + '\n').encode('ascii'))
                self.process.stdin.flush()
            except (OSError, UnicodeError):
                pass  # Process exit is reported through the output reader.

    def request_status(self):
        if not self.waiting_for_status:
            self.waiting_for_status = True
            self.send('state')

    def deliver_messages(self):
        for _ in range(200):
            try:
                item = self.messages.get_nowait()
            except Empty:
                return
            if item is None:
                code = self.process.wait() if self.process is not None else 0
                self.finished(self.failure or ('接收服务意外停止。' if code else ''))
                return
            kind = item.get('type')
            if kind == 'ready':
                if self.package_probe:
                    self.probe_ports = (item['bridgePort'], item['capturePort'])
                self.deadline.stop()
                self.ready = True
                self.elevated = bool(item.get('elevated'))
                self.poll.start()
                self.request_status()
                self.paired.emit(item['code'])
            elif kind == 'event':
                self.event.emit(item['message'])
            elif kind == 'state':
                self.waiting_for_status = False
                self.status.emit(item)
            elif kind == 'calibration':
                self.calibration.emit(item)
            elif kind == 'error':
                self.failure = item['message']

    def startup_timeout(self):
        self.failure = '接收服务启动超时，请重试。'
        self.stop()

    def finished(self, error):
        self.delivery.stop()
        self.poll.stop()
        self.deadline.stop()
        self.ready = False
        self.waiting_for_status = False
        process, self.process = self.process, None
        if process is not None:
            try:
                process.stdin.close()
            except OSError:
                pass
        self.stopped.emit(error)

    def stop(self):
        process = self.process
        if process is None:
            return
        self.send('stop')
        try:
            process.stdin.close()
        except OSError:
            pass
        try:
            process.wait(timeout=1.5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        self.finished(self.failure)
