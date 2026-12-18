from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock

from PySide6.QtWidgets import QApplication, QMainWindow

from toolbox import ToolboxWindow
from update_service import EXE, LEGACY_EXE, preferred_executable
from update_ui import UpdateController


def test_legacy_alias_redirects_to_va_only_in_the_active_install():
    with TemporaryDirectory() as folder:
        root = Path(folder)
        active = root / '8.0.3'
        (active / '_internal').mkdir(parents=True)
        legacy, va = active / LEGACY_EXE, active / EXE
        legacy.touch()
        va.touch()
        (root / 'active').write_text(active.name, encoding='ascii')
        assert preferred_executable('7.22.13', root) == va
        assert preferred_executable(active.name, root, current_path=legacy) == va
        assert preferred_executable(active.name, root, current_path=va) is None
        assert preferred_executable(active.name, root, current_path=root / LEGACY_EXE) is None
        va.unlink()
        assert preferred_executable(active.name, root, current_path=legacy) is None
        assert preferred_executable('7.22.13', root) == legacy


class ProbeWindow(QMainWindow):
    closeEvent = ToolboxWindow.closeEvent

    def __init__(self):
        super().__init__()
        self.updates = UpdateController(self)
        self.model_updates = SimpleNamespace(transferring=False)
        self.station = SimpleNamespace(is_busy=Mock(return_value=False), notify=Mock())
        for name in ('converter', 'defect', 'script', 'camera', 'annotation'):
            setattr(self, name, SimpleNamespace(is_busy=Mock(return_value=False)))
        self.camera.io_worker = None
        self.annotation.receiver = SimpleNamespace(stop=Mock())
        self.script.variables = SimpleNamespace(clear_session_password=Mock())
        self.shipping = SimpleNamespace(flush_draft=Mock())
        self.select_page = Mock()
        self.confirm_close = Mock(return_value=True)


def test_restart_after_install_respects_guards_and_launch_failure(monkeypatch):
    app = QApplication.instance() or QApplication([])
    window = ProbeWindow()
    window.show()
    update = window.updates
    update.settings_open = True
    exe = Path('8.0.3') / EXE
    start = Mock()
    warning = Mock()
    monkeypatch.setattr('update_ui.start_executable', start)
    monkeypatch.setattr('update_ui.preferred_executable', lambda _: exe)
    monkeypatch.setattr('update_ui.QMessageBox.warning', warning)
    update.busy = True
    update.phase = 'downloading'
    update.restart()
    start.assert_not_called()
    assert not window.close()
    update.queue.put(('installed', exe))
    update._drain()
    assert update.can_restart()
    start.assert_not_called()
    window.model_updates.transferring = True
    update.restart()
    start.assert_not_called()
    assert window.isVisible() and not window.close()
    window.model_updates.transferring = False
    window.station.is_busy.return_value = True
    update.restart()
    start.assert_not_called()
    assert window.isVisible()
    window.station.is_busy.return_value = False
    window.confirm_close.return_value = False
    update.restart()
    start.assert_not_called()
    window.shipping.flush_draft.assert_not_called()
    assert window.isVisible() and not update.restart_requested
    window.confirm_close.return_value = True
    start.side_effect = OSError('test launch failure')
    update.restart()
    warning.assert_called_once()
    assert window.isVisible() and update.can_restart()
    window.shipping.flush_draft.assert_not_called()
    start.side_effect = None
    start.reset_mock()
    update.restart()
    start.assert_called_once_with(exe)
    window.shipping.flush_draft.assert_called_once()
    assert not window.isVisible()
    app.processEvents()
