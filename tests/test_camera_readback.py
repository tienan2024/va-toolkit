import sys,unittest
from threading import Event
from time import monotonic
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'src'))
from camera_model import CameraSettings,CameraError,calculate,config_dict,settings_from_dict,node_id
from camera_sdk import Camera
from camera_transaction import compare,apply_comparison,CameraWriteError,read_output_sources
from test_camera import FakeCamera


class CameraReadbackTests(unittest.TestCase):
    def test_line_inversion_is_explicit_and_verified_after_reload(self):
        settings=CameraSettings(line_inverters={'Line0':True,'Line1':False})
        camera=FakeCamera(settings)
        def identity(line,key):
            return node_id({'key':key,'selectors':{'LineSelector':line}})
        camera.values[identity('Line0','LineInverter')]=False
        camera.values[identity('Line1','LineInverter')]=True
        camera.values[identity('Line0','LineStatus')]=True
        camera.values[identity('Line1','LineStatus')]=False
        lines=read_output_sources(camera)
        self.assertEqual(camera.selectors['LineSelector'],'Line1')
        self.assertTrue(all(key=='LineSelector' for key,_,_ in camera.writes))
        self.assertIs(lines['Line0']['level']['value'],True)
        self.assertIs(lines['Line1']['level']['value'],False)
        self.assertNotIn('value',lines['Line3']['level'])
        self.assertEqual(settings_from_dict(config_dict(settings)).line_inverters,settings.line_inverters)
        legacy=config_dict(settings)
        legacy.pop('line_inverters')
        self.assertFalse(any(n['key']=='LineInverter' for n in calculate(settings_from_dict(legacy))['nodes']))
        with patch('camera_transaction.USER_SET_SAVE_DELAY_S',0):
            report=apply_comparison(camera,compare(camera,settings))
        verified=[row for row in report['readbacks'][-1]['rows'] if row['node']['key']=='LineInverter']
        self.assertEqual([row['actual'] for row in verified],[True,False])
        self.assertTrue(all(row['verified'] for row in verified))

    def test_sdk_cache_refresh_is_checked_and_old_wrappers_remain_supported(self):
        calls=[];handle=SimpleNamespace(MV_CC_InvalidateNodes=lambda:calls.append('invalidate') or 0)
        camera=Camera(handle,None,None,{})
        self.assertTrue(camera.invalidate_nodes());self.assertEqual(calls,['invalidate'])
        self.assertFalse(Camera(SimpleNamespace(),None,None,{}).invalidate_nodes())
        handle.MV_CC_InvalidateNodes=lambda:0x80000001
        with self.assertRaises(CameraError):camera.invalidate_nodes()

    def test_reload_reads_fresh_height_and_reports_both_phases(self):
        class CachedCamera(FakeCamera):
            stale=False;refreshes=0
            def read(self,key,kind):
                cap=super().read(key,kind)
                if key=='Height' and self.stale:cap['value']=480
                return cap
            def command(self,key):
                super().command(key)
                if key=='UserSetLoad':self.stale=True
            def invalidate_nodes(self):self.stale=False;self.refreshes+=1;return True
        camera=CachedCamera();report=apply_comparison(camera,compare(camera,CameraSettings()))
        self.assertEqual(camera.refreshes,4);self.assertEqual(report['status'],'passed')
        self.assertEqual([r['phase'] for r in report['readbacks']],['before_save','after_reload'])
        self.assertTrue(all(r['cache_invalidated'] and r['verified'] for r in report['readbacks']))

    def test_real_height_reset_after_reload_is_not_hidden_or_rewritten(self):
        class ResetCamera(FakeCamera):
            def command(self,key):
                super().command(key)
                if key=='UserSetLoad':self._set_plain('Height',480)
            def invalidate_nodes(self):return True
        camera=ResetCamera();preview=compare(camera,CameraSettings())
        with self.assertRaises(CameraWriteError) as caught:apply_comparison(camera,preview)
        report=caught.exception.report;reading=report['readbacks'][-1]
        height=next(r for r in reading['rows'] if r['node']['key']=='Height')
        self.assertEqual(reading['phase'],'after_reload');self.assertEqual(height['actual'],480)
        self.assertFalse(height['verified']);self.assertIn('目标 '+str(height['expected']),report['error'])
        self.assertIn('实际 480',report['error']);self.assertIn('重载UserSet1后',report['error'])
        self.assertTrue(report['persistent_may_have_changed']);self.assertFalse(report['runtime_restored'])
        self.assertEqual(camera.read('Height','int')['value'],480)


class CameraIORowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app=QApplication.instance() or QApplication([])

    def test_io_lamps_display_readback_and_target_inversion_is_a_draft(self):
        from PySide6.QtWidgets import QLabel
        from camera_ui import CameraPage,LineLamp
        page=CameraPage()
        try:
            page.load_settings(CameraSettings())
            device=FakeCamera(CameraSettings(line_inverters={'Line0':True}))
            device.values[node_id({'key':'LineStatus','selectors':{'LineSelector':'Line0'}})]=True
            device.values[node_id({'key':'LineStatus','selectors':{'LineSelector':'Line1'}})]=False
            device.values[node_id({'key':'LineMode','selectors':{'LineSelector':'Line1'}})]='Strobe'
            device.values[node_id({'key':'LineMode','selectors':{'LineSelector':'Line2'}})]='Output'
            levels=read_output_sources(device)
            plan={'ready':True}
            page.preview=plan
            page.apply_line_readings({'lines':levels,'read_at':'2026-11-18T10:15:30+08:00'})
            self.assertIs(page.preview,plan)
            for row,label,level in ((0,'Line0 输入 高',True),(1,'Line1 输出 低',False),(2,'Line2 输出 —',None)):
                badge=page.io_lamps.itemAt(row).widget()
                self.assertEqual(badge.findChild(QLabel).text(),label)
                self.assertIs(badge.findChild(LineLamp).level,level)
            page.io_capabilities.cellWidget(0,3).setCurrentIndex(1)
            self.assertEqual(page.settings(validate=False).line_inverters,{'Line0':False})
            self.assertIsNone(page.preview)
            self.assertIs(page.io_lamps.itemAt(0).widget().findChild(LineLamp).level,True)
            editor=page.io_capabilities.cellWidget(0,3)
            levels['Line0']['level']={'value':False}
            page.apply_line_readings({'lines':levels,'read_at':'2026-11-18T10:15:31+08:00'})
            self.assertIs(page.io_lamps.itemAt(0).widget().findChild(LineLamp).level,False)
            self.assertIs(page.io_capabilities.cellWidget(0,3),editor)
            self.assertEqual(editor.currentIndex(),1)
            updated={**levels,'Line2':{**levels['Line2'],'mode':{'status':'readable','value':'Input'}}}
            page.apply_line_readings({'lines':updated,'read_at':'2026-11-18T10:15:32+08:00'})
            self.assertEqual(page.line_indicators['Line2'][2].text(),'Line2 输入 —')
            page.language_box.setCurrentIndex(page.language_box.findData('en'))
            self.assertEqual(page.line_indicators['Line1'][2].text(),'Line1 OUT L')
            page.clear_line_levels()
            self.assertEqual(page.line_indicators['Line1'][2].text(),'Line1 ? —')
        finally:
            page.close()
            self.app.processEvents()

    def test_auto_io_yields_to_camera_jobs_and_pauses_off_page(self):
        from PySide6.QtTest import QTest
        from toolbox import ToolboxWindow

        def wait_until(predicate):
            end=monotonic()+4
            while not predicate() and monotonic()<end:
                QTest.qWait(10)
            self.assertTrue(predicate())

        device={'uid':'TEST','model':'MV-CS050-60GM','serial':'123','transport':'GigE'}
        read_started=Event()
        allow_read=Event()
        events=[]

        def read_io(uid, sdk):
            events.append(('read',uid))
            read_started.set()
            if not allow_read.wait(4):
                raise RuntimeError('Mock IO read timed out')
            events.append(('closed',uid))
            return {'lines':{'Line0':{'level':{'value':True},'mode':{'status':'readable','value':'Input'}},
                             'Line1':{'level':{'value':False},'mode':{'status':'readable','value':'Strobe'}},'Line2':{}},
                    'read_at':'2026-11-18T10:15:30+08:00'}

        def scan(sdk):
            events.append(('scan',None))
            return {'devices':[device],'sdk_version':'test'}

        window=ToolboxWindow()
        page=window.camera
        try:
            with patch('camera_ui.read_camera_io',side_effect=read_io),patch('camera_ui.enumerate_cameras',side_effect=scan):
                window.show()
                window.select_page(3)
                page.finished_result('scan',{'devices':[device],'sdk_version':'test'})
                self.assertTrue(page.io_status_bar.isVisible())
                self.assertIs(page.io_status_bar.parentWidget(),window.findChild(type(page.io_status_bar),'Header'))
                self.assertIsNot(page.form_tabs.currentWidget(),page.io_page)
                wait_until(read_started.is_set)
                self.assertTrue(page.form_panel.isEnabled())
                page.start_job('scan')
                self.assertIsNotNone(page.queued_job)
                self.assertIsNone(page.worker)
                allow_read.set()
                wait_until(lambda:len(events)>=5 and page.line_read_at is not None)
                self.assertEqual([action for action,_ in events[:5]],['read','closed','scan','read','closed'])
                self.assertEqual(page.io_time.text(),'10:15:30')
                self.assertEqual(list(page.line_indicators),['Line0','Line1','Line2'])
                self.assertEqual([label.text() for _,_,label in page.line_indicators.values()],
                                 ['Line0 输入 高','Line1 输出 低','Line2 未知 —'])
                page.form_tabs.setCurrentIndex(2)
                wait_until(page.io_timer.isActive)
                window.select_page(2)
                QTest.qWait(1100)
                self.assertEqual(len(events),5)
                self.assertFalse(page.io_timer.isActive())
                self.assertTrue(page.io_status_bar.isHidden())
                self.assertIsNone(page.line_read_at)
        finally:
            allow_read.set()
            window.close()
            self.app.processEvents()

    def test_two_row_presets_fit_io_grid_at_both_window_sizes_and_languages(self):
        from toolbox import ToolboxWindow
        from PySide6.QtTest import QTest
        w=ToolboxWindow();w.show();w.select_page(3);p=w.camera
        try:
            p.advanced_button.setChecked(True);p.form_tabs.setCurrentIndex(3)
            for width,height,language in ((1440,900,'zh'),(1180,760,'en')):
                w.resize(width,height);p.language_box.setCurrentIndex(p.language_box.findData(language));QTest.qWait(120)
                p.fit_metrics();self.app.processEvents()
                cell=p.io_table.cellWidget(0,0);choice,apply,save=p.page_preset_controls['io']
                self.assertGreaterEqual(p.io_table.rowHeight(0),cell.minimumSizeHint().height()+2)
                for button in (choice,apply,save,p.preset_rename_buttons['io']):
                    self.assertLess(button.mapTo(cell,button.rect().bottomRight()).y(),cell.height())
                    bottom=button.mapTo(p.io_table.viewport(),button.rect().bottomRight()).y()
                    self.assertLess(bottom,p.io_table.rowViewportPosition(1))
        finally:w.close();self.app.processEvents()


if __name__=='__main__':unittest.main()
