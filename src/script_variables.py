"""Editable template ports and read-only SOL port reference, without VM runtime."""
from pathlib import Path
from PySide6.QtCore import Qt,QThread,Signal
from PySide6.QtGui import QColor,QFont
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,
    QComboBox,QGroupBox,QTableWidgetItem,QScrollArea,QInputDialog,QLineEdit,
    QFileDialog,QHeaderView,QAbstractItemView,QSplitter)
from sol_reader import read_sol,SolPasswordError


class SolJob(QThread):
    result=Signal(object)
    failed=Signal(str,bool)

    def __init__(self,path,password,parent):
        super().__init__(parent);self.path=path;self.password=password

    def run(self):
        from diagnostic_log import event
        event('sol','read_started',path=self.path)
        try:
            data=read_sol(self.path,self.password);event('sol','read_finished',path=self.path);self.result.emit(data)
        except SolPasswordError as exc:
            event('sol','read_password_failed',error=str(exc),error_event=True);self.failed.emit(str(exc),True)
        except Exception as exc:
            event('sol','read_failed',error=str(exc),error_event=True);self.failed.emit('SOL读取失败：'+str(exc),False)
        finally:self.password=None


class VariablesPanel(QWidget):
    edited=Signal(str,str,str)
    apply_requested=Signal(object)
    write_requested=Signal(object)
    target_changed=Signal(object)

    def __init__(self,factory,parent=None,external_sol=False):
        super().__init__(parent);self.job=None;self.metadata=None;self.rows=[];self.template_rows=[];self._loading=False
        self.pending_password=False;self.last_error='';self.path=''
        self._session_password=None;self._session_path='';self._read_password=None
        self.external_sol=external_sol
        self.script_page = parent if external_sol else None
        layout=QVBoxLayout(self);layout.setContentsMargins(12,12,12,12);layout.setSpacing(12)
        actions=QHBoxLayout();self.source=QComboBox();self.source.addItem('当前生成脚本');actions.addWidget(self.source,1)
        layout.addLayout(actions)
        self.sol_controls=QWidget(self);self.sol_controls.setObjectName('SolTargetPanel')
        sol=QVBoxLayout(self.sol_controls);sol.setContentsMargins(10,8,10,8);sol.setSpacing(8)
        top=QHBoxLayout();self.open_button=QPushButton('打开 SOL');top.addWidget(self.open_button)
        self.path_display=QLineEdit();self.path_display.setReadOnly(True)
        self.path_display.setPlaceholderText('打开 SOL 方案，选择要修改的脚本模块');top.addWidget(self.path_display,1)
        self.write_button=QPushButton('应用脚本到 SOL');self.write_button.setObjectName('Primary');top.addWidget(self.write_button);sol.addLayout(top)
        self.selectors=QWidget();select=QHBoxLayout(self.selectors);select.setContentsMargins(0,0,0,0)
        select.addWidget(QLabel('流程'));self.flow=QComboBox();select.addWidget(self.flow,1)
        select.addWidget(QLabel('脚本'));self.module=QComboBox();select.addWidget(self.module,1)
        self.apply_button=QPushButton('使用此模块变量');select.addWidget(self.apply_button);sol.addWidget(self.selectors)
        self.status=QLabel();self.status.setWordWrap(True);self.status.setTextFormat(Qt.TextFormat.PlainText);sol.addWidget(self.status)
        layout.addWidget(self.sol_controls)
        self.info=QLabel('双击变量名或说明即可编辑；类型由脚本用途确定。修改会同步到代码与离线测试。')
        self.info.setObjectName('Subtle');self.info.setWordWrap(True);self.info.setTextFormat(Qt.TextFormat.PlainText);layout.addWidget(self.info)
        self.splitter=groups=QSplitter(Qt.Orientation.Vertical);groups.setChildrenCollapsible(False);groups.setHandleWidth(8)
        self.tables={};self.groups={}
        for direction in ('输入','输出'):
            group=QGroupBox(direction+'变量');box=QVBoxLayout(group);box.setContentsMargins(8,4,8,6)
            table=factory(['用途','变量名','VM 类型','说明']);table.setMinimumHeight(75)
            table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
            table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked|QAbstractItemView.EditTrigger.EditKeyPressed)
            table.verticalHeader().hide();table.setWordWrap(False)
            table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
            table.horizontalHeader().setSectionResizeMode(2,QHeaderView.ResizeMode.ResizeToContents)
            table.horizontalHeader().setMinimumSectionSize(65)
            table.itemChanged.connect(self.cell_changed);box.addWidget(table);groups.addWidget(group)
            self.groups[direction]=group;self.tables[direction]=table
        groups.setSizes([320,200]);groups.setStretchFactor(0,3);groups.setStretchFactor(1,2);layout.addWidget(groups,1)
        self.open_button.clicked.connect(self.open_sol);self.source.currentIndexChanged.connect(self.show_source)
        self.flow.currentIndexChanged.connect(self.select_flow);self.module.currentIndexChanged.connect(self.module_changed)
        self.apply_button.clicked.connect(lambda:self.apply_requested.emit(self.selected_module()))
        self.write_button.clicked.connect(lambda:self.write_requested.emit(self.selected_module()))
        self.set_controls(True)

    def set_template(self,rows):
        self.template_rows=rows
        if self.source.currentIndex()==0:self.render(rows,True)

    def render(self,rows,editable):
        self._loading=True;self.rows=rows
        for direction,table in self.tables.items():
            subset=[r for r in rows if r['direction']==direction];table.setRowCount(len(subset))
            table.setColumnHidden(0,not editable)
            self.groups[direction].setTitle(direction+'变量 · '+str(len(subset))+' 项')
            for i,row in enumerate(subset):
                for j,value in enumerate((row.get('role','SOL端口'),row['name'],row['type'],row.get('note',''))):
                    item=QTableWidgetItem(value);item.setData(Qt.ItemDataRole.UserRole,row.get('key',''))
                    if not editable or j not in (1,3):item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    item.setToolTip(value+('；类型由用途决定' if j==2 and editable else ''))
                    table.setItem(i,j,item)
        self.splitter.setSizes([table.horizontalHeader().height() + 32 + max(2, table.rowCount()) *
                                table.verticalHeader().defaultSectionSize() for table in self.tables.values()])
        self._loading=False

    def cell_changed(self,item):
        if self._loading or self.source.currentIndex()!=0:return
        table=item.tableWidget();row=item.row()
        self.edited.emit(item.data(Qt.ItemDataRole.UserRole),table.item(row,1).text().strip(),table.item(row,3).text().strip())

    def show_source(self,*args):
        reference=self.source.currentIndex()!=0
        self.selectors.setVisible(self.external_sol or reference)
        if not reference:
            self.info.setText('双击变量名或说明即可编辑；类型由脚本用途确定。修改会同步到代码与离线测试。')
            self.render(self.template_rows,True)
        else:
            module=self.selected_module();rows=[]
            if module:
                for key,direction in (('inputs','输入'),('outputs','输出')):
                    rows.extend(dict(p,direction=direction,role='SOL端口') for p in module[key])
            self.info.setText('SOL 原始变量只读显示。应用到当前 NG 模板后可编辑名称；原方案不会被修改。')
            self.render(rows,False)
        self.apply_button.setEnabled(self.selected_module() is not None and not self.is_busy())
        self.write_button.setEnabled(self.selected_module() is not None and not self.is_busy())

    def selected_module(self):
        ident=self.module.currentData()
        return next((s for s in (self.metadata or {}).get('scripts',[]) if s['id']==ident),None)

    def module_changed(self,*args):
        self.show_source()
        self.target_changed.emit(self.selected_module())

    def select_flow(self,*args,module_id=None):
        self.module.blockSignals(True);self.module.clear()
        for script in (self.metadata or {}).get('scripts',[]):
            if script['flow_id']==self.flow.currentData():self.module.addItem(script['name']+' · ID '+script['id'],script['id'])
        if module_id is not None:
            self.module.setCurrentIndex(self.module.findData(module_id))
        self.module.blockSignals(False);self.module_changed()

    def set_metadata(self,data,target_id=None):
        page = self.script_page
        rejected = False
        if page is not None:
            from work_session import solution_digest, reconnect_script
            key = self.solution_key(data['path'])
            page.solution_digests[key] = solution_digest(key)
            accepted = reconnect_script(page, key)
            rejected = accepted is False
            previous = page.restored_target
            if not target_id and previous and previous[0] == key and accepted:
                target_id = previous[2]
                page.restored_target = None
        if self.solution_key(data['path'])!=self._session_path:self.clear_session_password()
        self.path=data['path']
        self.path_display.setText(data['path']);self.path_display.setToolTip(data['path'])
        self.metadata=data;self.flow.blockSignals(True);self.flow.clear();seen=set()
        for script in data['scripts']:
            if script['flow_id'] not in seen:self.flow.addItem(script['flow'],script['flow_id']);seen.add(script['flow_id'])
        target=next((script for script in data['scripts'] if script['id']==target_id),None)
        if target:
            self.flow.setCurrentIndex(self.flow.findData(target['flow_id']))
        self.flow.blockSignals(False)
        self.source.blockSignals(True)
        if self.source.count()==1:self.source.addItem('SOL：'+Path(data['path']).name)
        else:self.source.setItemText(1,'SOL：'+Path(data['path']).name)
        self.source.setCurrentIndex(1);self.source.blockSignals(False);self.select_flow(module_id=target_id if target else None)
        if rejected:
            self.status.setText('方案内容已变化或无法核对，未关联原方案的暂存和草稿。')
        else:
            self.status.setText('已读取 '+str(len(data['scripts']))+' 个脚本模块；未运行或保存原 SOL。')
        self.set_controls(not self.is_busy())

    def mark_staged(self, targets, modified=()):
        """targets: staged (flow, module) pairs; modified: pairs holding edits that are kept but not staged."""
        scripts=(self.metadata or {}).get('scripts',[])
        flow_names={script['flow_id']:script['flow'] for script in scripts}
        module_names={script['id']:script['name']+' · ID '+script['id'] for script in scripts}
        selected_flow=self.flow.currentData()
        for combo, names, staged, edited in (
                (self.flow,flow_names,{flow for flow,_ in targets},{flow for flow,_ in modified}),
                (self.module,module_names,{module for flow,module in targets if flow==selected_flow},
                 {module for flow,module in modified if flow==selected_flow})):
            for i in range(combo.count()):
                key=combo.itemData(i)
                changed=key in edited
                ready=key in staged and not changed
                prefix='✎ 未暂存 · ' if changed else '✓ 已暂存 · ' if ready else ''
                combo.setItemText(i, prefix + names[key])
                color=QColor('#a4561c') if changed else QColor('#23744e') if ready else None
                combo.setItemData(i,color,Qt.ItemDataRole.ForegroundRole)
                font=QFont(combo.font());font.setBold(ready or changed)
                combo.setItemData(i,font if ready or changed else None,Qt.ItemDataRole.FontRole)
            combo.setProperty('vtStaged',combo.currentData() in staged)
            combo.setProperty('vtModified',combo.currentData() in edited)
            combo.style().unpolish(combo);combo.style().polish(combo)

    def open_sol(self):
        if self.is_busy():return
        path,_=QFileDialog.getOpenFileName(self,'打开 SOL 方案',self.path,'VisionMaster (*.sol)')
        if path:self.start_read(path)

    def start_read(self,path,password=None):
        if self.is_busy():return
        if self.solution_key(path)!=self._session_path:self.clear_session_password()
        if password is None:password=self.session_password(path)
        self._read_password=password
        self.path=path;self.pending_password=False;self.last_error='';self.job=SolJob(path,password,self)
        self.job.result.connect(self.read_succeeded);self.job.failed.connect(self.read_failed);self.job.finished.connect(self.read_stopped)
        self.set_controls(False);self.status.setText('正在只读提取 SOL 元数据…');self.job.start()

    @staticmethod
    def solution_key(path):return str(Path(path).absolute()).casefold() if path else ''

    def session_password(self,path=None):
        return self._session_password if self.solution_key(path or (self.metadata or {}).get('path',''))==self._session_path else None

    def remember_password(self,path,password):
        self._session_path=self.solution_key(path);self._session_password=password or None

    def clear_session_password(self):
        self._session_password=None;self._session_path='';self._read_password=None

    def read_succeeded(self,data):
        password=self._read_password;self._read_password=None
        self.set_metadata(data);self.remember_password(data['path'],password)

    def read_failed(self,text,needs_password):
        self._read_password=None
        if needs_password:self.clear_session_password()
        self.last_error=text;self.pending_password=needs_password;self.status.setText(text)

    def read_stopped(self):
        job=self.job;self.job=None;job.deleteLater();self.set_controls(True)
        self.target_changed.emit(self.selected_module())
        if self.pending_password:
            self.pending_password=False
            password,ok=QInputDialog.getText(self,'SOL 方案密码','当前方案会话内复用；关闭软件或打开其他方案后清除：',QLineEdit.EchoMode.Password)
            if ok and password:self.start_read(self.path,password)
            else:self.status.setText('已取消密码输入；当前清单保持不变。')

    def set_controls(self,enabled):
        self.source.setEnabled(enabled);self.open_button.setEnabled(enabled)
        self.flow.setEnabled(enabled and self.flow.count()>0);self.module.setEnabled(enabled and self.module.count()>0)
        self.selectors.setVisible(self.external_sol or self.source.currentIndex()!=0)
        self.apply_button.setEnabled(enabled and self.selected_module() is not None)
        self.write_button.setEnabled(enabled and self.selected_module() is not None)

    def is_busy(self):return self.job is not None
