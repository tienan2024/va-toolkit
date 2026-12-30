"""Native AI controls in the existing defect tool. Inherit the active toolbox theme."""
import base64
import json
from datetime import datetime
from pathlib import Path
import uuid

import numpy as np
from PIL import Image
from PySide6.QtCore import Qt, QTimer, QProcess, QSettings, QPointF
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QCheckBox,QComboBox,QDialog,QFileDialog,QFormLayout,QGroupBox,
    QHBoxLayout,QLabel,QLineEdit,QProgressBar,QPushButton,QSlider,QSpinBox,QVBoxLayout,QWidget)

from engine import Settings
import glue_library
from glue_contract import model_kind
from joint_render import DEFAULT_DARKNESS, STYLES, resolve_style, transmission
from glue_manager import Manager
from glue_ai import DEFAULT_PYTHON, LOCAL, INITIAL, WEIGHTS, GlueJob, worker_args
from theme import theme_color,widget_theme


def label(text,name='Subtle'):
    w=QLabel(text)
    w.setObjectName(name)
    w.setWordWrap(True)
    w.setTextFormat(Qt.TextFormat.PlainText)
    return w


def spin(low,high,value):
    w=QSpinBox()
    w.setRange(low,high)
    w.setValue(value)
    return w


def row(*items):
    layout=QHBoxLayout()
    for item in items:
        layout.addWidget(item)
    return layout


def paths():
    return QSettings('LocalVisionTools','VA-Glue')


class GluePanel(QGroupBox):
    def __init__(self,host):
        super().__init__('AI 缺陷生成 · GPU')
        self.host=host
        outer=QVBoxLayout(self)
        self.hint=label('离线安装 va-defects-1.1.0.zip 后可选胶滴或接头。运行需要 CUDA 版 PyTorch。')
        outer.addWidget(self.hint)
        self.manage_button=host.button('下载 AI 模块',self.manage)
        outer.addWidget(self.manage_button)
        self.options=QWidget()
        outer.addWidget(self.options)
        layout=QFormLayout(self.options)
        layout.setContentsMargins(0,0,0,0)
        self.form = layout
        self.kind = QComboBox()
        self.kind.addItem('胶滴', 'glue')
        self.kind.addItem('接头 · 长条', 'joint')
        layout.addRow('缺陷类型', self.kind)
        self.models=QComboBox()
        self.models.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.models.setMinimumContentsLength(9)
        self.selected = {}
        self.extra_models = {'glue': [], 'joint': []}
        for model in sorted(glue_library.MODELS.glob('VA-*.safetensors')):
            try:
                self.extra_models[model_kind(glue_library.bounded_read(model))].append(model)
            except (OSError, ValueError):
                continue
        self.models.currentIndexChanged.connect(self.model_changed)
        layout.addRow('模型',row(self.models,host.button('载入',self.load)))
        self.output_label = QComboBox()
        self.output_label.addItems(['接头', '面层接头'])
        self.direction = QComboBox()
        self.direction.addItems(['横向', '纵向'])
        self.style_choice = QComboBox()
        for code, title in STYLES.items():
            self.style_choice.addItem(title, code)
        self.darkness = spin(1,95,DEFAULT_DARKNESS)
        self.darkness.setSuffix(' %')
        self.darkness.setToolTip('接头主体相对底图的目标压暗比例，保留局部明暗变化。')
        self.darkness.valueChanged.connect(host.invalidate_preview)
        self.length = spin(16,8192,512)
        self.span = QCheckBox('铺满选区')
        self.span.toggled.connect(self.length.setDisabled)
        self.span.toggled.connect(host.invalidate_preview)
        self.length_row = QWidget()
        lengths = row(self.length,self.span)
        lengths.setContentsMargins(0,0,0,0)
        self.length_row.setLayout(lengths)
        self.band = spin(8,1024,48)
        for w in (self.length, self.band):
            w.setSuffix(' px')
            w.valueChanged.connect(host.invalidate_preview)
        for w in (self.direction, self.output_label):
            w.currentIndexChanged.connect(host.invalidate_preview)
        for name, w in [('输出类别', self.output_label), ('接头形态', self.style_choice),
                        ('接头黑度', self.darkness), ('延伸方向', self.direction),
                        ('接头长度', self.length_row), ('最大带宽', self.band)]:
            layout.addRow(name,w)
        self.side=spin(8,1024,128)
        self.side.setSuffix(' px')
        self.gain=host.decimal(.1,3,1,.05)
        self.gain.setDecimals(2)
        self.gain.setSuffix(' ×')
        self.seed=spin(0,2147483647,1234)
        for title,w in [('生成窗口',self.side),('合成强度',self.gain),('随机种子',self.seed)]:
            layout.addRow(title,w)
            w.valueChanged.connect(host.invalidate_preview)
        self.tip = label('')
        layout.addRow(self.tip)
        self.monitor=host.button('训练与监看',self.open_monitor)
        layout.addRow(row(host.button('框选范围',host.begin_ok_roi),self.monitor))
        self.python=paths().value('python',DEFAULT_PYTHON)
        self.style_choice.currentIndexChanged.connect(self.update_controls)
        self.kind.currentIndexChanged.connect(self.switch_kind)
        self.previous_kind = None
        self.refresh_module()

    def model_changed(self, *_):
        self.models.setToolTip(self.models.currentData() or '')
        if hasattr(self.host,'preview_info'):
            self.host.invalidate_preview()

    def class_label(self):
        return self.output_label.currentText() if self.kind.currentData() == 'joint' else '胶滴'

    def key(self, name):
        # Keep 1.0 history and training directory under their original settings keys.
        return 'joint/'+name if self.kind.currentData() == 'joint' else name

    def switch_kind(self, *_):
        kind = self.kind.currentData()
        joint = kind == 'joint'
        if self.previous_kind:
            self.selected[self.previous_kind] = self.models.currentData()
        self.previous_kind = kind
        self.models.clear()
        self.models.addItem('接头 · 基础模型' if joint else '卫品胶滴 · 基础模型',
                            str(glue_library.MODULE/'joint.safetensors' if joint else
                                (glue_library.active_module() or glue_library.MODULE)/'glue.safetensors'))
        for path in self.extra_models[kind]:
            self.models.addItem(path.parent.name if path.stem == kind else path.stem, str(path))
        self.models.setCurrentIndex(max(0,self.models.findData(self.selected.get(kind,''))))
        self.update_controls()
        default = LOCAL/'joint-initial' if joint else INITIAL
        self.run_dir = Path(paths().value(self.key('run'),str(default)))
        if not self.run_dir.is_dir():
            self.run_dir = default
        self.model_changed()

    def update_controls(self, *_):
        joint = self.kind.currentData() == 'joint'
        structured = joint and self.style_choice.currentData() != 'raw'
        for widget in (self.output_label, self.style_choice, self.direction, self.length_row, self.band):
            self.form.setRowVisible(widget, joint)
        self.span.setVisible(structured)
        if not structured:
            self.span.setChecked(False)
        self.form.setRowVisible(self.side, not joint)
        self.form.setRowVisible(self.gain, not structured)
        self.form.setRowVisible(self.darkness, structured)
        if not joint:
            self.tip.setText('窗口包含周围底纹，每张生成一处胶滴。')
        elif structured:
            self.tip.setText('黑度越高，接头越深。铺满选区时自动确定长度。')
        else:
            self.tip.setText('直接使用模型输出，保留原始的边缘和明暗。')
        self.model_changed()

    def refresh_module(self):
        module = glue_library.active_module()
        self.options.setVisible(bool(module))
        self.hint.setVisible(module != glue_library.MODULE)
        self.kind.model().item(1).setEnabled(module == glue_library.MODULE)
        if module != glue_library.MODULE:
            self.kind.setCurrentIndex(0)
        self.switch_kind()
        self.manage_button.setText('管理 AI 模块与模型' if module else '离线安装 AI 模块')

    def manage(self,checked=False,*,parent=None,candidate=None):
        dialog=Manager(self,parent or self,candidate or self.models.currentData())
        dialog.exec()
        dialog.deleteLater()

    @property
    def active(self):
        return self.host.source_mode.currentData()=='ai'

    def load(self):
        f,_=QFileDialog.getOpenFileName(self,'选择胶滴或接头权重','','模型 (*.safetensors)')
        if f:
            try:
                self.select_model(Path(f))
            except (OSError, ValueError) as exc:
                self.host.notify(str(exc), True)

    def select_model(self,path):
        kind = model_kind(glue_library.bounded_read(path))
        if kind == 'joint' and glue_library.active_module() != glue_library.MODULE:
            raise ValueError('接头需要 AI 模块 1.1.0。')
        self.kind.setCurrentIndex(self.kind.findData(kind))
        i=self.models.findData(str(path))
        if i<0:
            self.extra_models[kind].append(path)
            self.models.addItem(path.parent.name if path.stem==kind else path.stem,str(path))
            i=self.models.count()-1
        self.models.setCurrentIndex(i)
        self.models.setToolTip(str(path))

    def plan(self):
        if not glue_library.ready():
            raise ValueError('请先下载 AI 模块或选择离线安装。')
        h=self.host
        s=Settings(roi=h.roi,rois=tuple(h.rois),class_name=self.class_label(),seed=self.seed.value(),
            samples_per_ok=h.samples.value(),total_samples=h.batch_total.value() if h.quantity_mode.currentData()=='total' else 0,
            output_suffix=h.output_suffix.text(),export_vt_xml=h.vt_xml_check.isChecked())
        s.validate()
        kind = self.kind.currentData()
        style = self.style_choice.currentData() if kind == 'joint' else 'raw'
        job = GlueJob(self.python,self.models.currentData(),
                      self.band.value() if kind == 'joint' else self.side.value(),
                      self.gain.value() if style == 'raw' else 1.,
                      kind=kind, length=self.length.value(), vertical=self.direction.currentIndex()==1,
                      style=style, darkness=self.darkness.value(), span=self.span.isChecked())
        job.dimensions()
        return job,s

    def open_monitor(self):
        dlg=Training(self)
        dlg.exec()
        dlg.deleteLater()


class Curve(QWidget):
    history=()
    def paintEvent(self,event):
        if not self.history:
            return
        p=QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        h=self.history
        lo=min(min(a['train'],a['val']) for a in h)*.94
        hi=max(max(a['train'],a['val']) for a in h)*1.03+1e-8
        x=lambda s:56+(self.width()-86)*(s-h[0]['step'])/max(1,h[-1]['step']-h[0]['step'])
        y=lambda v:18+(self.height()-48)*(hi-v)/(hi-lo)
        for i in range(5):
            value=lo+(hi-lo)*i/4
            p.setPen(QColor('#d1dae5'))
            p.drawLine(56,int(y(value)),self.width()-30,int(y(value)))
            p.setPen(QColor('#58687b'))
            p.drawText(1,int(y(value))+4,f'{value:.4f}')
            step=round(h[0]['step']+(h[-1]['step']-h[0]['step'])*i/4)
            if len(h)>1:
                p.drawText(int(x(step))-10,self.height()-6,str(step))
        for key,color in [('train','#37628c'),('val',theme_color('#5842b6',widget_theme(self)))]:
            p.setPen(QPen(QColor(color),2))
            points=[QPointF(x(a['step']),y(a[key])) for a in h]
            for start,end in zip(points,points[1:]):
                p.drawLine(start,end)
            p.drawEllipse(points[-1],2,2)
        p.end()


def unpack(item):
    return np.frombuffer(base64.b64decode(item['data']),np.uint8).reshape(item['h'],item['w'])


def display(target,a):
    buf=np.ascontiguousarray(a,dtype=np.uint8)
    fmt=QImage.Format.Format_RGB888 if buf.ndim==3 else QImage.Format.Format_Grayscale8
    im=QImage(buf.data,buf.shape[1],buf.shape[0],buf.strides[0],fmt)
    target.setPixmap(QPixmap.fromImage(im).scaled(158,158,Qt.AspectRatioMode.KeepAspectRatio,
                                                   Qt.TransformationMode.SmoothTransformation))


class Training(QDialog):
    def __init__(self,panel):
        super().__init__(panel)
        self.panel=panel
        self.kind = panel.kind.currentData()
        self.enhanced = glue_library.active_module() == glue_library.MODULE
        self.category = '接头' if self.kind == 'joint' else '胶滴'
        self.checking = False
        self.setWindowTitle('AI 缺陷生成 · 训练与监看')
        self.resize(1040,660)
        self.proc=QProcess(self)
        self.proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.proc.finished.connect(self.training_finished)
        self.proc.errorOccurred.connect(self.process_error)
        self.timer=QTimer(self)
        self.timer.setInterval(650)
        self.timer.timeout.connect(self.refresh)
        self.folder=panel.run_dir
        self.samples=[]
        self.snaps=[]
        self.stopping=False
        btn=panel.host.button
        outer=QVBoxLayout(self)
        outer.setContentsMargins(20,16,20,16)
        outer.setSpacing(12)
        outer.addWidget(label(self.category+'模型训练','Title'))
        self.inputs=QGroupBox('本地训练')
        form=QFormLayout(self.inputs)
        self.python=QLineEdit(panel.python)
        self.python.setReadOnly(True)
        self.source=QLineEdit(paths().value(panel.key('source'),''))
        self.source.setPlaceholderText('原图与同名 VT XML · '+('接头、面层接头' if self.kind=='joint' else '胶滴'))
        self.steps=spin(100,20000,2400)
        self.steps.setSingleStep(100)
        self.steps.setSuffix(' 步')
        form.addRow('CUDA 环境',row(self.python,btn('选择 Python',self.pick_python)))
        form.addRow('训练目录',row(self.source,btn('浏览',self.pick_source),self.steps))
        self.check_button = btn('检查数据',self.inspect_data)
        self.check_button.setVisible(self.enhanced)
        self.dataset = label('按原图划分训练和验证，自动排除重复图和重叠标注。')
        form.addRow('样本分组',row(self.dataset, self.check_button))
        self.source.textChanged.connect(lambda: self.dataset.setText('目录已更改，可重新检查。'))
        outer.addWidget(self.inputs)
        self.info=label('选择训练图目录或打开已有的训练记录。','Message')
        outer.addWidget(self.info)
        self.bar=QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(7)
        outer.addWidget(self.bar)
        left=QGroupBox('损失曲线')
        plot=QVBoxLayout(left)
        self.focus=QCheckBox('放大收敛段')
        self.focus.setChecked(True)
        self.focus.toggled.connect(self.plot)
        self.legend=label('训练 / 验证')
        plot.addLayout(row(self.legend,self.focus))
        self.curve=Curve()
        self.curve.setMinimumSize(304,175)
        plot.addWidget(self.curve,1)
        self.metrics=label('损失用于比较训练步骤，不代表检出率。')
        plot.addWidget(self.metrics)
        right=QGroupBox('样本与生成预览')
        preview=QVBoxLayout(right)
        self.sample=QComboBox()
        self.outline=QCheckBox('显示标注')
        self.variant=QComboBox()
        self.variant.addItems(['生成 01','生成 02','生成 03','生成 04'])
        preview.addLayout(row(self.sample,self.outline,self.variant))
        images=QHBoxLayout()
        self.tiles=[]
        for text in ['实拍'+self.category,'预览底图','模型合成']:
            col=QVBoxLayout()
            tile=QLabel('—')
            tile.setFixedSize(158,158)
            tile.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.tiles.append(tile)
            col.addWidget(tile)
            name=label(text)
            name.setAlignment(Qt.AlignmentFlag.AlignCenter)
            col.addWidget(name)
            images.addLayout(col)
        preview.addLayout(images)
        self.slider=QSlider(Qt.Orientation.Horizontal)
        self.frame=QLabel('—')
        preview.addLayout(row(QLabel('步骤'),self.slider,self.frame))
        self.desc=label('')
        preview.addWidget(self.desc)
        line=row(left,right)
        line.setStretch(0,4)
        line.setStretch(1,5)
        outer.addLayout(line,1)
        self.sample.currentIndexChanged.connect(self.draw)
        self.variant.currentIndexChanged.connect(self.draw)
        self.outline.toggled.connect(self.draw)
        self.slider.valueChanged.connect(self.draw)
        self.open_btn=btn('打开记录',self.open_run)
        self.use=btn('应用最佳模型',self.apply)
        self.start=btn('开始 GPU 训练',self.launch,primary=True)
        self.stop=btn('停止',self.cancel)
        self.stop.setEnabled(False)
        self.use.setEnabled(False)
        self.status=label('训练结果按批次独立保存，原图只读。')
        self.upload_btn=btn('上传模型',self.upload)
        self.upload_btn.setEnabled(False)
        buttons=row(self.open_btn,self.status,self.stop,self.start,self.use,self.upload_btn)
        buttons.setStretch(1,1)
        outer.addLayout(buttons)
        self.refresh()

    def pick_python(self):
        path,_=QFileDialog.getOpenFileName(self,'选择 CUDA Python 环境',self.python.text(),'Python (python.exe)')
        if path:
            self.python.setText(path)
            self.panel.python=path
            paths().setValue('python',path)

    def pick_source(self):
        folder=QFileDialog.getExistingDirectory(self,'选择标注目录',self.source.text())
        if folder:
            self.source.setText(folder)

    def open_run(self):
        folder=QFileDialog.getExistingDirectory(self,'选择训练记录目录',str(self.folder.parent))
        if folder:
            if not (Path(folder)/'state.json').is_file():
                self.status.setText('未找到 state.json。')
                return
            self.folder=Path(folder)
            self.reset()
            self.refresh()

    def reset(self):
        self.use.setEnabled(False)
        self.upload_btn.setEnabled(False)
        self.bar.setValue(0)
        self.samples=[]
        self.snaps=[]
        self.sample.clear()
        self.history=[]
        self.curve.history=[]
        self.curve.update()
        self.metrics.clear()
        self.legend.clear()
        self.frame.clear()
        self.desc.clear()
        for tile in self.tiles:
            tile.clear()

    def describe_data(self, counts):
        text = (f"原图 {counts.get('有效原图',0)} 张 · 训练 {counts.get('train',0)} 处"
                f" · 验证 {counts.get('val',0)} 处")
        skipped = [f'{k} {v}' for k,v in counts.items() if v and k not in
                   ('XML','有效原图','有效标注','train','val')]
        self.dataset.setText(text + ('\n'+' · '.join(skipped) if skipped else ''))

    def inspect_data(self):
        try:
            directory = self.source.text().strip()
            if not directory or not Path(directory).is_dir():
                raise ValueError('请先选择原图和同名 XML 所在目录。')
            cmd = worker_args(self.python.text(),'samples.py')
            self.checking = True
            self.stopping = False
            self.busy(True)
            self.info.setText('正在检查类别、框选范围和重复原图…')
            self.proc.start(cmd[0],cmd[1:]+[directory,'--kind',self.kind])
        except Exception as exc:
            self.info.setText(str(exc))

    def launch(self):
        try:
            source=Path(self.source.text().strip())
            if not self.source.text().strip() or not source.is_dir() or not any(source.glob('*.xml')):
                raise ValueError('请先选择有 VT XML 的训练目录。')
            cmd=worker_args(self.python.text(),'train.py')
            self.folder=LOCAL/(datetime.now().strftime('%Y%m%d_%H%M%S')+'_'+uuid.uuid4().hex[:5])
            self.folder.mkdir(parents=True,exist_ok=False)
            self.reset()
            self.stopping=False
            self.checking = False
            paths().setValue(self.panel.key('source'),str(source.resolve()))
            self.info.setText('正在检查标注并加载 CUDA 环境…')
            self.status.setText('训练记录保存在 '+self.folder.name)
            self.busy(True)
            args = [str(source.resolve()),'--out',str(self.folder),'--steps',str(self.steps.value())]
            if self.enhanced:
                args.extend(['--kind',self.kind])
            self.proc.start(cmd[0],cmd[1:]+args)
            self.timer.start()
        except Exception as exc:
            self.info.setText(str(exc))

    def busy(self,value):
        for item in [self.inputs,self.start,self.open_btn]:
            item.setEnabled(not value)
        self.stop.setEnabled(value)
        if value:
            self.use.setEnabled(False)
            self.upload_btn.setEnabled(False)

    def cancel(self):
        self.stopping=True
        self.proc.kill()

    def process_error(self,code):
        if code==QProcess.ProcessError.FailedToStart:
            self.checking = False
            self.timer.stop()
            self.busy(False)
            self.info.setText('无法启动 CUDA 环境。'+self.proc.errorString())

    def training_finished(self,code,*_):
        self.timer.stop()
        self.busy(False)
        log=bytes(self.proc.readAllStandardOutput()).decode('utf8','replace').strip()
        if self.checking:
            self.checking = False
            if self.stopping:
                self.info.setText('已停止检查。')
            elif code != 0:
                self.info.setText('检查失败：'+(log.splitlines() or ['请检查 Python 环境。'])[-1][:200])
            else:
                try:
                    counts = json.loads(log.splitlines()[-1])
                    self.describe_data(counts)
                    self.info.setText('检查通过，可开始训练。' if counts.get('有效原图',0)>=2
                                      else '需要至少两张不同的有效原图，请检查类别和标注。')
                except (ValueError, IndexError):
                    self.info.setText('未收到数据检查结果。')
            return
        self.refresh()
        if code!=0 or self.stopping:
            self.use.setEnabled(False)
            self.upload_btn.setEnabled(False)
            self.info.setText('训练已停止，已保留本批记录。' if self.stopping else '训练失败：'+(log.splitlines() or ['请检查运行环境。'])[-1][:240])
        else:
            self.status.setText('训练完成，可应用最佳模型。')

    def reject(self):
        if self.proc.state()!=QProcess.ProcessState.NotRunning:
            self.status.setText('请先停止训练，或等待训练完成。')
            return
        super().reject()

    def checkpoint(self):
        if self.folder == INITIAL:
            return (glue_library.active_module() or glue_library.MODULE)/'glue.safetensors'
        return self.folder/(self.kind+'.safetensors')

    def apply(self):
        try:
            if model_kind(glue_library.bounded_read(self.checkpoint())) != self.kind:
                raise ValueError('权重与当前训练类别不一致。')
            self.panel.select_model(self.checkpoint())
        except (OSError, ValueError) as exc:
            self.info.setText(str(exc))
            return
        self.panel.host.notify('已切换到 '+self.folder.name+' 的最佳'+self.category+'模型。')
        self.accept()

    def upload(self):
        self.panel.manage(parent=self,candidate=self.checkpoint())

    def refresh(self):
        try:
            path=self.folder/'state.json'
            if not path.exists():
                return
            d=json.loads(path.read_text(encoding='utf8'))
            if d.get('kind','glue') != self.kind:
                raise ValueError('类别不匹配，请从对应的缺陷类型打开记录。')
            if 'dataset' in d:
                self.describe_data(d['dataset'])
            if not self.samples:
                self.samples=json.loads((self.folder/'samples.json').read_text(encoding='utf8'))
                for i,s in enumerate(self.samples):
                    self.sample.addItem(('训练' if s['split']=='train' else '验证')+f' · {i+1:02d}')
            self.history=d['history']
            last=self.history[-1]
            self.bar.setRange(0,d['steps'])
            self.bar.setValue(last['step'])
            self.plot()
            best=next(q for q in self.history if q['step']==d['best'])
            self.metrics.setText(f"最佳验证损失 {best['val']:.5f}  ·  第 {best['step']} 步")
            self.snaps=d['snapshots']
            if d.get('chosen') and not any(x['step']==d['best'] for x in self.snaps):
                self.snaps.append(dict(step=d['best'],maps=d['chosen']))
                self.snaps.sort(key=lambda q:q['step'])
            self.slider.setRange(0,len(self.snaps)-1)
            self.slider.setValue(next(i for i,q in enumerate(self.snaps) if q['step']==d['best']) if d.get('chosen') else len(self.snaps)-1)
            self.draw()
            done=d['status']=='done'
            state='已完成' if done else ('训练中' if self.timer.isActive() else '未完成')
            self.info.setText(f"{state}  ·  {last['step']} / {d['steps']} 步    |    {d['device']}    |    张量显存峰值 {d['peak']} MiB    |    {d['seconds']} 秒    |    训练 {d['train']} 处，验证 {d['val']} 处")
            self.use.setEnabled(done and not self.timer.isActive() and self.checkpoint().is_file())
            self.upload_btn.setEnabled(self.use.isEnabled() and self.folder!=INITIAL)
            if done:
                self.panel.run_dir=self.folder
                paths().setValue(self.panel.key('run'),str(self.folder))
        except (ValueError,OSError,KeyError,TypeError,IndexError,StopIteration) as exc:
            self.info.setText('训练记录不可用：'+str(exc))
            self.use.setEnabled(False)
            self.upload_btn.setEnabled(False)

    def plot(self):
        if not getattr(self,'history',None):
            return
        h=self.history
        if self.focus.isChecked() and len(h)>4:
            h=h[min(4,len(h)//3):]
        self.curve.history=h
        self.curve.update()
        self.legend.setText(f"训练 {h[-1]['train']:.5f}   /   验证 {h[-1]['val']:.5f}")

    def draw(self):
        if not self.samples or not self.snaps:
            return
        s=self.samples[self.sample.currentIndex()]
        real=unpack(s['crop'])
        if self.outline.isChecked():
            real=np.repeat(real[:,:,None],3,axis=2)
            mask=unpack(s['mask'])>0
            real[mask]=real[mask]*.6+np.array([57,219,196])*.4
        display(self.tiles[0],real)
        frame=self.snaps[self.slider.value()]
        self.frame.setText(str(frame['step']))
        packed = unpack(frame['maps'][self.variant.currentIndex()])
        depth = packed/130-.7 if self.kind == 'joint' else packed/255
        vertical = self.kind == 'joint' and self.panel.direction.currentIndex() == 1
        host = self.panel.host
        base = host.ok_canvas.image
        style = self.panel.style_choice.currentData() if self.kind == 'joint' else 'raw'
        if style == 'raw':
            factor = np.exp(-depth*self.panel.gain.value())
        else:
            # Snapshots contain quantized GPU fields. Show the chosen tape treatment
            # with a fixed variant seed across checkpoints, separate from placement.
            seed = self.panel.seed.value() + self.variant.currentIndex()
            actual = resolve_style(style, seed, self.panel.seed.value())
            factor = transmission(depth.astype(np.float32), seed, actual,
                                  self.panel.darkness.value(), span=self.panel.span.isChecked())
        if vertical:
            factor = factor.T
        if base is None:
            a=np.full(factor.shape,190,dtype=np.uint8)
            self.desc.setText('未导入 OK 图，使用灰色底板。实拍图仅供对照。')
        else:
            l,t,r,b=host.roi
            x=int((l+r)*base.width/2)
            y=int((t+b)*base.height/2)
            w = h = self.panel.side.value()
            if self.kind == 'joint':
                w,h = self.panel.length.value(),self.panel.band.value()
                if self.panel.span.isChecked():
                    w = max(1,round((b-t)*base.height if vertical else (r-l)*base.width))
                if vertical:
                    w,h = h,w
            w,h = min(w,base.width),min(h,base.height)
            x=max(0,min(base.width-w,x-w//2))
            y=max(0,min(base.height-h,y-h//2))
            a=np.asarray(base.crop((x,y,x+w,y+h)).convert('L').resize(factor.shape[::-1]))
            self.desc.setText('当前 OK 首个范围中心的灰度预览。实拍图仅供对照。')
        display(self.tiles[1],a)
        display(self.tiles[2],np.rint(a*factor).clip(0,255))
