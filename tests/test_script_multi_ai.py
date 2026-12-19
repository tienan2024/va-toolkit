"""Multi-detector script generation, real C# compilation and VM port planning."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from script_generator import (compiler_path, default_config, detect_ai_sources, generate_sources,
                              run_cases, run_regression, ScriptError, validate_config, variable_rows)
from script_ui import ScriptPage
from sol_apply import config_for_module, plan_application, SolApplyError


def example():
    return json.loads((ROOT/'examples/vm_script_multi_ai.json').read_text(encoding='utf-8-sig'))


def module():
    inputs = [r for r in variable_rows(example()) if r['direction']=='输入']
    for row in inputs:
        row['array'] = row['name'].startswith('Label_name')
    return dict(id='9', flow='测试', name='汇总', inputs=inputs[::-1], outputs=[])


class MultiAiTests(unittest.TestCase):
    def test_multiple_errors_and_priority(self):
        config=example()
        config['aliases'].insert(0,dict(match='contains',value='折角',type='污点'))
        dual=dict(aiResult=0, Label_name=['折角','折角','污点'], aiResult2=0, Label_name2=['折角','污点'])
        a,b,c,d=run_cases(config,[
            dict(dual,尺寸Result=0),
            dict(dual,ai_faults={'Label_name':{'label_count':-1}}),
            dict(dual,Label_name=['折角','未知'],Label_name2=None),
            dict(dual,aiResult=1,Label_name=None)
        ])['results']
        self.assertEqual(a['outputs']['outResult_index'],'0|0|0|0')
        self.assertEqual(a['outputs']['NG_name'],'导流层折角')
        self.assertEqual(a['label_read_calls'],2)
        self.assertFalse(b['process_return'])
        self.assertIn('结构检测',b['outputs']['NG_name'])
        self.assertEqual(b['outputs']['outResult_index'],'1|0|0|1')
        for text in ('结构检测','内装检测','未知'):
            self.assertIn(text,c['outputs']['NG_name'])
        self.assertEqual(c['outputs']['outResult_index'],'0|1|1|1')
        self.assertTrue(d['process_return'])
        self.assertEqual(d['label_read_calls'],1)
        results=run_regression(config)
        self.assertEqual(results['passed'],results['total'])

    def test_sol_pairs_and_incomplete_source(self):
        target=module()
        self.assertEqual([s['labels'] for s in detect_ai_sources(target['inputs'])],['Label_name','Label_name2'])
        with self.assertRaises(SolApplyError):
            plan_application(default_config(),target)
        target['inputs']=[i for i in target['inputs'] if i['name']!='Label_name2']
        config=config_for_module(example(),target)
        plan=plan_application(config,target)
        self.assertEqual([s['enabled'] for s in plan['ai_sources']],[True,False])
        self.assertIn('Label_name2',[r['name'] for r in plan['added']])
        result=run_cases(config,[dict(aiResult2=0,Label_name2=None,aiResult=0,Label_name=['折角'])])['results'][0]
        self.assertTrue(result['process_return'])
        self.assertEqual(result['label_read_calls'],1)
        self.assertEqual(len(result['outputs']),4)

    def test_invalid_configuration(self):
        for field,bad in [('name','结构检测'),('result','aiResult'),('labels','speed'),('labels','bad name')]:
            c=example()
            c['ai_sources'][1][field]=bad
            with self.assertRaises(ScriptError):
                validate_config(c)
        c=example()
        c['aliases'][0]['source']='不存在'
        with self.assertRaises(ScriptError):
            validate_config(c)

    def test_ui_drafts_port_edits_and_channel_controls(self):
        app=QApplication.instance() or QApplication([])
        page=ScriptPage()
        try:
            page.apply_sol_module(module(),{'尺寸Result':'尺寸异常'},selection=(example()['types'],None))
            self.assertEqual(page.ai_tests.count(),2)
            page.load_config(example())
            page.channels.item(1,0).setText('内装工位')
            self.assertEqual(page.refresh()['aliases'][1]['source'],'内装工位')
            page.edit_variable('ai:2:labels','内装标签','第二路')
            self.assertIn('内装标签',page.current_case())
            page.channels.item(1,0).setCheckState(Qt.CheckState.Unchecked)
            page.refresh()
            self.assertFalse(page.ai_tests.widget(1).isEnabled())
            state=page.form_state()
            page.load_config(default_config())
            page.restore_form(state)
            self.assertEqual(page.form_state(),state)
            page.add_ai()
            self.assertEqual(page.ai_tests.count(),3)
            page.remove_ai()
            self.assertEqual(page.ai_tests.count(),2)
            self.assertEqual(page.config['ai_sources'][1]['labels'],'内装标签')
        finally:
            page.deleteLater()
            app.processEvents()

    def test_multi_source_compiles_with_vm(self):
        sdk=Path('D:/VM/VisionMaster4.4.0/Applications/Module(sp)/x64/Logic/ShellModule')
        if not (sdk/'Script.Methods.dll').is_file():
            self.skipTest('VM 4.4 SDK not installed')
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            sources=generate_sources(example())
            for name,code in sources.items():
                (root/name).write_text(code,encoding='utf-8-sig')
            result=subprocess.run([str(compiler_path()),'/nologo','/target:library','/out:'+str(root/'Script.dll'),
                '/r:'+str(sdk/'Script.Methods.dll'),'/r:'+str(sdk/'Script.Support.dll')]+
                [str(root/name) for name in sources],capture_output=True,timeout=30,
                creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
