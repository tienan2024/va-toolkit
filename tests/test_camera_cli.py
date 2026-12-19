import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]


class CameraCLITests(unittest.TestCase):
    def cli(self,*args,code=0):
        binary=os.environ.get('VT_TOOLBOX_CLI_BINARY');prefix=[binary] if binary else [sys.executable,'-X','utf8',str(ROOT/'src'/'cli.py')]
        result=subprocess.run(prefix+list(map(str,args)),capture_output=True,encoding='utf-8',timeout=35,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        self.assertEqual(result.returncode,code,result.stdout+result.stderr);return json.loads(result.stdout)

    def test_template_plan_typed_input_and_refuse_overwrite(self):
        with tempfile.TemporaryDirectory() as folder:
            config=Path(folder)/'camera.json';plan=Path(folder)/'plan.json'
            self.cli('camera-template','--output',config)
            result=self.cli('camera-plan','--config',config,'--output',plan)['data']
            self.assertEqual(result['metrics']['height'],3723)
            self.assertEqual(result['metrics']['line_triggers_per_cycle'],4000)
            self.assertEqual(result['metrics']['height_reserve_lines'],0)
            self.assertNotIn('cycle_travel_mm',result['settings'])
            self.assertEqual(json.loads(plan.read_text(encoding='utf-8')),result)
            self.cli('camera-template','--output',config,code=1)
            data=json.loads(config.read_text(encoding='utf-8'))
            data.update(encoder_resolution=1200, encoder_input_multiplier=2)
            config.write_text(json.dumps(data),encoding='utf-8')
            updated=self.cli('camera-plan','--config',config)['data']
            self.assertEqual(updated['metrics']['input_counts_per_cycle'],2400)
            self.assertEqual(updated['metrics']['line_triggers_per_cycle'],4000)
            self.assertEqual(updated['settings']['encoder_counts_per_cycle'],2400)
            data['target_length_mm']=0.05
            config.write_text(json.dumps(data),encoding='utf-8')
            self.assertTrue(self.cli('camera-plan','--config',config,code=1)['data']['blocking'])
            self.cli('camera-write','--comparison',config,code=1)


if __name__=='__main__':unittest.main()
