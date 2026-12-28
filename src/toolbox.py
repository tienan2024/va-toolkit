"""Unified toolkit and its optional, separately floating desktop companion."""
from resource_paths import RESOURCE_ROOT

from PySide6.QtCore import Qt, QSize, QTimer
from PySide6.QtGui import QIcon, QPixmap, QPainter, QPen, QColor
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout,
    QHBoxLayout, QLabel, QPushButton, QStackedWidget, QMessageBox, QComboBox, QDialog)

from app import MainWindow
from converter_ui import ConverterPage
from script_ui import ScriptPage
from camera_ui import CameraPage
from shipping_ui import ShippingPage
from annotation_ui import AnnotationPage
from station_diagram_ui import StationDiagramPage
from engine import VERSION, PRODUCT_NAME, PRODUCT_TITLE
from theme import STYLESHEETS
from appearance import AppearanceDialog, saved_theme, save_preferences
from tool_strip import ToolStrip
from walkthrough import Walkthrough
from work_session import NAMES, Workspace
from styled_controls import install_shared_controls, style_control
from diagnostic_log import setup_logging,setup_qt_logging,set_state_provider,event
from ui_controls import unattended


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
    elif kind == 'station':
        p.drawRoundedRect(14,6,12,9,2,2)
        p.drawLine(20,15,20,28)
        p.drawLine(9,28,31,28)
        p.drawRoundedRect(6,20,7,4,1,1)
        p.drawRoundedRect(27,20,7,4,1,1)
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
        self.setWindowTitle(PRODUCT_TITLE)
        self.setMinimumSize(1180,720)
        area = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1440,area.width()-60),min(900,area.height()-60))
        key = saved_theme()
        self.setProperty('vtTheme', key)
        self.setStyleSheet(STYLESHEETS[key])
        self.shared_controls=install_shared_controls(self)
        icon = RESOURCE_ROOT / 'assets' / 'app.ico'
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
        mark = QLabel('VA')
        mark.setObjectName('BrandMark')
        mark.setFixedSize(32,32)
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        bar.addWidget(mark)
        brand = QLabel(PRODUCT_NAME)
        brand.setObjectName('Brand')
        bar.addWidget(brand)
        bar.addSpacing(10)
        self.convert_nav = self.nav_button('尺寸与原点','resize',lambda:self.select_page(0))
        self.defect_nav = self.nav_button('缺陷合成','defect',lambda:self.select_page(1))
        self.script_nav = self.nav_button('脚本生成与测试','script',lambda:self.select_page(2))
        self.camera_nav = self.nav_button('相机参数','camera',lambda:self.select_page(3))
        self.shipping_nav = self.nav_button('发货清单','shipping',lambda:self.select_page(4))
        self.annotation_nav = self.nav_button('平板标注','pen',lambda:self.select_page(5))
        self.station_nav = self.nav_button('工位示意图','station',lambda:self.select_page(6))
        self.tools = ToolStrip([
            self.convert_nav, self.defect_nav, self.script_nav, self.camera_nav,
            self.shipping_nav, self.station_nav, self.annotation_nav,
        ], navigation)
        bar.addWidget(self.tools)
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
        self.station = StationDiagramPage()
        self.pages.addWidget(self.converter)
        self.pages.addWidget(self.defect)
        self.pages.addWidget(self.script)
        self.pages.addWidget(self.camera)
        self.pages.addWidget(self.shipping)
        self.pages.addWidget(self.annotation)
        self.pages.addWidget(self.station)
        self.converter.send_to_defects.connect(self.receive_ok)
        body.addWidget(self.pages,1)
        root.addWidget(content,1)
        self.select_page(0)
        self.refresh_theme_details()
        set_state_provider(self.diagnostic_state)
        from update_ui import UpdateController
        self.updates = UpdateController(self)
        from model_library_ui import LibraryController
        self.model_updates = LibraryController(self)
        self.guide = Walkthrough(self)
        self.pages.currentChanged.connect(self.guide.page_changed)
        self.pet = None
        self.workspace = Workspace()

    def start_pet(self):
        # Called only by the interactive entry point, after the main window is ready.
        from appearance import appearance_settings
        if self.isVisible() and appearance_settings().value('ui/petEnabled', True, type=bool):
            self.set_pet_visible(True)

    def set_pet_visible(self, visible):
        if visible:
            if self.pet is None:
                from desktop_pet import DesktopPet
                self.pet = DesktopPet(self)
            self.pet.configure()
            self.pet.set_available(True)
        elif self.pet is not None:
            self.pet.set_available(False)

    def open_pet(self):
        try:
            save_preferences(petEnabled=True)
        except OSError as exc:
            self.statusBar().showMessage(str(exc), 5000)
        self.set_pet_visible(True)
        self.pet.open_dialog()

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
        self.updates.settings_open = True
        self.model_updates.check(automatic=True)
        try:
            result = dialog.exec()
            if result == 3:
                QTimer.singleShot(0, self.updates.restart)
                return
            if result == 2:
                self.guide.replay(dialog.guide_page.currentData(), dialog.portrait_path)
                return
            if result != QDialog.DialogCode.Accepted:
                return
            key = dialog.selected_theme()
            order = self.tools.default_order if dialog.reset.isChecked() else self.tools.order
            sorting = dialog.sorting.isChecked()
            motion = dialog.motion.isChecked()
            try:
                save_preferences(theme=key, toolOrder=order, sorting=sorting, motion=motion,
                                 portrait=dialog.portrait_path, petEnabled=dialog.pet_enabled.isChecked())
            except OSError as exc:
                QMessageBox.warning(self, '系统设置', str(exc))
                return
            self.tools.sorting = sorting
            self.tools.motion = motion
            self.tools.set_order(order)
            self.set_pet_visible(dialog.pet_enabled.isChecked())
            if key != current:
                self.setProperty('vtTheme', key)
                self.setStyleSheet(STYLESHEETS[key])
                self.refresh_theme_details()
        finally:
            self.updates.settings_open = False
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
        self.station_nav.setChecked(index==6)
        if index == 0:
            self.page_title.setText('尺寸与原点')
            self.page_description.setText('统一图像尺寸，保持像素比例与左上角坐标。')
        elif index == 1:
            self.page_title.setText('缺陷合成')
            self.page_description.setText('迁移真实 NG 素材或使用 AI 生成胶滴，预览后批量导出。')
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
        elif index == 6:
            self.page_title.setText('工位示意图')
            self.page_description.setText('摆放部件、建立安装配合，核对角度与距离。')

    def receive_ok(self, paths):
        if self.defect.is_busy():
            self.converter.notify('缺陷合成正在处理任务，请完成或停止后再传入底图。',True)
            return
        self.defect.add_ok(paths)
        self.select_page(1)
        self.defect.tabs.setCurrentIndex(0)

    def help(self):
        page = self.pages.currentIndex()
        if page == 1:
            self.defect.help()
            return
        if page == 5:
            self.annotation.tabs.setCurrentIndex(self.annotation.tabs.count() - 1)
            return
        guides = {
            0: ('尺寸与原点', '导入图片文件夹，设置目标宽高和填充颜色，检查预览后开始转换。保留标注时同步 VT 图像路径与索引。'),
            2: ('脚本生成与测试', '打开 SOL 并选择脚本，导入变量和次品分类。离线测试通过后可暂存或编译并另存方案。'),
            3: ('相机参数', '选择相机并填写材料尺寸与工作距离。线扫在「倍分频」填写编码器条件，生成计划后再写入相机。'),
            4: ('发货清单', '编辑各节点的配件和数量。方案可先保存草稿，校验缺件后导出 Excel。'),
            6: ('工位示意图', '从左侧添加部件。开启自动配合后，靠近匹配的安装面、轴孔或光杆时松开鼠标即可对齐。已装配的相机和光源可沿杆滑动或转动。两点测距可选镜头中心、料面落点或安装点。保存 JSON 可继续编辑，导出 PNG 可用于沟通安装位置。'),
        }
        if page in guides:
            title, body = guides[page]
            QMessageBox.information(self, title, body)

    def unsaved_work(self):
        """(page index, text) for work that closing the window would discard."""
        items=[]
        if self.defect.has_unsaved_work():
            items.append((1,'缺陷合成：圈选的素材、生成范围或合成参数改动后还没有保存到配方，也没有批量导出。'))
        modules=self.script.unsaved_modules()
        if self.workspace.script_changed(self.script):
            items.append((2,'脚本生成与测试 · ' + (f'{modules} 个模块的规则和暂存' if modules else '当前产品规则')))
        if self.shipping.unsaved_on_close():
            items.append((4,'发货清单：当前改动尚未保存到草稿，也未导出 Excel。'))
        if self.station.has_unsaved_work():
            items.append((6,'工位示意图：当前修改尚未保存到工位图文件。'))
        return items

    def confirm_close(self):
        items=self.unsaved_work()
        if not items or unattended():
            return True
        self.select_page(items[0][0])
        choice = self.ask_close('、'.join(NAMES[i] for i, _ in items))
        if choice != 'save':
            return bool(choice)
        try:
            self.workspace.save(self, [i for i, _ in items])
        except Exception as exc:
            QMessageBox.warning(self, '未能保存，窗口已保留', f'{exc}\n上次工作副本未被替换。')
            return False
        return True

    def ask_close(self,text):
        box=QMessageBox(QMessageBox.Icon.Question,f'关闭 {PRODUCT_NAME}','保存本次修改吗？',QMessageBox.StandardButton.NoButton,self)
        box.setInformativeText(text + '\n保存到本机，下次启动自动恢复。不会覆盖原文件或写入 SOL。')
        save=box.addButton('保存并关闭',QMessageBox.ButtonRole.AcceptRole)
        close=box.addButton('放弃本次修改',QMessageBox.ButtonRole.DestructiveRole)
        keep=box.addButton('取消',QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(save);box.setEscapeButton(keep);box.exec()
        if box.clickedButton() is save:
            return 'save'
        return box.clickedButton() is close

    def closeEvent(self, event):
        if self.model_updates.transferring:
            self.statusBar().showMessage('工位模型库正在下载或安装，请等待完成或在系统设置中取消下载。', 5000)
            event.ignore()
        elif self.updates.busy and self.updates.phase in ('downloading', 'installing'):
            self.statusBar().showMessage('正在安装更新，完成后再关闭。', 5000)
            event.ignore()
        elif self.station.is_busy():
            self.select_page(6)
            self.station.notify('SolidWorks 正在出图，请等待导出完成。', True)
            event.ignore()
        elif self.converter.is_busy() or self.defect.is_busy() or self.script.is_busy() or self.camera.is_busy() or self.annotation.is_busy():
            if self.converter.is_busy():
                self.select_page(0)
                self.converter.notify('仍在处理图片，请停止当前任务并等待结束后再关闭。',True)
            elif self.defect.is_busy():
                self.select_page(1)
                self.defect.notify('仍在处理图片，请取消当前任务并等待结束后再关闭。',True)
            elif self.script.is_busy():
                self.select_page(2)
                self.script.notify('脚本助手正在工作，可在宠物对话中停止。' if self.script.assistant.job else
                                   '脚本测试或 SOL 操作正在执行，完成后再关闭窗口。',True)
            elif self.camera.is_busy():
                self.select_page(3)
                self.camera.notify('相机操作正在执行，请等待完成后再关闭窗口。',True)
            else:
                self.select_page(5)
                self.annotation.message('标注助手正在连接，请等待完成后再关闭窗口。',True)
            event.ignore()
        elif self.camera.io_worker is not None:
            if self.updates.restart_requested:
                self.statusBar().showMessage('等待相机操作结束后再重启。', 5000)
            else:
                self.camera.io_finished.connect(self.close, Qt.ConnectionType.SingleShotConnection)
            event.ignore()
        elif not self.confirm_close() or not self.updates.launch_after_close_checks():
            event.ignore()
        else:
            self.shipping.flush_draft()
            self.annotation.receiver.stop()
            self.script.variables.clear_session_password()
            if getattr(self, 'pet', None) is not None:
                self.pet.shutdown()
            if hasattr(self,'diagnostic_dialog'):self.diagnostic_dialog.close()
            event.accept()
