"""A visible, reversible rule review inside the VM script workspace."""
from copy import deepcopy
from html import escape
from pathlib import Path
import threading

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QPlainTextEdit,
                               QPushButton, QTextBrowser, QVBoxLayout)
from assistant_cursor import ActionCursor
from codex_bridge import AssistantError
from script_assistant import load_review, prepare
from script_generator import ScriptError, ai_sources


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


class ScriptAssistant(QDialog):
    """A review-only dialog. Requests live in the pet or the external CLI."""
    activityChanged = Signal()

    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.job = self.candidate = self.undo_pair = self.before = None
        self.problem = ''
        self.phase_index = 0
        self.display_mode = 'input'
        self.cursor_demo = ActionCursor(page)
        self.setWindowTitle('核对脚本修改')
        self.resize(750, 550)
        self.prompt = QPlainTextEdit(self)
        self.prompt.hide()
        self.prompt.textChanged.connect(self.drop_candidate)
        layout = QVBoxLayout(self)
        self.title = _plain()
        self.status = _plain()
        self.detail = QTextBrowser()
        self.detail.setOpenLinks(False)
        layout.addWidget(self.title)
        layout.addWidget(self.status)
        layout.addWidget(self.detail, 1)
        row = QHBoxLayout()
        layout.addLayout(row)
        dismiss = QPushButton('放弃修改')
        dismiss.clicked.connect(self.drop_candidate)
        row.addWidget(dismiss)
        row.addStretch()
        self.apply_button = QPushButton('采用修改')
        self.apply_button.setObjectName('Primary')
        self.apply_button.setEnabled(False)
        self.apply_button.clicked.connect(self.adopt)
        row.addWidget(self.apply_button)
        self.sync_state()

    def welcome(self):
        self.display_mode = 'input'
        self.hide()
        self.activityChanged.emit()

    def show_changes(self):
        if self.candidate:
            self.open()
            self.raise_()

    def demonstrate(self, config):
        page = self.page
        old = page.config
        actions = []
        if not old:
            return
        sources = ai_sources(old), ai_sources(config)
        if sources[0] != sources[1]:
            added = len(sources[1]) > len(sources[0])
            actions.append((page.channels, page.add_ai_button if added else page.channels,
                            '添加 AI' if added else '调整检测路'))
        if config['types'] != old['types']:
            actions.append((page.ngtype_text, page.ngtype_text, '修改次品分类'))
        if config['use_ai'] != old['use_ai'] and sources[0] == sources[1]:
            actions.append((page.use_ai, page.use_ai, '切换 AI 判定'))
        for name, widget, button, caption in (
            ('aliases', page.aliases, page.add_alias_button, '归类规则'),
            ('signals', page.signals, page.add_signal_button, '独立信号')):
            if old[name] != config[name]:
                added = len(config[name]) > len(old[name])
                actions.append((widget, button if added else widget, ('添加' if added else '调整') + caption))
        self.cursor_demo.play(actions)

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
            if self.display_mode == 'adopted':
                self.welcome()
        self.activityChanged.emit()

    def drop_candidate(self):
        if self.candidate:
            self.candidate = None
            self.cursor_demo.cancel()
            self.apply_button.setEnabled(False)
            self.timeline(0)
            self.welcome()
            self.status.setText('需求或脚本已变更，请重新生成。')

    def timeline(self, active):
        self.phase_index = active

    def ask_or_stop(self):
        if self.job:
            self.job.cancel.set()
            self.status.setText('正在停止，已完成的结果不会写入表单。')
            self.activityChanged.emit()
            return
        text = self.prompt.toPlainText().strip()
        if not text or len(text) > 2000:
            self.status.setText('请先用 1～2000 字告诉我想改什么。')
            self.prompt.setFocus()
            return
        self.start(request=text)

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
        self.job.finished.connect(self.on_job_finished)
        self.display_mode = 'working'
        self.lock_controls(True)
        self.detail.setPlainText(('你的需求\n'+source['request']+'\n\n' if 'request' in source else '')+
                                 '已保留当前表单，接下来的操作均在副本中进行。')
        self.timeline(1)
        self.status.setText('正在读取当前脚本规则')
        self.activityChanged.emit()
        self.cursor_demo.play([(self.page.ngtype_text, self.page.ngtype_text, "读取规则")])
        self.job.start()

    def lock_controls(self, busy):
        for widget in (self.prompt, self.page.sol_panel, self.page.config_panel, self.page.variables,
                       self.page.run_button, self.page.regression_button):
            widget.setEnabled(not busy)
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
        self.display_mode = 'input'
        self.cursor_demo.cancel()
        self.timeline(0)
        self.status.setText('脚本保持原样')
        self.detail.setPlainText(text)
        self.activityChanged.emit()

    def ready(self, result):
        if self.before != self.state() or self.job.cancel.is_set():
            self.failure('已停止或目标已改变，请重新生成。')
            return
        self.candidate = result
        self.display_mode = 'review'
        self.demonstrate(result['config'])
        self.detail.setHtml(_diff_html(result))
        self.status.setText(f"{len(result['changes'])} 项改动  ·  {result['tests']['passed']} 项离线测试通过")

    def on_job_finished(self):
        job, self.job = self.job, None
        if job.cancel.is_set():
            self.candidate = None
            self.failure('已停止，当前脚本未改变。')
        job.deleteLater()
        self.lock_controls(False)
        self.sync_state()
        self.apply_button.setEnabled(self.candidate is not None)
        self.activityChanged.emit()

    def adopt(self):
        if self.page.is_busy() or not self.candidate:
            return
        if self.state() != self.before:
            self.drop_candidate()
            return
        result, self.candidate = self.candidate, None
        self.apply_button.setEnabled(False)
        self.cursor_demo.cancel()
        self.page.load_config(result['config'], ngtype_source=self.page.ngtype_source)
        if self.page.config != result['config'] or not self.page.sources:
            self.page.restore_form(self.before[1])
            self.failure('表单与已验证的规则不一致，已恢复原始配置。')
            return
        self.undo_pair = (self.state(), self.before)
        self.display_mode = 'adopted'
        self.hide()
        self.activityChanged.emit()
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
        if self.state() != applied:
            self.status.setText('目标或配置已变化，保留了后续修改。')
            return
        self.drop_candidate()
        self.page.restore_form(original[1])
        self.timeline(0)
        self.welcome()
        self.status.setText('已撤回最近一次表单修改，暂存和 SOL 文件未改变。')
