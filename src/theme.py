"""Shared native-widget visual language for VA Toolkit."""
from resource_paths import RESOURCE_ROOT
THEME = """
QMainWindow, QWidget { background: #f4f4f1; color: #263548; font-size: 13px; }
QLabel { background: transparent; }
QLabel#Title { font-size: 21px; font-weight: 600; color: #1d2e43; }
QLabel#PageTitle { font-size: 26px; font-weight: 700; color: #18283a; }
QLabel#Subtle { color: #58687b; font-size: 12px; }
QLabel#Message { padding: 10px 12px; background: #e8eef4; color: #30465e; border-radius: 6px; }
QLabel#Message[error="true"] { background: #fff0e7; color: #8e3e19; }
QPushButton { background: #ffffff; border: 1px solid #cbd0d6; padding: 7px 12px; border-radius: 6px; min-height: 20px; }
QPushButton:hover { background: #edf1f6; border-color: #8da0b8; }
QPushButton:pressed { background: #e1e7ef; }
QPushButton:focus, QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus { border-color: #5842b6; }
QPushButton:disabled { color: #8b96a4; background: #edf0f4; border-color: #d6dce5; }
QPushButton#Primary { background: #5842b6; color: #ffffff; border-color: #5842b6; font-weight: 600; }
QPushButton#Primary:hover { background: #41308d; border-color: #41308d; }
QPushButton#Primary:disabled { background: #edf0f4; border-color: #d6dce5; color: #8b96a4; font-weight: normal; }
QPushButton#CanvasTool { padding: 7px 9px; background: #ffffff; border: 1px solid #d1dae5; }
QPushButton#CanvasTool:checked { background: #eeebfc; color: #493694; border-color: #5842b6; font-weight: 600; }
QGroupBox { font-weight: 600; border: 0; border-top: 1px solid #d8dfe8; margin-top: 16px; padding-top: 16px; }
QGroupBox::title { subcontrol-origin: margin; subcontrol-position: top left; padding-right: 9px; }
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox { background: #ffffff; border: 1px solid #cbd0d6; padding: 5px; border-radius: 5px; min-height: 22px; selection-background-color: #dfdaf7; selection-color: #302366; }
QSpinBox:disabled, QDoubleSpinBox:disabled { background: #e8ecf1; color: #8a96a3; border-color: #d5dde6; }
QListWidget { background: #ffffff; border: 1px solid #d1dae5; border-radius: 7px; padding: 5px; outline: none; }
QListWidget::item { padding: 9px 7px; border-radius: 4px; }
QListWidget::item:hover { background: #f1f4f8; }
QListWidget::item:selected { background: #eeebfc; color: #42308c; }
QTabWidget::pane { border: 1px solid #d1dae5; border-radius: 5px; }
QTabBar::tab { padding: 9px 13px; background: transparent; color: #526579; border: 1px solid transparent; border-bottom: 2px solid transparent; margin-right: 2px; }
QTabBar::tab:hover { background: #e9eef4; }
QTabBar::tab:selected { background: #ffffff; color: #493694; border-bottom-color: #5842b6; font-weight: 600; }
QCheckBox { spacing: 8px; background: transparent; padding: 0; margin: 0; }
QCheckBox::indicator { width: 16px; height: 16px; background: #ffffff; border: 1px solid #98a9bd; border-radius: 1px; }
QCheckBox::indicator:checked { background: #5842b6; border-color: #5842b6; image: url('__CHECK_ICON__'); }
QCheckBox::indicator:disabled { background: #e7ebf0; border-color: #b9c3d0; }
QProgressBar { background: #e1e7ef; border: 0; border-radius: 3px; height: 8px; text-align: center; }
QProgressBar::chunk { background: #5842b6; border-radius: 3px; }
QScrollArea { border: 0; background: transparent; }
QScrollBar:vertical { background: #edf0f5; width: 10px; margin: 1px; }
QScrollBar::handle:vertical { background: #b9c3d0; min-height: 26px; border-radius: 4px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QToolTip { background: #ffffff; color: #263548; border: 1px solid #b7c5d4; padding: 7px; }
QPlainTextEdit { background: #1c2735; color: #d3dce8; border: none; border-radius: 5px; padding: 8px; }
QWidget#TopNavigation { background: #ffffff; border-bottom: 1px solid #d5d7d7; }
QWidget#TopNavigation QLabel#Brand { color: #262735; font-size: 18px; font-weight: 700; }
QWidget#TopNavigation QLabel#BrandMark { background: #5842b6; color: white; font-size: 14px; font-weight: 700; border-radius: 8px; }
QWidget#TopNavigation QLabel#Version { color: #635e70; padding-left: 10px; border-left: 1px solid #d5d7d7; }
QWidget#TopNavigation QPushButton { background: transparent; border: 1px solid transparent; color: #424653; padding: 7px 10px; border-radius: 7px; }
QWidget#TopNavigation QPushButton:hover { background: #f1f0f5; }
QWidget#TopNavigation QPushButton:checked { background: #eae6fb; color: #42308c; font-weight: 700; }
QWidget#TopNavigation QPushButton:focus { border-color: #8171c4; }
QWidget#Header { background: transparent; }
QLabel#Offline { color: #416852; background: #e8efe9; border-radius: 5px; padding: 6px 10px; font-size: 12px; }
QLabel#Rule { background: #fff2e7; color: #88400f; border-radius: 5px; padding: 9px; }
QTableWidget#ScriptTable { background: #ffffff; alternate-background-color: #f0f3f7; color: #263548; gridline-color: #d8dfe8; border: 1px solid #cbd0d6; selection-background-color: #eeebfc; selection-color: #42308c; }
QTableWidget#ScriptTable::item { background: transparent; padding: 3px; }
QTableWidget#ScriptTable::item:selected { background: #eeebfc; color: #42308c; }
QTableWidget#ScriptTable QHeaderView::section { background: #e9edf3; color: #30465e; border: 0; border-bottom: 1px solid #cbd0d6; padding: 5px; }
QPlainTextEdit#ScriptLabels { background: #ffffff; color: #263548; border: 1px solid #cbd0d6; padding: 6px; }
QPlainTextEdit#ScriptLabels:disabled { background: #e8ecf1; color: #8a96a3; }
QFrame#Panel { background: #ffffff; border: 1px solid #d6dfe9; border-radius: 8px; }
QFrame#CameraDevices, QFrame#CameraActions { background: #fff; border: 1px solid #d6dfe9; border-radius: 8px; }
QWidget#CameraDeviceRow, QWidget#CameraResults, QWidget#CameraReview, QWidget#CameraForm, QWidget#CameraFormCell { background: #fff; }
QLabel#CameraSection { color: #25384d; font-size: 14px; font-weight: 700; }
QLabel#CameraStatus { color: #526579; font-size: 12px; }
QPushButton#CameraDetails { text-align: left; background: #f5f7fa; }
QPushButton#CameraDetails:hover { background: #e9eef4; }
QTableWidget#CameraMetrics { background: #fff; alternate-background-color: #f3f6f9; border: 1px solid #d6dfe9; selection-background-color: #eeebfc; selection-color: #42308c; }
QTableWidget#CameraMetrics::item { padding: 0 9px; }
QTableWidget#CameraMetrics QHeaderView::section { background: #edf2f7; color: #41566d; border: 0; border-bottom: 1px solid #d6dfe9; padding: 6px 9px; font-weight: 600; }
"""
THEME = THEME.replace('__CHECK_ICON__', (RESOURCE_ROOT / 'assets/check.svg').as_posix().replace("'", "\\'"))

# Scoped controls: retain the toolbox palette without inheriting Windows' arrows.
CAMERA_CONTROLS = """
QWidget#CameraPage QComboBox, QWidget#CameraPage QSpinBox, QWidget#CameraPage QDoubleSpinBox, QWidget#CameraPage QLineEdit {
    background: #ffffff; border: 1px solid #cbd0d6; border-radius: 7px;
    padding: 6px 11px; min-height: 0; selection-background-color: #dfdaf7; selection-color: #302366;
}
QWidget#CameraPage QComboBox { padding-right: 35px; }
QWidget#CameraPage QSpinBox, QWidget#CameraPage QDoubleSpinBox { padding-right: 66px; }
QWidget#CameraPage QComboBox:hover, QWidget#CameraPage QSpinBox:hover, QWidget#CameraPage QDoubleSpinBox:hover, QWidget#CameraPage QLineEdit:hover { border-color: #8da0b8; }
QWidget#CameraPage QComboBox:focus, QWidget#CameraPage QSpinBox:focus, QWidget#CameraPage QDoubleSpinBox:focus, QWidget#CameraPage QLineEdit:focus { border: 1px solid #5842b6; }
QWidget#CameraPage QComboBox:disabled, QWidget#CameraPage QSpinBox:disabled, QWidget#CameraPage QDoubleSpinBox:disabled, QWidget#CameraPage QLineEdit:disabled { background: #edf0f4; color: #7a8797; border-color: #d6dce5; }
QWidget#CameraPage QAbstractSpinBox QLineEdit, QWidget#CameraPage QComboBox QLineEdit { background: transparent; border: 0; padding: 0; min-height: 0; }
QWidget#CameraPage QComboBox::drop-down { subcontrol-origin: border; subcontrol-position: top right; width: 34px; border: 0; background: transparent; }
QWidget#CameraPage QComboBox::down-arrow { image: url('__CHEVRON__'); width: 16px; height: 16px; }
QWidget#CameraPage QSpinBox::up-button, QWidget#CameraPage QDoubleSpinBox::up-button {
    subcontrol-origin: border; subcontrol-position: top right; width: 29px; height: 34px;
    border: 0; border-left: 1px solid #e0e5ec; border-top-right-radius: 7px; border-bottom-right-radius: 7px; background: #f8f9fb;
}
QWidget#CameraPage QSpinBox::down-button, QWidget#CameraPage QDoubleSpinBox::down-button {
    subcontrol-origin: border; subcontrol-position: top right; right: 30px; width: 29px; height: 34px;
    border: 0; border-left: 1px solid #e0e5ec; background: #f8f9fb;
}
QWidget#CameraPage QSpinBox::up-arrow, QWidget#CameraPage QDoubleSpinBox::up-arrow { image: url('__PLUS__'); width: 14px; height: 14px; }
QWidget#CameraPage QSpinBox::down-arrow, QWidget#CameraPage QDoubleSpinBox::down-arrow { image: url('__MINUS__'); width: 14px; height: 14px; }
QWidget#CameraPage QSpinBox::up-button:hover, QWidget#CameraPage QDoubleSpinBox::up-button:hover,
QWidget#CameraPage QSpinBox::down-button:hover, QWidget#CameraPage QDoubleSpinBox::down-button:hover { background: #e8eef4; }
QWidget#CameraPage QSpinBox::up-button:pressed, QWidget#CameraPage QDoubleSpinBox::up-button:pressed,
QWidget#CameraPage QSpinBox::down-button:pressed, QWidget#CameraPage QDoubleSpinBox::down-button:pressed { background: #dfdaf7; }
QWidget#CameraPage QPushButton:checked { background: #eeebfc; color: #42308c; border-color: #5842b6; }
QWidget#CameraPage QPushButton::menu-indicator { image: url('__CHEVRON__'); subcontrol-position: right center; subcontrol-origin: padding; width: 14px; height: 14px; right: 5px; }
QWidget#CameraPage QMenu { background: #ffffff; color: #263548; border: 1px solid #cbd0d6; border-radius: 7px; padding: 5px; }
QWidget#CameraPage QMenu::item { padding: 8px 18px; border-radius: 4px; }
QWidget#CameraPage QMenu::item:selected { background: #eeebfc; color: #42308c; }
"""
for _token,_asset in [('__CHEVRON__','chevron-down.svg'),('__PLUS__','plus.svg'),('__MINUS__','minus.svg')]:
    CAMERA_CONTROLS=CAMERA_CONTROLS.replace(_token,(RESOURCE_ROOT / 'assets'/_asset).as_posix().replace("'","\\'"))

CAMERA_POPUP = """
QListView { background: #ffffff; color: #263548; border: 1px solid #cbd0d6; border-radius: 7px; padding: 5px; outline: 0; }
QListView::item { min-height: 32px; padding: 6px 10px; border-radius: 0; border-bottom: 1px solid #e2e7ed; }
QListView::item:hover { background: #edf1f6; }
QListView::item:selected { background: #eeebfc; color: #42308c; }
"""

# One visual language for all four tools, including controls created in tables.
SHARED_CONTROLS=CAMERA_CONTROLS.replace('QWidget#CameraPage ','')
SHARED_CONTROLS+='''
QSpinBox[vtCompact="true"], QDoubleSpinBox[vtCompact="true"] { padding: 3px 42px 3px 7px; }
QSpinBox[vtCompact="true"]::up-button, QDoubleSpinBox[vtCompact="true"]::up-button { width: 19px; height: 26px; }
QSpinBox[vtCompact="true"]::down-button, QDoubleSpinBox[vtCompact="true"]::down-button { right: 20px; width: 19px; height: 26px; }
QLineEdit[vtCompact="true"], QComboBox[vtCompact="true"] { padding-top: 3px; padding-bottom: 3px; }
QComboBox[vtStaged="true"] { border: 1px solid #3b9872; font-weight: 600; }
QComboBox[vtModified="true"] { border: 1px solid #c27a3d; font-weight: 600; }
QSpinBox[vtNoButtons="true"], QDoubleSpinBox[vtNoButtons="true"] { padding-left: 11px; padding-right: 11px; }
QScrollBar:horizontal { background: #edf0f5; height: 9px; margin: 1px; }
QScrollBar::handle:horizontal { background: #b9c3d0; min-width: 26px; border-radius: 4px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: transparent; }
'''
SHARED_POPUP=CAMERA_POPUP
THEME+='\n'+SHARED_CONTROLS+'''
QWidget#ModeMarker { background:#5842b6; border-radius:1px; }
QGraphicsView#StationCanvas { background: #fbfcfd; border: 1px solid #c9d5dd; }
QWidget#StationLibrary, QWidget#StationInspector, QWidget#StationMountControls { background: #ffffff; }
QToolButton#StationPart { background: #f8fafb; border: 1px solid #d6dfe6; border-radius: 7px; padding: 2px; font-size: 12px; color: #263b50; }
QToolButton#StationPart:hover { background: #eef3f6; border-color: #92a6b7; }
QToolButton#StationPart:pressed, QToolButton#StationPart:focus { border-color: #5842b6; }
QListWidget#StationPartList { padding: 2px; }
QListWidget#StationPartList::item { padding: 5px 3px; }
QLabel#StationOptics { background: #eef4f7; color: #294b60; border-radius: 4px; padding: 6px 8px; }
QWidget#StationInspector QDoubleSpinBox:disabled { color: #54677a; background: #f4f6f8; border-color: #e1e6eb; }
QToolButton#ValueLock { background:#f5f7fa; border:1px solid #cbd0d6; border-left:0; border-top-right-radius:7px; border-bottom-right-radius:7px; }
QToolButton#ValueLock:hover { background:#e8eef4; }
QToolButton#ValueLock:checked { background:#eeebfc; }
QToolButton#ValueLock:focus { border-color:#5842b6; }
'''

DEFAULT_THEME = 'classic'
THEME_NAMES = {'classic': '经典深蓝 · 铜橙', 'optics': '浅色靛紫 · 薄荷'}
_CLASSIC = {
    '#5842b6':'#b5531c', '#41308d':'#984215', '#eeebfc':'#fff0e4',
    '#42308c':'#78360e', '#493694':'#8d3d16', '#dfdaf7':'#f1d8c8',
    '#302366':'#41250f', '#f4f4f1':'#f5f6f8', '#e8e6ed':'#f0eae5',
    '#d9d6e0':'#e3d8ce', '#686475':'#7c695b', '#cbd0d6':'#c8d1dd',
    '#242637':'#172332', '#d5d1ee':'#c1cfde', '#d6d6e3':'#d1dbe8',
    '#92e9d0':'#ffb87f', '#3d4053':'#304156', '#edeaff':'#e4edf5',
    '#36394e':'#33465a', '#376c69':'#704527',
}

def theme_color(color, key):
    return _CLASSIC.get(color, color) if key == DEFAULT_THEME else color

def widget_theme(widget):
    while widget is not None:
        key = widget.property('vtTheme')
        if key in THEME_NAMES:
            return key
        widget = widget.parentWidget()
    return DEFAULT_THEME

def _classic_sheet(sheet):
    for source, target in _CLASSIC.items():
        sheet = sheet.replace(source, target)
    return sheet

_OPTICS_THEME = THEME
THEME = _classic_sheet(THEME) + '''
QWidget#TopNavigation { background:#172332; border-bottom:1px solid #25374c; }
QWidget#TopNavigation QLabel#Brand { color:#fff; }
QWidget#TopNavigation QLabel#Version { color:#c1cfde; border-color:#4b5a6c; }
QWidget#TopNavigation QPushButton { color:#d1dbe8; }
QWidget#TopNavigation QPushButton:hover { background:#25374c; color:#fff; }
QWidget#TopNavigation QPushButton:checked { background:#354257; color:#fff; }
QWidget#TopNavigation QPushButton:focus { border-color:#e5aa7d; }
'''
STYLESHEETS = {'classic': THEME, 'optics': _OPTICS_THEME}
POPUP_STYLES = {'classic': _classic_sheet(SHARED_POPUP), 'optics': SHARED_POPUP}
