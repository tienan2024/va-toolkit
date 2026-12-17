"""Graph-based AI association independent of installed VM and production data."""
import unittest
import xml.etree.ElementTree as ET

from sol_ai import detect_routes, route_channels
from sol_apply import plan_application, _check_links, _with_bindings, SolApplyError
from script_generator import default_config
from sol_reader import _ports


class RouteTests(unittest.TestCase):
    def setUp(self):
        self.server=ET.fromstring('<Root><ModulesInfo><ModuleCommonConnect/><ModuleSubscribe/></ModulesInfo></Root>')
        self.modules={i:dict(Name=t,DisplayName=n) for i,t,n in (
            ('1','IMVSCnnDetectModuC','检测'),('2','IMVSCnnFlawModu','检测'),
            ('3','IfModule','条件A'),('4','IfModule','条件B'),
            ('5','ShellModule','汇总'),('6','IMVSCnnDetectModu','另一流程'))}
        self.owners={i:'10000' if i!='6' else '10001' for i in self.modules}
        self.script=dict(id='5',flow_id='10000',flow='测试',name='汇总',inputs=[],outputs=[])
        edges=self.server.find('.//ModuleCommonConnect')
        for src,dst in [('1','3'),('2','4'),('3','5'),('4','5'),('6','5')]:
            m=ET.SubElement(edges,'Module',Index=src)
            ET.SubElement(ET.SubElement(m,'FollowingModules'),'Following',Index=dst)
        self.link('3','n','1','ObjNum')
        self.link('4','n','2','ObjNum')

    def link(self,dst,port,src,key,index='All'):
        ET.SubElement(self.server.find('.//ModuleSubscribe'),'Subscribe',
                      Relation=f'{dst} . %{port}% . {src} . {key} . 0 . 0 . {index} . 1')

    def routes(self):
        routes=detect_routes(self.server,self.modules,self.owners,self.script)
        self.script['ai_routes']=routes
        return routes

    def test_two_detectors_empty_script_all_indices_and_cli(self):
        data=b'DynamicInData'.ljust(264,b'\0')+b'DynamicOutData'.ljust(264,b'\0')
        self.assertEqual(_ports(data),dict(inputs=[],outputs=[]))
        self.assertEqual(len(self.routes()),2)
        c=default_config()
        c.update(signals=[],ai_sources=route_channels(self.script))
        self.assertEqual(plan_application(c,self.script)['bindings'],[])
        plan=plan_application(c,self.script,auto_link=True)
        self.assertTrue(plan['ai_enabled'])
        links=plan['bindings']
        self.assertEqual([(i['port'],i['src']) for i in links],
                         [('aiResult','3'),('Label_name','1'),('aiResult2','4'),('Label_name2','2')])
        updated=_with_bindings(self.server,'5',links)
        _check_links(updated,'5',links)
        with self.assertRaises(SolApplyError):_check_links(self.server,'5',links)
        c['ai_sources'][1]['enabled']=False
        self.assertEqual(plan_application(c,self.script,auto_link=True)['bindings'],links[:2])

    def test_custom_inputs_and_partial_reuse(self):
        self.link('5','正面判定','3','NIfResult')
        self.link('5','正面标签','1','ClassName')
        self.link('5','Label_name2','2','ClassName')
        self.script['inputs']=[dict(name=n,type=k) for n,k in
                               [('正面标签','string'),('正面判定','int'),('Label_name2','string')]]
        routes={r['id']:r for r in self.routes()}
        self.assertEqual(routes['1']['result'],'正面判定')
        self.assertFalse(routes['1']['pending'])
        self.assertEqual(routes['2']['pending'],[dict(port='aiResult2',src='4',output='NIfResult')])

    def test_shared_verdict_and_indexed_label_rejected(self):
        self.link('3','other','2','ObjNum')
        self.link('5','Label_name2','2','ClassName','0')
        self.script['inputs']=[dict(name='Label_name2',type='string')]
        self.assertTrue(all(r['issue'] and not r['pending'] for r in self.routes()))

    def test_parallel_judges_disabled_and_unrelated(self):
        self.modules['2']['EnableModule']='0'
        self.modules['7']=dict(Name='IfModule')
        self.owners['7']='10000'
        self.link('7','n','1','ObjNum')
        edge=ET.fromstring('<Module Index="7"><FrontModules><Front Index="1"/></FrontModules>'
                           '<FollowingModules><Following Index="5"/></FollowingModules></Module>')
        self.server.find('.//ModuleCommonConnect').append(edge)
        self.assertTrue(all(r['issue'] for r in self.routes()))
        self.link('5','aiResult','7','NIfResult')
        self.script['inputs']=[dict(name='aiResult',type='int')]
        self.assertEqual(self.routes()[0]['judge'],'7')
