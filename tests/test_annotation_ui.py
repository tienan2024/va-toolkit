from pathlib import Path
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QInputDialog

from annotation_ui import AnnotationPage, usb_devices


class AnnotationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_usb_device_states_and_filtering(self):
        listing = (
            'List of devices attached\n'
            'emulator-5554 device model:Emulator\n'
            '192.0.2.1:5555 device\n'
            'adb-tablet._adb-tls-connect._tcp. device\n'
            'PAD1 unauthorized\n'
            'PAD2 device model:Pad_7 transport_id:2\n'
        )
        self.assertEqual(usb_devices(listing), {'PAD1': ('unauthorized', ''), 'PAD2': ('device', 'Pad 7')})
        page = AnnotationPage()
        page.choose_device(Path('adb.exe'), True, 0, 'List of devices attached\n')
        self.assertIn('未检测到', page.status.text())
        page.choose_device(Path('adb.exe'), True, 0, 'PAD1 unauthorized\n')
        self.assertIn('尚未授权', page.status.text())

    def test_install_and_reverse_use_the_selected_tablet(self):
        page = AnnotationPage()
        adb = Path('Platform Tools/adb.exe')
        listing = 'PAD1 device model:Pad_One\nPAD2 device model:Pad_Two\n'
        commands = []

        def run(program, arguments, callback, timeout):
            self.assertEqual(program, adb)
            commands.append(arguments)
            output = 'usb tcp:18765 tcp:18765\nusb tcp:18767 tcp:18767' if arguments[-1] == '--list' else ''
            callback(0, output)

        with (
            patch.object(QInputDialog, 'getItem', return_value=('Pad Two · PAD2', True)),
            patch.object(page, 'start_receiver', side_effect=lambda callback: callback()),
            patch.object(page, 'run', side_effect=run),
        ):
            page.choose_device(adb, True, 0, listing)
        self.assertEqual([command[:2] for command in commands], [['-s', 'PAD2']] * 5)
        self.assertEqual(commands[0][2:4], ['install', '-r'])
        self.assertEqual(commands[1][2:], ['reverse', 'tcp:18765', 'tcp:18765'])
        self.assertEqual(commands[2][2:], ['reverse', 'tcp:18767', 'tcp:18767'])
        self.assertEqual(commands[3][2:], ['reverse', '--list'])
        self.assertEqual(commands[4][-1], 'cn.field.penbridge/.MainActivity')


if __name__ == '__main__':
    unittest.main()
