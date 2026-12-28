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
        super().__init__('AI 胶滴 · GPU')
        self.host=host
        outer=QVBoxLayout(self)
        self.hint=label('按需下载训练与生成模块，含卫品胶滴初版权重。运行需要 CUDA 版 PyTorch。')
        outer.addWidget(self.hint)
        self.manage_button=host.button('下载 AI 模块',self.manage)
        outer.addWidget(self.manage_button)
        self.options=QWidget()
        outer.addWidget(self.options)
        layout=QFormLayout(self.options)
        layout.setContentsMargins(0,0,0,0)
        self.models=QComboBox()
        self.models.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.models.setMinimumContentsLength(9)
        self.models.addItem('卫品胶滴 · 初版 1.0.0',str(WEIGHTS))
        for model in sorted(glue_library.MODELS.glob('VA-*.safetensors')):
            self.models.addItem(model.stem,str(model))
        self.models.currentIndexChanged.connect(host.invalidate_preview)
        layout.addRow('模型',row(self.models,host.button('载入',self.load)))
        self.side=spin(8,1024,128)
        self.side.setSuffix(' px')
        self.gain=host.decimal(.1,3,1,.05)
        self.gain.setDecimals(2)
        self.gain.setSuffix(' ×')
        self.seed=spin(0,2147483647,1234)
        for title,w in [('生成窗口',self.side),('胶滴浓度',self.gain),('随机种子',self.seed)]:
            layout.addRow(title,w)
            w.valueChanged.connect(host.invalidate_preview)
        layout.addRow(label('仅需 OK 底图。窗口包含周围底纹，胶滴小于窗口。每张随机放置一处。'))
        self.monitor=host.button('训练与监看',self.open_monitor)
        layout.addRow(row(host.button('框选范围',host.begin_ok_roi),self.monitor))
        self.python=paths().value('python',DEFAULT_PYTHON)
        self.run_dir=Path(paths().value('run',str(INITIAL)))
        if not self.run_dir.is_dir():
            self.run_dir=INITIAL
        self.refresh_module()

    def refresh_module(self):
        installed=glue_library.ready()
        self.options.setVisible(installed)
        self.hint.setVisible(not installed)
        self.manage_button.setText('模型库与上传' if installed else '下载 AI 模块 / 离线安装')

    def manage(self,checked=False,*,parent=None,candidate=None):
        dialog=Manager(self,parent or self,candidate or self.models.currentData())
        dialog.exec()
        dialog.deleteLater()

    @property
    def active(self):
        return self.host.source_mode.currentData()=='ai'

    def load(self):
        f,_=QFileDialog.getOpenFileName(self,'选择胶滴权重','','模型 (*.safetensors)')
        if f:
            self.select_model(Path(f))

    def select_model(self,path):
        i=self.models.findData(str(path))
        if i<0:
            self.models.addItem(path.parent.name if path.name=='glue.safetensors' else path.stem,str(path))
            i=self.models.count()-1
        self.models.setCurrentIndex(i)
        self.models.setToolTip(str(path))

    def plan(self):
        if not glue_library.ready():
            raise ValueError('请先下载 AI 模块或选择离线安装。')
        h=self.host
        s=Settings(roi=h.roi,rois=tuple(h.rois),class_name='胶滴',seed=self.seed.value(),
            samples_per_ok=h.samples.value(),total_samples=h.batch_total.value() if h.quantity_mode.currentData()=='total' else 0,
            output_suffix=h.output_suffix.text(),export_vt_xml=h.vt_xml_check.isChecked())
        s.validate()
        return GlueJob(self.python,self.models.currentData(),self.side.value(),self.gain.value()),s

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
        outer.addWidget(label('卫品胶滴训练','Title'))
        self.inputs=QGroupBox('本地训练')
        form=QFormLayout(self.inputs)
        self.python=QLineEdit(panel.python)
        self.python.setReadOnly(True)
        self.source=QLineEdit(paths().value('source',''))
        self.source.setPlaceholderText('包含原图和同名 VT XML，类别为「胶滴」')
        self.steps=spin(100,20000,2400)
        self.steps.setSingleStep(100)
        self.steps.setSuffix(' 步')
        form.addRow('CUDA 环境',row(self.python,btn('选择 Python',self.pick_python)))
        form.addRow('训练目录',row(self.source,btn('浏览',self.pick_source),self.steps))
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
        for text in ['实拍胶滴','预览底图','模型合成']:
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
        self.curve.history=[]
        self.curve.update()
        self.metrics.clear()
        self.legend.clear()
        self.frame.clear()
        self.desc.clear()
        for tile in self.tiles:
            tile.clear()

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
            paths().setValue('source',str(source.resolve()))
            self.info.setText('正在检查标注并加载 CUDA 环境…')
            self.status.setText('训练记录保存在 '+self.folder.name)
            self.busy(True)
            self.proc.start(cmd[0],cmd[1:]+[str(source.resolve()),'--out',str(self.folder),'--steps',str(self.steps.value())])
            self.timer.start()
        except Exception as exc:
            self.info.setText(str(exc))

    def busy(self,value):
        for item in [self.inputs,self.start,self.open_btn]:
            item.setEnabled(not value)
        self.stop.setEnabled(value)

    def cancel(self):
        self.stopping=True
        self.proc.kill()

    def process_error(self,code):
        if code==QProcess.ProcessError.FailedToStart:
            self.timer.stop()
            self.busy(False)
            self.info.setText('无法启动 CUDA 环境。'+self.proc.errorString())

    def training_finished(self,code,*_):
        self.timer.stop()
        self.busy(False)
        log=bytes(self.proc.readAllStandardOutput()).decode('utf8','replace').strip()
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

    def apply(self):
        self.panel.select_model(WEIGHTS if self.folder==INITIAL else self.folder/'glue.safetensors')
        self.panel.host.notify('已切换到 '+self.folder.name+' 的最佳胶滴模型。')
        self.accept()

    def upload(self):
        self.panel.manage(parent=self,candidate=self.folder/'glue.safetensors')

    def refresh(self):
        try:
            path=self.folder/'state.json'
            if not path.exists():
                return
            d=json.loads(path.read_text(encoding='utf8'))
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
            self.use.setEnabled(done and not self.timer.isActive() and (self.folder==INITIAL or (self.folder/'glue.safetensors').is_file()))
            self.upload_btn.setEnabled(self.use.isEnabled() and self.folder!=INITIAL)
            if done:
                self.panel.run_dir=self.folder
                paths().setValue('run',str(self.folder))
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
        depth=unpack(frame['maps'][self.variant.currentIndex()])/255
        h=self.panel.host
        base=h.ok_canvas.image
        if base is None:
            a=np.full(depth.shape,190,dtype=np.uint8)
            self.desc.setText('未导入 OK 图，使用灰色底板。实拍图仅供对照。')
        else:
            l,t,r,b=h.roi
            x=int((l+r)*base.width/2)
            y=int((t+b)*base.height/2)
            k=min(self.panel.side.value(),base.width,base.height)
            x=max(0,min(base.width-k,x-k//2))
            y=max(0,min(base.height-k,y-k//2))
            a=np.asarray(base.crop((x,y,x+k,y+k)).convert('L').resize(depth.shape))
            self.desc.setText('当前 OK 首个范围中心的灰度预览。实拍图仅供对照。')
        display(self.tiles[1],a)
        display(self.tiles[2],np.rint(a*np.exp(-depth*self.panel.gain.value())))
