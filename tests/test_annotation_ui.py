import json
from pathlib import Path
import socket
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox

from annotation_calibration import (CHECK, TARGETS, CalibrationWindow, apply_affine, format_mapping, parse_mapping,
                                    residuals, solve_affine)
from annotation_link import (TabletLink, installed_version, pair_acknowledged, reverse_ready, server_restarted,
                             usb_devices)
from annotation_receiver import AnnotationReceiver
from annotation_ui import (APK_VERSION_CODE, BRIDGE, RECEIVER, AnnotationPage, chain_states, next_step,
                           spacedesk_in_front)


DEVICES = 'List of devices attached\nPAD1 device usb:1-1 product:pad model:Pad_7 device:pad transport_id:3\n'
REVERSED = 'UsbFfs tcp:18765 tcp:18765\nUsbFfs tcp:18767 tcp:18767\n'
PAIRED = ('Broadcasting: Intent { act=cn.field.penbridge.PAIR flg=0x10000020 cmp=cn.field.penbridge/.PairReceiver (has extras) }\n'
          'Broadcast completed: result=1, data="ok 13"\n')


class ScriptedLink(TabletLink):
    """Runs the supervisor steps synchronously against scripted adb output."""

    def __init__(self, answer):
        super().__init__(lambda: Path('adb.exe'), APK_VERSION_CODE)
        self.answer = answer
        self.calls = []

    def _run(self, arguments, callback, timeout=None):
        self.calls.append(arguments)
        callback(*self.answer(arguments))


def tablet(devices=DEVICES, version=APK_VERSION_CODE, reverse=REVERSED, pair=PAIRED):
    state = {'reverse': reverse}

    def answer(arguments):
        if arguments[:2] == ['devices', '-l']:
            return 0, devices
        command = arguments[2:]
        if command[:3] == ['shell', 'pm', 'list']:
            return 0, f'package:cn.field.penbridge versionCode:{version}\n' if version else ''
        if command == ['reverse', '--list']:
            return 0, state['reverse']
        if command[0] == 'reverse':
            state['reverse'] = REVERSED
            return 0, ''
        if command[:3] == ['shell', 'am', 'broadcast']:
            return 0, pair
        raise AssertionError(arguments)
    return answer


class LinkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_output_parsers(self):
        listing = ('List of devices attached\nemulator-5554 device model:Emulator\n192.0.2.1:5555 device\n'
                   'adb-tablet._adb-tls-connect._tcp. device\nPAD1 unauthorized\nPAD2 device model:Pad_7 transport_id:2\n')
        self.assertEqual(usb_devices(listing), {'PAD1': ('unauthorized', ''), 'PAD2': ('device', 'Pad 7')})
        self.assertTrue(reverse_ready(REVERSED))
        self.assertFalse(reverse_ready('UsbFfs tcp:18765 tcp:18765\n'))
        self.assertEqual(installed_version('package:cn.field.penbridge versionCode:12\n'), 12)
        self.assertEqual(installed_version(''), 0)
        self.assertTrue(pair_acknowledged(PAIRED))
        self.assertFalse(pair_acknowledged('Broadcast completed: result=0\n'))
        self.assertTrue(server_restarted('* daemon not running; starting now at tcp:5037\n* daemon started successfully\n'))

    def test_repairs_ports_and_delivers_the_pairing_code(self):
        link = ScriptedLink(tablet(reverse=''))
        link.start('12345678')
        try:
            self.assertEqual(link.problem, '')
            self.assertTrue(link.paired and link.reverse_ok)
            self.assertEqual((link.serial, link.model, link.app_version), ('PAD1', 'Pad 7', APK_VERSION_CODE))
            commands = [call[2:] for call in link.calls[1:]]
            self.assertIn(['reverse', 'tcp:18765', 'tcp:18765'], commands)
            self.assertIn(['reverse', 'tcp:18767', 'tcp:18767'], commands)
            broadcast = next(command for command in commands if command[:3] == ['shell', 'am', 'broadcast'])
            self.assertEqual(broadcast[-2:], ['token', '12345678'])
            self.assertIn('cn.field.penbridge/.PairReceiver', broadcast)
            # A healthy tick only lists the ports; pairing is not repeated within 30 s.
            link.calls.clear()
            link.tick()
            self.assertEqual([call[2:] if call[0] == '-s' else call for call in link.calls],
                             [['devices', '-l'], ['reverse', '--list']])
            link.paired_at -= 31
            link.tick()
            self.assertTrue(any(call[2:5] == ['shell', 'am', 'broadcast'] for call in link.calls))
        finally:
            link.stop()

    def test_reports_each_usb_problem(self):
        cases = [
            (tablet(devices='List of devices attached\n'), 'none'),
            (tablet(devices='PAD1 unauthorized\n'), 'unauthorized'),
            (tablet(devices='PAD1 offline\n'), 'offline'),
            (tablet(devices=DEVICES + 'PAD2 device model:Other\n'), 'multiple'),
            (tablet(version=0), 'app_missing'),
            (tablet(version=APK_VERSION_CODE - 1), 'app_outdated'),
            (tablet(pair='Broadcast completed: result=0\n'), 'pair_failed'),
        ]
        for answer, problem in cases:
            link = ScriptedLink(answer)
            link.start('12345678')
            try:
                self.assertEqual(link.problem, problem)
                self.assertFalse(link.paired)
            finally:
                link.stop()

    def test_preferred_tablet_and_server_restarts(self):
        restarted = '* daemon not running; starting now at tcp:5037\n* daemon started successfully\n'
        link = ScriptedLink(tablet(devices=restarted + DEVICES + 'PAD2 device model:Other\n'))
        link.preferred = 'PAD2'
        link.start('12345678')
        try:
            self.assertEqual((link.serial, link.problem), ('PAD2', ''))
            link.tick()
            self.assertTrue(link.adb_conflict)
        finally:
            link.stop()


class GuidanceTests(unittest.TestCase):
    def test_next_step_names_one_action_per_state(self):
        link = {'running': True, 'checked': True, 'serial': 'PAD1', 'model': 'Pad 7', 'app_version': APK_VERSION_CODE,
                'reverse_ok': True, 'paired': True, 'problem': '', 'adb_conflict': False, 'devices': {}}
        self.assertTrue(next_step(False, link, {}, 'auto')[1])
        self.assertIn('启动透明画布接管', next_step(True, link, {}, 'auto')[0])
        self.assertIn('允许 USB 调试', next_step(True, {**link, 'problem': 'unauthorized'}, {}, 'auto')[0])
        self.assertIn('安装标注助手', next_step(True, {**link, 'problem': 'app_missing'}, {}, 'auto')[0])
        self.assertIn('不同版本的 ADB', next_step(True, {**link, 'adb_conflict': True}, {}, 'auto')[0])
        session = {'session': {'mapping': 'fit', 'displayWidth': 1920, 'displayHeight': 1080, 'reason': 'spacedesk 屏幕'}}
        text, problem = next_step(True, link, {**session, 'control': True}, 'auto')
        self.assertIn('已就绪', text)
        self.assertFalse(problem)
        self.assertTrue(next_step(True, link, session, 'observe')[1])
        denied = {'denial': {'reason': 'display', 'message': '检测到多块屏幕。', 'age': 500, 'count': 1}}
        self.assertIn('无法确定投屏屏幕', next_step(True, link, denied, 'auto')[0])
        self.assertIn('旧的配对码', next_step(True, link, {'denial': {'reason': 'token', 'age': 100}}, 'auto')[0])
        stale = {'denial': {'reason': 'token', 'age': 60000}}
        self.assertNotIn('旧的配对码', next_step(True, link, stale, 'auto')[0])

    def test_spacedesk_viewer_state_is_explained(self):
        link = {'running': True, 'checked': True, 'serial': 'PAD1', 'model': 'Pad 7', 'app_version': APK_VERSION_CODE,
                'reverse_ok': True, 'paired': True, 'problem': '', 'adb_conflict': False, 'devices': {}}
        session = {'session': {'mapping': 'fit', 'displayWidth': 2560, 'displayHeight': 1440, 'reason': '主屏幕'}}
        text, problem = next_step(True, link, {**session, 'spacedesk': 'lost'}, 'auto')
        self.assertIn('spacedesk 已断开', text)
        self.assertIn('恢复接管', text)
        self.assertTrue(problem)
        text, problem = next_step(True, link, {**session, 'spacedesk': 'off', 'control': True}, 'auto')
        self.assertIn('未检测到 spacedesk', text)
        self.assertTrue(problem)
        self.assertIn('已就绪', next_step(True, link, {**session, 'spacedesk': 'on', 'control': True}, 'auto')[0])
        self.assertIn('spacedesk 已断开', next_step(True, link, {'spacedesk': 'lost'}, 'auto')[0])
        self.assertIn('先在平板用 spacedesk 连接电脑', next_step(True, link, {'spacedesk': 'off'}, 'auto')[0])

        steps = chain_states(True, link, {**session, 'spacedesk': 'lost'}, 'auto')
        self.assertEqual(steps[-1], ('error', 'spacedesk 已断开，暂停执行'))
        self.assertEqual(chain_states(True, link, {'spacedesk': 'off'}, 'auto')[4], ('wait', '等待 spacedesk 连接'))

    def test_chain_marks_each_stage(self):
        link = {'running': True, 'checked': True, 'serial': 'PAD1', 'model': 'Pad 7', 'app_version': APK_VERSION_CODE,
                'reverse_ok': True, 'paired': True, 'problem': '', 'adb_conflict': False}
        levels = [level for level, _ in chain_states(True, link, {}, 'auto')]
        self.assertEqual(levels, ['ok', 'ok', 'ok', 'ok', 'wait', 'wait'])
        session = {'session': {'displayWidth': 1920, 'displayHeight': 1080, 'reason': 'x'}, 'control': True}
        self.assertEqual([level for level, _ in chain_states(True, link, session, 'auto')][-2:], ['ok', 'ok'])
        self.assertEqual(chain_states(True, link, session, 'observe')[-1][0], 'off')
        missing = chain_states(True, {**link, 'problem': 'app_missing'}, {}, 'auto')
        self.assertEqual(missing[2][0], 'error')
        self.assertEqual(chain_states(False, link, {}, 'auto')[0][0], 'error')


class CalibrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_affine_fit_recovers_letterbox_and_offset(self):
        truth = (1.0, 0.0, 0.0, 0.0, 1.0 / 0.9, -0.05 / 0.9)  # 5 % bars at top and bottom
        inverse = lambda x, y: (x, y * 0.9 + 0.05)
        pairs = [(inverse(*target), target) for target in TARGETS]
        mapping = solve_affine(pairs)
        for got, expected in zip(mapping, truth):
            self.assertAlmostEqual(got, expected, places=6)
        self.assertLess(max(residuals(mapping, pairs, 1920, 1080)), 1e-6)
        self.assertEqual(parse_mapping(format_mapping(mapping)), tuple(round(v, 6) for v in mapping))
        with self.assertRaises(ValueError):
            solve_affine([((0.5, 0.5), target) for target in TARGETS])
        self.assertIsNone(parse_mapping('0 0 0 0 0 0'))
        self.assertIsNone(parse_mapping('1 0 nan 0 1 0'))

    def test_window_collects_targets_then_verifies(self):
        screen = QApplication.primaryScreen()
        window = CalibrationWindow(screen, 'raw:3200x2000>1920x1080', (1920, 1080))
        results = []
        window.finished.connect(results.append)
        inverse = lambda x, y: (x * 0.98 + 0.01, y * 0.9 + 0.05)
        for target in TARGETS:
            window.add_point(*inverse(*target), 'raw:3200x2000>1920x1080')
        self.assertEqual(window.stage, 'check')
        window.add_point(*inverse(*CHECK), 'raw:3200x2000>1920x1080')
        self.assertEqual(window.stage, 'done')
        window.close()
        self.assertEqual(len(results), 1)
        self.assertLess(results[0]['check'], 1)
        x, y = apply_affine(results[0]['mapping'], *inverse(0.7, 0.2))
        self.assertAlmostEqual(x, 0.7, places=6)
        self.assertAlmostEqual(y, 0.2, places=6)

    def test_window_rejects_a_mis_tap(self):
        window = CalibrationWindow(QApplication.primaryScreen(), 'k', (1920, 1080))
        for index, target in enumerate(TARGETS):
            window.add_point(*(target if index else (0.9, 0.9)), 'k')
        self.assertEqual(window.stage, 'collect')
        self.assertEqual(window.pairs, [])
        self.assertTrue(window.note)
        window.close()


class PageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def page(self):
        page = AnnotationPage()
        page.auto_usb = False
        return page

    def test_device_selection_messages(self):
        page = self.page()
        page.choose_device(Path('adb.exe'), 0, 'List of devices attached\n')
        self.assertIn('未检测到', page.status.text())
        page.choose_device(Path('adb.exe'), 0, 'PAD1 unauthorized\n')
        self.assertIn('尚未授权', page.status.text())

    def test_install_uses_selected_tablet_and_handles_old_signature(self):
        page = self.page()
        adb = Path('Platform Tools/adb.exe')
        commands = []
        outputs = iter(['Failure [INSTALL_FAILED_UPDATE_INCOMPATIBLE: signatures do not match]', 'Success', 'Success',
                        '  mCurrentFocus=Window{51c u0 com.android.launcher3/com.android.launcher3.Launcher}',
                        'Starting: Intent { cmp=cn.field.penbridge/.MainActivity }'])

        def run(program, arguments, callback, timeout=15000):
            self.assertEqual(program, adb)
            commands.append(arguments)
            callback(0, next(outputs))

        with (patch.object(QInputDialog, 'getItem', return_value=('Pad Two · PAD2', True)),
              patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes),
              patch.object(page, 'run', side_effect=run)):
            page.choose_device(adb, 0, 'PAD1 device model:Pad_One\nPAD2 device model:Pad_Two\n')
        self.assertEqual([command[:2] for command in commands], [['-s', 'PAD2']] * 5)
        self.assertEqual(commands[0][2:4], ['install', '-r'])
        self.assertEqual(commands[1][2:], ['uninstall', 'cn.field.penbridge'])
        self.assertEqual(commands[2][2:4], ['install', '-r'])
        self.assertEqual(commands[3][2:], ['shell', 'dumpsys', 'window'])
        self.assertEqual(commands[4][-1], 'cn.field.penbridge/.MainActivity')
        self.assertEqual(page.link.preferred, 'PAD2')
        self.assertIn('已安装标注助手', page.status.text())

    def test_install_leaves_a_running_spacedesk_in_front(self):
        page = self.page()
        commands = []
        focus = ('  mCurrentFocus=Window{94b3c51 u0 ph.spacedesk.beta/ph.spacedesk.httpwww.spacedesk.SAActivityDisplayUsb}\n'
                 '  mFocusedApp=ActivityRecord{74201844 u0 ph.spacedesk.beta/.SAActivityDisplayUsb t63}')
        outputs = iter(['Success', focus])

        def run(program, arguments, callback, timeout=15000):
            commands.append(arguments)
            callback(0, next(outputs))

        with patch.object(page, 'run', side_effect=run):
            page.install_apk(Path('adb.exe'), 'PAD1')
        self.assertEqual([command[2:4] for command in commands], [['install', '-r'], ['shell', 'dumpsys']])
        self.assertIn('仍显示 spacedesk', page.status.text())
        self.assertFalse(spacedesk_in_front('mCurrentFocus=Window{1 u0 cn.field.penbridge/.MainActivity}\nph.spacedesk.beta'))

    def test_declined_reinstall_keeps_old_app(self):
        page = self.page()
        commands = []

        def run(program, arguments, callback, timeout=15000):
            commands.append(arguments)
            callback(1, 'Failure [INSTALL_FAILED_UPDATE_INCOMPATIBLE]')

        with (patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.No),
              patch.object(page, 'run', side_effect=run)):
            page.choose_device(Path('adb.exe'), 0, DEVICES)
        self.assertEqual(len(commands), 1)
        self.assertIn('已取消安装', page.status.text())

    def test_input_surface_measures_offset_from_target(self):
        page = self.page()
        surface = page.surface
        surface.resize(400, 300)
        target = surface.target_point()
        event = QMouseEvent(QMouseEvent.Type.MouseButtonPress, QPointF(target.x() + 3, target.y() + 4),
                            QPointF(target.x() + 3, target.y() + 4), Qt.MouseButton.LeftButton,
                            Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        surface.mousePressEvent(event)
        self.assertEqual(len(surface.offsets), 1)
        self.assertAlmostEqual(surface.offsets[0] / surface.devicePixelRatioF(), 5, places=3)
        self.assertIn('平均落点偏差', page.results.text())


@unittest.skipUnless((BRIDGE / RECEIVER).is_file(), 'AnnotationHost.exe has not been built')
class ReceiverIntegrationTests(unittest.TestCase):
    """Real receiver over loopback TCP, observe mode only: no input reaches Windows."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def wait(self, condition, seconds=5):
        deadline = time.monotonic() + seconds
        while not condition() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        return condition()

    def test_raw_session_observe_and_calibration_capture(self):
        receiver = AnnotationReceiver(BRIDGE / RECEIVER)
        codes, states, points, stops = [], [], [], []
        receiver.paired.connect(codes.append)
        receiver.status.connect(states.append)
        receiver.calibration.connect(points.append)
        receiver.stopped.connect(stops.append)
        receiver.start()
        try:
            if not self.wait(lambda: codes or stops, 8) or not codes:
                self.skipTest('receiver could not start (ports 18765/18767 may be in use): ' + str(stops))
            receiver.send('observe')
            self.assertTrue(self.wait(lambda: states and states[-1].get('mode') == 'observe'))
            monitor = states[-1]['monitors'][0]
            receiver.send('screen ' + monitor['name'])
            with socket.create_connection(('127.0.0.1', 18767), timeout=3) as client, client.makefile('rwb') as stream:
                def ask(data):
                    stream.write((json.dumps(data) + '\n').encode())
                    stream.flush()
                    return json.loads(stream.readline())
                ready = ask({'token': codes[0], 'v': 2, 'client': 'test', 'streamMoves': True, 'autoDisplay': True,
                             'raw': True, 'screenWidth': monitor['width'], 'screenHeight': monitor['height']})
                self.assertEqual((ready['status'], ready['raw'], ready['control'], ready['mode']), ('ready', True, False, 'observe'))
                self.assertEqual(ask({'phase': 'tap', 'x': .5, 'y': .5, 'button': 'left'})['status'], 'observed')
                self.assertTrue(self.wait(lambda: states[-1].get('session') and states[-1]['session']['raw']))
                self.assertEqual(states[-1]['session']['mapping'], 'fit')
                receiver.send('calibrate begin')
                self.assertTrue(self.wait(lambda: states[-1].get('calibrating') is True))
                answer = ask({'phase': 'tap', 'x': .3, 'y': .6, 'button': 'left'})
                self.assertEqual((answer['status'], answer['calibrating']), ('calibration', True))
                self.assertTrue(self.wait(lambda: bool(points)))
                self.assertAlmostEqual(points[0]['u'], .3)
                self.assertEqual(points[0]['key'], states[-1]['session']['key'])
                receiver.send('calibrate end')
                key = states[-1]['session']['key']
                receiver.send(f'mapping {key} 1 0 0 0 1 0')
                self.assertTrue(self.wait(lambda: states[-1]['session']['mapping'] == 'calibrated'))
                wrong = socket.create_connection(('127.0.0.1', 18767), timeout=3)
                with wrong, wrong.makefile('rwb') as other:
                    other.write((json.dumps({'token': '0' * 8 if codes[0] != '0' * 8 else '1' * 8}) + '\n').encode())
                    other.flush()
                    denied = json.loads(other.readline())
                self.assertEqual((denied['status'], denied['reason']), ('denied', 'token'))
                self.assertTrue(self.wait(lambda: (states[-1].get('denial') or {}).get('reason') == 'token'))
        finally:
            receiver.stop()
        self.assertFalse(receiver.ready)


if __name__ == '__main__':
    unittest.main()
