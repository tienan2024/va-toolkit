"""On-demand module installation and upload for administrator review."""
from pathlib import Path
from queue import SimpleQueue, Empty
from threading import Thread

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QFormLayout, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QMessageBox, QProgressBar, QPushButton, QVBoxLayout)
import glue_library as library
from glue_contract import MODULE_VERSION, PACKAGE, identity, validate_weights


def button(title, action):
    item = QPushButton(title)
    item.setAutoDefault(False)
    item.clicked.connect(action)
    return item


class Manager(QDialog):
    def __init__(self, panel, parent, candidate=None):
        super().__init__(parent)
        self.panel = panel
        self.setWindowTitle('AI 模块与模型库')
        self.setMinimumWidth(560)
        self.queue = SimpleQueue()
        self.timer = QTimer(self, interval=80)
        self.timer.timeout.connect(self.finish)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20,16,20,16)
        layout.setSpacing(12)
        self.controls = QGroupBox('胶滴与接头 · GPU 训练与生成')
        form = QFormLayout(self.controls)
        layout.addWidget(self.controls)
        self.state = QLabel()
        form.addRow('模块版本', self.state)
        self.token = QLineEdit()
        self.token.setPlaceholderText('仅在线操作需要，离线安装请留空')
        self.token.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow('访问码', self.token)
        module = QHBoxLayout()
        self.fetch = button('下载模块', self.fetch_module)
        self.fetch.setToolTip('需管理员开通杭州服务并提供访问码')
        module.addWidget(self.fetch)
        local = button('离线安装…', self.offline)
        local.setObjectName('Primary')
        module.insertWidget(0,local)
        self.remove = button('卸载模块', self.uninstall)
        module.addWidget(self.remove)
        form.addRow(module)
        self.models = QGroupBox('杭州模型库 · 已审核')
        layout.addWidget(self.models)
        listing = QHBoxLayout(self.models)
        self.online = QComboBox()
        self.online.setPlaceholderText('刷新后选择模型')
        listing.addWidget(self.online,1)
        listing.addWidget(button('刷新列表',self.refresh))
        self.get = button('下载并使用',self.download)
        self.get.setEnabled(False)
        listing.addWidget(self.get)
        self.submit = QGroupBox('上传模型 · 管理员审核后发布')
        layout.addWidget(self.submit)
        upload = QFormLayout(self.submit)
        self.file = QLineEdit(str(candidate or ''))
        self.file.setReadOnly(True)
        field = QHBoxLayout()
        field.addWidget(self.file)
        field.addWidget(button('选择权重…',self.pick))
        upload.addRow('权重文件',field)
        self.name = QLineEdit()
        self.name.setPlaceholderText('例如 卫品胶滴 A 线')
        self.version = QLineEdit('1.0.0')
        self.version.setMaximumWidth(90)
        titles = QHBoxLayout()
        titles.addWidget(self.name)
        titles.addWidget(QLabel('版本'))
        titles.addWidget(self.version)
        titles.addWidget(button('提交审核',self.upload))
        upload.addRow('模型名称',titles)
        self.status = QLabel('在线操作需访问码。仅上传权重、名称和版本，原图和标注保留在本机。')
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.status.setObjectName('Subtle')
        layout.addWidget(self.status)
        self.meter = QProgressBar()
        self.meter.setRange(0,0)
        self.meter.setFixedHeight(6)
        self.meter.hide()
        layout.addWidget(self.meter)
        self.done_button = button('关闭',self.reject)
        layout.addWidget(self.done_button,alignment=Qt.AlignmentFlag.AlignRight)
        self.reset()

    def reset(self):
        current = library.active_module()
        installed = bool(current)
        self.state.setText((current.name + (' · 胶滴与接头' if current==library.MODULE else ' · 仅胶滴')) if current
                           else '未安装 · 请选择 '+PACKAGE)
        self.fetch.setEnabled(current != library.MODULE)
        self.remove.setEnabled(installed)
        self.models.setEnabled(installed)
        self.submit.setEnabled(installed)
        self.panel.refresh_module()

    def reject(self):
        if not self.timer.isActive():
            super().reject()

    def start(self, task, complete):
        if self.timer.isActive():
            return
        def run():
            try:
                self.queue.put((task(), None))
            except Exception as exc:
                self.queue.put((None, str(exc)))
        self.complete = complete
        self.status.setText('正在传输并校验文件…')
        for widget in (self.controls,self.models,self.submit,self.done_button):
            widget.setEnabled(False)
        self.meter.show()
        self.timer.start()
        Thread(target=run,daemon=True).start()

    def finish(self):
        try:
            value, error = self.queue.get_nowait()
        except Empty:
            return
        self.timer.stop()
        self.meter.hide()
        self.controls.setEnabled(True)
        self.done_button.setEnabled(True)
        self.reset()
        # A downloaded model may need a newer module than the one installed.
        try:
            self.status.setText(error or self.complete(value))
        except (OSError, ValueError) as exc:
            self.status.setText(str(exc))

    def fetch_module(self):
        token = self.token.text()
        self.start(lambda: library.fetch_module(token),lambda _: '模块已安装，可离线训练和生成。')

    def offline(self):
        if self.panel.host.is_busy():
            self.status.setText('请等待当前合成任务结束。')
            return
        from resource_paths import RESOURCE_ROOT
        import sys
        base = Path(sys.executable).parent.parent.parent if getattr(sys,'frozen',False) else RESOURCE_ROOT/'release'
        local = base/'ai'/PACKAGE
        name,_ = QFileDialog.getOpenFileName(self,'安装 '+PACKAGE,str(local) if local.is_file() else '','模块包 (*.zip)')
        if name:
            self.start(lambda: library.install(library.bounded_read(name)),lambda _: '离线模块校验通过，已安装。')

    def uninstall(self):
        if self.panel.host.is_busy():
            self.status.setText('请等待当前任务结束。')
            return
        if QMessageBox.question(self,'卸载 AI 模块','删除模块与初版权重？本地训练记录和下载的模型将保留。') == QMessageBox.StandardButton.Yes:
            self.start(library.uninstall,lambda _: '模块已卸载。')

    def refresh(self):
        token = self.token.text()
        def show(rows):
            self.online.clear()
            for row in rows:
                self.online.addItem(row['name']+' · '+row['version'],row)
            self.get.setEnabled(bool(rows))
            return f'已发布 {len(rows)} 个模型版本。'
        self.start(lambda: library.catalog(token),show)

    def download(self):
        token, row = self.token.text(), self.online.currentData()
        def apply(path):
            self.panel.select_model(path)
            return '已校验并选用 '+path.stem
        self.start(lambda: library.download(row,token),apply)

    def pick(self):
        name,_ = QFileDialog.getOpenFileName(self,'选择已训练的模型',str(library.LOCAL),'缺陷模型 (*.safetensors)')
        if name:
            self.file.setText(name)

    def upload(self):
        try:
            name, version = identity(self.name.text().strip(),self.version.text().strip())
            path = Path(self.file.text())
            if path.suffix.lower() != '.safetensors':
                raise ValueError('请选择训练完成的 safetensors 权重。')
            data = library.bounded_read(path)
            digest = validate_weights(data)
        except (OSError,ValueError) as exc:
            self.status.setText(str(exc))
            return
        text = f'将 {name} {version} 提交至杭州服务器等待审核？\n{path.name} · SHA-256 {digest[:12]}…'
        if QMessageBox.question(self,'上传模型',text) == QMessageBox.StandardButton.Yes:
            token = self.token.text()
            self.start(lambda: library.upload(data,name,version,token),lambda i: f'提交成功 · 编号 {i} · 等待管理员审核。')
