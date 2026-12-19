"""Local working copies. The manifest is committed last, never over project files."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from uuid import uuid4

from PySide6.QtCore import QLockFile
from shipping import read_draft, write_draft
from station_diagram import load_diagram, save_diagram

NAMES = {1: '缺陷合成', 2: '脚本生成与测试', 4: '发货清单', 6: '工位示意图'}
SCHEMA = 'va-workspace/1'


def solution_digest(source):
    try:
        with Path(source).open('rb') as stream:
            digest = sha256()
            for block in iter(lambda: stream.read(1024 * 1024), b''):
                digest.update(block)
            return digest.hexdigest()
    except OSError:
        return None


def _pack(form):
    # JSON retains the row data even if an operator has not finished a rule.
    return json.dumps(form, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def _form(values):
    product, ai, types, signals, aliases, ports, notes, previous, source, channels = values
    def rows(table):
        return tuple(tuple(row) for row in table)
    return (product, ai, types, rows(signals), rows(aliases), rows(ports), rows(notes),
            previous, (source[0], tuple(source[1])) if source else None, channels)


def script_snapshot(page):
    drafts = dict(page.drafts)
    if page.active_modified():
        drafts[page.active_target] = page.form_state()
    elif page.active_target:
        drafts.pop(page.active_target, None)
    keys = set(drafts) | set(page.staged)
    # If a different SOL replaces the original at the same path, saving new
    # edits supersedes the old group. Never combine modules from two hashes.
    active_paths = {key[0] for key in keys}
    records = {path: group for path, group in page.pending_solutions.items()
               if path not in active_paths}
    for key in sorted(keys):
        path, flow, module = key
        records.setdefault(path, {'items': []})['items'].append(
            [flow, module, drafts.get(key), page.staged.get(key), page.baselines.get(key)])
    return {'form': page.form_state(), 'modules': records, 'active': page.active_target}


def module_state(page):
    # Reopening a matching SOL transfers rows from pending to active. Ignore
    # that bookkeeping and selection changes when deciding whether to prompt.
    records = script_snapshot(page)['modules']
    return _pack(sorted([path, flow, module, draft, staged]
                        for path, group in records.items()
                        for flow, module, draft, staged, _ in group['items']))


def store_script(page, file):
    import win32crypt
    data = script_snapshot(page)
    for path, group in data['modules'].items():
        if 'digest' not in group:
            group['digest'] = page.solution_digests.get(path) or solution_digest(path)
    # Never serialize the VM session, password fields, job, prompts or metadata.
    raw = _pack(data).encode('utf-8')
    if len(raw) > 32_000_000:
        raise ValueError('脚本草稿超过 32 MB，请先单独保存。')
    file.write_bytes(win32crypt.CryptProtectData(raw, 'VA script draft', None, None, None, 1))


def restore_script(page, file):
    import win32crypt
    if file.stat().st_size > 33_000_000:
        raise ValueError('脚本草稿过大。')
    data = json.loads(win32crypt.CryptUnprotectData(file.read_bytes(), None, None, None, 1)[1])
    page.restore_form(_form(data['form']))
    page.pending_solutions = data['modules']
    page.restored_target = data.get('active')
    page.restored_from_sol = bool(page.restored_target)
    page.saved_form = page.form_state()
    if page.pending_solutions:
        page.notify('已恢复脚本表单。重新打开原 SOL 后会按方案内容、流程和模块恢复暂存。')


def reconnect_script(page, path):
    """Only a freshly opened, matching SOL may receive the previous module drafts."""
    group = page.pending_solutions.get(path)
    if not group:
        return
    if not group.get('digest') or group['digest'] != page.solution_digests.get(path):
        return False
    for flow, module, draft, staged, baseline in group['items']:
        key = path, flow, module
        if baseline:
            page.baselines[key] = _form(baseline)
        if draft:
            page.drafts[key] = _form(draft)
        if staged:
            config, previous, source = staged
            page.staged[key] = (config, previous, (source[0], tuple(source[1])) if source else None)
    del page.pending_solutions[path]
    return True


class Workspace:
    def __init__(self, root=None):
        self.root = Path(root) if root else Path(os.getenv('LOCALAPPDATA') or Path.home()) / 'VTStudioToolbox' / 'workspace'
        self.index = self.root / 'current.json'
        self.initial = None
        self.files = {}
        self.script_state = None

    def restore(self, host, skip_defect=False):
        if not self.index.exists():
            return
        try:
            if self.index.stat().st_size > 4096:
                raise ValueError('工作记录索引过大')
            self.initial = self.index.read_bytes()
            info = json.loads(self.initial)
            if info['schema'] != SCHEMA:
                raise ValueError('工作记录版本不兼容')
            files = {int(i): name for i, name in info['files'].items()}
            if any(i not in NAMES or not re.fullmatch(fr'{i}-[0-9a-f]{{32}}\.json', name)
                   for i, name in files.items()):
                raise ValueError('工作记录文件名无效')
            self.files = files
        except Exception:
            host.statusBar().showMessage('上次工作记录索引无法读取，已保留原文件。', 15000)
            return
        failed = []
        for i, name in files.items():
            file = self.root / name
            try:
                if i == 1 and not skip_defect:
                    host.defect.apply_recipe(str(file), workspace=True)
                elif i == 2:
                    restore_script(host.script, file)
                    self.script_state = module_state(host.script)
                elif i == 4:
                    host.shipping.restore_draft(read_draft(file))
                    host.shipping.initial_state = host.shipping.draft_state()
                elif i == 6:
                    host.station.restore_local_diagram(load_diagram(file))
            except Exception:
                failed.append(NAMES[i])
        if failed:
            host.statusBar().showMessage('未能恢复' + '、'.join(failed) + '，已保留原工作副本。', 15000)
        else:
            host.statusBar().showMessage('已恢复上次保存的工作。', 5000)

    def script_changed(self, page):
        if page.active_target is None and page.form_state() != page.saved_form:
            return True
        if self.script_state is None:
            return bool(page.unsaved_modules())
        return module_state(page) != self.script_state

    def save(self, host, pages):
        self.root.mkdir(parents=True, exist_ok=True)
        lock = QLockFile(str(self.root / 'save.lock'))
        if not lock.tryLock(200):
            raise ValueError('另一窗口正在保存，请稍后重试。')
        pending = []
        new = dict(self.files)
        try:
            current = self.index.read_bytes() if self.index.exists() else None
            if current != self.initial:
                raise ValueError('另一个窗口更新了工作记录。请先另存当前项目，避免覆盖。')
            for i in pages:
                path = self.root / f'{i}-{uuid4().hex}.json'
                pending.append(path)
                if i == 1:
                    host.defect.save_recipe_to(path, workspace=True)
                elif i == 2:
                    store_script(host.script, path)
                elif i == 4:
                    write_draft(path, host.shipping.draft_document())
                elif i == 6:
                    save_diagram(path, host.station.diagram())
                    load_diagram(path)
                new[i] = path.name
            raw = _pack({'schema': SCHEMA, 'files': new}).encode('utf-8')
            temp = self.root / (uuid4().hex + '.tmp')
            pending.append(temp)
            temp.write_bytes(raw)
            os.replace(temp, self.index)
            pending.clear()
            old = self.files
            self.initial, self.files = raw, new
            for i in pages:
                if i in old:
                    try:
                        (self.root / old[i]).unlink(missing_ok=True)
                    except OSError:
                        pass
        finally:
            for file in pending:
                file.unlink(missing_ok=True)
            lock.unlock()
