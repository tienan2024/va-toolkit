"""Assistant proposals must never write a SOL or silently replace a newer form."""
from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from assistant_skill import install_skill
from codex_bridge import AssistantError
from script_assistant import (apply_steps, fingerprint, make_prompt, model_context,
                              prepare, REVIEW)
from script_generator import default_config
from script_ui import ScriptPage


def mapping(**overrides):
    step = dict(op='alias_contains', key='胶滴', value='接头')
    return {'steps':[dict(step, **overrides)]}


class AssistantTests(unittest.TestCase):
    def test_request_omits_non_rule_data(self):
        config = dict(default_config(), product='保密项目', ports={'speed':'InternalSpeed'},
                      variable_notes={'speed':'仅本地的内容'}, file='secret.sol')
        sent = make_prompt(config, '将胶滴改为接头')
        for secret in ['保密项目', 'InternalSpeed', '仅本地的内容', 'secret.sol', 'UserScript.cs']:
            self.assertNotIn(secret, sent)
        self.assertEqual(set(model_context(config)), {'types','use_ai','aliases','signals','channels'})

    def test_order_and_rename_and_notes(self):
        c = default_config()
        c['variable_notes'] = {'signal:全局小污点Result':'说明', 'speed':'速度'}
        old = deepcopy(c)
        steps = [{'op':'rename_type','key':'接头','value':'接缝'},
                 {'op':'remove_signal','key':'全局小污点Result'},
                 {'op':'add_type','key':'破损'},
                 {'op':'signal','key':'破损Result','value':'破损'},
                 {'op':'order','value':'破损-接缝-污点-内装折角-导流层缺失-导流层折角'},
                 {'op':'ai','value':'off'}]
        new, changed = apply_steps(c, {'steps':steps})
        self.assertEqual(c, old)
        self.assertEqual(len(changed), 6)
        self.assertFalse(new['use_ai'])
        self.assertEqual(new['types'][0], '破损')
        self.assertEqual(new['aliases'][0]['type'], '接缝')
        self.assertEqual(new['signals'][0]['type'], '接缝')
        self.assertEqual(new['variable_notes'], {'speed':'速度'})

    def test_reject_untrusted_plan_or_wrong_base(self):
        original = default_config()
        for plan in (mapping(op='execute'), mapping(code='pass'), mapping(value='不存在'),
                     mapping(source='未知'), mapping(op='remove_type', key='接头', value=''),
                     mapping(op='signal',key='bad name'), {'steps':[]},
                     {'steps':[{'op':'add_type','key':'测试'},{'op':'write_sol'}]}):
            with self.assertRaises(ValueError):
                apply_steps(original, plan)
        self.assertEqual(original, default_config())
        with self.assertRaisesRegex(AssistantError, '不一致'):
            prepare(original, review={'schema':REVIEW,'base':'other','plan':mapping()})

    def test_real_multi_ai_csharp_and_imported_review(self):
        config = json.loads((Path(__file__).parents[1]/'examples/vm_script_multi_ai.json').read_bytes())
        plan = mapping(op='alias_exact', key='折角', source='内装检测', value='污点')
        with patch('script_assistant.request_plan', side_effect=AssertionError('unexpected network')):
            result = prepare(config, plan=plan)
            replay = prepare(config, review=result['review'])
        self.assertEqual(result['config'], replay['config'])
        self.assertEqual(result['config']['aliases'][0], config['aliases'][0])
        self.assertEqual(result['tests']['probes'], [{'channel':'内装检测','label':'折角','bits':'1|1|0|1'}])
        self.assertEqual(result['tests']['passed'], result['tests']['total'])
        self.assertNotIn('script', result['review'])
        self.assertIn('内装检测', result['diff'])
        self.assertEqual(result['review']['base'], fingerprint(config))

    def test_add_channel_uses_real_csharp_and_unique_inputs(self):
        old = default_config()
        plan = mapping(op='add_channel', key='背面', value='backResult', source='BackLabels')
        verified = prepare(old, plan=plan)
        self.assertEqual(verified['config']['ai_sources'][-1],
                         dict(name='背面', result='backResult', labels='BackLabels', enabled=True))
        self.assertIn('BackLabels', verified['diff'])
        self.assertEqual(verified['tests']['passed'], verified['tests']['total'])
        with self.assertRaises(ValueError):
            apply_steps(verified['config'], plan)
        with self.assertRaises(ValueError):
            apply_steps(old, mapping(op='add_channel', key='背面', value='backResult'))

    def test_precedence_and_cancellation(self):
        with self.assertRaisesRegex(AssistantError, '匹配规则'):
            prepare(default_config(), plan=mapping(op='alias_exact',key='胶滴小点'))
        flag = threading.Event()
        flag.set()
        with patch('script_assistant.request_plan') as model:
            with self.assertRaisesRegex(AssistantError, '停止'):
                prepare(default_config(), request='测试', cancel=flag)
            model.assert_not_called()

    def test_skill_installer_preserves_local_edits(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'CODEX_HOME':directory}):
            skill = install_skill()
            self.assertEqual(install_skill(), skill)
            self.assertTrue((skill/'references/operations.md').exists())
            (skill/'SKILL.md').write_text('我的修改', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, '未覆盖'):
                install_skill()
            self.assertEqual((skill/'SKILL.md').read_text(encoding='utf-8'), '我的修改')


class AssistantUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.page = ScriptPage()
        self.panel = self.page.assistant
        self.assertEqual(self.page.tabs.indexOf(self.panel), -1)
        self.addCleanup(self.page.close)

    def wait(self):
        end = time.monotonic()+25
        while self.page.is_busy() and time.monotonic() < end:
            self.app.processEvents()
            time.sleep(.01)
        self.app.processEvents()
        self.assertFalse(self.page.is_busy())

    def test_review_adopt_undo_and_stale_form(self):
        p, a = self.page, self.panel
        old = p.form_state()
        with patch('script_assistant.request_plan',return_value=mapping()):
            a.prompt.setPlainText('把胶滴归到接头')
            a.ask_or_stop()
            self.assertTrue(p.is_busy())
            self.wait()
        self.assertEqual(p.form_state(), old)
        self.assertTrue(a.apply_button.isEnabled(),a.detail.toPlainText())
        a.apply_button.click()
        self.assertEqual(p.config['aliases'][-1]['type'],'接头')
        self.assertFalse(p.staged)
        a.revert()
        self.assertEqual(p.form_state(),old)
        a.start(plan=mapping())
        self.wait()
        p.product.setText('用户刚刚输入')
        a.apply_button.click()
        self.assertEqual(p.product.text(), '用户刚刚输入')
        self.assertFalse(a.apply_button.isEnabled())

    def test_custom_code_and_late_result_stay_private(self):
        p, a = self.page, self.panel
        p.previous = 'user-supplied C#'
        with patch('script_assistant.request_plan') as model:
            a.start(request='更改规则')
            model.assert_not_called()
        self.assertIsNone(a.job)
        self.assertEqual(p.previous, 'user-supplied C#')
        p.previous = None
        with patch('script_assistant.request_plan',return_value=mapping()):
            a.start(request='更改规则')
            a.ask_or_stop()
            self.wait()
        self.assertIsNone(a.candidate)
        self.assertFalse(a.apply_button.isEnabled())
        self.assertTrue(p.config_panel.isEnabled())
