# Build from this checked-in specification so host PATH cannot shadow Windows ICU.
from pathlib import Path
import os

project = Path(SPECPATH).parent
annotation = project / 'annotation_bridge'
system_icu = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32' / 'icuuc.dll'
if not system_icu.is_file():
    raise RuntimeError('This portable build requires Windows system ICU (Windows 10/11).')

a = Analysis(
    [str(project / 'src' / 'launcher.py')],
    pathex=[str(project / 'src')],
    binaries=[],
    datas=[(str(project / 'assets' / 'glue_worker.py'), 'assets'),
           (str(project / 'assets' / 'app.ico'), 'assets'), (str(project / 'legacy' / 'vt-engine.exe'), 'legacy'),
           (str(project / 'legacy' / 'README.md'), 'legacy'),
           (str(project / 'legacy' / 'provenance.json'), 'legacy'),
           (str(project / 'assets' / 'check.svg'), 'assets'),
           (str(project / 'assets' / 'guide.png'), 'assets'),
           (str(project / 'skills' / 'va-toolkit'), 'skills/va-toolkit'),
           (str(project / 'assets' / 'chevron-down.svg'), 'assets'),
           (str(project / 'assets' / 'plus.svg'), 'assets'),
           (str(project / 'assets' / 'minus.svg'), 'assets'),
           (str(project / 'assets' / 'camera-reference-cl024-91gm.json'), 'assets'),
           (str(project / 'assets' / 'shipping-catalog.json'), 'assets'),
           (str(project / 'vm_bridge' / 'SolScriptHost.cs'), 'vm_bridge'),
           (str(annotation / 'XiaomiPenBridge.apk'), 'annotation_bridge'),
           (str(annotation / 'SHA256SUMS.txt'), 'annotation_bridge'),
           (str(annotation / 'README.md'), 'annotation_bridge'),
           (str(annotation / 'docs'), 'annotation_bridge/docs'),
           (str(annotation / 'platform-tools'), 'annotation_bridge/platform-tools'),
           (str(annotation / 'windows' / 'AnnotationHost.exe'), 'annotation_bridge/windows')],
    hiddenimports=[],
    hookspath=[],
    runtime_hooks=[],
    excludes=['torch', 'cv2', 'matplotlib', 'tkinter',
              'MvCameraControl_class','CameraParams_header','CameraParams_const','PixelType_header','MvErrorDefine_const',
              'PySide6.QtWebEngineCore', 'PySide6.QtWebEngineWidgets'],
    noarchive=False,
)
# Qt 6.11 uses Microsoft's unversioned ICU API from System32. The build host's
# Poppler PATH ships another icuuc.dll exporting *_78 instead. Never ship that
# shadow DLL (nor another unversioned Windows ICU DLL); let Windows resolve it.
windows_icu_names = {'icuuc.dll', 'icuin.dll', 'icu.dll'}
a.binaries = [entry for entry in a.binaries
              if Path(entry[0]).name.lower() not in windows_icu_names]

pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='VAToolkit',
          debug=False, bootloader_ignore_signals=False, strip=False, upx=False,
          console=False, icon=str(project / 'assets' / 'app.ico'))
cli_exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='VAToolkitCLI',
              debug=False, bootloader_ignore_signals=False, strip=False, upx=False,
              console=True, icon=str(project / 'assets' / 'app.ico'))
coll = COLLECT(exe, cli_exe, a.binaries, a.datas, strip=False, upx=False, name='VAToolkit')
