"""Product script builder and compiled C# test bench inside the toolbox."""
import json
from copy import deepcopy
from pathlib import Path
import re

from PySide6.QtCore import Qt,QThread,Signal,QTimer,QEvent
from code_preview import CSharpPreview
from script_variables import VariablesPanel
from sol_apply_ui import SolApplyDialog,SolApplyJob
from sol_reader import classification_groups
from sol_ai import route_channels
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QFormLayout,QLabel,
    QLineEdit,QCheckBox,QPushButton,QSplitter,QScrollArea,QTableWidget,
    QTableWidgetItem,QHeaderView,QAbstractItemView,QTabWidget,QPlainTextEdit,
    QFileDialog,QApplication,QSpinBox,QComboBox,QGroupBox,QProgressBar,QLayout,QDialog,QDialogButtonBox)

from script_generator import (default_config,validate_config,generate_sources,variable_rows,
    run_cases,run_regression,user_regions,parse_ngtype,ScriptError,
    port_name,physical_inputs,rename_identifiers,FIXED_INPUTS,OUTPUTS,ai_sources,detect_ai_sources)


class AdaptiveRuleTable(QTableWidget):
    """Grow with visible row heights; keep large products within the sidebar."""
    MIN_HEIGHT=96
    MAX_HEIGHT=380

    def __init__(self):
        super().__init__()
        self.height_timer=QTimer(self);self.height_timer.setSingleShot(True)
        self.height_timer.timeout.connect(self.update_height)
        for signal in (self.model().rowsInserted,self.model().rowsRemoved,self.model().modelReset,
                       self.horizontalHeader().geometriesChanged,self.verticalHeader().geometriesChanged,
                       self.verticalHeader().sectionResized):signal.connect(self.schedule_height)
        self.schedule_height()

    def schedule_height(self,*args):self.height_timer.start(0)

    def update_height(self):
        content=self.horizontalHeader().height()+self.verticalHeader().length()+2*self.frameWidth()
        if self.horizontalScrollBar().isVisible():content+=self.horizontalScrollBar().height()
        target=max(self.MIN_HEIGHT,min(self.MAX_HEIGHT,content))
        if self.height()!=target:self.setFixedHeight(target)

    def changeEvent(self,event):
        super().changeEvent(event)
        if hasattr(self,'height_timer') and event.type() in (QEvent.Type.FontChange,QEvent.Type.StyleChange):self.schedule_height()


class ScriptJob(QThread):
    result=Signal(str,object)
    failed=Signal(str)

    def __init__(self,action,config,case,previous,parent=None):
        super().__init__(parent);self.action=action;self.config=config;self.case=case;self.previous=previous

    def run(self):
        from diagnostic_log import event,exception
        event('script','test_started',action=self.action)
        try:
            result=(run_cases(self.config,[self.case],self.previous) if self.action=='frame'
                    else run_regression(self.config,self.previous))
            self.result.emit(self.action,result)
        except Exception as exc:exception('script','test_failed',exc,action=self.action);self.failed.emit(str(exc))


class ScriptPage(QWidget):
    def __init__(self):
        super().__init__();self.worker=None;self.previous=None;self.sources={};self.config=None;self._loading=False;self.ports={};self.variable_notes={};self._apply_password=None
        self.staged={};self.shared_classification={};self.active_target=None;self.target_base=None;self.ngtype_source=None
        # drafts: edits a module had when the user switched away without staging, restored on return.
        # baselines: what each module showed when it was loaded, staged or applied, to tell edits apart.
        self.drafts={};self.baselines={}
        self.pending_solutions = {}
        self.solution_digests = {}
        self.restored_target = None
        self.restored_from_sol = False
        root=QVBoxLayout(self);root.setContentsMargins(0,0,0,0);root.setSpacing(10)
        split=QSplitter(Qt.Orientation.Horizontal);root.addWidget(split,1)
        self.config_panel=QWidget();left=QVBoxLayout(self.config_panel);left.setContentsMargins(4,0,12,4);left.setSpacing(10)
        self.product=QLineEdit();self.product.setPlaceholderText('例如：女童内装 / 成人纸尿裤')
        form=QFormLayout();form.addRow('产品名称',self.product);left.addLayout(form)
        self.use_ai=QCheckBox('此产品启用 AI 类别判定');self.use_ai.setMinimumHeight(28);left.addWidget(self.use_ai)
        files=QHBoxLayout()
        self.open_button=self.button('打开产品配置',self.open_config,files)
        self.save_button=self.button('保存产品配置',self.save_config,files);left.addLayout(files)
        left.addWidget(self.section('NGtype · 次品分类'))
        self.ngtype_text=QLineEdit();self.ngtype_text.setPlaceholderText('污点-接头-内装折角-导流层缺失')
        self.ngtype_text.setToolTip('自动按-拆分，顺序就是输出位顺序；无需逐项建立类型。');left.addWidget(self.ngtype_text)
        self.type_summary=QLabel();self.type_summary.setObjectName('Subtle');self.type_summary.setWordWrap(True)
        self.type_summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse);left.addWidget(self.type_summary)
        actions=QHBoxLayout()
        actions.addWidget(self.section('AI 检测模块'))
        actions.addStretch()
        self.add_ai_button=self.button('添加 AI',self.add_ai,actions)
        self.button('删除选中',self.remove_ai,actions)
        left.addLayout(actions)
        self.route_summary=QLabel()
        self.route_summary.setTextFormat(Qt.TextFormat.PlainText)
        self.route_summary.setObjectName('Subtle')
        self.route_summary.setWordWrap(True)
        self.route_summary.hide()
        left.addWidget(self.route_summary)
        self.channels=self.table(['启用 · 模块名','判定变量','标签数组'],adaptive=True)
        self.channels.setToolTip('双击修改模块名或端口名。取消勾选后保留端口，不参与判定。')
        self.channels.itemChanged.connect(self.channel_edited)
        left.addWidget(self.channels)
        left.addWidget(self.section('AI 标签归一化 · 指定来源优先，同组首条生效'))
        self.aliases=self.table(['匹配','原标签','归入类型','来源'],adaptive=True);left.addWidget(self.aliases)
        self.aliases.horizontalHeader().setSectionResizeMode(0,QHeaderView.ResizeMode.Fixed)
        self.aliases.setColumnWidth(0,62)
        actions=QHBoxLayout();self.add_alias_button=self.button('添加规则',lambda:self.add_alias(),actions)
        self.delete_alias_button=self.button('删除规则',lambda:self.delete_row(self.aliases),actions);actions.addStretch();left.addLayout(actions)
        left.addWidget(self.section('产品独立信号 · 0 异常 / 1 正常'))
        self.signals=self.table(['输入变量名（XXXResult）','对应 NG 类型'],adaptive=True);left.addWidget(self.signals)
        actions=QHBoxLayout();self.add_signal_button=self.button('添加信号',lambda:self.add_signal(),actions)
        self.button('删除信号',lambda:self.delete_row(self.signals),actions);actions.addStretch();left.addLayout(actions)
        self.imported=QLabel('生成代码包含两个 USER CODE 保留区。');self.imported.setWordWrap(True);self.imported.setObjectName('Subtle');left.addWidget(self.imported)
        actions=QHBoxLayout();self.button('导入用户区域',self.import_regions,actions)
        self.clear_regions_button=self.button('恢复表格生成',self.clear_regions,actions);left.addLayout(actions)
        left.addStretch()
        scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setWidget(self.config_panel)
        self.rule_scroll=scroll
        column=QWidget();column.setMinimumWidth(355);column_layout=QVBoxLayout(column);column_layout.setContentsMargins(0,0,0,0)
        column_layout.addWidget(scroll,1);split.addWidget(column)
        right=QWidget();right_layout=QVBoxLayout(right);right_layout.setContentsMargins(8,0,0,0);right_layout.setSpacing(8)
        toolbar=QHBoxLayout();note=QLabel('修改产品规则，预览将应用到目标模块的脚本。');note.setObjectName('Subtle');note.setWordWrap(True);toolbar.addWidget(note,1)
        self.copy_button=self.button('复制脚本',self.copy_code,toolbar)
        self.stage_button=self.button('暂存',self.stage_module,toolbar)
        self.stage_button.setEnabled(False)
        self.stage_button.setToolTip('把当前模块的配置和代码标为已暂存。切换模块时，没暂存的修改也会保留，切回时恢复；退出时可保存到本机。')
        right_layout.addLayout(toolbar)
        self.tabs=QTabWidget();right_layout.addWidget(self.tabs,1);self.code_views=[]
        for filename in ('脚本代码',):
            view=CSharpPreview()
            self.code_views.append(view);self.tabs.addTab(view,filename)
        self.make_test_panel();self.variables=VariablesPanel(self.table,self,external_sol=True)
        self.sol_panel=self.variables.sol_controls;root.insertWidget(0,self.sol_panel)
        self.variables.edited.connect(self.edit_variable);self.variables.apply_requested.connect(self.choose_sol_mapping)
        self.variables.write_requested.connect(self.review_sol_application)
        self.variables.target_changed.connect(self.change_target)
        self.tabs.addTab(self.variables,'变量清单')
        from script_assistant_ui import ScriptAssistant
        self.assistant=ScriptAssistant(self)
        self.assistant.hide()
        split.addWidget(right);split.setStretchFactor(0,0);split.setStretchFactor(1,1);split.setSizes([475,760])
        self.progress=QProgressBar();self.progress.setTextVisible(False);self.progress.setFixedHeight(5);self.progress.hide();root.addWidget(self.progress)
        self.message=QLabel('打开 SOL 并选择目标脚本模块，配置规则后点击“应用脚本到 SOL”。');self.message.setObjectName('Message');self.message.setWordWrap(True);root.addWidget(self.message)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.timeout.connect(self.refresh)
        self.product.textChanged.connect(self.changed);self.use_ai.toggled.connect(self.changed)
        self.ngtype_text.textChanged.connect(self.changed)
        for table in (self.signals,self.aliases):table.itemChanged.connect(self.changed)
        self.load_config(default_config())
        self.saved_form = self.form_state()

    @staticmethod
    def section(text):
        label=QLabel(text);label.setStyleSheet('font-weight:600;margin-top:8px;');return label

    @staticmethod
    def table(headers,adaptive=False):
        table=AdaptiveRuleTable() if adaptive else QTableWidget()
        table.setColumnCount(len(headers));table.setHorizontalHeaderLabels(headers)
        table.setObjectName('ScriptTable')
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        table.verticalHeader().setDefaultSectionSize(36);table.setAlternatingRowColors(True)
        return table

    @staticmethod
    def button(text,slot,layout):
        button=QPushButton(text);button.clicked.connect(slot);layout.addWidget(button);return button

    @staticmethod
    def fill(table,rows):
        table.setRowCount(len(rows))
        for i,row in enumerate(rows):
            for j,value in enumerate(row):table.setItem(i,j,QTableWidgetItem(str(value)))

    @staticmethod
    def text(table,i,j):
        item=table.item(i,j);return item.text().strip() if item else ''

    def changed(self,*args):
        if not self._loading:self.timer.start(200)

    def channel_rows(self):
        return [dict(name=self.text(self.channels,i,0),result=self.text(self.channels,i,1),
                     labels=self.text(self.channels,i,2),
                     enabled=self.channels.item(i,0).checkState()==Qt.CheckState.Checked)
                for i in range(self.channels.rowCount())]

    def set_channels(self,rows):
        loading=self._loading
        self._loading=True
        self.channels.clearContents()
        self.fill(self.channels,[(s['name'],s['result'],s['labels']) for s in rows])
        for i,s in enumerate(rows):
            item=self.channels.item(i,0)
            item.setCheckState(Qt.CheckState.Checked if s['enabled'] else Qt.CheckState.Unchecked)
            item.setData(Qt.ItemDataRole.UserRole,s['name'])
        self._loading=loading

    def channel_edited(self,item):
        if self._loading:
            return
        if item.column()==0:
            old=item.data(Qt.ItemDataRole.UserRole)
            new=item.text().strip()
            if old and old!=new and new:
                self._loading=True
                for row in range(self.aliases.rowCount()):
                    combo=self.aliases.cellWidget(row,3)
                    if combo and combo.currentData()==old:
                        combo.setItemData(combo.currentIndex(),new)
                        combo.setItemText(combo.currentIndex(),new)
                item.setData(Qt.ItemDataRole.UserRole,new)
                self._loading=False
        self.changed()

    def add_ai(self):
        rows=self.channel_rows()
        if len(rows)>=32:
            self.notify('最多支持 32 路 AI。',True)
            return
        used={v for row in rows for v in (row['name'],row['result'],row['labels'])}
        number=2
        while used & {f'AI {number}',f'aiResult{number}',f'Label_name{number}'}:
            number+=1
        rows.append(dict(name=f'AI {number}',result=f'aiResult{number}',labels=f'Label_name{number}',enabled=True))
        self.set_channels(rows)
        self.channels.selectRow(len(rows)-1)
        self.use_ai.setChecked(True)
        self.refresh()

    def remove_ai(self):
        i=self.channels.currentRow()
        rows=self.channel_rows()
        if i<0:
            self.notify('请先选中一行 AI 模块。',True)
            return
        if len(rows)==1:
            self.use_ai.setChecked(False)
            self.refresh()
            self.notify('已关闭 AI 判定，保留最后一组兼容输入。')
            return
        if any(self.target_value(self.aliases,j,3)==rows[i]['name'] for j in range(self.aliases.rowCount())):
            self.notify('请先移除或改派该模块的标签规则。',True)
            return
        rows.pop(i)
        # Notes belong to a specific port, not to a row that shifts on deletion.
        notes=self.variable_notes
        self.variable_notes={k:v for k,v in notes.items() if not k.startswith('ai:') and k not in ('aiResult','Label_name')}
        for j in range(len(rows)):
            for field,first in [('result','aiResult'),('labels','Label_name')]:
                old=j if j<i else j+1
                key=first if not old else f'ai:{old+1}:{field}'
                if key in notes:
                    self.variable_notes[first if not j else f'ai:{j+1}:{field}']=notes[key]
        self.set_channels(rows)
        self.refresh()

    def read_config(self):
        rows=self.channel_rows()
        ports=dict(self.ports,aiResult=rows[0]['result'],Label_name=rows[0]['labels'])
        note_keys=set(dict(FIXED_INPUTS+OUTPUTS))|{'signal:'+self.text(self.signals,i,0) for i in range(self.signals.rowCount())}
        note_keys.update(f'ai:{i}:{field}' for i in range(2,len(rows)+1) for field in ('result','labels'))
        scoped=any(self.target_value(self.aliases,i,3) for i in range(self.aliases.rowCount()))
        extra={} if not scoped and rows==ai_sources({'ports':ports}) else {'ai_sources':rows}
        return validate_config({'schema':'vt-script-product/1','product':self.product.text(),'use_ai':self.use_ai.isChecked(),
            'types':parse_ngtype(self.ngtype_text.text()),'ports':ports,**extra,'variable_notes':{k:v for k,v in self.variable_notes.items() if k in note_keys},
            'signals':[{'name':self.text(self.signals,i,0),'type':self.target_value(self.signals,i,1)} for i in range(self.signals.rowCount())],
            'aliases':[{'match':{'包含':'contains','等于':'exact'}.get(self.text(self.aliases,i,0),self.text(self.aliases,i,0)),
                        'value':self.text(self.aliases,i,1),'type':self.target_value(self.aliases,i,2),
                        'source':self.target_value(self.aliases,i,3)} for i in range(self.aliases.rowCount())]})

    @staticmethod
    def target_value(table,row,column):
        widget=table.cellWidget(row,column)
        return widget.currentData() if widget else ScriptPage.text(table,row,column)

    def sync_targets(self,types):
        loading=self._loading;self._loading=True
        for table,column in ((self.signals,1),(self.aliases,2),(self.aliases,3)):
            options=[s['name'] for s in self.channel_rows()] if column==3 else types
            for row in range(table.rowCount()):
                old=self.target_value(table,row,column)
                choice=QComboBox()
                if table is self.aliases:
                    choice.setStyleSheet('QComboBox { padding: 3px 21px 3px 5px; } QComboBox::drop-down { width: 20px; }')
                if column==3:choice.addItem('全部来源','')
                if old and old not in options:
                    choice.addItem('未匹配：'+old,old);choice.model().item(choice.count()-1).setEnabled(False)
                for name in options:choice.addItem(name,name)
                index=choice.findData(old);choice.setCurrentIndex(max(0,index))
                choice.setToolTip(choice.currentText())
                table.setCellWidget(row,column,choice);choice.currentIndexChanged.connect(self.changed)
        self._loading=loading

    def load_config(self,config,previous=None,ngtype_source=None):
        c=validate_config(config);self._loading=True
        self.ports=dict(c.get('ports',{}));self.variable_notes=dict(c.get('variable_notes',{}))
        self.set_channels(ai_sources(c))
        self.product.setText(c['product']);self.use_ai.setChecked(c['use_ai'])
        self.ngtype_text.setText('-'.join(c['types']))
        self.signals.clearContents();self.aliases.clearContents()
        self.fill(self.signals,[[r['name'],r['type']] for r in c['signals']])
        self.fill(self.aliases,[[{'contains':'包含','exact':'等于'}[r['match']],r['value'],r['type'],r.get('source','')] for r in c['aliases']])
        self.previous=previous;self.ngtype_source=ngtype_source;self._loading=False;self.refresh()

    def form_state(self):
        """The rule panel as typed, valid or not, so leaving a module never discards it."""
        signals=tuple((self.text(self.signals,i,0),self.target_value(self.signals,i,1)) for i in range(self.signals.rowCount()))
        aliases=tuple((self.text(self.aliases,i,0),self.text(self.aliases,i,1),self.target_value(self.aliases,i,2),self.target_value(self.aliases,i,3))
                      for i in range(self.aliases.rowCount()))
        return (self.product.text(),self.use_ai.isChecked(),self.ngtype_text.text(),signals,aliases,
                tuple(sorted(self.ports.items())),tuple(sorted(self.variable_notes.items())),self.previous,self.ngtype_source,self.channel_rows())

    def restore_form(self,state):
        product,use_ai,ngtype,signals,aliases,ports,notes,previous,source,channels=state
        self._loading=True
        self.set_channels(channels)
        self.ports=dict(ports);self.variable_notes=dict(notes)
        self.product.setText(product);self.use_ai.setChecked(use_ai);self.ngtype_text.setText(ngtype)
        self.signals.clearContents();self.aliases.clearContents()
        self.fill(self.signals,signals);self.fill(self.aliases,aliases)
        self.previous=previous;self.ngtype_source=source;self._loading=False
        return self.refresh()

    def active_modified(self):
        key=self.active_target
        return key is not None and key in self.baselines and self.form_state()!=self.baselines[key]

    def keep_draft(self,key):
        if key not in self.baselines:return
        state=self.form_state()
        if state!=self.baselines[key]:self.drafts[key]=state
        else:self.drafts.pop(key,None)

    def unsaved_modules(self):
        """Modules whose staged or edited rules exist only in this session (not yet applied to a SOL)."""
        keys=set(self.staged)|set(self.drafts)
        if self.active_modified():keys.add(self.active_target)
        return len(keys)

    def refresh(self):
        config=self._refresh()
        self.show_routes(self.variables.selected_module())
        if self.active_target in self.baselines:self.update_stage_markers()
        self.assistant.sync_state()
        return config

    def _refresh(self):
        self.timer.stop()
        try:
            types=parse_ngtype(self.ngtype_text.text())
            source=self.ngtype_source
            origin=('来自「'+source[0]+'」 · ') if source and source[1]==tuple(types) else ''
            self.type_summary.setText(origin+'已解析 '+str(len(types))+' 类；输出位顺序与 NGtype 一致。')
            self.sync_targets(types)
            c=self.read_config();sources=generate_sources(c,self.previous)
            old_types='-'.join(self.config['types']) if self.config else None
            changed=self.sources!=sources or self.config!=c
            self.config=c;self.sources=sources
            for view,name in zip(self.code_views,('UserScript.cs',)):view.set_source(sources[name])
            self.variables.set_template(variable_rows(c))
            if old_types is None or self.runtime_types.text()==old_types:self.runtime_types.setText('-'.join(c['types']))
            previous={self.text(self.signal_values,i,0):self.signal_values.cellWidget(i,1).currentIndex() for i in range(self.signal_values.rowCount())}
            self.signal_values.setRowCount(len(c['signals']))
            for i,row in enumerate(c['signals']):
                item=QTableWidgetItem(row['name']);item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable);self.signal_values.setItem(i,0,item)
                choice=QComboBox();choice.addItems(['1 · 正常','0 · 异常']);choice.setCurrentIndex(previous.get(row['name'],0));self.signal_values.setCellWidget(i,1,choice)
            self.signal_values.setFixedHeight(min(170,max(65,35+len(c['signals'])*36)))
            self.aliases.setEnabled(c['use_ai'] and self.previous is None)
            self.add_alias_button.setEnabled(c['use_ai'] and self.previous is None);self.delete_alias_button.setEnabled(c['use_ai'] and self.previous is None)
            self.signals.setEnabled(True)
            self.imported.setText('已保留导入的两个 USER CODE 区；代码内容优先于映射表。' if self.previous else '生成代码包含 IndependentJudge / LabelNormalize 两个 USER CODE 区。')
            self.clear_regions_button.setEnabled(self.previous is not None)
            self.sync_ai_tests(c)
            if changed:
                self.test_status.setText('代码已更新，请重新运行测试。')
                self.regression_values.setRowCount(0)
                self.fill(self.output_values,[[r['name'],r['type'],'等待测试'] for r in variable_rows(c) if r['direction']=='输出'])
            count=sum(s['enabled'] for s in ai_sources(c)) if c['use_ai'] else 0
            self.notify('代码与变量清单已更新。'+('无 AI 模式：保留兼容输入，不读取标签。' if not count else f'已启用 {count} 路 AI，分别读取标签数组。'))
            return c
        except Exception as exc:
            self.sources={}
            for view in self.code_views:view.setPlainText('// 配置不完整，修正后自动生成代码。')
            self.notify(str(exc),True);return None

    def add_signal(self):
        try:target=parse_ngtype(self.ngtype_text.text())[0]
        except ScriptError:target=''
        i=self.signals.rowCount();self.signals.insertRow(i);self.signals.setItem(i,0,QTableWidgetItem('新信号Result'));self.signals.setItem(i,1,QTableWidgetItem(target));self.changed()

    def edit_variable(self,key,name,note):
        try:
            c=self.read_config();old=port_name(c,key)
            if key.startswith('ai:'):
                _,number,field=key.split(':')
                row=c['ai_sources'][int(number)-1]
                old=row[field]
                row[field]=name
                c.setdefault('variable_notes',{})[key]=note
            elif key.startswith('signal:'):
                old=key[7:]
                for row in c['signals']:
                    if row['name']==old:row['name']=name
                notes=c.setdefault('variable_notes',{});notes.pop(key,None);notes['signal:'+name]=note
            else:
                c.setdefault('ports',{})[key]=name;c.setdefault('variable_notes',{})[key]=note
                if 'ai_sources' in c and key in ('aiResult','Label_name'):
                    c['ai_sources'][0]['result' if key=='aiResult' else 'labels']=name
            c=validate_config(c)
            previous=rename_identifiers(self.previous,{old:name}) if self.previous else None
            self.load_config(c,previous,self.ngtype_source)
        except Exception as exc:
            if self.config:self.variables.set_template(variable_rows(self.config))
            self.notify(str(exc),True)

    def sol_channels(self,module):
        mapped=route_channels(module)
        claimed={s[k] for s in mapped for k in ('result','labels')}
        extra=detect_ai_sources([p for p in module['inputs'] if p['name'] not in claimed],
                                self.channel_rows() if self else ())
        if module.get('ai_routes'):
            for row in extra:
                row['enabled']=False
        return mapped+[s for s in extra if not claimed.intersection((s['result'],s['labels']))]

    def show_routes(self,module):
        self.route_summary.setVisible(bool(module))
        if not module:return
        routes=module.get('ai_routes',[])
        pairs={(s['result'],s['labels']):s['enabled'] and self.use_ai.isChecked()
               for s in self.channel_rows()}
        lines=[]
        for route in routes:
            if route['issue']:
                lines.append(route['name']+' · '+route['issue'])
                continue
            state=pairs.get((route['result'],route['labels']))
            status=('待关联' if route['pending'] else '已关联') if state else ('停用' if state is False else '未选用')
            lines.append(f"{route['name']} → {route['judge_name']}  ·  {status}")
        self.route_summary.setText('\n'.join([f'当前流程识别到 {len(routes)} 个 AI 模块',*lines]))

    def auto_channels(self,module):
        """Apply graph defaults once per fresh target. Keep user drafts and scoped rules."""
        if not module.get('ai_routes') or self.previous:return
        try:
            rows=self.sol_channels(module)
            if len(rows)>32:raise ScriptError('检测路超过 32 组，需分脚本处理。')
            old={(s['result'],s['labels']):s for s in self.channel_rows()}
            for row in rows:
                match=old.get((row['result'],row['labels']))
                if match and not re.fullmatch(r'AI \d+',match['name']):
                    row['name']=match['name']
                    row['enabled'] &= match['enabled']
            config=self.read_config()
            if rows:config['ai_sources']=rows
            config['use_ai'] &= any(s['enabled'] for s in rows)
            if self.target_base[0]==default_config():
                # The demo product's three example signals do not belong to a new script.
                existing={p['name'] for p in module['inputs']}
                assigned={s['result'] for s in rows}
                config['signals']=[s for s in config['signals'] if s['name'] in existing-assigned]
            self.load_config(config,ngtype_source=self.ngtype_source)
        except ScriptError as exc:
            self.notify('请核对 AI 对应关系。'+str(exc),True)

    def sol_signals(self,module):
        if not module:raise ScriptError('请先选择脚本模块。')
        inputs={r['name']:r for r in module['inputs']};outputs={r['name']:r for r in module['outputs'] if not r.get('placeholder')}
        for name,kind in FIXED_INPUTS:
            if name in inputs and inputs[name]['type']!=kind:raise ScriptError('此模块无法直接套用 NG 模板：标准输入 '+name+' 类型不同。可继续查看原始清单。')
        if set(outputs)-set(dict(OUTPUTS)) or any(n in outputs and outputs[n]['type']!=t for n,t in OUTPUTS):raise ScriptError('此模块输出不符合 NG 模板的四项标准输出；原始变量仍可查看。')
        paired={v for s in ScriptPage.sol_channels(self,module) for v in (s['result'],s['labels'])}
        signals=[r for r in module['inputs'] if r['name'] not in dict(FIXED_INPUTS) and r['name'] not in paired and not r.get('placeholder')]
        if any(r['type']!='int' or not r['name'].endswith('Result') or r.get('array') for r in signals):raise ScriptError('存在 NG 模板不支持的输入；请使用原始清单参考，不自动推断其逻辑。')
        return signals

    def choose_sol_mapping(self,module):
        try:
            signals=self.sol_signals(module)
            automatic,candidates=self.sol_classification(module)
            dialog=QDialog(self);dialog.setWindowTitle('将 SOL 变量用于当前 NG 模板');dialog.resize(520,400)
            if automatic is not None:
                info_text=f'NGtype 来自全局变量「{automatic[0]}」。'
            elif candidates:
                info_text='当前流程没有可自动选用的次品分类，可选择共用来源。'
            else:
                info_text='没有可用的全局次品分类，使用左侧手动填写的 NGtype。'
            layout=QVBoxLayout(dialog);info=QLabel(info_text+' 请确认各独立信号对应的类型。')
            info.setTextFormat(Qt.TextFormat.PlainText)
            info.setWordWrap(True);layout.addWidget(info)
            source_picker=None
            if automatic is None and candidates:
                source_picker=QComboBox()
                source_picker.setAccessibleName('NGtype 共用来源')
                source_picker.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
                source_picker.setMinimumContentsLength(20)
                source_picker.addItem('请选择 NGtype 共用来源')
                for index,(name,types) in enumerate(candidates):
                    source_picker.addItem(name+' · '+'-'.join(types),index)
                source_picker.addItem('使用左侧手动填写的 NGtype',len(candidates))
                layout.addWidget(source_picker)
            content=QWidget();form=QFormLayout(content);choices={}
            for channel in self.sol_channels(module):
                state='已配对' if channel['enabled'] else '停用'
                form.addRow(channel['name'],QLabel(f"{channel['result']} / {channel['labels']} · {state}"))
            existing={self.text(self.signals,i,0):self.target_value(self.signals,i,1) for i in range(self.signals.rowCount())}
            for signal in signals:
                choice=QComboBox()
                form.addRow(signal['name'],choice);choices[signal['name']]=choice
            scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setWidget(content);layout.addWidget(scroll,1)
            error=QLabel();error.setWordWrap(True);layout.addWidget(error)
            buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel);layout.addWidget(buttons)

            def selected_types():
                if automatic is not None:
                    return list(automatic[1]),automatic
                if source_picker is not None:
                    index=source_picker.currentData()
                    if index is None:
                        raise ScriptError('请选择一个共用变量，或使用手动填写。')
                    if index<len(candidates):
                        source=candidates[index]
                        return list(source[1]),source
                return parse_ngtype(self.ngtype_text.text()),None

            def update_choices():
                try:
                    types,_=selected_types()
                    error.clear()
                except ScriptError as exc:
                    types=[]
                    error.setText(str(exc))
                for name,choice in choices.items():
                    previous=choice.currentData() or existing.get(name,'')
                    choice.clear()
                    choice.addItem('请选择对应类型','')
                    for target in types:choice.addItem(target,target)
                    choice.setCurrentIndex(max(0,choice.findData(previous)))

            def accept():
                try:
                    selection=selected_types()
                except ScriptError as exc:
                    error.setText(str(exc));return
                if any(not q.currentData() for q in choices.values()):error.setText('请为每个独立信号选择类型。');return
                try:
                    self.apply_sol_module(module,{n:q.currentData() for n,q in choices.items()},selection=selection)
                except ScriptError as exc:
                    error.setText(str(exc));return
                if source_picker is not None:
                    if selection[1] is not None:
                        self.shared_classification[self.current_solution_key()]=selection[1]
                    else:
                        self.shared_classification.pop(self.current_solution_key(),None)
                dialog.accept()

            if source_picker is not None:
                shared=self.shared_classification.get(self.current_solution_key())
                if shared in candidates:
                    source_picker.setCurrentIndex(candidates.index(shared)+1)
                source_picker.currentIndexChanged.connect(update_choices)
            update_choices()
            buttons.accepted.connect(accept);buttons.rejected.connect(dialog.reject)
            dialog.exec()
        except Exception as exc:self.notify(str(exc),True)

    def current_solution_key(self):
        return self.variables.solution_key((self.variables.metadata or {}).get('path',''))

    def sol_classification(self,module):
        variables=(self.variables.metadata or {}).get('classification_variables',[])
        options=[]
        for variable in variables:
            try:
                types=parse_ngtype(variable['value'])
            except ScriptError:
                continue
            if all(len(value)<=80 and '|' not in value and all(ord(c)>=32 for c in value) for value in types):
                options.append({'name':variable['name'],'types':tuple(types)})
        scoped,common=classification_groups(options,module['flow'])
        matches=scoped or common
        candidates=list(dict.fromkeys((entry['name'],entry['types']) for entry in options))
        automatic=(matches[0]['name'],matches[0]['types']) if len(matches)==1 else None
        return automatic,candidates

    def apply_sol_module(self,module,mappings,*,selection=None):
        signals=self.sol_signals(module)
        if selection is None:
            source,_=self.sol_classification(module)
            selection=(list(source[1]),source) if source else (parse_ngtype(self.ngtype_text.text()),None)
        types,source=selection
        detected=self.sol_channels(module)
        known={(s['result'],s['labels']):s for s in self.channel_rows()}
        for channel in detected:
            old=known.get((channel['result'],channel['labels']))
            if old:
                channel['name']=old['name']
                channel['enabled'] &= old['enabled']
        missing=not any(s['enabled'] for s in detected)
        aliases=[{'match':{'包含':'contains','等于':'exact'}.get(self.text(self.aliases,i,0),self.text(self.aliases,i,0)),
                  'value':self.text(self.aliases,i,1),'type':self.target_value(self.aliases,i,2),
                  'source':self.target_value(self.aliases,i,3)}
                 for i in range(self.aliases.rowCount())]
        retained=[alias for alias in aliases if alias['type'] in types and
                  (not alias['source'] or alias['source'] in {s['name'] for s in detected})]
        config={'schema':'vt-script-product/1','product':self.product.text(),'use_ai':self.use_ai.isChecked() and not missing,
                'types':types,'aliases':retained,'signals':[{'name':r['name'],'type':mappings.get(r['name'],'')} for r in signals]}
        if detected and (detected!=ai_sources({}) or any(a['source'] for a in retained)):
            config['ai_sources']=detected
        self.load_config(config,ngtype_source=source)
        self.runtime_types.setText('-'.join(types))
        self.variables.source.setCurrentIndex(0)
        detail=f'已从「{source[0]}」读取 NGtype。' if source else '未找到适用的次品分类，沿用当前 NGtype。'
        if len(retained)!=len(aliases):
            detail+=f'已移除 {len(aliases)-len(retained)} 条来源或目标不在本流程的 AI 归类规则，请核对。'
        if missing:
            detail+='无可用 AI 输入，已关闭 AI 判定。'
        else:
            detail+=f'识别到 {len(detected)} 组 AI 输入。'
            if any(not s['enabled'] for s in detected):
                detail+='已停用：'+'、'.join(s['name'] for s in detected if not s['enabled'])
        self.notify('已导入 '+module['flow']+' / '+module['name']+' 的变量。'+detail)

    @staticmethod
    def module_key(module):
        return module['flow_id'],module['id']

    def change_target(self,module):
        path=(self.variables.metadata or {}).get('path','')
        key=(self.variables.solution_key(path),*self.module_key(module)) if module else None
        if key!=self.active_target:
            if self.active_target is None:
                try:
                    # A restored module belongs to its original SOL. Never seed
                    # another module with its USER CODE or variable mappings.
                    if self.restored_from_sol and self.form_state() == self.saved_form:
                        self.target_base = (default_config(), None, None)
                    else:
                        self.target_base=(self.read_config(),self.previous,self.ngtype_source)
                    self.restored_from_sol = False
                except ScriptError:
                    self.target_base=(default_config(),None,None)
            else:
                self.keep_draft(self.active_target)
            self.active_target=key
            if key:
                kept=self.drafts.get(key)
                if kept is not None:
                    restored='已恢复 '+module['flow']+' / '+module['name']+' 未暂存的修改。'
                    if self.restore_form(kept) is None:
                        self.notify(restored+'配置还不完整，补齐后再暂存或应用。',True)
                    else:
                        self.notify(restored)
                else:
                    staged=self.staged.get(key)
                    self.load_config(*(staged or self.target_base))
                    if not staged:self.auto_channels(module)
                    self.baselines[key]=self.form_state()
                    if staged:
                        self.runtime_types.setText('-'.join(staged[0]['types']))
                        self.notify('已恢复 '+module['flow']+' / '+module['name']+' 的暂存。')
        self.show_routes(module)
        self.update_stage_markers()

    def update_stage_markers(self):
        path=self.variables.solution_key((self.variables.metadata or {}).get('path',''))
        modified={(flow,module) for source,flow,module in self.drafts if source==path and (source,flow,module)!=self.active_target}
        if self.active_target and self.active_target[0]==path and self.active_modified():modified.add(self.active_target[1:])
        self.variables.mark_staged({(flow,module) for source,flow,module in self.staged if source==path},modified)
        self.stage_button.setText('更新暂存' if self.active_target in self.staged else '暂存')
        self.stage_button.setEnabled(self.active_target is not None and not self.is_busy())

    def stage_module(self):
        if self.is_busy() or self.active_target is None:
            return
        config=self.refresh()
        if config is None:
            return
        self.staged[self.active_target]=(deepcopy(config),self.previous,self.ngtype_source)
        self.baselines[self.active_target]=self.form_state();self.drafts.pop(self.active_target,None)
        self.update_stage_markers()
        module=self.variables.selected_module()
        self.notify('已暂存 '+module['flow']+' / '+module['name']+'。')

    def review_sol_application(self,module):
        if self.is_busy():return
        if module is None or not self.variables.metadata:
            self.notify('请先打开 SOL 并选择目标脚本模块。',True);return
        c=self.refresh()
        if c is None:return
        try:
            from sol_apply import config_for_module
            if module.get('ai_routes'):
                used={s['result'] for s in ai_sources(c)}|{s['name'] for s in c['signals']}
                unmapped=[r['name'] for r in module['inputs'] if r['name'].endswith('Result')
                          and r['name'] not in used and r['type']=='int']
                if unmapped:
                    raise ScriptError('尚未配置独立信号 '+ '、'.join(unmapped)+'，请先点击「使用此模块变量」核对分类。')
            c=config_for_module(c,module,auto_link=True)
            if c!=self.config:
                self.load_config(c,self.previous,self.ngtype_source)
            path=self.variables.metadata['path']
            dialog=SolApplyDialog(path,module,c,self,password=self.variables.session_password(path))
            try:
                if not dialog.exec():return
                request={'path':path,'module_id':module['id'],'config':c,
                         'expected_bindings':dialog.plan['bindings'],
                         'output':dialog.output.text(),'password':dialog.password.text(),
                         'applications':dialog.sdk.text(),'previous':self.previous}
            finally:dialog.password.clear();dialog.deleteLater()
            self.start_sol_application(request)
        except Exception as exc:self.notify(str(exc),True)

    def start_sol_application(self,request):
        if self.is_busy():return
        self._apply_password=request.get('password')
        self.worker=SolApplyJob(request,self);self.worker.result.connect(self.test_finished)
        self.worker.failed.connect(self.test_failed);self.worker.finished.connect(self.job_stopped)
        self.worker.progress.connect(self.notify)
        for widget in (self.config_panel,self.test_inputs,self.run_button,self.regression_button,self.stage_button,self.variables,self.sol_panel):widget.setEnabled(False)
        self.progress.setRange(0,0);self.progress.show();self.notify('正在准备 VM 编译与方案另存…');self.worker.start()

    def add_alias(self):
        i=self.aliases.rowCount();self.aliases.insertRow(i)
        try:target=parse_ngtype(self.ngtype_text.text())[0]
        except ScriptError:target=''
        for j,value in enumerate(('包含','新标签',target)):self.aliases.setItem(i,j,QTableWidgetItem(value))
        self.changed()

    def delete_row(self,table):
        if table.currentRow()>=0:table.removeRow(table.currentRow());self.changed()

    def notify(self,text,error=False):
        from diagnostic_log import event
        if text:event('script','message',text=text,error_event=error)
        self.message.setText(text);self.message.setProperty('error',error)
        self.message.style().unpolish(self.message);self.message.style().polish(self.message)

    def open_config(self):
        path,_=QFileDialog.getOpenFileName(self,'打开产品配置','','JSON (*.json)')
        if not path:return
        try:
            if Path(path).stat().st_size>1_000_000:raise ScriptError('产品配置文件超过1MB。')
            self.load_config(json.loads(Path(path).read_text(encoding='utf-8-sig')))
            self.notify('已打开产品配置：'+path)
        except Exception as exc:self.notify(str(exc),True)

    def save_config(self):
        c=self.refresh()
        if c is None:return
        path,_=QFileDialog.getSaveFileName(self,'保存产品配置',c['product']+'.json','JSON (*.json)')
        if path:
            try:
                Path(path).write_text(json.dumps(c,ensure_ascii=False,indent=2),encoding='utf-8')
                if self.active_target is None:
                    self.saved_form = self.form_state()
                self.notify('已保存产品配置。')
            except Exception as exc:self.notify('配置保存失败：'+str(exc),True)

    def import_regions(self):
        path,_=QFileDialog.getOpenFileName(self,'导入已有 UserScript.cs 的两个 USER CODE 区','','C# (*.cs)')
        if not path:return
        try:
            if Path(path).stat().st_size>1_000_000:raise ScriptError('脚本超过1MB。')
            source=Path(path).read_text(encoding='utf-8-sig');user_regions(source);self.previous=source;self.refresh()
        except Exception as exc:self.notify(str(exc),True)

    def clear_regions(self):self.previous=None;self.refresh()

    def copy_code(self):
        if self.refresh() is not None:
            QApplication.clipboard().setText(self.sources['UserScript.cs'])
            self.notify('已复制脚本。粘贴到 VM 脚本模块后，请按变量清单手工配置输入、输出。')

    def make_test_panel(self):
        test=QWidget();layout=QVBoxLayout(test);layout.setContentsMargins(12,12,12,12);layout.setSpacing(10)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        info=QLabel('编译并执行当前生成的 C#；使用离线 VM 输入输出替身，不运行现有视觉方案。')
        info.setWordWrap(True);info.setObjectName('Subtle');layout.addWidget(info)
        self.test_inputs=QGroupBox('当前测试帧');form=QFormLayout(self.test_inputs)
        form.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self.runtime_types=QLineEdit();form.addRow('NGtype',self.runtime_types)
        self.ai_tests=QTabWidget()
        self.test_channels={}
        form.addRow(self.ai_tests)
        speedrow=QHBoxLayout();self.speed=QSpinBox();self.speed.setRange(-2147483648,2147483647);self.speed.setValue(100)
        self.save_speed=QSpinBox();self.save_speed.setRange(-2147483648,2147483647);self.save_speed.setValue(80)
        speedrow.addWidget(self.speed);speedrow.addWidget(QLabel('起始存图速度'));speedrow.addWidget(self.save_speed);form.addRow('speed',speedrow)
        self.signal_values=self.table(['独立信号输入','当前值']);form.addRow(self.signal_values);layout.addWidget(self.test_inputs)
        actions=QHBoxLayout();self.run_button=self.button('编译并测试当前帧',lambda:self.start_test('frame'),actions);self.run_button.setObjectName('Primary')
        self.regression_button=self.button('运行预设回归',lambda:self.start_test('regression'),actions);actions.addStretch();layout.addLayout(actions)
        self.test_status=QLabel('尚未运行。Process 返回值与四项输出会显示在下面。');self.test_status.setWordWrap(True);layout.addWidget(self.test_status)
        self.test_status.setTextFormat(Qt.TextFormat.PlainText)
        self.result_tabs=QTabWidget();self.result_tabs.setMinimumHeight(235);layout.addWidget(self.result_tabs,1)
        self.output_values=self.table(['输出变量','类型','最近一次测试值']);self.output_values.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.output_values.horizontalHeader().setSectionResizeMode(0,QHeaderView.ResizeMode.ResizeToContents)
        self.output_values.horizontalHeader().setSectionResizeMode(1,QHeaderView.ResizeMode.ResizeToContents)
        self.fill(self.output_values,[[r['name'],r['type'],'等待测试'] for r in variable_rows(default_config()) if r['direction']=='输出'])
        self.result_tabs.addTab(self.output_values,'四项输出')
        self.regression_values=self.table(['用例','预期位串','实际位串','返回值','结果']);self.regression_values.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.result_tabs.addTab(self.regression_values,'预设回归结果')
        self.test_scroll=QScrollArea();self.test_scroll.setWidgetResizable(True);self.test_scroll.setWidget(test);self.tabs.addTab(self.test_scroll,'离线测试')

    def sync_ai_tests(self,config):
        """Keep each test frame attached to its input pair across code refreshes."""
        channels=ai_sources(config)
        pairs=[(s['result'],s['labels']) for s in channels]
        if list(self.test_channels)!=pairs:
            previous=self.test_channels
            self.test_channels={}
            self.ai_tests.clear()
            for pair in pairs:
                if pair in previous:
                    panel,result,state,labels=previous.pop(pair)
                else:
                    panel=QWidget()
                    form=QFormLayout(panel)
                    row=QHBoxLayout()
                    result=QComboBox()
                    result.addItems(['1 · AI 正常','0 · AI 异常'])
                    state=QComboBox()
                    state.addItems(['正常标签数组','模拟读取失败','模拟数组缺失','模拟负数量','模拟超容量'])
                    row.addWidget(result)
                    row.addWidget(state,1)
                    form.addRow(pair[0],row)
                    labels=QPlainTextEdit()
                    labels.setObjectName('ScriptLabels')
                    labels.setFixedHeight(66)
                    labels.setPlaceholderText('每行一个标签，或用逗号分隔')
                    form.addRow(pair[1],labels)
                self.ai_tests.addTab(panel,'')
                self.test_channels[pair]=(panel,result,state,labels)
            for panel,*_ in previous.values():
                panel.deleteLater()
        for i,s in enumerate(channels):
            active=config['use_ai'] and s['enabled']
            self.ai_tests.setTabText(i,s['name']+('' if active else ' · 停用'))
            self.ai_tests.widget(i).setEnabled(active)
        _,self.ai_result,self.array_state,self.labels=self.test_channels[pairs[0]]

    def current_case(self):
        data={'NGtype':self.runtime_types.text(),'speed':self.speed.value(),'起始存图速度':self.save_speed.value()}
        for i in range(self.signal_values.rowCount()):data[self.text(self.signal_values,i,0)]=1-self.signal_values.cellWidget(i,1).currentIndex()
        data=physical_inputs(self.config or {},data)
        for (result,port),(_,choice,status,editor) in self.test_channels.items():
            data[result]=1-choice.currentIndex()
            data[port]=[v.strip() for v in re.split('[,，\r\n]',editor.toPlainText()) if v.strip()]
            state=status.currentIndex()
            if state==2:
                data[port]=None
            elif state:
                fault={1:{'label_read_status':1},3:{'label_count':-1},4:{'label_count':4097}}
                data.setdefault('ai_faults',{})[port]=fault[state]
        return data

    def start_test(self,action):
        if self.is_busy():return
        c=self.refresh()
        if c is None:return
        if action=='frame':self.fill(self.output_values,[[r['name'],r['type'],'正在测试…'] for r in variable_rows(c) if r['direction']=='输出'])
        self.worker=ScriptJob(action,c,self.current_case(),self.previous,self)
        self.worker.result.connect(self.test_finished);self.worker.failed.connect(self.test_failed);self.worker.finished.connect(self.job_stopped)
        self.config_panel.setEnabled(False);self.test_inputs.setEnabled(False);self.run_button.setEnabled(False);self.regression_button.setEnabled(False)
        self.stage_button.setEnabled(False)
        self.variables.setEnabled(False)
        self.sol_panel.setEnabled(False)
        self.progress.setRange(0,0);self.progress.show();self.test_status.setText('正在编译并执行 C#…');self.notify('正在编译生成的源码并运行离线用例…');self.worker.start()

    def test_failed(self,text):
        self._apply_password=None
        self.notify(text,True)
        if getattr(self.worker,'action','')!='apply':self.test_status.setText('测试未完成：'+text)

    def test_finished(self,action,data):
        if action=='apply':
            if data.get('metadata'):
                source=self.variables.solution_key(self.variables.metadata['path'])
                destination=self.variables.solution_key(data['metadata']['path'])
                if source in self.shared_classification:
                    self.shared_classification[destination]=self.shared_classification.pop(source)
                target_id=str(data['module_id'])
                # Other modules keep their staged and unstaged work on the new copy; the applied one is now in it.
                for store in (self.staged,self.drafts,self.baselines):
                    for key in list(store):
                        if key[0]==source:
                            value=store.pop(key)
                            if key[2]!=target_id:
                                store[(destination,*key[1:])]=value
                target=next(m for m in data['metadata']['scripts'] if m['id']==target_id)
                self.active_target=(destination,*self.module_key(target))
                self.baselines[self.active_target]=self.form_state()
                self.variables.set_metadata(data['metadata'],target_id=target_id)
                self.variables.remember_password(data['metadata']['path'],self._apply_password)
            self.variables.status.setText('已保存并继续编辑：'+data['output'])
            self._apply_password=None
            self.notify('已继续使用新方案：'+data['output']+'。可切换流程修改下一脚本，之前已应用的修改会保留。检测流程未运行。')
            return
        if action=='frame':
            row=data['results'][0];outputs=row['outputs']
            self.fill(self.output_values,[[r['name'],r['type'],outputs[r['name']]] for r in variable_rows(self.config) if r['direction']=='输出'])
            self.output_values.resizeRowsToContents();self.result_tabs.setCurrentIndex(0)
            self.test_status.setText('Process 返回：'+str(row['process_return'])+'    标签数组读取：'+str(row['label_read_calls'])+' 次')
            self.notify('C# 编译与执行完成。'+('存在分类或配置异常，请检查 NG_name。' if not row['process_return'] else '业务 NG 通过输出位判断。'),not row['process_return'])
        else:
            self.fill(self.regression_values,[[r['name'],r['expected_bits'],r['actual']['outputs'][port_name(self.config,'outResult_index')],r['actual']['process_return'],'通过' if r['passed'] else '不一致'] for r in data['cases']])
            self.result_tabs.setCurrentIndex(1);self.test_status.setText('预设回归：'+str(data['passed'])+' / '+str(data['total'])+' 通过')
            self.notify('预设回归完成：'+str(data['passed'])+' / '+str(data['total'])+' 通过。',data['passed']!=data['total'])
        self.test_scroll.ensureWidgetVisible(self.result_tabs)

    def job_stopped(self):
        self._apply_password=None
        self.config_panel.setEnabled(True);self.test_inputs.setEnabled(True);self.run_button.setEnabled(True);self.regression_button.setEnabled(True);self.progress.hide()
        self.variables.setEnabled(True)
        self.sol_panel.setEnabled(True)
        job=self.worker;self.worker=None;job.deleteLater()
        self.update_stage_markers()

    def is_busy(self):
        return (self.worker is not None or self.variables.is_busy() or
                getattr(getattr(self,'assistant',None),'job',None) is not None)
