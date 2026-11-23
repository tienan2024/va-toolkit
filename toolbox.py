"""Unified VT Studio toolbox shell; all tools share one process and one window."""
from pathlib import Path

from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QIcon, QPixmap, QPainter, QPen, QColor
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout,
    QHBoxLayout, QLabel, QPushButton, QStackedWidget, QMessageBox, QComboBox, QDialog)

from app import MainWindow
from converter_ui import ConverterPage
from script_ui import ScriptPage
from camera_ui import CameraPage
from shipping_ui import ShippingPage
from annotation_ui import AnnotationPage
from engine import VERSION
from theme import STYLESHEETS
from appearance import AppearanceDialog, saved_theme, save_theme
from styled_controls import install_shared_controls, style_control
from diagnostic_log import setup_logging,setup_qt_logging,set_state_provider,event


def nav_icon(kind, color):
    pm = QPixmap(40,40)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(QColor(color),2.6,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap,Qt.PenJoinStyle.RoundJoin))
    if kind == 'resize':
        p.drawRoundedRect(8,8,24,24,3,3)
        p.drawLine(12,27,27,12)
        p.drawLine(19,12,27,12)
        p.drawLine(27,12,27,20)
    elif kind == 'defect':
        p.drawRoundedRect(7,7,26,26,3,3)
        p.drawEllipse(16,15,11,11)
        p.drawLine(13,12,13,14)
        p.drawLine(28,28,30,30)
    elif kind == 'script':
        p.drawLine(15,12,8,20);p.drawLine(8,20,15,28)
        p.drawLine(25,12,32,20);p.drawLine(32,20,25,28)
        p.drawLine(22,10,18,30)
    elif kind == 'camera':
        p.drawRoundedRect(6,12,28,21,3,3);p.drawEllipse(14,16,12,12)
        p.drawLine(12,12,15,7);p.drawLine(15,7,25,7);p.drawLine(25,7,28,12)
    elif kind == 'log':
        p.drawRoundedRect(10,7,20,26,2,2)
        for height in (14,20,26):
            p.drawLine(15,height,25,height)
    elif kind == 'shipping':
        p.drawRoundedRect(8,8,24,24,2,2)
        for height in (15,22,28):
            p.drawPoint(14,height)
            p.drawLine(19,height,27,height)
    elif kind == 'pen':
        p.drawRoundedRect(6,7,27,26,3,3)
        p.drawLine(13,27,16,20)
        p.drawLine(16,20,26,10)
        p.drawLine(13,27,20,24)
        p.drawLine(20,24,30,14)
        p.drawLine(25,11,29,15)
    elif kind == 'settings':
        for x, y in ((11,15), (20,24), (29,17)):
            p.drawLine(x,8,x,y-3)
            p.drawEllipse(x-3,y-3,6,6)
            p.drawLine(x,y+3,x,32)
    else:
        p.drawEllipse(8,8,24,24)
        p.drawLine(20,17,20,27)
        p.drawPoint(20,12)
    p.end()
    return QIcon(pm)


class ToolboxWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        setup_logging();setup_qt_logging()
        self.setWindowTitle('VT STUDIO · 图像工具箱')
        self.setMinimumSize(1180,720)
        area = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1440,area.width()-60),min(900,area.height()-60))
        key = saved_theme()
        self.setProperty('vtTheme', key)
        self.setStyleSheet(STYLESHEETS[key])
        self.shared_controls=install_shared_controls(self)
        icon = Path(__file__).with_name('app.ico')
        if icon.exists():
            self.setWindowIcon(QIcon(str(icon)))
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0,0,0,0)
        root.setSpacing(0)
        navigation = QWidget()
        navigation.setObjectName('TopNavigation')
        bar = QHBoxLayout(navigation)
        bar.setContentsMargins(12,8,12,8)
        bar.setSpacing(5)
        mark = QLabel('VT')
        mark.setObjectName('BrandMark')
        mark.setFixedSize(32,32)
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        bar.addWidget(mark)
        brand = QLabel('VT STUDIO')
        brand.setObjectName('Brand')
        bar.addWidget(brand)
        bar.addSpacing(10)
        self.convert_nav = self.nav_button('尺寸与原点','resize',lambda:self.select_page(0))
        self.defect_nav = self.nav_button('缺陷合成','defect',lambda:self.select_page(1))
        self.script_nav = self.nav_button('脚本生成与测试','script',lambda:self.select_page(2))
        self.camera_nav = self.nav_button('相机参数','camera',lambda:self.select_page(3))
        self.shipping_nav = self.nav_button('发货清单','shipping',lambda:self.select_page(4))
        self.annotation_nav = self.nav_button('平板标注','pen',lambda:self.select_page(5))
        for button in (self.convert_nav,self.defect_nav,self.script_nav,self.camera_nav,self.shipping_nav,self.annotation_nav):
            bar.addWidget(button)
        bar.addStretch()
        self.nav_utility = []
        for label,kind,slot in [('使用说明','help',self.help),('调试日志','log',self.open_diagnostics),
                                ('系统设置','settings',self.open_system_settings)]:
            button = QPushButton(label)
            button.setProperty('navIcon',kind)
            button.setAccessibleName(label)
            button.setToolTip(label)
            self.nav_utility.append(button)
            button.clicked.connect(slot)
            bar.addWidget(button)
        version = QLabel(VERSION)
        version.setObjectName('Version')
        bar.addWidget(version)
        root.addWidget(navigation)

        content = QWidget()
        body = QVBoxLayout(content)
        body.setContentsMargins(20,0,20,12)
        body.setSpacing(12)
        header = QWidget()
        header.setObjectName('Header')
        top = QHBoxLayout(header)
        top.setContentsMargins(0,9,0,2)
        top.setSpacing(16)
        self.page_title = QLabel()
        self.page_title.setObjectName('PageTitle')
        self.page_description = QLabel()
        self.page_description.setObjectName('Subtle')
        top.addWidget(self.page_title)
        top.addWidget(self.page_description,1)
        body.addWidget(header)
        self.pages = QStackedWidget()
        self.converter = ConverterPage()
        self.defect = MainWindow(embedded=True)
        self.script = ScriptPage()
        self.camera = CameraPage()
        top.addWidget(self.camera.io_status_bar)
        self.shipping = ShippingPage()
        self.annotation = AnnotationPage()
        self.pages.addWidget(self.converter)
        self.pages.addWidget(self.defect)
        self.pages.addWidget(self.script)
        self.pages.addWidget(self.camera)
        self.pages.addWidget(self.shipping)
        self.pages.addWidget(self.annotation)
        self.converter.send_to_defects.connect(self.receive_ok)
        body.addWidget(self.pages,1)
        root.addWidget(content,1)
        self.select_page(0)
        self.refresh_theme_details()
        set_state_provider(self.diagnostic_state)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        for button in getattr(self, 'nav_utility', ()):
            text = button.accessibleName() if event.size().width() >= 1400 else ''
            if button.text() != text:
                button.setText(text)

    def refresh_theme_details(self):
        key = self.property('vtTheme')
        ink = '#d1dbe8' if key == 'classic' else '#4a5264'
        navigation = self.findChild(QWidget, 'TopNavigation')
        for button in navigation.findChildren(QPushButton):
            button.setIcon(nav_icon(button.property('navIcon'), ink))
        for combo in self.findChildren(QComboBox):
            style_control(combo)
        self.camera.refresh_value_locks()
        self.shipping.refresh_theme()

    def open_system_settings(self):
        current = self.property('vtTheme')
        dialog = AppearanceDialog(current, self)
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            key = dialog.selected_theme()
            if key == current:
                return
            try:
                save_theme(key)
            except OSError as exc:
                QMessageBox.warning(self, '系统设置', str(exc))
                return
            self.setProperty('vtTheme', key)
            self.setStyleSheet(STYLESHEETS[key])
            self.refresh_theme_details()
        finally:
            dialog.deleteLater()

    def open_diagnostics(self):
        from diagnostic_ui import DiagnosticDialog
        if not hasattr(self,'diagnostic_dialog'):self.diagnostic_dialog=DiagnosticDialog(self)
        self.diagnostic_dialog.show();self.diagnostic_dialog.raise_();self.diagnostic_dialog.activateWindow()

    def diagnostic_state(self):
        from dataclasses import asdict
        from camera_model import config_dict
        def settings_of(page):
            try:return asdict(page.settings())
            except Exception as exc:return {'validation_error':str(exc)}
        return {'page':self.pages.currentIndex(),
            'camera':{'settings':config_dict(self.camera.settings(validate=False)),'fixed_values':dict(self.camera.fixed_values),
                'selected_uid':self.camera.selected_uid(),'sdk':self.camera.sdk,'snapshot':self.camera.snapshot,
                'comparison':self.camera.preview,'last_report':self.camera.last_report,'message':self.camera.message.text()},
            'converter':{'busy':self.converter.is_busy(),'input_count':len(self.converter.paths),'settings':settings_of(self.converter)},
            'defect':{'busy':self.defect.is_busy(),'ok_count':len(self.defect.ok_paths),'settings':settings_of(self.defect)},
            'script':{'busy':self.script.is_busy(),'message':self.script.message.text(),
                'config':{k:v for k,v in (self.script.config or {}).items() if k in ('product','use_ai','types','signals','aliases','ports')}}}

    def nav_button(self, text, icon, action):
        b = QPushButton(text)
        b.setCheckable(True)
        b.setProperty('navIcon',icon)
        b.setIconSize(QSize(20,20))
        b.clicked.connect(action)
        return b

    def select_page(self, index):
        event('toolbox','page_selected',index=index)
        self.pages.setCurrentIndex(index)
        self.camera.io_status_bar.setVisible(index==3)
        self.convert_nav.setChecked(index==0)
        self.defect_nav.setChecked(index==1)
        self.script_nav.setChecked(index==2)
        self.camera_nav.setChecked(index==3)
        self.shipping_nav.setChecked(index==4)
        self.annotation_nav.setChecked(index==5)
        if index == 0:
            self.page_title.setText('尺寸与原点')
            self.page_description.setText('统一图像尺寸，保持像素比例与左上角坐标。')
        elif index == 1:
            self.page_title.setText('缺陷合成')
            self.page_description.setText('从真实 NG 素材制作训练补充图，预览后批量导出。')
        elif index == 2:
            self.page_title.setText('脚本生成与测试')
            self.page_description.setText('打开 SOL → 选择脚本模块 → 修改规则 → 编译并应用到方案。')
        elif index == 3:
            self.page_title.setText('相机参数')
            self.page_description.setText('材料尺寸 → 视野与工作距离 → 采集设置。')
        elif index == 4:
            self.page_title.setText('发货清单')
            self.page_description.setText('按接线关系配置机柜、工位和 PLC 通讯线，再导出 Excel。')
        elif index == 5:
            self.page_title.setText('平板标注')
            self.page_description.setText('用 spacedesk 显示画面，通过 USB 将平板的笔和触摸传给 Windows。')

    def receive_ok(self, paths):
        if self.defect.is_busy():
            self.converter.notify('缺陷合成正在处理任务，请完成或停止后再传入底图。',True)
            return
        self.defect.add_ok(paths)
        self.select_page(1)
        self.defect.tabs.setCurrentIndex(0)

    def help(self):
        QMessageBox.information(self,'VT STUDIO 图像工具箱',
            '尺寸与原点\n选择图片文件夹 → 设置目标宽高和填充颜色 → 检查预览 → 开始转换。\n'
            '沿用 VT Studio 5.0 原转换核心，固定左上角 (0,0)，仅处理右侧与下方。\n'
            'XML 可原样复制，点集坐标不会转换。\n\n'
            '缺陷合成\n导入 OK → 打开 NG 并圈选 → 设置允许区域和参数 → 预览 → 批量生成。\n'
            '可将转换结果明确作为 OK 底图送入缺陷合成。\n\n'
            '脚本生成与测试\n打开 SOL、选择脚本 → 导入变量和次品分类 → 测试、暂存或应用到 SOL。\n'
            '可读取SOL变量并自动应用到方案副本，或按清单手工配置。\n\n'
            '相机参数\n选择相机及固定镜头 → 填材料宽长与横向总余量 → 计算视野/工作距离及规划精度 → 推荐图高与周期整数倍频。\n'
            '图高与Z周期总行触发数分开，并保留周期空档。周期行数够用不代表实际无拉伸，需原始产品图或周期走料标定。专业标定/IO/成像在更多参数中；设备写入仍需有效对比。\n\n'
            '发货清单\n在接线画布上编辑各节点的配件和数量。拖动标题移动节点，双击标题放大编辑。检查缺件后导出发货明细与备料汇总。\n\n'
            '平板标注\n启动接收或通过 USB 安装并连接 Android 平板。在页内查看配对码、输入测试和连接诊断。\n\n'
            '原图不覆盖，每个批次单独保存。\n'
            '支持VT缺陷检测原生多边形XML；轮廓与PNG掩膜对应，JSON保留来源。')

    def closeEvent(self, event):
        if self.converter.is_busy() or self.defect.is_busy() or self.script.is_busy() or self.camera.is_busy() or self.annotation.is_busy():
            if self.converter.is_busy():
                self.select_page(0)
                self.converter.notify('仍在处理图片，请停止当前任务并等待结束后再关闭。',True)
            elif self.defect.is_busy():
                self.select_page(1)
                self.defect.notify('仍在处理图片，请取消当前任务并等待结束后再关闭。',True)
            elif self.script.is_busy():
                self.select_page(2)
                self.script.notify('脚本测试或 SOL 操作正在执行，完成后再关闭窗口。',True)
            elif self.camera.is_busy():
                self.select_page(3)
                self.camera.notify('相机操作正在执行，请等待完成后再关闭窗口。',True)
            else:
                self.select_page(5)
                self.annotation.message('标注助手正在连接，请等待完成后再关闭窗口。',True)
            event.ignore()
        elif self.camera.io_worker is not None:
            self.camera.io_finished.connect(self.close,Qt.ConnectionType.SingleShotConnection)
            event.ignore()
        else:
            self.annotation.receiver.stop()
            self.script.variables.clear_session_password()
            if hasattr(self,'diagnostic_dialog'):self.diagnostic_dialog.close()
            event.accept()
