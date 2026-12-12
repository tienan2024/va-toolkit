"""Camera workstation: calculate, inspect, compare, then explicitly write UserSet1."""
from dataclasses import asdict,replace
import json
from pathlib import Path
from PySide6.QtCore import Qt,QThread,Signal,QTimer,QRectF,QSize
from PySide6.QtGui import QAction,QPainter,QColor,QPen,QPixmap,QIcon,QPainterPath,QFont
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QFormLayout,QLabel,
    QPushButton,QLineEdit,QComboBox,QSpinBox,QDoubleSpinBox,QCheckBox,QTabWidget,
    QSplitter,QScrollArea,QTableWidget,QTableWidgetItem,QHeaderView,QAbstractItemView,
    QPlainTextEdit,QFileDialog,QProgressBar,QMenu,QGridLayout,QSizePolicy,QToolButton,QAbstractSpinBox,QLayout,QFrame,QMessageBox)
from styled_controls import make_combo,style_control
from theme import DEFAULT_THEME, theme_color, widget_theme
from camera_model import (CameraSettings,CameraError,MAX_ENCODER_COUNT,calculate,config_dict,encoder_inputs_from_count,
                          settings_from_dict,import_mfs_text,fingerprint,reference_settings)
from camera_sdk import discover_mvs,enumerate_cameras
from camera_transaction import inspect_camera,preview_camera,write_camera,read_camera_io
from camera_options import PRESETS,FIELD_LABELS,LABELS,option_label,model_identity,model_preset,preferred_frame_selector
from camera_constraints import resolve_fixed_values,within_precision
from camera_presets import CameraPresetStore,defaults as preset_defaults,model_key
from camera_snapshot import compare_presets,device_preset_metadata,PAGE_NAMES
from ui_controls import unattended

PIXEL_FORMATS=('','Mono8','BayerRG8','BayerGR8','RGB8Packed','BGR8Packed')


def value_lock_icon(locked, theme_key=DEFAULT_THEME):
    image=QPixmap(20,20);image.fill(Qt.GlobalColor.transparent)
    painter=QPainter(image);painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor(theme_color('#5842b6', theme_key) if locked else '#526377'),1.6))
    painter.setBrush(Qt.BrushStyle.NoBrush);painter.drawRoundedRect(QRectF(4.5,9,11,8),1.5,1.5)
    path=QPainterPath();path.moveTo(7,9);path.lineTo(7,6)
    path.cubicTo(7,1.5,14,1.5,14,6);path.lineTo(14,9 if locked else 6)
    painter.drawPath(path);painter.drawLine(10,12,10,14);painter.end()
    return QIcon(image)


class CameraJob(QThread):
    result=Signal(str,object)
    failed=Signal(str,object)
    progress=Signal(str)

    def __init__(self,action,payload,sdk,parent):super().__init__(parent);self.action=action;self.payload=payload;self.sdk=sdk
    def run(self):
        from diagnostic_log import event,exception
        if self.action=='io':
            try:
                self.result.emit(self.action,read_camera_io(self.payload['uid'],self.sdk))
            except Exception as exc:
                self.failed.emit(str(exc),None)
            return
        event('camera','job_started',action=self.action)
        try:
            if self.action=='scan':data=enumerate_cameras(self.sdk)
            elif self.action=='inspect':data=inspect_camera(self.payload['uid'],self.sdk)
            elif self.action=='compare':data=preview_camera(self.payload['uid'],settings_from_dict(self.payload['settings']),self.sdk)
            elif self.action=='mfa':
                from camera_mfa import import_mfa
                data=import_mfa(self.payload['uid'],self.payload['path'],self.payload['sha256'],self.sdk,self.progress.emit)
            elif self.action=='write_unbacked':data=write_camera(self.payload,self.sdk,self.progress.emit,backup=False)
            else:data=write_camera(self.payload,self.sdk,self.progress.emit)
            self.result.emit(self.action,data)
        except Exception as exc:
            exception('camera','job_failed',exc,action=self.action);self.failed.emit(str(exc),getattr(exc,'report',None))


class LineLamp(QWidget):
    def __init__(self, level):
        super().__init__()
        self.level=level
        self.setFixedSize(12,12)

    def paintEvent(self,event):
        painter=QPainter(self)
        color=theme_color('#5842b6',widget_theme(self)) if self.level is True else '#72869f'
        if self.level is None:
            painter.setPen(QColor('#a2b0bf'))
            painter.drawRect(self.rect().adjusted(1,1,-2,-2))
        else:
            painter.fillRect(self.rect().adjusted(1,1,-1,-1),QColor(color))


class FramePreview(QWidget):
    """Physical coverage illustration, not a simulated captured image."""
    def __init__(self):
        super().__init__()
        self.plan = None
        self.setFixedHeight(148)
        self.setAccessibleName('取图尺寸与材料覆盖示意')
        self.setToolTip('位置为规划示意，实际位置以原图为准。')

    def paintEvent(self, event):
        if not self.plan:
            return
        settings = self.plan['settings']
        metrics = self.plan['metrics']
        width, height = metrics['width'], metrics['height']
        if height is None:
            painter = QPainter(self)
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, '无可用取图高度')
            painter.end()
            return
        coverage_w = width * metrics['x_mm_per_px']
        coverage_h = height * metrics['y_mm_per_px']
        material_w, material_h = settings['target_width_mm'], settings['target_length_mm']
        theme_key = widget_theme(self)
        def color(value):
            return QColor(theme_color(value, theme_key))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color('#242637'))
        painter.drawRoundedRect(QRectF(self.rect()), 10, 10)

        reading_width = min(self.width() * .56, 365)
        alignment = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        painter.setPen(color('#d5d1ee'))
        painter.drawText(QRectF(18, 12, reading_width-24, 21), alignment, '规划取图 · px')
        font = QFont(self.font())
        font.setPixelSize(32)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        reading = f'{width} × {height}'
        while painter.fontMetrics().horizontalAdvance(reading) > reading_width-26 and font.pixelSize() > 14:
            font.setPixelSize(font.pixelSize()-1)
            painter.setFont(font)
        painter.setPen(QColor('#ffffff'))
        painter.drawText(QRectF(17, 34, reading_width-20, 44), alignment, reading)
        painter.setFont(self.font())
        if self.height() >= 128:
            painter.setPen(color('#d6d6e3'))
            painter.drawText(QRectF(18, 82, reading_width-22, 20), alignment,
                             f'覆盖  {coverage_w:.2f} × {coverage_h:.2f} mm')
            painter.setPen(color('#92e9d0'))
            painter.drawText(QRectF(18, 106, reading_width-22, 20), alignment,
                             f'材料  {material_w:g} × {material_h:g} mm')

        plot = QRectF(reading_width+4, 10, max(1,self.width()-reading_width-18), self.height()-36)
        painter.save()
        painter.setClipRect(plot)
        painter.setPen(QPen(color('#3d4053'), 1))
        for x in range(int(plot.left()), int(plot.right()), 16):
            painter.drawLine(x, int(plot.top()), x, int(plot.bottom()))
        for y in range(int(plot.top()), int(plot.bottom()), 16):
            painter.drawLine(int(plot.left()), y, int(plot.right()), y)
        scale = min(plot.width() / max(coverage_w, material_w), plot.height() / max(coverage_h, material_h)) * .86
        for physical_w,physical_h,stroke,fill in (
                (coverage_w, coverage_h, '#edeaff', '#36394e'),
                (material_w, material_h, '#92e9d0', '#376c69')):
            box = QRectF(0, 0, physical_w*scale, physical_h*scale)
            box.moveCenter(plot.center())
            painter.setPen(QPen(color(stroke), 1.5))
            painter.setBrush(color(fill))
            painter.drawRect(box)
        painter.restore()
        painter.setPen(color('#d5d1ee'))
        painter.drawText(QRectF(plot.left(),plot.bottom()+2,plot.width(),20), Qt.AlignmentFlag.AlignCenter,
                         '画面与材料 · 居中示意')
        painter.end()


class PropertyForm:
    """MVS-style parameter/value/unit grid, retaining real typed Qt editors."""
    def __init__(self,page,title):
        self.table=page.table(['参数','设置值','单位']);self.rows={};self.spanned_rows={}
        self.table.horizontalHeader().setSectionResizeMode(0,QHeaderView.ResizeMode.Fixed);self.table.setColumnWidth(0,126)
        self.table.horizontalHeader().setSectionResizeMode(2,QHeaderView.ResizeMode.Fixed);self.table.setColumnWidth(2,70)
        widget=QWidget();widget.setObjectName('CameraForm');layout=QVBoxLayout(widget);layout.setContentsMargins(8,10,8,10);layout.addWidget(self.table);layout.addStretch()
        scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setWidget(widget)
        page.form_tabs.addTab(scroll,title);page.property_forms.append(self)

    def addRow(self,caption,widget=None):
        row=self.table.rowCount();self.table.insertRow(row);self.table.setRowHeight(row,36)
        if widget is None:
            if isinstance(caption,QCheckBox):
                widget=caption;caption=QLabel(widget.text());widget.setText('')
            else:
                self.table.setSpan(row,0,1,3);self.table.setCellWidget(row,0,caption);self.spanned_rows[row]=caption;self.fit();return
        text=caption.text();name,_,unit=text.partition(' / ');caption.setText(name)
        self.table.setCellWidget(row,0,caption);self.table.setCellWidget(row,1,widget)
        self.table.setItem(row,2,QTableWidgetItem(unit));self.rows[widget]=row;self.fit()
        return caption

    def setRowVisible(self,widget,visible):
        self.table.setRowHidden(self.rows[widget],not visible);self.fit()

    def isRowHidden(self,widget):
        return self.table.isRowHidden(self.rows[widget])

    def fit(self):
        for row,widget in self.spanned_rows.items():
            widget.ensurePolished()
            if widget.layout():widget.layout().activate()
            # QSS item padding and the grid consume space outside the cell widget.
            self.table.setRowHeight(row,max(54,widget.minimumSizeHint().height(),widget.sizeHint().height())+10)
        self.table.setFixedHeight(max(30,self.table.horizontalHeader().sizeHint().height())+sum(self.table.rowHeight(i) for i in range(self.table.rowCount()) if not self.table.isRowHidden(i))+4)


class ConditionForm:
    """Working-condition editors; reuse the existing typed controls and signals."""
    def __init__(self,page,title):
        self.page=page;self.entries=[];self.rows={};self.order=[]
        self.widget=QWidget();self.widget.setObjectName('CameraForm');self.grid=QGridLayout(self.widget)
        self.grid.setContentsMargins(10,8,10,8)
        self.grid.setHorizontalSpacing(12);self.grid.setVerticalSpacing(8)
        self.grid.setColumnStretch(0,1);self.grid.setColumnStretch(1,1)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.scroll=QScrollArea();self.scroll.setWidgetResizable(True);self.scroll.setWidget(self.widget)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        page.form_tabs.addTab(self.scroll,title);page.input_forms.append(self)

    def addRow(self,caption,widget=None):
        cell=QWidget(self.widget);cell.setObjectName('CameraFormCell')
        layout=QVBoxLayout(cell);layout.setContentsMargins(0,0,0,0);layout.setSpacing(3)
        if widget is None:
            widget=caption;caption=None
        if caption is not None:
            caption.setWordWrap(True)
            layout.addWidget(caption)
            caption.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        widget.setMinimumWidth(0)
        widget.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
        if isinstance(widget,QComboBox):
            widget.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            widget.setMinimumContentsLength(8)
        editor=(self.page.lockable_number(widget) if self is getattr(self.page,'parameter_form',None)
                and isinstance(widget,QAbstractSpinBox) else widget)
        layout.addWidget(editor)
        span=2 if caption is None else 1
        self.entries.append((widget,cell,span));self.rows[widget]=True
        self.fit()

    def arrange(self,widgets,wide=()):
        self.order=([self.preset_bar] if hasattr(self,'preset_bar') else [])+list(widgets)
        self.entries=[(widget,cell,2 if widget in wide else span) for widget,cell,span in self.entries]
        self.fit()

    def setRowVisible(self,widget,visible):
        if self.rows[widget]!=visible:
            self.rows[widget]=visible;self.fit()
        widget.setVisible(visible)

    def isRowHidden(self,widget):
        return not self.rows[widget]

    def content_height(self):
        margins=self.grid.contentsMargins()
        width=self.scroll.contentsRect().width()-self.scroll.verticalScrollBar().sizeHint().width()-margins.left()-margins.right()
        column_width=max(1,(width-self.grid.horizontalSpacing())//2)
        heights={}
        for index in range(self.grid.count()):
            item=self.grid.itemAt(index);row,_,_,span=self.grid.getItemPosition(index)
            cell=item.widget();layout=cell.layout()
            height=layout.heightForWidth(column_width*span+self.grid.horizontalSpacing()*(span-1))
            if height<0:height=layout.sizeHint().height()
            cell.setMinimumHeight(height)
            heights[row]=max(heights.get(row,0),height)
        return sum(heights.values())+max(0,len(heights)-1)*self.grid.verticalSpacing()+margins.top()+margins.bottom()

    def fit(self):
        while self.grid.count():self.grid.takeAt(0)
        entries=sorted(self.entries,key=lambda entry:self.order.index(entry[0]) if entry[0] in self.order else len(self.order))
        row=column=0
        for widget,cell,span in entries:
            visible=self.rows[widget];cell.setVisible(visible)
            if not visible:continue
            if span==2 and column:row+=1;column=0
            self.grid.addWidget(cell,row,column,1,span)
            column+=span
            if column>=2:row+=1;column=0
        self.grid.invalidate()
        if hasattr(self.page,'advanced_button'):self.page.schedule_input_fit()


class CameraPage(QWidget):
    io_finished=Signal()
    def __init__(self):
        super().__init__();self.setObjectName('CameraPage')
        self.worker=None;self.preview=None;self.last_report=None;self.geometry=None;self.plan=None;self._loading=False
        self.controls={};self.labels={};self.field_forms={};self.field_titles={};self.property_forms=[];self.input_forms=[];self._input_fit_pending=False;self.language='zh';self.output_caps={}
        self.fixed_values={};self.lock_buttons={}
        self.reference_config=reference_settings()
        self.line_inverters={};self.line_read_at=None
        self.frame_choices=None;self.pixel_choices=None
        self.io_worker=None;self.queued_job=None;self.io_error='';self.backup_retry=None
        self.io_timer=QTimer(self);self.io_timer.setSingleShot(True)
        self.io_timer.timeout.connect(self.poll_io)
        self.preset_store=CameraPresetStore();self.page_preset_controls={};self.preset_rename_buttons={}
        self._preset_model=None;self.preset_selections={};self.snapshot=None;self.device_records={}
        self.sdk=discover_mvs();root=QVBoxLayout(self);root.setContentsMargins(0,0,0,0);root.setSpacing(10)
        devices=QFrame();devices.setObjectName('CameraDevices')
        device_layout=QVBoxLayout(devices);device_layout.setContentsMargins(12,8,12,8);device_layout.setSpacing(8)
        tools=QHBoxLayout();tools.setSpacing(8)
        device_title=QLabel('相机设备');device_title.setObjectName('CameraSection');tools.addWidget(device_title)
        self.device_status=QLabel('尚未读取设备');self.device_status.setObjectName('CameraStatus');self.device_status.setWordWrap(True)
        tools.addWidget(self.device_status,1)
        self.language_box=self.styled_combo();self.language_box.addItem('中文','zh');self.language_box.addItem('English','en')
        tools.addWidget(self.language_box)
        self.connection_button=self.button('显示设备栏',lambda:None,tools);self.connection_button.setCheckable(True)
        self.files_button=self.button('配置与文件',lambda:None,tools);menu=QMenu(self.files_button)
        for title,action in [('打开配置',self.open_config),('保存配置',self.save_config),('读取 MFS',self.open_mfs),('设置 MVS 目录',self.choose_sdk)]:menu.addAction(title,action)
        reference_action=QAction('载入 2K 黑白模板（宽 2、高 3）',menu)
        reference_action.triggered.connect(lambda: self.load_from_menu('2K 黑白模板', self.load_reference_config))
        menu.insertAction(menu.actions()[0],reference_action)
        menu.insertAction(menu.actions()[1],QAction('载入 CS050 现场配置',menu,
            triggered=lambda: self.load_from_menu('CS050 现场配置', self.load_cs050_field_reference)))
        self.files_button.setMenu(menu);device_layout.addLayout(tools)
        self.language_box.setProperty('vtRegularHeight',True)
        for widget in (self.language_box,self.connection_button,self.files_button):widget.setFixedSize(114,36)
        self.devices_bar=QWidget();self.devices_bar.setObjectName('CameraDeviceRow');bar=QHBoxLayout(self.devices_bar);bar.setContentsMargins(0,0,0,0)
        self.device=self.styled_combo();self.device.addItem('尚未枚举相机',None);bar.addWidget(self.device,1)
        self.scan_button=self.button('枚举相机',lambda:self.start_job('scan'),bar)
        self.inspect_button=self.button('读取并对比',lambda:self.start_job('inspect'),bar)
        self.mfa_button=self.button('导入 MFA…', self.open_mfa, bar)
        self.mfa_button.setToolTip('将 MFA 文件导入所选设备的 UserSet1')
        tools.insertWidget(2,self.devices_bar,4);self.devices_bar.hide()
        root.addWidget(devices)
        split=QSplitter(Qt.Orientation.Horizontal);root.addWidget(split,1)
        self.form_panel=QWidget();left=QVBoxLayout(self.form_panel);left.setContentsMargins(0,0,6,0);left.setSpacing(8)
        self.camera_type=self.styled_combo()
        for key,preset in PRESETS.items():self.camera_type.addItem(preset['zh'],key)
        self.camera_type.addItem('自定义 / 已连接设备','custom')
        left.addWidget(self.camera_type);self.camera_info=QLabel();self.camera_info.setObjectName('Subtle');self.camera_info.setWordWrap(True);left.addWidget(self.camera_info)
        self.form_tabs=QTabWidget();left.addWidget(self.form_tabs)
        station=ConditionForm(self,'材料与视野');self.parameter_form=station
        encoder=ConditionForm(self,'倍分频');trigger=self.form_tab('采集触发')
        io=PropertyForm(self,'数字 IO');self.io_table=io.table
        self.io_page=self.form_tabs.widget(self.form_tabs.count()-1)
        calibration=self.form_tab('专业标定');image=self.form_tab('成像')
        for page,form in zip(('material','encoder','trigger','io','calibration','imaging'),(station,encoder,trigger,io,calibration,image)):
            self.add_page_presets(form,page)
        self.basic_tab_count=3
        self.combo(station,'optics_method','计算模式',[(option_label(v),v) for v in ('quick','thin_lens')])
        self.number(station,'target_width_mm','材料宽度 / mm',.001,100000,3)
        self.number(station,'target_length_mm','材料长度 / mm',.001,100000,3)
        self.number(station,'measured_product_width_px','材料宽度像素数量 / px',0,65536,3,special='自动估算')
        self.controls['measured_product_width_px'].setToolTip('可填原图上材料实际占用的横向像素。填 0 时按光学参数自动估算。')
        self.combo(station,'framing_source','计算方向',[('材料宽度 → 工作距离','material'),('工作距离 → 视野','distance'),('原有计算配置','legacy')])
        self.number(station,'horizontal_margin_percent','横向总余量 / %',0,1000,2)
        self.number(station,'vertical_margin_percent','纵向总余量 / %',-1,1000,2,special='沿用原毫米留白')
        self.target_fov_fields={};self.target_fov_labels={}
        for key,title in (('target_fov_width_mm','视野宽度（目标宽度） / mm'),('target_fov_height_mm','视野长度（目标长度） / mm')):
            field=QLineEdit();field.setReadOnly(True);field.setStyleSheet('background:#edf0f5; color:#526377;')
            caption=QLabel(title);station.addRow(caption,field)
            self.target_fov_fields[key]=field;self.target_fov_labels[key]=caption
        self.line_results = {}
        for key, title in (('product_aspect_ratio', '长宽比（长 ÷ 宽）'), ('height', '取图高度 / 行')):
            field = QLineEdit()
            field.setReadOnly(True)
            field.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
            caption = QLabel(title)
            caption.setBuddy(field)
            station.addRow(caption, field)
            self.line_results[key] = (caption, field)
        self.optical_mode=self.styled_combo()
        for value in ('wd_to_precision','precision_to_wd','fov'):self.optical_mode.addItem(option_label(value),value)
        self.optical_mode_label=QLabel('原计算方向');calibration.addRow(self.optical_mode_label,self.optical_mode)
        self.number(station,'working_distance_mm','工作距离 / mm',.001,100000,3)
        self.number(station,'focal_length_mm','镜头焦距 / mm',0,1000,3,special='请填写')
        self.number(station,'pixel_pitch_um','像元尺寸 / μm',0,1000,3,special='请填写')
        self.number(station,'principal_plane_offset_mm','主平面偏移 / mm',-10000,10000,3)
        self.controls['principal_plane_offset_mm'].setToolTip('u = 工作距离 + 偏移。若WD从镜头前端量起，主平面在前端后方时填正值；未知填0，仅作模型估算。')
        self.number(calibration,'fov_width_mm','实测全幅 X / mm',.001,100000,3)
        self.number(calibration,'fov_height_mm','实测全幅 Y / mm',.001,100000,3)
        self.number(calibration,'x_mm_per_px','横向精度 / mm/px',.000001,1000,6)
        self.controls['x_mm_per_px'].setToolTip('线扫为横向光学精度；纵向由工位Y标定决定。镜头参数为近似估算。')
        self.number(station,'image_horizontal_margin_mm','左右总留边 / mm',0,100000,3)
        self.number(station,'image_vertical_margin_mm','前后总留白 / mm',0,100000,3)
        self.check(trigger,'frame_trigger_enabled','启用帧触发')
        self.frame_trigger_group=self.trigger_group(trigger,'frame_line','帧触发','Line3')
        self.number(trigger,'frame_delay_us','帧触发延时 / μs',-1,100000000,3,special='保持现状')
        self.line_trigger_group=QWidget();line_layout=QVBoxLayout(self.line_trigger_group);line_layout.setContentsMargins(0,6,0,10);line_layout.setSpacing(8)
        self.line_trigger_title=QLabel('行触发');self.line_trigger_title.setStyleSheet('font-weight:600;');line_layout.addWidget(self.line_trigger_title)
        self.line_trigger_source=self.styled_combo()
        for value in ('FrequencyConverter','EncoderModuleOut','Line0','Line1','Line2','Line3','Line4','Software'):self.line_trigger_source.addItem(option_label(value),value)
        self.controls['line_source']=self.line_trigger_source;self.labels['line_source']=self.line_trigger_title;self.field_titles['line_source']='行触发'
        self.line_trigger_source.currentIndexChanged.connect(self.changed)
        line_layout.addWidget(self.line_trigger_source);trigger.addRow(self.line_trigger_group)
        self.encoder_trigger_group=self.trigger_group(trigger,'encoder_line','编码器 A 相输入','Line1')
        inputs=[('未连接','NA')]+[('Line'+str(i),'Line'+str(i)) for i in range(5)]
        self.combo(trigger,'encoder_source_b','编码器 B 相输入',inputs)
        self.combo(trigger,'encoder_output_mode','编码器输出方向',[(option_label(v),v) for v in ('AnyDirection','ForwardOnly','BackwardOnly')])
        self.combo(trigger,'encoder_counter_mode','编码器计数方向',[(option_label(v),v) for v in ('IgnoreDirection','FollowDirection','BackwardDirection')])
        self.combo(trigger,'converter_input_source','分频器输入源',[(option_label(v),v) for v in ('EncoderModuleOut','Line0','Line1','Line2','Line3','Line4','NA')])
        self.combo(trigger,'converter_alignment','分频器信号对准沿',[('跟随行触发边沿',''),('下降沿','FallingEdge'),('上升沿','RisingEdge')])
        self.controls['converter_alignment'].setToolTip('接收信号与生成信号的转换/对齐关系；不是编码器计数倍率。旧配置空值沿用行触发边沿。')
        self.trigger_help=QLabel();self.trigger_help.setWordWrap(True);self.trigger_help.setObjectName('Subtle');trigger.addRow(self.trigger_help)
        self.combo(calibration,'kind','相机类型',[('线扫','line'),('面阵','area')])
        self.combo(calibration,'precision_source','精度来源',[('实测视野','fov'),('已知精度','precision'),('镜头估算','optics')])
        self.combo(calibration,'optics_direction','计算方向',[('工作距离 → 精度','wd_to_precision'),('精度 → 工作距离','precision_to_wd')])
        self.integer(calibration,'sensor_width','传感器宽度 / px',1,65536)
        self.integer(calibration,'sensor_height','传感器高度 / px',1,65536)
        self.text(calibration,'camera_model_id','型号记录')
        self.number(calibration,'y_mm_per_px','Y 精度 / mm/px',.000001,1000,6)
        self.number(image,'products_per_minute','最高产能 / 片/分',.01,100000,2)
        self.integer(encoder,'encoder_resolution','编码器分辨率 / P/R',1,MAX_ENCODER_COUNT)
        self.combo(encoder,'encoder_input_multiplier','输入倍率',[(f'×{value}',value) for value in (1,2,4)])
        self.controls['encoder_input_multiplier'].setToolTip('按实际信号链选择倍率，用于计算有效脉冲。更改此项不会设置相机的硬件倍率。')
        self.encoder_count_label = QLabel('每周期有效脉冲')
        self.encoder_count_result = QLineEdit()
        self.encoder_count_result.setReadOnly(True)
        self.encoder_count_result.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.encoder_count_label.setBuddy(self.encoder_count_result)
        encoder.addRow(self.encoder_count_label,self.encoder_count_result)
        self.check(encoder,'auto_frequency','自动选择倍分频')
        self.integer(encoder,'pre_divider','预分频 PreDivider',1,5)
        self.integer(encoder,'multiplier','倍频 Multiplier',1,5)
        self.integer(encoder,'post_divider','后分频 PostDivider',1,5)
        self.combo(io,'frame_selector','帧触发选择器',[('FrameBurstStart','FrameBurstStart'),('FrameStart','FrameStart')])
        self.combo(io,'frame_edge','帧触发边沿',[('上升沿','RisingEdge'),('下降沿','FallingEdge')])
        self.combo(io,'line_edge','行触发边沿',[('下降沿','FallingEdge'),('上升沿','RisingEdge')])
        self.combo(io,'input_format','输入电气格式',[('保持现状',''),('差分','Differential')],editable=False)
        self.integer(io,'a_debounce_ns','A 相消抖 / ns',0,100000000)
        self.integer(io,'z_debounce_ns','帧触发消抖 / ns',0,100000000)
        lines=[('Line'+str(i),'Line'+str(i)) for i in range(5)]
        self.check(io,'output0_enabled','启用输出 1');self.combo(io,'output0_line','输出 1 信号线',lines)
        self.combo(io,'output0_source','输出 1 信号源',[(option_label(v),v) for v in ('ExposureStartActive','SoftTriggerActive')])
        self.check(io,'output4_enabled','启用输出 2');self.combo(io,'output4_line','输出 2 信号线',lines)
        self.combo(io,'output4_source','输出 2 信号源',[(option_label(v),v) for v in ('ExposureStartActive','SoftTriggerActive')])
        self.combo(io,'output_mode','输出模式',[('频闪','Strobe'),('输出','Output')])
        self.check(io,'strobe_enable','启用频闪')
        self.integer(io,'strobe_duration_us','输出 2 脉宽 / μs',0,100000000)
        self.integer(io,'strobe_delay_us','频闪延时 / μs',-1,100000000,special='保持现状')
        self.integer(io,'strobe_pre_delay_us','频闪提前量 / μs',-1,100000000,special='保持现状')
        self.build_line_panel(io)
        self.text(image,'device_name','相机名称 DeviceUserID')
        self.number(image,'exposure_us','曝光 / μs',.01,100000000,3)
        self.number(image,'gain','增益 Gain',0,10000,4)
        self.combo(image,'compression','HB 压缩',[('保持现状',''),('关闭','Off'),('HB','HB')])
        self.integer(image,'digital_shift','数字位移',-1,32,special='保持现状')
        self.text(image,'preamp_gain','前置增益（空=保持）')
        self.combo(image,'pixel_format','像素格式',[(value or '保持现状',value) for value in PIXEL_FORMATS],editable=False)
        self.check(image,'reverse_x','水平翻转')
        self.number(image,'black_level','黑电平（-1=保持）',-1,65535,2)
        self.integer(image,'width_override','Width / px',0,65536,special='自动计算')
        self.integer(image,'height_override','ROI 高度 / px',0,1000000,special='全幅')
        self.area_roi_height = self.controls['height_override']
        self.area_roi_height.setSuffix(' px')
        self.area_height_label = self.labels['height_override']
        self.check(image,'centered_x','X 居中');self.integer(image,'offset_x','OffsetX / px',0,65536)
        self.integer(image,'offset_y','OffsetY / px',0,65536)
        self.number(image,'line_rate_override','手动行频 / Hz',0,100000000,0,special='请填写')
        self.check(image,'limit_line_rate','启用手动行频')
        self.check(image,'require_square','要求方形像素');self.number(image,'square_tolerance_percent','X/Y 允许差异 / %',0,100,2)
        self.advanced_button=self.button('更多参数',lambda:None,left);self.advanced_button.setCheckable(True);self.advanced_button.toggled.connect(self.toggle_advanced)
        station.arrange([self.controls[key] for key in ('optics_method','working_distance_mm','target_width_mm','target_length_mm',
            'horizontal_margin_percent')] + [self.line_results['product_aspect_ratio'][1], self.controls['measured_product_width_px'],
            self.line_results['height'][1], self.controls['vertical_margin_percent']] + list(self.target_fov_fields.values()) +
            [self.controls[key] for key in ('focal_length_mm','pixel_pitch_um','principal_plane_offset_mm')])
        encoder.arrange([self.controls[key] for key in ('encoder_resolution','encoder_input_multiplier')]
            + [self.encoder_count_result]
            + [self.controls[key] for key in ('auto_frequency','pre_divider','multiplier','post_divider')],
            wide=(self.encoder_count_result,))
        left.addStretch(1)
        self.form_tabs.currentChanged.connect(self.schedule_input_fit)
        self.toggle_advanced(False)
        self.camera_type.currentIndexChanged.connect(self.preset_changed)
        self.optical_mode.currentIndexChanged.connect(self.optical_mode_changed)
        self.language_box.currentIndexChanged.connect(self.language_changed)
        split.addWidget(self.form_panel)
        self.result_tabs=QTabWidget();split.addWidget(self.result_tabs)
        right=QWidget();right.setObjectName('CameraResults');right_layout=QVBoxLayout(right);right_layout.setContentsMargins(12,10,12,10);right_layout.setSpacing(8)
        right_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self.frame_preview=FramePreview();right_layout.addWidget(self.frame_preview)
        self.metrics=self.table(['计算项','结果','单位']);self.metrics.setObjectName('CameraMetrics')
        self.metrics.setShowGrid(False);self.metrics.verticalHeader().setDefaultSectionSize(28)
        header=self.metrics.horizontalHeader();header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(2,QHeaderView.ResizeMode.Fixed);self.metrics.setColumnWidth(2,74)
        self.metrics.setFixedHeight(204);right_layout.addWidget(self.metrics)
        self.optics_summary=QLabel();self.optics_summary.setWordWrap(True);self.optics_summary.setObjectName('Subtle');right_layout.addWidget(self.optics_summary)
        self.summary=QLabel();self.summary.setWordWrap(True);self.summary.setObjectName('Subtle');right_layout.addWidget(self.summary)
        self.details_button=self.button('查看参数明细',lambda:None,right_layout);self.details_button.setCheckable(True)
        self.details_button.setObjectName('CameraDetails')
        self.result_space=QWidget();self.result_space.setObjectName('CameraResults');right_layout.addWidget(self.result_space,1)
        self.tabs=QTabWidget();right_layout.addWidget(self.tabs,1);self.tabs.hide();self.details_button.toggled.connect(self.toggle_details)
        self.node_table=self.table(['选择器 / 上下文','节点','计划值']);self.tabs.addTab(self.node_table,'节点计划')
        diff_page=QWidget();diff_page.setObjectName('CameraReview');diff_layout=QVBoxLayout(diff_page);diff_layout.setContentsMargins(12,12,12,12)
        filters=QHBoxLayout();self.diff_scope=self.styled_combo();self.diff_scope.addItem('当前参数页',False);self.diff_scope.addItem('全部参数',True);filters.addWidget(self.diff_scope)
        self.diff_only=QCheckBox('仅看差异');filters.addWidget(self.diff_only);filters.addStretch();diff_layout.addLayout(filters)
        self.diff_summary=QLabel('选择设备后点击“读取并对比”。');self.diff_summary.setWordWrap(True);diff_layout.addWidget(self.diff_summary)
        self.preset_table=self.table(['参数 / 上下文','设备当前值','所选预设值','状态']);diff_layout.addWidget(self.preset_table,1)
        plan_page=QWidget();plan_page.setObjectName('CameraReview');plan_layout=QVBoxLayout(plan_page);plan_layout.setContentsMargins(12,12,12,12)
        self.write_status=QLabel('先读取设备，再校验当前设置的计算结果。');self.write_status.setWordWrap(True);plan_layout.addWidget(self.write_status)
        self.compare_table=self.table(['上下文 / 节点','设备当前值','计算后待写值','校验结果']);plan_layout.addWidget(self.compare_table,1)
        self.log=QPlainTextEdit();self.log.setReadOnly(True)
        self.diff_scope.currentIndexChanged.connect(self.refresh_preset_comparison);self.diff_only.toggled.connect(self.refresh_preset_comparison)
        self.form_tabs.currentChanged.connect(self.refresh_preset_comparison)
        self.connection_button.toggled.connect(self.toggle_connection)
        self.result_scroll=QScrollArea();self.result_scroll.setWidgetResizable(True);self.result_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.result_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff);self.result_scroll.setWidget(right)
        self.result_tabs.addTab(self.result_scroll,'计算结果');self.result_tabs.addTab(diff_page,'预设对比');self.result_tabs.addTab(plan_page,'写入计划');self.result_tabs.addTab(self.log,'执行记录')
        split.setStretchFactor(0,0);split.setStretchFactor(1,1);split.setSizes([455,705])
        self.device_actions=QFrame();self.device_actions.setObjectName('CameraActions')
        actions=QHBoxLayout(self.device_actions);actions.setContentsMargins(10,7,10,7);actions.setSpacing(8)
        self.export_button=self.button('保存记录',self.export_report,actions);actions.addStretch()
        self.compare_button=self.button('校验并生成写入计划',lambda:self.start_job('compare'),actions)
        self.write_button=self.button('写入相机并保存',self.start_write,actions);self.write_button.setObjectName('Primary');root.addWidget(self.device_actions)
        self.form_panel.setMinimumWidth(450)
        self.progress=QProgressBar();self.progress.setFixedHeight(5);self.progress.setTextVisible(False);self.progress.hide();root.addWidget(self.progress)
        self.message=QLabel();self.message.setObjectName('Message');self.message.setWordWrap(True);self.message.setTextFormat(Qt.TextFormat.PlainText);root.addWidget(self.message)
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.timeout.connect(self.recalculate)
        self.device.currentIndexChanged.connect(self.device_changed)
        self.load_settings(self.reference_config)
        self.notify('已载入 MV-CL024-91GM 工位配置。')
        self.refresh_preset_comparison();self.connection_button.setChecked(True)
        if self.preset_store.load_error:self.notify('预设文件读取失败，暂用本机型基础配置：'+self.preset_store.load_error,True)
        elif self.preset_store.load_notice:self.notify(self.preset_store.load_notice)

    @staticmethod
    def button(text,slot,layout):
        result=QPushButton(text);result.clicked.connect(slot);layout.addWidget(result);return result

    def add_page_presets(self,form,page):
        compact = isinstance(form, ConditionForm)
        bar=QWidget();bar.setObjectName('CameraFormCell')
        layout=QHBoxLayout(bar) if compact else QVBoxLayout(bar)
        layout.setContentsMargins(0,0,0,0);layout.setSpacing(6)
        choice=self.styled_combo();choice.setProperty('vtRegularHeight',True)
        for slot in range(2):choice.addItem('',slot)
        choice.setAccessibleName(PAGE_NAMES[page]+'预设');layout.addWidget(choice,1)
        if compact:
            apply=self.button('套用本页',lambda:self.apply_page_preset(page),layout)
            more=QPushButton('⋯');more.setAccessibleName('预设选项');menu=QMenu(more);more.setMenu(menu)
            save=menu.addAction('保存到此预设',lambda:self.save_page_preset(page))
            self.preset_rename_buttons[page]=menu.addAction('重命名',lambda:self.rename_page_preset(page))
            layout.addWidget(more)
        else:
            row=QHBoxLayout();row.setSpacing(8);layout.addLayout(row)
            apply=self.button('套用本页',lambda:self.apply_page_preset(page),row)
            save=self.button('保存当前',lambda:self.save_page_preset(page),row)
            self.preset_rename_buttons[page]=self.button('重命名',lambda:self.rename_page_preset(page),row);row.addStretch()
        self.page_preset_controls[page]=(choice,apply,save);form.addRow(bar);style_control(choice)
        choice.currentIndexChanged.connect(self.refresh_preset_comparison)
        if isinstance(form,ConditionForm):form.preset_bar=bar

    def preset_model(self):
        device=self.connected_device()
        return device['model'] if device else self.controls['camera_model_id'].text()

    def refresh_preset_choices(self,force=False):
        if len(self.page_preset_controls)!=6:return
        model=self.preset_model();key=model_key(model)
        if not force and self._preset_model==key and getattr(self,'_preset_store_id',None)==id(self.preset_store):return
        if self._preset_model is not None:
            self.preset_selections[self._preset_model]={p:control[0].currentIndex() for p,control in self.page_preset_controls.items()}
        slots=self.preset_selections.get(key,{})
        for page,(choice,_,_) in self.page_preset_controls.items():
            blocked=choice.blockSignals(True)
            for slot in range(2):
                label=self.preset_store.label(page,slot,model);choice.setItemText(slot,label)
                choice.setItemData(slot,PAGE_NAMES[page]+' · '+label,Qt.ItemDataRole.ToolTipRole)
            choice.setCurrentIndex(slots.get(page,0));choice.setToolTip(choice.currentText()+'\n'+PAGE_NAMES[page])
            choice.blockSignals(blocked)
        self._preset_model=key;self._preset_store_id=id(self.preset_store);self.refresh_preset_comparison()

    def rename_page_preset(self,page):
        from PySide6.QtWidgets import QInputDialog
        model=self.preset_model();slot=self.page_preset_controls[page][0].currentIndex()
        name,ok=QInputDialog.getText(self,'重命名预设',self.preset_store.label(page,slot,model),text=self.preset_store.name(page,slot,model))
        if not ok:return
        try:
            self.preset_store.rename(page,slot,model,name);self.refresh_preset_choices(True)
            self.notify('预设名称已保存：'+self.preset_store.label(page,slot,model))
        except Exception as exc:self.notify('重命名失败：'+str(exc),True)

    def apply_page_preset(self,page):
        try:
            slot=self.page_preset_controls[page][0].currentIndex();before=self.settings(validate=False)
            model=self.preset_model();values=self.preset_store.values(page,slot,model)
            if not values:self.notify('本机型尚无'+PAGE_NAMES[page]+'预设内容，请先配置并保存当前页。');return
            if page=='io':values.setdefault('line_inverters',{})
            settings=self.match_device_settings(replace(before,**values))
            if page=='imaging' and settings.width_override+settings.offset_x>settings.sensor_width:
                raise CameraError('本页预设ROI超出当前相机宽度，请调整后保存为该机型预设。')
            if (settings.kind,settings.sensor_width,settings.camera_model_id)!=(before.kind,before.sensor_width,before.camera_model_id):self.geometry=None;self.output_caps={};self.line_read_at=None
            self.load_settings(settings,preserve_locks=page!='material')
            if self.plan is None:return
            self.notify('已载入 '+self.preset_store.label(page,slot,model)+'。'+('；'.join(self.plan['blocking']) if self.plan and self.plan['blocking'] else '可继续调整并生成写入计划。'))
        except Exception as exc:self.notify(str(exc),True)

    def save_page_preset(self,page):
        try:
            slot=self.page_preset_controls[page][0].currentIndex()
            model=self.preset_model()
            if not unattended() and self.preset_store.values(page,slot,model) and not self.ask(
                    '覆盖相机预设', '保存后将覆盖「'+self.preset_store.label(page,slot,model)+'」当前页的参数。', '覆盖预设'):
                return
            self.preset_store.save(page,slot,self.settings(validate=False),model)
            self.refresh_preset_choices(True);self.notify('已保存 '+self.preset_store.label(page,slot,model)+' · '+PAGE_NAMES[page]+'。')
        except Exception as exc:self.notify('预设保存失败：'+str(exc),True)

    def refresh_preset_comparison(self,*_):
        if not hasattr(self,'preset_table') or len(self.page_preset_controls)!=6:return
        model=self.preset_model()
        for page,(choice,_,_) in self.page_preset_controls.items():choice.setToolTip(PAGE_NAMES[page]+' · '+choice.currentText())
        pages={page:{'slot':control[0].currentIndex(),'model':model,'name':self.preset_store.name(page,control[0].currentIndex(),model),'values':self.preset_store.values(page,control[0].currentIndex(),model)}
               for page,control in self.page_preset_controls.items()}
        current=list(PAGE_NAMES)[max(0,self.form_tabs.currentIndex())]
        rows=compare_presets(self.snapshot,pages)
        self.preset_comparison_report={'schema':'vt-camera-preset-comparison/1','model':model,'snapshot':self.snapshot,'selected_presets':device_preset_metadata(pages,rows),'rows':rows}
        if not self.diff_scope.currentData():rows=[r for r in rows if r['page']==current]
        has_device_parameters=bool(rows)
        differences=sum(r['status'] in ('不同','预设超范围','预设机型不匹配') for r in rows)
        if self.diff_only.isChecked():rows=[r for r in rows if r['status']!='一致']
        source=(model or '自定义机型')+' · '+('各页所选预设' if self.diff_scope.currentData() else PAGE_NAMES[current]+' · '+pages[current]['name'])
        state='待读取设备' if not self.snapshot else str(differences)+' 项差异'
        if not has_device_parameters:state='本页无可对比的相机参数'
        self.diff_summary.setText(source+' · '+state)
        def display(value):
            if value is None:return '—'
            if type(value) is bool:return '启用' if value else '关闭'
            return option_label(value,self.language) if isinstance(value,str) else str(value)
        values=[]
        for r in rows:
            name=FIELD_LABELS.get(r['field'],r['field']) if self.language=='en' else self.field_titles.get(r['field'],r['field']).split(' / ')[0]
            if r['field']=='line_inverters' and self.language!='en':name='线路反转'
            if r['entry'] and r['entry']['selectors']:name+=' · '+','.join(str(v) for v in r['entry']['selectors'].values())
            values.append([name,display(r['before']),display(r['value']),r['status']])
        self.fill(self.preset_table,values)
        for i,r in enumerate(rows):
            detail=PAGE_NAMES[r['page']]+' · '+self.preset_store.label(r['page'],r['slot'],model)
            if r['entry']:detail+='\n'+str(r['entry'])
            if r['detail']:detail+='\n'+r['detail']
            for j in range(4):self.preset_table.item(i,j).setToolTip(detail+'\n'+self.preset_table.item(i,j).text())
            if r['status'] in ('不同','预设超范围','预设机型不匹配'):self.preset_table.item(i,3).setForeground(QColor('#9b431b'))

    def invalidate_preview(self):
        self.preview=None;self.write_button.setEnabled(False);self.compare_table.setRowCount(0)
        self.write_status.setText('当前设置尚未校验，请生成写入计划。')

    def connected_device(self):
        uid=self.selected_uid()
        if uid and self.geometry and self.geometry.get('device',{}).get('uid')==uid:return self.geometry['device']
        return self.device_records.get(uid)

    def match_device_settings(self,settings):
        """Device identity wins over file/page presets; keep workstation and imaging inputs."""
        device=self.connected_device()
        if not device:return settings
        geometry=self.geometry or {};model=device.get('model','');matched=model_preset(model)
        changed=model_identity(settings.camera_model_id)!=model_identity(model)
        values={'camera_model_id':matched['model'] if matched else model}
        if matched:
            values.update({key:matched[key] for key in ('kind','sensor_width','sensor_height','pixel_pitch_um','focal_length_mm')})
        elif changed:
            values.update(pixel_pitch_um=0,focal_length_mm=0)
        scan=geometry.get('scan_type','').lower()
        if 'line' in scan:values['kind']='line'
        elif 'area' in scan:values['kind']='area'
        if geometry.get('sensor_width'):values['sensor_width']=geometry['sensor_width']
        if values.get('kind',settings.kind)=='area' and geometry.get('sensor_height'):values['sensor_height']=geometry['sensor_height']
        kind=values.get('kind',settings.kind)
        if kind=='area' and settings.kind!='area' and settings.framing_source!='legacy':
            values['framing_source']='distance'
        if kind!=settings.kind or changed or matched and 'frame_selector' in matched:
            values['frame_selector']=preferred_frame_selector(model,kind)
        previous=model_preset(settings.camera_model_id) or {}
        paired=kind==settings.kind=='area' and previous.get('field_reference') and (matched or {}).get('field_reference')
        if changed and matched and matched.get('field_reference'):
            values['pixel_format']=matched['field_pixel_format']
        if changed and not paired:
            values.update(line_inverters={},frame_trigger_enabled=True,frame_delay_us=-1,
                          strobe_delay_us=-1,strobe_pre_delay_us=-1)
            if kind=='area' and settings.kind=='area' and (previous.get('strobe_outputs') or (matched or {}).get('strobe_outputs')):
                values.update(frame_line='Line0',output0_enabled=False,output4_enabled=False,
                              output_mode='Strobe' if (matched or {}).get('strobe_outputs') else 'Output')
            if model_identity(settings.camera_model_id)==model_identity(self.reference_config.camera_model_id):
                values.update(output0_source='ExposureStartActive',output4_enabled=False)
                if kind=='area':values['output0_enabled']=False
        if matched and kind=='area' and settings.kind!='area' and 'frame_inputs' in matched:
            values.update(frame_line='Line0',input_format='',width_override=0,height_override=0,
                          offset_x=0,offset_y=0,centered_x=True,output0_enabled=False,
                          output4_enabled=False,output0_line='Line1',output4_line='Line2',
                          output_mode='Strobe' if matched.get('strobe_outputs') else 'Output',line_inverters={},exposure_us=matched['reference_exposure_us'],
                          pixel_format=matched.get('field_pixel_format','' if matched['color'] else 'Mono8'))
        for key,value in values.items():
            # Material/distance locks remain; a previous sensor/lens cannot pin another device.
            if key in self.fixed_values and self.fixed_values[key]!=value:
                self.fixed_values.pop(key)
        result=replace(settings,**values)
        if result!=settings:
            from diagnostic_log import event
            event('camera','device_model_matched',device=device,previous_model=settings.camera_model_id,
                  model=result.camera_model_id,source='device_readback' if geometry else 'enumeration')
        return result

    @staticmethod
    def table(headers):
        table=QTableWidget(0,len(headers));table.setHorizontalHeaderLabels(headers);table.verticalHeader().hide()
        table.setObjectName('ScriptTable')
        table.setAlternatingRowColors(True);table.setWordWrap(False);table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers);table.verticalHeader().setDefaultSectionSize(34)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch);return table

    def form_tab(self,title):
        widget=QWidget();widget.setObjectName('CameraForm');form=QFormLayout(widget);form.setContentsMargins(10,12,12,12);form.setVerticalSpacing(10)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setWidget(widget);self.form_tabs.addTab(scroll,title);return form

    def register(self,form,key,label,widget):
        self.controls[key]=widget;self.field_forms[key]=form;self.field_titles[key]=label
        caption=QLabel(label);caption.setWordWrap(True);self.labels[key]=caption;form.addRow(caption,widget)
        return widget

    def lockable_number(self,editor):
        key=next(key for key,widget in self.controls.items() if widget is editor)
        editor.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        editor.setStyleSheet('QAbstractSpinBox {border-top-right-radius:0; border-bottom-right-radius:0;}'
                             'QAbstractSpinBox[vtValueLocked="true"] {background:#edf0f5; color:#526377;}')
        wrapper=QWidget();wrapper.setMinimumWidth(0)
        row=QHBoxLayout(wrapper);row.setContentsMargins(0,0,0,0);row.setSpacing(0)
        row.addWidget(editor,1)
        button=QToolButton();button.setCheckable(True);button.setFixedSize(34,36);button.setIconSize(QSize(20,20))
        button.setObjectName('ValueLock')
        self.lock_buttons[key]=button;row.addWidget(button)
        button.toggled.connect(lambda checked,key=key:self.toggle_value_lock(key,checked))
        button.setIcon(value_lock_icon(False))
        return wrapper

    def refresh_value_locks(self):
        for key,button in self.lock_buttons.items():
            locked=key in self.fixed_values;editor=self.controls[key]
            editor.setReadOnly(locked)
            if editor.property('vtValueLocked')!=locked:
                editor.setProperty('vtValueLocked',locked);editor.style().unpolish(editor);editor.style().polish(editor)
            button.setIcon(value_lock_icon(locked, widget_theme(self)))
            name=FIELD_LABELS.get(key,key) if self.language=='en' else self.field_titles[key].split(' / ')[0]
            text=(('Unlock ' if locked else 'Fix ')+name) if self.language=='en' else (('解除固定：' if locked else '固定数值：')+name)
            button.setToolTip(text);button.setAccessibleName(text)

    def toggle_value_lock(self,key,locked):
        if self._loading:return
        if locked:
            self.controls[key].interpretText();self.fixed_values[key]=self.controls[key].value()
        else:self.fixed_values.pop(key,None)
        self.refresh_value_locks();self.recalculate()

    def clear_value_locks(self):
        self.fixed_values.clear()
        for button in self.lock_buttons.values():
            blocked=button.blockSignals(True);button.setChecked(False);button.blockSignals(blocked)
        self.refresh_value_locks()

    def set_calculated_value(self,key,value):
        widget=self.controls[key]
        if key in self.fixed_values:
            decimals={key:widget.decimals()}
            if not within_precision(key,value,self.fixed_values[key],decimals):
                raise CameraError('固定值冲突：'+self.field_titles[key].split(' / ')[0]+'不能随计算改变，请解除锁定或调整其他条件。')
            return
        if not widget.minimum()<=value<=widget.maximum():raise CameraError('计算结果超出输入范围：'+self.field_titles[key])
        blocked=widget.blockSignals(True);widget.setValue(value);widget.blockSignals(blocked)

    def number(self,form,key,label,low,high,decimals,special=None):
        widget=QDoubleSpinBox();widget.setDecimals(decimals);widget.setRange(low,high);widget.setKeyboardTracking(False)
        if special:widget.setSpecialValueText(special)
        self.register(form,key,label,widget);widget.valueChanged.connect(lambda _,key=key:self.parameter_changed(key))

    def integer(self,form,key,label,low,high,special=None):
        widget=QSpinBox();widget.setRange(low,high);widget.setKeyboardTracking(False)
        if special:widget.setSpecialValueText(special)
        self.register(form,key,label,widget);widget.valueChanged.connect(lambda _,key=key:self.parameter_changed(key))

    def combo(self,form,key,label,items,editable=False):
        widget=self.styled_combo();widget.setEditable(editable)
        for text,value in items:widget.addItem(text,value)
        self.register(form,key,label,widget);widget.currentIndexChanged.connect(lambda _,key=key:self.parameter_changed(key))
        if editable:widget.editTextChanged.connect(self.changed)

    @staticmethod
    def styled_combo():
        return make_combo()

    def text(self,form,key,label):
        widget=QLineEdit();self.register(form,key,label,widget);widget.textChanged.connect(self.changed)

    def check(self,form,key,label):
        widget=QCheckBox(label);widget.setMinimumHeight(28);self.controls[key]=widget;self.field_forms[key]=form;self.field_titles[key]=label
        caption=form.addRow(widget)
        if isinstance(caption,QLabel):self.labels[key]=caption
        widget.toggled.connect(self.changed)

    def trigger_group(self,form,key,title,default):
        group=QWidget();layout=QVBoxLayout(group);layout.setContentsMargins(0,6,0,10);layout.setSpacing(8)
        label=QLabel(title);label.setStyleSheet('font-weight:600;');layout.addWidget(label)
        choice=self.styled_combo()
        for i in range(5):choice.addItem('Line'+str(i),'Line'+str(i))
        choice.setCurrentIndex(choice.findData(default));layout.addWidget(choice);choice.currentIndexChanged.connect(self.changed)
        self.controls[key]=choice;self.labels[key]=label;self.field_titles[key]=title
        form.addRow(group);return group

    def preset_changed(self,*args):
        if self._loading:return
        if self.connected_device():self.sync_preset();return
        preset=PRESETS.get(self.camera_type.currentData())
        if not preset:
            s=self.settings(validate=False)
            if model_identity(s.camera_model_id)==model_identity(self.reference_config.camera_model_id):
                s.output0_source='ExposureStartActive';s.output4_enabled=False;s.line_inverters={}
            s.camera_model_id='';self.load_settings(s,preserve_locks=True);return
        s=self.settings(validate=False)
        self.pixel_choices=None
        previous=model_preset(s.camera_model_id) or {}
        if s.kind=='area' and previous.get('field_reference') and preset.get('field_reference'):
            self.load_settings(replace(s,camera_model_id=preset['model'],pixel_format=preset['field_pixel_format']),preserve_locks=True)
            return
        s.line_inverters={}
        if s.framing_source!='legacy':s.framing_source='distance' if preset['kind']=='area' else 'material'
        for key in ('kind','sensor_width','sensor_height','pixel_pitch_um'):setattr(s,key,preset[key])
        s.camera_model_id=preset['model'];s.focal_length_mm=preset['focal_length_mm']
        s.pixel_format=preset.get('field_pixel_format','' if preset['color'] else 'Mono8')
        s.width_override=s.height_override=0;s.centered_x=True;s.offset_x=s.offset_y=0
        s.frame_selector=preferred_frame_selector(s.camera_model_id,s.kind)
        s.frame_trigger_enabled=True
        s.frame_delay_us=s.strobe_delay_us=s.strobe_pre_delay_us=-1
        s.frame_line='Line3' if s.kind=='line' else 'Line0';s.frame_edge='RisingEdge'
        if s.kind=='line':
            s.encoder_line='Line1';s.line_edge='FallingEdge';s.input_format='Differential'
            s.encoder_source_b='NA';s.encoder_output_mode='AnyDirection';s.encoder_counter_mode='IgnoreDirection'
            s.converter_input_source='EncoderModuleOut';s.converter_alignment='FallingEdge'
            s.a_debounce_ns=300;s.z_debounce_ns=1000;s.pre_divider=1;s.multiplier=3;s.post_divider=1
            s.output0_enabled=True;s.output0_line='Line0';s.output0_source='ExposureStartActive'
            s.output4_enabled=False;s.output4_line='Line4';s.output4_source='SoftTriggerActive'
        else:
            s.input_format='';s.output0_enabled=False;s.output4_enabled=False;s.compression=''
            s.output0_line='Line1';s.output4_line='Line2';s.output_mode='Strobe' if preset.get('strobe_outputs') else 'Output'
            if s.exposure_us<preset['reference_exposure_us']:
                s.exposure_us=preset['reference_exposure_us']
        for key,value in self.fixed_values.items():
            editor = self.controls[key]
            precision = editor.decimals() if isinstance(editor, QDoubleSpinBox) else 0
            if not within_precision(key,getattr(s,key),value,{key:precision}):
                self.sync_preset();self.preview=None;self.update_actions()
                self.notify('新相机参数与固定值冲突，请先解除'+self.field_titles[key].split(' / ')[0]+'锁定。',True);return
        self.geometry=None;self.output_caps={};self.line_read_at=None;self.load_settings(s,preserve_locks=True)

    def sync_preset(self):
        kind=self.controls['kind'].currentData();width=self.controls['sensor_width'].value();height=self.controls['sensor_height'].value()
        key=next((name for name,p in PRESETS.items() if p['model']==self.controls['camera_model_id'].text() and p['kind']==kind and p['sensor_width']==width and p['sensor_height']==height and abs(p['pixel_pitch_um']-self.controls['pixel_pitch_um'].value())<.0001),'custom')
        if self.camera_type.findData(key)<0:self.camera_type.addItem(option_label(key,self.language),key)
        previous=self.camera_type.blockSignals(True);self.camera_type.setCurrentIndex(self.camera_type.findData(key));self.camera_type.blockSignals(previous)
        preset=PRESETS.get(key);spec=str(width)+(' × '+str(height) if kind=='area' else '')+' px'
        model=self.controls['camera_model_id'].text()
        self.camera_type.setItemText(self.camera_type.findData('custom'),model+' · '+('Custom' if self.language=='en' else '自定义') if model and not preset else option_label('custom',self.language))
        self.camera_type.setEnabled(self.connected_device() is None)
        self.camera_type.setToolTip(('Model follows selected device' if self.language=='en' else '型号随所选设备自动匹配') if self.connected_device() else '')
        pitch=self.controls['pixel_pitch_um'].value()
        self.camera_info.setText(spec+(' · '+str(pitch)+' μm' if pitch else ' · 像元待填写')+('\n'+preset['lens_model']+' · '+str(preset['focal_length_mm'])+' mm' if preset else ' · 自定义 / 设备读回'))
        self.camera_info.setToolTip(preset['source'] if preset else '配置未匹配完整型号；固定参数可在工位标定中编辑。')
        self.refresh_preset_choices()

    def optical_mode_changed(self,*args):
        if self._loading:return
        value=self.optical_mode.currentData();self._loading=True
        self.controls['framing_source'].setCurrentIndex(self.controls['framing_source'].findData('legacy'))
        source=value if value in ('fov','precision') else 'optics'
        self.controls['precision_source'].setCurrentIndex(self.controls['precision_source'].findData(source))
        if source=='optics':self.controls['optics_direction'].setCurrentIndex(self.controls['optics_direction'].findData(value))
        self._loading=False;self.changed()

    def language_changed(self,*args):
        self.language=self.language_box.currentData() or 'zh';self.translate_options();self.enable_fields()
        self.render_line_inputs(self.plan)
        QTimer.singleShot(0,self.fit_result_text)

    def translate_options(self):
        en=self.language=='en'
        self.area_height_label.setText('ROI height' if en else 'ROI 高度')
        self.area_roi_height.setSpecialValueText('Full frame' if en else '全幅')
        for choice,apply,save in self.page_preset_controls.values():
            apply.setText('Apply to tab' if en else '套用本页');save.setText('Save to preset' if en else '保存到此预设')
        for button in self.preset_rename_buttons.values():button.setText('Rename' if en else '重命名')
        self.refresh_preset_choices(True)
        for key,label in self.labels.items():
            original=self.field_titles.get(key,label.text());is_table=isinstance(self.field_forms.get(key),PropertyForm)
            name,_,unit=original.partition(' / ')
            text=FIELD_LABELS.get(key,key.replace('_',' ').title()) if en else (name if is_table else original)
            if en and unit and not is_table:text+=' / '+unit.replace('片/分','parts/min').replace('行','line')
            label.setText(text)
        for key,widget in self.controls.items():
            if isinstance(widget,QCheckBox) and key not in self.labels:widget.setText(FIELD_LABELS.get(key,key.replace('_',' ').title()) if en else self.field_titles[key])
        for widget in [self.camera_type,self.optical_mode,*[w for w in self.controls.values() if isinstance(w,QComboBox)]]:
            blocked=widget.blockSignals(True)
            for i in range(widget.count()):
                value=widget.itemData(i)
                if value in LABELS or value in PRESETS:widget.setItemText(i,option_label(value,self.language))
            widget.blockSignals(blocked)
        alignment=self.controls['converter_alignment'];index=alignment.findData('')
        if index>=0:alignment.setItemText(index,'Follow line trigger edge' if en else '跟随行触发边沿')
        names=['Material & FOV','Frequency Converter','Trigger','Digital IO','Calibration','Imaging'] if en else list(PAGE_NAMES.values())
        for i,name in enumerate(names):self.form_tabs.setTabText(i,name)
        self.optical_mode_label.setText('Calculate' if en else '计算方向')
        for form in self.property_forms:form.table.setHorizontalHeaderLabels(['Parameter','Value','Unit'] if en else ['参数','设置值','单位'])
        self.sync_preset();self.refresh_output_choices();self.refresh_preset_comparison()
        self.refresh_frame_choices()
        self.render_line_panel()

    def refresh_frame_choices(self):
        model=model_preset(self.controls['camera_model_id'].text()) or {}
        reference=model.get('frame_inputs',tuple(f'Line{i}' for i in range(5)))
        if model.get('software_frame_trigger'):reference=(*reference,'Software')
        choices=self.frame_choices if self.frame_choices is not None else reference
        if 'frame_inputs' in model:
            choices=[value for value in choices if value in reference]
        self.apply_enum_choices('frame_line',choices)
        for field in ('output0_line','output4_line'):
            self.apply_enum_choices(field,model.get('output_lines',tuple(f'Line{i}' for i in range(5))))

    def build_line_panel(self, form):
        self.io_status_bar=QWidget(self)
        self.io_status_bar.setAccessibleName('实时线路电平')
        self.io_status_bar.hide()
        header=QHBoxLayout(self.io_status_bar)
        header.setContentsMargins(0,0,0,0)
        header.setSpacing(12)
        self.io_title=QLabel()
        self.io_title.setObjectName('CameraSection')
        header.addWidget(self.io_title)
        self.io_lamps=QGridLayout()
        self.io_lamps.setHorizontalSpacing(12)
        self.io_lamps.setVerticalSpacing(4)
        header.addLayout(self.io_lamps)
        self.line_indicators={}
        self.io_time=QLabel()
        self.io_time.setObjectName('CameraStatus')
        header.addWidget(self.io_time)

        panel=QFrame()
        panel.setObjectName('Panel')
        layout=QVBoxLayout(panel)
        layout.setContentsMargins(10,8,10,10)
        self.io_capabilities=self.table(['线路','当前模式','当前反转','待写反转'])
        self.io_capabilities.horizontalHeader().setSectionResizeMode(3,QHeaderView.ResizeMode.Fixed)
        self.io_capabilities.setColumnWidth(3,136)
        layout.addWidget(self.io_capabilities)
        form.table.parentWidget().layout().insertWidget(0,panel)

    def render_line_panel(self):
        en=self.language=='en'
        self.io_title.setText('Line levels' if en else '线路电平')
        model=model_preset(self.controls['camera_model_id'].text()) or {}
        offline_lines=set(model.get('frame_inputs', ()))|set(model.get('output_lines', ()))
        names=set(self.output_caps) or offline_lines or {f'Line{i}' for i in range(5)}
        ordered=sorted(names,key=lambda line:(int(line[4:]),line))
        if list(self.line_indicators)!=ordered:
            while self.io_lamps.count():
                lamp=self.io_lamps.takeAt(0).widget()
                lamp.hide()
                lamp.deleteLater()
            self.line_indicators.clear()
            for index,line in enumerate(ordered):
                self.add_line_lamp(index,line)
        lines=sorted(names|self.line_inverters.keys(),key=lambda line:(int(line[4:]),line))
        table=self.io_capabilities
        table.clearContents()
        table.setHorizontalHeaderLabels(['Line','Mode','Inverted','Set inversion'] if en else ['线路','当前模式','当前反转','待写反转'])
        table.setRowCount(len(lines))
        for row,line in enumerate(lines):
            cap=self.output_caps.get(line,{})
            mode=cap.get('mode',{})
            inverter=cap.get('inverter',{})
            info=option_label(mode['value'],self.language) if mode.get('status')=='readable' else '—'
            access=('Writable' if en else '可修改') if mode.get('writable') else ('Read-only' if en else '当前只读')
            mode_tip=access+' · '+' / '.join(mode.get('choices',[])) if mode.get('status')=='readable' else mode.get('detail','')
            invert_text=('On' if en else '开启') if inverter.get('value') is True else (
                ('Off' if en else '关闭') if inverter.get('value') is False else '—')
            for column,caption,tip in ((0,line,line),(1,info,mode_tip),(2,invert_text,inverter.get('detail',invert_text))):
                item=QTableWidgetItem(caption)
                item.setToolTip(tip)
                table.setItem(row,column,item)
            choice=self.styled_combo()
            choice.setAccessibleName(line+(' inversion' if en else ' 线路反转'))
            choice.addItem('Keep current' if en else '保持设备当前值',None)
            choice.addItem('Off' if en else '关闭',False)
            choice.addItem('On' if en else '开启',True)
            value=self.line_inverters.get(line)
            choice.setCurrentIndex(0 if value is None else 2 if value else 1)
            choice.setToolTip(inverter.get('detail') or ('Applied by camera write plan' if en else '生成写入计划并写入相机后生效'))
            if inverter.get('unsupported'):
                choice.model().item(1).setEnabled(False)
                choice.model().item(2).setEnabled(False)
            choice.currentIndexChanged.connect(lambda index,line=line: self.set_line_inverter(line,index))
            table.setCellWidget(row,3,choice)
        table.setFixedHeight(34+34*min(5,len(lines))+4)
        self.render_line_levels()
        self.schedule_input_fit()

    def add_line_lamp(self, index, line):
        badge=QWidget(self.io_status_bar)
        row=QHBoxLayout(badge)
        row.setContentsMargins(0,0,0,0)
        row.setSpacing(4)
        lamp=LineLamp(None)
        row.addWidget(lamp)
        label=QLabel()
        row.addWidget(label)
        self.io_lamps.addWidget(badge,index//5,index%5)
        self.line_indicators[line]=(badge,lamp,label)

    def render_line_levels(self):
        en=self.language=='en'
        directions={'Input':('输入','IN'),'Output':('输出','OUT'),'Strobe':('输出','OUT')}
        at=self.line_read_at
        if self.io_error:
            status='Read failed · retrying' if en else '读取失败 · 自动重试'
        elif at:
            readable=any(type(cap.get('level',{}).get('value')) is bool for cap in self.output_caps.values())
            status=at[11:19] if readable else ('No readable levels' if en else '未读到电平')
        elif not self.selected_uid():
            status='No camera selected' if en else '未选择相机'
        else:
            status='Awaiting read' if en else '待读取'
        self.io_time.setText(status)
        self.io_time.setToolTip(self.io_error or at or status)
        for line,(badge,lamp,label) in self.line_indicators.items():
            badge.setVisible(bool(self.selected_uid()) or bool(at))
            cap=self.output_caps.get(line,{})
            reading=cap.get('level',{})
            mode=cap.get('mode',{})
            current_mode=mode.get('value') if at and mode.get('status')=='readable' else None
            direction=directions.get(current_mode,('未知','?'))[en]
            level=reading.get('value')
            title=('H' if en else '高') if level is True else ('L' if en else '低') if level is False else '—'
            state=('High' if en else '高电平') if level is True else ('Low' if en else '低电平') if level is False else ('Unknown' if en else '未读到')
            if lamp.level is not level:
                lamp.level=level
                lamp.update()
            label.setMinimumWidth(label.fontMetrics().horizontalAdvance(f'{line} OUT H' if en else f'{line} 输出 高'))
            label.setText(f'{line} {direction} {title}')
            mode_detail=option_label(current_mode,self.language) if current_mode else ('Direction unavailable' if en else '方向未读到')
            badge.setToolTip(f'{line} · {mode_detail} · {state}'+('\n'+reading['detail'] if reading.get('detail') else ''))

    def set_line_inverter(self, line, choice):
        if choice==0:self.line_inverters.pop(line,None)
        else:self.line_inverters[line]=choice==2
        self.changed()

    def refresh_output_choices(self):
        for prefix in ('output0','output4'):
            widget=self.controls[prefix+'_source'];current=widget.currentData();line=self.controls[prefix+'_line'].currentData()
            cap=self.output_caps.get(line,{})
            choices=cap.get('choices',[]) if cap.get('status')=='readable' else ['ExposureStartActive','SoftTriggerActive']
            choices=list(dict.fromkeys([*choices,*([current] if current is not None else [])]))
            blocked=widget.blockSignals(True);widget.clear()
            for value in choices:widget.addItem(option_label(value,self.language),value)
            widget.setCurrentIndex(widget.findData(current));widget.blockSignals(blocked)
            widget.setToolTip(('Read from camera' if self.language=='en' else '已从相机读取支持的枚举') if cap.get('status')=='readable' else ('Reference values; confirm on device' if self.language=='en' else '参考配置选项；连接后按设备能力核对'))
            if cap.get('status')=='readable' and current not in cap.get('choices',[]):
                widget.setToolTip('Configured value is not supported; select a device option.' if self.language=='en' else '当前配置值不在设备支持列表中，请选择设备选项。')
        modes=[cap.get('mode',{}) for prefix in ('output0','output4') if self.controls[prefix+'_enabled'].isChecked()
               for cap in [self.output_caps.get(self.controls[prefix+'_line'].currentData(),{})] if cap.get('mode',{}).get('status')=='readable']
        if modes:
            # Locked banks may expose only their current enum. Preserve reference
            # output choices until the write transaction disables both triggers.
            choices=['Strobe','Output'] if any(not m['writable'] for m in modes) else [v for v in modes[0]['choices'] if v in ('Output','Strobe') and all(v in m['choices'] for m in modes)]
            widget=self.controls['output_mode'];current=widget.currentData();blocked=widget.blockSignals(True);widget.clear()
            for value in dict.fromkeys([*choices,current]):widget.addItem(option_label(value,self.language),value)
            widget.setCurrentIndex(widget.findData(current));widget.blockSignals(blocked)
            widget.setToolTip('按所选输出线路的设备支持模式选择；当前只读可能由触发占用，写入时先关闭触发再校验。')

    def apply_enum_choices(self,key,choices):
        if not choices:return
        widget=self.controls[key];current=widget.currentData();blocked=widget.blockSignals(True);widget.clear()
        for value in dict.fromkeys([*choices,*([current] if current is not None else [])]):widget.addItem(option_label(value,self.language),value)
        if key=='converter_alignment' and widget.findData('')>=0:widget.setItemText(widget.findData(''),'Follow line trigger edge' if self.language=='en' else '跟随行触发边沿')
        widget.setCurrentIndex(widget.findData(current));widget.blockSignals(blocked)

    def refresh_pixel_choices(self):
        profile=model_preset(self.controls['camera_model_id'].text()) or {}
        choices=self.pixel_choices or PIXEL_FORMATS
        mono=profile.get('field_reference') and not profile['color']
        if mono:
            choices=[value for value in choices if not value or value.startswith('Mono')]
        self.apply_enum_choices('pixel_format',choices)
        if mono:
            widget=self.controls['pixel_format']
            value=widget.currentData()
            if value and not value.startswith('Mono'):
                widget.model().item(widget.currentIndex()).setEnabled(False)

    @staticmethod
    def note(form,text):
        label=QLabel(text);label.setWordWrap(True);label.setObjectName('Subtle');form.addRow(label)

    def load_settings(self,settings,preserve_locks=False):
        settings=self.match_device_settings(settings)
        model=model_preset(settings.camera_model_id) or {}
        if settings.kind=='area' and 'frame_selector' in model:
            settings=replace(settings,frame_selector=model['frame_selector'])
        if settings.kind=='line' and settings.line_source=='FrequencyConverter' and any(not 1<=getattr(settings,k)<=5 for k in ('pre_divider','multiplier','post_divider')):
            raise CameraError('旧配置的手动倍分频超出1～5，请先修正配置后导入。')
        self._loading=True
        if not preserve_locks:self.clear_value_locks()
        values=asdict(settings)
        if not settings.encoder_resolution:
            values['encoder_resolution'], values['encoder_input_multiplier'] = encoder_inputs_from_count(settings.encoder_counts_per_cycle)
        self.line_inverters=values.pop('line_inverters')
        for key,value in values.items():
            widget=self.controls.get(key)
            if widget is None:continue
            if isinstance(widget,QCheckBox):widget.setChecked(value)
            elif isinstance(widget,QComboBox):
                index=widget.findData(value)
                if index<0:
                    widget.addItem(f'×{value}' if key=='encoder_input_multiplier' else str(value),value)
                    index=widget.count()-1
                widget.setCurrentIndex(index)
            elif isinstance(widget,QLineEdit):widget.setText(value)
            else:widget.setValue(value)
        source=settings.precision_source;mode=settings.optics_direction if source=='optics' else source
        if self.optical_mode.findData(mode)<0:self.optical_mode.addItem(option_label(mode,self.language),mode)
        self.optical_mode.setCurrentIndex(self.optical_mode.findData(mode))
        self._loading=False;self.translate_options();self.refresh_pixel_choices();self.recalculate()

    def settings(self,validate=True):
        values={'line_inverters':dict(self.line_inverters)}
        for key,widget in self.controls.items():
            if isinstance(widget,QCheckBox):value=widget.isChecked()
            elif isinstance(widget,QComboBox):value=widget.currentData() if widget.currentIndex()>=0 and widget.currentText()==widget.itemText(widget.currentIndex()) else widget.currentText().strip()
            elif isinstance(widget,QLineEdit):value=widget.text().strip()
            else:value=widget.value()
            values[key]=value
        result=CameraSettings(**values)
        return result.validate() if validate else result

    def parameter_changed(self,key):
        if self._loading:return
        if key in self.fixed_values:
            widget=self.controls[key];blocked=widget.blockSignals(True)
            widget.setValue(self.fixed_values[key]);widget.blockSignals(blocked);return
        selector=self.controls['framing_source']
        if selector.currentData()!='legacy':
            area_distance=self.controls['kind'].currentData()=='area' and selector.currentData()=='distance'
            optical_inputs = {'target_width_mm', 'horizontal_margin_percent', 'optics_method', 'focal_length_mm',
                              'pixel_pitch_um', 'principal_plane_offset_mm', 'sensor_width'}
            if self.controls['kind'].currentData() == 'area':
                optical_inputs.update(('target_length_mm', 'vertical_margin_percent', 'sensor_height'))
            source = 'distance' if key == 'working_distance_mm' else 'material' if key in optical_inputs else None
            if source is not None and not area_distance:
                blocked=selector.blockSignals(True);selector.setCurrentIndex(selector.findData(source));selector.blockSignals(blocked)
        self.changed()

    def changed(self,*args):
        if self._loading:return
        self.invalidate_preview();self.timer.start(180)

    def enable_fields(self):
        line=self.controls['kind'].currentData()=='line';source=self.controls['precision_source'].currentData();fov=source=='fov';optics=source=='optics'
        frame_enabled=self.controls['frame_trigger_enabled']
        self.field_forms['frame_trigger_enabled'].setRowVisible(frame_enabled,not line)
        self.controls['frame_line'].setEnabled(line or frame_enabled.isChecked())
        self.controls['frame_edge'].setEnabled(line or (frame_enabled.isChecked() and self.controls['frame_line'].currentData()!='Software'))
        self.field_forms['height_override'].setRowVisible(self.area_roi_height,not line)
        model=model_preset(self.controls['camera_model_id'].text()) or {}
        cs050=not line and 'frame_inputs' in model
        area_strobe=cs050 and model.get('strobe_outputs',False)
        self.field_forms['frame_delay_us'].setRowVisible(self.controls['frame_delay_us'],area_strobe)
        self.controls['frame_delay_us'].setEnabled(frame_enabled.isChecked())
        for field in ('input_format','z_debounce_ns'):
            self.field_forms[field].setRowVisible(self.controls[field],not cs050)
        for field in ('output_mode','strobe_enable','strobe_duration_us'):
            self.field_forms[field].setRowVisible(self.controls[field],not cs050 or area_strobe)
        for field in ('strobe_delay_us','strobe_pre_delay_us'):
            self.field_forms[field].setRowVisible(self.controls[field],area_strobe)
        line_only = ('line_edge', 'a_debounce_ns', 'line_rate_override', 'limit_line_rate',
                     'encoder_source_b', 'encoder_output_mode', 'encoder_counter_mode', 'converter_input_source',
                     'converter_alignment', 'pre_divider', 'multiplier', 'post_divider')
        for key in line_only:
            self.controls[key].setEnabled(line);self.field_forms[key].setRowVisible(self.controls[key],line)
        self.line_trigger_group.setVisible(line);self.encoder_trigger_group.setVisible(line);self.controls['encoder_line'].setEnabled(line)
        self.line_trigger_source.setEnabled(line)
        self.controls['sensor_height'].setEnabled(not line);self.controls['offset_y'].setEnabled(not line)
        self.controls['fov_width_mm'].setEnabled(fov);self.controls['fov_height_mm'].setEnabled(fov and not line)
        y_visible = not line and source == 'precision'
        inverse=self.controls['optics_direction'].currentData()=='precision_to_wd'
        self.controls['x_mm_per_px'].setEnabled(source=='precision' or (optics and inverse));self.controls['y_mm_per_px'].setEnabled(y_visible)
        self.controls['working_distance_mm'].setEnabled(optics and not inverse)
        known=self.camera_type.currentData() in PRESETS
        self.controls['focal_length_mm'].setEnabled(optics and not known);self.controls['pixel_pitch_um'].setEnabled(optics and not known)
        converter=self.controls['line_source'].currentData()=='FrequencyConverter'
        encoder_used=self.controls['line_source'].currentData()=='EncoderModuleOut' or (converter and self.controls['converter_input_source'].currentData()=='EncoderModuleOut')
        self.encoder_trigger_group.setVisible(line and encoder_used);self.controls['encoder_line'].setEnabled(line and encoder_used)
        for key in ('encoder_source_b','encoder_output_mode','encoder_counter_mode'):
            self.field_forms[key].setRowVisible(self.controls[key],line and encoder_used);self.controls[key].setEnabled(line and encoder_used)
        for key in ('converter_input_source','converter_alignment'):
            self.field_forms[key].setRowVisible(self.controls[key],line and converter);self.controls[key].setEnabled(line and converter)
        for key in ('auto_frequency', 'encoder_resolution', 'encoder_input_multiplier', 'pre_divider', 'multiplier', 'post_divider'):
            self.field_forms[key].setRowVisible(self.controls[key], line and converter)
            self.controls[key].setEnabled(line and converter)
        automatic = line and converter and self.controls['auto_frequency'].isChecked()
        for key in ('pre_divider', 'multiplier', 'post_divider'):
            self.controls[key].setReadOnly(automatic)
        measured_width = self.controls['measured_product_width_px']
        self.field_forms['measured_product_width_px'].setRowVisible(measured_width, line)
        measured_width.setEnabled(line)
        self.field_forms['products_per_minute'].setRowVisible(self.controls['products_per_minute'], not line)
        for key in ('require_square', 'square_tolerance_percent'):
            self.field_forms[key].setRowVisible(self.controls[key], not line)
        self.controls['sensor_width'].setEnabled(not known);self.controls['sensor_height'].setEnabled(not known and not line)
        self.controls['camera_model_id'].setReadOnly(True)
        for key,visible in {'pixel_pitch_um':not known,'working_distance_mm':source!='fov','focal_length_mm':source!='fov'}.items():
            self.field_forms[key].setRowVisible(self.controls[key],visible)
        self.field_forms['principal_plane_offset_mm'].setRowVisible(self.controls['principal_plane_offset_mm'],optics and self.controls['optics_method'].currentData()=='thin_lens')
        self.controls['line_rate_override'].setEnabled(line and self.controls['limit_line_rate'].isChecked())
        for key,visible in {'sensor_height':not line,'fov_width_mm':fov,'fov_height_mm':fov and not line,
                            'y_mm_per_px':y_visible,
                            'kind':False,'precision_source':False,'optics_direction':False,'frame_selector':False}.items():
            self.field_forms[key].setRowVisible(self.controls[key],visible)
        self.controls['offset_x'].setEnabled(not self.controls['centered_x'].isChecked())
        for prefix in ('output0','output4'):
            for suffix in ('line','source'):self.controls[prefix+'_'+suffix].setEnabled(self.controls[prefix+'_enabled'].isChecked())
        en=self.language=='en'
        if area_strobe:
            output_selected=any(self.controls[key].isChecked() for key in ('output0_enabled','output4_enabled'))
            strobing=output_selected and self.controls['output_mode'].currentData()=='Strobe'
            self.controls['strobe_enable'].setEnabled(strobing)
            label='Strobe duration' if en else '频闪脉宽'
            enable_timing=strobing and self.controls['strobe_enable'].isChecked()
        else:
            self.controls['strobe_enable'].setEnabled(True)
            label='Output 2 duration' if en else '输出 2 脉宽'
            enable_timing=self.controls['output4_enabled'].isChecked()
        self.labels['strobe_duration_us'].setText(label)
        for field in ('strobe_duration_us','strobe_delay_us','strobe_pre_delay_us'):
            self.controls[field].setEnabled(enable_timing)
        if not line:
            if frame_enabled.isChecked():
                self.trigger_help.setText(('Frame trigger · ' if en else '帧触发 · ')+self.controls['frame_selector'].currentData())
            else:self.trigger_help.setText('Continuous acquisition' if en else '连续采集')
        else:
            def source_text(source):
                if source!='EncoderModuleOut':return option_label(source,self.language)
                text=('Encoder A (' if en else '编码器 A 相（')+str(self.controls['encoder_line'].currentData())+(')' if en else '）')
                b=self.controls['encoder_source_b'].currentData()
                return text+(' + B ('+str(b)+')' if en else ' + B 相（'+str(b)+'）') if b!='NA' else text
            source=self.controls['line_source'].currentData()
            chain=source_text(self.controls['converter_input_source'].currentData())+(' → FrequencyConverter' if en else ' → 频率转换器') if source=='FrequencyConverter' else source_text(source)
            self.trigger_help.setText(chain+(' → LineStart.' if en else ' → 行触发。'))
        framing=self.controls['framing_source'].currentData();workflow=framing!='legacy'
        area_distance=not line and framing=='distance'
        self.field_forms['framing_source'].setRowVisible(self.controls['framing_source'],False)
        margin=self.controls['horizontal_margin_percent'];blocked=margin.blockSignals(True)
        margin.setRange(-100 if workflow else 0,1e15 if workflow else 1000)
        margin.blockSignals(blocked)
        self.controls['working_distance_mm'].setEnabled(workflow or (optics and not inverse))
        margin_editable=workflow and not area_distance
        for key in ('horizontal_margin_percent','vertical_margin_percent'):
            visible=margin_editable and not (key=='vertical_margin_percent' and line)
            self.controls[key].setEnabled(visible)
            self.field_forms[key].setRowVisible(self.controls[key],visible)
        fov_labels=(
            ('Full FOV width / mm','Full FOV height / mm') if en else ('全幅视野宽度 / mm','全幅视野高度 / mm')
        )
        for caption,title in zip(self.target_fov_labels.values(),fov_labels):caption.setText(title)
        for field in self.target_fov_fields.values():
            self.parameter_form.setRowVisible(field, workflow and not line)
        for key, (caption, field) in self.line_results.items():
            self.parameter_form.setRowVisible(field, line)
            if key == 'height':
                caption.setText('Capture height / lines' if en else '取图高度 / 行')
            else:
                caption.setText('Aspect ratio (L ÷ W)' if en else '长宽比（长 ÷ 宽）')
        self.labels['target_width_mm'].setText('Product width / mm' if en else self.field_titles['target_width_mm'])
        self.labels['target_length_mm'].setText('Product length / mm' if en else self.field_titles['target_length_mm'])
        self.labels['measured_product_width_px'].setText('Material width / px' if en else self.field_titles['measured_product_width_px'])
        self.encoder_count_label.setText('Effective pulses per cycle' if en else '每周期有效脉冲')
        self.controls['auto_frequency'].setText('Select factors automatically' if en else '自动选择倍分频')
        for key in ('image_horizontal_margin_mm','image_vertical_margin_mm'):
            self.field_forms[key].setRowVisible(self.controls[key],not workflow and not (key=='image_vertical_margin_mm' and line))
        if workflow:
            self.field_forms['working_distance_mm'].setRowVisible(self.controls['working_distance_mm'],True)
            self.field_forms['focal_length_mm'].setRowVisible(self.controls['focal_length_mm'],not known)
            self.controls['x_mm_per_px'].setEnabled(False)
        self.sync_preset();self.refresh_output_choices()
        self.form_tabs.setTabVisible(1,line and converter)
        self.refresh_value_locks()

    def toggle_advanced(self,expanded):
        if not expanded and self.form_tabs.currentIndex()>=self.basic_tab_count:self.form_tabs.setCurrentIndex(0)
        for i in range(self.basic_tab_count,self.form_tabs.count()):self.form_tabs.setTabVisible(i,expanded)
        if self.controls['kind'].currentData()=='area':self.form_tabs.setTabVisible(1,False)
        self.form_tabs.tabBar().show()
        self.advanced_button.setText(('Less' if expanded else 'More settings') if self.language=='en' else ('收起更多' if expanded else '更多参数'))
        if expanded:self.form_tabs.setCurrentIndex(4)

    def toggle_details(self,expanded):
        self.tabs.setVisible(expanded);self.frame_preview.setVisible(not expanded)
        self.result_space.setVisible(not expanded)
        self.details_button.setText('收起参数明细' if expanded else '查看参数明细')
        QTimer.singleShot(0,self.fit_result_text)

    def toggle_connection(self,expanded):
        self.devices_bar.setVisible(expanded)
        QTimer.singleShot(0,self.fit_result_text)

    def showEvent(self,event):
        super().showEvent(event);QTimer.singleShot(0,self.fit_metrics)
        self.schedule_io()

    def hideEvent(self,event):
        self.io_timer.stop()
        self.clear_line_levels()
        super().hideEvent(event)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'details_button'):
            self.frame_preview.setFixedHeight(148 if self.height()>=680 else 80)
            self.frame_preview.setVisible(not self.details_button.isChecked())
            QTimer.singleShot(0,self.fit_metrics)

    def fit_result_text(self):
        for label in (self.optics_summary,self.summary):
            width=max(100,label.width())
            label.setFixedHeight(max(label.fontMetrics().height(),label.heightForWidth(width)))

    def schedule_input_fit(self,*_):
        if not self._input_fit_pending:
            self._input_fit_pending=True;QTimer.singleShot(0,self.fit_input_panel)

    def fit_input_panel(self):
        self._input_fit_pending=False
        for form in self.property_forms:form.fit()
        content=self.form_tabs.currentWidget().widget()
        if content is None:return
        content.layout().activate()
        form=next((form for form in self.input_forms if form.widget is content),None)
        content_height=form.content_height() if form is not None else content.layout().sizeHint().height()
        if form is not None:content.setMinimumHeight(content_height)
        desired=content_height+self.form_tabs.tabBar().sizeHint().height()+16
        available=self.form_panel.height()-self.camera_type.height()-self.camera_info.sizeHint().height()-self.advanced_button.sizeHint().height()-38
        self.form_tabs.setFixedHeight(min(max(180,desired),max(180,available)))

    def fit_metrics(self):
        header=self.metrics.horizontalHeader();header.ensurePolished()
        self.metrics.setFixedHeight(max(header.height(),header.sizeHint().height())+sum(self.metrics.rowHeight(i) for i in range(self.metrics.rowCount()))+2*self.metrics.frameWidth()+4)
        self.metrics.parentWidget().layout().activate()
        for form in self.property_forms:form.fit()
        self.schedule_input_fit()
        QTimer.singleShot(0,self.fit_result_text)

    @staticmethod
    def fill(table,rows):
        table.setRowCount(len(rows))
        for i,row in enumerate(rows):
            for j,value in enumerate(row):
                text=str(value);item=QTableWidgetItem(text);item.setToolTip(text);table.setItem(i,j,item)

    @staticmethod
    def material_pixels_row(metrics):
        return ('材料像素（宽 × 高）',str(metrics['material_width_px'])+' × '+str(metrics['material_height_px']),'px')

    def style_measurements(self):
        font=QFont(self.metrics.font());font.setWeight(QFont.Weight.DemiBold)
        for row in range(self.metrics.rowCount()):
            value=self.metrics.item(row,1);value.setFont(font)
            self.metrics.item(row,2).setForeground(QColor('#526579'))
            if value.text().startswith('待'):value.setForeground(QColor('#526579'))

    def set_material_pixels_tooltip(self,row,metrics):
        text=('按材料宽长除以当前X/Y精度后向上取整，不含余量；矩形规划共 '+format(metrics['material_pixel_count'],',')+
              ' 像素。线扫Y未标定时为规划值。')
        for column in range(3):self.metrics.item(row,column).setToolTip(text)

    def render_line_inputs(self, plan):
        metrics = plan['metrics'] if plan and plan['settings']['kind'] == 'line' else {}
        ratio, height = metrics.get('product_aspect_ratio'), metrics.get('height')
        self.line_results['product_aspect_ratio'][1].setText(f'{ratio:.6g}' if ratio is not None else '')
        self.line_results['height'][1].setText(str(height) if height is not None else '')
        width = metrics.get('product_image_width_px')
        automatic = 'Auto' if self.language == 'en' else '自动'
        if width is not None and metrics['product_image_width_source'] == 'optics':
            automatic = f"{width:.3f}".rstrip('0').rstrip('.') + f' · {automatic}'
        self.controls['measured_product_width_px'].setSpecialValueText(automatic)

    def render_plan(self,plan):
        self.render_line_inputs(plan)
        count = plan['metrics']['input_counts_per_cycle']
        self.encoder_count_result.setText(str(count) if count is not None else '')
        if plan['settings']['framing_source']!='legacy' or plan['settings']['kind']=='line':
            return self.render_workflow(plan)
        self.plan=plan;m=plan['metrics']
        metrics=[('整张图宽 × 高',str(m['width'])+' × '+str(m['height']),'px'),
            ('产品高度',str(m['product_height_lines']),'行'),
            ('前后背景行数',str(m['background_height_lines']),'行'),
            ('X / Y 精度',format(m['x_mm_per_px'],'.6f')+' / '+format(m['y_mm_per_px'],'.6f'),'mm/px')]
        if m['line_triggers_per_cycle'] is not None:metrics.append(('预计外部行频',format(m['required_line_rate_hz'],'.0f'),'Hz'))
        elif plan['settings']['kind']=='line':metrics.append(('预计外部行频','待测量','Hz'))
        else:metrics.append(('产品帧频',format(m['frame_rate_hz'],'.3f'),'Hz'))
        metrics.append(self.material_pixels_row(m))
        self.fill(self.metrics,metrics)
        self.style_measurements()
        self.set_material_pixels_tooltip(len(metrics)-1,m)
        self.fit_metrics()
        self.frame_preview.plan=plan;self.frame_preview.update()
        self.fill(self.node_table,[[', '.join(n['selectors'].values()) or '全局',n['key'],n['value']] for n in plan['nodes']])
        if plan['blocking']:text='；'.join(plan['blocking'])
        elif plan['settings']['kind']=='line':text='帧触发后采满 '+str(m['height'])+' 行出图；产品预计占 '+str(m['product_height_lines'])+' 行。'
        else:text='按当前视野计算，产品和留白均在取图范围内。'
        if plan['settings']['precision_source']=='optics':text+=(' 薄透镜模型：主平面未知时仍需实测校准。' if plan['settings']['optics_method']=='thin_lens' else ' 快速估算值需用实测视野校准。')
        elif plan['settings']['precision_source']=='fov':text+=' 按未缩放全幅视野标定；此模式不反算机械工作距离。'
        self.summary.setText(text);self.summary.setToolTip('\n'.join(plan['blocking']+plan['warnings']))
        self.optics_summary.setVisible(plan['settings']['optics_method']=='thin_lens' or plan['settings']['precision_source']=='fov')
        self.optics_summary.setText('有效感光宽度 '+format(m['sensor_active_width_mm'],'.4f')+' mm · 横向视野 '+format(m['fov_width_mm'],'.3f')+' mm'+('\n光学倍率 '+format(m['optical_magnification'],'.5f')+' ×' if m['optical_magnification'] else ''))
        if m['frequency_solution'] and m['y_sampling_error_percent'] is not None:
            solution=m['frequency_solution'];self.optics_summary.show()
            self.optics_summary.setText(self.optics_summary.text()+'\n预分频 / 倍频 / 后分频：'+str(solution['pre_divider'])+' / '+str(solution['multiplier'])+' / '+str(solution['post_divider'])+' · Y采样误差 '+format(m['y_sampling_error_percent'],'.4f')+'%'+(' · 设备范围已核对' if solution['limits_verified'] else ' · 离线建议，待设备核对'))

    def render_workflow(self,plan):
        self.plan=plan;s=plan['settings'];m=plan['metrics'];line=s['kind']=='line'
        view=('视野宽 / 工作距离',f"{m['fov_width_mm']:.3f} / {m['working_distance_mm']:.3f}",'mm') if line else (
            '全幅视野 / 工作距离',f"{m['fov_width_mm']:.3f} × {m['sensor_fov_height_mm']:.3f} / {m['working_distance_mm']:.3f}",'mm')
        rows=[view,
              ('横向精度' if line else '光学像素精度', f"{m['x_mm_per_px']:.4f}", 'mm/px'),
              ('产品长宽比（高÷宽）', f"{m['product_aspect_ratio']:.6g}", '') if line else
              ('材料最小像素高度', str(m['product_height_lines']), 'px'),
              self.material_pixels_row(m),
              ('取图宽 × 高',f"{m['width']} × {m['height']}" if m['height'] is not None else '无可用取图高度','px')]
        if line:
            source = '实测' if m['product_image_width_source'] == 'measured' else '光学估算'
            rows.append((f'图中产品宽度（{source}）', f"{m['product_image_width_px']:.3f}", 'px'))
            rows.append(('理论图高', str(m['theoretical_image_height']), '行'))
            if m['height_reserve_lines']:
                rows.append(('图高较理论少', str(m['height_reserve_lines']), '行'))
            if m['line_triggers_per_cycle'] is not None:
                factors = ' / '.join(str(s[key]) for key in ('pre_divider','multiplier','post_divider'))
                rows.append(('预分频 / 倍频 / 后分频', factors, ''))
                rows.append(('每周期预计行触发', str(m['line_triggers_per_cycle']), '次'))
        else:
            rows.append(('产品帧频',format(m['frame_rate_hz'],'.3f'),'fps'))
            model=model_preset(s['camera_model_id']) or {}
            if model.get('reference_fps'):
                rows.append(('全幅 8 位参考帧率',format(model['reference_fps'],'.1f'),'fps'))
        self.fill(self.metrics,rows);self.style_measurements();self.set_material_pixels_tooltip(3,m);self.fit_metrics();self.frame_preview.plan=plan;self.frame_preview.update()
        self.metrics.item(1, 1).setToolTip(f"{m['x_mm_per_px']:.12g} mm/px")
        self.fill(self.node_table,[[', '.join(n['selectors'].values()) or '全局',n['key'],n['value']] for n in plan['nodes']])
        self.optics_summary.show()
        coverage=f"{m['coverage_width_mm']:.3f} × {m['coverage_height_mm']:.3f} mm" if m['coverage_height_mm'] is not None else '待确认'
        if line:
            text = f"按方形像素估算覆盖 {coverage}"
        else:
            text = f"ROI 覆盖 {coverage} · 偏移 {m['offset_x']} / {m['offset_y']} px"
            text += f"\n全幅余量 横向 {m['horizontal_margin_percent_actual']:+.2f}% · 纵向 {m['vertical_margin_percent_actual']:+.2f}%"
        self.optics_summary.setText(text)
        if plan['blocking']:message='；'.join(plan['blocking'])
        elif line:
            message = next((warning for warning in plan['warnings'] if warning.startswith('每周期')),
                           next(iter(plan['warnings']), ''))
        else:message='按当前视野计算；镜头模型值请用实测视野核对。'
        if not line and not plan['blocking'] and m['frame_rate_hz']>model.get('reference_fps',float('inf')):
            message='所需帧率高于全幅 8 位参考值，请核对实际 ROI、像素格式和带宽。'
        if not plan['blocking']:
            lens_notes = [warning for warning in plan['warnings'] if warning.startswith(('镜头像圈', '工作距离低于'))]
            if lens_notes:
                message = '\n'.join(lens_notes + ([message] if message and message not in lens_notes else []))
        self.summary.setText(message);self.summary.setToolTip('\n'.join(plan['blocking']+plan['warnings']))

    def recalculate(self):
        self.timer.stop();self.invalidate_preview()
        try:
            self.enable_fields();limits=self.geometry.get('limits') if self.geometry else None
            if self.fixed_values:
                settings=resolve_fixed_values(self.settings(),self.fixed_values,
                    {key:widget.decimals() for key,widget in self.controls.items() if isinstance(widget,QDoubleSpinBox)},limits)
                selector=self.controls['framing_source']
                if selector.currentData()!=settings.framing_source:
                    blocked=selector.blockSignals(True)
                    selector.setCurrentIndex(selector.findData(settings.framing_source));selector.blockSignals(blocked)
                    self.enable_fields()
                for key in ('target_width_mm','working_distance_mm','horizontal_margin_percent'):
                    self.set_calculated_value(key,getattr(settings,key))
            plan=calculate(self.settings(),limits)
            if plan['settings']['framing_source']!='legacy':
                key='working_distance_mm' if plan['settings']['framing_source']=='material' else 'x_mm_per_px'
                widget=self.controls[key];value=plan['metrics'][key]
                if not widget.minimum()<=value<=widget.maximum():raise CameraError('计算结果超出输入范围，请调整视野或镜头参数。')
                self.set_calculated_value(key,value)
                if plan['settings']['framing_source']=='distance' and plan['settings']['kind']=='line':
                    self.set_calculated_value('horizontal_margin_percent',plan['metrics']['horizontal_margin_percent_actual'])
                plan=calculate(self.settings(),limits)
            elif plan['settings']['precision_source']=='optics':
                key='working_distance_mm' if plan['settings']['optics_direction']=='precision_to_wd' else 'x_mm_per_px'
                value=plan['metrics'][key];widget=self.controls[key]
                if not widget.minimum()<=value<=widget.maximum():raise CameraError('计算结果超出输入控件范围，请调整镜头或目标精度。')
                self.set_calculated_value(key,value)
                plan=calculate(self.settings(),limits)
            elif plan['settings']['precision_source']=='fov':
                widget=self.controls['x_mm_per_px'];blocked=widget.blockSignals(True)
                widget.setValue(plan['metrics']['x_mm_per_px']);widget.blockSignals(blocked)
                plan=calculate(self.settings(),limits)
            metrics=plan['metrics']
            fov_keys=('fov_width_mm','sensor_fov_height_mm') if plan['settings']['kind']=='area' else self.target_fov_fields
            for field,key in zip(self.target_fov_fields.values(),fov_keys):
                field.setText(format(metrics[key],'.3f') if metrics[key] is not None else '待测量')
            self.sync_frequency(plan)
            self.render_plan(plan);self.update_actions()
            self.notify('；'.join(self.plan['blocking']) if self.plan['blocking'] else '',bool(self.plan['blocking']) and not (
                self.plan['metrics']['frequency_pending'] and len(self.plan['blocking'])==1))
            return self.plan
        except Exception as exc:
            self.plan=None;self.metrics.setRowCount(0);self.frame_preview.plan=None;self.frame_preview.update();self.summary.clear();self.optics_summary.clear()
            for field in self.target_fov_fields.values():field.clear()
            self.render_line_inputs(None)
            self.encoder_count_result.clear()
            self.notify(str(exc),True);self.update_actions();return None

    def sync_frequency(self, plan):
        """Show the factors that will be written, without scheduling another calculation."""
        if plan['metrics']['frequency_solution']:
            for key in ('pre_divider', 'multiplier', 'post_divider'):
                self.set_calculated_value(key, plan['settings'][key])

    def selected_uid(self):return self.device.currentData()

    def update_actions(self):
        selected=bool(self.selected_uid());busy=self.is_busy()
        self.mfa_button.setEnabled(selected and not busy)
        self.inspect_button.setEnabled(selected and not busy);self.compare_button.setEnabled(selected and self.plan is not None and not busy)
        self.write_button.setEnabled(bool(self.preview and self.preview.get('ready')) and not busy)
        self.export_button.setEnabled(self.last_report is not None and not busy)
        self.write_button.setToolTip('先备份 UserSet1，再将本次校验后的计算参数写入相机，保存并加载UserSet1，读回核对并设为默认。点击后先确认。' if self.preview and self.preview.get('ready') else '先选择相机并生成有效的写入计划。')

    def device_changed(self,*args):
        self.geometry=None;self.preview=None;self.last_report=None;self.output_caps={};self.snapshot=None
        self.line_read_at=None;self.io_error='';self.frame_choices=None;self.pixel_choices=None
        if hasattr(self,'write_button'):
            self.load_settings(self.settings(validate=False),preserve_locks=True)
            self.invalidate_preview();self.refresh_output_choices();self.refresh_preset_comparison();self.update_actions()
            self.device_status.setText('已按所选设备匹配机型，请读取并对比。' if self.connected_device() else '已选择设备，请读取并对比。' if self.selected_uid() else '尚未读取设备')
            self.schedule_io()

    def should_poll_io(self):
        return self.isVisible() and bool(self.selected_uid()) and not self.is_busy()

    def schedule_io(self,*_,delay=0):
        self.io_timer.stop()
        if self.should_poll_io() and self.io_worker is None:
            self.io_timer.start(delay)

    def poll_io(self):
        if not self.should_poll_io() or self.io_worker is not None:
            return
        job=CameraJob('io',{'uid':self.selected_uid()},self.sdk,self)
        self.io_worker=job
        job.result.connect(self.received_io)
        job.failed.connect(self.failed_io)
        job.finished.connect(self.stopped_io)
        job.start()

    def accept_io_result(self):
        return (self.should_poll_io() and self.io_worker is not None
                and self.io_worker.payload['uid']==self.selected_uid())

    def received_io(self,action,data):
        if self.accept_io_result():
            self.apply_line_readings(data)

    def apply_line_readings(self,data):
        def metadata(lines):
            return {line:{key:value for key,value in cap.items() if key!='level'} for line,cap in lines.items()}
        changed=metadata(self.output_caps)!=metadata(data['lines'])
        self.output_caps=data['lines']
        self.line_read_at=data['read_at']
        self.io_error=''
        if changed:
            self.refresh_output_choices()
            self.render_line_panel()
        else:
            self.render_line_levels()

    def failed_io(self,text,_report):
        if not self.accept_io_result():
            return
        if self.io_error!=text:
            from diagnostic_log import event
            event('camera','io_monitor_failed',uid=self.selected_uid(),error=text)
        self.io_error=text
        self.clear_line_levels()

    def clear_line_levels(self):
        self.line_read_at=None
        for cap in self.output_caps.values():
            cap.pop('level',None)
        self.render_line_levels()

    def stopped_io(self):
        job=self.io_worker
        self.io_worker=None
        job.deleteLater()
        if self.queued_job is not None:
            action,payload=self.queued_job
            self.queued_job=None
            self.run_job(action,payload)
        else:
            self.schedule_io(delay=3000 if self.io_error else 1000)
        self.io_finished.emit()

    def choose_sdk(self):
        path=QFileDialog.getExistingDirectory(self,'选择MVS安装目录或MvImport目录',self.sdk)
        if path:
            try:self.sdk=discover_mvs(path);self.device_records={};self.device.clear();self.device.addItem('请重新枚举相机',None);self.notify('MVS目录已更新。')
            except Exception as exc:self.notify(str(exc),True)

    def start_job(self,action):
        if self.is_busy():return
        if action!='scan' and not self.selected_uid():self.notify('请先枚举并选择目标相机。',True);return
        try:
            self.timer.stop()
            if action=='scan':payload={}
            elif action=='inspect':
                self.invalidate_preview();self.snapshot=None;self.refresh_preset_comparison()
                self.device_status.setText('正在读取设备参数…');payload={'uid':self.selected_uid()}
            else:
                if self.recalculate() is None:raise CameraError(self.message.text())
                settings=self.settings();self.invalidate_preview();payload={'uid':self.selected_uid(),'settings':config_dict(settings)}
            self.launch(action,payload)
        except Exception as exc:self.notify(str(exc),True)

    def start_write(self):
        if self.is_busy() or not self.preview or not self.preview['ready']:return
        if fingerprint(config_dict(self.settings()))!=self.preview['settings_fingerprint']:
            self.invalidate_preview();self.update_actions();self.notify('配置已变化，请重新生成写入计划。',True);return
        if not self.confirm_write(self.preview):self.notify('已取消写入，相机未改变。');return
        self.launch('write',self.preview)

    def ask(self,title,text,accept):
        """Warning dialog whose default and Esc answer is 取消."""
        box=QMessageBox(QMessageBox.Icon.Warning,title,text,QMessageBox.StandardButton.NoButton,self)
        yes=box.addButton(accept,QMessageBox.ButtonRole.AcceptRole)
        no=box.addButton('取消',QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(no);box.setEscapeButton(no);box.exec()
        return box.clickedButton() is yes

    def confirm_write(self,preview):
        """The write changes what the camera loads at power-up, so say so before starting."""
        from camera_transaction import backup_root
        device=preview['device'];changes=sum(r['status']=='修改' for r in preview['rows'])
        deferred=sum(r['status']=='依赖模式切换后校验' for r in preview['rows'])
        default=(preview.get('persistence') or {}).get('default') or '未知'
        text='\n'.join((
            '目标相机：'+str(device.get('model',''))+' / '+str(device.get('serial','')),
            f'修改 {changes} 项参数'+(f'（另有 {deferred} 项在切换触发和 IO 模式后核对）' if deferred else '')+
            '，保存到 UserSet1，覆盖其中原有的内容。',
            '默认启动用户集保持 UserSet1。' if default=='UserSet1' else
            f'默认启动用户集由 {default} 改为 UserSet1：相机重新上电后按这次写入的参数启动。',
            '写入前先把 UserSet1 备份到 '+str(backup_root())+'；备份失败时不写入。',
            '','写入过程中请不要断电或断开相机连接。'))
        return self.ask('写入相机并保存',text,'写入并保存')

    def offer_unbacked_write(self,preview,reason):
        """The backup failed and nothing was written: the user may write without one."""
        if self.is_busy():return
        text=reason+'\n\n仍要不备份直接写入吗？写入会覆盖 UserSet1，本工具无法恢复其中原有的内容。'
        if not self.ask('无法备份 UserSet1',text,'不备份，继续写入'):return
        if fingerprint(config_dict(self.settings()))!=preview['settings_fingerprint']:
            self.notify('配置已变化，请重新生成写入计划。',True);return
        self.launch('write_unbacked',preview)

    def launch(self,action,payload):
        self.io_timer.stop()
        self.io_error=''
        self.clear_line_levels()
        self.form_panel.setEnabled(False);self.devices_bar.setEnabled(False)
        self.files_button.setEnabled(False);self.connection_button.setEnabled(False);self.language_box.setEnabled(False)
        self.compare_button.setEnabled(False);self.write_button.setEnabled(False);self.export_button.setEnabled(False)
        self.progress.setRange(0,0);self.progress.show();self.notify({'scan':'正在枚举相机…','inspect':'正在读取设备参数并对比预设…','compare':'正在核对设备能力与计算后的写入参数…','write':'正在备份 UserSet1 并写入所选相机…','write_unbacked':'正在写入所选相机（不备份 UserSet1）…','mfa':'正在备份并导入MFA用户集…'}[action])
        if self.io_worker is not None:
            self.queued_job=(action,payload)
        else:
            self.run_job(action,payload)

    def run_job(self,action,payload):
        self.worker=CameraJob(action,payload,self.sdk,self);self.worker.result.connect(self.finished_result)
        self.worker.failed.connect(self.failed);self.worker.progress.connect(self.notify);self.worker.finished.connect(self.stopped)
        self.worker.start()

    def finished_result(self,action,data):
        if action=='scan':
            previous_uid=self.selected_uid();blocked=self.device.blockSignals(True)
            self.device_records={d['uid']:dict(d) for d in data['devices']};self.device.clear()
            if not data['devices']:self.device.addItem('未发现 GigE / USB3 或对应虚拟相机',None)
            for d in data['devices']:self.device.addItem(d['model']+' · '+d['serial']+' · '+d.get('ip',d['transport']),d['uid'])
            if previous_uid in self.device_records:self.device.setCurrentIndex(self.device.findData(previous_uid))
            self.device.blockSignals(blocked);self.device_changed()
            self.notify('MVS '+data['sdk_version']+'：发现 '+str(len(data['devices']))+' 台相机。'+('请检查供电、网络与设备连接。' if not data['devices'] else '已自动匹配所选设备机型，请读取并对比。'))
            self.last_report=data
        elif action=='inspect':
            self.geometry=data;self.snapshot=data.get('snapshot');self.output_caps=data.get('output_source_choices',{})
            self.line_read_at=(self.snapshot or {}).get('read_at')
            self.io_error=''
            self.frame_choices=data.get('trigger_io_choices',{}).get('frame_line') or None
            formats=data.get('pixel_format',{}).get('choices',[])
            self.pixel_choices=['',*formats] if formats else None
            self.load_settings(self.settings(validate=False),preserve_locks=True)
            for key,choices in data.get('trigger_io_choices',{}).items():
                if key!='frame_line':self.apply_enum_choices(key,choices)
            self.refresh_output_choices();self.refresh_preset_comparison();self.result_tabs.setCurrentIndex(1)
            self.device_status.setText(data['device']['model']+' · '+data['device']['serial']+' · 读取于 '+(self.snapshot['read_at'] if self.snapshot else '本次'))
            self.notify('设备型号和尺寸已自动匹配，工位与成像输入保留。可继续调整并生成写入计划。')
            self.log.setPlainText(json.dumps(data,ensure_ascii=False,indent=2))
            self.last_report=data
        elif action=='compare':
            self.sync_frequency(data['plan'])
            self.preview=data;self.last_report=data;self.geometry=data['geometry'];self.render_plan(data['plan'])
            for row in data['rows']:
                if row['entry']['key']=='LineMode' and row.get('capability'):
                    cap=row['capability'];line=row['entry']['selectors'].get('LineSelector')
                    self.output_caps.setdefault(line,{})['mode']={'status':'readable',**cap}
                if row['entry']['key']=='LineSource' and row.get('capability'):
                    cap=row['capability'];line=row['entry']['selectors'].get('LineSelector')
                    self.output_caps.setdefault(line,{}).update(status='readable',choices=cap.get('choices',[]),value=cap['value'],writable=cap['writable'])
                if row.get('capability'):
                    key=row['entry']['key'];choices=row['capability'].get('choices',[])
                    if key=='PixelFormat':
                        self.pixel_choices=['',*choices];self.refresh_pixel_choices()
                    elif key=='EncoderSourceA':self.apply_enum_choices('encoder_line',choices)
                    elif key in ('EncoderSourceB','EncoderOutputMode','EncoderCounterMode','InputSource','SignalAlignment'):
                        field={'EncoderSourceB':'encoder_source_b','EncoderOutputMode':'encoder_output_mode','EncoderCounterMode':'encoder_counter_mode',
                               'InputSource':'converter_input_source','SignalAlignment':'converter_alignment'}[key]
                        self.apply_enum_choices(field,choices)
                    elif key=='TriggerSource' and row['entry']['selectors'].get('TriggerSelector')=='LineStart':self.apply_enum_choices('line_source',choices)
                    elif key=='TriggerSource' and row['entry']['selectors'].get('TriggerSelector')==data['plan']['settings']['frame_selector']:
                        area=data['plan']['settings']['kind']=='area'
                        self.frame_choices=[v for v in choices if (v.startswith('Line') and v[4:].isdigit()) or (area and v=='Software')] or None
                        self.refresh_frame_choices()
            self.refresh_output_choices()
            self.render_line_panel()
            self.log.setPlainText(json.dumps(data,ensure_ascii=False,indent=2))
            def context(e):return ','.join(e['selectors'].values())+' / '+e['key'] if e['selectors'] else e['key']
            self.fill(self.compare_table,[[context(r['entry']),'模式切换后读取' if r['before'] is None else r['before'],r['entry']['value'],r['error'] or r.get('detail') or r['status']] for r in data['rows']])
            self.result_tabs.setCurrentIndex(2)
            self.write_status.setText('预检通过 · '+data['device']['model']+' / '+data['device']['serial']+' · '+str(sum(r['status']=='修改' for r in data['rows']))+' 项修改，可写入相机并保存。' if data['ready'] else '暂不能写入：'+'；'.join(data['errors']))
            self.notify('写入计划已生成，点击“写入相机并保存”执行。' if data['ready'] else '暂不能写入：'+'；'.join(data['errors']),not data['ready'])
        elif action=='mfa':
            self.last_report=data;self.invalidate_preview();self.snapshot=data.get('after');self.geometry=None;self.output_caps={};self.line_read_at=None
            self.refresh_output_choices();self.render_line_panel();self.refresh_preset_comparison();self.log.setPlainText(json.dumps(data,ensure_ascii=False,indent=2));self.result_tabs.setCurrentIndex(3)
            actual={r['entry']['key']:r['value'] for r in (self.snapshot or {}).get('rows',[]) if not r['entry']['selectors']}
            self.write_status.setText('MFA文件写后核对一致，已发送加载；加载完成状态尚未确认。')
            self.notify('MFA文件核对一致；当前读数 Height='+str(actual.get('Height','未读到'))+'，ExposureTime='+str(actual.get('ExposureTime','未读到'))+'。请读取并对比设备参数。')
        else:
            self.last_report=data;self.invalidate_preview();self.snapshot=None;self.output_caps={};self.line_read_at=None
            self.refresh_output_choices();self.render_line_panel();self.refresh_preset_comparison();self.log.setPlainText(json.dumps(data,ensure_ascii=False,indent=2));self.result_tabs.setCurrentIndex(3)
            backup=(data.get('user_set_backup') or {}).get('path')
            kept='写入前的 UserSet1 已备份：'+backup if backup else '本次未备份写入前的 UserSet1。'
            self.write_status.setText('写入并读回通过；已保存UserSet1并设为默认。'+kept+' 再次修改需重新生成计划。')
            self.device_status.setText(data['device']['model']+' · '+data['device']['serial']+' · 写入及读回完成')
            self.notify('写入及读回完成；已保存 UserSet1、重新加载核对，并设为默认用户集。'+kept)

    def failed(self,text,report):
        # Nothing was written when only the backup failed; offer to write without one once the job ends.
        if report and report.get('status')=='backup_failed' and self.preview:self.backup_retry=(self.preview,text)
        self.invalidate_preview()
        self.write_status.setText('操作未完成：'+text)
        if not self.snapshot:self.device_status.setText('设备操作未完成，请重新读取。')
        if report:
            self.snapshot=None;self.output_caps={};self.line_read_at=None;self.refresh_output_choices();self.render_line_panel();self.refresh_preset_comparison();self.last_report=report;self.log.setPlainText(json.dumps(report,ensure_ascii=False,indent=2));self.result_tabs.setCurrentIndex(3)
        from diagnostic_log import event
        action = getattr(self.worker, 'action', '')
        event('camera', 'device_operation_failed', error_event=True, error=text, report=report,
              capture=action not in ('write', 'write_unbacked', 'mfa'))
        self.notify(text,True)

    def stopped(self):
        job=self.worker;self.worker=None;job.deleteLater();self.form_panel.setEnabled(True);self.devices_bar.setEnabled(True);self.progress.hide();self.enable_fields();self.update_actions()
        self.files_button.setEnabled(True);self.connection_button.setEnabled(True);self.language_box.setEnabled(True)
        self.schedule_io()
        retry,self.backup_retry=self.backup_retry,None
        if retry:QTimer.singleShot(0,lambda:self.offer_unbacked_write(*retry))

    def notify(self,text,error=False):
        from diagnostic_log import event
        if text:event('camera','message',text=text,error_event=error)
        self.message.setText(text);self.message.setVisible(bool(text));self.message.setProperty('error',error);self.message.style().unpolish(self.message);self.message.style().polish(self.message)

    def is_busy(self):return self.worker is not None or self.queued_job is not None

    def load_from_menu(self, title, action):
        if unattended() or self.ask('替换当前设置', '载入「'+title+'」会替换当前相关设置。', '载入'):
            action()

    def open_config(self):
        path,_=QFileDialog.getOpenFileName(self,'打开相机配置','','JSON (*.json)')
        if not path:return
        try:
            if Path(path).stat().st_size>1_000_000:raise CameraError('配置文件超过1MB。')
            settings = settings_from_dict(json.loads(Path(path).read_text(encoding='utf-8-sig')))
            if not unattended() and not self.ask('打开相机配置', '打开后会替换当前输入。', '打开'):
                return
            self.load_settings(settings)
            self.notify('已打开 '+Path(path).name)
        except Exception as exc:self.notify(str(exc),True)

    def load_reference_config(self):
        device=self.connected_device()
        if device and model_identity(device.get('model'))!=model_identity(self.reference_config.camera_model_id):
            self.notify('这份工位配置适用于 MV-CL024-91GM，请先选择对应型号的设备。',True)
            return
        self.load_settings(self.reference_config)
        self.notify('已载入 MV-CL024-91GM 工位配置。')

    def load_cs050_field_reference(self):
        profile=model_preset(self.preset_model()) or {}
        if not profile.get('field_reference'):
            self.notify('请先选择 MV-CS050-60GM 或 MV-CS050-60GC。',True)
            return
        model=profile['model']
        pages=preset_defaults(model)
        values={}
        for page in ('material','trigger','io','imaging'):
            values.update(pages[page][0]['values'])
        self.load_settings(replace(self.settings(validate=False),**values))
        detail='；'.join(self.plan['blocking']) if self.plan else self.message.text()
        self.notify(f'已载入 {model} 现场设置。'+detail,bool(detail))

    def save_config(self):
        try:
            data=config_dict(self.settings());path,_=QFileDialog.getSaveFileName(self,'保存相机配置','camera-config.json','JSON (*.json)')
            if path:Path(path).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8');self.notify('相机配置已保存。')
        except Exception as exc:self.notify(str(exc),True)

    def open_mfs(self):
        path,_=QFileDialog.getOpenFileName(self,'只读取参考MFS到当前配置','','GenApi (*.mfs *.pfs)')
        if not path:return
        try:
            if Path(path).stat().st_size>1_000_000:raise CameraError('MFS超过1MB。')
            base=self.settings(validate=False)
            model=model_preset(Path(path).stem.partition('_')[0])
            if model and model['kind']=='area' and model_identity(base.camera_model_id)!=model_identity(model['model']):
                if self.connected_device():raise CameraError('该 MFS 属于 '+model['model']+'，请切换到对应相机再载入。')
                pages=preset_defaults(model['model'])
                values={'line_inverters':{}}
                for page in ('material','trigger','io'):values.update(pages[page][1]['values'])
                base=replace(base,**values)
            s,count=import_mfs_text(Path(path).read_text(encoding='utf-8-sig'),base)
            if not unattended() and not self.ask('读取 MFS', '文件中的参数会替换当前对应输入。', '读取'):
                return
            self.load_settings(s)
            self.notify(f'已载入 {Path(path).name} 的 {count} 项参考记录。')
        except Exception as exc:self.notify(str(exc),True)

    def open_mfa(self):
        if self.is_busy():return
        device=self.connected_device()
        if not device:self.notify('请先枚举并选择目标相机。',True);return
        path,_=QFileDialog.getOpenFileName(self,'选择当前设备导出的User Set 1备份','','MFA (*.mfa)')
        if not path:return
        try:
            import hashlib
            from camera_mfa import read_mfa
            digest=hashlib.sha256(read_mfa(path)).hexdigest()
            text='目标：'+device['model']+' / '+device['serial']+'\n文件：'+str(path)+'\n\n将先备份设备用户集1，再导入此文件并发送加载。恢复的是文件中的参数，不会应用左侧计算值；不主动设置默认启动组。加载后需核对设备当前读数。'
            if QMessageBox.question(self,'导入MFA到设备',text,QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
            self.invalidate_preview();self.launch('mfa',{'uid':self.selected_uid(),'path':path,'sha256':digest})
        except Exception as exc:self.notify(str(exc),True)

    def export_report(self):
        if self.last_report is None:return
        path,_=QFileDialog.getSaveFileName(self,'保存参数对比或执行记录','camera-record.json','JSON (*.json)')
        if path:
            try:
                report=self.preset_comparison_report if self.result_tabs.currentIndex()==1 and self.snapshot else self.last_report
                Path(path).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');self.notify('记录已保存：'+path)
            except Exception as exc:self.notify(str(exc),True)
