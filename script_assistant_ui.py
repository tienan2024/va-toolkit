"""A visible, reversible rule review inside the VM script workspace."""
from copy import deepcopy
from html import escape
import math
from pathlib import Path
import threading

from PySide6.QtCore import QThread, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QTextOption
from PySide6.QtWidgets import (QFileDialog, QHBoxLayout, QLabel, QMenu, QPlainTextEdit,
                               QPushButton, QSizePolicy, QTextBrowser, QVBoxLayout, QWidget)

from appearance import appearance_settings, guide_portrait
from assistant_skill import install_skill
from codex_bridge import AssistantError
from script_assistant import load_review, prepare
from script_generator import ScriptError


class RuleJob(QThread):
    phase = Signal(int, str)
    result = Signal(object)
    failed = Signal(str)

    def __init__(self, config, source, parent):
        super().__init__(parent)
        self.config = config
        self.source = source
        self.cancel = threading.Event()

    def run(self):
        try:
            data = prepare(self.config, **self.source, cancel=self.cancel, progress=self.phase.emit)
        except (AssistantError, ScriptError) as error:
            self.failed.emit(str(error))
        except Exception:
            # Do not put user text, compiler diagnostics or model output in debug archives.
            self.failed.emit('未能完成修改。请检查当前配置和离线编译环境。')
        else:
            self.result.emit(data)


def _plain(text=''):
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    return label


def _diff_html(result):
    lines = ['<b>本次改动</b>']
    lines.extend('• '+escape(change) for change in result['changes'])
    lines.extend('<b style="color:#99420d">'+escape(w)+' </b>' for w in result['warnings'])
    probes = result['tests']['probes']
    if probes:
        lines.append('<b>标签实测</b>')
        for probe in probes[:12]:
            lines.append(escape(f"{probe['channel']}  ·  {probe['label']}  →  {probe['bits']}"))
        if len(probes)>12:
            lines.append(f'另有 {len(probes)-12} 项标签测试通过。')
    if not result['diff']:
        lines.append('<br>生成的 C# 未改变，规则或运行时次品分类已调整。')
    else:
        lines.append('<br><b>C# 对比</b>　红色删除，绿色新增')
        for line in result['diff'].splitlines()[2:]:
            color = {'+':'#006744', '-':'#af2b32', '@':'#6441a3'}.get(line[:1], '#58687B')
            if line.startswith(('@@','+','-')) or line.strip().startswith('// USER CODE'):
                lines.append(f'<span style="color:{color};font-family:Consolas">{escape(line)}</span>')
    return '<br>'.join(lines)


class ScriptAssistant(QWidget):
    """A candidate is valid only for the exact form and target that created it."""
    petRequested = Signal()
    activityChanged = Signal()

    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.job = None
        self.problem = ''
        self.candidate = self.undo_pair = self.before = None
        self.tick = 0
        self.clock = QTimer(self, interval=48)
        self.clock.timeout.connect(self.animate)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 12)
        layout.setSpacing(9)

        header = QHBoxLayout()
        self.portrait = QLabel()
        self.portrait.setFixedSize(60, 64)
        self.portrait.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header.addWidget(self.portrait)
        intro = QVBoxLayout()
        self.title = _plain('脚本助手')
        self.title.setStyleSheet('font-size:16px; font-weight:700; color:#263952')
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        intro.addWidget(self.title)
        self.status = _plain('告诉我想改的规则，我会先生成对比并试跑。')
        self.status.setObjectName('Subtle')
        self.status.setWordWrap(True)
        intro.addWidget(self.status)
        header.addLayout(intro, 1)
        self.pet_button = QPushButton('桌面宠物')
        self.pet_button.setToolTip('在桌面显示宠物并展开对话')
        self.pet_button.clicked.connect(self.petRequested.emit)
        header.addWidget(self.pet_button)
        self.install = QPushButton('安装技能')
        self.install.setToolTip('安装或更新当前用户的 va-toolkit 技能，供外部 Codex 会话调用')
        self.install.clicked.connect(self.install_current)
        header.addWidget(self.install)
        self.stop = QPushButton('停止')
        self.stop.clicked.connect(self.ask_or_stop)
        header.addWidget(self.stop)
        layout.addLayout(header)
        self.prompt = QPlainTextEdit()
        self.prompt.setPlaceholderText('例如，把胶滴归入接头，保留其它规则和输出位顺序。')
        self.prompt.setFixedHeight(70)
        self.prompt.setStyleSheet('QPlainTextEdit {background:white;color:#193753;border:1px solid #bccbde;'
                                  'border-radius:8px;padding:8px;font-size:14px;}'
                                  'QPlainTextEdit:focus {border:1px solid #725498;}')
        self.prompt.setTabChangesFocus(True)
        layout.addWidget(self.prompt)
        note = _plain('本机 Codex 会将需求和判定规则交给模型服务。请勿填写密码或敏感信息。')
        note.setWordWrap(True)
        note.setObjectName('Subtle')
        note.setToolTip('发送分类、标签、独立信号、检测路名称及开关。工具箱不会附加 SOL、文件路径、脚本源码、产品名或变量备注。')
        layout.addWidget(note)

        actions = QHBoxLayout()
        self.examples = QPushButton('示例')
        self.examples.setMenu(QMenu(self.examples))
        self.examples.menu().aboutToShow.connect(self.fill_examples)
        self.open_review = QPushButton('导入修改单')
        self.open_review.setToolTip('导入外部 Codex 生成的修改单，在本机重新编译并验证。')
        self.open_review.clicked.connect(self.import_review)
        self.ask = QPushButton('交给 Codex')
        self.ask.setObjectName('Primary')
        self.ask.clicked.connect(self.ask_or_stop)
        actions.addWidget(self.examples)
        actions.addWidget(self.open_review)
        actions.addStretch(1)
        actions.addWidget(self.ask)
        layout.addLayout(actions)
        self.inputs = (self.prompt, note, self.install, self.examples, self.open_review, self.ask)

        self.steps = []
        row = QHBoxLayout()
        row.setSpacing(4)
        for text in ('读规则', '核对', '生成 C#', '离线测试', '待确认'):
            label = _plain(text)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setFixedHeight(27)
            self.steps.append(label)
            row.addWidget(label, 1)
        layout.addLayout(row)
        self.timeline(0)
        self.detail = QTextBrowser()
        self.detail.setOpenLinks(False)
        self.detail.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.detail.setMinimumHeight(62)
        self.detail.setStyleSheet('QTextBrowser { background:white; color:#263952; border:1px solid #d6dfea;'
                                  'border-radius:8px; padding:10px; font-size:13px; }')
        layout.addWidget(self.detail, 1)
        footer = QHBoxLayout()
        self.retry = QPushButton('重提需求')
        self.retry.clicked.connect(self.retry_request)
        footer.addWidget(self.retry)
        self.undo = QPushButton('撤回修改')
        self.undo.clicked.connect(self.revert)
        self.undo.setEnabled(False)
        footer.addWidget(self.undo)
        footer.addStretch(1)
        self.view = QPushButton('查看脚本')
        self.view.clicked.connect(lambda: page.tabs.setCurrentIndex(0))
        self.accept = QPushButton('采用修改')
        self.accept.setObjectName('Primary')
        self.accept.clicked.connect(self.adopt)
        self.accept.setEnabled(False)
        footer.addWidget(self.view)
        footer.addWidget(self.accept)
        layout.addLayout(footer)
        self.prompt.textChanged.connect(self.drop_candidate)
        self.welcome()

    def mode(self, state):
        self.display_mode = state
        for w in self.inputs:
            w.setVisible(state == 'input')
        for w in self.steps:
            w.setVisible(state != 'input')
        self.stop.setVisible(state == 'working')
        self.retry.setVisible(state in ('review','adopted'))
        self.retry.setText('继续修改' if state == 'adopted' else '重提需求')
        self.view.setVisible(state == 'adopted')
        self.accept.setVisible(state == 'review')
        self.undo.setVisible(self.undo_pair is not None and state in ('adopted','input'))

    def retry_request(self):
        self.drop_candidate()
        self.welcome()
        self.prompt.setFocus()
        self.prompt.selectAll()

    def refresh_avatar(self):
        settings = appearance_settings()
        portrait = guide_portrait(settings.value('ui/portrait','',type=str), 112)
        portrait.setDevicePixelRatio(2)
        self.portrait.setPixmap(portrait)
        self.portrait.setContentsMargins(0, 0, 0, 0)
        self.motion = settings.value('ui/motion', True, type=bool)
        return QIcon(portrait)

    def showEvent(self, event):
        super().showEvent(event)
        icon = self.refresh_avatar()
        index = self.page.tabs.indexOf(self)
        if index >= 0:
            self.page.tabs.setTabIcon(index, icon)
        self.sync_state()

    def welcome(self):
        self.problem = ''
        self.mode('input')
        self.timeline(0)
        self.status.setText('告诉我想改的规则，我会先生成对比并试跑。')
        self.detail.setHtml('<b>可以这样改</b><br><br>把标签归到另一种次品分类，或只调整某一路 AI。'
                            '<br>新增独立检测信号，调整输出顺序，或停用 AI 并保留端口。'
                            '<br><br>采用后只更新当前表单。暂存、应用到 SOL 和另存均由你决定。')
        self.activityChanged.emit()

    def install_current(self):
        try:
            path = install_skill()
        except (OSError, ValueError) as exc:
            self.status.setText('安装未完成，'+str(exc))
        else:
            self.status.setText('已安装 $va-toolkit。可在新的 Codex 会话中调用。')
            self.install.setToolTip(str(path))

    def fill_examples(self):
        menu = self.examples.menu()
        menu.clear()
        try:
            config = self.page.read_config()
        except (ScriptError, IndexError):
            menu.addAction('请先补全左侧规则').setEnabled(False)
            return
        types = config['types']
        examples = [('增加独立信号', f'增加独立信号 外观Result，异常时归入{types[0]}，保留原有规则。'),
                    ('修改标签映射', f'将包含“划伤”的标签归入{types[0]}，其余保持不变。'),
                    ('切换 AI 判定', ('停用' if config['use_ai'] else '启用')+' AI 总开关，保留所有现有输入。')]
        for label, text in examples:
            menu.addAction(label, lambda checked=False, prompt=text: self.prompt.setPlainText(prompt))

    def state(self):
        return (self.page.active_target, deepcopy(self.page.form_state()))

    def sync_state(self):
        target = self.page.variables.selected_module()
        caption = (target['flow']+' / '+target['name']) if target else self.page.product.text()
        self.title.setText('脚本助手   ·   '+caption)
        self.title.setToolTip(self.title.text())
        if self.job:
            return
        if self.candidate and self.state() != self.before:
            self.drop_candidate()
        if self.undo_pair and self.state() != self.undo_pair[0]:
            self.undo_pair = None
            self.undo.setEnabled(False)
            self.undo.hide()
            if self.display_mode == 'adopted':
                self.welcome()
        self.activityChanged.emit()

    def drop_candidate(self):
        if self.candidate:
            self.candidate = None
            self.accept.setEnabled(False)
            self.timeline(0)
            self.welcome()
            self.status.setText('需求或脚本已变更，请重新生成。')

    def animate(self):
        self.tick += 1
        if self.motion:
            shift = round(4*math.sin(self.tick*.20))
            self.portrait.setContentsMargins(0, 4+shift, 0, 4-shift)
        if self.motion and not self.tick % 9:
            self.stop.setText('停止' + '·' * (1+(self.tick//9)%3))

    def timeline(self, active):
        self.phase_index = active
        self.steps[-1].setText('已采用' if active==6 else '待确认')
        for i, label in enumerate(self.steps, 1):
            background, color = ('#E9EFF5','#566B81')
            if i < active:
                background, color = '#DDF3EC', '#116451'
            elif i == active:
                background, color = '#604997', 'white'
            label.setStyleSheet(f'background:{background};color:{color};border-radius:5px;font-size:12px;')

    def ask_or_stop(self):
        if self.job:
            self.job.cancel.set()
            self.stop.setEnabled(False)
            self.status.setText('正在停止，已完成的结果不会写入表单。')
            self.activityChanged.emit()
            return
        text = self.prompt.toPlainText().strip()
        if not text or len(text) > 2000:
            self.status.setText('请先用 1～2000 字告诉我想改什么。')
            self.prompt.setFocus()
            return
        self.start(request=text)

    def import_review(self):
        path, _ = QFileDialog.getOpenFileName(self,'导入脚本修改单','','修改单 (*.json)')
        if path:
            self.open_review_file(path)

    def open_review_file(self, path):
        if self.page.is_busy() or self.candidate is not None:
            return
        try:
            review = load_review(Path(path))
        except (ValueError, OSError):
            self.failure('无法读取修改单，请检查文件格式和内容。')
            return
        self.prompt.clear()
        self.start(review=review)

    def start(self, **source):
        if self.page.is_busy():
            self.status.setText('请先等待当前测试或 SOL 操作完成。')
            self.activityChanged.emit()
            return
        self.drop_candidate()
        self.problem = ''
        if self.page.previous is not None:
            self.failure('已保留导入的 USER CODE。助手只编辑表格生成的规则，请手工核对自定义代码。')
            return
        config = self.page.refresh()
        if config is None:
            self.failure('请先修正产品配置。'+self.page.message.text())
            return
        self.before = self.state()
        self.job = RuleJob(config, source, self)
        self.job.phase.connect(self.progress)
        self.job.failed.connect(self.failure)
        self.job.result.connect(self.ready)
        self.job.finished.connect(self.finished)
        self.mode('working')
        self.lock_controls(True)
        self.detail.setPlainText(('你的需求\n'+source['request']+'\n\n' if 'request' in source else '')+
                                 '已保留当前表单，接下来的操作均在副本中进行。')
        self.timeline(1)
        self.status.setText('正在读取当前脚本规则')
        self.activityChanged.emit()
        self.clock.start()
        self.job.start()

    def lock_controls(self, busy):
        for widget in (self.examples, self.install, self.open_review, self.prompt, self.page.sol_panel,
                       self.page.config_panel, self.page.variables, self.page.run_button, self.page.regression_button):
            widget.setEnabled(not busy)
        self.undo.setEnabled(not busy and self.undo_pair is not None)
        self.stop.setEnabled(True)
        self.stop.setText('停止')
        self.page.update_stage_markers()

    def progress(self, phase, text):
        if self.job.cancel.is_set():
            return
        self.timeline(phase)
        self.status.setText(text)
        self.detail.append(f'<p style="color:#566B81">0{phase}　{escape(text)}</p>')
        self.activityChanged.emit()

    def failure(self, text):
        self.problem = text
        self.mode('input')
        self.timeline(0)
        self.status.setText('脚本保持原样')
        self.detail.setPlainText(text)
        self.activityChanged.emit()

    def ready(self, result):
        if self.before != self.state() or self.job.cancel.is_set():
            self.failure('已停止或目标已改变，请重新生成。')
            return
        self.candidate = result
        self.mode('review')
        self.detail.setHtml(_diff_html(result))
        self.status.setText(f"{len(result['changes'])} 项改动  ·  {result['tests']['passed']} 项离线测试通过")

    def finished(self):
        job, self.job = self.job, None
        if job.cancel.is_set():
            self.candidate = None
            self.failure('已停止，当前脚本未改变。')
        job.deleteLater()
        self.clock.stop()
        self.portrait.setContentsMargins(0, 0, 0, 0)
        self.lock_controls(False)
        self.sync_state()
        self.accept.setEnabled(self.candidate is not None)
        self.activityChanged.emit()

    def adopt(self):
        if self.page.is_busy() or not self.candidate:
            return
        if self.state() != self.before:
            self.drop_candidate()
            return
        result, self.candidate = self.candidate, None
        self.accept.setEnabled(False)
        self.page.load_config(result['config'], ngtype_source=self.page.ngtype_source)
        if self.page.config != result['config'] or not self.page.sources:
            self.page.restore_form(self.before[1])
            self.failure('表单与已验证的规则不一致，已恢复原始配置。')
            return
        self.undo_pair = (self.state(), self.before)
        self.mode('adopted')
        self.undo.setEnabled(True)
        self.timeline(6)
        self.status.setText('已更新当前表单和 C#。尚未暂存或写入 SOL。')
        self.activityChanged.emit()
        self.page.notify('已采用助手修改。请核对脚本，再按需暂存或应用到 SOL。')
        # Make the change visible in the actual editor, including below the fold.
        old = self.before[1]
        new = self.page.form_state()
        for index, widget in ((3,self.page.signals),(4,self.page.aliases),(2,self.page.ngtype_text),
                              (1,self.page.use_ai),(9,self.page.channels)):
            if old[index] != new[index]:
                self.page.rule_scroll.ensureWidgetVisible(widget, 18, 24)
                if index in (3,4,9):
                    row = next((i for i,v in enumerate(new[index]) if i>=len(old[index]) or v!=old[index][i]), None)
                    if row is not None:
                        widget.selectRow(row)
                        widget.scrollToItem(widget.item(row, 0))
                break

    def revert(self):
        if self.page.is_busy() or not self.undo_pair:
            return
        applied, original = self.undo_pair
        self.undo_pair = None
        self.undo.setEnabled(False)
        if self.state() != applied:
            self.status.setText('目标或配置已变化，保留了后续修改。')
            return
        self.drop_candidate()
        self.page.restore_form(original[1])
        self.timeline(0)
        self.welcome()
        self.status.setText('已撤回最近一次表单修改，暂存和 SOL 文件未改变。')
