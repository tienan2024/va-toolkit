"""A concrete preview of the target and port changes before SDK application."""
from pathlib import Path
import re
from PySide6.QtCore import QObject, QRunnable, QThread, QThreadPool, Signal, Slot, Qt
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QFormLayout,QLabel,
    QLineEdit,QPushButton,QDialogButtonBox,QFileDialog,QPlainTextEdit)
from sol_apply import apply_script,plan_application,discover_vm,sdk_apps,remember_vm,SolApplyError


class VmSearchResult(QObject):
    finished = Signal(str)


class VmSearch(QRunnable):
    def __init__(self):
        super().__init__()
        self.result = VmSearchResult()

    def run(self):
        try:
            directory = discover_vm()
        except Exception as exc:
            from diagnostic_log import exception
            exception('sol', 'vm_discovery_failed', exc)
            directory = ''
        self.result.finished.emit(directory)


class SolApplyJob(QThread):
    result=Signal(str,object)
    failed=Signal(str)
    progress=Signal(str)
    action='apply'

    def __init__(self,request,parent=None):super().__init__(parent);self.request=request

    def run(self):
        from diagnostic_log import event,exception
        event('sol','apply_started')
        try:self.result.emit('apply',apply_script(**self.request,progress=self.progress.emit))
        except Exception as exc:exception('sol','apply_failed',exc);self.failed.emit(str(exc))
        finally:self.request['password']=None


class SolApplyDialog(QDialog):
    def __init__(self,path,module,config,parent=None,password=None):
        super().__init__(parent);self.setWindowTitle('应用脚本到 SOL');self.resize(720,490)
        self.plan=plan_application(config,module,auto_link=True);self.path=Path(path)
        root=QVBoxLayout(self);root.setSpacing(12)
        title=QLabel(module['flow']+' / '+module['name']+' · ID '+module['id']);title.setWordWrap(True)
        title.setTextFormat(Qt.TextFormat.PlainText);title.setStyleSheet('font-size:16px;font-weight:600;');root.addWidget(title)
        info=QLabel('将当前生成代码导入所选模块，使用 VM 编译后另存新方案，再独立重载校验。原方案保留。')
        info.setWordWrap(True);root.addWidget(info)
        form=QFormLayout();self.sdk=QLineEdit();sdk_row=QHBoxLayout();sdk_row.addWidget(self.sdk,1)
        self.sdk.setPlaceholderText('正在查找 VisionMaster…')
        browse=QPushButton('选择目录');browse.clicked.connect(self.browse_sdk);sdk_row.addWidget(browse);form.addRow('VisionMaster',sdk_row)
        stem=re.sub(r'_脚本已应用(?:_\d+)?$','',self.path.stem)
        output=self.path.with_name(stem+'_脚本已应用.sol');index=2
        while output.exists():output=self.path.with_name(stem+'_脚本已应用_'+str(index)+'.sol');index+=1
        self.output=QLineEdit(str(output));out_row=QHBoxLayout();out_row.addWidget(self.output,1)
        choose=QPushButton('另存位置');choose.clicked.connect(self.browse_output);out_row.addWidget(choose);form.addRow('新方案',out_row)
        self.password=QLineEdit();self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.password.setText(password or '')
        self.password.setPlaceholderText('当前方案会话内复用；关闭或切换方案后清除');form.addRow('方案密码',self.password);root.addLayout(form)
        summary=QPlainTextEdit();summary.setReadOnly(True)
        lines=['沿用已有变量与原绑定：'+str(len(self.plan['preserved']))+' 项']
        lines+=['AI 判定：'+('启用' if self.plan['ai_enabled'] else '关闭（兼容AI输入不参与判定）')]
        for source in self.plan['ai_sources']:
            state='启用' if self.plan['ai_enabled'] and source['enabled'] else '停用'
            lines.append(f"  {source['name']} · {state} · {source['result']} / {source['labels']}")
        linked=set()
        for route in module.get('ai_routes',[]):
            if route['issue']:
                lines.append('未自动关联 · '+route['name']+' · '+route['issue'])
                continue
            for item in route['pending']:
                if item in self.plan['bindings']:
                    linked.add(item['port'])
                    origin=route['name'] if item['output']=='ClassName' else route['judge_name']
                    lines.append(f"  新增关联  {origin} #{item['src']}.{item['output']}(All) → {item['port']}")
        lines+=['  '+r['direction']+'  '+r['name']+' ('+r['type']+')' for r in self.plan['preserved']]
        lines+=['新增变量：'+str(len(self.plan['added']))+' 项（原变量不删除、不重命名）']
        lines+=['  '+r['direction']+'  '+r['name']+' ('+r['type']+')' for r in self.plan['added']]
        pending=[r['name'] for r in self.plan['added'] if r['direction']=='输入' and r['name'] not in linked]
        if pending:lines.append('新增输入未绑定，请在 VM 配置上游 · '+'、'.join(pending))
        lines+=['不会运行检测流程。新方案保持原密码；替换所选模块的全部脚本源码。']
        summary.setPlainText('\n'.join(lines));root.addWidget(summary,1)
        self.error=QLabel();self.error.setWordWrap(True);self.error.setTextFormat(Qt.TextFormat.PlainText);root.addWidget(self.error)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText('编译并另存方案');buttons.button(QDialogButtonBox.StandardButton.Ok).setObjectName('Primary')
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('取消')
        buttons.accepted.connect(self.accept_valid);buttons.rejected.connect(self.reject);root.addWidget(buttons)
        search = VmSearch()
        search.result.finished.connect(self.vm_search_finished)
        QThreadPool.globalInstance().start(search)

    @Slot(str)
    def vm_search_finished(self, directory):
        self.sdk.setPlaceholderText('选择 VisionMaster 安装目录')
        if not self.sdk.text() and directory:
            self.sdk.setText(directory)
            self.error.clear()

    def browse_sdk(self):
        path=QFileDialog.getExistingDirectory(self,'选择 VisionMaster 安装目录',self.sdk.text())
        if path:self.sdk.setText(path)

    def browse_output(self):
        path,_=QFileDialog.getSaveFileName(self,'保存为新方案',self.output.text(),'VisionMaster (*.sol)')
        if path:self.output.setText(path if Path(path).suffix else path+'.sol')

    def accept_valid(self):
        try:
            sdk_apps(self.sdk.text());output=Path(self.output.text()).resolve()
            if output==self.path.resolve() or output.exists():raise SolApplyError('请选择新文件名；原方案和已有文件不能覆盖。')
            if output.suffix.lower()!='.sol' or not output.parent.is_dir():raise SolApplyError('请选择有效的新 .sol 路径。')
            remember_vm(self.sdk.text())
            self.accept()
        except Exception as exc:self.error.setText(str(exc))
